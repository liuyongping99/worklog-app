# -*- coding: utf-8 -*-
"""杂胶增量批次独立进程复核：逐字段读回 2 条新增、34 条重复未变、表级 diff、命中率、探活。"""
import sqlite3
import os
import sys
from urllib.request import urlopen
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_zajiao import EXISTING, NEW

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = os.environ.get("ZAJIAO_BACKUP")
if not BAK or not os.path.exists(BAK):
    print("FAIL backup not set/exists:", BAK); sys.exit(2)
CAT = 26
IDS = [2124, 2125]

live = sqlite3.connect(DB)
bak = sqlite3.connect(BAK)

# 1) 逐字段读回新增行
COLS = ("product_id,product_code,product_name,category_id,specification,model,"
        "base_unit,aux_unit,conversion_rate,stock_quantity,aux_quantity,"
        "barcode,cost_price,preset_price,status")
print("=== 1. 新增行逐字段读回 ===")
for pid, r in zip(IDS, NEW):
    got = live.execute("SELECT %s FROM product WHERE product_id=?" % COLS, (pid,)).fetchone()
    exp = (pid, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
           None, r[7], r[8], None, None, None, 1)
    ok = got == exp
    print(pid, r[1], "OK" if ok else "MISMATCH")
    if not ok:
        print("  exp=", exp)
        print("  got=", got)
        sys.exit(2)

# 2) 34 条重复项在备份与现库逐字段一致（确认未被覆盖）
print("=== 2. 重复项未变核对 ===")
bad = 0
for line, code, name, spec in EXISTING:
    b = bak.execute("SELECT product_id,product_name,specification,stock_quantity,aux_quantity,"
                    "model,aux_unit FROM product WHERE product_code=? AND category_id=?",
                    (code, CAT)).fetchone()
    l = live.execute("SELECT product_id,product_name,specification,stock_quantity,aux_quantity,"
                     "model,aux_unit FROM product WHERE product_code=? AND category_id=?",
                     (code, CAT)).fetchone()
    if b != l:
        print("  CHANGED dup:", line, code, b, l); bad += 1
print("DUP UNCHANGED:", len(EXISTING) - bad, "/", len(EXISTING))
if bad:
    sys.exit(2)

# 3) 表级 diff（应仅 product +2）
print("=== 3. 表级计数 diff ===")
tabs = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diffs = []
for t in tabs:
    a = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    c = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != c:
        diffs.append((t, c, a))
        print("  ", t, c, "->", a, "(%+d)" % (a - c))
if diffs != [("product", 1769, 1771)]:
    print("FAIL unexpected diffs:", diffs); sys.exit(2)

# 4) 完整性/唯一性/FK
print("=== 4. 完整性 ===")
print("integrity=", live.execute("PRAGMA integrity_check").fetchone()[0])
print("total=", live.execute("SELECT COUNT(*) FROM product").fetchone()[0],
      "unique codes=", live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("node26=", live.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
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
