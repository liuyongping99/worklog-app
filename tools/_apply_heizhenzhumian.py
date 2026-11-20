# -*- coding: utf-8 -*-
"""写入：黑色珍珠棉 17 行，显式 id + 唯一断言 + rowcount + FK=OFF 单事务。"""
import sqlite3
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_heizhenzhumian import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 176
FO, FC = "\uff08", "\uff09"


def fail(msg):
    print("FAIL:", msg)
    sys.exit(2)


con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")

# 前置断言：节点空 + 编号零冲突 + 品名规格零冲突 + weight_category_id 全 NULL
if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 0:
    cur.execute("ROLLBACK"); fail("node not empty")
for r in ROWS:
    code, name, spec = r[1], r[2], r[3]
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (code,)).fetchone():
        cur.execute("ROLLBACK"); fail("code exists: " + code)
    if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?", (name, spec)).fetchone():
        cur.execute("ROLLBACK"); fail("name+spec exists: %r %r" % (name, spec))
    if "（" in spec or "）" in spec or "（" in r[4] or "）" in r[4]:
        cur.execute("ROLLBACK"); fail("FW bracket in row %s" % code)
if cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0] != 0:
    cur.execute("ROLLBACK"); fail("weight_category_id non-null")

maxid = cur.execute("SELECT MAX(product_id) FROM product").fetchone()[0]
start = maxid + 1
SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
rc = 0
for i, r in enumerate(ROWS):
    line, code, name, spec, model, bu, au, stock, auxq = r
    cur.execute(SQL, (start + i, code, name, CAT, spec, model, bu, au,
                      None, stock, auxq, None, None, None, 1))
    rc += 1
if rc != 17:
    cur.execute("ROLLBACK"); fail("rowcount=%d" % rc)

# 后置断言
if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 17:
    cur.execute("ROLLBACK"); fail("node count != 17")
total = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes = cur.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
if total != 1685 or codes != 1685:
    cur.execute("ROLLBACK"); fail("total=%d codes=%d" % (total, codes))

cur.execute("COMMIT")
con.close()
print("COMMITTED rows=", rc, "ids=", start, "..", start + 16)
print("total=", total, "unique codes=", codes)
