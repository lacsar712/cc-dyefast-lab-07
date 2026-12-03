# -*- coding: utf-8 -*-
"""df_f07_wl 共享夹具：每个用例独立临时库 + 种子（LOT-秋香03 皂洗未达标）。

db.DB_PATH 在 db 模块导入时按 DYEFAST_DATA 绑定一次，
这里通过 monkeypatch 模块全局把连接指向 tmp_path，保证用例间零污染。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def df_db(tmp_path, monkeypatch):
    import db

    data_dir = tmp_path / "df_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "dyefast.sqlite3"
    monkeypatch.setattr(db, "DATA_DIR", data_dir)
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.ensure_db()
    from seed import seed_data

    seed_data()
    return db


@pytest.fixture()
def df_auth_headers():
    """伪造 dispatcher 会话 Cookie（与 session_util 同一序列化器）。"""
    from session_util import COOKIE, _ser

    user = {"username": "dispatcher", "role": "dispatcher", "label": "染厂调度"}
    return {"Cookie": f"{COOKIE}={_ser.dumps({'user': user})}"}


@pytest.fixture()
def df_observer_headers():
    from session_util import COOKIE, _ser

    user = {"username": "observer", "role": "observer", "label": "观察员"}
    return {"Cookie": f"{COOKIE}={_ser.dumps({'user': user})}"}


@pytest.fixture()
def df_client(df_db):
    falcon = pytest.importorskip("falcon")
    from app_factory import create_app
    from falcon.testing import TestClient

    return TestClient(create_app())
