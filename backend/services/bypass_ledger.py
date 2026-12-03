# -*- coding: utf-8 -*-
"""色牢度旁路账册（df_f07_wl · 旁层只读归档轨）。

两条轨的分工：
  - 现行轨：light_window（正式开窗集合）+ light_open_rejection（日晒条拒因）；
  - 旁层轨：fastness_bypass_ledger，只追加归档，不更新、不删除。

皂洗未达标偷晒 / 同窗争用等被拦事件的「影子」在此留档（双写两轨中的旁层一轨）；
晒机函的未达标角标从本账册的 wash_badge 角标轨投影读取。
"""
from __future__ import annotations

import json
from typing import Any

from db import connect, now_iso

TABLE = "fastness_bypass_ledger"


def _row_to_dict(r: Any) -> dict[str, Any]:
    d = dict(r)
    raw_payload = d.pop("payload", "{}") or "{}"
    try:
        d["payload_json"] = json.loads(raw_payload)
    except (ValueError, TypeError):
        d["payload_json"] = {}
    return d


def append_event(
    *,
    lot_no: str,
    event: str,
    kind: str = "",
    reason: str = "",
    actor: str = "system",
    track: str = "wash_light",
    ref_no: str | None = None,
    form: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """追加一条旁路归档事件（账册唯一写入口）。"""
    ts = now_iso()
    payload_text = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO fastness_bypass_ledger"
            "(track, lot_no, event, kind, ref_no, form, reason, payload, actor, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (track, str(lot_no), event, str(kind or ""), ref_no, form,
             str(reason or ""), payload_text, actor or "system", ts),
        )
        conn.commit()
        eid = int(cur.lastrowid)
        row = conn.execute(f"SELECT * FROM {TABLE} WHERE id=?", (eid,)).fetchone()
    return _row_to_dict(row)


def list_events(lot_no: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        if lot_no:
            rows = conn.execute(
                f"SELECT * FROM {TABLE} WHERE lot_no=? ORDER BY id DESC LIMIT ?",
                (lot_no, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM {TABLE} ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return [_row_to_dict(r) for r in rows]


def list_shadows(lot_no: str | None = None) -> list[dict[str, Any]]:
    """未达标偷晒 / 争用被拦的影子事件。"""
    return [e for e in list_events(lot_no) if e.get("event") == "open_denied"]


def latest_badge(lot_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute(
            f"SELECT * FROM {TABLE} WHERE lot_no=? AND event='wash_badge' "
            "ORDER BY id DESC LIMIT 1",
            (lot_no,),
        ).fetchone()
    return _row_to_dict(r) if r else None


def wash_failed_badge(lot_no: str) -> dict[str, Any] | None:
    """旁层未达标角标：仅当最新角标旗为「未达标」时返回。"""
    b = latest_badge(lot_no)
    if not b:
        return None
    flag = (b.get("payload_json") or {}).get("flag") or (
        "未达标" if b.get("kind") == "wash_failed_badge" else b.get("kind")
    )
    if flag != "未达标":
        return None
    return {
        "id": b["id"],
        "lot_no": lot_no,
        "flag": "未达标",
        "label": "皂洗未达标",
        "kind": b.get("kind"),
        "created_at": b["created_at"],
    }


def ensure_wash_badge(lot_no: str, flag: dict[str, Any] | str, actor: str = "system") -> dict[str, Any]:
    """把 wash_svc 权威达标旗投影成旁层角标轨事件（旗未变则复用最新角标，不刷账）。"""
    flag_text = flag.get("flag") if isinstance(flag, dict) else str(flag or "")
    wash_test_no = flag.get("wash_test_no") if isinstance(flag, dict) else None
    wash_status = flag.get("status") if isinstance(flag, dict) else None
    existing = latest_badge(lot_no)
    existing_flag = None
    if existing:
        existing_flag = (existing.get("payload_json") or {}).get("flag")
    if existing and existing_flag == flag_text:
        return {
            "id": existing["id"],
            "lot_no": lot_no,
            "flag": flag_text,
            "label": f"皂洗{flag_text}",
            "created_at": existing["created_at"],
            "reused": True,
        }
    kind = "wash_failed_badge" if flag_text == "未达标" else "wash_flag_badge"
    ev = append_event(
        lot_no=lot_no,
        event="wash_badge",
        kind=kind,
        reason=f"皂洗达标旗角标（旁层投影）：{flag_text}",
        actor=actor,
        payload={"flag": flag_text, "wash_test_no": wash_test_no, "status": wash_status},
    )
    return {
        "id": ev["id"],
        "lot_no": lot_no,
        "flag": flag_text,
        "label": f"皂洗{flag_text}",
        "created_at": ev["created_at"],
        "reused": False,
    }
