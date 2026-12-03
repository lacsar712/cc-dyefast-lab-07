#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_df_washlight_07 · df_f07_wl 并发双请求抢窗脚本。

围绕 LOT-秋香03（皂洗 WS-02 未达标）与 LOT-靛蓝07（皂洗 WS-01 达标）：

  场景甲（未达标偷晒）：两名晒机员对 LOT-秋香03 同时 POST /api/lights/open，
      必须双双被 WASH_FAILED 拒回；light_fast 正式列本批仍只有种子 LT-02（零增）；
      拒因留在日晒条 / 旁路账册。
  场景乙（争用抢窗）：两名晒机员对 LOT-靛蓝07 同时开窗，
      必须恰好一成（200, ok=true）一拒（409, WINDOW_ALREADY_OPEN）；
      /api/lights/board 中该批「已开窗」恰好 1 条「日晒中」，绝不叠成双份。

跑法：
  python race_df_washlight_07.py --in-process            # 自建临时库 + Waitress 本地起服
  python race_df_washlight_07.py --url http://127.0.0.1:13406   # 打已部署服务（compose 13406）

结尾打印 RACE_OK（全部 invariant 成立，退出码 0）或 RACE_FAIL（退出码 1）。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND = Path(__file__).resolve().parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

AUTUMN = "LOT-秋香03"   # 皂洗未达标
INDIGO = "LOT-靛蓝07"  # 皂洗达标，用于抢窗争用
FORM = "标准日晒"
USERNAME = os.environ.get("DF_RACE_USER", "dispatcher")
PASSWORD = os.environ.get("DF_RACE_PASS", "dyefast")


# ---------------- HTTP 小工具（stdlib，无第三方依赖） ----------------

def _request(method: str, url: str, body: dict | None = None,
             cookie: str | None = None, timeout: int = 30) -> tuple[int, dict, str]:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return resp.status, json.loads(raw), resp.headers.get("Set-Cookie", "") or ""
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8") if exc.fp else ""
        try:
            payload = json.loads(raw or "{}")
        except (ValueError, json.JSONDecodeError):
            payload = {"detail": raw or str(exc)}
        return exc.code, payload, (exc.headers.get("Set-Cookie", "") if exc.headers else "") or ""


def login(base: str) -> str:
    status, body, set_cookie = _request(
        "POST", f"{base}/api/login",
        {"username": USERNAME, "password": PASSWORD},
    )
    if status != 200 or not body.get("ok"):
        raise RuntimeError(f"登录失败 status={status} body={body}")
    for piece in set_cookie.split(","):
        if "dyefast_session=" in piece:
            return piece.strip().split(";")[0]
    # 某些环境下 headers.get 只给单个 Set-Cookie
    if set_cookie.startswith("dyefast_session="):
        return set_cookie.split(";")[0]
    raise RuntimeError("登录响应未携带 dyefast_session Cookie")


