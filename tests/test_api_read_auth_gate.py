# -*- coding: utf-8 -*-
"""API 读鉴权闸门 + upload/ 目录鉴权 + 启动安全配置（2026-12-14 安全收口）。

背景：2026-12-14 的全面体检发现三处运行态问题 ——
  ① app.py 的 API 闸门只拦 POST/PATCH/PUT/DELETE，**GET 完全放行**：
     局域网内任何人无需登录就能 GET 走 export.csv（实测 9.3 MB / 292,498 行，
     含全量 OCR 原文 + AI 原始返回 + 人工核查人）、products（含成本价）、
     ocr-detail（含完整提示词）。
  ② /upload/ 整个目录匿名可下载（标签照 / 客户单据 / 原始录音）。
  ③ app.run(debug=True, host='0.0.0.0') 把 Werkzeug 交互式调试器挂上了局域网。

本文件把「收紧后的行为」钉死，防止以后有人把闸门改回去。

⚠️ 依赖 `tests/tempdb_helpers.py` 的临时库隔离 —— 本文件不碰生产库。
"""
import os
import unittest

from models import _db
from tests.tempdb_helpers import anchor_temp_db, known_async_jobs, release_temp_db

import tempfile


class ApiReadAuthGateTest(unittest.TestCase):
    """未登录的 GET 读口必须关闭；写口保持关闭。"""

    def setUp(self):
        self._known_jobs = known_async_jobs()
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, ShippingOrder, ShippingRecord, ShippingImage, OcrMatchEvent
        init_db()
        self.anchor = anchor_temp_db()

        # 2026-12-16 A 档-1:API 闸门加了 is_active 复检 → session 里的
        #   operator_id 必须**真的对应一个在册且启用的人**。
        #   原来这里写死 1(临时库里查不到人)→ 现在会被判「身份已失效」401。
        #   顺带把 A 档的角色门口径也覆盖到:文员能导出审计。
        from models.tasks_flow import StaffDB
        self.staff_id = StaffDB.create(name='闸门测试员', role='文员',
                                         is_active=1)['id']

        self.oid = ShippingOrder.create('2026-12-14', '闸门测试客户')
        self.rid = ShippingRecord.create(
            '2026-12-14', '闸门测试客户', '硬加面', '黑色', '10', 'y', '', self.oid)
        self.iid = ShippingImage.create(
            self.oid, '2026-12/gate-test.jpg', 'gate-test.jpg',
            source='upload', record_pk=self.rid)
        # 一条带 prompt_payload / ai_raw_response 的 ai_match 事件 ——
        # 用来验证「匿名调用 ocr-detail 时这两项被裁掉」
        OcrMatchEvent.create(
            'ai_match', self.rid, self.oid, self.iid,
            prompt_payload='SECRET_PROMPT_PAYLOAD_AAA',
            ai_raw_response='SECRET_AI_RAW_RESPONSE_BBB',
            ai_match_status='green', ai_match_score=95,
            ai_match_reason='品名规格一致', ai_engine='deepseek',
            prompt_version='compare_rows_v3')

        from app import create_app
        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        release_temp_db(self.anchor, _db, self._orig, self.tmp.name, self._known_jobs)

    def _login(self):
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.staff_id

    # ── 读口:必须 401 ──────────────────────────────────────────────
    def test_export_csv_requires_login(self):
        """未登录 GET export.csv → 401(这是本次整改的主要目标)。"""
        r = self.client.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(r.status_code, 401,
                         f'未登录导出审计 CSV 应 401,实际 {r.status_code}')

    def test_products_list_requires_login(self):
        """未登录 GET /api/v1/products → 401(里面有成本价)。"""
        r = self.client.get('/api/v1/products')
        self.assertEqual(r.status_code, 401,
                         f'未登录读商品主数据应 401,实际 {r.status_code}')

    def test_audit_aggregate_requires_login(self):
        """未登录 GET 审计聚合 → 401。"""
        r = self.client.get('/api/v1/audit/ocr-events/aggregate')
        self.assertEqual(r.status_code, 401,
                         f'未登录读审计聚合应 401,实际 {r.status_code}')

    def test_stock_ledger_still_guarded(self):
        """未登录 GET 库存台账 → 401(库存侧原本就有守卫,别改坏)。"""
        r = self.client.get('/api/v1/stock/ledger')
        self.assertEqual(r.status_code, 401)

    # ── 写口:保持 401(回归保护)────────────────────────────────────
    def test_write_still_requires_login(self):
        """未登录 POST → 401。"""
        r = self.client.post('/api/v1/shipping-orders',
                             json={'date': '2026-12-14', 'customer': 'X'})
        self.assertEqual(r.status_code, 401)

    # ── 白名单:移动端要能匿名用 ────────────────────────────────────
    def test_match_status_is_public(self):
        """未登录 GET match-status → 200(移动端轮询 OCR 进度要用)。"""
        r = self.client.get(f'/api/v1/shipping-orders/images/{self.iid}/match-status')
        self.assertEqual(r.status_code, 200,
                         f'match-status 应对匿名放行,实际 {r.status_code}')

    def test_ocr_detail_public_but_redacted(self):
        """未登录 GET ocr-detail → 200,但 prompt/原始响应被裁掉。"""
        r = self.client.get(f'/api/v1/shipping-orders/images/{self.iid}/ocr-detail')
        self.assertEqual(r.status_code, 200,
                         f'ocr-detail 应对匿名放行,实际 {r.status_code}')
        body = r.get_json()
        ai = body.get('detail', {}).get('ai') or {}
        self.assertNotIn('prompt_payload', ai,
                         '匿名调用不应拿到完整提示词')
        self.assertNotIn('ai_raw_response', ai,
                         '匿名调用不应拿到大模型原始返回')
        # 有用的部分要留着 —— 移动端 UI 靠它显示
        self.assertEqual(ai.get('ai_match_status'), 'green')
        self.assertEqual(ai.get('ai_match_reason'), '品名规格一致')

    def test_ocr_detail_full_for_logged_in(self):
        """已登录 GET ocr-detail → 完整字段(没有把功能改残)。"""
        self._login()
        r = self.client.get(f'/api/v1/shipping-orders/images/{self.iid}/ocr-detail')
        self.assertEqual(r.status_code, 200)
        ai = (r.get_json().get('detail', {}).get('ai')) or {}
        self.assertEqual(ai.get('prompt_payload'), 'SECRET_PROMPT_PAYLOAD_AAA')
        self.assertEqual(ai.get('ai_raw_response'), 'SECRET_AI_RAW_RESPONSE_BBB')

    def test_logged_in_can_read_export_csv(self):
        """已登录 GET export.csv → 200(正常业务不受影响)。"""
        self._login()
        r = self.client.get('/api/v1/audit/ocr-events/export.csv')
        self.assertEqual(r.status_code, 200,
                         f'已登录导出应 200,实际 {r.status_code}')


