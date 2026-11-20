# -*- coding: utf-8 -*-
"""独立进程复核：B白 增量写入结果 + 全库健康检查。"""
import sqlite3
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_bbai import EXISTING, NEW

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261119_201010.db"
CAT = 116

live = sqlite3.connect(DB)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK)

print("=" * 78)
print("1. 11 条重复项未被覆盖（逐条比对）")
print("=" * 78)
bad = []
for line, code, name, spec in EXISTING:
    r = live.execute("SELECT product_name,specification FROM product WHERE product_code=? AND category_id=?",
                     (code, CAT)).fetchone()
    ok = r and r[0] == name and r[1] == spec
    print(" ", code, "OK" if ok else "CHANGED", tuple(r) if r else None)
    if not ok:
        bad.append(code)
assert not bad, bad

print("=" * 78)
print("2. 新增行逐字段读回")
print("=" * 78)
_, code, name, spec, model, bu, au, stock, auxq = NEW[0]
r = live.execute(
    "SELECT product_id,product_code,product_name,specification,model,base_unit,aux_unit,"
    "stock_quantity,aux_quantity,category_id,status FROM product WHERE product_code=?",
    (code,)).fetchone()
actual = (r["product_code"], r["product_name"], r["specification"], r["model"],
          r["base_unit"], r["aux_unit"], r["stock_quantity"], r["aux_quantity"],
          r["category_id"], r["status"])
expect = (code, name, spec, model, bu, au, stock, auxq, CAT, 1)
print(" ", r["product_id"], "OK" if actual == expect else "MISMATCH", actual)
assert actual == expect, (actual, expect)

print("=" * 78)
print("3. 全库健康检查")
print("=" * 78)
total = live.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes = live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
integ = live.execute("PRAGMA integrity_check").fetchone()[0]
fk = live.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0]
print("  product total:", total, "unique codes:", codes)
print("  integrity:", integ, "FK violations:", fk, "(baseline 5)")
assert (total, codes, integ, fk) == (1769, 1769, "ok", 5)

print("=" * 78)
print("4. 表计数 diff（对照备份）")
print("=" * 78)
tabs = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diffs = []
for t in tabs:
    a = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != b:
        diffs.append((t, b, a))
print(" ", diffs)
assert diffs == [("product", 1768, 1769)], diffs

print("=" * 78)
print("5. 命中率（正式口径）")
print("=" * 78)

def norm(n):
    return (n or "").replace(" ", "").replace("\u3000", "")
exact, nm = {}, {}
for code2, name2, spec2 in live.execute("SELECT product_code,product_name,specification FROM product ORDER BY product_id"):
    code2 = code2 or ""
    if not code2:
        continue
    name2, spec2 = name2 or "", spec2 or ""
    exact.setdefault((name2, spec2), code2)
    nm.setdefault((norm(name2), spec2), code2)

def match(name2, spec2):
    if not name2:
        return ""
    spec2 = (spec2 or "").strip()
    c = exact.get((name2, spec2)) or exact.get((name2, ""))
    if c:
        return c
    if spec2:
        return nm.get((norm(name2), spec2)) or nm.get((norm(name2), "")) or ""
    return ""

for t in ("shipping_records", "inbound_records", "loading_order_records"):
    rows = live.execute("SELECT product_name, specification FROM %s" % t).fetchall()
    print("  %-22s %d/%d" % (t, sum(1 for rr in rows if match(rr[0], rr[1])), len(rows)))
print("VERIFY OK")
