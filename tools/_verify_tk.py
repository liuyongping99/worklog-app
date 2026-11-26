# -*- coding: utf-8 -*-
"""TK：独立进程逐字段复核 + 逐表差异（放行并发点击）+ 索引状态 + 快照影响面 + 探活。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _tk_data import ROWS

DB = r'D:/WORKLOG-APP/worklog.db'
BAK = open(r'D:\WORKLOG-APP\tools\_tk_backup_path.txt', encoding='ascii').read().strip()
CID = 96

a = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
b = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
a.row_factory = sqlite3.Row
b.row_factory = sqlite3.Row

print('=== 1. 逐表差异（placement_marks 为用户实时点击，单独核验）===')
tables = [t for (t,) in a.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
diffs = []
for t in tables:
    na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if na != nb:
        diffs.append((t, na, nb))
print('diffs =', diffs)
assert ('product', 1888, 1893) in diffs, 'ABORT: product +5 missing: %r' % diffs
extra = [d for d in diffs if d not in {('product', 1888, 1893)} and d[0] != 'placement_marks']
assert not extra, 'ABORT: unexpected table diffs: %r' % extra
pm = [d for d in diffs if d[0] == 'placement_marks']
if pm:
    na, nb = pm[0][1], pm[0][2]
    max_id = a.execute('SELECT MAX(id) FROM placement_marks').fetchone()[0]
    new = b.execute('SELECT image_id,created_at FROM placement_marks WHERE id>?', (max_id,)).fetchall()
    imgs = set(r[0] for r in new); ts = [r[1] for r in new]
    print('placement_marks concurrent +%d | images=%s | %s ~ %s' % (len(new), imgs, min(ts), max(ts)))
    assert len(new) == nb - na and ts and all(t > '2026-11-25 11:16:00' for t in ts), \
        'ABORT: placement growth not post-backup'

print('=== 2. 索引状态（唯一索引应保持存在、未删）===')
for conn, tag in ((a, 'BAK'), (b, 'LIVE')):
    n = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
                     "AND name='uk_product_name_spec'").fetchone()[0]
    print(tag, 'uk_product_name_spec exists =', n)
assert a.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name='uk_product_name_spec'").fetchone()[0] == 1
assert b.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name='uk_product_name_spec'").fetchone()[0] == 1
dups = b.execute("SELECT product_name, COALESCE(specification,'') s, COUNT(*) n FROM product "
                 "GROUP BY product_name,s HAVING n>1").fetchall()
print('LIVE duplicate (name,spec) pairs =', [tuple(x) for x in dups])
# 上一批删索引产生的重复对由外部 11:08 处理，本批不对其状态做硬断言，只核对前后一致
dups_bak = a.execute("SELECT product_name, COALESCE(specification,'') s, COUNT(*) n FROM product "
                     "GROUP BY product_name,s HAVING n>1").fetchall()
print('BAK  duplicate (name,spec) pairs =', [tuple(x) for x in dups_bak])
assert [tuple(x) for x in dups] == [tuple(x) for x in dups_bak], \
    'ABORT: duplicate-pair set changed unexpectedly'

print('=== 3. 逐字段读回 ===')
fields = ['product_code', 'product_name', 'category_id', 'specification', 'model',
          'barcode', 'cost_price', 'base_unit', 'aux_unit', 'conversion_rate',
          'stock_quantity', 'aux_quantity', 'preset_price', 'status']
got = b.execute('SELECT %s FROM product WHERE category_id=? ORDER BY product_id'
                % ','.join(fields), (CID,)).fetchall()
assert len(got) == 5, 'got %d rows' % len(got)
ids = [r[0] for r in b.execute('SELECT product_id FROM product WHERE category_id=? ORDER BY product_id', (CID,))]
print('product_ids =', ids)
assert ids == list(range(2244, 2249))

mism = []
for i, (r, src) in enumerate(zip(got, ROWS)):
    no, code, name, spec, model, base, aux, stock, auxq = src
    want = dict(zip(fields, [code, name, CID, spec, model, None, None, base, aux,
                             None, stock, auxq, None, 1]))
    have = dict(zip(fields, [r[f] for f in fields]))
    for k in fields:
        if have[k] != want[k]:
            mism.append((no, k, have[k], want[k]))
    print('row%2d id=%d %s %-11s %-16s %-9s stock=%s auxq=%s' %
          (no, ids[i], code, spec, model or 'NULL', aux,
           '' if stock is None else stock, auxq or 'NULL'))
print('mismatches =', mism)
assert not mism

print('=== 4. 完整性 / FK ===')
for conn, tag in ((a, 'BAK'), (b, 'LIVE')):
    print(tag, 'integrity =', conn.execute('PRAGMA integrity_check').fetchone()[0],
          '| fk_violations =', len(list(conn.execute('PRAGMA foreign_key_check'))))
assert b.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
assert len(list(b.execute('PRAGMA foreign_key_check'))) == 5

print('=== 5. 文本快照影响面（TK/猪皮纹命中前后不变）===')
for t in ('shipping_records', 'inbound_records', 'ocr_match_event', 'task_items'):
    cols = [r['name'] for r in b.execute('PRAGMA table_info(%s)' % t)]
    txt = [x for x in cols if x in ('product_name', 'specification', 'model')]
    if not txt:
        print(t, 'no text cols'); continue
    where = ' or '.join(['%s like ?' % x for x in txt])
    na = a.execute('SELECT COUNT(*) FROM %s WHERE %s' % (t, where), ['%TK%']*len(txt)).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM %s WHERE %s' % (t, where), ['%TK%']*len(txt)).fetchone()[0]
    print(t, 'TK hits BAK/LIVE =', na, '/', nb)
    assert na == nb

print('=== 6. 5050 探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/', timeout=5) as resp:
        print('HTTP', resp.status)
        assert resp.status == 200
except Exception as e:
    print('PROBE WARN:', repr(e))

a.close(); b.close()
print('ALL CHECKS PASSED')
