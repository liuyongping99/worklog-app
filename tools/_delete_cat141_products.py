"""One-shot: delete the 27 product rows under category node 141 (RA category).

Safety chain (project hard rules):
  1. WAL-safe online backup to D:/BAK/worklog_YYYYMMDD_HHmm.db (reuse if present).
  2. Verify the backup is readable, integrity ok, and still holds all 27 rows.
  3. Re-SELECT the exact ids and assert they equal EXPECTED_IDS before any DELETE.
  4. DELETE ... WHERE product_id IN (<explicit ids>) AND category_id = 141
     (double guard, no LIKE, no fuzzy match).
  5. Assert rowcount == 27, otherwise ROLLBACK.
  6. Post-delete verification from a fresh connection.

WHY foreign_keys = OFF for this one maintenance connection:
  product.weight_category_id still carries a dangling FK clause
  `REFERENCES product_weight_categories(id) ON DELETE SET NULL`, but that table
  was dropped by the 2026-10-14 migration (models/_init.py:1084-1088). All
  1287 rows have NULL in that column, so the FK never fires semantically; yet
  SQLite still resolves the missing target table when preparing a DELETE under
  FK=ON and raises "no such table: main.product_weight_categories".
  Rehearsal on an in-memory copy of the backup proved FK=OFF deletes exactly
  27 rows with integrity ok and no new FK violations. No schema is changed.

This script is intentionally kept as an audit artifact.
"""
import datetime
import os
import sqlite3
import sys

DB = r'D:/WORKLOG-APP/worklog.db'
# Backup already produced and verified by the first (rolled-back) attempt.
BAK = r'D:/BAK/worklog_20261114_1255.db'

# Verified by a prior SELECT against the live DB (see conversation 2026-11-14).
EXPECTED_IDS = list(range(782, 809))          # 27 ids: 782..808
EXPECTED_TOTAL_BEFORE = 1287
EXPECTED_CAT141 = 27
CATEGORY_ID = 141


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


def counts(con):
    return {
        'product_total': con.execute('SELECT COUNT(*) FROM product').fetchone()[0],
        'cat141': con.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                              (CATEGORY_ID,)).fetchone()[0],
        'shipping_records': con.execute('SELECT COUNT(*) FROM shipping_records').fetchone()[0],
        'inbound_records': con.execute('SELECT COUNT(*) FROM inbound_records').fetchone()[0],
        'loading_order_records': con.execute('SELECT COUNT(*) FROM loading_order_records').fetchone()[0],
        'voice_phrase_mapping': con.execute('SELECT COUNT(*) FROM voice_phrase_mapping').fetchone()[0],
        'product_units': con.execute('SELECT COUNT(*) FROM product_units').fetchone()[0],
        'category_141_exists': con.execute(
            'SELECT COUNT(*) FROM product_categories WHERE id=?',
            (CATEGORY_ID,)).fetchone()[0],
    }


# ---- 1. backup (reuse the verified snapshot, never overwrite) ------------
if not os.path.exists(BAK):
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M')
    BAK = r'D:/BAK/worklog_%s.db' % stamp
    if os.path.exists(BAK):
        fail('backup target already exists: %s' % BAK)
    if not os.path.isdir(os.path.dirname(BAK)):
        fail('backup dir missing: %s' % os.path.dirname(BAK))
    src = sqlite3.connect(DB, timeout=30)
    src.execute('PRAGMA busy_timeout = 30000')
    dst = sqlite3.connect(BAK)
    src.backup(dst)
    dst.close()
    src.close()
    print('BACKUP created =', BAK)
else:
    print('BACKUP reused (already verified) =', BAK)
print('BACKUP size =', os.path.getsize(BAK))

# ---- 2. verify backup BEFORE deleting -----------------------------------
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
chk = b.execute('PRAGMA integrity_check').fetchone()[0]
bc = counts(b)
bak_ids = [r[0] for r in b.execute(
    'SELECT product_id FROM product WHERE category_id=? ORDER BY product_id',
    (CATEGORY_ID,))]
