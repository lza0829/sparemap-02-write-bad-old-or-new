from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # 每个用例一只独立临时库，绝不碰工程默认 data/sparemap.db
    import app.db as db_mod

    db_file = tmp_path / "命中已坏写逻辑4.db"
    monkeypatch.setattr(db_mod, "DB_PATH", db_file)

    # 首次 import app.main 会触发 seed_if_empty；此时 DB_PATH 已指向临时库
    from app.main import app
    from app.seed import seed_if_empty

    seed_if_empty()  # 后续用例换了新临时库：空库则重新播种

    with TestClient(app) as c:
        yield c
