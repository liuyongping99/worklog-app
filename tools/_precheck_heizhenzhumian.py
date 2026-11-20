# -*- coding: utf-8 -*-
"""只读预检：定位"黑色珍珠棉"分类节点 + 冲突 + 下游基线。"""
import sqlite3
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_heizhenzhumian import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
con = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return con.execute(sql, args).fetchall()


print("=" * 76)
print("1. 定位分类节点")
print("=" * 76)
# 模糊找所有含"珍珠棉"的节点
nodes = q(
    "SELECT id, category_name, category_code, parent_id FROM product_categories "
    "WHERE category_name LIKE ? ORDER BY id",
    ("%珍珠棉%",),
)
for n in nodes:
    print("  ", dict(n))

print("=" * 76)
print("2. 精确节点 + 递归路径 + 子节点")
print("=" * 76)
exact = q("SELECT * FROM product_categories WHERE category_name=?", ("黑色珍珠棉",))
print("EXACT MATCHES:", len(exact))
for n in exact:
    print("  NODE:", dict(n))
    # 递归父链
    chain = q(
        "WITH RECURSIVE up(id,name,code,parent,lev) AS ("
        " SELECT id,category_name,category_code,parent_id,1 FROM product_categories WHERE id=?"
        " UNION ALL SELECT p.id,p.category_name,p.category_code,p.parent_id,u.lev+1 "
        " FROM product_categories p JOIN up u ON p.id=u.parent) "
        "SELECT * FROM up ORDER BY lev DESC",
        (n["id"],),
    )
    print("  PATH:", " -> ".join("%s(%s)" % (c["name"], c["code"]) for c in chain))
    kids = q("SELECT id, category_name, category_code FROM product_categories WHERE parent_id=? ORDER BY id", (n["id"],))
    print("  CHILDREN:", [dict(k) for k in kids])
    cnt = q("SELECT COUNT(*) FROM product WHERE category_id=?", (n["id"],))[0][0]
    print("  EXISTING PRODUCTS:", cnt)
    codes = [r[0] for r in q("SELECT product_code FROM product WHERE category_id=? ORDER BY product_code", (n["id"],))]
    print("  EXISTING CODES:", codes)

print("=" * 76)
print("3. 编号冲突（全局 + 节点内）")
print("=" * 76)
newcodes = [r[1] for r in ROWS]
for c in newcodes:
    rows = q("SELECT product_id, category_id, product_name, specification FROM product WHERE product_code=?", (c,))
    if rows:
        print("  CODE %s EXISTS:" % c, [dict(x) for x in rows])
print("GLOBAL CODE CONFLICTS:", sum(1 for c in newcodes if q("SELECT 1 FROM product WHERE product_code=?", (c,))))

print("=" * 76)
print("4. 品名+规格 冲突（全局）")
print("=" * 76)
for r in ROWS:
    line, code, name, spec = r[0], r[1], r[2], r[3]
    rows = q("SELECT product_id, product_code, category_id FROM product WHERE product_name=? AND specification=?", (name, spec))
    if rows:
        print("  row%d %s %r %r ->" % (line, code, name, spec), [dict(x) for x in rows])

print("=" * 76)
print("5. 下游三页命中基线（新品名+规格是否已可命中）")
print("=" * 76)
exact_lk, nm_lk = {}, {}
for r in q("SELECT product_code, product_name, specification FROM product ORDER BY product_id"):
    code = r["product_code"] or ""
    if not code:
        continue
    nm, sp = r["product_name"] or "", r["specification"] or ""
    exact_lk.setdefault((nm, sp), code)
    nm_lk.setdefault((nm.replace(" ", "").replace("\u3000", ""), sp), code)


def match(nm, sp):
    if not nm:
        return ""
    sp = (sp or "").strip()
    c = exact_lk.get((nm, sp))
    if c:
        return c
    if sp:
        c = exact_lk.get((nm, ""))
        if c:
            return c
        c = nm_lk.get((nm.replace(" ", "").replace("\u3000", ""), sp))
        if c:
            return c
        c = nm_lk.get((nm.replace(" ", "").replace("\u3000", ""), ""))
        if c:
            return c
    return ""


for t in ("shipping_records", "inbound_records", "loading_order_records"):
    rows = q("SELECT product_name, specification FROM %s" % t)
    hit = sum(1 for r in rows if match(r["product_name"], r["specification"]))
    # 本批 17 个 (名,规) 在历史单据里的出现次数
    batch_hits = 0
    for r in ROWS:
        batch_hits += sum(1 for h in rows if h["product_name"] == r[2] and h["specification"] == r[3])
    print("  %-22s total_hit=%-5d/%-5d | 本批17规格的历史行数=%d" % (t, hit, len(rows), batch_hits))

print("=" * 76)
print("6. 基线完整性")
print("=" * 76)
print("  product total:", q("SELECT COUNT(*) FROM product")[0][0])
print("  unique codes:", q("SELECT COUNT(DISTINCT product_code) FROM product")[0][0])
print("  integrity:", q("PRAGMA integrity_check")[0][0])
print("  FK violations:", q("SELECT COUNT(*) FROM pragma_foreign_key_check")[0][0])
con.close()
