# -*- coding: utf-8 -*-
"""演练方案B：product 规格 + 下游三页历史快照规格同时半角化，验证匹配率是否恢复。"""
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
        out[t] = (len(rows), sum(1 for r in rows if match(r["product_name"], r["specification"], exact, nm)))
    return out


base_exact, base_nm = build_lookup(mem)
base = stats(base_exact, base_nm)
print("BASELINE:", base)

# ---- 方案 B：product 规格 + 下游快照规格 同时半角化 ----
mem.execute("PRAGMA foreign_keys=OFF")
mem.execute("BEGIN IMMEDIATE")
pids = [
    r["product_id"]
    for r in mem.execute(
        "SELECT product_id FROM product WHERE specification LIKE ? OR specification LIKE ?",
        ("%" + FO + "%", "%" + FC + "%"),
    )
]
ph = ",".join("?" * len(pids))
mem.execute(
    "UPDATE product SET specification=REPLACE(REPLACE(specification,?, '('), ?, ')') WHERE product_id IN (%s)" % ph,
    [FO, FC] + pids,
)
changed_down = {}
for t in RECS:
    cur = mem.execute(
        "UPDATE %s SET specification=REPLACE(REPLACE(specification,?, '('), ?, ')') "
        "WHERE specification LIKE ? OR specification LIKE ?" % t,
        (FO, FC, "%" + FO + "%", "%" + FC + "%"),
    )
    changed_down[t] = cur.rowcount
mem.execute("COMMIT")

new_exact, new_nm = build_lookup(mem)
after = stats(new_exact, new_nm)
print("CHANGED downstream rows:", changed_down)
print("AFTER  :", after)
print("DELTA  :", {t: after[t][1] - base[t][1] for t in RECS})
print("product spec FW left:", mem.execute(
    "SELECT COUNT(*) FROM product WHERE specification LIKE ? OR specification LIKE ?",
    ("%" + FO + "%", "%" + FC + "%"),
).fetchone()[0])
for t in RECS:
    print(t, "spec FW left:", mem.execute(
        "SELECT COUNT(*) FROM %s WHERE specification LIKE ? OR specification LIKE ?" % t,
        ("%" + FO + "%", "%" + FC + "%"),
    ).fetchone()[0])
print("integrity:", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("FK:", mem.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])
mem.close()
