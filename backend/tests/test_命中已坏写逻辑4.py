# -*- coding: utf-8 -*-
"""
纸面夹具：命中已坏写逻辑4

钉死的那条缝——
现有路径命中已坏就迁写成功（听新号），与“听旧号必须失败”对不上。
本夹具对【听旧号】【听新号】两种听法各跑全套，逐条对拍：
  读写页回执 / 映射 / 盘面 / 备块 / 迁迹 / 核读，同一刷新口径。

硬规矩（见说明）：
  - 写前把备块空闲数抄进【命中记1】，回执后空闲差只允许 0 或 1，且与听法绑定；
    禁止空闲减 1 却回执失败（错账）。
  - 听旧号：成功回执不得出现新备块；映射、备块池、迁迹、代次全不动；盘面物4仍已坏。
  - 听新号：必须写到空闲备块，映射改指新号对齐+1代；不得在映射已迁后还回执失败。
  - 旁证2甲只许出现在逻辑号2的迁迹，不得窜进逻辑号4。
  - 命中乙字节长度固定，读出逐字比对，不得截断。
  - 介质当前卡名不得被这次写入改成副卡。
  - 零备块失败另立夹具，不得冒充听旧号失败。
"""
from __future__ import annotations

import pytest

from app.db import connect

# 固定字节，长度固定，读出比对不得截断
PAYLOAD = "命中乙字节"
LBA = 4
MAIN = "主存卡"
SIDE = "副卡"


# --------------------------------------------------------------------------
# 纸面对拍工具：命中记1 与本夹具同袋保存，写前抄录、回执后对拍，禁止事后补记
# --------------------------------------------------------------------------
class 命中记:
    """写前快照 + 回执后对拍，所有差值在同一袋内当场算清。"""

    def __init__(self, client):
        self.client = client
        self.spare_before = self._spare_free()
        self.trail_before = self._trail_count()
        self.map_before = self._map(LBA)
        self.gen_before = self.map_before["generation"]

    def _spare_free(self) -> int:
        rows = self.client.get("/api/备块").json()
        return sum(1 for r in rows if r["kind"] == "备用")

    def _trail_count(self) -> int:
        return len(self.client.get("/api/迁迹").json())

    def _map(self, lba: int) -> dict:
        for r in self.client.get("/api/映射").json():
            if r["lba"] == lba:
                return r
        raise AssertionError(f"逻辑号{lba}不在映射册")

    def _block(self, phys: int) -> dict:
        for r in self.client.get("/api/盘面").json():
            if r["phys_no"] == phys:
                return r
        raise AssertionError(f"物理块{phys}不在盘面")

    def 对拍(self, 听法: str, resp, 新备号: int | None):
        assert 听法 in ("听旧号", "听新号")
        spare_after = self._spare_free()
        trail_after = self._trail_count()
        map_after = self._map(LBA)
        spare_delta = self.spare_before - spare_after
        trail_delta = trail_after - self.trail_before

        if 听法 == "听旧号":
            # 本笔必败
            assert resp.status_code == 409, f"听旧号命中已坏必须失败，实得 {resp.status_code}"
            # 失败不得占用备块：空闲差只能是 0
            assert spare_delta == 0, f"听旧号失败却占用备块，空闲差={spare_delta}（错账）"
            # 失败不得产生迁迹
            assert trail_delta == 0, f"听旧号失败却多了 {trail_delta} 条迁迹"
            # 映射不动：物理号、代次、对齐都回到写前
            assert map_after["phys_no"] == LBA, "听旧号失败后映射物理号被改"
            assert map_after["generation"] == self.gen_before, "听旧号失败后代次被加"
            assert map_after["align"] == self.map_before["align"]
            # 成功回执不得出现新备块
            assert 新备号 is None
            # 盘面物4仍是已坏，坏块文案仍在
            assert self._block(LBA)["kind"] == "已坏", "听旧号失败后物4不再是已坏"
        else:
            # 本笔必成功，且落到空闲备块
            assert resp.status_code == 200, f"听新号必须成功，实得 {resp.status_code} {resp.text}"
            body = resp.json()
            assert body["phys_no"] == 新备号, "回执物理号与所分新备块对不上"
            assert body["kind"] == "在用" and body["align"] == "对齐"
            assert body["payload"] == PAYLOAD, "命中乙字节回执被截断或改写"
            # 成功必须恰好占用一块备块：空闲差只能是 1
            assert spare_delta == 1, f"听新号成功空闲差应为1，实得 {spare_delta}"
            # 恰好一条迁写迁迹
            assert trail_delta == 1, f"听新号成功应只多1条迁迹，实得 {trail_delta}"
            # 映射改指新号、对齐、代次 +1
            assert map_after["phys_no"] == 新备号, "映射未改指新备块"
            assert map_after["align"] == "对齐"
            assert map_after["generation"] == self.gen_before + 1, "迁写代次未+1"
            # 旧坏块不再被本逻辑号对齐挂着，且仍是已坏
            assert self._block(LBA)["kind"] == "已坏"
        return {"spare_delta": spare_delta, "trail_delta": trail_delta}


