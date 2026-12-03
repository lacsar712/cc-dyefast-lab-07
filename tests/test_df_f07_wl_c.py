# -*- coding: utf-8 -*-
"""df_f07_wl_c · 争用失败测：同一坯布批两名晒机员同屏抢开窗，不得叠出双份日晒中。

三层防线：
  1. light_svc.open_window 事务内「先核旗 + 查现行窗 + IMMEDIATE 写」；
  2. light_window 部分唯一索引 ux_light_window_active(lot_no) WHERE status='日晒中'；
  3. 落败方落 WINDOW_ALREADY_OPEN 拒因条 + 旁路账册争用影。
另含：皂洗达标旗由 wash_svc 物化包权威烙定，客户端夹带 wash_pass 不得回刷；
      仓库根 race_df_washlight_07.py 端到端并发脚本必须 RACE_OK。
"""
from __future__ import annotations

import importlib.util
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from services import light_svc, wash_svc

ROOT = Path(__file__).resolve().parents[1]
RACE_SCRIPT = ROOT / "race_df_washlight_07.py"
RACE_LOT = "LOT-靛蓝07"   # seed 中皂洗 WS-01 达标，可进入抢窗
WASH_FAIL_LOT = "LOT-秋香03"


def _count(db, sql: str, args: tuple = ()) -> int:
    with db.connect() as conn:
        return int(conn.execute(sql, args).fetchone()[0])


def test_c01_two_operators_concurrent_open_single_window(df_db):
    """两名晒机员同时对同一坯布批点开窗：一成一拒，现行日晒中唯一。"""
    barrier = threading.Barrier(2)
    outcomes: list[tuple] = []
    push_lock = threading.Lock()

    def worker(actor: str) -> None:
        barrier.wait(timeout=10)
        try:
            win = light_svc.open_window({"lot_no": RACE_LOT, "form": "标准日晒"}, actor)
            with push_lock:
                outcomes.append(("ok", win["window_no"], actor))
        except light_svc.LightOpenDenied as exc:  # type: ignore[attr-defined]
            with push_lock:
                outcomes.append(("denied", getattr(exc, "code", ""), actor))
        except Exception as exc:  # noqa: BLE001 — 线程内记录一切，断言再判
            with push_lock:
                outcomes.append(("error", f"{type(exc).__name__}: {exc}", actor))

    threads = [
        threading.Thread(target=worker, args=("晒机员甲",), name="light-op-a"),
        threading.Thread(target=worker, args=("晒机员乙",), name="light-op-b"),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
        assert not t.is_alive(), "抢窗线程超时未结束"

    assert len(outcomes) == 2, outcomes
    oks = [o for o in outcomes if o[0] == "ok"]
    dup_denied = [o for o in outcomes if o[0] == "denied" and o[1] == "WINDOW_ALREADY_OPEN"]
    errors = [o for o in outcomes if o[0] == "error"]
    assert not errors, f"抢窗线程出现未预期异常：{errors}"
    assert len(oks) == 1, f"必须恰好一人开窗成功：{outcomes}"
    assert len(dup_denied) == 1, f"另一人必须收到同窗争用拒因：{outcomes}"
    assert {o[2] for o in outcomes} == {"晒机员甲", "晒机员乙"}

    # 现行集合：同一批只有一条日晒中，开窗表也只有一条（落败方不写窗）
    assert _count(
        df_db,
        "SELECT COUNT(*) FROM light_window WHERE lot_no=? AND status='日晒中'",
        (RACE_LOT,),
    ) == 1
    assert _count(df_db, "SELECT COUNT(*) FROM light_window WHERE lot_no=?", (RACE_LOT,)) == 1
    # 争用拒因留在日晒条
    assert _count(
        df_db,
        "SELECT COUNT(*) FROM light_open_rejection WHERE lot_no=? AND code='WINDOW_ALREADY_OPEN'",
        (RACE_LOT,),
    ) == 1
    # 旁路账册留有争用双写影
    from services import bypass_ledger

    assert any(e.get("kind") == "WINDOW_ALREADY_OPEN" for e in bypass_ledger.list_events(RACE_LOT))


def test_c02_partial_unique_index_is_hard_guard(df_db):
    """即使绕过服务直接写库，部分唯一索引也禁止同一批两条日晒中。"""
    ts = "2026-12-03T00:00:00Z"
    cols = (
        "window_no, lot_no, form, status, wash_flag, actor, opened_at, created_at, updated_at"
    )
    with df_db.connect() as conn:
        conn.execute(
            f"INSERT INTO light_window ({cols}) VALUES (?,?,?,?,?,?,?,?,?)",
            ("LW-DIRECT-1", RACE_LOT, "标准日晒", "日晒中", "达标", "tester", ts, ts, ts),
        )
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"INSERT INTO light_window ({cols}) VALUES (?,?,?,?,?,?,?,?,?)",
                ("LW-DIRECT-2", RACE_LOT, "加速日晒", "日晒中", "达标", "tester", ts, ts, ts),
            )
            conn.commit()
        conn.rollback()
        # 闭窗后允许再开一条新的现行窗（旧窗已不在日晒中）
        conn.execute("UPDATE light_window SET status='已闭窗' WHERE window_no='LW-DIRECT-1'")
        conn.commit()
        conn.execute(
            f"INSERT INTO light_window ({cols}) VALUES (?,?,?,?,?,?,?,?,?)",
            ("LW-DIRECT-3", RACE_LOT, "标准日晒", "日晒中", "达标", "tester", ts, ts, ts),
        )
        conn.commit()
    assert _count(
        df_db,
        "SELECT COUNT(*) FROM light_window WHERE lot_no=? AND status='日晒中'",
        (RACE_LOT,),
    ) == 1


