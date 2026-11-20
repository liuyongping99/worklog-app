# -*- coding: utf-8 -*-
"""独立进程复核：防霉片节点 2 行逐字段读回 + 全库健康检查。"""
import sqlite3
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_fangmeipian import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261119_082916.db"
CAT = 55

live = sqlite3.connect(DB)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK)

print("=" * 78)
print("1. 逐字段读回")
print("=" * 78)
got = live.execute(
    "SELECT product_id,product_code,product_name,specification,model,base_unit,aux_unit,"
    "stock_quantity,aux_quantity,category_id,status FROM product "
    "WHERE category_id=? ORDER BY product_code", (CAT,)).fetchall()
print("ROWS:", len(got), "expect", len(ROWS))
assert len(got) == len(ROWS)
for r, exp in zip(got, sorted(ROWS, key=lambda x: x[1])):
    _, code, name, spec, model, bu, au, stock, auxq = exp
    actual = (r["product_code"], r["product_name"], r["specification"], r["model"],
              r["base_unit"], r["aux_unit"], r["stock_quantity"], r["aux_quantity"],
              r["category_id"], r["status"])
    expect = (code, name, spec, model, bu, au, stock, auxq, CAT, 1)
    print(" ", r["product_id"], "OK" if actual == expect else "MISMATCH", actual)
    assert actual == expect, (actual, expect)

print("=" * 78)
print("2. 全库健康检查")
print("=" * 78)
total = live.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes = live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
integ = live.execute("PRAGMA integrity_check").fetchone()[0]
fk = live.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0]
print("  product total:", total, "unique codes:", codes)
print("  integrity:", integ, "FK violations:", fk, "(baseline 5)")
assert (total, codes, integ, fk) == (1768, 1768, "ok", 5)

print("=" * 78)
print("3. 表计数 diff（对照备份）")
print("=" * 78)
tabs = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diffs = []
for t in tabs:
    a = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != b:
        diffs.append((t, b, a))
print(" ", diffs)
assert diffs == [("product", 1766, 1768)], diffs

print("=" * 78)
print("4. 命中率（正式口径）")
print("=" * 78)

def norm(n):
    return (n or "").replace(" ", "").replace("\u3000", "")
exact, nm = {}, {}
for code, name, spec in live.execute("SELECT product_code,product_name,specification FROM product ORDER BY product_id"):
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

for t in ("shipping_records", "inbound_records", "loading_order_records"):
    rows = live.execute("SELECT product_name, specification FROM %s" % t).fetchall()
    print("  %-22s %d/%d" % (t, sum(1 for r in rows if match(r[0], r[1])), len(rows)))
print("VERIFY OK")