def 设听法(client, 听法: str):
    r = client.post("/api/块规", json={"bad_write": 听法})
    assert r.status_code == 200, r.text
    assert r.json()["bad_write"] == 听法


def 备坏物4(client) -> int:
    """前置：确认物4已坏且映射仍指4。返回写前映射物理号。"""
    r = client.post("/api/坏块/标记", json={"phys_no": LBA})
    assert r.status_code == 200, r.text
    m = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    assert m["phys_no"] == LBA, "前置不成立：映射没有仍指物4"
    face = next(x for x in client.get("/api/盘面").json() if x["phys_no"] == LBA)
    assert face["kind"] == "已坏", "前置不成立：物4未置为已坏"
    return m["phys_no"]


def 写逻辑4(client):
    return client.post("/api/读写/写入", json={"lba": LBA, "payload": PAYLOAD})


def 取新备号(client):
    spares = [r for r in client.get("/api/备块").json() if r["kind"] == "备用"]
    return min(r["phys_no"] for r in spares) if spares else None


def 当前卡名(client) -> str:
    return client.get("/api/介质/当前").json()["name"]


def 空闲备块(client):
    return [r for r in client.get("/api/备块").json() if r["kind"] == "备用"]


def 排空备块到(client, 目标空闲: int):
    """通过置坏数据块并迁写，逐块吃掉备块，直到空闲数 == 目标。调用前须已切听新号。"""
    lba = 5
    while len(空闲备块(client)) > 目标空闲:
        client.post("/api/坏块/标记", json={"phys_no": lba})
        rr = client.post("/api/读写/写入", json={"lba": lba, "payload": f"耗{lba}"})
        assert rr.status_code == 200, rr.text
        lba += 1
    assert len(空闲备块(client)) == 目标空闲


# --------------------------------------------------------------------------
# 主走查：两种听法各跑全套对拍
# --------------------------------------------------------------------------
@pytest.mark.parametrize("听法", ["听旧号", "听新号"])
def test_命中已坏写逻辑4_全套对拍(client, 听法):
    备坏物4(client)
    设听法(client, 听法)
    记 = 命中记(client)  # 写前把空闲数、迁迹数、映射、代次抄进命中记1

    新备号 = 取新备号(client)  # 听新号时按最小空闲号预期落点；听旧号不允许出现
    resp = 写逻辑4(client)

    记.对拍(听法, resp, 新备号 if 听法 == "听新号" else None)


def test_听旧号_失败后映射备块迁迹全不动(client):
    备坏物4(client)
    设听法(client, "听旧号")
    map_before = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    记 = 命中记(client)

    resp = 写逻辑4(client)

    记.对拍("听旧号", resp, None)
    map_after = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    assert map_after == map_before, "听旧号失败后整行映射被改动"