class UploadAuthTest(unittest.TestCase):
    """upload/ 目录鉴权:匿名拿不到图片;移动端访客与登录用户可以。"""

    def setUp(self):
        self._known_jobs = known_async_jobs()
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()
        self.anchor = anchor_temp_db()
        # 2026-12-16 A 档-1:operator_id 必须是真实在册且启用的人(见上文)
        from models.tasks_flow import StaffDB
        self.staff_id = StaffDB.create(name='闸门测试员', role='文员',
                                         is_active=1)['id']
        from app import create_app
        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        release_temp_db(self.anchor, _db, self._orig, self.tmp.name, self._known_jobs)

    def test_upload_requires_session(self):
        """匿名 GET /upload/xxx → 401。"""
        r = self.client.get('/upload/2026-12/whatever.jpg')
        self.assertEqual(r.status_code, 401,
                         f'匿名取图片应 401,实际 {r.status_code}')

    def test_upload_allowed_for_logged_in(self):
        """已登录 GET /upload/xxx → 不是 401(鉴权放行了,文件本身可能 404)。"""
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.staff_id
        r = self.client.get('/upload/2026-12/whatever.jpg')
        self.assertNotEqual(r.status_code, 401,
                            '已登录用户不该被 upload/ 闸门拦住')

    def test_mobile_guest_cannot_download_arbitrary_upload(self):
        """⚠️ 2026-12-16 A 档:访问过 /m/* **不再**等于放行整个 upload/ 目录。

        旧行为(session['mobile_guest'] 全局布尔)是**假防线**:
        任何人访问一次 /m/ 就能下载 upload/ 下**任意**文件(实测 1.15MB 标签照 200)。
        现在匿名只认**签名 URL**(按路径签 + 带 TTL)。
        """
        r = self.client.get('/m/')
        self.assertEqual(r.status_code, 200, f'/m/ 应可匿名访问,实际 {r.status_code}')
        r2 = self.client.get('/upload/2026-12/whatever.jpg')
        self.assertEqual(r2.status_code, 401,
                         f'匿名访客不该能取任意上传文件,实际 {r2.status_code}')

    def test_signed_upload_url_allowed_for_anonymous(self):
        """带有效签名的图片 URL → 放行(免登录移动端页面照样能看图)。"""
        from blueprints._upload_sign import upload_url
        with self.app.app_context():
            url = upload_url('2026-12/whatever.jpg')
        r = self.client.get(url)
        self.assertNotEqual(r.status_code, 401,
                            f'签名 URL 不该被 upload/ 闸门拦住,实际 {r.status_code}')

    def test_tampered_signature_rejected(self):
        """签名被改(换成别的路径的签名)→ 401(签名绑定路径)。"""
        from blueprints._upload_sign import upload_url
        with self.app.app_context():
            url = upload_url('2026-12/other.jpg')
        tampered = url.replace('other.jpg', 'whatever.jpg')
        r = self.client.get(tampered)
        self.assertEqual(r.status_code, 401,
                         f'改过路径的签名不该放行,实际 {r.status_code}')

    def test_voice_debug_subpath_blocked(self):
        """voice-debug/ 不对外提供(原始录音,含客户口述内容)。"""
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.staff_id
        r = self.client.get('/upload/voice-debug/20261214_120000_000/recording.pcm')
        self.assertEqual(r.status_code, 404,
                         f'voice-debug 应被封禁,实际 {r.status_code}')


