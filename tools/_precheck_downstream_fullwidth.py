# -*- coding: utf-8 -*-
"""只读预检：下游三页快照 product_name/specification 全角括号分布 + 命中基线。"""
import sqlite3

DB = r"D:\WORKLOG-APP\worklog.db"
FO, FC = "\uff08", "\uff09"

con = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
con.row_factory = sqlite3.Row


def cnt(sql, args=()):
    return con.execute(sql, args).fetchone()[0]


print("=" * 72)
print("0. product 三列全角残留（上一批应已清零）")
print("=" * 72)
for c in ("product_name", "specification", "model"):
    n = cnt(
        "SELECT COUNT(*) FROM product WHERE %s LIKE ? OR %s LIKE ?" % (c, c),
        ("%" + FO + "%", "%" + FC + "%"),
    )
    print("  product.%-16s FW=%d" % (c, n))

print("=" * 72)
print("1. 下游三页快照两列全角分布")
print("=" * 72)
RECS = ("shipping_records", "inbound_records", "loading_order_records")
for t in RECS:
    for c in ("product_name", "specification"):
        n = cnt(
            "SELECT COUNT(*) FROM %s WHERE %s LIKE ? OR %s LIKE ?" % (t, c, c),
            ("%" + FO + "%", "%" + FC + "%"),
        )
        print("  %-22s.%-16s FW=%d" % (t, c, n))

print("=" * 72)
print("2. 其它存文本快照的表（task_items 等）")
print("=" * 72)
tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
for t in tables:
    cols = [r[1] for r in con.execute("PRAGMA table_info(%s)" % t)]
    if "product_name" in cols or "specification" in cols:
        hitcols = [c for c in ("product_name", "specification") if c in cols]
        parts = []
        for c in hitcols:
            n = cnt(
                "SELECT COUNT(*) FROM %s WHERE %s LIKE ? OR %s LIKE ?" % (t, c, c),
                ("%" + FO + "%", "%" + FC + "%"),
            )
            parts.append("%s=%d" % (c, n))
        print("  %-26s %s" % (t, " ".join(parts)))

print("=" * 72)
print("3. 当前命中基线（product 三列已半角 / 下游快照全角）")
print("=" * 72)


def norm(name):
    return (name or "").replace(" ", "").replace("\u3000", "")


exact, nm = {}, {}
for r in con.execute(
    "SELECT product_code, product_name, specification FROM product ORDER BY product_id"
):
    code = r["product_code"] or ""
    if not code:
        continue
    name, spec = r["product_name"] or "", r["specification"] or ""
    exact.setdefault((name, spec), code)
    nm.setdefault((norm(name), spec), code)


def match(name, spec):
    if not name:
        return ""
    spec = (spec or "").strip()
    code = exact.get((name, spec))
    if code:
        return code
    if spec:
        code = exact.get((name, ""))
        if code:
            return code
        code = nm.get((norm(name), spec))
        if code:
            return code
        code = nm.get((norm(name), ""))
        if code:
            return code
    return ""


for t in RECS:
    rows = con.execute("SELECT product_name, specification FROM %s" % t).fetchall()
    hit = sum(1 for r in rows if match(r["product_name"], r["specification"]))
    # 含全角的行当前命中情况
    fwrows = con.execute(
        "SELECT product_name, specification FROM %s WHERE product_name LIKE ? OR product_name LIKE ? "
        "OR specification LIKE ? OR specification LIKE ?" % t,
        ("%" + FO + "%", "%" + FC + "%", "%" + FO + "%", "%" + FC + "%"),
    ).fetchall()
    fwhit = sum(1 for r in fwrows if match(r["product_name"], r["specification"]))
    print("  %-22s hit=%-5d / %-5d | FW rows=%-3d 其中已命中=%d" % (t, hit, len(rows), len(fwrows), fwhit))

print("=" * 72)
print("4. 基线完整性")
print("=" * 72)
print("  product total:", cnt("SELECT COUNT(*) FROM product"))
print("  integrity:", con.execute("PRAGMA integrity_check").fetchone()[0])
print("  FK violations:", cnt("SELECT COUNT(*) FROM pragma_foreign_key_check"))
con.close()
