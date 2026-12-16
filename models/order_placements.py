"""摆放图 + 点击计数点：出货 / 装柜 / 入库三页共用的一份实现。

差异全部收进 PlacementSpec 白名单（表名、marks 列、删除策略、create 策略），
共性只写一遍。表名只能来自 SPECS —— 与 stock_posting.PostingSpec 同构：
外部传参不进 SQL 字符串，避免注入面和拼错面。

三个原类名由 _build_class() 生成，公开方法签名、返回类型、SQL 效果逐一保持：
  · shipping / loading 的 delete_by_record 返回删除行数(int)
  · inbound 的 delete_by_record 返回被删文件路径列表(list)
  · inbound 的 get_marks 只查 5 列；delete_last_mark 按 id 删
  · shipping 的 create 委托 ShippingImage.create(sort_order 跨 source 取 max+1)
"""
import json as _json
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from ._db import get_db
from ._files import _safe_remove_file
from .audit import AuditLog


@dataclass(frozen=True)
class PlacementSpec:
    class_name: str
    image_table: str
    marks_table: str
    source: str = 'placement'
    mark_columns: str = '*'
    last_mark_by_id: bool = False
    delete_record_batch: bool = False
    create_impl: Callable = None
    kind: str = ''
    doc: str = ''


def _relative_path(file_path: str) -> str:
    """返回相对于 upload 目录的路径（URL 用），三页原实现逐字一致。"""
    if 'upload\\' in file_path:
        path = file_path.split('upload\\')[-1]
    elif 'upload/' in file_path:
        path = file_path.split('upload/')[-1]
    else:
        path = file_path
    return path.replace('\\', '/')


def _parse_circles(raw):
    """把 DB 里的 circles 文本解析成列表；异常/null 返回空列表。"""
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        return list(raw)
    try:
        val = _json.loads(raw)
        return val if isinstance(val, list) else []
    except Exception:
        return []


def _create_shipping(order_pk, record_pk, file_path, original_name='', sort_order=None):
    """出货摆放图沿用 ShippingImage.create 的口径（不改 sort_order 语义）。"""
    from .orders import ShippingImage
    return ShippingImage.create(
        order_pk=order_pk, file_path=file_path, original_name=original_name,
        source='placement', record_pk=record_pk, sort_order=sort_order)


