# -*- coding: utf-8 -*-
"""演练最终方案：product 三列(品名/规格/型号)全角括号→半角，下游快照不动。"""
import sqlite3

BAK = r"D:\BAK\worklog_20261118_160024.db"
FO, FC = "\uff08", "\uff09"

src = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
mem = sqlite3.connect(":memory:")
src.backup(mem)
src.close()
mem.row_factory = sqlite3.Row


def norm(name):
    return (name or "").replace(" ", "").replace("\u3000", "")


def build_lookup(conn):
    exact, nm = {}, {}
    for r in conn.execute(
        "SELECT product_code, product_name, specification FROM product ORDER BY product_id"
    ):
        code = r["product_code"] or ""
        if not code:
            continue
        name, spec = r["product_name"] or "", r["specification"] or ""
        exact.setdefault((name, spec), code)
        nm.setdefault((norm(name), spec), code)
    return exact, nm


def match(name, spec, exact, nm):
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


RECS = ("shipping_records", "inbound_records", "loading_order_records")


def stats(exact, nm):
    out = {}
    for t in RECS:
        rows = mem.execute("SELECT id, product_name, specification FROM %s" % t).fetchall()
        hit = sum(1 for r in rows if match(r["product_name"], r["specification"], exact, nm))
        out[t] = (len(rows), hit)
    return out


# 改动前快照（整行三列，供逐字段复核）
before_rows = {
    r["product_id"]: dict(r)
    for r in mem.execute(
        "SELECT product_id, product_name, specification, model FROM product"
    )
}
base_exact, base_nm = build_lookup(mem)
base = stats(base_exact, base_nm)
print("BASELINE:", base)

# 待改三列行集合
COLUMNS = ("product_name", "specification", "model")
todo_ids = set()
col_counts = {}
for col in COLUMNS:
    rows = mem.execute(
        "SELECT product_id FROM product WHERE %s LIKE ? OR %s LIKE ?" % (col, col),
        ("%" + FO + "%", "%" + FC + "%"),
    ).fetchall()
    col_counts[col] = len(rows)
    todo_ids.update(r["product_id"] for r in rows)
print("COL_COUNTS:", col_counts)
print("UNION ids:", len(todo_ids))

# 写入演练
mem.execute("PRAGMA foreign_keys=OFF")
mem.execute("BEGIN IMMEDIATE")
ids = sorted(todo_ids)
ph = ",".join("?" * len(ids))
sets = ", ".join(
    "%s=REPLACE(REPLACE(%s, ?, '('), ?, ')')" % (c, c) for c in COLUMNS
)
args = []
for c in COLUMNS:
    args.extend([FO, FC])
args.extend(ids)
cur = mem.execute("UPDATE product SET %s WHERE product_id IN (%s)" % (sets, ph), args)
print("AFFECTED rows (rowcount):", cur.rowcount)
mem.execute("COMMIT")

new_exact, new_nm = build_lookup(mem)
after = stats(new_exact, new_nm)
print("AFTER  :", after)
print("DELTA  :", {t: after[t][1] - base[t][1] for t in RECS})

# 逐字段差异：确认只有括号字符变化、空格不变
diff_kinds = {}
space_changed = 0
fw_left = 0
for r in mem.execute(
    "SELECT product_id, product_name, specification, model FROM product"
):
    b = before_rows[r["product_id"]]
    for col in COLUMNS:
        old, new = b[col], r[col]
        if old == new:
            continue
        if old.replace(FO, "(").replace(FC, ")") != new:
            print("UNEXPECTED DIFF id=%s col=%s old=%r new=%r" % (r["product_id"], col, old, new))
        if (old or "").count(" ") != (new or "").count(" ") or (old or "").count("\u3000") != (new or "").count("\u3000"):
            space_changed += 1
        diff_kinds[col] = diff_kinds.get(col, 0) + 1
        if new and (FO in new or FC in new):
            fw_left += 1
print("FIELD_DIFF:", diff_kinds)
print("SPACE_CHANGED:", space_changed)
print("FW_LEFT:", fw_left)
print("product total:", mem.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("unique codes:", mem.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("integrity:", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("FK:", mem.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])

# 匹配唯一性：半角化后 exact/norm 键是否有塌缩
print("lookup exact keys:", len(base_exact), "->", len(new_exact))
print("lookup norm  keys:", len(base_nm), "->", len(new_nm))
mem.close()
