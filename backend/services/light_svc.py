# -*- coding: utf-8 -*-
"""色牢度染厂台 · 日晒牢度（纺织印染主链，非冷链/坞检/矿样同骨）。

df_f07_wl 本段铁律：皂洗未达标 → 禁止开日晒窗。
  - open_window：晒机席开窗主口（先择工程形态 → 核 wash_svc 达标旗物化包 →
    dye_gate 联读总闸 → IMMEDIATE 事务 + 部分唯一索引防同窗双开）；
  - 被拦尝试双写两轨：light_open_rejection（日晒条拒因，现行可读）+
    fastness_bypass_ledger（色牢度旁路账册，只读归档影）；
  - board/light_letter/lamp_queue：现行读引用把「未达标拒因」与「已开窗」拆开，
    晒机函未达标角标走旁层角标轨。
"""
from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from db import audit, connect, now_iso
from services import bypass_ledger, dye_gate, wash_svc
from services.policy import (
    LIGHT_WINDOW_OPEN,
    LIGHT_WINDOW_CLOSED,
    validate_light_form,
)

WINDOW_OPEN = LIGHT_WINDOW_OPEN
WINDOW_CLOSED = LIGHT_WINDOW_CLOSED


class LightOpenDenied(ValueError):
    """开窗业务拒回（皂洗未达标 / 形态缺失非法 / 同窗争用），携带拒因码与落条记录。"""

    def __init__(self, reason: str, code: str = "LIGHT_OPEN_DENIED",
                 record: dict[str, Any] | None = None):
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.record = record or {}


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM light_fast ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM light_fast WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _window_no(lot_no: str) -> str:
    stamp = now_iso().replace("-", "").replace(":", "").replace("T", "-").rstrip("Z")
    return f"LW-{lot_no}-{stamp}-{uuid.uuid4().hex[:6]}"


def _record_denial(
    *,
    lot_no: str,
    form: str,
    code: str,
    reason: str,
    wash_flag: str,
    actor: str,
    package: dict[str, Any] | None = None,
    window_no: str | None = None,
) -> dict[str, Any]:
    """双写两轨：现行日晒条拒因 + 旁路账册影子归档，返回拒因条记录。"""
    ts = now_iso()
    candidate_no = window_no or f"LW-SHADOW-{uuid.uuid4().hex[:10]}"
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO light_open_rejection"
            "(lot_no, window_no, form, code, reason, wash_flag, actor, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (lot_no, candidate_no, form or "", code, reason, wash_flag or "未知",
             actor or "system", ts),
        )
        conn.commit()
        rej_id = int(cur.lastrowid)
        row = conn.execute(
            "SELECT * FROM light_open_rejection WHERE id=?", (rej_id,)
        ).fetchone()
    rejection = dict(row)
    ledger = bypass_ledger.append_event(
        lot_no=lot_no,
        event="open_denied",
        kind=code,
        reason=reason,
        actor=actor or "system",
        form=form or None,
        ref_no=candidate_no,
        payload={"rejection_id": rej_id, "code": code, "package": package or None},
    )
    rejection["ledger_id"] = ledger["id"]
    audit(
        "light_open_rejection", rej_id, "open_denied",
        f"日晒开窗被拒[{code}] {lot_no}: {reason}", actor or "system",
    )
    return rejection


