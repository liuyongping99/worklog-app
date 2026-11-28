"""Placement image parity harness: capture / compare behaviour before and after
parameterising the three placement-image classes.

Usage:
    python tools/_verify_placement_parity.py --save <path.json>
    python tools/_verify_placement_parity.py --compare <path.json>

2026-11-26 note: the original baseline was archived with output/ to
D:\BAK\worklog_cleanup_20261126_1924\output\placement_baseline.json;
pass that path to --compare (output/ itself is now gitignored).

Why this exists:
    PlacementImage / LoadingPlacementImage / InboundPlacementImage look 0.867
    similar, but they are NOT identical: delete_by_record returns int for the
    first two and a file-path list for inbound; get_marks selects different
    columns; delete_last_mark uses different SQL; shipping create delegates to
    ShippingImage.create.  A snapshot of SQL effects AND return values is the
    only safe way to prove a refactor changed nothing.

The harness uses a throwaway SQLite DB seeded from the real DDL, patches get_db
and _safe_remove_file in every module that defines or re-exports the classes,
and runs the same 26 calls against all three classes.
"""
import argparse
import importlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime as _RealDatetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
DB = os.path.join(ROOT, 'worklog.db')

TABLES = [
    'shipping_images', 'loading_order_images', 'inbound_images',
    'placement_marks', 'loading_placement_marks', 'inbound_placement_marks',
]
CLASSES = ['PlacementImage', 'LoadingPlacementImage', 'InboundPlacementImage']

CASES = [
    ('create_none_sort', lambda C: C.create(100, 10, r'D:\upload\new.png', 'new.png', None)),
    ('create_explicit_sort', lambda C: C.create(100, 10, r'D:\upload\new.png', 'new.png', 7)),
    ('parse_circles_json', lambda C: C._parse_circles('[{"x":0.1}]')),
    ('parse_circles_bad', lambda C: C._parse_circles('not json')),
    ('parse_circles_none', lambda C: C._parse_circles(None)),
    ('get_by_record', lambda C: C.get_by_record(10)),
    ('get_by_id', lambda C: C.get_by_id(1)),
    ('get_by_id_missing', lambda C: C.get_by_id(999)),
    ('set_circles', lambda C: C.set_circles(1, [{'x': 0.2}])),
    ('set_circles_empty', lambda C: C.set_circles(1, None)),
    ('set_mark_scale', lambda C: C.set_mark_scale(1, 2.5)),
    ('set_mark_scale_bad', lambda C: C.set_mark_scale(1, 'x')),
    ('set_mark_scale_zero', lambda C: C.set_mark_scale(1, 0)),
    ('set_mark_scale_high', lambda C: C.set_mark_scale(1, 99)),
    ('set_loose_count', lambda C: C.set_loose_count(1, 0.25)),
    ('set_loose_count_neg', lambda C: C.set_loose_count(1, -3)),
    ('set_loose_count_bad', lambda C: C.set_loose_count(1, 'x')),
    ('set_manual_count_none', lambda C: C.set_manual_count(1, None)),
    ('set_manual_count_empty', lambda C: C.set_manual_count(1, '')),
    ('set_manual_count_num', lambda C: C.set_manual_count(1, '12.7')),
    ('set_manual_count_bad', lambda C: C.set_manual_count(1, 'abc')),
    ('set_unload_true', lambda C: C.set_unload(1, True)),
    ('set_unload_false', lambda C: C.set_unload(1, False)),
    ('delete', lambda C: C.delete(1)),
    ('delete_missing', lambda C: C.delete(999)),
    ('add_mark', lambda C: C.add_mark(1, 0.1, 0.2, 3.0)),
    ('get_marks', lambda C: C.get_marks(1)),
    ('delete_last_mark', lambda C: C.delete_last_mark(1)),
    ('delete_last_mark_empty', lambda C: C.delete_last_mark(999)),
    ('delete_by_record', lambda C: C.delete_by_record(10)),
]


class _FixedDatetime:
    @staticmethod
    def now():
        return _RealDatetime(2026, 1, 2, 3, 4, 5)


def _ddls():
    src = sqlite3.connect(DB)
    out = {}
    for t in TABLES:
        row = src.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)
        ).fetchone()
        if not row:
            raise RuntimeError('missing table DDL: ' + t)
        out[t] = row[0]
    src.close()
    return out


DDLS = None
PATH = None
REMOVED = []


