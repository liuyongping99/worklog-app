# -*- coding: utf-8 -*-
"""备份 + 内存演练：黑色珍珠棉 17 行 INSERT。"""
import os
import sqlite3
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_heizhenzhumian import ROWS

SRC = r"D:\WORKLOG-APP\worklog.db"
BAK_DIR = r"D:\BAK"
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
BAK = os.path.join(BAK_DIR, "worklog_%s.db" % stamp)
CAT = 176

# ---- 备份 ----
s = sqlite3.connect(SRC)
b = sqlite3.connect(BAK)
try:
    s.backup(b)
finally:
    b.close()
    s.close()
a = sqlite3.connect(SRC)
c = sqlite3.connect(BAK)
tables = [r[0] for r in a.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diff = [(t, a.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0],
         c.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]) for t in tables]
print("BACKUP:", BAK, os.path.getsize(BAK))
print("TABLE_DIFF:", [d for d in diff if d[1] != d[2]])
print("INTEGRITY:", a.execute("PRAGMA integrity_check").fetchone()[0], "/", c.execute("PRAGMA integrity_check").fetchone()[0])
a.close()
c.close()

# ---- 内存演练 ----
src = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
mem = sqlite3.connect(":memory:")
src.backup(mem)
src.close()
mem.row_factory = sqlite3.Row

cols = [r[1] for r in mem.execute("PRAGMA table_info(product)")]
print("COLS:", cols)
# 前置断言
assert mem.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] == 0
for r in ROWS:
    code = r[1]
    assert mem.execute("SELECT COUNT(*) FROM product WHERE product_code=?", (code,)).fetchone()[0] == 0, code

# 确定显式 id（max+1 起，连续 17 个）
maxid = mem.execute("SELECT MAX(product_id) FROM product").fetchone()[0]
start = maxid + 1
print("NEW IDS:", start, "..", start + 16)

SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")

mem.execute("PRAGMA foreign_keys=OFF")
mem.execute("BEGIN IMMEDIATE")
for i, r in enumerate(ROWS):
    line, code, name, spec, model, bu, au, stock, auxq = r
    mem.execute(SQL, (
        start + i, code, name, CAT, spec, model,
        bu, au, None, stock, auxq,
        None, None, None, 1,
    ))
mem.execute("COMMIT")

# 复核演练
print("=" * 76)
print("DRILL RESULT:")
print("  node count:", mem.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
print("  total:", mem.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("  unique codes:", mem.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("  integrity:", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("  FK violations:", mem.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])
print("  new rows readback:")
for r in mem.execute(
    "SELECT product_id, product_code, product_name, specification, model, base_unit, aux_unit, "
    "stock_quantity, aux_quantity, status FROM product WHERE category_id=? ORDER BY product_id", (CAT,)
):
    print("   ", dict(r))
mem.close()
print("BACKUP PATH FOR LATER:", BAK)
