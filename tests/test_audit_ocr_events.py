"""OCR 事件审计页 — 单元测试入口"""
import os
import sys
import unittest
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, ShippingOrder, ShippingRecord, OcrMatchEvent
        init_db()
        self.oid = ShippingOrder.create('2026-07-25', 'C')
        self.rid = ShippingRecord.create('2026-07-25', 'C', '硬加面', '黑色', '1', 'y', '', self.oid)

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def _seed_pair(self, rid, oid, ai, human):
        """写一对(ai_match, human_verify)事件到同一 record。"""
        from models import OcrMatchEvent
        OcrMatchEvent.create('ai_match', rid, oid,
                             ai_match_status=ai, prompt_version='compare_rows_v1')
        OcrMatchEvent.create('human_verify', rid, oid, human_status=human)


class PromptStatsTests(_Base):
    def test_consistency_rate(self):
        """3 对:2 一致 + 1 不一致 + 1 仅 ai 无人工 → 总配对 3,一致率 2/3 = 66.7%。"""
        from models.audit_query import OcrEventAudit
        from models import ShippingRecord
        rid2 = ShippingRecord.create('2026-07-25', 'C', 'P', 'S', '1', 'y', '', self.oid)
        rid3 = ShippingRecord.create('2026-07-25', 'C', 'Q', 'S', '1', 'y', '', self.oid)
        rid4 = ShippingRecord.create('2026-07-25', 'C', 'R', 'S', '1', 'y', '', self.oid)
        self._seed_pair(self.rid, self.oid, 'green', 'green')   # 一致
        self._seed_pair(rid2, self.oid, 'green', 'green')       # 一致
        self._seed_pair(rid3, self.oid, 'red', 'green')         # 不一致
        self._seed_pair(rid4, self.oid, 'red', None)            # 仅 ai 无人工 → null_pairs=1,不计入分母

        rows = OcrEventAudit.prompt_stats()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r['prompt_version'], 'compare_rows_v1')
        self.assertEqual(r['total_pairs'], 3)
        self.assertEqual(r['consistent_pairs'], 2)
        self.assertEqual(r['inconsistent_pairs'], 1)
        self.assertEqual(r['null_pairs'], 1)
        self.assertAlmostEqual(r['consistency_rate'], 66.7, places=1)

    def test_filters_by_versions(self):
        from models.audit_query import OcrEventAudit
        from models import ShippingRecord
        rid2 = ShippingRecord.create('2026-07-25', 'C', 'P', 'S', '1', 'y', '', self.oid)
        from models import OcrMatchEvent
        OcrMatchEvent.create('ai_match', self.rid, self.oid, ai_match_status='green', prompt_version='v1')
        OcrMatchEvent.create('human_verify', self.rid, self.oid, human_status='green')
        OcrMatchEvent.create('ai_match', rid2, self.oid, ai_match_status='red', prompt_version='v2')
        OcrMatchEvent.create('human_verify', rid2, self.oid, human_status='red')

        rows = OcrEventAudit.prompt_stats(prompt_versions=['v1'])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['prompt_version'], 'v1')

    def test_no_events_returns_empty(self):
        from models.audit_query import OcrEventAudit
        rows = OcrEventAudit.prompt_stats()
        self.assertEqual(rows, [])