class StartupSecurityConfigTest(unittest.TestCase):
    """启动参数与 SECRET_KEY 的安全默认值。

    ⚠️ 注意：这些用例必须**显式**给环境变量赋值，不能靠"删掉它"来测默认值 ——
    app.py 在 import 时会 load_dotenv()，reload 模块时 .env 里的值会被重新填回来。
    """

    _KEYS = ('FLASK_DEBUG', 'WORKLOG_HOST', 'WORKLOG_PORT',
             'WORKLOG_INTERACTIVE_DEBUGGER')

    def _with_env(self, **values):
        """按给定值设置启动环境变量 → 跑 fn → 还原。

        ⚠️ 覆盖必须发生在 reload **之后**：app.py 在 import 时 load_dotenv()，
        reload 会把 .env 里的值重新填回 os.environ。而 _startup_config()
        是在**调用时**读 os.environ 的，所以 reload 后再覆盖就一定生效。
        """
        import importlib
        import app as app_mod
        backup = {k: os.environ.get(k) for k in self._KEYS}
        try:
            for k in self._KEYS:
                os.environ.pop(k, None)
            importlib.reload(app_mod)          # load_dotenv 会先填一遍 .env
            for k in self._KEYS:
                os.environ.pop(k, None)
            for k, v in values.items():
                os.environ[k] = v
            return app_mod._startup_config()
        finally:
            for k, v in backup.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            importlib.reload(app_mod)

    def test_secret_key_missing_raises(self):
        """SECRET_KEY 缺失 → create_app() 直接失败(不回退到公开常量)。"""
        from app import create_app
        old = os.environ.pop('SECRET_KEY', None)
        try:
            with self.assertRaises(RuntimeError) as ctx:
                create_app()
            self.assertIn('SECRET_KEY', str(ctx.exception))
        finally:
            if old is not None:
                os.environ['SECRET_KEY'] = old

    def test_debug_on_does_not_enable_interactive_console(self):
        """FLASK_DEBUG=1(自动重载)与交互式控制台是**两个独立开关**。

        这是本次整改的核心设计：开发要保留「改代码自动重启」，
        但绝不因此把 /console 挂到局域网上。
        """
        debug, host, port, interactive = self._with_env(
            FLASK_DEBUG='1', WORKLOG_HOST='0.0.0.0')
        self.assertTrue(debug, 'FLASK_DEBUG=1 应开调试(自动重载)')
        self.assertFalse(interactive,
                         'FLASK_DEBUG=1 绝不能顺带打开交互式控制台')
        self.assertEqual(host, '0.0.0.0', '手机要能连,host 应保持 0.0.0.0')

    def test_interactive_debugger_forced_off_on_lan_host(self):
        """显式开交互式控制台 + 局域网地址 → 强制禁用。"""
        _debug, _host, _port, interactive = self._with_env(
            WORKLOG_INTERACTIVE_DEBUGGER='1', WORKLOG_HOST='0.0.0.0')
        self.assertFalse(interactive,
                         '交互式控制台绝不能绑在 0.0.0.0 上')

    def test_interactive_debugger_allowed_on_loopback(self):
        """显式开交互式控制台 + 本机地址 → 允许(纯本机开发场景)。"""
        _debug, host, _port, interactive = self._with_env(
            WORKLOG_INTERACTIVE_DEBUGGER='1', WORKLOG_HOST='127.0.0.1')
        self.assertTrue(interactive, '本机回环地址应允许交互式控制台')
        self.assertEqual(host, '127.0.0.1')

    def test_fallback_defaults(self):
        """环境变量为空值时的回退:debug 关、控制台关、host 0.0.0.0、端口 5050。

        用「空字符串」而不是「不设置」来测 —— 因为 app.py import 时会
        load_dotenv() 把 .env 的值填进来，「不设置」在有 .env 的机器上测不出来。
        """
        debug, host, port, interactive = self._with_env(
            FLASK_DEBUG='', WORKLOG_HOST='', WORKLOG_PORT='',
            WORKLOG_INTERACTIVE_DEBUGGER='')
        self.assertFalse(debug, '默认不该开调试')
        self.assertFalse(interactive, '默认不该开交互式控制台')
        self.assertEqual(host, '0.0.0.0')
        self.assertEqual(port, 5050)


if __name__ == '__main__':
    unittest.main()
