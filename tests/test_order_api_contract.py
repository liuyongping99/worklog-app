# -*- coding: utf-8 -*-
"""三单「订单/明细/行级图」真复制档端点的**行为契约快照**（第 3 批「同构收敛」护栏）。

范围（本批只收**真复制**档 —— 归一化差异 ≤16 行、且**无语义漂移**的形状）：
    1. PUT    /api/v1/{kind}-orders/records/{id}          改明细
    2. DELETE /api/v1/{kind}-orders/{order_id}            删订单
    3. DELETE /api/v1/{kind}-orders/images/{image_id}     删行级图
    4. POST   /api/v1/{kind}-orders/images/{image_id}/manual-verify   人工核查
    5. POST   /api/v1/{kind}-orders/records/{id}/verify-warning       单条警告核查
    6. GET    /api/v1/{kind}-orders/records/{id}/images-area          合并图片区
    7. GET    /api/v1/{kind}-orders/images/{image_id}/ocr-detail      OCR/AI 详情
    8. POST   /api/v1/{kind}-orders/records/{rid}/copy-paper-images  拷贝纸标签图

**刻意不在本快照里**（有语义漂移，另行裁决，见 CLAUDE.md「同构收敛」小节）：
    · DELETE /api/v1/{kind}-orders/records/{id}   —— 出货会连带清行级图，入库/装柜不会
    · PATCH  /api/v1/{kind}-orders/records/{id}/move —— 装柜下移被调用了两次（一次下移两格）

用法:
    python -m pytest tests/test_order_api_contract.py -q            # 比对
    set UPDATE_SNAPSHOT=1 && python -m pytest tests/test_order_api_contract.py -q   # 重录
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
    'fixtures', 'order_api_snapshot.json')

# 随运行变化、不能进快照的字段
VOLATILE_KEYS = {
    'file_path', 'relative_path', 'original_name', 'created_at', 'updated_at',
    'absolute_path', 'id', 'order_pk', 'record_pk', 'order_id',
    'sort_order', 'bg_color', 'reason', 'match_status', 'match_score',
    'match_source', 'source_tag', 'prompt_payload',
    'ai_raw_response', 'operator_name', 'verified_warnings', 'product_code',
    'product_aux_unit', 'weight_unit_invalid', 'weight_source',
    'allowed_units', 'weight_unit_note',
}


def normalize(obj):
    """递归剔掉易变字段 + 排序键。"""
    if isinstance(obj, dict):
        return {k: normalize(v) for k, v in sorted(obj.items())
                if k not in VOLATILE_KEYS}
    if isinstance(obj, list):
        return [normalize(x) for x in obj]
    if isinstance(obj, float) and obj == int(obj):
        return int(obj)
    return obj


def _png_bytes():
    """生成一张 1x1 的真 PNG（上传端点要做 magic bytes + Pillow 解码校验）。"""
    from PIL import Image
    import io as _io
    buf = _io.BytesIO()
    Image.new('RGB', (2, 2), (255, 255, 255)).save(buf, format='PNG')
    return buf.getvalue()


class _OrderFixture(object):
    """一个订单类型的三单 fixture。"""

    def __init__(self, kind):
        self.kind = kind
        if kind == 'shipping':
            from models import ShippingOrder, ShippingRecord, ShippingImage
            self.Order = ShippingOrder
            self.Record = ShippingRecord
            self.Image = ShippingImage
            self.prefix = '/api/v1/shipping-orders'
            self.table = 'shipping_orders'
            self.make_order = lambda: ShippingOrder.create('2026-12-16', 'ACME')
            self.make_record = lambda oid: ShippingRecord.create(
                '2026-12-16', 'ACME', '硬加面', '黑色', '10', 'y', '5支', oid)
        elif kind == 'inbound':
            from models import InboundOrder, InboundRecord, InboundImage
            self.Order = InboundOrder
            self.Record = InboundRecord
            self.Image = InboundImage
            self.prefix = '/api/v1/inbound-orders'
            self.table = 'inbound_orders'
            self.make_order = lambda: InboundOrder.create('2026-12-16', '供应商X')
            self.make_record = lambda oid: InboundRecord.create(
                oid, '硬加面', '黑色', '10', 'y', '5支')
        else:
            from models import LoadingOrder, LoadingOrderRecord, LoadingOrderImage
            self.Order = LoadingOrder
            self.Record = LoadingOrderRecord
            self.Image = LoadingOrderImage
            self.prefix = '/api/v1/loading-orders'
            self.table = 'loading_orders'
            self.make_order = lambda: LoadingOrder.create('2026-12-16', 'ACME')
            self.make_record = lambda oid: LoadingOrderRecord.create(
                date='2026-12-16', customer='ACME', product_name='硬加面',
                specification='黑色', quantity='10', unit='y', remark='5支',
                order_pk=oid)

    def lock(self, order_id, locked=1):
        conn = sqlite3.connect(_db.DB_PATH)
        conn.execute('UPDATE %s SET is_locked = ? WHERE id = ?'
                     % self.table, (locked, order_id))
        conn.commit()
        conn.close()


class OrderApiContractTests(unittest.TestCase):
    """三单 8 个真复制档端点的行为快照。"""

    @classmethod
    def setUpClass(cls):
        cls._snapshots = {}
        if os.path.exists(SNAPSHOT_PATH):
            with io.open(SNAPSHOT_PATH, encoding='utf-8') as f:
                cls._snapshots = json.load(f)

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        # 上传目录改到临时目录，别往生产 upload/ 里丢测试文件
        import blueprints._helpers as _helpers
        self._orig_base = _helpers.BASE_DIR
        self._tmpdir = tempfile.mkdtemp(prefix='wk_contract_')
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
            iid = f.Image.create(oid, 'upload/2026-12/_t.jpg', 't.jpg',
                                 source='upload', record_pk=rid)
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
        key = '%s::%s' % (kind, case)
        entry = {'status': status, 'body': normalize(body)}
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

    # ── 8 个形状 × 正常/异常 ───────────────────────────────
    def test_all_cases(self):
        for kind in ('shipping', 'inbound', 'loading'):
            f = self.fx[kind]['fx']
            pre = f.prefix
            iid = self.fx[kind]['iid']
            rid = self.fx[kind]['rid']
            oid = self.fx[kind]['oid']
            missing = iid + 99999

            # 1. PUT 改明细
            self._check('record_put_404', kind, 'PUT',
                        '%s/records/%d' % (pre, rid + 99999), {'product_name': 'X'})
            self._check('record_put_empty_body', kind, 'PUT',
                        '%s/records/%d' % (pre, rid), None)
            f.lock(oid)
            self._check('record_put_locked', kind, 'PUT',
                        '%s/records/%d' % (pre, rid), {'product_name': 'X'})
            f.lock(oid, 0)
            self._check('record_put_ok', kind, 'PUT',
                        '%s/records/%d' % (pre, rid), {'product_name': '新商品名'})

            # 2. DELETE 删订单
            self._check('order_delete_404', kind, 'DELETE',
                        '%s/%d' % (pre, oid + 99999))
            self._check('order_delete_has_content', kind, 'DELETE', '%s/%d' % (pre, oid))
            f.lock(oid)
            self._check('order_delete_locked', kind, 'DELETE', '%s/%d' % (pre, oid))
            f.lock(oid, 0)
            empty_oid = f.make_order()
            self._check('order_delete_ok', kind, 'DELETE', '%s/%d' % (pre, empty_oid))

            # 3. DELETE 删行级图
            self._check('image_delete_404', kind, 'DELETE',
                        '%s/images/%d' % (pre, missing))
            f.lock(oid)
            self._check('image_delete_locked', kind, 'DELETE',
                        '%s/images/%d' % (pre, iid))
            f.lock(oid, 0)
            iid_del = f.Image.create(oid, 'upload/2026-12/_d.jpg', 'd.jpg',
                                     source='upload', record_pk=rid)
            self._check('image_delete_ok', kind, 'DELETE',
                        '%s/images/%d' % (pre, iid_del))

            # 4. POST manual-verify
            self._check('manual_verify_404', kind, 'POST',
                        '%s/images/%d/manual-verify' % (pre, missing), {})
            f.lock(oid)
            self._check('manual_verify_locked', kind, 'POST',
                        '%s/images/%d/manual-verify' % (pre, iid), {})
            f.lock(oid, 0)
            self._check('manual_verify_ok', kind, 'POST',
                        '%s/images/%d/manual-verify' % (pre, iid), {})
            self._check('manual_verify_off', kind, 'POST',
                        '%s/images/%d/manual-verify' % (pre, iid), {'verified': False})
            # ⚠️ 2026-12-16 第 0 档:字符串假值用例 ——
            #   快照里原来只有**真布尔**(True/False),对 as_bool 的强弱没有鉴别力:
            #   弱版 bool('false') → True(取消核查变成确认核查)照样能过快照。
            #   加这一条才真正锁住「字符串假值 = 假」。
            self._check('manual_verify_str_false', kind, 'POST',
                        '%s/images/%d/manual-verify' % (pre, iid),
                        {'verified': 'false'})

            # 5. POST verify-warning
            self._check('verify_warning_404', kind, 'POST',
                        '%s/records/%d/verify-warning' % (pre, rid + 99999),
                        {'rule_id': 'b_white_300g', 'verified': True})
            self._check('verify_warning_no_rule', kind, 'POST',
                        '%s/records/%d/verify-warning' % (pre, rid), {})
            self._check('verify_warning_ok', kind, 'POST',
                        '%s/records/%d/verify-warning' % (pre, rid),
                        {'rule_id': 'b_white_300g', 'verified': True})
            self._check('verify_warning_off', kind, 'POST',
                        '%s/records/%d/verify-warning' % (pre, rid),
                        {'rule_id': 'b_white_300g', 'verified': False})

            # 6. GET images-area
            self._check('images_area_404', kind, 'GET',
                        '%s/records/%d/images-area' % (pre, rid + 99999))
            self._check('images_area_ok', kind, 'GET',
                        '%s/records/%d/images-area' % (pre, rid))

            # 7. GET ocr-detail
            self._check('ocr_detail_404', kind, 'GET',
                        '%s/images/%d/ocr-detail' % (pre, missing))
            self._check('ocr_detail_ok', kind, 'GET',
                        '%s/images/%d/ocr-detail' % (pre, iid))

            # 8. POST copy-paper-images
            self._check('copy_paper_404', kind, 'POST',
                        '%s/records/%d/copy-paper-images' % (pre, rid + 99999))
            f.lock(oid)
            self._check('copy_paper_locked', kind, 'POST',
                        '%s/records/%d/copy-paper-images' % (pre, rid))
            f.lock(oid, 0)
            self._check('copy_paper_no_image', kind, 'POST',
                        '%s/records/%d/copy-paper-images' % (pre, rid))
            data = {
                'image': (io.BytesIO(_png_bytes()), 'p.png'),
            }
            r = self.client.post(
                '%s/records/%d/copy-paper-images' % (pre, rid),
                data=data, content_type='multipart/form-data')
            try:
                body = r.get_json()
            except Exception:
                body = r.get_data(as_text=True)
            self._snapshot('copy_paper_ok', kind, r.status_code, body)

        if os.environ.get('UPDATE_SNAPSHOT'):
            os.makedirs(os.path.dirname(SNAPSHOT_PATH), exist_ok=True)
            with io.open(SNAPSHOT_PATH, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(self._snapshots, f, ensure_ascii=False,
                          indent=2, sort_keys=True)
            print('已生成快照: %s (%d 个用例)' % (SNAPSHOT_PATH, len(self._snapshots)))


if __name__ == '__main__':
    unittest.main()
