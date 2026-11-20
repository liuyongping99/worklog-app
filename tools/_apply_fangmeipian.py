# -*- coding: utf-8 -*-
"""写入：防霉片 2 行，显式清单 + 断言 + FK=OFF 单事务。"""
import sqlite3
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_fangmeipian import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 55


def fail(msg):
    print("FAIL:", msg)
    sys.exit(2)


con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")

if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 0:
    cur.execute("ROLLBACK"); fail("node not empty")
for r in ROWS:
    code, name, spec = r[1], r[2], r[3]
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (code,)).fetchone():
        cur.execute("ROLLBACK"); fail("code exists " + code)
    if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?", (name, spec)).fetchone():
        cur.execute("ROLLBACK"); fail("namespec exists " + code)
    if "（" in spec or "）" in spec or "（" in r[4] or "）" in r[4]:
        cur.execute("ROLLBACK"); fail("FW bracket " + code)
if cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0] != 0:
    cur.execute("ROLLBACK"); fail("weight_category_id non-null")

start = cur.execute("SELECT MAX(product_id) FROM product").fetchone()[0] + 1
SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
rc = 0
for i, r in enumerate(ROWS):
    # r[5]=基本单位 -> base_unit; r[6]=辅助单位文本(1包) -> aux_unit（历史同构先例）
    cur.execute(SQL, (start + i, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                      None, r[7], r[8], None, None, None, 1))
    rc += 1
if rc != len(ROWS):
    cur.execute("ROLLBACK"); fail("rowcount=%d" % rc)
if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 2:
    cur.execute("ROLLBACK"); fail("node count != 2")
total = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes = cur.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
if total != 1768 or codes != 1768:
    cur.execute("ROLLBACK"); fail("total=%d codes=%d" % (total, codes))

cur.execute("COMMIT")
con.close()
print("COMMITTED rows=", rc, "ids=", start, "..", start + rc - 1)
print("total=", total, "unique codes=", codes)
