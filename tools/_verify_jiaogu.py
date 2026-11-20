# -*- coding: utf-8 -*-
"""独立进程复核：胶骨 36 行 + 全库 diff + 探活。"""
import sqlite3
import sys
import urllib.request
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_jiaogu import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_200144.db"
CAT = 75

exp = {r[1]: r for r in ROWS}
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
errs = []
cols = ("product_code", "product_name", "specification", "model", "base_unit",
        "aux_unit", "stock_quantity", "aux_quantity")
print("== 逐字段读回 ==")
for code in sorted(exp):
    row = c.execute("SELECT * FROM product WHERE product_code=?", (code,)).fetchone()
    r = exp[code]
    if not row:
        errs.append(code + " MISSING"); continue
    if row["category_id"] != CAT:
        errs.append(code + " CAT=%s" % row["category_id"])
    # r[5]=base_unit, r[6]=aux_unit(基本码数文本), r[7]=stock, r[8]=auxq
    vals = (r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
    for col, want, got in zip(cols, vals, (row[x] for x in cols)):
        if want != got:
            errs.append("%s %s want=%r got=%r" % (code, col, want, got))
    print(" ", code, row["product_id"], row["product_name"], "/", row["specification"],
          "/", row["model"] or "(空)", "bu=%s au=%s st=%s aq=%s"
          % (row["base_unit"], row["aux_unit"], row["stock_quantity"], row["aux_quantity"]))
print("FIELD ERRORS:", len(errs))
for e in errs:
    print("  ERR", e)

b = sqlite3.connect(BAK)
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
added = removed = changed = 0
change_detail = []
for t in tabs:
    def snap(conn):
        return {row[0]: tuple(row[1:]) for row in conn.execute('SELECT * FROM "%s"' % t).fetchall()}
    s1, s2 = snap(b), snap(c)
    ad = len(set(s2) - set(s1)); rm = len(set(s1) - set(s2))
    ch = [k for k in set(s1) & set(s2) if s1[k] != s2[k]]
    added += ad; removed += rm; changed += len(ch)
    if t != "product" and (ad or rm or ch):
        change_detail.append((t, ad, rm, ch[:3]))
print("DIFF: ADDED=%d REMOVED=%d CHANGED=%d" % (added, removed, changed))
for d in change_detail:
    print("  NON-PRODUCT CHANGE:", d)

print("total=", c.execute("SELECT COUNT(*) FROM product").fetchone()[0],
      "codes=", c.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0],
      "node=", c.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
print("integrity=", c.execute("PRAGMA integrity_check").fetchone()[0],
      "FK=", c.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])
b.close(); c.close()

for p in ("/products", "/shipping-records", "/inbound-records", "/loading-orders"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:5050" + p, timeout=30) as r:
            print("PROBE", p, r.status, len(r.read()))
    except Exception as e:
        print("PROBE", p, "ERR", type(e).__name__, e)
print("VERIFY DONE, errors=", len(errs))