def _fake_get_db():
    conn = sqlite3.connect(PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _fake_remove(file_path, upload_root=None):
    REMOVED.append(str(file_path))


def _reset():
    conn = sqlite3.connect(PATH)
    for t in TABLES:
        conn.execute('DROP TABLE IF EXISTS ' + t)
        conn.execute(DDLS[t])
    for t, order_pk in (
        ('shipping_images', 100), ('loading_order_images', 200), ('inbound_images', 300)
    ):
        conn.execute(
            'INSERT INTO %s (id, order_pk, file_path, original_name, created_at, source, '
            'record_pk, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?, ?)' % t,
            (1, order_pk, r'D:\upload\one.png', 'one.png', '2026-01-01 00:00:00',
             'placement', 10, 0))
        conn.execute(
            'INSERT INTO %s (id, order_pk, file_path, original_name, created_at, source, '
            'record_pk, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?, ?)' % t,
            (2, order_pk, r'D:\upload\two.png', 'two.png', '2026-01-01 00:00:00',
             'placement', 10, 1))
        conn.execute(
            'INSERT INTO %s (id, order_pk, file_path, original_name, created_at, source, '
            'record_pk, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?, ?)' % t,
            (3, order_pk, r'D:\upload\ocr.png', 'ocr.png', '2026-01-01 00:00:00',
             'upload', 10, 2))
    for t in ('placement_marks', 'loading_placement_marks', 'inbound_placement_marks'):
        conn.execute(
            'INSERT INTO %s (image_id, seq, x_ratio, y_ratio, mark_r, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?)' % t,
            (1, 1, 0.1, 0.2, 0.0, '2026-01-01 00:00:00'))
        conn.execute(
            'INSERT INTO %s (image_id, seq, x_ratio, y_ratio, mark_r, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?)' % t,
            (1, 2, 0.3, 0.4, 0.0, '2026-01-01 00:00:00'))
    conn.commit()
    conn.close()
    REMOVED[:] = []


def _dump():
    conn = sqlite3.connect(PATH)
    conn.row_factory = sqlite3.Row
    out = {}
    for t in TABLES:
        out[t] = [dict(r) for r in conn.execute('SELECT * FROM ' + t + ' ORDER BY id')]
    conn.close()
    return out


def _jsonable(v):
    try:
        json.dumps(v)
        return v
    except TypeError:
        return repr(v)


def capture():
    global DDLS, PATH
    DDLS = _ddls()
    fd, PATH = tempfile.mkstemp(suffix='.db', prefix='placement_parity_')
    os.close(fd)

    mods = [importlib.import_module('models.orders')]
    try:
        mods.append(importlib.import_module('models.order_placements'))
    except ImportError:
        pass

    patchers = []
    for m in mods:
        patchers.append(mock.patch.object(m, 'get_db', new=_fake_get_db))
        if hasattr(m, '_safe_remove_file'):
            patchers.append(mock.patch.object(m, '_safe_remove_file', new=_fake_remove))
        if hasattr(m, 'datetime'):
            patchers.append(mock.patch.object(m, 'datetime', new=_FixedDatetime))

    result = {}
    try:
        for p in patchers:
            p.start()
        orders = importlib.import_module('models.orders')
        for cname in CLASSES:
            cls = getattr(orders, cname)
            for case_name, call in CASES:
                _reset()
                entry = {'return': None, 'error': None}
                try:
                    entry['return'] = _jsonable(call(cls))
                except Exception as exc:
                    entry['error'] = '%s: %s' % (type(exc).__name__, exc)
                entry['files'] = list(REMOVED)
                entry['db'] = _dump()
                result['%s.%s' % (cname, case_name)] = entry
    finally:
        for p in reversed(patchers):
            p.stop()
        try:
            os.unlink(PATH)
        except OSError:
            pass
    return result


def _flatten_diff(a, b, prefix=''):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append('%s/%s: missing on one side' % (prefix, k))
            else:
                out.extend(_flatten_diff(a[k], b[k], prefix + '/' + str(k)))
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append('%s: list length %d vs %d' % (prefix, len(a), len(b)))
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(_flatten_diff(x, y, '%s[%d]' % (prefix, i)))
    elif a != b:
        out.append('%s: %r vs %r' % (prefix, a, b))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--save', help='write baseline JSON to this path')
    ap.add_argument('--compare', help='compare current behaviour to this baseline')
    args = ap.parse_args()
    if not args.save and not args.compare:
        ap.error('need --save or --compare')

    current = capture()
    if args.save:
        os.makedirs(os.path.dirname(args.save), exist_ok=True)
        with open(args.save, 'w', encoding='utf-8') as f:
            json.dump(current, f, ensure_ascii=False, indent=1, sort_keys=True)
        print('saved %d cases -> %s' % (len(current), args.save))
        return

    with open(args.compare, encoding='utf-8') as f:
        baseline = json.load(f)
    diffs = []
    for key in sorted(set(baseline) | set(current)):
        if key not in baseline or key not in current:
            diffs.append('%s: missing on one side' % key)
            continue
        diffs.extend(_flatten_diff(baseline[key], current[key], key))
    if diffs:
        print('PARITY FAILED: %d difference(s)' % len(diffs))
        for line in diffs[:60]:
            print(' ', line)
        raise SystemExit(1)
    print('PARITY OK: %d cases, %d classes, byte-for-byte equal' %
          (len(current), len(CLASSES)))


if __name__ == '__main__':
    main()