class RecordPairsTests(_Base):
    def test_join_logic(self):
        """同 record 有 ai_match + human_verify 时配对;只有 ai 没有 human_verify 时不出现。"""
        from models.audit_query import OcrEventAudit
        from models import ShippingRecord
        rid2 = ShippingRecord.create('2026-07-25', 'C', 'P', 'S', '1', 'y', '', self.oid)
        # rid: 配对一致
        self._seed_pair(self.rid, self.oid, 'green', 'green')
        # rid2: 配对不一致
        self._seed_pair(rid2, self.oid, 'red', 'green')

        rows, total = OcrEventAudit.record_pairs(prompt_version='compare_rows_v1')
        self.assertEqual(total, 2)
        self.assertEqual(len(rows), 2)
        # 按 ai_time DESC 排序:两条同秒插入,按 record_id DESC 兜底
        self.assertEqual(rows[0]['record_id'], rid2)  # 较后插入
        self.assertEqual(rows[1]['record_id'], self.rid)
        self.assertEqual(rows[0]['ai_status'], 'red')
        self.assertEqual(rows[0]['human_status'], 'green')
        self.assertEqual(rows[0]['is_consistent'], 0)
        self.assertEqual(rows[1]['is_consistent'], 1)

    def test_only_ai_no_human_excluded(self):
        """只有 ai_match 没有 human_verify 的 record 不出现在结果里。"""
        from models.audit_query import OcrEventAudit
        from models import OcrMatchEvent
        OcrMatchEvent.create('ai_match', self.rid, self.oid,
                             ai_match_status='red', prompt_version='v1')
        # 没有 human_verify

        rows, total = OcrEventAudit.record_pairs(prompt_version='v1')
        self.assertEqual(total, 0)
        self.assertEqual(rows, [])

    def test_latest_wins_for_human(self):
        """同一 record 多次核查,取 latest human_verify。"""
        from models.audit_query import OcrEventAudit
        from models import OcrMatchEvent
        OcrMatchEvent.create('ai_match', self.rid, self.oid,
                             ai_match_status='green', prompt_version='v1')
        # 第一次核查:红
        OcrMatchEvent.create('human_verify', self.rid, self.oid, human_status='red')
        # 第二次核查(覆盖):绿
        OcrMatchEvent.create('human_verify', self.rid, self.oid, human_status='green')

        rows, total = OcrEventAudit.record_pairs(prompt_version='v1')
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]['human_status'], 'green')  # latest wins
        self.assertEqual(rows[0]['is_consistent'], 1)


class AuditEndpointTests(_Base):
    def setUp(self):
        super().setUp()
        from app import create_app
        self.client = create_app().test_client()
        # 2026-12-14:API 闸门从「只管写方法」扩到「/api/v1/ 全方法」。
        # 审计导出/聚合含 OCR 原文 + AI 原始返回 + 核查人,未登录必须 401,
        # 所以这些端点测试要先有操作人身份。
        # 2026-12-16 A 档:① 闸门加 is_active 复检 → operator_id 得是**真实在册**的人;
        #   ② 审计导出加了角色门(EXPORT_AUDIT = 文员/调度)→ 用文员。
        from models.tasks_flow import StaffDB
        self.clerk = StaffDB.create(name='审计测试员', role='文员', is_active=1)
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.clerk['id']

    def test_aggregate_endpoint(self):
        """aggregate 端点返 JSON,rows 至少 1 行。"""
        self._seed_pair(self.rid, self.oid, 'green', 'green')
        resp = self.client.get('/api/v1/audit/ocr-events/aggregate')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body['success'])
        self.assertEqual(len(body['rows']), 1)
        self.assertEqual(body['rows'][0]['prompt_version'], 'compare_rows_v1')

    def test_records_endpoint_requires_prompt_version(self):
        resp = self.client.get('/api/v1/audit/ocr-events/records')
        self.assertEqual(resp.status_code, 400)
        body = resp.get_json()
        self.assertFalse(body['success'])
        self.assertIn('prompt_version', body['error'])

    def test_records_endpoint_returns_pairs(self):
        self._seed_pair(self.rid, self.oid, 'green', 'green')
        resp = self.client.get('/api/v1/audit/ocr-events/records?prompt_version=compare_rows_v1')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body['success'])
        self.assertEqual(body['total'], 1)
        self.assertEqual(len(body['rows']), 1)
        self.assertEqual(body['rows'][0]['record_id'], self.rid)
        self.assertEqual(body['rows'][0]['is_consistent'], 1)

    def test_export_csv_sanitizes_formula_injection(self):
        """CSV 中疑似公式的字符串必须按文本导出。"""
        import csv
        import io
        from models import OcrMatchEvent
        OcrMatchEvent.create(
            'ai_match', self.rid, self.oid, ai_match_reason='=1+1'
        )

        resp = self.client.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(resp.status_code, 200)
        text = resp.data.decode('utf-8-sig')
        row = next(csv.DictReader(io.StringIO(text)))
        self.assertEqual(row['ai_match_reason'], "'=1+1")
        self.assertEqual(row['ai_match_reason'][0], "'")

    def test_export_csv_returns_csv_file(self):
        self._seed_pair(self.rid, self.oid, 'green', 'green')
        resp = self.client.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/csv', resp.headers['Content-Type'])
        # BOM
        body = resp.data
        self.assertTrue(body.startswith(b'\xef\xbb\xbf'))
        text = body.decode('utf-8-sig')
        # header 行
        self.assertIn('event_id', text)
        self.assertIn('ai_match_status', text)


