# -*- coding: utf-8 -*-
"""一次性：删除「纸类(2) / 腊光纸(18)」下的 8 条 product 记录。

安全链（CLAUDE.md「商品档案批量维护 SOP」B 六步）：
  1. 只读预检见 tools/_precheck_delete_cat18.py（已跑，清单完全匹配）。
  2. WAL 安全在线备份 -> D:/BAK/worklog_YYYYMMDD_HHMM.db，验证 integrity + 行数 + 8 个 id。
  3. 备份副本载入 :memory: 演练：先实测 FK=ON 的悬空外键报错，再 FK=OFF 跑 DELETE 验证
     rowcount / integrity / 节点保留 / 无新增 FK 违规。演练通过才碰生产库。
  4. 生产库：一次性维护连接 FK=OFF + BEGIN IMMEDIATE + 显式 id 清单 + 双保险
     DELETE ... WHERE product_id IN (...) AND category_id = 18 + rowcount 断言 + 任一失败 rollback。
  5. 独立进程复核（见本脚本末尾另起的 verify 段 / 及 tools/_verify_delete_cat18.py）。

为何 FK=OFF：product.weight_category_id 仍带悬空 FK 子句指向已 DROP 的
product_weight_categories（models/_init.py:1084-1088），该列全表 NULL 语义上不触发，
但 FK=ON 时 SQLite 准备 DELETE 语句仍解析目标表并抛
"no such table: main.product_weight_categories"。本脚本不改 schema、不改应用连接。

本脚本保留在 tools/ 作审计凭证。
"""
import datetime
import os
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
BAK_DIR = r'D:/BAK'
CATEGORY_ID = 18
EXPECTED_IDS = [268, 269, 270, 271, 272, 273, 281, 1233]
EXPECTED_CODES = ['010801', '010802', '010803', '010804', '010805', '010806', '010807', '010808']
EXPECTED_TOTAL_BEFORE = 1318
EXPECTED_CAT18_BEFORE = 8
EXPECTED_TOTAL_AFTER = EXPECTED_TOTAL_BEFORE - len(EXPECTED_IDS)


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


def row_ids(con, where='category_id=?'):
    return [r[0] for r in con.execute(
        'SELECT product_id FROM product WHERE ' + where + ' ORDER BY product_id',
        (CATEGORY_ID,))]