def _atomic_insert_active_window(d: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """序列化抢窗：BEGIN IMMEDIATE 内复查现行窗再插入。

    返回 (new_window, existing_active)：成功时前者非空；争用落败时后者非空。
    部分唯一索引 ux_light_window_active 是最后硬防线（IntegrityError 兜底）。
    """
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            active = conn.execute(
                "SELECT * FROM light_window WHERE lot_no=? AND status=? "
                "ORDER BY id DESC LIMIT 1",
                (d["lot_no"], WINDOW_OPEN),
            ).fetchone()
            if active is not None:
                conn.commit()
                return None, dict(active)
            cur = conn.execute(
                "INSERT INTO light_window"
                "(window_no, lot_no, form, status, wash_flag, wash_test_no, "
                " reason, actor, opened_at, closed_at, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    d["window_no"], d["lot_no"], d["form"], WINDOW_OPEN,
                    d["wash_flag"], d.get("wash_test_no"), "", d["actor"],
                    d["ts"], None, d["ts"], d["ts"],
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM light_window WHERE id=?", (cur.lastrowid,)
            ).fetchone()
            return dict(row) if row else None, None
        except sqlite3.IntegrityError:
            conn.rollback()
            active = conn.execute(
                "SELECT * FROM light_window WHERE lot_no=? AND status=? "
                "ORDER BY id DESC LIMIT 1",
                (d["lot_no"], WINDOW_OPEN),
            ).fetchone()
            return None, (dict(active) if active else {"lot_no": d["lot_no"]})


def open_window(payload: dict[str, Any], actor: str = "system") -> dict[str, Any]:
    """晒机席开日晒窗主口。业务拒回抛 LightOpenDenied（ValueError 子类）。"""
    data = dict(payload or {})
    lot_no = str(data.get("lot_no") or "").strip()
    form = str(data.get("form") or data.get("engineering_form") or "").strip()
    if not lot_no:
        raise ValueError("lot_no不能为空")
    validate_light_form(form)

    # 皂洗达标旗由 wash_svc 权威烙进物化包；请求体夹带的 wash_* 一律不采信
    package = wash_svc.materialize_package(lot_no, form=form, actor=actor)
    gate = dye_gate.light_window_gate(lot_no, form=form)
    if not gate["ok"]:
        code = gate.get("code") or "LIGHT_OPEN_DENIED"
        reason = gate.get("reason") or "日晒开窗被拒"
        rejection = _record_denial(
            lot_no=lot_no, form=form, code=code, reason=reason,
            wash_flag=package.get("wash_flag") or "未知", actor=actor, package=package,
        )
        raise LightOpenDenied(reason, code=code, record=rejection)

    window_no = _window_no(lot_no)
    new_window, active = _atomic_insert_active_window({
        "window_no": window_no,
        "lot_no": lot_no,
        "form": form,
        "wash_flag": package.get("wash_flag", "达标"),
        "wash_test_no": package.get("wash_test_no"),
        "actor": actor or "system",
        "ts": now_iso(),
    })
    if new_window is None:
        active_no = (active or {}).get("window_no") or ""
        reason = f"该批已有日晒中窗口 {active_no}，禁止叠成双份日晒中".strip()
        rejection = _record_denial(
            lot_no=lot_no, form=form, code="WINDOW_ALREADY_OPEN", reason=reason,
            wash_flag=package.get("wash_flag") or "达标", actor=actor, package=package,
            window_no=window_no,
        )
        raise LightOpenDenied(reason, code="WINDOW_ALREADY_OPEN", record=rejection)

    audit(
        "light_window", new_window["id"], "open",
        f"日晒开窗 {new_window['window_no']} 形态={form} 皂洗旗={package.get('wash_flag')}",
        actor or "system",
    )
    return new_window


def request_open_window(payload: dict[str, Any], actor: str = "system") -> dict[str, Any]:
    """结果态开窗口：业务拒回不抛异常，供 HTTP 资源与并发抢窗脚本统一消费。"""
    try:
        window = open_window(payload, actor)
    except LightOpenDenied as exc:
        return {
            "ok": False, "code": exc.code, "reason": str(exc),
            "detail": str(exc), "rejection": exc.record,
        }
    except ValueError as exc:
        return {"ok": False, "code": "BAD_REQUEST", "reason": str(exc),
                "detail": str(exc), "rejection": None}
    return {
        "ok": True,
        "window": window,
        "package": wash_svc.materialize_package(
            window["lot_no"], form=window.get("form"), actor=actor
        ),
    }


def list_windows(lot_no: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with connect() as conn:
        if lot_no:
            rows = conn.execute(
                "SELECT * FROM light_window WHERE lot_no=? ORDER BY id DESC LIMIT ?",
                (lot_no, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM light_window ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


def list_rejections(lot_no: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with connect() as conn:
        if lot_no:
            rows = conn.execute(
                "SELECT * FROM light_open_rejection WHERE lot_no=? ORDER BY id DESC LIMIT ?",
                (lot_no, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM light_open_rejection ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(r) for r in rows]


def board(lot_no: str | None = None) -> dict[str, Any]:
    """日晒读看板：已开窗（现行集合）与未达标/争用拒因条拆开返回，绝不并成一行。"""
    windows = list_windows(lot_no)
    rejections = list_rejections(lot_no)
    shadows = bypass_ledger.list_shadows(lot_no)
    records = list_items(500)
    if lot_no:
        records = [r for r in records if r.get("lot_no") == lot_no]
    return {
        "lot_no": lot_no or "ALL",
        "opened": [w for w in windows if w.get("status") == WINDOW_OPEN],
        "closed": [w for w in windows if w.get("status") == WINDOW_CLOSED],
        "windows": windows,
        "blocked": rejections,
        "shadows": shadows,
        "light_records": records,
        "formal_column_count": len(records),
        "note": "已开窗与未达标拒因分轨读取；旁路账册只读归档。",
    }


def lamp_queue(limit: int = 40) -> list[dict[str, Any]]:
    """日晒齐套灯队列：逐批联读皂洗旗，未达标批一律「禁晒」。"""
    with connect() as conn:
        lots = [
            str(r["lot_no"])
            for r in conn.execute(
                "SELECT lot_no FROM cloth_lot ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        ]
    return [dye_gate.light_readiness(lot) for lot in lots]


def light_letter(lot_no: str, actor: str = "system") -> dict[str, Any]:
    """晒机函：指令 + 未达标角标（角标走旁层账册角标轨，旗标与皂洗详情同源对核）。"""
    flag = wash_svc.wash_flag(lot_no)
    badge_track = bypass_ledger.ensure_wash_badge(lot_no, flag, actor=actor)
    readiness = dye_gate.light_readiness(lot_no)
    package = wash_svc.materialize_package(lot_no, actor=actor)
    active = readiness.get("active_window")
    if active is not None:
        directive, tone, badge_label = "window_open", "warn", WINDOW_OPEN
        reason = readiness["reason"]
    elif not flag["passed"]:
        directive, tone = "forbid", "bad"
        badge_label = badge_track.get("label") or f"皂洗{flag['flag']}"
        reason = dye_gate.wash_gate_for_light(lot_no)["reason"]
    else:
        directive, tone, badge_label = "may_open", "ok", "可晒"
        reason = "皂洗达标，择定工程形态后可开日晒窗"
    return {
        "letter_no": "SL-" + uuid.uuid4().hex[:10].upper(),
        "lot_no": lot_no,
        "directive": directive,
        "tone": tone,
        "badge": badge_label,
        "badge_track": badge_track,
        "wash_flag": flag["flag"],
        "wash_passed": flag["passed"],
        "reason": reason,
        "readiness": readiness,
        "package": package,
    }


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '未测')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("test_no") in (None, ""):
        raise ValueError("test_no不能为空")
    if data.get("lot_no") in (None, ""):
        raise ValueError("lot_no不能为空")
    if data.get("hours") in (None, ""):
        raise ValueError("hours不能为空")
    if data.get("grade") in (None, ""):
        raise ValueError("grade不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    # 本段铁律：皂洗未达标时，日晒写口（旧「本工序写入」同款）一律拒，
    # 不写出日晒测次、正式列零增；拒因双写两轨。
    wash_flag_info = wash_svc.wash_flag(str(data.get("lot_no")).strip())
    if wash_flag_info.get("flag") == "未达标":
        reason = "皂洗未达标，禁止开日晒（light_fast 写口联读 wash_fast 达标旗）"
        form = str(data.get("form") or data.get("engineering_form") or "").strip()
        package = wash_svc.materialize_package(
            str(data.get("lot_no")).strip(), form=form or None, actor=actor
        )
        rejection = _record_denial(
            lot_no=str(data.get("lot_no")).strip(), form=form, code="WASH_FAILED",
            reason=reason, wash_flag="未达标", actor=actor, package=package,
        )
        raise LightOpenDenied(reason, code="WASH_FAILED", record=rejection)

    data["hours"] = float(data["hours"])
    data["grade"] = float(data["grade"])

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['test_no', 'lot_no', 'hours', 'grade', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['test_no', 'lot_no', 'hours', 'grade', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO light_fast (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("light_fast", item_id, "create", "日晒牢度写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("light_fast", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE light_fast SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("light_fast", item_id, "status", transition_note("light_fast", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "日晒牢度", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "light_svc.py",
        "title": "日晒牢度",
        "table": "light_fast",
        "summary": summarize(),
        "note": "日晒牢度写口只服务本工序；下游可读须走 dye_gate 联读。",
    }


def lot_snapshot(lot_no: str) -> dict[str, Any]:
    with connect() as conn:
        cloth = conn.execute("SELECT * FROM cloth_lot WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        recipe = conn.execute("SELECT * FROM dye_recipe WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        pad = conn.execute("SELECT * FROM pad_run WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        wash = conn.execute("SELECT * FROM wash_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        rub = conn.execute("SELECT * FROM rub_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        light = conn.execute("SELECT * FROM light_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        grade = conn.execute("SELECT * FROM delta_grade WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        card = conn.execute("SELECT * FROM shade_card WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
    return {
        "lot_no": lot_no,
        "cloth": dict(cloth) if cloth else None,
        "recipe": dict(recipe) if recipe else None,
        "pad": dict(pad) if pad else None,
        "wash": dict(wash) if wash else None,
        "rub": dict(rub) if rub else None,
        "light": dict(light) if light else None,
        "grade": dict(grade) if grade else None,
        "card": dict(card) if card else None,
    }


def loom_check_01() -> str:
    """织机值班核对 1：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_02() -> str:
    """织机值班核对 2：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_03() -> str:
    """织机值班核对 3：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_04() -> str:
    """织机值班核对 4：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_05() -> str:
    """织机值班核对 5：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_06() -> str:
    """织机值班核对 6：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_07() -> str:
    """织机值班核对 7：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_08() -> str:
    """织机值班核对 8：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_09() -> str:
    """织机值班核对 9：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_10() -> str:
    """织机值班核对 10：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_11() -> str:
    """织机值班核对 11：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_12() -> str:
    """织机值班核对 12：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_13() -> str:
    """织机值班核对 13：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_14() -> str:
    """织机值班核对 14：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_15() -> str:
    """织机值班核对 15：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_16() -> str:
    """织机值班核对 16：日晒牢度与邻工序对照。"""
    s = summarize()
    return '日晒牢度核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def loom_bundle() -> list[str]:
    return [fn() for fn in [loom_check_01, loom_check_02, loom_check_03, loom_check_04, loom_check_05, loom_check_06, loom_check_07, loom_check_08, loom_check_09, loom_check_10, loom_check_11, loom_check_12, loom_check_13, loom_check_14, loom_check_15, loom_check_16]]