b.close()
print('BACKUP integrity_check =', chk)
print('BACKUP counts =', bc)
print('BACKUP cat141 ids match expected =', bak_ids == EXPECTED_IDS)
if chk != 'ok':
    fail('backup integrity_check failed')
if bc['product_total'] != EXPECTED_TOTAL_BEFORE or bc['cat141'] != EXPECTED_CAT141:
    fail('backup row counts do not match live state')
if bak_ids != EXPECTED_IDS:
    fail('backup does not contain the exact 27 ids')

# ---- 3-5. guarded delete ------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
# See module docstring. This is a one-off maintenance connection only.
con.execute('PRAGMA foreign_keys = OFF')
print('DELETE connection foreign_keys =',
      con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    live_ids = [r[0] for r in cur.execute(
        'SELECT product_id FROM product WHERE category_id=? ORDER BY product_id',
        (CATEGORY_ID,))]
    if live_ids != EXPECTED_IDS:
        fail('live ids changed since pre-check: %s' % live_ids)
    # Extra safety: prove no row to be deleted has a non-NULL dangling FK value,
    # and no child row in the only inbound-FK table points at these ids.
    nonnull = cur.execute(
        'SELECT COUNT(*) FROM product WHERE category_id=? '
        'AND weight_category_id IS NOT NULL', (CATEGORY_ID,)).fetchone()[0]
    child = cur.execute(
        'SELECT COUNT(*) FROM voice_phrase_mapping WHERE product_id IN (%s)'
        % ','.join('?' * len(EXPECTED_IDS)), EXPECTED_IDS).fetchone()[0]
    print('PRE-DELETE guard: weight_category_id non-null =', nonnull,
          '| voice_phrase_mapping refs =', child)
    if nonnull != 0 or child != 0:
        fail('unexpected FK participation; aborting')
    ph = ','.join('?' * len(EXPECTED_IDS))
    cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id = ?' % ph,
                EXPECTED_IDS + [CATEGORY_ID])
    deleted = cur.rowcount
    print('DELETE rowcount =', deleted)
    if deleted != EXPECTED_CAT141:
        con.rollback()
        fail('rowcount %d != %d, rolled back' % (deleted, EXPECTED_CAT141))
    con.commit()
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()
print('DELETED IDS =', ','.join(map(str, EXPECTED_IDS)))

# ---- 6. post-delete verification ---------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
after = counts(v)
print('AFTER counts =', after)
print('CHECK product_total 1287->1260 =', after['product_total'] == 1260)
print('CHECK cat141 27->0 =', after['cat141'] == 0)
print('CHECK node 141 still exists =', after['category_141_exists'] == 1)
# The Flask app is live and can insert new order rows, so only assert no-loss.
not_decreased = all(
    after[k] >= bc[k] for k in
    ('shipping_records', 'inbound_records', 'loading_order_records'))
print('CHECK order/record tables not decreased =', not_decreased)
print('CHECK voice_phrase_mapping still 0 =', after['voice_phrase_mapping'] == 0)
print('CHECK product_units still 83 =', after['product_units'] == 83)
print('CHECK parent node 31 subtree now =',
      v.execute('SELECT COUNT(*) FROM product WHERE category_id IN '
               '(SELECT id FROM product_categories WHERE parent_id=31)').fetchone()[0])
print('--- product_units rows mentioning RA (kept, text-based) ---')
for r in v.execute("SELECT * FROM product_units WHERE product_name LIKE '%RA%' "
                   "OR product_name LIKE '%弹力胶%'"):
    print(' ', r)
print('--- integrity_check live =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('--- foreign_key_check live =', v.execute('PRAGMA foreign_key_check').fetchall()[:5])
v.close()

if after['product_total'] != 1260 or after['cat141'] != 0:
    fail('post-delete verification failed; restore from %s' % BAK)
print('DONE')