def snapshot(con):
    return {
        'product_total': con.execute('SELECT COUNT(*) FROM product').fetchone()[0],
        'cat18': con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
        'node18_exists': con.execute('SELECT COUNT(*) FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()[0],
        'shipping_records': con.execute('SELECT COUNT(*) FROM shipping_records').fetchone()[0],
        'inbound_records': con.execute('SELECT COUNT(*) FROM inbound_records').fetchone()[0],
        'loading_order_records': con.execute('SELECT COUNT(*) FROM loading_order_records').fetchone()[0],
        'voice_phrase_mapping': con.execute('SELECT COUNT(*) FROM voice_phrase_mapping').fetchone()[0],
        'product_units': con.execute('SELECT COUNT(*) FROM product_units').fetchone()[0],
    }


# ---- 2. WAL 在线备份 -----------------------------------------------------
if not os.path.isdir(BAK_DIR):
    fail('backup dir missing: ' + BAK_DIR)
stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = os.path.join(BAK_DIR, 'worklog_%s.db' % stamp).replace('\\', '/')
if os.path.exists(BAK):
    fail('backup target already exists (refuse to overwrite): ' + BAK)

src = sqlite3.connect(DB, timeout=30)
src.execute('PRAGMA busy_timeout = 30000')
dst = sqlite3.connect(BAK)
src.backup(dst)
dst.close()
src.close()
print('BACKUP created =', BAK, '| size =', os.path.getsize(BAK))

b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
chk = b.execute('PRAGMA integrity_check').fetchone()[0]
bs = snapshot(b)
b_ids = row_ids(b)
b_codes = [r[0] for r in b.execute(
    'SELECT product_code FROM product WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,))]
b.close()
print('BACKUP integrity_check =', chk)
print('BACKUP snapshot =', bs)
print('BACKUP ids =', b_ids)
print('BACKUP codes =', b_codes)
if chk != 'ok':
    fail('backup integrity_check failed')
if bs['product_total'] != EXPECTED_TOTAL_BEFORE or bs['cat18'] != EXPECTED_CAT18_BEFORE:
    fail('backup counts differ from expected live baseline')
if b_ids != sorted(EXPECTED_IDS):
    fail('backup ids differ from explicit list')
if b_codes != sorted(EXPECTED_CODES):
    fail('backup codes differ from explicit list')

# ---- 3. 备份内存副本演练 --------------------------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.execute('PRAGMA foreign_keys = ON')
fk_on_err = ''
try:
    mem.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id = ?'
                % ','.join('?' * len(EXPECTED_IDS)), EXPECTED_IDS + [CATEGORY_ID])
except sqlite3.Error as e:
    fk_on_err = str(e)
    mem.rollback()
print('REHEARSAL FK=ON error =', repr(fk_on_err))
if 'product_weight_categories' not in fk_on_err:
    fail('expected dangling-FK error did not appear; refusing to bypass FK blindly')

mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
fk_before = [tuple(r) for r in mem.execute('PRAGMA foreign_key_check')]
cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id = ?'
            % ','.join('?' * len(EXPECTED_IDS)), EXPECTED_IDS + [CATEGORY_ID])
reh_rowcount = cur.rowcount
mem.commit()
reh = snapshot(mem)
fk_after = [tuple(r) for r in mem.execute('PRAGMA foreign_key_check')]
reh_integrity = mem.execute('PRAGMA integrity_check').fetchone()[0]
mem.close()
print('REHEARSAL rowcount =', reh_rowcount, '| snapshot =', reh)
print('REHEARSAL integrity_check =', reh_integrity)
print('REHEARSAL fk_violations before/after =', len(fk_before), '/', len(fk_after))
if reh_rowcount != 8 or reh['cat18'] != 0 or reh['product_total'] != EXPECTED_TOTAL_AFTER:
    fail('rehearsal delete did not produce expected counts')
if reh['node18_exists'] != 1 or reh_integrity != 'ok':
    fail('rehearsal integrity / category node check failed')
if len(fk_after) != len(fk_before):
    fail('rehearsal introduced new FK violations')
print('REHEARSAL PASSED')

# ---- 4. 生产库写入 -------------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')
print('LIVE DELETE connection foreign_keys =', con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    live_ids = [r[0] for r in cur.execute(
        'SELECT product_id FROM product WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,))]
    live_total = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if live_ids != sorted(EXPECTED_IDS):
        fail('live ids changed since precheck: %s' % live_ids)
    if live_total != EXPECTED_TOTAL_BEFORE:
        fail('live product total changed since precheck: %s' % live_total)
    ph = ','.join('?' * len(EXPECTED_IDS))
    nonnull = cur.execute(
        'SELECT COUNT(*) FROM product WHERE category_id=? AND weight_category_id IS NOT NULL',
        (CATEGORY_ID,)).fetchone()[0]
    child = cur.execute(
        'SELECT COUNT(*) FROM voice_phrase_mapping WHERE product_id IN (%s)' % ph,
        EXPECTED_IDS).fetchone()[0]
    print('PRE-DELETE guard: weight_category_id non-null =', nonnull,
          '| voice_phrase_mapping refs =', child)
    if nonnull != 0 or child != 0:
        fail('unexpected FK participation; aborting')
    cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id = ?' % ph,
                EXPECTED_IDS + [CATEGORY_ID])
    deleted = cur.rowcount
    print('DELETE rowcount =', deleted)
    if deleted != len(EXPECTED_IDS):
        con.rollback()
        fail('rowcount %d != %d, rolled back' % (deleted, len(EXPECTED_IDS)))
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

# ---- 5. 同进程快速自检（独立进程复核另跑 tools/_verify_delete_cat18.py）----
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
after = snapshot(v)
print('AFTER snapshot =', after)
print('AFTER integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('AFTER codes 0108xx remaining =', [tuple(r) for r in v.execute(
    "SELECT product_id, product_code, product_name FROM product WHERE product_code LIKE '0108%'")])
print('AFTER names containing 光纸 =', [tuple(r) for r in v.execute(
    "SELECT product_id, product_code, product_name FROM product WHERE product_name LIKE '%光纸%'")])
v.close()
if after['product_total'] != EXPECTED_TOTAL_AFTER or after['cat18'] != 0 or after['node18_exists'] != 1:
    fail('post-delete verification failed; restore from ' + BAK)
print('DONE | ROLLBACK COPY =', BAK)
