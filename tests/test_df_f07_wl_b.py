# -*- coding: utf-8 -*-
"""df_f07_wl_b · 失败测乙：日晒齐套灯不得把皂洗未达标涂成「可晒」。

联读旁证链：wash_svc 达标旗 → dye_gate 联读 → light_svc 齐套灯/看板/晒机函。
口径：
  - LOT-秋香03 的齐套灯必须是「禁晒」，ready=False，拒因含皂洗未达标；
  - 日晒读引用把「未达标拒因条」与「已开窗」拆成两行/两集，不得并成一行；
  - 晒机函的未达标角标走旁层账册角标轨，且与皂洗详情达标旗一致；
  - /api/dye/report 与 /api/lights/readiness、/board、/letter 同口径。
"""
from __future__ import annotations

import pytest

from services import dye_gate, light_svc, wash_svc

AUTUMN = "LOT-秋香03"
INDIGO = "LOT-靛蓝07"


def test_b01_readiness_lamp_autumn_is_forbidden(df_db):
    """齐套灯：皂洗未达标 → 禁晒，绝不能亮成可晒。"""
    lamp = dye_gate.light_readiness(AUTUMN)
    assert lamp["ready"] is False
    assert lamp["lamp"] == "禁晒"
    assert lamp["tone"] == "bad"
    assert lamp["wash_ok"] is False
    assert lamp["wash_flag"] == "未达标"
    assert "皂洗" in lamp["reason"] and "未达标" in lamp["reason"]
    # 灯上携带的皂洗详情与 wash_svc 达标旗同屏一致
    assert lamp["wash"]["status"] == "未达标"
    assert lamp["wash"]["test_no"] == "WS-02"


def test_b02_wash_gate_joint_read_corroboration(df_db):
    """dye_gate 联读旁证：wash_gate_for_light 给出稳定拒因码。"""
    g = dye_gate.wash_gate_for_light(AUTUMN)
    assert g["ok"] is False
    assert g["code"] == "WASH_FAILED"
    assert "皂洗未达标" in g["reason"]
    gw = dye_gate.light_window_gate(AUTUMN, form="标准日晒")
    assert gw["ok"] is False
    assert gw["code"] == "WASH_FAILED"

    ok = dye_gate.wash_gate_for_light(INDIGO)
    assert ok["ok"] is True and ok["code"] == ""


def test_b03_lamp_queue_does_not_paint_failed_as_ready(df_db):
    """齐套灯队列：秋香条目不得出现在可晒集合。"""
    queue = light_svc.lamp_queue()
    by_lot = {item["lot_no"]: item for item in queue}
    assert AUTUMN in by_lot
    autumn_lamp = by_lot[AUTUMN]
    assert autumn_lamp["ready"] is False
    assert autumn_lamp["lamp"] != "可晒"
    assert INDIGO in by_lot
    assert by_lot[INDIGO]["ready"] is True


def test_b04_board_splits_blocked_and_opened_into_separate_rows(df_db):
    """定档后日晒读引用拆开「未达标」与「已开窗」，不得并成一行。"""
    # 秋香：一次被拦的偷开 → 拒因条
    with pytest.raises(ValueError):
        light_svc.open_window({"lot_no": AUTUMN, "form": "标准日晒"}, "晒机员乙")
    # 靛蓝：一次合法开窗 → 已开窗
    win = light_svc.open_window({"lot_no": INDIGO, "form": "标准日晒"}, "晒机员乙")

    board_all = light_svc.board()
    blocked = board_all["blocked"]
    opened = board_all["opened"]

    autumn_blocked = [r for r in blocked if r["lot_no"] == AUTUMN]
    autumn_opened = [w for w in opened if w["lot_no"] == AUTUMN]
    indigo_opened = [w for w in opened if w["lot_no"] == INDIGO]

    assert autumn_blocked, "日晒列表必须读到秋香的拒因条"
    assert autumn_blocked[0]["code"] == "WASH_FAILED"
    assert "皂洗" in autumn_blocked[0]["reason"]
    assert autumn_opened == [], "皂洗未达标批不得出现在已开窗集合"
    assert len(indigo_opened) == 1
    assert indigo_opened[0]["window_no"] == win["window_no"]

    # 两类条目结构不同、绝不并成一行：拒因条带 code/reason，开窗条带 window_no/form
    assert all("code" in r and "reason" in r for r in blocked)
    assert all("window_no" in w and "form" in w for w in opened)
    merged = [r for r in blocked if r.get("window_no") and r.get("status") == "日晒中"]
    assert merged == []


def test_b05_light_letter_badge_routes_through_bypass_track(df_db):
    """晒机函改走旁层未达标角标：角标取自旁路账册，旗标与皂洗详情一致。"""
    from services import bypass_ledger

    letter = light_svc.light_letter(AUTUMN)
    assert letter["directive"] == "forbid"
    assert letter["tone"] == "bad"
    assert "未达标" in letter["badge"]
    assert letter["wash_flag"] == "未达标"

    badge = bypass_ledger.wash_failed_badge(AUTUMN)
    assert badge is not None
    assert badge["flag"] == "未达标"
    assert letter["badge_track"]["id"] == badge["id"]

    # 皂洗详情对达标旗
    assert wash_svc.wash_flag(AUTUMN)["flag"] == letter["wash_flag"] == badge["flag"]

    # 达标批晒机函为可开/日晒中，角标不涂红
    ok_letter = light_svc.light_letter(INDIGO)
    assert ok_letter["directive"] in ("may_open", "window_open")
    assert ok_letter["tone"] in ("ok", "warn")


def test_b06_report_and_http_lamp_endpoints_agree(df_client, df_auth_headers):
    """联读报告与日晒三个只读口同口径（页面同屏核的数据来源）。"""
    report = df_client.simulate_get(
        f"/api/dye/report/{AUTUMN}", headers=df_auth_headers
    ).json
    assert report["light_open"]["ready"] is False
    assert report["light_open"]["lamp"] == "禁晒"

    ready = df_client.simulate_get(
        f"/api/lights/readiness?lot_no={AUTUMN}", headers=df_auth_headers
    )
    assert ready.status_code == 200
    assert ready.json["ready"] is False
    assert ready.json["lamp"] == "禁晒"

    board = df_client.simulate_get(
        "/api/lights/board", headers=df_auth_headers
    ).json
    assert "opened" in board and "blocked" in board

    letter = df_client.simulate_get(
        f"/api/lights/letter?lot_no={AUTUMN}", headers=df_auth_headers
    )
    assert letter.status_code == 200
    assert letter.json["directive"] == "forbid"
    assert "未达标" in letter.json["badge"]


def test_b07_stage_matrix_cross_table_excludes_autumn_from_light_ok(df_db):
    """跨表联剔：八工序矩阵中秋香皂洗/日晒均不达标，封卡仍被拒。"""
    matrix = {row["stage"]: row for row in dye_gate.stage_matrix(AUTUMN)}
    assert matrix["皂洗牢度"]["ok"] is False
    assert matrix["皂洗牢度"]["status"] == "未达标"
    assert dye_gate.can_seal_card(AUTUMN)["ok"] is False
    bundle = dye_gate.fastness_bundle(AUTUMN)
    assert "皂洗" in bundle["failed"]
    assert bundle["all_ok"] is False
