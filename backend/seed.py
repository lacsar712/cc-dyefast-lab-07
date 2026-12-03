# -*- coding: utf-8 -*-
from __future__ import annotations
import json
from db import connect, ensure_db, now_iso

def seed_data() -> None:
    ensure_db()
    with connect() as conn:
        if conn.execute("SELECT COUNT(*) AS c FROM cloth_lot").fetchone()["c"]:
            return
        ts = now_iso()
        lots = [
            ("LOT-靛蓝07", "纯棉斜纹", 180.0, "已点收", "主样"),
            ("LOT-朱红12", "涤棉府绸", 120.0, "待点收", "湿重未核"),
            ("LOT-秋香03", "麻棉平纹", 150.0, "已点收", "日晒优先"),
            ("LOT-靛青19", "纯棉帆布", 220.0, "已点收", "摩擦严"),
            ("LOT-藕荷08", "人丝绉", 90.0, "待点收", "薄料"),
            ("LOT-玄青21", "纯棉纱卡", 200.0, "已点收", "皂洗严"),
        ]
        for lot, fab, gsm, st, note in lots:
            conn.execute(
                "INSERT INTO cloth_lot(lot_no, fabric, gsm, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (lot, fab, gsm, st, note, "seed", ts, ts),
            )
        recipes = [
            ("RC-靛蓝-A", "LOT-靛蓝07", "INDIGO-A", "定方"),
            ("RC-朱红-B", "LOT-朱红12", "RED-B", "试配"),
            ("RC-秋香-C", "LOT-秋香03", "OLIVE-C", "定方"),
            ("RC-靛青-D", "LOT-靛青19", "NAVY-D", "定方"),
        ]
        for rno, lot, dye, st in recipes:
            conn.execute(
                "INSERT INTO dye_recipe(recipe_no, lot_no, dye_code, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (rno, lot, dye, st, "seed", "seed", ts, ts),
            )
        pads = [
            ("PAD-01", "LOT-靛蓝07", "RC-靛蓝-A", 28.0, "已落布"),
            ("PAD-02", "LOT-秋香03", "RC-秋香-C", 24.0, "已落布"),
            ("PAD-03", "LOT-靛青19", "RC-靛青-D", 22.0, "轧染中"),
            ("PAD-04", "LOT-朱红12", "RC-朱红-B", 20.0, "待开"),
        ]
        for run, lot, rec, spd, st in pads:
            conn.execute(
                "INSERT INTO pad_run(run_no, lot_no, recipe_no, speed_mpm, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (run, lot, rec, spd, st, "seed", "seed", ts, ts),
            )
        conn.execute(
            "INSERT INTO wash_fast(test_no, lot_no, grade, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("WS-01", "LOT-靛蓝07", 4.0, "达标", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO wash_fast(test_no, lot_no, grade, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("WS-02", "LOT-秋香03", 2.5, "未达标", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO rub_fast(test_no, lot_no, dry_grade, wet_grade, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("RB-01", "LOT-靛蓝07", 4.0, 3.5, "达标", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO rub_fast(test_no, lot_no, dry_grade, wet_grade, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("RB-02", "LOT-靛青19", 0.0, 0.0, "未测", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO light_fast(test_no, lot_no, hours, grade, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("LT-01", "LOT-靛蓝07", 20.0, 4.0, "达标", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO light_fast(test_no, lot_no, hours, grade, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("LT-02", "LOT-秋香03", 20.0, 2.0, "未达标", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO delta_grade(grade_no, lot_no, de_cmc, rank, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("DG-01", "LOT-靛蓝07", 0.6, "A级", "已判", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO delta_grade(grade_no, lot_no, de_cmc, rank, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("DG-02", "LOT-秋香03", 2.8, "退染", "已判", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO shade_card(card_no, lot_no, grade_no, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("SC-靛蓝07", "LOT-靛蓝07", "DG-01", "已封样", "seed", "seed", ts, ts),
        )
        conn.execute(
            "INSERT INTO shade_card(card_no, lot_no, grade_no, status, note, actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("SC-秋香03", "LOT-秋香03", "DG-02", "草稿色卡", "seed", "seed", ts, ts),
        )
        # df_f07_wl：LOT-秋香03 皂洗 WS-02 未达标 —— 旁层账册落未达标角标归档，
        # 晒机函角标改走旁层；现行日晒开窗口凭 wash_svc 旗标硬拦。
        conn.execute(
            "INSERT INTO fastness_bypass_ledger"
            "(track, lot_no, event, kind, ref_no, form, reason, payload, actor, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "wash_light", "LOT-秋香03", "wash_badge", "wash_failed_badge", "WS-02", None,
                "皂洗未达标，禁止开日晒（种子角标归档）",
                json.dumps(
                    {"flag": "未达标", "wash_test_no": "WS-02", "wash_grade": 2.5, "status": "未达标"},
                    ensure_ascii=False,
                ),
                "seed", ts,
            ),
        )
        conn.commit()
