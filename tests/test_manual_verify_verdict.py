# -*- coding: utf-8 -*-
"""人工核查五分类 verdict 留痕回归（2026-12-19 建，2026-12-23 增 no_color_on_label）。

三页共用 _order_api_common.api_manual_verify_image：
  - verdict 五值枚举写进 human_verify 事件
  - ocr_error 额外写 ocr_review_decisions.json（golden set 源）
  - 非法 verdict 400；不传 verdict 兼容旧行为
  - ocr-detail 响应体不含 verdict（契约冻结）
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402


class ManualVerifyVerdictTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig_db = _db.DB_PATH
        _db.DB_PATH = self.tmp.name

        import blueprints._helpers as _helpers
        self._orig_base = _helpers.BASE_DIR
        self._tmpdir = tempfile.mkdtemp(prefix='wk_verdict_')
        _helpers.BASE_DIR = self._tmpdir

        # decisions.json 重定向到临时文件，别污染生产
        import blueprints.ocr_review as ocr_review
        self._orig_decisions = ocr_review.DECISIONS_PATH
        self.decisions_path = os.path.join(self._tmpdir, 'decisions.json')
        ocr_review.DECISIONS_PATH = self.decisions_path

        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '文员')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

        from models import ShippingOrder, ShippingRecord, ShippingImage
        oid = ShippingOrder.create('2026-12-19', 'ACME')
        rid = ShippingRecord.create('2026-12-19', 'ACME', '硬加面', '黑色', '10', 'y', '5支', oid)
        iid = ShippingImage.create(oid, 'upload/2026-12/_t.jpg', 't.jpg',
                                   source='upload', record_pk=rid)
        self.oid, self.rid, self.iid = oid, rid, iid
        self.path = f'/api/v1/shipping-orders/images/{iid}/manual-verify'

    def tearDown(self):
        import blueprints.ocr_review as ocr_review
        ocr_review.DECISIONS_PATH = self._orig_decisions
        import blueprints._helpers as _helpers
        _helpers.BASE_DIR = self._orig_base
        _db.DB_PATH = self._orig_db
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def _verify(self, verdict=None):
        body = {'verified': True, 'reason': '测试判定'}
        if verdict is not None:
            body['verdict'] = verdict
        r = self.client.post(self.path, json=body)
        return r.status_code, r.get_json()

    def _latest_event(self):
        c = sqlite3.connect(self.tmp.name)
        c.row_factory = sqlite3.Row
        r = c.execute(
            "SELECT * FROM ocr_match_event WHERE event_type='human_verify' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        c.close()
        return dict(r) if r else None

    def test_verdict_written_to_event(self):
        for v in ('ocr_error', 'ai_compare_error', 'business_pass', 'handwritten',
                  'no_color_on_label'):
            with self.subTest(verdict=v):
                status, body = self._verify(v)
                self.assertEqual(status, 200, body)
                self.assertTrue(body['success'])
                ev = self._latest_event()
                self.assertEqual(ev['verdict'], v)
                self.assertEqual(ev['human_reason'], '测试判定')

    def test_ocr_error_writes_decisions_json(self):
        status, _ = self._verify('ocr_error')
        self.assertEqual(status, 200)
        self.assertTrue(os.path.exists(self.decisions_path))
        with open(self.decisions_path, encoding='utf-8') as f:
            data = json.load(f)
        ev = self._latest_event()
        rec = data[str(ev['id'])]
        self.assertEqual(rec['decision'], '识别错误-纳入')
        self.assertEqual(rec['source'], 'manual_verify_verdict')
        self.assertEqual(rec['reason'] if 'reason' in rec else rec['note'], '测试判定')

    def test_other_verdicts_do_not_write_decisions(self):
        for v in ('ai_compare_error', 'business_pass', 'handwritten',
                  'no_color_on_label'):
            with self.subTest(verdict=v):
                self._verify(v)
                exists = os.path.exists(self.decisions_path)
                if exists:
                    with open(self.decisions_path, encoding='utf-8') as f:
                        self.assertEqual(json.load(f), {})
                else:
                    self.assertFalse(exists)

    def test_invalid_verdict_rejected(self):
        status, body = self._verify('not_a_verdict')
        self.assertEqual(status, 400)
        self.assertFalse(body['success'])
        self.assertIn('verdict 非法', body['error'])
        # 非法值不应写事件
        self.assertIsNone(self._latest_event())

    def test_no_verdict_backward_compatible(self):
        status, body = self._verify()
        self.assertEqual(status, 200)
        ev = self._latest_event()
        self.assertIsNone(ev['verdict'])

    def test_ocr_detail_response_has_no_verdict(self):
        self._verify('ocr_error')
        r = self.client.get(f'/api/v1/shipping-orders/images/{self.iid}/ocr-detail')
        self.assertEqual(r.status_code, 200)
        human = (r.get_json().get('detail') or {}).get('human') or {}
        self.assertNotIn('verdict', human)


if __name__ == '__main__':
    unittest.main()