class ExportRowsTests(_Base):
    def test_includes_all_three_event_types(self):
        """导出含 record_ocr / ai_match / human_verify 三类全字段。"""
        from models.audit_query import OcrEventAudit
        from models import OcrMatchEvent
        OcrMatchEvent.create('record_ocr', self.rid, self.oid,
                             ocr_text='硬加面', ocr_engine='paddleocr',
                             ai_match_status='green', ai_engine='local_fuzzy',
                             product_name='硬加面', specification='黑色')
        OcrMatchEvent.create('ai_match', self.rid, self.oid,
                             ai_match_status='green', ai_engine='deepseek',
                             prompt_version='v1', prompt_payload='PROMPT',
                             ai_raw_response='{}')
        OcrMatchEvent.create('human_verify', self.rid, self.oid,
                             human_status='green', human_verified_by=None)

        rows = OcrEventAudit.export_rows()
        self.assertEqual(len(rows), 3)
        # 全字段存在
        for r in rows:
            for f in ('event_id', 'created_at', 'event_type', 'record_id', 'order_id',
                      'product_name', 'specification', 'ocr_text', 'ocr_engine',
                      'prompt_version', 'ai_match_status', 'human_status'):
                self.assertIn(f, r)

    def test_filters_by_event_types(self):
        """event_types=['ai_match'] 只返 ai_match。"""
        from models.audit_query import OcrEventAudit
        from models import OcrMatchEvent
        OcrMatchEvent.create('record_ocr', self.rid, self.oid, ocr_text='x')
        OcrMatchEvent.create('ai_match', self.rid, self.oid, ai_match_status='green')

        rows = OcrEventAudit.export_rows(event_types=['ai_match'])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['event_type'], 'ai_match')


class AuditPageRenderTests(_Base):
    """审计页 HTML 渲染回归 — 防止 `renderRecordsTable` 第二参数再次缺失."""

    def setUp(self):
        super().setUp()
        from app import create_app
        from models.tasks_flow import StaffDB
        # 创建并登录任意 active staff(登录闸门绕过需要)
        self.clerk = StaffDB.create(name="审计测试员", role="文员")
        self.client = create_app().test_client()
        with self.client.session_transaction() as sess:
            sess["operator_id"] = self.clerk["id"]

    def test_page_renders_with_fixed_render_records_table_signature(self):
        """Fix Round 1: renderRecordsTable 的第三参数 `data` 必须从 drillDown 传过来;
        否则模板 script 会在浏览器里抛 `data is not defined` ReferenceError,
        #records_pagination 永远不会写 textContent。
        """
        # 写 1 对事件,确保后端有数据(本断言只关心 HTML 自身)
        self._seed_pair(self.rid, self.oid, 'green', 'green')

        r = self.client.get('/audit/ocr-events')
        self.assertEqual(r.status_code, 200)
        body = r.data.decode('utf-8')
        # 1. 页面含 renderRecordsTable 函数定义
        self.assertIn('function renderRecordsTable', body)
        # 2. 新签名:函数定义带 `, data` 第三参数
        self.assertIn('function renderRecordsTable(rows, total, data)', body)
        # 3. 修复点:函数体里的 `data.limit` 不再是自由变量,需要从参数 `data` 解构
        self.assertIn('data.limit', body)
        # 4. drillDown 调用点已传第三参数
        self.assertIn('renderRecordsTable(data.rows, data.total, data)', body)


if __name__ == '__main__':
    unittest.main()
