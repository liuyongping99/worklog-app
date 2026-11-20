# -*- coding: utf-8 -*-
"""写入：product 三列全角括号→半角，显式 id 清单 + rowcount 断言 + 逐字段复核。"""
import json
import sqlite3
import sys
from datetime import datetime, timezone

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_160024.db"
FO, FC = "\uff08", "\uff09"
COLS = ("product_name", "specification", "model")
SNAPSHOT = r"D:\WORKLOG-APP\tools\_snapshot_three_columns_20261118.json"


def fail(msg):
    print("FAIL:", msg)
    sys.exit(2)


# 1. 从备份取显式 id 清单 + 改前快照
b = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
b.row_factory = sqlite3.Row
todo_ids = set()
for c in COLS:
    for r in b.execute(
        "SELECT product_id FROM product WHERE %s LIKE ? OR %s LIKE ?" % (c, c),
        ("%" + FO + "%", "%" + FC + "%"),
    ):
        todo_ids.add(r["product_id"])
ids = sorted(todo_ids)
if len(ids) != 74:
    fail("expected 74 ids, got %d" % len(ids))
snapshot = {
    str(r["product_id"]): {c: r[c] for c in COLS}
    for r in b.execute(
        "SELECT product_id, product_name, specification, model FROM product"
    )
}
b.close()
with open(SNAPSHOT, "w", encoding="utf-8") as f:
    json.dump(snapshot, f, ensure_ascii=False, indent=1)
print("SNAPSHOT saved:", SNAPSHOT, "ids:", len(ids))

# 2. 生产库前置断言
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
total_before = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes_before = cur.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
if total_before != 1668 or codes_before != 1668:
    fail("baseline mismatch total=%s codes=%s" % (total_before, codes_before))
nw = cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0]
if nw != 0:
    fail("weight_category_id non-null rows=%d" % nw)

ph = ",".join("?" * len(ids))
live = {
    r["product_id"]
    for r in cur.execute(
        "SELECT product_id FROM product WHERE product_id IN (%s)" % ph, ids
    )
}
if live != set(ids):
    fail("live id set differs: missing=%s extra=%s" % (set(ids) - live, live - set(ids)))

# 3. 写入事务
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")
sets = ", ".join(
    "%s=REPLACE(REPLACE(%s, ?, '('), ?, ')')" % (c, c) for c in COLS
)
args = []
for c in COLS:
    args.extend([FO, FC])
args.extend(ids)
rc = cur.execute(
    "UPDATE product SET %s WHERE product_id IN (%s)" % (sets, ph), args
).rowcount
if rc != 74:
    cur.execute("ROLLBACK")
    fail("rowcount=%d expected 74" % rc)

# 断言：三列已无全角
fw = cur.execute(
    "SELECT COUNT(*) FROM product WHERE "
    + " OR ".join("%s LIKE ? OR %s LIKE ?" % (c, c) for c in COLS),
    [v for c in COLS for v in ("%" + FO + "%", "%" + FC + "%")],
).fetchone()[0]
if fw != 0:
    cur.execute("ROLLBACK")
    fail("FW brackets left=%d" % fw)

# 断言：逐字段只差括号、空格不变
for r in cur.execute(
    "SELECT product_id, product_name, specification, model FROM product WHERE product_id IN (%s)"
    % ph,
    ids,
):
    old = snapshot[str(r["product_id"])]
    for c in COLS:
        ov, nv = old[c], r[c]
        if ov == nv:
            continue
        if ov.replace(FO, "(").replace(FC, ")") != nv:
            cur.execute("ROLLBACK")
            fail("unexpected diff id=%s col=%s old=%r new=%r" % (r["product_id"], c, ov, nv))
        if (ov or "").count(" ") != (nv or "").count(" ") or (ov or "").count("\u3000") != (nv or "").count("\u3000"):
            cur.execute("ROLLBACK")
            fail("space changed id=%s col=%s" % (r["product_id"], c))

total_after = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes_after = cur.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
if total_after != 1668 or codes_after != 1668:
    cur.execute("ROLLBACK")
    fail("post total=%s codes=%s" % (total_after, codes_after))

cur.execute("COMMIT")
con.close()
print("COMMITTED. affected=", rc)
print("total:", total_after, "unique codes:", codes_after)
print("done at:", datetime.now(timezone.utc).isoformat())