def _make_direct_create(spec):
    def create(order_pk, record_pk, file_path, original_name='', sort_order=None):
        conn = get_db()
        cursor = conn.cursor()
        if sort_order is None:
            cursor.execute(
                'SELECT COALESCE(MAX(sort_order), -1) + 1 AS next FROM %s '
                'WHERE order_pk = ? AND source = ?' % spec.image_table,
                (order_pk, spec.source))
            sort_order = cursor.fetchone()['next']
        cursor.execute(
            'INSERT INTO %s '
            '(order_pk, record_pk, file_path, original_name, source, sort_order, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)' % spec.image_table,
            (order_pk, record_pk, file_path, original_name, spec.source, sort_order,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        image_id = cursor.lastrowid
        conn.close()
        return image_id
    return create


def _direct_create_spec(spec):
    return _make_direct_create(spec)


def _build_class(spec: PlacementSpec):
    table = spec.image_table
    marks = spec.marks_table
    source = spec.source

    def _audit(action, image_id, detail=None, ref=None):
        """摆放图计数变更留痕(2026-12-15 第 2 批正确性收口)。

        为什么是「留痕」而不是「拦截」:
          订单锁定(is_locked)只拦**改单据内容**的动作(上传/删除摆放图);
          而现场点数、录散码、勾卸载绝大多数发生在**已锁定**的订单上
          (生产库实测 12,420 个计数点里 10,328 个在已锁单上)——
          那是发货流程的一部分,一刀切拦截会直接打断现场作业。
          所以口径是:**允许改,但必须留痕**,锁单后的计数变动可追溯。

        审计范围:任何「减少 / 改写」计数的动作(撤点、手动支数、散码、卸载、删图)。
        逐点「加计数点」不记 —— 高频(每点数一次一行),且点在图上肉眼可数;
        任何能把它改小 / 改掉的动作(撤点、覆盖支数、删图)都留了痕。
        """
        if ref is None:
            return
        order_pk, record_pk = ref
        payload = dict(detail or {})
        payload.update({'image_id': image_id, 'record_pk': record_pk})
        try:
            AuditLog.log(action, '%s_order' % spec.kind, order_pk, detail=payload)
        except Exception:
            # 审计写失败不阻断业务(与项目其它审计点一致)
            pass

    def _annotate(item):
        item['relative_path'] = _relative_path(item['file_path'])
        item['marks'] = get_marks(item['id'])
        item['n_marks'] = len(item['marks'])
        item['circles'] = _parse_circles(item.get('circles'))
        item['mark_scale'] = item.get('mark_scale') or 1
        item['loose_count'] = item.get('loose_count') or 0
        item['manual_count'] = item.get('manual_count')
        item['is_unload'] = bool(item.get('is_unload'))
        # 2026-12-12: 口径锚定 blueprints._record_page_common.eff_zhi（manual_count 优先 /
        # n_marks 回退 / is_unload 取负）。不直接 import：models → blueprints 属分层倒置，
        # 且公共模块顶层 `from models import Product` 会形成循环依赖。此处保留等价内联，
        # 守门测试：tests/test_eff_zhi.py（L2 清单内）——改口径须先改测试期望。
        # eff 用 item['n_marks'] 直接索引是安全的——L102 刚刚赋值过。
        eff = item['manual_count'] if item['manual_count'] is not None else item['n_marks']
        item['effective_zhi'] = eff
        item['signed_count'] = -eff if item['is_unload'] else eff
        return item

    def create(order_pk, record_pk, file_path, original_name='', sort_order=None):
        return spec.create_impl(order_pk, record_pk, file_path, original_name, sort_order)

    def get_by_record(record_pk):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM %s WHERE record_pk = ? AND source = '%s' "
            "ORDER BY sort_order ASC, id ASC" % (table, source),
            (record_pk,))
        rows = cursor.fetchall()
        conn.close()
        return [_annotate(dict(row)) for row in rows]

    def get_by_id(image_id):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM %s WHERE id = ? AND source = '%s'" % (table, source),
            (image_id,))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        return _annotate(dict(row))

    def set_circles(image_id, circles):
        raw = _json.dumps(circles, ensure_ascii=False) if circles else None
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE %s SET circles = ? WHERE id = ?' % table, (raw, image_id))
        conn.commit()
        conn.close()

    def set_mark_scale(image_id, scale):
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            scale = 1.0
        if scale <= 0:
            scale = 1.0
        scale = max(0.3, min(4.0, scale))
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE %s SET mark_scale = ? WHERE id = ?' % table, (scale, image_id))
        conn.commit()
        conn.close()
        return scale

    def set_loose_count(image_id, count):
        try:
            count = round(float(count), 1)
        except (TypeError, ValueError):
            count = 0
        if count < 0:
            count = 0
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT order_pk, record_pk, loose_count FROM %s WHERE id = ?' % table,
            (image_id,))
        row = cursor.fetchone()
        cursor.execute('UPDATE %s SET loose_count = ? WHERE id = ?' % table, (count, image_id))
        conn.commit()
        conn.close()
        _audit('placement_loose_count', image_id,
               {'count': count, 'prev': row['loose_count'] if row else None},
               ref=(row['order_pk'], row['record_pk']) if row else None)
        return count

    def set_manual_count(image_id, count):
        conn = get_db()
        cursor = conn.cursor()
        if count is None or count == '':
            count = None
        else:
            try:
                count = int(round(float(count)))
            except (TypeError, ValueError):
                count = 0
            if count < 0:
                count = 0
        cursor.execute(
            'SELECT order_pk, record_pk, manual_count FROM %s WHERE id = ?' % table,
            (image_id,))
        row = cursor.fetchone()
        if count is None:
            cursor.execute('UPDATE %s SET manual_count = NULL WHERE id = ?' % table, (image_id,))
        else:
            cursor.execute('UPDATE %s SET manual_count = ? WHERE id = ?' % table, (count, image_id))
            cursor.execute('DELETE FROM %s WHERE image_id = ?' % marks, (image_id,))
        conn.commit()
        conn.close()
        _audit('placement_manual_count', image_id,
               {'count': count, 'prev': row['manual_count'] if row else None,
                'cleared_marks': count is not None},
               ref=(row['order_pk'], row['record_pk']) if row else None)
        return count

    def set_unload(image_id, unload):
        flag = 1 if unload else 0
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT order_pk, record_pk, is_unload FROM %s WHERE id = ?' % table,
            (image_id,))
        row = cursor.fetchone()
        cursor.execute('UPDATE %s SET is_unload = ? WHERE id = ?' % table, (flag, image_id))
        conn.commit()
        conn.close()
        _audit('placement_unload', image_id,
               {'is_unload': flag, 'prev': row['is_unload'] if row else None},
               ref=(row['order_pk'], row['record_pk']) if row else None)
        return flag

    def delete(image_id):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT file_path, order_pk, record_pk FROM %s WHERE id = ? AND source = ?' % table,
            (image_id, source))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return False
        file_path = row['file_path']
        cursor.execute('DELETE FROM %s WHERE image_id = ?' % marks, (image_id,))
        cursor.execute('DELETE FROM %s WHERE id = ?' % table, (image_id,))
        conn.commit()
        conn.close()
        _safe_remove_file(file_path)
        _audit('placement_image_delete', image_id,
               {'file_path': file_path},
               ref=(row['order_pk'], row['record_pk']))
        return True

    def add_mark(image_id, x_ratio, y_ratio, mark_r=0.0):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COALESCE(MAX(seq), 0) + 1 FROM %s WHERE image_id = ?' % marks,
                       (image_id,))
        seq = cursor.fetchone()[0]
        cursor.execute(
            'INSERT INTO %s (image_id, seq, x_ratio, y_ratio, mark_r, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?)' % marks,
            (image_id, seq, x_ratio, y_ratio, mark_r,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        conn.close()
        return seq

    def get_marks(image_id):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT %s FROM %s WHERE image_id = ? ORDER BY seq ASC'
                       % (spec.mark_columns, marks), (image_id,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def delete_last_mark(image_id):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk, record_pk FROM %s WHERE id = ?' % table, (image_id,))
        row = cursor.fetchone()
        if spec.last_mark_by_id:
            cursor.execute(
                'SELECT id FROM %s WHERE image_id = ? ORDER BY seq DESC LIMIT 1' % marks,
                (image_id,))
            row_mark = cursor.fetchone()
            if not row_mark:
                conn.close()
                return []
            cursor.execute('DELETE FROM %s WHERE id = ?' % marks, (row_mark['id'],))
        else:
            cursor.execute('SELECT MAX(seq) FROM %s WHERE image_id = ?' % marks, (image_id,))
            max_seq = cursor.fetchone()[0]
            if max_seq is None:
                conn.close()
                return []
            cursor.execute('DELETE FROM %s WHERE image_id = ? AND seq = ?' % marks,
                           (image_id, max_seq))
        conn.commit()
        conn.close()
        marks_after = get_marks(image_id)
        _audit('placement_mark_undo', image_id,
               {'remaining': len(marks_after)},
               ref=(row['order_pk'], row['record_pk']) if row else None)
        return marks_after

    def delete_by_record(record_pk):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, file_path FROM %s WHERE record_pk = ? AND source = '%s'"
            % (table, source), (record_pk,))
        rows = cursor.fetchall()
        if spec.delete_record_batch:
            file_paths = [r['file_path'] for r in rows]
            ids = [r['id'] for r in rows]
            if ids:
                qmarks = ','.join('?' * len(ids))
                cursor.execute('DELETE FROM %s WHERE image_id IN (%s)' % (marks, qmarks), ids)
            cursor.execute(
                "DELETE FROM %s WHERE record_pk = ? AND source = '%s'" % (table, source),
                (record_pk,))
            conn.commit()
            conn.close()
            for fp in file_paths:
                _safe_remove_file(fp)
            return file_paths
        for row in rows:
            cursor.execute('DELETE FROM %s WHERE image_id = ?' % marks, (row['id'],))
            _safe_remove_file(row['file_path'])
        n = len(rows)
        if n:
            cursor.execute(
                'DELETE FROM %s WHERE record_pk = ? AND source = ?' % table,
                (record_pk, source))
        conn.commit()
        conn.close()
        return n

    def _static(name, fn):
        fn.__name__ = name
        fn.__qualname__ = spec.class_name + '.' + name
        return staticmethod(fn)

    ns = {
        '__module__': __name__,
        '__doc__': spec.doc,
        'PLACEMENT_SOURCE': source,
        '_parse_circles': _static('_parse_circles', _parse_circles),
        'create': _static('create', create),
        'get_by_record': _static('get_by_record', get_by_record),
        'get_by_id': _static('get_by_id', get_by_id),
        'set_circles': _static('set_circles', set_circles),
        'set_mark_scale': _static('set_mark_scale', set_mark_scale),
        'set_loose_count': _static('set_loose_count', set_loose_count),
        'set_manual_count': _static('set_manual_count', set_manual_count),
        'set_unload': _static('set_unload', set_unload),
        'delete': _static('delete', delete),
        'add_mark': _static('add_mark', add_mark),
        'get_marks': _static('get_marks', get_marks),
        'delete_last_mark': _static('delete_last_mark', delete_last_mark),
        'delete_by_record': _static('delete_by_record', delete_by_record),
    }
    return type(spec.class_name, (), ns)


SPECS = {
    'shipping': PlacementSpec(
        class_name='PlacementImage',
        image_table='shipping_images',
        marks_table='placement_marks',
        create_impl=_create_shipping,
        kind='shipping',
        doc='摆放图 + 计数点（出货页）；复用 shipping_images, source=placement。',
    ),
    'loading': PlacementSpec(
        class_name='LoadingPlacementImage',
        image_table='loading_order_images',
        marks_table='loading_placement_marks',
        create_impl=None,
        kind='loading',
        doc='装柜摆放图 + 计数点；marks 独立表避免与出货主键串图。',
    ),
    'inbound': PlacementSpec(
        class_name='InboundPlacementImage',
        image_table='inbound_images',
        marks_table='inbound_placement_marks',
        mark_columns='id, seq, x_ratio, y_ratio, mark_r',
        last_mark_by_id=True,
        delete_record_batch=True,
        create_impl=None,
        kind='inbound',
        doc='入库摆放图 + 计数点；get_marks 仅 5 列，delete_by_record 返回路径列表。',
    ),
}
for _key, _spec in list(SPECS.items()):
    if _spec.create_impl is None:
        SPECS[_key] = PlacementSpec(**{**_spec.__dict__, 'create_impl': _direct_create_spec(_spec)})


def get_spec(key: str) -> PlacementSpec:
    if key not in SPECS:
        raise ValueError('unknown placement spec: %s' % key)
    return SPECS[key]


PlacementImage = _build_class(SPECS['shipping'])
LoadingPlacementImage = _build_class(SPECS['loading'])
InboundPlacementImage = _build_class(SPECS['inbound'])

__all__ = [
    'PlacementSpec', 'SPECS', 'get_spec',
    'PlacementImage', 'LoadingPlacementImage', 'InboundPlacementImage',
]
