# -*- coding: utf-8 -*-
"""染程状态策略（纺织色牢度语义，非扣留/贯验）。"""
from __future__ import annotations
from typing import Any

ALLOWED_STATUS = {
    "cloth_lot": {"待点收", "已点收"},
    "dye_recipe": {"试配", "定方"},
    "pad_run": {"待开", "轧染中", "已落布"},
    "wash_fast": {"未测", "达标", "未达标"},
    "rub_fast": {"未测", "达标", "未达标"},
    "light_fast": {"未测", "达标", "未达标"},
    "delta_grade": {"待判", "已判"},
    "shade_card": {"草稿色卡", "已封样", "作废"},
}
RANKS = {"待定", "A级", "B级", "退染"}

# df_f07_wl：开日晒前必须择定的工程形态
LIGHT_FORMS = ["标准日晒", "加速日晒", "户外曝晒"]
LIGHT_WINDOW_OPEN = "日晒中"
LIGHT_WINDOW_CLOSED = "已闭窗"
# 日晒开窗拒因码（dye_gate / light_svc / 双请求脚本共用）
LIGHT_DENY_WASH_FAILED = "WASH_FAILED"
LIGHT_DENY_WASH_MISSING = "WASH_MISSING"
LIGHT_DENY_WASH_UNTESTED = "WASH_UNTESTED"
LIGHT_DENY_FORM_REQUIRED = "FORM_REQUIRED"
LIGHT_DENY_ALREADY_OPEN = "WINDOW_ALREADY_OPEN"


def validate_light_form(form: str) -> str:
    form = str(form or "").strip()
    if not form:
        raise ValueError("开日晒前须择定工程形态（标准日晒 / 加速日晒 / 户外曝晒）")
    if form not in LIGHT_FORMS:
        raise ValueError(f"工程形态非法：{form}；允许：{' / '.join(LIGHT_FORMS)}")
    return form

PAGE_HINTS = {
    "cloths": "待点收坯布不得挂定方配方。",
    "recipes": "试配可改；定方后才允许轧染开车。",
    "pads": "轧染中禁止三项牢度写入；已落布才可测。",
    "washes": "皂洗未测阻断色差判级。",
    "rubs": "摩擦未测阻断色差判级。",
    "lights": "皂洗未达标禁止开日晒；开窗须先择工程形态，同一坯布批不得双开叠份。",
    "grades": "退染不得封出厂色卡。",
    "cards": "草稿色卡不得冒充已封样对外。",
}

def validate_status(table: str, status: str) -> None:
    allowed = ALLOWED_STATUS.get(table)
    if not allowed:
        raise ValueError(f"未知表 {table}")
    if status not in allowed:
        raise ValueError(f"状态「{status}」非法，允许：{' / '.join(sorted(allowed))}")

def validate_rank(rank: str) -> None:
    if rank not in RANKS:
        raise ValueError("色差档只能是 待定 / A级 / B级 / 退染")

def transition_note(table: str, old: str, new: str) -> str:
    return f"{table} 从 {old} 改为 {new}；染程联读须重算。"

def seal_gate_text() -> list[str]:
    return [
        "坯布须已点收",
        "配方须定方",
        "轧染须已落布",
        "皂洗/摩擦/日晒均须达标",
        "色差须已判且非退染",
    ]

def policy_bundle() -> dict[str, Any]:
    return {
        "allowed_status": {k: sorted(v) for k, v in ALLOWED_STATUS.items()},
        "ranks": sorted(RANKS),
        "light_forms": LIGHT_FORMS,
        "light_window_status": [LIGHT_WINDOW_OPEN, LIGHT_WINDOW_CLOSED],
        "page_hints": [{"slug": k, "hint": v} for k, v in PAGE_HINTS.items()],
        "seal_gates": seal_gate_text(),
        "note": "本仓不使用扣留匣/齐套贯验/放行证语义；皂洗未达标只挡日晒开窗。",
    }
