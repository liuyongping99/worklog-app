# -*- coding: utf-8 -*-
"""胶通增量批次独立进程复核：逐字段读回 15 条、表级 diff、命中率、探活。"""
import sqlite3
import os
import sys
from urllib.request import urlopen
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_jiaotong import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = os.environ.get("JIAOTONG_BACKUP")
if not BAK or not os.path.exists(BAK):
    print("FAIL backup not set/exists:", BAK); sys.exit(2)
CAT = 76
IDS = list(range(2126, 2140 + 1))

live = sqlite3.connect(DB)
bak = sqlite3.connect(BAK)

# 1) 逐字段读回新增行
COLS = ("product_id,product_code,product_name,category_id,specification,model,"
        "base_unit,aux_unit,conversion_rate,stock_quantity,aux_quantity,"
        "barcode,cost_price,preset_price,status")
print("=== 1. 新增行逐字段读回 ===")
bad = 0
for pid, r in zip(IDS, ROWS):
    got = live.execute("SELECT %s FROM product WHERE product_id=?" % COLS, (pid,)).fetchone()
    exp = (pid, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
           None, r[7], r[8], None, None, None, 1)
    if got != exp:
        print(pid, r[1], "MISMATCH", "\n  exp=", exp, "\n  got=", got); bad += 1
print("READBACK:", len(ROWS) - bad, "/", len(ROWS), "OK")
if bad:
    sys.exit(2)

# 2) 节点编号集合 == 截图编号集合（双断言）
db_codes = sorted(x[0] for x in live.execute(
    "SELECT product_code FROM product WHERE category_id=?", (CAT,)))
img_codes = sorted(r[1] for r in ROWS)
print("=== 2. 编号集合 ===")
print("db  =", db_codes)
print("img =", img_codes)
if db_codes != img_codes:
    print("FAIL code set mismatch"); sys.exit(2)

# 3) 表级 diff（应仅 product +15）
print("=== 3. 表级计数 diff ===")
tabs = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diffs = []
for t in tabs:
    a = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    c = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != c:
        diffs.append((t, c, a))
        print("  ", t, c, "->", a, "(%+d)" % (a - c))
if diffs != [("product", 1771, 1786)]:
    print("FAIL unexpected diffs:", diffs); sys.exit(2)

# 4) 完整性/唯一性/FK
print("=== 4. 完整性 ===")
print("integrity=", live.execute("PRAGMA integrity_check").fetchone()[0])
print("total=", live.execute("SELECT COUNT(*) FROM product").fetchone()[0],
      "unique codes=", live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("node76=", live.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
fk = live.execute("PRAGMA foreign_key_check").fetchall()
print("fk violations=", len(fk), "(baseline 5)")

# 5) 命中率
def norm(n):
    return (n or "").replace(" ", "").replace("\u3000", "")
def hit(conn):
    exact, nm = {}, {}
    for code, name, spec in conn.execute("SELECT product_code,product_name,specification FROM product"):
        code = code or ""
        if not code:
            continue
        name, spec = name or "", spec or ""
        exact.setdefault((name, spec), code)
        nm.setdefault((norm(name), spec), code)
    def match(name, spec):
        if not name:
            return ""
        spec = (spec or "").strip()
        code = exact.get((name, spec)) or exact.get((name, ""))
        if code:
            return code
        if spec:
            return nm.get((norm(name), spec)) or nm.get((norm(name), "")) or ""
        return ""
    out = {}
    for tbl in ("shipping_records", "inbound_records", "loading_order_records"):
        out[tbl] = sum(1 for nm2, sp in conn.execute(
            "SELECT product_name,specification FROM %s" % tbl) if match(nm2, sp))
    return out
print("=== 5. 命中率 ===")
print("bak =", hit(bak))
print("live=", hit(live))

# 6) 页面探活
print("=== 6. 探活 ===")
for p in ("login", "products", "shipping-records", "inbound-records", "loading-orders"):
    try:
        code = urlopen("http://127.0.0.1:5050/%s" % p, timeout=5).status
    except Exception as e:
        code = "ERR:%s" % e
    print(" ", p, code)
print("VERIFY OK")
