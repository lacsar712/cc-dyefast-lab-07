# -*- coding: utf-8 -*-
"""df_f07_wl_a · 失败测甲：皂洗未达标偷开日晒必须被拦。

夹具：LOT-秋香03（seed：WS-02 皂洗 2.5 分「未达标」；LT-02 日晒旧条）。
验核口径（任务书）：
  1. 皂洗未达标仍写出日晒测次且正式列上涨 —— 必须红转绿（写口/开窗双拦）；
  2. 日晒正式列（light_fast）零增；
  3. 拒因留在日晒条（light_open_rejection）并沉入旁路账册；
  4. 皂洗保持未达标（开窗不得回刷皂洗旗）。
"""
from __future__ import annotations

import pytest

from services import dye_gate, light_svc, wash_svc

LOT = "LOT-秋香03"
FORM = "标准日晒"


def _scalar(db, sql: str, args: tuple = ()):
    with db.connect() as conn:
        row = conn.execute(sql, args).fetchone()
    return row[0] if row else None


def test_a01_fixture_anchor_wash_failed(df_db):
    """夹具锚点：LOT-秋香03 皂洗确实挂着未达标。"""
    flag = wash_svc.wash_flag(LOT)
    assert flag["status"] == "未达标"
    assert flag["passed"] is False
    assert flag["flag"] == "未达标"
    assert flag["wash_test_no"] == "WS-02"
    assert dye_gate.wash_ok(LOT) is False


def test_a02_stealth_open_window_denied_official_column_zero_growth(df_db):
    """偷开日晒窗：拒因落条、正式列零增、旁路留影、皂洗不动。"""
    light_before = len(light_svc.list_items())
    lot_light_before = _scalar(
        df_db, "SELECT COUNT(*) FROM light_fast WHERE lot_no=?", (LOT,)
    )
    wash_status_before = _scalar(
        df_db, "SELECT status FROM wash_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (LOT,)
    )

    with pytest.raises(ValueError) as exc:
        light_svc.open_window({"lot_no": LOT, "form": FORM}, "晒机员甲")

    denied = exc.value
    assert getattr(denied, "code", "") == "WASH_FAILED"
    reason = str(denied)
    assert "皂洗" in reason and "未达标" in reason

    # 正式列零增：light_fast 全表与本批计数都不变
    assert len(light_svc.list_items()) == light_before
    assert _scalar(df_db, "SELECT COUNT(*) FROM light_fast WHERE lot_no=?", (LOT,)) == lot_light_before
    # 正式开窗集合没有为该批留下「日晒中」
    assert _scalar(
        df_db,
        "SELECT COUNT(*) FROM light_window WHERE lot_no=? AND status='日晒中'",
        (LOT,),
    ) == 0

    # 拒因留在日晒条（现行轨）
    rej = _scalar(
        df_db,
        "SELECT reason FROM light_open_rejection WHERE lot_no=? ORDER BY id DESC LIMIT 1",
        (LOT,),
    )
    assert rej and "皂洗" in rej and "未达标" in rej
    rej_code = _scalar(
        df_db,
        "SELECT code FROM light_open_rejection WHERE lot_no=? ORDER BY id DESC LIMIT 1",
        (LOT,),
    )
    assert rej_code == "WASH_FAILED"

    # 影子沉入色牢度旁路账册（旁层归档轨，双写两轨）
    from services import bypass_ledger

    events = bypass_ledger.list_events(LOT)
    assert any(e.get("kind") == "WASH_FAILED" and "皂洗" in str(e.get("reason")) for e in events)
    shadows = bypass_ledger.list_shadows(LOT)
    assert shadows, "未达标偷晒影子必须沉入旁路账册"

    # 皂洗保持未达标，开窗路径不得回刷
    wash_status_after = _scalar(
        df_db, "SELECT status FROM wash_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (LOT,)
    )
    assert wash_status_after == wash_status_before == "未达标"


def test_a03_raw_light_write_path_also_blocked(df_db):
    """失败测甲本体：旧写口 POST /api/lights 同款 create_item 不得再写出日晒测次。"""
    before = len(light_svc.list_items())
    with pytest.raises(ValueError, match="皂洗"):
        light_svc.create_item(
            {
                "test_no": "LT-STEALTH-A",
                "lot_no": LOT,
                "hours": 8.0,
                "grade": 1.0,
                "status": "未测",
                "note": "皂洗未达标偷晒",
            },
            "晒机员甲",
        )
    after = light_svc.list_items()
    assert len(after) == before
    assert not [r for r in after if r.get("test_no") == "LT-STEALTH-A"]


def test_a04_open_requires_engineering_form(df_db):
    """开日晒前须择定工程形态；缺形态直接拒，且不落任何开窗。"""
    with pytest.raises(ValueError, match="工程形态"):
        light_svc.open_window({"lot_no": LOT}, "晒机员甲")
    with pytest.raises(ValueError, match="工程形态"):
        light_svc.open_window({"lot_no": LOT, "engineering_form": "   "}, "晒机员甲")
    assert _scalar(df_db, "SELECT COUNT(*) FROM light_window") == 0


def test_a05_wash_passed_lot_opens_normally(df_db):
    """对照：皂洗达标批 LOT-靛蓝07 择形态后可正常开窗（只挡皂洗未达标）。"""
    win = light_svc.open_window({"lot_no": "LOT-靛蓝07", "form": "加速日晒"}, "晒机员甲")
    assert win["status"] == "日晒中"
    assert win["form"] == "加速日晒"
    assert win["wash_flag"] == "达标"
    assert win["window_no"]
    board = light_svc.board("LOT-靛蓝07")
    assert len(board["opened"]) == 1
    assert board["opened"][0]["window_no"] == win["window_no"]


def test_a06_http_open_endpoint_returns_rejection_without_growth(df_client, df_auth_headers):
    """HTTP 双请求面：/api/lights/open 拒回 4xx + 拒因码；/api/lights 正式列不涨。"""
    resp = df_client.simulate_post(
        "/api/lights/open",
        json={"lot_no": LOT, "form": FORM},
        headers=df_auth_headers,
    )
    assert resp.status_code in (400, 409), resp.text
    body = resp.json
    assert body.get("code") == "WASH_FAILED"
    assert "皂洗" in body.get("detail", "")

    listed = df_client.simulate_get("/api/lights", headers=df_auth_headers).json["items"]
    assert len([r for r in listed if r.get("lot_no") == LOT]) == 1  # 仅 seed LT-02

    raw = df_client.simulate_post(
        "/api/lights",
        json={"test_no": "LT-HTTP-STEALTH", "lot_no": LOT, "hours": 4, "grade": 1.0, "status": "未测"},
        headers=df_auth_headers,
    )
    assert raw.status_code == 400
    assert "皂洗" in raw.json["detail"]


def test_a07_observer_cannot_open(df_client, df_observer_headers):
    """观察员只读：开窗写口 403。"""
    resp = df_client.simulate_post(
        "/api/lights/open",
        json={"lot_no": "LOT-靛蓝07", "form": FORM},
        headers=df_observer_headers,
    )
    assert resp.status_code == 403
