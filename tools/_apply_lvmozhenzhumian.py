# -*- coding: utf-8 -*-
"""铝膜珍珠棉：单事务写入（显式清单 + 断言，FK=OFF）。"""
import sqlite3
import os
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_lvmozhenzhumian import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 177
bak = os.environ.get("LVMO_BACKUP")
if not bak or not os.path.exists(bak):
    print("FAIL backup env missing/invalid:", bak); sys.exit(2)

conn = sqlite3.connect(DB)
cur = conn.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")
try:
    for r in ROWS:
        if cur.execute("SELECT 1 FROM product WHERE product_code=?", (r[1],)).fetchone():
            raise RuntimeError("code exists %s" % r[1])
        if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?",
                       (r[2], r[3])).fetchone():
            raise RuntimeError("namespec exists %s" % r[1])
    start = cur.execute("SELECT MAX(product_id) FROM product").fetchone()[0] + 1
    IDS = list(range(start, start + len(ROWS)))
    SQL = ("INSERT INTO product "
           "(product_id, product_code, product_name, category_id, specification, model, "
           " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
           " barcode, cost_price, preset_price, status) "
           "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    written = 0
    for pid, r in zip(IDS, ROWS):
        cur.execute(SQL, (pid, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                          None, r[7], r[8], None, None, None, 1))
        written += cur.rowcount
    assert written == len(ROWS), "written %d != %d" % (written, len(ROWS))
    assert cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] == len(ROWS)
    conn.commit()
except Exception as e:
    conn.rollback()
    print("FAIL rollback:", e); sys.exit(3)

print("COMMIT ids=", IDS, "rows=", written)
print("total=", conn.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("node=", conn.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
conn.close()
print("APPLY OK")