def wait_ready(base: str, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            status, _, _ = _request("GET", f"{base}/api/session", timeout=5)
            if status == 200:
                return
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(0.25)
    raise RuntimeError(f"服务未就绪：{last}")


# ---------------- 本地 in-process 服务 ----------------

def start_inprocess() -> tuple[str, str]:
    data_dir = tempfile.mkdtemp(prefix="df_race_washlight_")
    os.environ["DYEFAST_DATA"] = data_dir  # 须在 import db/app 前设置（本进程尚未导入）

    import waitress  # noqa: F401
    from app_factory import create_app
    from seed import seed_data

    seed_data()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    app = create_app()

    def _serve() -> None:
        from waitress import serve
        serve(app, host="127.0.0.1", port=port, threads=8, ident="df-race-washlight")

    thread = threading.Thread(target=_serve, name="df-race-waitress", daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    wait_ready(base)
    return base, data_dir


# ---------------- 并发场景 ----------------

def concurrent_open(base: str, cookie: str, lot: str,
                    actors: tuple[str, str] = ("晒机员甲", "晒机员乙")) -> list[dict]:
    """两名晒机员经 Barrier 同步后几乎同时发开窗请求。"""
    barrier = threading.Barrier(2)

    def one(actor: str) -> dict:
        barrier.wait(timeout=15)
        status, body, _ = _request(
            "POST", f"{base}/api/lights/open",
            {"lot_no": lot, "form": FORM, "actor": actor},
            cookie=cookie,
        )
        return {
            "actor": actor,
            "status": status,
            "ok": bool(body.get("ok")),
            "code": body.get("code") or (body.get("detail") and "HTTP_ERROR") or "",
            "detail": body.get("detail") or body.get("reason") or "",
            "window_no": (body.get("window") or {}).get("window_no"),
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(one, a) for a in actors]
        return [f.result(timeout=60) for f in futs]


def board_lot(base: str, cookie: str, lot: str) -> dict:
    _, body, _ = _request(
        "GET", f"{base}/api/lights/board?lot_no={urllib.parse.quote(lot)}", cookie=cookie
    )
    return body


def light_list_lot_count(base: str, cookie: str, lot: str) -> int:
    _, body, _ = _request("GET", f"{base}/api/lights", cookie=cookie)
    return len([r for r in body.get("items", []) if r.get("lot_no") == lot])


def run(base: str) -> tuple[bool, list[str]]:
    report: list[str] = []
    ok_all = True

    def check(name: str, cond: bool, detail: str) -> None:
        nonlocal ok_all
        report.append(f"[{'PASS' if cond else 'FAIL'}] {name} :: {detail}")
        if not cond:
            ok_all = False

    cookie = login(base)
    report.append(f"登录成功，cookie={cookie[:24]}… base={base}")

    # 场景甲：皂洗未达标偷开日晒 —— 双拒 + 正式列零增
    autumn_before = light_list_lot_count(base, cookie, AUTUMN)
    autumn_results = concurrent_open(base, cookie, AUTUMN)
    autumn_after = light_list_lot_count(base, cookie, AUTUMN)
    report.append("场景甲（秋香03 皂洗未达标）并发响应：" + json.dumps(autumn_results, ensure_ascii=False))
    check("甲-双请求均被 WASH_FAILED 拒回",
          all(r["status"] == 409 and r["code"] == "WASH_FAILED" for r in autumn_results),
          json.dumps(autumn_results, ensure_ascii=False))
    check("甲-日晒正式列 light_fast 零增", autumn_after == autumn_before == 1,
          f"before={autumn_before} after={autumn_after}（种子 LT-02 应为 1）")
    autumn_board = board_lot(base, cookie, AUTUMN)
    check("甲-看板已开窗集合为空", len(autumn_board.get("opened", [])) == 0,
          f"opened={len(autumn_board.get('opened', []))}")
    check("甲-拒因条留在日晒条",
          len(autumn_board.get("blocked", [])) >= 2
          and all("皂洗" in b.get("reason", "") and "未达标" in b.get("reason", "")
                  for b in autumn_board.get("blocked", [])),
          f"blocked={json.dumps(autumn_board.get('blocked', []), ensure_ascii=False)[:400]}")
    check("甲-旁路账册留有影子",
          len(autumn_board.get("shadows", [])) >= 2,
          f"shadows={len(autumn_board.get('shadows', []))}")

    # 场景乙：达标批双员抢窗 —— 一成一争用拒，现行窗唯一
    race_results = concurrent_open(base, cookie, INDIGO)
    report.append("场景乙（靛蓝07 达标）抢窗并发响应：" + json.dumps(race_results, ensure_ascii=False))
    wins = [r for r in race_results if r["status"] == 200 and r["ok"] and r["window_no"]]
    dupes = [r for r in race_results if r["status"] == 409 and r["code"] == "WINDOW_ALREADY_OPEN"]
    check("乙-恰好一人开窗成功", len(wins) == 1,
          f"wins={json.dumps(wins, ensure_ascii=False)}")
    check("乙-另一人收到 WINDOW_ALREADY_OPEN", len(dupes) == 1,
          f"dupes={json.dumps(dupes, ensure_ascii=False)}")
    indigo_board = board_lot(base, cookie, INDIGO)
    active = [w for w in indigo_board.get("opened", []) if w.get("status") == "日晒中"]
    check("乙-现行日晒中窗口唯一（不叠双份）", len(active) == 1,
          f"opened={json.dumps(indigo_board.get('opened', []), ensure_ascii=False)[:500]}")
    dup_strips = [b for b in indigo_board.get("blocked", []) if b.get("code") == "WINDOW_ALREADY_OPEN"]
    check("乙-争用拒因留在日晒条", len(dup_strips) == 1,
          f"blocked_codes={[b.get('code') for b in indigo_board.get('blocked', [])]}")
    # 两名晒机员都被如实记录（actor 透传在审计/响应链路；此处核对响应演员齐全）
    check("乙-两名晒机员同屏抢窗均有响应",
          {r["actor"] for r in race_results} == {"晒机员甲", "晒机员乙"},
          json.dumps([r["actor"] for r in race_results], ensure_ascii=False))

    return ok_all, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="df_f07_wl 并发双请求抢窗脚本")
    parser.add_argument("--url", default=None, help="已部署服务地址，如 http://127.0.0.1:13406")
    parser.add_argument("--in-process", action="store_true", help="脚本自建临时库并本地起 Waitress")
    args = parser.parse_args(argv)

    if args.url:
        base = args.url.rstrip("/")
        data_dir = None
        print(f"[race] 目标服务（HTTP 模式）：{base}")
    else:
        base, data_dir = start_inprocess()
        print(f"[race] 本地 in-process 服务：{base} 数据目录：{data_dir}")

    try:
        ok, report = run(base)
    except Exception as exc:  # noqa: BLE001
        print("\n".join(report if 'report' in locals() else []))
        print(f"[race] 脚本异常：{type(exc).__name__}: {exc}")
        print("RACE_FAIL")
        return 1

    print("\n================ race_df_washlight_07 验核报告 ================")
    print("\n".join(report))
    print("==============================================================")
    if ok:
        print("RACE_OK  皂洗未达标禁开日晒；同窗抢窗唯一，无双份日晒中。")
        return 0
    print("RACE_FAIL  存在未通过的并发 invariant，见上方 [FAIL]。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
