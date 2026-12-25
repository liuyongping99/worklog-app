# -*- coding: utf-8 -*-
"""缺色标签 · 背景色→审核确认颜色映射回归（2026-12-23）。

覆盖：
  - 规格颜色抽取、映射表 CRUD 与最长品名关键词优先匹配
  - 人工审核通过自动记忆（不臆测颜色、非放行不写）
  - 比对时向 supplement_prompt 注入权威颜色（三页共用、装柜页同样生效）
  - 维护页路由与 API 写操作
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402


class LabelBgColorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig_db = _db.DB_PATH
        _db.DB_PATH = self.tmp.name

        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '文员')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

        from models import ShippingOrder, ShippingRecord, ShippingImage
        self.oid = ShippingOrder.create('2026-12-23', 'ACME')
        self.rid = ShippingRecord.create(
            '2026-12-23', 'ACME', '环保杂胶', '0.8白硬加面', '10', 'y', '5支', self.oid)
        self.iid = ShippingImage.create(
            self.oid, 'upload/2026-12/_t.jpg', 't.jpg',
            source='upload', record_pk=self.rid)
        ShippingImage.set_bg_color(self.iid, 'black')
        self.path = f'/api/v1/shipping-orders/images/{self.iid}/manual-verify'

    def tearDown(self):
        _db.DB_PATH = self._orig_db
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def test_extract_color_from_spec(self):
        from models import extract_color_from_spec
        cases = [
            ('0.8白硬加面', '白色'),
            ('1.2-黑中加面', '黑色'),
            ('0.4米白', '白色'),
            ('1.5米*850码', None),
            ('309A 15kg', None),
            ('', None),
        ]
        for spec, expected in cases:
            with self.subTest(spec=spec):
                self.assertEqual(extract_color_from_spec(spec), expected)

    def test_crud_and_longest_keyword_match(self):
        from models import LabelBgColorRule
        r1 = LabelBgColorRule.upsert('杂胶', 'black', '黑色')
        r2 = LabelBgColorRule.upsert('环保杂胶', 'black', '白色', source='manual_verify')
        self.assertNotEqual(r1['id'], r2['id'])
        self.assertEqual(LabelBgColorRule.match_rule('环保杂胶', 'black')['id'], r2['id'])
        self.assertEqual(LabelBgColorRule.match_rule('杂胶', 'black')['id'], r1['id'])
        self.assertIsNone(LabelBgColorRule.match_rule('环保杂胶', 'white'))

        # 同唯一键 upsert 更新而不新增
        r3 = LabelBgColorRule.upsert('环保杂胶', 'black', '米白')
        self.assertEqual(r3['id'], r2['id'])
        self.assertEqual(r3['approved_color'], '米白')
        self.assertEqual(len(LabelBgColorRule.list_rules()), 2)

        # 停用后不再命中；编辑改回人工来源；删除
        self.assertTrue(LabelBgColorRule.set_status(r3['id'], 'archived'))
        self.assertEqual(LabelBgColorRule.match_rule('环保杂胶', 'black')['id'], r1['id'])
        upd = LabelBgColorRule.update(r3['id'], approved_color='白色')
        self.assertEqual(upd['status'], 'archived')
        self.assertEqual(upd['source'], 'manual')
        self.assertTrue(LabelBgColorRule.delete(r3['id']))
        self.assertFalse(LabelBgColorRule.delete(r3['id']))

    def test_manual_verify_auto_memorizes_color(self):
        from models import LabelBgColorRule
        r = self.client.post(self.path, json={
            'verified': True, 'verdict': 'no_color_on_label',
            'reason': '人工判定:no_color_on_label'})
        self.assertEqual(r.status_code, 200, r.get_json())
        rule = LabelBgColorRule.match_rule('环保杂胶', 'black')
        self.assertIsNotNone(rule)
        self.assertEqual(rule['approved_color'], '白色')
        self.assertEqual(rule['source'], 'manual_verify')
        self.assertIsNotNone(rule['source_event_id'])

    def test_manual_verify_without_color_or_unverified_does_not_write(self):
        from models import LabelBgColorRule, ShippingImage
        # 规格无颜色词 → 不臆测
        ShippingImage.set_bg_color(self.iid, 'white')
        from models import ShippingRecord
        ShippingRecord.update(self.rid, {'specification': '309A 15kg'})
        r = self.client.post(self.path, json={'verified': True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(LabelBgColorRule.list_rules(), [])

        # verified=False → 不写
        ShippingRecord.update(self.rid, {'specification': '0.8白硬加面'})
        r = self.client.post(self.path, json={'verified': False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(LabelBgColorRule.list_rules(), [])

    def test_classify_injects_approved_color_prompt(self):
        from models import LabelBgColorRule
        from blueprints.ocr_pipeline import RecordImageProcessor

        captured = []

        class _FakeDS:
            API_KEY = 'fake-key'

            def compare_single_record(self, ocr_text, record, supplement_prompt=''):
                captured.append(supplement_prompt)
                return {'match_status': 'green', 'match_score': 95.0,
                        'reason': '颜色一致', 'prompt_text': 'prompt',
                        'raw_response': '{}'}

        rec = {'id': self.rid, 'product_name': '环保杂胶', 'specification': '0.8白硬加面'}
        proc = RecordImageProcessor(None, ocr_engine_getter=lambda n: _FakeDS())

        # 无记忆 → 不注入颜色段
        proc.classify('环保杂胶 0.8\n[标签背景: 黑色]', rec, with_supplement=False)
        self.assertEqual(captured[-1], '')

        # 写入记忆后 → 注入权威颜色；装柜页 with_supplement=False 同样生效
        LabelBgColorRule.upsert('环保杂胶', 'black', '白色', source='manual_verify')
        proc.classify('环保杂胶 0.8\n[标签背景: 黑色]', rec, with_supplement=False)
        self.assertIn('【已审核确认颜色】', captured[-1])
        self.assertIn('白色', captured[-1])
        self.assertIn('颜色比对时以「白色」为准', captured[-1])

        # 从 ocr_text 反解 bg_color（未显式传 bg_color 时）
        captured.clear()
        proc.classify('环保杂胶 0.8\n[标签背景: 黑色]', rec, with_supplement=True)
        self.assertIn('【已审核确认颜色】', captured[-1])

        # 背景色不同 → 不命中
        captured.clear()
        proc.classify('环保杂胶 0.8\n[标签背景: 白色]', rec, with_supplement=True)
        self.assertNotIn('【已审核确认颜色】', captured[-1])

    def test_management_page_and_api(self):
        r = self.client.get('/manage/label-bg-color-rules')
        self.assertEqual(r.status_code, 200)
        self.assertIn('缺色标签', r.get_data(as_text=True))

        r = self.client.post('/api/v1/manage/label-bg-color-rules', json={
            'product_name_keyword': '白磅布三文治',
            'bg_color': 'black',
            'approved_color': '白色',
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        rid = r.get_json()['row']['id']

        r = self.client.get('/api/v1/manage/label-bg-color-rules/list')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['count'], 1)

        r = self.client.patch(f'/api/v1/manage/label-bg-color-rules/{rid}',
                              json={'approved_color': '米白'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['row']['approved_color'], '米白')

        r = self.client.post(f'/api/v1/manage/label-bg-color-rules/{rid}/status',
                             json={'status': 'archived'})
        self.assertEqual(r.status_code, 200)

        r = self.client.get('/api/v1/manage/label-bg-color-rules/list?include_archived=1')
        self.assertEqual(r.get_json()['rows'][0]['status'], 'archived')

        r = self.client.delete(f'/api/v1/manage/label-bg-color-rules/{rid}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get('/api/v1/manage/label-bg-color-rules/list')
                         .get_json()['count'], 0)

        r = self.client.get('/api/v1/manage/label-bg-color-rules/suggest-color?specification=0.8白硬加面')
        self.assertEqual(r.get_json()['color'], '白色')

        # 非法入参 400
        r = self.client.post('/api/v1/manage/label-bg-color-rules', json={
            'product_name_keyword': 'X', 'bg_color': 'red', 'approved_color': '红色'})
        self.assertEqual(r.status_code, 400)

    def test_extract_color_from_ocr(self):
        from models import extract_color_from_ocr
        cases = [
            ('品名：\n环保加面杂胶\n规格：\n1.0黑色\n手感\n中硬\n[标签背景: 黑色]', '黑色'),
            ('环保杂胶\n0.6白色\n[标签背景: 黑色]', '白色'),
            ('环保杂胶\n0.6\n手感\n中性\n[标签背景: 黑色]', None),
            ('[标签背景: 黑色]', None),
            ('', None),
        ]
        for text, expected in cases:
            with self.subTest(ocr=text):
                self.assertEqual(extract_color_from_ocr(text), expected)

    def test_classify_skips_approved_color_when_label_has_color(self):
        from models import LabelBgColorRule
        from blueprints.ocr_pipeline import RecordImageProcessor

        captured = []

        class _FakeDS:
            API_KEY = 'fake-key'

            def compare_single_record(self, ocr_text, record, supplement_prompt=''):
                captured.append(supplement_prompt)
                return {'match_status': 'green', 'match_score': 95.0,
                        'reason': '颜色一致', 'prompt_text': 'prompt',
                        'raw_response': '{}'}

        rec = {'id': self.rid, 'product_name': '环保杂胶', 'specification': '1.0黑中加面'}
        proc = RecordImageProcessor(None, ocr_engine_getter=lambda n: _FakeDS())
        LabelBgColorRule.upsert('环保杂胶', 'black', '白色', source='manual_verify')

        # 标签明写「1.0黑色」+ 背景黑 → 不注入缺色兜底（复现 2026-12-25 订单 006）
        proc.classify('品名：\n环保加面杂胶\n规格：\n1.0黑色\n[标签背景: 黑色]',
                      rec, with_supplement=False)
        self.assertEqual(captured[-1], '')

        # 标签未写颜色词 + 背景黑 → 仍注入，且措辞限定为「仅适用于未写颜色词」
        proc.classify('品名：\n环保杂胶\n规格：\n1.0\n手感\n中性\n[标签背景: 黑色]',
                      rec, with_supplement=False)
        self.assertIn('【已审核确认颜色】', captured[-1])
        self.assertIn('仅适用于标签文字未写颜色词', captured[-1])

    def test_manual_verify_skips_rule_when_label_has_color(self):
        from models import LabelBgColorRule, OcrMatchEvent, ShippingImage
        ShippingImage.set_bg_color(self.iid, 'black')

        # 标签 OCR 明写「0.6白色」+ 背景黑 → 审核通过不得写记忆（复现 event 6482）
        OcrMatchEvent.create(
            'record_ocr', record_id=self.rid, order_id=self.oid,
            image_id=self.iid, record_source='shipping',
            ocr_text='品名：\n环保杂胶\n规格：\n0.6白色\n手感\n中性\n[标签背景: 黑色]',
            ocr_engine='paddleocr',
        )
        r = self.client.post(self.path, json={
            'verified': True, 'verdict': 'business_pass'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(LabelBgColorRule.list_rules(), [])

        # 真正缺色的标签 → 审核通过仍正常记忆
        OcrMatchEvent.create(
            'record_ocr', record_id=self.rid, order_id=self.oid,
            image_id=self.iid, record_source='shipping',
            ocr_text='品名：\n环保杂胶\n规格：\n0.6\n手感\n中性\n[标签背景: 黑色]',
            ocr_engine='paddleocr',
        )
        r = self.client.post(self.path, json={
            'verified': True, 'verdict': 'no_color_on_label'})
        self.assertEqual(r.status_code, 200, r.get_json())
        rule = LabelBgColorRule.match_rule('环保杂胶', 'black')
        self.assertIsNotNone(rule)
        self.assertEqual(rule['approved_color'], '白色')
        self.assertEqual(rule['source'], 'manual_verify')


if __name__ == '__main__':
    unittest.main()