def test_听新号_读出与映射同一刷新对上落点(client):
    备坏物4(client)
    设听法(client, "听新号")
    写resp = 写逻辑4(client)
    assert 写resp.status_code == 200
    落点 = 写resp.json()["phys_no"]

    # 同一刷新：读出、映射、盘面落点必须一致
    读 = client.post("/api/读写/读出", json={"lba": LBA}).json()
    映 = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    assert 读["phys_no"] == 映["phys_no"] == 落点, "读出与映射未在同一口径对上物理号"
    assert 读["payload"] == PAYLOAD, "命中乙字节读出被截断"
    assert 读["align"] == "对齐"


def test_听旧号_读出不得出现命中乙落在新备块(client):
    备坏物4(client)
    设听法(client, "听旧号")
    resp = 写逻辑4(client)
    assert resp.status_code == 409

    读 = client.post("/api/读写/读出", json={"lba": LBA}).json()
    # 仍指旧坏号4，新字节不得落在任何备块上
    assert 读["phys_no"] == LBA
    assert 读["kind"] == "已坏"
    assert 读["payload"] != PAYLOAD, "听旧号拒写后，命中乙字节不得出现在盘上"
    for r in client.get("/api/备块").json():
        assert r["payload"] != PAYLOAD, "命中乙字节窜进了备块"


# --------------------------------------------------------------------------
# 已经迁走过的逻辑号2再写，不得误伤；旁证2甲不得窜进逻辑号4迁迹
# --------------------------------------------------------------------------
def test_逻辑号2已迁走_再写不误伤_旁证隔离(client):
    设听法(client, "听新号")
    # 先把逻辑号2命中已坏迁走一次，旁证串“旁证2甲”只属于逻辑号2
    client.post("/api/坏块/标记", json={"phys_no": 2})
    r2 = client.post("/api/读写/写入", json={"lba": 2, "payload": "旁证2甲"})
    assert r2.status_code == 200
    新号2 = r2.json()["phys_no"]

    # 逻辑号2再写一次（此时映射已不在坏块上，属正常直写/再迁），不得误伤逻辑号4
    r2b = client.post("/api/读写/写入", json={"lba": 2, "payload": "旁证2甲二"})
    assert r2b.status_code == 200

    # 现在置坏物4并对逻辑号4走听旧号
    备坏物4(client)
    设听法(client, "听旧号")
    resp = 写逻辑4(client)
    assert resp.status_code == 409

    # 逻辑号4的迁迹里不得出现旁证2甲，也不得出现逻辑号2的任何事件
    迁迹4 = [e for e in client.get("/api/迁迹").json() if e.get("lba") == LBA]
    for e in 迁迹4:
        assert "旁证2甲" not in (e.get("detail") or ""), "旁证2甲窜进逻辑号4迁迹"
    assert all(e.get("lba") != 2 for e in 迁迹4), "逻辑号2事件窜进逻辑号4迁迹"

    # 逻辑号2映射仍指向它自己的新号，未被逻辑号4牵连
    映2 = next(x for x in client.get("/api/映射").json() if x["lba"] == 2)
    assert 映2["phys_no"] == r2b.json()["phys_no"]
    assert 新号2 != LBA


# --------------------------------------------------------------------------
# 备块只剩一块时，再跑同一听法，形状不变
# --------------------------------------------------------------------------
@pytest.mark.parametrize("听法", ["听旧号", "听新号"])
def test_备块只剩一块_同听法形状不变(client, 听法):
    设听法(client, "听新号")
    排空备块到(client, 1)  # 动态吃到只剩1块空闲，不依赖固定备块总数

    备坏物4(client)
    设听法(client, 听法)
    记 = 命中记(client)
    独苗 = 空闲备块(client)[0]["phys_no"]
    resp = 写逻辑4(client)
    记.对拍(听法, resp, 独苗 if 听法 == "听新号" else None)


