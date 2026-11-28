from __future__ import annotations

import os
import tempfile
from pathlib import Path

# 必须在 import app.* 之前钉住库路径，app.config 在导入时读环境变量。
_TMP = Path(tempfile.mkdtemp(prefix="slotflash-test-"))
os.environ["SLOTFLASH_DB"] = str(_TMP / "slotflash.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def _seed_template() -> bytes:
    """建一次种子库，存成字节模板；每个用例只做文件拷贝，省掉重复建表/落种子。"""
    from app.config import DB_PATH
    from app.db import connect, init_schema
    from app.seed import seed_if_empty

    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()
    seed_if_empty()

    # 把 WAL 内容并回主库，模板只需主文件。
    conn = connect()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    data = Path(DB_PATH).read_bytes()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()
    return data


def _reset_db(template: bytes) -> None:
    from app.config import DB_PATH

    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()
    Path(DB_PATH).write_bytes(template)


@pytest.fixture()
def client(_seed_template) -> TestClient:
    _reset_db(_seed_template)
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def new_client():
    """并发夹具：每个线程/每个动作各自一个 TestClient，不共享会话。"""
    from app.main import app

    def _make() -> TestClient:
        return TestClient(app)

    return _make


@pytest.fixture()
def raw_db(_seed_template):
    from app.db import connect

    def _connect():
        return connect()

    return _connect
