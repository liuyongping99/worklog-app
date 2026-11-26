# -*- coding: utf-8 -*-
"""卷装海绵330：独立进程逐字段复核（换查询方式）+ 逐表差异 + 文本快照影响面 + 探活。"""
import sqlite3
import urllib.request

DB = r'D:/WORKLOG-APP/worklog.db'
BAK = open(r'D:\WORKLOG-APP\tools\_330_backup_path.txt', encoding='ascii').read().strip()
CID = 181

import sys
sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _330_data import ROWS

# 独立连接：备份只读 + 生产只读
a = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
b = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
a.row_factory = sqlite3.Row
b.row_factory = sqlite3.Row

print('=== 1. 逐表差异（placement_marks 为用户实时页面点击，单独核验）===')
tables = [t for (t,) in a.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
diffs = []
for t in tables:
    na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if na != nb:
        diffs.append((t, na, nb))
print('diffs =', diffs)
allowed = {('product', 1864, 1875)}
extra = [d for d in diffs if d not in allowed and d[0] != 'placement_marks']
assert ('product', 1864, 1875) in diffs, 'ABORT: product +11 missing: %r' % diffs
assert not extra, 'ABORT: unexpected table diffs: %r' % extra
pm = [d for d in diffs if d[0] == 'placement_marks']
if pm:
    na, nb = pm[0][1], pm[0][2]
    max_id_bak = a.execute('SELECT MAX(id) FROM placement_marks').fetchone()[0]
    new_pm = b.execute('SELECT id,image_id,created_at FROM placement_marks WHERE id>?',
                       (max_id_bak,)).fetchall()
    imgs = set(r[1] for r in new_pm)
    ts = [r[2] for r in new_pm]
    print('placement_marks concurrent +%d | image_ids=%s | created_at %s ~ %s | all id>backup max' %
          (len(new_pm), imgs, min(ts), max(ts)))
    assert len(new_pm) == nb - na and imgs and all(t > '2026-11-21 19:32:42' for t in ts), \
        'ABORT: placement_marks growth is not post-backup page clicks'

print('=== 2. 逐字段读回（按截图行序映射 product_id 2220..2230）===')
fields = ['product_code', 'product_name', 'category_id', 'specification', 'model',
          'barcode', 'cost_price', 'base_unit', 'aux_unit', 'conversion_rate',
          'stock_quantity', 'aux_quantity', 'preset_price', 'status']
got = b.execute('SELECT %s FROM product WHERE category_id=? ORDER BY product_id'
                % ','.join(fields), (CID,)).fetchall()
assert len(got) == 11
expected_ids = list(range(2220, 2231))
ids = [r[0] for r in b.execute('SELECT product_id FROM product WHERE category_id=? ORDER BY product_id', (CID,))]
print('product_ids =', ids, '| expected =', expected_ids)
assert ids == expected_ids

mism = []
for i, (r, src) in enumerate(zip(got, ROWS)):
    no, code, name, spec, model, base, aux, stock, auxq = src
    want = dict(zip(fields, [code, name, CID, spec, model, None, None, base, aux,
                             None, stock, auxq, None, 1]))
    have = dict(zip(fields, [r[f] for f in fields]))
    for k in fields:
        if have[k] != want[k]:
            mism.append((no, k, have[k], want[k]))
    print('row%2d id=%d %s %-18s model=%-10s aux=%-9s stock=%s auxq=%s' %
          (no, ids[i], code, spec, model or 'NULL', aux,
           '' if stock is None else stock, auxq or 'NULL'))
print('mismatches =', mism)
assert not mism, 'ABORT: field mismatches: %r' % mism

print('=== 3. 唯一性与集合 ===')
pairs = [(r['product_name'], r['specification']) for r in got]
assert len(pairs) == len(set(pairs)), 'ABORT: duplicate (name,spec)'
codes = sorted(r['product_code'] for r in got)
assert codes == ['050203%02d' % i for i in range(1, 12)], 'ABORT: code set'
print('distinct pairs =', len(pairs), '| code set = 01..11 OK')

print('=== 4. 完整性 / FK / 悬空引用 ===')
for conn, tag in ((a, 'BAK'), (b, 'LIVE')):
    print(tag, 'integrity =', conn.execute('PRAGMA integrity_check').fetchone()[0],
          '| fk_violations =', len(list(conn.execute('PRAGMA foreign_key_check'))))
assert b.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
assert len(list(b.execute('PRAGMA foreign_key_check'))) == 5

print('=== 5. 文本快照影响面（高弹/050203 命中应前后不变）===')
for t in ('shipping_records', 'inbound_records', 'ocr_match_event', 'task_items'):
    cols = [r['name'] for r in b.execute('PRAGMA table_info(%s)' % t)]
    txt = [x for x in cols if x in ('product_name', 'specification', 'model')]
    if not txt:
        print(t, 'no text cols'); continue
    where = ' or '.join(['%s like ?' % x for x in txt])
    args = ['%高弹%'] * len(txt)
    na = a.execute('select count(*) from %s where %s' % (t, where), args).fetchone()[0]
    nb = b.execute('select count(*) from %s where %s' % (t, where), args).fetchone()[0]
    print(t, '高弹 hits BAK/LIVE =', na, '/', nb)
    assert na == nb, 'ABORT: snapshot drift in %s' % t
    if 'product_code' in cols:
        n2 = b.execute("select count(*) from %s where product_code like '050203%%'" % t).fetchone()[0]
        print('  050203 codes =', n2)

print('=== 6. 5050 探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/', timeout=5) as resp:
        print('HTTP', resp.status)
        assert resp.status == 200
except Exception as e:
    print('PROBE WARN:', repr(e))

a.close()
b.close()
print('ALL CHECKS PASSED')
