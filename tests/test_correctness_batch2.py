"""第 2 批「正确性收口」的防回归测试(2026-12-15)。

覆盖本批修掉的三处真实缺陷:

① **错绿牌** —— blueprints/_helpers.py:match_label_to_row
   旧逻辑:规格只加分、从不扣分 →「品名对、规格错」照样 ≥85 分判绿牌。
   生产库当时已有 5 条错绿牌(image 2785/3156/3832/3887/10448,全部 source=local_fuzzy)。
   新口径:规格存在且未命中 → 最高只到黄牌。

② **静默降级仍出绿牌** —— blueprints/ocr_pipeline.py:RecordImageProcessor.classify
   旧逻辑:DeepSeek 配了 key 但调用失败/返回非法状态 → 落进本地兜底,
   且 deepseek_failed 仍记 False(与「用户压根没配 key」混为一谈);
   本地兜底给 green 就直接落绿牌 —— 绿牌 =「已核对无误」,而此时没人核对过。
   新口径:降级结论最高只到黄牌;deepseek_failed 真实化并回传前端。

③ **摆放图端点绕过 is_locked** —— blueprints/shipping.py + blueprints/loading.py
   + models/order_placements.py
   旧逻辑:出货/装柜删摆放图不校验订单锁(入库页本来就有),
   且现场点数/录散码/勾卸载这些**能改绿框结论**的动作完全不留痕。
   新口径:删图(删证据)锁后禁止;计数类改动允许但必须留痕
   (生产库实测 83% 的计数点发生在已锁单上,一刀切拦截会打断现场作业)。
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402
from blueprints._helpers import match_label_to_row  # noqa: E402


# ─────────────────────────────────────────────────────────────
# ① 规格不符不得判绿
# ─────────────────────────────────────────────────────────────
class SpecMismatchNotGreenTests(unittest.TestCase):
    """match_label_to_row 的规格闸门。"""

    def test_spec_mismatch_is_not_green(self):
        """品名对、规格错 → 不得判绿。"""
        status, score, reason = match_label_to_row('硬加面 黑色 1.5m', '硬加面', '白色')
        self.assertNotEqual(status, 'green',
            '规格不符不得判绿(品名对而规格错 = 没核对过)')
        self.assertIn('规格未命中', reason)
        self.assertIn('不予判绿', reason)

    def test_spec_match_still_green(self):
        """规格也对上 → 仍然是绿牌(防过度收紧)。"""
        status, score, reason = match_label_to_row('硬加面 黑色 1.5m', '硬加面', '黑色')
        self.assertEqual(status, 'green')
        self.assertGreaterEqual(score, 85)
        self.assertIn('规格命中', reason)

    def test_no_spec_still_green(self):
        """没有规格字段 → 不受闸门影响。"""
        status, score, _ = match_label_to_row('加面硬 黑色', '硬加面', '')
        self.assertEqual(status, 'green')
        self.assertGreaterEqual(score, 85)

    def test_wrong_product_still_red(self):
        """品名错 → 红牌(闸门不应把红牌抬成黄牌)。"""
        status, score, reason = match_label_to_row('珍珠棉 白色 200y', '硬加面', '黑色')
        self.assertEqual(status, 'red')
        self.assertLess(score, 60)
        self.assertIn('品名未命中', reason)


# ─────────────────────────────────────────────────────────────
# ② AI 不可用不得出绿牌
# ─────────────────────────────────────────────────────────────
def _processor(ds):
    from blueprints.ocr_pipeline import RecordImageProcessor
    return RecordImageProcessor(None, ocr_engine_getter=lambda name: ds)


class ClassifyDegradeTests(unittest.TestCase):
    """classify() 的降级语义。"""

    def test_exception_downgrades_green_to_yellow(self):
        """DeepSeek 抛异常 → 本地兜底,绿牌降为黄牌 + 标记失败。"""
        ds = mock.MagicMock()
        ds.API_KEY = 'sk-test'
        ds.compare_single_record.side_effect = RuntimeError('timeout')
        with mock.patch('blueprints.ocr_pipeline.match_label_to_row',
                        return_value=('green', 95.0, '本地 95 分')):
            res = _processor(ds).classify(
                'OCR 文字', {'product_name': 'A', 'specification': ''})
        self.assertEqual(res['status'], 'yellow',
            'AI 挂了的降级结果不得为绿牌')
        self.assertTrue(res['deepseek_failed'])
        self.assertIn('AI 比对不可用', res['reason'])

    def test_illegal_status_counts_as_failure(self):
        """DeepSeek 返回非法状态 → 同样算失败,不得出绿牌。"""
        ds = mock.MagicMock()
        ds.API_KEY = 'sk-test'
        ds.compare_single_record.return_value = {'match_status': 'whatever', 'score': 0}
        with mock.patch('blueprints.ocr_pipeline.match_label_to_row',
                        return_value=('green', 91.0, '本地 91 分')):
            res = _processor(ds).classify(
                'OCR 文字', {'product_name': 'A', 'specification': ''})
        self.assertEqual(res['status'], 'yellow')
        self.assertTrue(res['deepseek_failed'],
            'AI 参与但没给出结论 → 必须记为失败,不能与「未配 key」混淆')

    def test_no_api_key_keeps_local_result(self):
        """未配 DeepSeek key → 本地是唯一判定源,行为不变(deepseek_failed=False)。"""
        ds = mock.MagicMock()
        ds.API_KEY = ''
        with mock.patch('blueprints.ocr_pipeline.match_label_to_row',
                        return_value=('green', 95.0, '本地 95 分')):
            res = _processor(ds).classify(
                'OCR 文字', {'product_name': 'A', 'specification': ''})
        self.assertEqual(res['status'], 'green')
        self.assertFalse(res['deepseek_failed'])
        ds.compare_single_record.assert_not_called()

    def test_deepseek_green_stays_green(self):
        """DeepSeek 正常返回 green → 绿牌(语义核对有核对者)。"""
        ds = mock.MagicMock()
        ds.API_KEY = 'sk-test'
        ds.compare_single_record.return_value = {
            'match_status': 'green', 'score': 95.0, 'reason': '一致',
            'prompt_text': 'P', 'raw_response': '{}',
        }
        res = _processor(ds).classify(
            'OCR 文字', {'product_name': 'A', 'specification': ''})
        self.assertEqual(res['status'], 'green')
        self.assertEqual(res['source'], 'deepseek')
        self.assertFalse(res['deepseek_failed'])

    def test_deepseek_score_key_is_match_score(self):
        """引擎返回的分数键是 **match_score**(引擎契约)。

        2026-12-15 修正:旧代码读的是 'score' → 取到 None →
        生产库 2,224 条 deepseek 比对里 2,149 条 match_score 落库为 NULL。
        """
        ds = mock.MagicMock()
        ds.API_KEY = 'sk-test'
        ds.compare_single_record.return_value = {
            'match_status': 'green', 'match_score': 95.0, 'reason': '一致',
            'prompt_text': 'P', 'raw_response': '{}',
        }
        res = _processor(ds).classify(
            'OCR 文字', {'product_name': 'A', 'specification': ''})
        self.assertEqual(res['score'], 95.0,
            'DeepSeek 打的分必须被带出来(引擎返回键是 match_score)')


# ─────────────────────────────────────────────────────────────
# ③ 摆放图:锁校验 + 计数留痕(API 层)
# ─────────────────────────────────────────────────────────────
class _TempDb(unittest.TestCase):
    """临时库 + 已登录 test client。"""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '文员')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    # -- 小工具 -------------------------------------------------
    def _audit_rows(self, action=None):
        conn = sqlite3.connect(_db.DB_PATH)
        conn.row_factory = sqlite3.Row
        if action:
            rows = conn.execute(
                'SELECT * FROM audit_log WHERE action = ? ORDER BY id DESC',
                (action,)).fetchall()
        else:
            rows = conn.execute('SELECT * FROM audit_log ORDER BY id DESC').fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def _lock_shipping_order(self, order_id):
        conn = sqlite3.connect(_db.DB_PATH)
        conn.execute('UPDATE shipping_orders SET is_locked = 1 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    def _lock_loading_order(self, order_id):
        conn = sqlite3.connect(_db.DB_PATH)
        conn.execute('UPDATE loading_orders SET is_locked = 1 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()


class PlacementLockGuardTests(_TempDb):
    """③-1 删摆放图(删证据)必须受订单锁保护。"""

    def _make_shipping_placement(self, locked=False):
        from models import ShippingOrder, ShippingRecord, PlacementImage
        oid = ShippingOrder.create('2026-12-15', 'C')
        rid = ShippingRecord.create('2026-12-15', 'C', '硬加面', '黑色', '10', 'y', '', oid)
        iid = PlacementImage.create(oid, rid, 'upload/2026-12/_t.jpg', 't.jpg')
        if locked:
            self._lock_shipping_order(oid)
        return oid, rid, iid

    def test_shipping_delete_locked_returns_403(self):
        """已锁单删摆放图 → 403。"""
        _, _, iid = self._make_shipping_placement(locked=True)
        resp = self.client.delete(
            f'/api/v1/shipping-orders/placement-images/{iid}')
        self.assertEqual(resp.status_code, 403,
            '锁定的订单不允许删摆放图(删图 = 删证据)')
        self.assertFalse(resp.get_json().get('success'))

    def test_shipping_delete_unlocked_ok(self):
        """未锁单删摆放图 → 200(别把正常流程堵死)。"""
        _, _, iid = self._make_shipping_placement(locked=False)
        resp = self.client.delete(
            f'/api/v1/shipping-orders/placement-images/{iid}')
        self.assertEqual(resp.status_code, 200)

    def test_loading_delete_locked_returns_403(self):
        """装柜页同样口径(装柜原先连删图都不校验)。"""
        from models import LoadingOrder, LoadingOrderRecord, LoadingPlacementImage
        oid = LoadingOrder.create('2026-12-15', 'C')
        rid = LoadingOrderRecord.create(
            date='2026-12-15', customer='C', product_name='硬加面',
            specification='黑色', quantity='10', unit='y', remark='', order_pk=oid)
        iid = LoadingPlacementImage.create(oid, rid, 'upload/2026-12/_t.jpg', 't.jpg')
        self._lock_loading_order(oid)
        resp = self.client.delete(
            f'/api/v1/loading-orders/placement-images/{iid}')
        self.assertEqual(resp.status_code, 403)


class PlacementAuditTrailTests(_TempDb):
    """③-2 计数类改动必须留痕(锁单后也要能追溯)。"""

    def _make_shipping_placement(self):
        from models import ShippingOrder, ShippingRecord, PlacementImage
        oid = ShippingOrder.create('2026-12-15', 'C')
        rid = ShippingRecord.create('2026-12-15', 'C', '硬加面', '黑色', '10', 'y', '', oid)
        iid = PlacementImage.create(oid, rid, 'upload/2026-12/_t.jpg', 't.jpg')
        return oid, rid, iid

    def test_manual_count_writes_audit(self):
        oid, rid, iid = self._make_shipping_placement()
        resp = self.client.post(
            f'/api/v1/shipping-orders/placement-images/{iid}/manual-count',
            json={'count': 42})
        self.assertEqual(resp.status_code, 200)
        rows = self._audit_rows('placement_manual_count')
        self.assertTrue(rows, '手动支数改动必须写审计日志')
        self.assertEqual(rows[0]['entity_type'], 'shipping_order')
        self.assertEqual(rows[0]['entity_id'], oid)
        detail = rows[0]['detail']
        self.assertIn('"count": 42', detail)
        self.assertIn('"image_id": %d' % iid, detail)

    def test_loose_count_writes_audit(self):
        _, _, iid = self._make_shipping_placement()
        resp = self.client.post(
            f'/api/v1/shipping-orders/placement-images/{iid}/loose-count',
            json={'count': 3})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(self._audit_rows('placement_loose_count'))

    def test_unload_writes_audit(self):
        _, _, iid = self._make_shipping_placement()
        resp = self.client.post(
            f'/api/v1/shipping-orders/placement-images/{iid}/unload',
            json={'unload': True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(self._audit_rows('placement_unload'))

    def test_mark_undo_writes_audit(self):
        _, _, iid = self._make_shipping_placement()
        self.client.post(
            f'/api/v1/shipping-orders/placement-images/{iid}/marks',
            json={'x_ratio': 0.5, 'y_ratio': 0.5})
        resp = self.client.delete(
            f'/api/v1/shipping-orders/placement-images/{iid}/marks/last')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(self._audit_rows('placement_mark_undo'),
            '撤销计数点会改支数,必须留痕')

    def test_audit_survives_locked_order(self):
        """已锁单上继续点数(真实作业)→ 允许,但必须留痕。"""
        oid, rid, iid = self._make_shipping_placement()
        self._lock_shipping_order(oid)
        resp = self.client.post(
            f'/api/v1/shipping-orders/placement-images/{iid}/manual-count',
            json={'count': 7})
        self.assertEqual(resp.status_code, 200,
            '已锁单上点数是发货流程的一部分,不能拦')
        rows = self._audit_rows('placement_manual_count')
        self.assertTrue(rows, '锁单后的计数改动同样必须留痕')
        self.assertEqual(rows[0]['entity_id'], oid)

    def test_loading_and_inbound_audit_entity_type(self):
        """三单共用同一份模型实现,留痕的 entity_type 要各自正确。"""
        from models import (LoadingOrder, LoadingOrderRecord, LoadingPlacementImage,
                            InboundOrder, InboundRecord, InboundPlacementImage)

        # 装柜
        loid = LoadingOrder.create('2026-12-15', 'C')
        lrid = LoadingOrderRecord.create(
            date='2026-12-15', customer='C', product_name='硬加面',
            specification='黑色', quantity='10', unit='y', remark='', order_pk=loid)
        liid = LoadingPlacementImage.create(loid, lrid, 'upload/2026-12/_l.jpg', 'l.jpg')
        r = self.client.post(
            f'/api/v1/loading-orders/placement-images/{liid}/loose-count',
            json={'count': 5})
        self.assertEqual(r.status_code, 200)
        rows = self._audit_rows('placement_loose_count')
        self.assertTrue(rows)
        self.assertEqual(rows[0]['entity_type'], 'loading_order')
        self.assertEqual(rows[0]['entity_id'], loid)

        # 入库
        ioid = InboundOrder.create('2026-12-15', '供应商')
        irid = InboundRecord.create(
            ioid, '硬加面', '黑色', '10', 'y', '')
        iiid = InboundPlacementImage.create(ioid, irid, 'upload/2026-12/_i.jpg', 'i.jpg')
        r = self.client.post(
            f'/api/v1/inbound-orders/placement-images/{iiid}/loose-count',
            json={'count': 6})
        self.assertEqual(r.status_code, 200)
        rows = self._audit_rows('placement_loose_count')
        self.assertTrue(rows)
        self.assertEqual(rows[0]['entity_type'], 'inbound_order')
        self.assertEqual(rows[0]['entity_id'], ioid)


class FuzzyMatchNotGreenApiTests(_TempDb):
    """① 在 API 层落地:/fuzzy-match 复判时,规格不符不得落绿牌。"""

    def test_fuzzy_match_endpoint_does_not_store_green_on_spec_mismatch(self):
        from models import ShippingOrder, ShippingRecord, ShippingImage
        oid = ShippingOrder.create('2026-12-15', 'C')
        rid = ShippingRecord.create(
            '2026-12-15', 'C', '硬加面', '白色', '10', 'y', '', oid)
        iid = ShippingImage.create(
            oid, 'upload/2026-12/_f.jpg', 'f.jpg', 'upload', record_pk=rid)
        with mock.patch('blueprints.shipping.shipping_processor.extract_ocr',
                        return_value={'ocr_text': '硬加面 黑色 1.5m', 'bg_color': None,
                                      'avg_conf': 1.0, 'from_cache': True}):
            resp = self.client.post(
                f'/api/v1/shipping-orders/images/{iid}/fuzzy-match')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertNotEqual(body['match_status'], 'green',
            '规格不符时 /fuzzy-match 不得返回绿牌')
        stored = ShippingImage.get_by_id(iid)
        self.assertNotEqual(stored['match_status'], 'green',
            '落库的 match_status 同样不得是绿牌')


if __name__ == '__main__':
    unittest.main()