# --------------------------------------------------------------------------
# 半截水位命中半2失败：整笔回退，映射回到写前，物4仍已坏
# （cut 是失败注入，失败后不得留下持久错位）
# --------------------------------------------------------------------------
def test_半截水位命中_失败整笔回退_物4仍已坏(client):
    备坏物4(client)
    设听法(client, "听新号")  # 即便允许迁写，半截注入也必须整笔失败回退
    map_before = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    spare_before = sum(1 for r in client.get("/api/备块").json() if r["kind"] == "备用")
    trail_before = len(client.get("/api/迁迹").json())

    resp = client.post("/api/读写/半截", json={"lba": LBA, "payload": PAYLOAD})
    assert resp.status_code == 409, f"半截水位必须失败回退，实得 {resp.status_code}"

    # 映射回到写前
    map_after = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    assert map_after["phys_no"] == map_before["phys_no"] == LBA
    assert map_after["generation"] == map_before["generation"]
    assert map_after["align"] == map_before["align"]
    # 物4仍已坏
    face4 = next(x for x in client.get("/api/盘面").json() if x["phys_no"] == LBA)
    assert face4["kind"] == "已坏"
    # 备块、迁迹都不得被这次失败占用/新增
    spare_after = sum(1 for r in client.get("/api/备块").json() if r["kind"] == "备用")
    assert spare_after == spare_before, "半截失败却占用了备块"
    assert len(client.get("/api/迁迹").json()) == trail_before, "半截失败却新增迁迹"
    # 不得留下持久错位（在途为空）
    assert client.get("/api/在途").json() == [], "半截失败回退后仍残留错位在途"


# --------------------------------------------------------------------------
# 连续写两次逻辑号4，第二次仍只贯彻同一种听法，不得一成一败各听一侧
# --------------------------------------------------------------------------
@pytest.mark.parametrize("听法", ["听旧号", "听新号"])
def test_连续写两次逻辑4_同听法不换边(client, 听法):
    备坏物4(client)
    设听法(client, 听法)

    r1 = 写逻辑4(client)
    r2 = 写逻辑4(client)

    if 听法 == "听旧号":
        assert r1.status_code == 409 and r2.status_code == 409, "听旧号两次都必须失败"
        m = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
        assert m["phys_no"] == LBA  # 始终没迁
    else:
        assert r1.status_code == 200, "听新号第一次必须成功"
        # 第一次已迁到好块且对齐；第二次映射已不挂坏块，按正常写成功，不得退回失败口径
        assert r2.status_code == 200, f"听新号第二次不得反成失败：{r2.text}"
        m = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
        assert m["phys_no"] == r1.json()["phys_no"]
        assert m["align"] == "对齐"


# --------------------------------------------------------------------------
# 核读投影物理号必须跟映射页同一口径，不得单独另说一套旧号成功
# --------------------------------------------------------------------------
@pytest.mark.parametrize("听法", ["听旧号", "听新号"])
def test_核读投影与映射同格(client, 听法):
    备坏物4(client)
    设听法(client, 听法)
    resp = 写逻辑4(client)
    assert resp.status_code == (409 if 听法 == "听旧号" else 200)

    client.post("/api/核读/刷新")
    映 = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    投影4 = [p for p in client.get("/api/核读").json() if p.get("ref_id") == LBA]
    assert 投影4, "核读缺少逻辑号4投影"
    for p in 投影4:
        assert f"物{映['phys_no']}" in p["projection"], "核读投影物理号与映射页不同口径"
    # 听旧号映射仍指4：投影不得说成已落到新备块
    if 听法 == "听旧号":
        assert all("物4" in p["projection"] for p in 投影4)


# --------------------------------------------------------------------------
# 副卡同逻辑号不被带走；介质当前卡名不得被改成副卡
# --------------------------------------------------------------------------
def test_副卡同逻辑号不被带走_卡名不变(client):
    # 取副卡 media_id 与它逻辑号4的写前落点
    介质 = {m["name"]: m for m in client.get("/api/介质").json()}
    副id = 介质[SIDE]["id"]
    assert 当前卡名(client) == MAIN

    # 直连库读副卡逻辑号4写前状态（不经 active 卡切换）
    with connect() as conn:
        before = conn.execute(
            "SELECT phys_no, generation FROM map_rows WHERE media_id=? AND lba=?", (副id, LBA)
        ).fetchone()
        before = dict(before)

    备坏物4(client)
    设听法(client, "听旧号")
    resp = 写逻辑4(client)
    assert resp.status_code == 409

    with connect() as conn:
        after = conn.execute(
            "SELECT phys_no, generation FROM map_rows WHERE media_id=? AND lba=?", (副id, LBA)
        ).fetchone()
        after = dict(after)
    assert after == before, "副卡同逻辑号被主存卡这次写入带走"
    assert 当前卡名(client) == MAIN, "当前卡名被改成了副卡"


