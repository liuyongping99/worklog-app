# -*- coding: utf-8 -*-
"""摆放图端点的**行为契约快照**（第 3 批「同构收敛」的护栏）。

为什么要有这个文件:
    同构收敛是**纯结构重构** —— 目标是把出货/入库/装柜三份几乎一样的端点
    收敛成一份共享实现 + 三个 Spec。重构一旦顺手改了行为(错误文案、
    响应字段名、状态码)，就是一次静默的生产事故。

    所以收敛之前先把三单 9 个摆放图端点的**实际响应**录成快照
    (tests/fixtures/order_placement_snapshot.json)，
    收敛之后逐字段比对 —— **不靠人眼，靠数据**。

用法:
    # 比对(日常/CI)
    python -m pytest tests/test_order_placement_contract.py -q

    # 重新生成快照(**只在故意改了行为**时才用,且必须写清原因)
    set UPDATE_SNAPSHOT=1 && python -m pytest tests/test_order_placement_contract.py -q

快照里记录什么:
    每个用例记 {'status': HTTP 状态码, 'body': 归一化后的响应体}。
    归一化会剔掉随运行变化的字段(路径/时间戳/自增 id),
    保留**业务语义字段**(状态、错误文案、计数字段名、匹配结果)。
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402

SNAPSHOT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'fixtures', 'order_placement_snapshot.json')

# 随运行变化、不能进快照的字段
VOLATILE_KEYS = {
    'file_path', 'relative_path', 'original_name', 'created_at', 'updated_at',
    'absolute_path', 'id', 'order_pk', 'record_pk', 'image_id', 'order_id',
    'sort_order', 'bg_color', 'reason', 'match_status', 'match_score',
    'match_source', 'human_verified',
}


def _png_bytes():
    """生成一张 1x1 的真 PNG(上传端点要做 magic bytes + Pillow 解码校验)。"""
    from PIL import Image
    import io as _io
    buf = _io.BytesIO()
    Image.new('RGB', (2, 2), (255, 255, 255)).save(buf, format='PNG')
    return buf.getvalue()


def _scrub_upload_paths(body):
    """上传响应里的 `image` 是相对路径(月份目录 + 随机文件名)→ 归一化成占位符。

    ⚠️ 不能把它加进 VOLATILE_KEYS —— 那个集合是全局生效的,
    一改就可能把别的用例的字段一起抹掉。
    """
    if isinstance(body, dict) and isinstance(body.get('images'), list):
        for it in body['images']:
            if isinstance(it, dict) and 'image' in it:
                it['image'] = '<path>'
    return body


def normalize(obj):
    """递归剔掉易变字段 + 排序键,得到可逐字节比对的结构。"""
    if isinstance(obj, dict):
        return {k: normalize(v) for k, v in sorted(obj.items())
                if k not in VOLATILE_KEYS}
    if isinstance(obj, list):
        return [normalize(x) for x in obj]
    if isinstance(obj, float) and obj == int(obj):
        return int(obj)
    return obj


def normalize_marks(marks):
    """计数点只留序号与坐标(丢掉行 id 与时间)。"""
    return [{'seq': m.get('seq'), 'x_ratio': m.get('x_ratio'),
             'y_ratio': m.get('y_ratio')} for m in (marks or [])]


class _OrderFixture(object):
    """一个订单类型的三单 fixture。"""

    def __init__(self, kind):
        self.kind = kind
        if kind == 'shipping':
            from models import ShippingOrder, ShippingRecord, PlacementImage
            self.Order = ShippingOrder
            self.Record = ShippingRecord
            self.Placement = PlacementImage
            self.prefix = '/api/v1/shipping-orders'
            self.make_order = lambda: ShippingOrder.create('2026-12-16', 'ACME')
            self.make_record = lambda oid: ShippingRecord.create(
                '2026-12-16', 'ACME', '硬加面', '黑色', '10', 'y', '5支', oid)
        elif kind == 'inbound':
            from models import InboundOrder, InboundRecord, InboundPlacementImage
            self.Order = InboundOrder
            self.Record = InboundRecord
            self.Placement = InboundPlacementImage
            self.prefix = '/api/v1/inbound-orders'
            self.make_order = lambda: InboundOrder.create('2026-12-16', '供应商X')
            self.make_record = lambda oid: InboundRecord.create(
                oid, '硬加面', '黑色', '10', 'y', '5支')
        else:
            from models import LoadingOrder, LoadingOrderRecord, LoadingPlacementImage
            self.Order = LoadingOrder
            self.Record = LoadingOrderRecord
            self.Placement = LoadingPlacementImage
            self.prefix = '/api/v1/loading-orders'
            self.make_order = lambda: LoadingOrder.create('2026-12-16', 'ACME')
            self.make_record = lambda oid: LoadingOrderRecord.create(
                date='2026-12-16', customer='ACME', product_name='硬加面',
                specification='黑色', quantity='10', unit='y', remark='5支',
                order_pk=oid)

    def lock(self, order_id):
        table = {'shipping': 'shipping_orders', 'inbound': 'inbound_orders',
                 'loading': 'loading_orders'}[self.kind]
        conn = sqlite3.connect(_db.DB_PATH)
        conn.execute('UPDATE %s SET is_locked = 1 WHERE id = ?' % table, (order_id,))
        conn.commit()
        conn.close()


class PlacementApiContractTests(unittest.TestCase):
    """三单 9 个摆放图端点的行为快照。"""

    @classmethod
    def setUpClass(cls):
        cls._snapshots = {}
        if os.path.exists(SNAPSHOT_PATH):
            with open(SNAPSHOT_PATH, encoding='utf-8') as f:
                cls._snapshots = json.load(f)

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        # 上传目录改到临时目录,别往生产 upload/ 里丢测试文件
        import blueprints._helpers as _helpers
        self._orig_base = _helpers.BASE_DIR
        self._tmpdir = tempfile.mkdtemp(prefix='wk_placement_contract_')
        _helpers.BASE_DIR = self._tmpdir
        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '文员')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid
        self.fx = {}
        for kind in ('shipping', 'inbound', 'loading'):
            f = _OrderFixture(kind)
            oid = f.make_order()
            rid = f.make_record(oid)
            iid = f.Placement.create(oid, rid, 'upload/2026-12/_t.jpg', 't.jpg')
            self.fx[kind] = {'fx': f, 'oid': oid, 'rid': rid, 'iid': iid}

    def tearDown(self):
        import blueprints._helpers as _helpers
        _helpers.BASE_DIR = self._orig_base
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    # ── 工具 ───────────────────────────────────────────────
    def _req(self, method, path, data=None):
        r = self.client.open(path, method=method, json=data)
        try:
            body = r.get_json()
        except Exception:
            body = r.get_data(as_text=True)
        return r.status_code, body

    def _snapshot(self, case, kind, status, body):
        """比对 / 生成 快照条目。返回是否一致。"""
        key = '%s::%s' % (kind, case)
        entry = {'status': status, 'body': normalize(body)}
        if isinstance(body, dict) and isinstance(body.get('marks'), list):
            entry['body']['marks'] = normalize_marks(body['marks'])
        expected = self._snapshots.get(key)
        if os.environ.get('UPDATE_SNAPSHOT'):
            self._snapshots[key] = entry
            return True
        if expected is None:
            self.fail('快照缺少用例 %s(用 UPDATE_SNAPSHOT=1 重新生成)' % key)
        if expected != entry:
            self.fail('行为漂移 %s\n  期望: %s\n  实际: %s'
                      % (key, json.dumps(expected, ensure_ascii=False, sort_keys=True),
                         json.dumps(entry, ensure_ascii=False, sort_keys=True)))
        return True

    def _check(self, case, kind, method, path, data=None):
        status, body = self._req(method, path, data)
        self._snapshot(case, kind, status, body)

    # ── 9 个端点 × 正常/异常 ───────────────────────────────
    def test_all_cases(self):
        for kind in ('shipping', 'inbound', 'loading'):
            f = self.fx[kind]['fx']
            pre = f.prefix
            iid = self.fx[kind]['iid']
            rid = self.fx[kind]['rid']
            oid = self.fx[kind]['oid']
            missing = iid + 99999

            # 1. GET 单图
            self._check('get_image', kind, 'GET', '%s/placement-images/%d' % (pre, iid))
            self._check('get_image_404', kind, 'GET',
                        '%s/placement-images/%d' % (pre, missing))
            # 2. GET 记录下全部
            self._check('list_by_record', kind, 'GET',
                        '%s/records/%d/placement-images' % (pre, rid))
            # 3. DELETE(未锁 → 200) —— 用**独立的图**:删掉后不能再复用
            iid_del = f.Placement.create(oid, rid, 'upload/2026-12/_del.jpg', 'd.jpg')
            self._check('delete_unlocked', kind, 'DELETE',
                        '%s/placement-images/%d' % (pre, iid_del))
            # 4. DELETE(不存在 → 404)
            self._check('delete_404', kind, 'DELETE',
                        '%s/placement-images/%d' % (pre, missing))
            # 5. DELETE(已锁 → 403)
            iid2 = f.Placement.create(oid, rid, 'upload/2026-12/_t2.jpg', 't2.jpg')
            f.lock(oid)
            self._check('delete_locked', kind, 'DELETE',
                        '%s/placement-images/%d' % (pre, iid2))
            # 解锁,后续用例继续用未锁单
            conn = sqlite3.connect(_db.DB_PATH)
            table = {'shipping': 'shipping_orders', 'inbound': 'inbound_orders',
                     'loading': 'loading_orders'}[kind]
            conn.execute('UPDATE %s SET is_locked = 0 WHERE id = ?' % table, (oid,))
            conn.commit()
            conn.close()

            # 6. detect
            self._check('detect', kind, 'POST',
                        '%s/placement-images/%d/detect' % (pre, iid))
            self._check('detect_404', kind, 'POST',
                        '%s/placement-images/%d/detect' % (pre, missing))
            # 7. mark-scale(正常 + 非法)
            self._check('mark_scale', kind, 'POST',
                        '%s/placement-images/%d/mark-scale' % (pre, iid),
                        {'scale': 1.5})
            self._check('mark_scale_bad', kind, 'POST',
                        '%s/placement-images/%d/mark-scale' % (pre, iid),
                        {'scale': 'abc'})
            # 8. loose-count
            self._check('loose_count', kind, 'POST',
                        '%s/placement-images/%d/loose-count' % (pre, iid),
                        {'count': 3})
            self._check('loose_count_bad', kind, 'POST',
                        '%s/placement-images/%d/loose-count' % (pre, iid),
                        {'count': 'x'})
            # 9. manual-count(设值 + 清除)
            self._check('manual_count', kind, 'POST',
                        '%s/placement-images/%d/manual-count' % (pre, iid),
                        {'count': 5})
            self._check('manual_count_clear', kind, 'POST',
                        '%s/placement-images/%d/manual-count' % (pre, iid),
                        {'count': None})
            # 10. marks(加 + 越界)
            self._check('marks_add', kind, 'POST',
                        '%s/placement-images/%d/marks' % (pre, iid),
                        {'x_ratio': 0.5, 'y_ratio': 0.5})
            self._check('marks_out_of_range', kind, 'POST',
                        '%s/placement-images/%d/marks' % (pre, iid),
                        {'x_ratio': 2, 'y_ratio': 0.5})
            # 11. marks/last(撤点 + 无点可撤)
            self._check('marks_undo', kind, 'DELETE',
                        '%s/placement-images/%d/marks/last' % (pre, iid))
            self._check('marks_undo_empty', kind, 'DELETE',
                        '%s/placement-images/%d/marks/last' % (pre, iid))
            # 12. unload(勾 + 取消)
            self._check('unload_on', kind, 'POST',
                        '%s/placement-images/%d/unload' % (pre, iid),
                        {'unload': True})
            self._check('unload_off', kind, 'POST',
                        '%s/placement-images/%d/unload' % (pre, iid),
                        {})

            # 13. 上传摆放图 —— ⚠️ 2026-12-16 第 0 档补的盲区:
            #     11 个形状里**只有上传**没有契约用例,而它恰好是 Spec 差异最多的:
            #     404/403/400 的文案三单各不相同(入库还是英文),
            #     base64 只有出货/装柜支持(入库 supports_base64=False)。
            self._check('upload_404', kind, 'POST',
                        '%s/records/%d/placement-images' % (pre, rid + 99999))
            conn = sqlite3.connect(_db.DB_PATH)
            table = {'shipping': 'shipping_orders', 'inbound': 'inbound_orders',
                     'loading': 'loading_orders'}[kind]
            conn.execute('UPDATE %s SET is_locked = 1 WHERE id = ?' % table, (oid,))
            conn.commit()
            conn.close()
            self._check('upload_locked', kind, 'POST',
                        '%s/records/%d/placement-images' % (pre, rid))
            conn = sqlite3.connect(_db.DB_PATH)
            conn.execute('UPDATE %s SET is_locked = 0 WHERE id = ?' % table, (oid,))
            conn.commit()
            conn.close()
            self._check('upload_no_image', kind, 'POST',
                        '%s/records/%d/placement-images' % (pre, rid))
            data = {'image': (io.BytesIO(_png_bytes()), 'p.png')}
            r = self.client.post(
                '%s/records/%d/placement-images' % (pre, rid),
                data=data, content_type='multipart/form-data')
            try:
                body = r.get_json()
            except Exception:
                body = r.get_data(as_text=True)
            self._snapshot('upload_ok', kind, r.status_code,
                          _scrub_upload_paths(body))
            if kind != 'inbound':
                # base64 通道:响应字段与 multipart 略有不同(没有 sort_order)
                r = self.client.post(
                    '%s/records/%d/placement-images' % (pre, rid),
                    json={'image': 'data:image/png;base64,' +
                          __import__('base64').b64encode(_png_bytes()).decode()})
                try:
                    body = r.get_json()
                except Exception:
                    body = r.get_data(as_text=True)
                self._snapshot('upload_base64_ok', kind, r.status_code,
                              _scrub_upload_paths(body))
            else:
                # 入库不支持 base64 → JSON 提交一律 400
                r = self.client.post(
                    '%s/records/%d/placement-images' % (pre, rid),
                    json={'image': 'data:image/png;base64,' +
                          __import__('base64').b64encode(_png_bytes()).decode()})
                try:
                    body = r.get_json()
                except Exception:
                    body = r.get_data(as_text=True)
                self._snapshot('upload_base64_unsupported', kind, r.status_code,
                              body)

        # 快照写盘(仅 UPDATE_SNAPSHOT 模式)
        if os.environ.get('UPDATE_SNAPSHOT'):
            os.makedirs(os.path.dirname(SNAPSHOT_PATH), exist_ok=True)
            with open(SNAPSHOT_PATH, 'w', encoding='utf-8') as f:
                json.dump(self._snapshots, f, ensure_ascii=False,
                          indent=2, sort_keys=True)
            print('已生成快照: %s (%d 个用例)' % (SNAPSHOT_PATH, len(self._snapshots)))


if __name__ == '__main__':
    unittest.main()
