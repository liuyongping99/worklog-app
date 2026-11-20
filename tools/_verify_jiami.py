# -*- coding: utf-8 -*-
"""加密珍珠棉：独立进程复核（表级 diff + 逐字段读回 + 编号集合双断言）。"""
import sqlite3
import os
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_jiami import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 178
bak = os.environ.get("JIAMI_BACKUP")
if not bak or not os.path.exists(bak):
    print("FAIL backup env missing/invalid:", bak); sys.exit(2)

live = sqlite3.connect(DB)
old = sqlite3.connect(bak)
print("=" * 70)
print("1. 表级计数 diff")
tabs = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diffs = []
for t in tabs:
    a = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = old.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != b:
        diffs.append((t, b, a))
        print("  ", t, b, "->", a)
print("  diffs=", diffs)
assert diffs == [("product", 1794, 1807)], "unexpected table diffs"

print("2. 逐字段读回")
cols = ("product_id,product_code,product_name,category_id,specification,model,"
        "base_unit,aux_unit,stock_quantity,aux_quantity")
ok = 0
for r in ROWS:
    got = live.execute(
        "SELECT " + cols + " FROM product WHERE product_code=?", (r[1],)).fetchall()
    assert len(got) == 1, "code %s count %d" % (r[1], len(got))
    g = got[0]
    exp = (g[0], r[1], r[2], CAT, r[3], r[4], r[5], r[6], r[7], r[8])
    if tuple(g) != exp:
        print("  MISMATCH", r[1]); print("   got ", tuple(g)); print("   exp ", exp); sys.exit(4)
    print("  OK", r[1], "|", r[3], "|", r[4], "|", r[6])
    ok += 1
print("  readback=", ok, "/", len(ROWS))

print("3. 编号集合 / 完整性")
codes = sorted(x[0] for x in live.execute(
    "SELECT product_code FROM product WHERE category_id=?", (CAT,)))
expect = ["050104%02d" % i for i in range(1, 14)]
print("  node codes=", codes)
assert codes == expect, "node code set mismatch"
print("  total=", live.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("  distinct codes=", live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("  integrity=", live.execute("PRAGMA integrity_check").fetchone()[0])
print("  fk_violations=", len(live.execute("PRAGMA foreign_key_check").fetchall()))
print("VERIFY OK")