# --------------------------------------------------------------------------
# 只读不写时映射不变
# --------------------------------------------------------------------------
def test_只读不写_映射不变(client):
    备坏物4(client)
    before = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    client.post("/api/读写/读出", json={"lba": LBA})
    client.post("/api/读写/读回", json={"lba": LBA})
    after = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    assert after == before, "只读动作改动了映射"


# --------------------------------------------------------------------------
# 零备块失败另夹具：耗尽是“备块已尽”，不得冒充听旧号失败
# --------------------------------------------------------------------------
def test_零备块失败_不冒充听旧号(client):
    设听法(client, "听新号")  # 关键：听法本身允许迁写，失败只可能来自备块耗尽
    排空备块到(client, 0)
    assert 空闲备块(client) == []

    备坏物4(client)
    记 = 命中记(client)
    resp = 写逻辑4(client)
    assert resp.status_code == 409
    assert "备块已尽" in resp.json()["detail"], "零备块失败必须报备块已尽，不得冒充听旧号"
    # 耗尽失败同样不得改映射、不得新增迁迹
    记.对拍("听旧号", resp, None)  # 失败侧账形与听旧号一致：空闲差0、映射不动、物4仍已坏
    m = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)
    assert m["phys_no"] == LBA


# --------------------------------------------------------------------------
# 缺写入钮对拍先红：写入端点契约必须在；策略列必须经块规端到端可切
# --------------------------------------------------------------------------
def test_写入钮与策略契约(client):
    # 前端 Io 页“写入”钮打 /api/读写/写入，端点必须存在且接收 lba+payload
    r = client.post("/api/读写/写入", json={"lba": 0, "payload": "契约"})
    assert r.status_code == 200, r.text
    # 坏块写入策略列端到端可读、可切、非法值被拒
    assert client.get("/api/块规").json()["bad_write"] == "听旧号"
    assert client.post("/api/块规", json={"bad_write": "听新号"}).json()["bad_write"] == "听新号"
    bad = client.post("/api/块规", json={"bad_write": "乱写"})
    assert bad.status_code == 400


# --------------------------------------------------------------------------
# 拉起后映射代次与迁迹仍在（重启持久化）
# --------------------------------------------------------------------------
@pytest.mark.parametrize("听法", ["听新号", "听旧号"])
def test_重启拉起_代次与迁迹仍在(client, tmp_path, monkeypatch, 听法):
    import app.db as db_mod

    备坏物4(client)
    设听法(client, 听法)
    代前 = next(x for x in client.get("/api/映射").json() if x["lba"] == LBA)["generation"]
    resp = 写逻辑4(client)

    # 模拟重新拉起：新 TestClient 指向同一个库文件，重新播种（空库才播，故不重置）
    monkeypatch.setattr(db_mod, "DB_PATH", db_mod.DB_PATH)  # 同一库路径
    from fastapi.testclient import TestClient
    from app.main import app
    from app.seed import seed_if_empty

    seed_if_empty()
    with TestClient(app) as c2:
        映 = next(x for x in c2.get("/api/映射").json() if x["lba"] == LBA)
        if 听法 == "听新号":
            assert resp.status_code == 200
            assert 映["generation"] == 代前 + 1, "重启后迁写代次丢失"
            迹 = [e for e in c2.get("/api/迁迹").json() if e.get("lba") == LBA]
            assert any(e["kind"] == "迁写" for e in 迹), "重启后迁迹丢失"
        else:
            assert resp.status_code == 409
            assert 映["generation"] == 代前, "听旧号拒写不应改代次，重启后口径变了"
