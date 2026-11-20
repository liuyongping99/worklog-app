# -*- coding: utf-8 -*-
"""独立进程复核：环保潜水料 6 行 + 全库 diff + 探活。"""
import sqlite3
import sys
import urllib.request
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_huanbao import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_193246.db"
CAT = 174

exp = {r[1]: r for r in ROWS}
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
errs = []

# 逐字段读回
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
    vals = (r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
    for col, want, got in zip(cols, vals, (row[x] for x in cols)):
        if want != got:
            errs.append("%s %s want=%r got=%r" % (code, col, want, got))
    print(" ", code, row["product_id"], row["product_name"], row["specification"],
          "bu=%s au=%s stock=%s auxq=%s" % (row["base_unit"], row["aux_unit"],
          row["stock_quantity"], row["aux_quantity"]))
print("FIELD ERRORS:", len(errs))
for e in errs:
    print("  ERR", e)

# 全库 diff vs 备份
b = sqlite3.connect(BAK)
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
added = removed = changed = 0
changes = []
for t in tabs:
    pk = [r[1] for r in c.execute('PRAGMA table_info("%s")' % t)]
    if not pk:
        continue
    key = pk[0]
    def snapshot(conn):
        d = {}
        rows = conn.execute('SELECT * FROM "%s"' % t).fetchall()
        for row in rows:
            d[row[0]] = tuple(row[1:])
        return d
    s1, s2 = snapshot(b), snapshot(c)
    for k in set(s2) - set(s1): added += 1
    for k in set(s1) - set(s2): removed += 1
    for k in set(s1) & set(s2):
        if s1[k] != s2[k]:
            changed += 1
            if t == "product":
                changes.append(k)
print("DIFF: ADDED=%d REMOVED=%d CHANGED=%d product_changed_ids=%s" %
      (added, removed, changed, changes[:10]))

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
