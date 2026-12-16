# -*- coding: utf-8 -*-
"""第 4 批「0 档(绿牌不变量) + A 档(认证授权)」的回归测试。

本文件钉住三组新口径:

═══ 0 档 · 绿牌不变量 ═══════════════════════════════════════════════
    「绿牌 = 已核对无误」→ 核对者只有两个:DeepSeek 判定成功 / 人工确认。
    本地 RapidFuzz 是**机器判定**,单独不构成核对者。

    ⚠️ 第 2 批把「AI 比对不可用 → 不得出绿牌」的封顶**只写在 classify() 内部**,
      而 4 个「手动重跑本地」端点(/fuzzy-match ×3、/re-ocr)直接调
      match_label_to_row(),**绕过了封顶** → 降级黄牌被一键改写成绿牌,
      且 reason 里的降级留痕被抹掉(事后完全看不出该图曾在 AI 不可用时判过黄牌)。
      现在封顶提到模块级 cap_local_green(),classify() 与 4 个端点同源。

    另外:人工核查的留痕事件写失败时**不得置绿**(绿牌必须有凭据)。

═══ A 档 · 角色门 ══════════════════════════════════════════════════
    实机复现:models/_permissions.can() 此前**只在 task_flow.py 被调用**,
    三单写端点 / 库存改账 / 审计导出 / 商品主数据一处都没接 →
    最低权限的「打码」员工实测能改删他人订单与行级图、能导出 20MB 审计 CSV。
    现在统一走 blueprints/_perm.has()。

═══ A 档 · 作用域身份 ══════════════════════════════════════════════
    实机复现:POST /m/stock-count/identity {"staff_id": N} 直接写 session.operator_id
    → 任何人可铸造任意身份(文员)→ 改订单/导出审计/过账全开。
    现在发的是**盘点专用**作用域身份:只能调 /api/v1/stock/counts/*,其余 403。
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402

from blueprints.ocr_pipeline import GREEN_CAP_REASON  # noqa: E402


class _Base(unittest.TestCase):
    """临时库 + 登录态的测试基座。"""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        self._login_as('文员')

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    # ── 工具 ───────────────────────────────────────────────
    def _login_as(self, role, name=None):
        from models.tasks_flow import StaffDB
        sid = StaffDB.create(name or ('测试-%s' % role), role, is_active=1)['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid
        return sid

    def sql(self, query, params=()):
        conn = sqlite3.connect(_db.DB_PATH)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    # ── 三单 fixture ────────────────────────────────────────
    def _shipping(self):
        from models import ShippingOrder, ShippingRecord, ShippingImage
        oid = ShippingOrder.create('2026-12-16', 'ACME')
        rid = ShippingRecord.create('2026-12-16', 'ACME', '硬加面', '黑色', '10',
                                    'y', '5支', oid)
        iid = ShippingImage.create(oid, 'upload/2026-12/_s.jpg', 's.jpg',
                                   source='upload', record_pk=rid)
        return oid, rid, iid

    def _inbound(self):
        from models import InboundOrder, InboundRecord, InboundImage
        oid = InboundOrder.create('2026-12-16', '供应商X')
        rid = InboundRecord.create(oid, '硬加面', '黑色', '10', 'y', '5支')
        iid = InboundImage.create(oid, 'upload/2026-12/_i.jpg', 'i.jpg',
                                  source='upload', record_pk=rid)
        return oid, rid, iid

    def _loading(self):
        from models import LoadingOrder, LoadingOrderRecord, LoadingOrderImage
        oid = LoadingOrder.create('2026-12-16', 'ACME')
        rid = LoadingOrderRecord.create(date='2026-12-16', customer='ACME',
                                        product_name='硬加面', specification='黑色',
                                        quantity='10', unit='y', remark='5支',
                                        order_pk=oid)
        iid = LoadingOrderImage.create(oid, 'upload/2026-12/_l.jpg', 'l.jpg',
                                       source='upload', record_pk=rid)
        return oid, rid, iid


# ══════════════════════════════════════════════════════════════════
# 0 档 · 绿牌不变量 —— 本地匹配不得出绿牌
# ══════════════════════════════════════════════════════════════════

class LocalGreenCapTests(_Base):
    """手动重跑本地匹配(/fuzzy-match、/re-ocr)在 AI 可用时**不得**返回绿牌。"""

    OCR_OK = {'ocr_text': '品名：硬加面\n规格：黑色', 'avg_conf': 0.92,
              'bg_color': None}

    def _patched(self, module, processor_attr):
        """把该单的 OCR 抽取与本地匹配都打成「判绿」,只留下封顶这一层是真实的。"""
        return (
            patch('blueprints.ocr_pipeline.deepseek_configured', return_value=True),
            patch('blueprints.%s.%s.extract_ocr' % (module, processor_attr),
                  return_value=dict(self.OCR_OK)),
            patch('blueprints.%s.match_label_to_row' % module,
                  return_value=('green', 95.0, '品名规格一致')),
        )

    def _run(self, module, processor_attr, url):
        p1, p2, p3 = self._patched(module, processor_attr)
        with p1, p2, p3:
            r = self.client.post(url)
        return r

    # ── ① 出货 /fuzzy-match ──
    def test_shipping_fuzzy_match_capped_to_yellow(self):
        _, _, iid = self._shipping()
        r = self._run('shipping', 'shipping_processor',
                      '/api/v1/shipping-orders/images/%d/fuzzy-match' % iid)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body.get('match_status'), 'yellow',
                         'DeepSeek 可用时,本地匹配不得出绿牌,实际=%r'
                         % body.get('match_status'))
        self.assertIn(GREEN_CAP_REASON, body.get('reason') or '',
                      '降级留痕必须留在 reason 里')

    def test_shipping_fuzzy_match_keeps_original_reason(self):
        """封顶只**追加**降级标记,不覆盖原来的判断依据。"""
        _, _, iid = self._shipping()
        r = self._run('shipping', 'shipping_processor',
                      '/api/v1/shipping-orders/images/%d/fuzzy-match' % iid)
        reason = r.get_json().get('reason') or ''
        self.assertIn('品名规格一致', reason, '原判断依据不能被封顶冲掉')
        self.assertIn(GREEN_CAP_REASON, reason)

    def test_shipping_fuzzy_match_persists_capped_status(self):
        """落库也要是黄牌(不是只有响应体变了)。"""
        from models import ShippingImage
        _, _, iid = self._shipping()
        self._run('shipping', 'shipping_processor',
                  '/api/v1/shipping-orders/images/%d/fuzzy-match' % iid)
        img = ShippingImage.get_by_id(iid)
        self.assertEqual(img.get('match_status'), 'yellow',
                         '落库的 match_status 也必须被封顶')

    # ── ② 出货 /re-ocr ──
    def test_shipping_re_ocr_capped_to_yellow(self):
        _, _, iid = self._shipping()
        r = self._run('shipping', 'shipping_processor',
                      '/api/v1/shipping-orders/images/%d/re-ocr' % iid)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertNotEqual(body.get('match_status'), 'green',
                            '/re-ocr 同样不得绕过封顶,实际=%r'
                            % body.get('match_status'))
        self.assertIn(GREEN_CAP_REASON, body.get('reason') or '')

    # ── ③ 入库 /fuzzy-match ──
    #    ⚠️ 入库端点与出货不同:它先从 ocr_match_event 里取**缓存的 OCR 原文**,
    #    没有才回落到读文件跑 PaddleOCR。所以这里造一条 record_ocr 事件当缓存。
    def test_inbound_fuzzy_match_capped_to_yellow(self):
        from models import OcrMatchEvent
        oid, rid, iid = self._inbound()
        OcrMatchEvent.create('record_ocr', record_id=rid, order_id=oid,
                             image_id=iid, ocr_text='品名：硬加面\n规格：黑色',
                             ocr_engine='paddleocr', record_source='inbound')
        with patch('blueprints.ocr_pipeline.deepseek_configured', return_value=True), \
             patch('blueprints.inbound.detect_bg_color', return_value=None), \
             patch('blueprints.inbound.match_label_to_row',
                   return_value=('green', 95.0, '品名规格一致')):
            r = self.client.post(
                '/api/v1/inbound-orders/images/%d/fuzzy-match' % iid)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body.get('match_status'), 'yellow')
        self.assertIn(GREEN_CAP_REASON, body.get('reason') or '')

    # ── ④ 装柜 /fuzzy-match ──
    def test_loading_fuzzy_match_capped_to_yellow(self):
        _, _, iid = self._loading()
        r = self._run('loading', 'loading_processor',
                      '/api/v1/loading-orders/images/%d/fuzzy-match' % iid)
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body.get('match_status'), 'yellow')
        self.assertIn(GREEN_CAP_REASON, body.get('reason') or '')

    # ── ⑤ 没配 DeepSeek key → 行为不变(第 2 批既定口径)──
    def test_no_deepseek_key_keeps_green(self):
        """未配 key 的用户:本地匹配是唯一判定源 → 绿牌保留(别误伤)。"""
        _, _, iid = self._shipping()
        with patch('blueprints.ocr_pipeline.deepseek_configured', return_value=False), \
             patch('blueprints.shipping.shipping_processor.extract_ocr',
                   return_value=dict(self.OCR_OK)), \
             patch('blueprints.shipping.match_label_to_row',
                   return_value=('green', 95.0, '品名规格一致')):
            r = self.client.post(
                '/api/v1/shipping-orders/images/%d/fuzzy-match' % iid)
        body = r.get_json()
        self.assertEqual(body.get('match_status'), 'green',
                         '未配 DeepSeek key 时不该封顶(第 2 批既定口径)')
        self.assertNotIn(GREEN_CAP_REASON, body.get('reason') or '')

    # ── ⑥ 非绿牌不受影响 ──
    def test_red_status_not_affected(self):
        """封顶只针对绿牌;红/黄牌原样透传。"""
        _, _, iid = self._shipping()
        with patch('blueprints.ocr_pipeline.deepseek_configured', return_value=True), \
             patch('blueprints.shipping.shipping_processor.extract_ocr',
                   return_value=dict(self.OCR_OK)), \
             patch('blueprints.shipping.match_label_to_row',
                   return_value=('red', 30.0, '品名不符')):
            r = self.client.post(
                '/api/v1/shipping-orders/images/%d/fuzzy-match' % iid)
        body = r.get_json()
        self.assertEqual(body.get('match_status'), 'red')
        self.assertNotIn(GREEN_CAP_REASON, body.get('reason') or '')


class CapLocalGreenUnitTests(unittest.TestCase):
    """封顶函数本身的边界(不依赖端点)。"""

    def test_non_green_passthrough(self):
        from blueprints.ocr_pipeline import cap_local_green
        with patch('blueprints.ocr_pipeline.deepseek_configured', return_value=True):
            self.assertEqual(cap_local_green('yellow', 'x'), ('yellow', 'x'))
            self.assertEqual(cap_local_green('red', 'x'), ('red', 'x'))
            self.assertEqual(cap_local_green('', 'x'), ('', 'x'))

    def test_force_cap_ignores_key_config(self):
        """force_cap=True → 不看环境变量,无条件封顶(AI 调用失败的降级场景)。"""
        from blueprints.ocr_pipeline import cap_local_green
        with patch('blueprints.ocr_pipeline.deepseek_configured', return_value=False):
            status, reason = cap_local_green('green', '依据', force_cap=True)
        self.assertEqual(status, 'yellow')
        self.assertIn(GREEN_CAP_REASON, reason)

    def test_marker_not_duplicated(self):
        """幂等:标记已在 reason 里就不再追加一遍。"""
        from blueprints.ocr_pipeline import cap_local_green
        with patch('blueprints.ocr_pipeline.deepseek_configured', return_value=True):
            _, reason = cap_local_green('green', GREEN_CAP_REASON)
        self.assertEqual(reason.count(GREEN_CAP_REASON), 1)


# ══════════════════════════════════════════════════════════════════
# 0 档 · 人工核查留痕 —— 事件写失败不得置绿
# ══════════════════════════════════════════════════════════════════

class ManualVerifyTraceTests(_Base):

    def test_event_write_failure_does_not_set_green(self):
        """留痕事件写失败 → **不置绿**,并明确报错(绿牌必须有凭据)。"""
        from models import ShippingImage
        _, _, iid = self._shipping()
        with patch('blueprints._order_api_common.OcrMatchEvent.create',
                   return_value=None):
            r = self.client.post(
                '/api/v1/shipping-orders/images/%d/manual-verify' % iid,
                json={'verified': True})
        self.assertEqual(r.status_code, 500,
                         '留痕失败必须报错,不能装作成功')
        img = ShippingImage.get_by_id(iid)
        self.assertNotEqual(img.get('human_verified'), 1,
                            '留痕失败时不得置绿(绿牌必须有凭据)')

    def test_event_write_failure_is_audited(self):
        """留痕失败要写审计日志(事后查得到)。"""
        _, _, iid = self._shipping()
        with patch('blueprints._order_api_common.OcrMatchEvent.create',
                   return_value=None):
            self.client.post(
                '/api/v1/shipping-orders/images/%d/manual-verify' % iid,
                json={'verified': True})
        rows = self.sql("SELECT action FROM audit_log WHERE action = ?",
                         ('manual_verify_event_failed',))
        self.assertEqual(len(rows), 1, '留痕失败必须留审计痕迹')

    def test_human_reason_persisted(self):
        """人工核查理由要落库(审核页能显示「为什么放行」)。"""
        _, _, iid = self._shipping()
        r = self.client.post(
            '/api/v1/shipping-orders/images/%d/manual-verify' % iid,
            json={'verified': True, 'reason': '人工核对标签无误'})
        self.assertEqual(r.status_code, 200)
        rows = self.sql(
            "SELECT human_reason FROM ocr_match_event "
            "WHERE event_type = 'human_verify' ORDER BY id DESC LIMIT 1")
        self.assertTrue(rows, '人工核查必须写 human_verify 事件')
        self.assertEqual(rows[0][0], '人工核对标签无误',
                         '核查理由必须落库')

    def test_response_body_unchanged(self):
        """响应体保持契约原样(不返回 human_reason)—— 契约快照优先。"""
        _, _, iid = self._shipping()
        r = self.client.post(
            '/api/v1/shipping-orders/images/%d/manual-verify' % iid,
            json={'verified': True, 'reason': '人工核对标签无误'})
        body = r.get_json()
        self.assertNotIn('human_reason', body,
                         '响应体是契约基线,理由的价值在落库不在响应')

    def test_string_false_cancels_verification(self):
        """字符串 'false' = 取消核查(不是确认核查)。"""
        _, _, iid = self._shipping()
        r = self.client.post(
            '/api/v1/shipping-orders/images/%d/manual-verify' % iid,
            json={'verified': 'false'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json().get('human_verified'))


# ══════════════════════════════════════════════════════════════════
# A 档 · 角色门
# ══════════════════════════════════════════════════════════════════

class RoleGateTests(_Base):
    """写端点必须按角色放行(不是「登录了就全能」)。"""

    def test_clerk_can_update_record(self):
        """对照组:文员能改明细(别把正常业务拦死)。"""
        _, rid, _ = self._shipping()
        r = self.client.put('/api/v1/shipping-orders/records/%d' % rid,
                            json={'product_name': '新商品名'})
        self.assertEqual(r.status_code, 200)

    def test_coder_cannot_update_record(self):
        """打码角色不能改订单(此前任何登录者都能改)。"""
        self._login_as('打码')
        _, rid, _ = self._shipping()
        r = self.client.put('/api/v1/shipping-orders/records/%d' % rid,
                            json={'product_name': '新商品名'})
        self.assertEqual(r.status_code, 403)

    def test_driver_cannot_update_record(self):
        _, rid, _ = self._shipping()
        self._login_as('司机')
        r = self.client.put('/api/v1/shipping-orders/records/%d' % rid,
                            json={'product_name': '新商品名'})
        self.assertEqual(r.status_code, 403)

    def test_permission_check_precedes_existence_check(self):
        """权限检查在最前面 → 未授权时**不泄露**记录是否存在(403 而不是 404)。"""
        self._login_as('打码')
        r = self.client.put('/api/v1/shipping-orders/records/999999',
                            json={'product_name': 'X'})
        self.assertEqual(r.status_code, 403)

    def test_coder_cannot_manual_verify(self):
        """人工核查 = 放行 → 打码/司机不能做。"""
        _, _, iid = self._shipping()
        self._login_as('打码')
        r = self.client.post(
            '/api/v1/shipping-orders/images/%d/manual-verify' % iid,
            json={'verified': True})
        self.assertEqual(r.status_code, 403)

    def test_driver_cannot_delete_image(self):
        """删图 = 删证据 → 司机不能做。"""
        _, _, iid = self._shipping()
        self._login_as('司机')
        r = self.client.delete('/api/v1/shipping-orders/images/%d' % iid)
        self.assertEqual(r.status_code, 403)

    def test_coder_cannot_export_audit(self):
        """审计导出(含 AI 原始返回)→ 只有文员/调度。"""
        self._login_as('打码')
        r = self.client.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(r.status_code, 403)

    def test_clerk_can_export_audit(self):
        """对照组:文员能导出。"""
        r = self.client.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(r.status_code, 200)

    def test_coder_cannot_post_stock(self):
        """库存过账 = 改账面数 → 打码不能做。"""
        self._login_as('打码')
        r = self.client.post('/api/v1/shipping-orders/1/post')
        self.assertEqual(r.status_code, 403)

    def test_clerk_can_post_stock(self):
        """对照组:文员能过账(走到业务校验,不是被权限门拦)。"""
        r = self.client.post('/api/v1/shipping-orders/1/post')
        self.assertNotEqual(r.status_code, 403,
                            '文员不该被库存权限门拦住')

    def test_cost_price_hidden_from_driver(self):
        """成本价只给文员/调度/仓管;其他角色看不到该字段。"""
        self._login_as('司机')
        r = self.client.get('/api/v1/products')
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        for p in (body.get('products') or []):
            self.assertNotIn('cost_price', p,
                             '无 VIEW_COST_PRICE 的角色不该拿到成本价')

    def test_cost_price_visible_to_clerk(self):
        self._login_as('文员')
        r = self.client.get('/api/v1/products')
        self.assertEqual(r.status_code, 200)
        products = r.get_json().get('products') or []
        if products:
            self.assertIn('cost_price', products[0],
                          '文员应当能看到成本价')

    def test_inactive_staff_session_rejected_by_api(self):
        """停用/离职人员的 session 在 API 侧也必须失效(A 档-1)。"""
        sid = self._login_as('文员')
        from models.tasks_flow import StaffDB
        StaffDB.update(sid, is_active=0)
        r = self.client.get('/api/v1/products')
        self.assertEqual(r.status_code, 401,
                         '停用人员的 session 在 API 侧必须失效')


# ══════════════════════════════════════════════════════════════════
# A 档 · 作用域身份(移动端盘点)
# ══════════════════════════════════════════════════════════════════

class ScopeIdentityTests(_Base):
    """/m/stock-count/identity 发的是**盘点专用**身份,不是完整登录态。

    ⚠️ 这里必须用**匿名 client**(没登过录的)——
       已经是完整登录态的人再点「选我」是 /login 的换人语义(不降权),
       不属于本组要覆盖的「免登录页面铸造身份」场景。
    """

    def setUp(self):
        super().setUp()
        self.anon = self.client.application.test_client()

    def _staff(self, role):
        from models.tasks_flow import StaffDB
        return StaffDB.create('身份测试-%s' % role, role, is_active=1)['id']

    def test_identity_grants_scoped_session(self):
        sid = self._staff('仓管')
        r = self.anon.post('/m/stock-count/identity', json={'staff_id': sid})
        self.assertEqual(r.status_code, 200)
        with self.anon.session_transaction() as s:
            self.assertEqual(s.get('operator_id'), sid)
            self.assertEqual(s.get('op_scope'), 'stock_count',
                             '必须发作用域身份(盘点专用)')

    def test_identity_rejects_role_without_count_rights(self):
        """司机没有盘点权限 → 不能领这个身份。"""
        sid = self._staff('司机')
        r = self.anon.post('/m/stock-count/identity', json={'staff_id': sid})
        self.assertEqual(r.status_code, 403)

    def test_identity_rate_limited(self):
        """领身份有频次限制(防批量试 id)。"""
        sid = self._staff('仓管')
        codes = []
        for _ in range(5):
            codes.append(self.anon.post('/m/stock-count/identity',
                                        json={'staff_id': sid}).status_code)
        self.assertIn(429, codes, '重复领身份必须被限流,实际=%s' % codes)

    def test_scoped_session_cannot_touch_orders(self):
        """作用域身份 → 改订单 403(不能顺手当文员用)。"""
        sid = self._staff('仓管')
        self.anon.post('/m/stock-count/identity', json={'staff_id': sid})
        _, rid, _ = self._shipping()
        r = self.anon.put('/api/v1/shipping-orders/records/%d' % rid,
                          json={'product_name': 'X'})
        self.assertEqual(r.status_code, 403,
                         '盘点专用身份不该能改订单')

    def test_scoped_session_cannot_export_audit(self):
        sid = self._staff('仓管')
        self.anon.post('/m/stock-count/identity', json={'staff_id': sid})
        r = self.anon.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(r.status_code, 403)

    def test_scoped_session_can_reach_stock_counts(self):
        """盘点专用身份 → 盘点 API 放行(正常业务不受影响)。"""
        sid = self._staff('仓管')
        self.anon.post('/m/stock-count/identity', json={'staff_id': sid})
        r = self.anon.get('/api/v1/stock/counts')
        self.assertNotEqual(r.status_code, 403,
                            '作用域身份应当能访问盘点 API,实际 %s' % r.status_code)

    def test_scoped_session_page_restricted(self):
        """作用域身份 → 别的页面送回盘点页(不能逛整个工作台)。"""
        sid = self._staff('仓管')
        self.anon.post('/m/stock-count/identity', json={'staff_id': sid})
        r = self.anon.get('/staff')
        self.assertIn(r.status_code, (302, 403),
                      '作用域身份不该能访问别的页面,实际 %s' % r.status_code)


if __name__ == '__main__':
    unittest.main()