def test_c03_wash_flag_is_branded_by_wash_svc_and_cannot_be_rebrushed(df_db):
    """皂洗达标旗烙进染程物化包；客户端夹带 wash_pass/ wash_status 不得回刷。"""
    good = wash_svc.materialize_package(RACE_LOT, form="标准日晒", actor="晒机员甲")
    assert good["wash_passed"] is True
    assert good["wash_flag"] == "达标"
    assert good["wash_test_no"] == "WS-01"
    assert good["package_no"]

    bad_pkg = wash_svc.materialize_package(WASH_FAIL_LOT, form="加速日晒")
    assert bad_pkg["wash_passed"] is False
    assert bad_pkg["wash_flag"] == "未达标"

    # 试图在开窗请求里伪造达标旗（即刻拒回刷）
    with pytest.raises(ValueError) as exc:
        light_svc.open_window(
            {
                "lot_no": WASH_FAIL_LOT,
                "form": "标准日晒",
                "wash_status": "达标",
                "wash_pass": True,
                "wash_flag": "达标",
                "status": "达标",
            },
            "晒机员丙",
        )
    assert getattr(exc.value, "code", "") == "WASH_FAILED"
    # 落库拒因上的旗仍来自 wash_svc 权威态
    flag_on_rej = None
    with df_db.connect() as conn:
        row = conn.execute(
            "SELECT wash_flag FROM light_open_rejection WHERE lot_no=? ORDER BY id DESC LIMIT 1",
            (WASH_FAIL_LOT,),
        ).fetchone()
        flag_on_rej = row[0] if row else None
    assert flag_on_rej == "未达标"
    assert wash_svc.wash_flag(WASH_FAIL_LOT)["status"] == "未达标"


def test_c04_request_open_window_never_raises_business_denial(df_db):
    """request_open_window 结果态：争用/拒洗都以 ok=False + code 返回，供双请求脚本使用。"""
    first = light_svc.request_open_window({"lot_no": RACE_LOT, "form": "标准日晒"}, "晒机员甲")
    assert first["ok"] is True and first["window"]["status"] == "日晒中"
    second = light_svc.request_open_window({"lot_no": RACE_LOT, "form": "标准日晒"}, "晒机员乙")
    assert second["ok"] is False
    assert second["code"] == "WINDOW_ALREADY_OPEN"
    assert second["rejection"]["code"] == "WINDOW_ALREADY_OPEN"

    autumn = light_svc.request_open_window({"lot_no": WASH_FAIL_LOT, "form": "标准日晒"}, "晒机员丁")
    assert autumn["ok"] is False and autumn["code"] == "WASH_FAILED"


def test_c05_race_script_file_present_and_self_check_markers():
    """并发双请求抢窗脚本 race_df_washlight_07 必须就位且含 RACE_OK/RACE_FAIL 判定。"""
    assert RACE_SCRIPT.exists(), f"缺少并发脚本 {RACE_SCRIPT}"
    text = RACE_SCRIPT.read_text(encoding="utf-8")
    assert "RACE_OK" in text and "RACE_FAIL" in text
    assert "ThreadPoolExecutor" in text or "threading" in text
    assert "/api/lights/open" in text


def test_c06_race_script_end_to_end_subprocess():
    """以子进程真实起 Waitress + 双并发请求跑抢窗脚本，必须 RACE_OK 退出 0。"""
    if importlib.util.find_spec("waitress") is None or importlib.util.find_spec("falcon") is None:
        pytest.skip("当前解释器缺少 falcon/waitress，跳过脚本端到端")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "backend") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, str(RACE_SCRIPT), "--in-process"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=240,
        env=env,
    )
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    assert proc.returncode == 0, f"race script failed: {proc.stderr[-2000:]}"
    assert "RACE_OK" in proc.stdout
