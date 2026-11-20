# -*- coding: utf-8 -*-
"""只读预检：product 表规格列全角括号分布与影响面。"""
import sqlite3
import sys

DB = r"D:\WORKLOG-APP\worklog.db"

con = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
con.row_factory = sqlite3.Row

FW_OPEN = "\uff08"
FW_CLOSE = "\uff09"


def cnt(sql, args=()):
    return con.execute(sql, args).fetchone()[0]


print("=" * 72)
print("0. schema")
print("=" * 72)
cols = con.execute("PRAGMA table_info(product)").fetchall()
print("product columns:", [c["name"] for c in cols])

print("=" * 72)
print("1. 三列全角括号分布")
print("=" * 72)
for col in ("product_name", "specification", "model"):
    total = cnt("SELECT COUNT(*) FROM product WHERE %s IS NOT NULL" % col)
    fw = cnt(
        "SELECT COUNT(*) FROM product WHERE %s LIKE ? ESCAPE '\\'" % col,
        ("%" + FW_OPEN + "%",),
    ) + cnt(
        "SELECT COUNT(*) FROM product WHERE %s LIKE ? ESCAPE '\\'" % col,
        ("%" + FW_CLOSE + "%",),
    )
    both = cnt(
        "SELECT COUNT(*) FROM product WHERE %s LIKE ? AND %s LIKE ?" % (col, col),
        ("%" + FW_OPEN + "%", "%" + FW_CLOSE + "%"),
    )
    print("%-16s nonnull=%-5d rows_with_FW=%-5d rows_with_both=%d" % (col, total, fw, both))

print("=" * 72)
print("2. 规格列全角括号样例（前 40 行）")
print("=" * 72)
rows = con.execute(
    "SELECT product_id, product_code, product_name, specification, model, category_id "
    "FROM product WHERE specification LIKE ? OR specification LIKE ? "
    "ORDER BY product_id LIMIT 40",
    ("%" + FW_OPEN + "%", "%" + FW_CLOSE + "%"),
).fetchall()
print("sample count:", len(rows))
for r in rows:
    print(
        "id=%-5s code=%-10s cat=%-4s name=%-18r spec=%-30r model=%r"
        % (
            r["product_id"],
            r["product_code"],
            r["category_id"],
            r["product_name"],
            r["specification"],
            r["model"],
        )
    )

print("=" * 72)
print("3. 全角括号字符级清单（含 Unicode 码位）")
print("=" * 72)
chars = {}
for r in con.execute("SELECT specification FROM product WHERE specification IS NOT NULL"):
    s = r["specification"]
    for ch in s:
        if ord(ch) > 127 and (ch in "（）()"):
            chars[ch] = chars.get(ch, 0) + 1
for ch, n in sorted(chars.items(), key=lambda x: ord(x[0])):
    print("  %r U+%04X count=%d" % (ch, ord(ch), n))

print("=" * 72)
print("4. 半角化后唯一约束冲突检查（同 category 下 name+spec）")
print("=" * 72)
allrows = con.execute(
    "SELECT product_id, product_code, product_name, specification, category_id "
    "FROM product WHERE specification LIKE ? OR specification LIKE ?",
    ("%" + FW_OPEN + "%", "%" + FW_CLOSE + "%"),
).fetchall()
print("待处理行数:", len(allrows))
conflicts = []
for r in allrows:
    newspec = r["specification"].replace(FW_OPEN, "(").replace(FW_CLOSE, ")")
    dup = con.execute(
        "SELECT product_id, product_code, specification FROM product "
        "WHERE category_id=? AND product_name=? AND specification=? AND product_id<>?",
        (r["category_id"], r["product_name"], newspec, r["product_id"]),
    ).fetchall()
    if dup:
        conflicts.append((r, newspec, dup))
print("转换后与既有行冲突数:", len(conflicts))
for r, newspec, dup in conflicts[:40]:
    print(
        "  SELF id=%s code=%s name=%r old=%r new=%r | DUP %s"
        % (
            r["product_id"],
            r["product_code"],
            r["product_name"],
            r["specification"],
            newspec,
            [(d["product_id"], d["product_code"], d["specification"]) for d in dup],
        )
    )

print("=" * 72)
print("5. 半角化后「待处理行之间」互相冲突检查")
print("=" * 72)
from collections import defaultdict

bucket = defaultdict(list)
for r in allrows:
    newspec = r["specification"].replace(FW_OPEN, "(").replace(FW_CLOSE, ")")
    bucket[(r["category_id"], r["product_name"], newspec)].append(r)
inner = {k: v for k, v in bucket.items() if len(v) > 1}
print("组内冲突组数:", len(inner))
for k, v in list(inner.items())[:40]:
    print(
        "  cat=%s name=%r newspec=%r -> %s"
        % (k[0], k[1], k[2], [(x["product_id"], x["product_code"], x["specification"]) for x in v])
    )

print("=" * 72)
print("6. 下游历史单据文本快照引用全角规格的行数")
print("=" * 72)
tables = [
    t["name"]
    for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
]
for t in ("shipping_records", "inbound_records", "loading_orders"):
    if t not in tables:
        print(t, "NOT FOUND")
        continue
    tcols = [c["name"] for c in con.execute("PRAGMA table_info(%s)" % t).fetchall()]
    if "specification" not in tcols:
        print(t, "no specification column; cols=", tcols)
        continue
    total = cnt("SELECT COUNT(*) FROM %s WHERE specification IS NOT NULL" % t)
    fw = cnt(
        "SELECT COUNT(*) FROM %s WHERE specification LIKE ? OR specification LIKE ?" % t,
        ("%" + FW_OPEN + "%", "%" + FW_CLOSE + "%"),
    )
    print("%-20s rows_with_spec=%-6d rows_with_FW_spec=%d" % (t, total, fw))

print("=" * 72)
print("7. 完整性基线")
print("=" * 72)
print("product total:", cnt("SELECT COUNT(*) FROM product"))
print("integrity_check:", con.execute("PRAGMA integrity_check").fetchone()[0])
print("FK violations:", cnt("SELECT COUNT(*) FROM pragma_foreign_key_check"))
print("unique codes:", cnt("SELECT COUNT(DISTINCT product_code) FROM product"))

con.close()
