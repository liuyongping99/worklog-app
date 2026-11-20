# -*- coding: utf-8 -*-
"""备份 + 内存演练：B级潜水料 11 行 INSERT。"""
import os
import sqlite3
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_bjqianshui import ROWS

SRC = r"D:\WORKLOG-APP\worklog.db"
BAK_DIR = r"D:\BAK"
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
BAK = os.path.join(BAK_DIR, "worklog_%s.db" % stamp)
CAT = 173

s = sqlite3.connect(SRC); b = sqlite3.connect(BAK)
try:
    s.backup(b)
finally:
    b.close(); s.close()
a = sqlite3.connect(SRC); c = sqlite3.connect(BAK)
tables = [r[0] for r in a.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diff = [(t, a.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0],
         c.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]) for t in tables]
print("BACKUP:", BAK, os.path.getsize(BAK))
print("TABLE_DIFF:", [d for d in diff if d[1] != d[2]])
print("INTEGRITY:", a.execute("PRAGMA integrity_check").fetchone()[0], "/", c.execute("PRAGMA integrity_check").fetchone()[0])
a.close(); c.close()

src = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
mem = sqlite3.connect(":memory:")
src.backup(mem); src.close()
mem.row_factory = sqlite3.Row

assert mem.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] == 0
for r in ROWS:
    assert mem.execute("SELECT COUNT(*) FROM product WHERE product_code=?", (r[1],)).fetchone()[0] == 0

maxid = mem.execute("SELECT MAX(product_id) FROM product").fetchone()[0]
start = maxid + 1
print("NEW IDS:", start, "..", start + len(ROWS) - 1)

SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
mem.execute("PRAGMA foreign_keys=OFF")
mem.execute("BEGIN IMMEDIATE")
for i, r in enumerate(ROWS):
    mem.execute(SQL, (start + i, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                      None, r[7], r[8], None, None, None, 1))
mem.execute("COMMIT")

print("=" * 76)
print("DRILL:")
print("  node:", mem.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
print("  total:", mem.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("  unique codes:", mem.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("  integrity:", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("  FK:", mem.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])
for r in mem.execute(
    "SELECT product_id, product_code, product_name, specification, model, base_unit, aux_unit, "
    "stock_quantity, aux_quantity, status FROM product WHERE category_id=? ORDER BY product_id", (CAT,)
):
    print("   ", dict(r))
mem.close()
print("BAK:", BAK)
