# -*- coding: utf-8 -*-
"""第 4 批「补漏」回归测试(独立复核发现 + 自查发现)。

独立复核(verifier)抓到的三条 + 我自查发现的一条,本文件各钉一组:

═══ ① 三单写端点裸奔(复核 A / 🔴)══════════════════════════════════════
    本批先把「三单共享实现」的 6 个写端点接上了角色门(blueprints/_order_api_common.py),
    但**三单蓝图自己**的写端点一处都没接 —— 实测最低权限的「打码」员工:
        POST   /api/v1/shipping-orders             → 201(建单)
        POST   /api/v1/shipping-orders/<id>/records → 201(加明细)
        PATCH  /api/v1/shipping-orders/<id>         → 200(改单头)
        DELETE /api/v1/shipping-orders/records/<id> → 200(删明细)
    现在:蓝图级 before_request 表驱动闸门(blueprints/_order_write_gate.py)。

═══ ② 迁移静默失败(复核 B / 🔴)══════════════════════════════════════════
    ocr_match_event 的回填表达式**硬引用**了 9 张业务表,而这些表在 init_db 的
    **后面**才建 → 老库/换机恢复场景报「no such table: shipping_images」
    → 异常被吞 → 表里没有 record_source → 之后每次 OCR 事件 INSERT 都失败
    → 人工核查全线 500(证据链断)。
    现在:动态回填(只引用存在的表) + schema-only 兜底 + 再失败则中止启动。

═══ ③ 人员档案提权链(复核 C / 🔴)════════════════════════════════════════
    实测「打码」POST /staff/add → 302 且**库里真建出 role=调度 账号**
    → 再登录就拿到高权限(改订单/导出审计/库存改账)。
    现在:人员档案写端点接 MANAGE_STAFF(调度/文员/仓管)。

═══ ④ 移动端现场作业断链(自查 / 🔴)═════════════════════════════════════
    app.py 的 API 闸门要求所有 /api/v1/ 写操作都有 operator_id,
    但**移动端页面根本没有身份入口**(navbar 被 {% block navbar %}{% endblock %} 抹掉)
    → 现场人员在手机上拍照/确认/点数只会拿到 401「未登录」→ 现场没法作业。
    现在:未登录时 /m/* 页面顶部给「选我」入口(带 next),登录后回原页。
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402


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

    def _login_as(self, role, name=None):
        from models.tasks_flow import StaffDB
        sid = StaffDB.create(name or ('测试-%s' % role), role, is_active=1)['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid
        return sid

    def _clear_session(self):
        with self.client.session_transaction() as s:
            s.clear()

    def sql(self, query, params=()):
        conn = sqlite3.connect(_db.DB_PATH)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def _shipping(self):
        from models import ShippingOrder, ShippingRecord
        oid = ShippingOrder.create('2026-12-16', 'ACME')
        rid = ShippingRecord.create('2026-12-16', 'ACME', '硬加面', '黑色', '10',
                                    'y', '5支', oid)
        return oid, rid


# ══════════════════════════════════════════════════════════════════
# ① 三单写端点角色门
# ══════════════════════════════════════════════════════════════════

class OrderWriteRoleGateTests(_Base):
    """「打码」不能再改/删别人的订单;「司机」仍能现场拍照。"""

    def test_coder_cannot_create_shipping_order(self):
        self._login_as('打码')
        r = self.client.post('/api/v1/shipping-orders',
                             json={'date': '2026-12-16', 'customer': 'ACME'})
        self.assertEqual(r.status_code, 403, '打码不该能建单')

    def test_coder_cannot_create_inbound_order(self):
        self._login_as('打码')
        r = self.client.post('/api/v1/inbound-orders',
                             json={'date': '2026-12-16', 'supplier': '供应商X'})
        self.assertEqual(r.status_code, 403, '打码不该能建入库单')

    def test_coder_cannot_create_loading_order(self):
        self._login_as('打码')
        r = self.client.post('/api/v1/loading-orders',
                             json={'date': '2026-12-16', 'customer': 'ACME'})
        self.assertEqual(r.status_code, 403, '打码不该能建装柜单')

    def test_coder_cannot_add_record(self):
        oid, _ = self._shipping()
        self._login_as('打码')
        r = self.client.post('/api/v1/shipping-orders/%d/records' % oid,
                             json={'product_name': '硬加面', 'specification': '黑色',
                                   'quantity': '10', 'unit': 'y', 'remark': ''})
        self.assertEqual(r.status_code, 403, '打码不该能加明细')

    def test_coder_cannot_patch_order(self):
        oid, _ = self._shipping()
        self._login_as('打码')
        r = self.client.patch('/api/v1/shipping-orders/%d' % oid,
                              json={'order_note': 'x'})
        self.assertEqual(r.status_code, 403, '打码不该能改单头')

    def test_coder_cannot_delete_record(self):
        oid, rid = self._shipping()
        self._login_as('打码')
        r = self.client.delete('/api/v1/shipping-orders/records/%d' % rid)
        self.assertEqual(r.status_code, 403, '打码不该能删明细')

    def test_coder_cannot_run_local_fuzzy_match(self):
        """AI 判定端点会写 match_status(绿牌来源)→ 同样要角色门。"""
        from models import ShippingImage
        oid, rid = self._shipping()
        iid = ShippingImage.create(oid, 'upload/2026-12/_s.jpg', 's.jpg',
                                   source='upload', record_pk=rid)
        self._login_as('打码')
        r = self.client.post('/api/v1/shipping-orders/images/%d/fuzzy-match' % iid)
        self.assertEqual(r.status_code, 403, '打码不该能跑本地匹配改判定')

    def test_clerk_still_can_create_order(self):
        """口径不能误伤主力角色。"""
        r = self.client.post('/api/v1/shipping-orders',
                             json={'date': '2026-12-16', 'customer': 'ACME'})
        self.assertEqual(r.status_code, 201, '文员必须还能建单')

    def test_driver_can_capture_but_not_edit_order(self):
        """现场采集(拍照/摆位/打点)对司机放行 —— 别把现场作业卡死。"""
        oid, rid = self._shipping()
        self._login_as('司机')
        # 上传行级图:没有文件会 400,但**不能是 403**(闸门放行了)
        r = self.client.post('/api/v1/shipping-orders/records/%d/images' % rid)
        self.assertNotEqual(r.status_code, 403, '司机不该被挡在现场采集之外')
        # 但改单据必须被挡
        r2 = self.client.post('/api/v1/shipping-orders',
                              json={'date': '2026-12-16', 'customer': 'ACME'})
        self.assertEqual(r2.status_code, 403, '司机不该能建单')

    def test_coder_cannot_capture(self):
        oid, rid = self._shipping()
        self._login_as('打码')
        r = self.client.post('/api/v1/shipping-orders/records/%d/images' % rid)
        self.assertEqual(r.status_code, 403, '打码只打码,不该能拍照上传')

    def test_coder_cannot_run_placement_detect(self):
        """摆放图 OpenCV 重检(detect)也归现场采集 → 打码 403。"""
        self._login_as('打码')
        r = self.client.post('/api/v1/shipping-orders/placement-images/999999/detect')
        self.assertEqual(r.status_code, 403, '打码不该能跑 OpenCV 重检')

    def test_driver_can_run_placement_detect(self):
        self._login_as('司机')
        r = self.client.post('/api/v1/shipping-orders/placement-images/999999/detect')
        self.assertNotEqual(r.status_code, 403, '司机不该被挡在现场采集之外')


class TaskEvidenceRoleGateTests(_Base):
    """任务证据照的上传/删除也接同一套口径(司机要传装车照/签收单)。"""

    def test_coder_cannot_upload_task_evidence(self):
        self._login_as('打码')
        r = self.client.post('/api/v1/tasks/999999/images')
        self.assertEqual(r.status_code, 403, '打码不该能传任务证据照')

    def test_driver_can_upload_task_evidence(self):
        self._login_as('司机')
        r = self.client.post('/api/v1/tasks/999999/images')
        self.assertNotEqual(r.status_code, 403, '司机不该被挡在传证据照之外')

    def test_coder_cannot_delete_task_evidence(self):
        self._login_as('打码')
        r = self.client.delete('/api/v1/tasks/images/999999')
        self.assertEqual(r.status_code, 403, '打码不该能删任务证据照')


# ══════════════════════════════════════════════════════════════════
# ③ 人员档案提权链
# ══════════════════════════════════════════════════════════════════

class StaffRosterRoleGateTests(_Base):
    """低权限账号不能铸造高权限账号。"""

    def _count_staff(self):
        return self.sql('SELECT COUNT(*) FROM staff')[0][0]

    def test_coder_cannot_add_staff(self):
        self._login_as('打码')
        before = self._count_staff()
        r = self.client.post('/staff/add',
                             data={'name': '提权账号', 'role': '调度'})
        self.assertIn(r.status_code, (302, 403), '应被拒')
        self.assertEqual(self._count_staff(), before, '不该建出账号')
        self.assertEqual(
            self.sql("SELECT COUNT(*) FROM staff WHERE name='提权账号'")[0][0], 0)

    def test_clerk_can_add_staff(self):
        before = self._count_staff()
        r = self.client.post('/staff/add',
                             data={'name': '新同事', 'role': '司机'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self._count_staff(), before + 1, '文员应能维护名册')


# ══════════════════════════════════════════════════════════════════
# ④ 移动端「选我」身份入口
# ══════════════════════════════════════════════════════════════════

class MobileIdentityEntryTests(_Base):
    """移动端免登录可看,但写操作要身份 → 页面必须给得出这个身份。"""

    def test_mobile_page_shows_login_entry_when_anonymous(self):
        self._clear_session()
        r = self.client.get('/m/shipping-today')
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('选我', html, '未登录时移动端应有「选我」入口')
        self.assertIn('/login?next=', html, '入口必须带 next(登录后回本页)')

    def test_mobile_page_hides_entry_when_logged_in(self):
        r = self.client.get('/m/shipping-today')
        html = r.get_data(as_text=True)
        self.assertNotIn('m-op-hint', html, '已登录不该再显示「选我」条')

    def test_login_page_carries_next(self):
        self._clear_session()
        r = self.client.get('/login?next=/m/shipping-today')
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('name="next"', html, '登录表单必须带 next')
        self.assertIn('/m/shipping-today', html)

    def test_login_post_redirects_back_to_next(self):
        self._clear_session()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('回跳测试', '文员', is_active=1)['id']
        r = self.client.post('/login', data={'staff_id': sid,
                                             'next': '/m/shipping-today'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers.get('Location', '').startswith('/m/shipping-today'),
                        '应回到原页面,实际 %r' % r.headers.get('Location'))

    def test_open_redirect_is_blocked(self):
        """next 指向站外 → 一律回首页。"""
        self._clear_session()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('外跳测试', '文员', is_active=1)['id']
        r = self.client.post('/login', data={'staff_id': sid,
                                             'next': 'http://evil.example.com/x'})
        self.assertEqual(r.status_code, 302)
        loc = r.headers.get('Location', '')
        self.assertNotIn('evil.example.com', loc, '不能跳到站外')


# ══════════════════════════════════════════════════════════════════
# ② 迁移健壮性(老库 / 换机恢复)
# ══════════════════════════════════════════════════════════════════

class MigrationRobustnessTests(unittest.TestCase):
    """旧版事件表 + **缺业务表**的库 → init_db 不能炸,且必须补上 record_source。"""

    def test_old_event_table_without_source_tables(self):
        tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        tmp.close()
        orig = _db.DB_PATH
        try:
            # 造一个「旧版 ocr_match_event(无 record_source、带 FK)」的库,
            # **故意不建** shipping_images / inbound_images 等业务表
            # → 模拟「换机恢复旧备份」这个场景。
            conn = sqlite3.connect(tmp.name)
            conn.execute('''
                CREATE TABLE ocr_match_event (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_id         INTEGER NOT NULL,
                    order_id          INTEGER NOT NULL,
                    image_id          INTEGER,
                    event_type        TEXT NOT NULL,
                    ocr_text          TEXT,
                    prompt_payload    TEXT,
                    ai_match_status   TEXT,
                    ai_match_reason   TEXT,
                    ai_raw_response   TEXT,
                    ai_engine         TEXT,
                    prompt_version    TEXT,
                    human_status      TEXT,
                    human_reason      TEXT,
                    human_verified_by INTEGER,
                    created_at        TEXT NOT NULL
                        DEFAULT (datetime('now','localtime')),
                    FOREIGN KEY (record_id) REFERENCES shipping_records(id)
                )
            ''')
            conn.execute(
                "INSERT INTO ocr_match_event (record_id, order_id, event_type) "
                "VALUES (1, 1, 'record_ocr')")
            conn.commit()
            conn.close()

            _db.DB_PATH = tmp.name
            from models import init_db
            init_db()      # 不得抛异常(改动前这里会 no such table → 被吞掉)

            conn = sqlite3.connect(tmp.name)
            cols = {r[1] for r in conn.execute('PRAGMA table_info(ocr_match_event)')}
            fks = {(r[3], r[2]) for r in conn.execute('PRAGMA foreign_key_list(ocr_match_event)')}
            rows = conn.execute('SELECT COUNT(*) FROM ocr_match_event').fetchone()[0]
            conn.close()

            self.assertIn('record_source', cols, '必须补上 record_source 列')
            self.assertNotIn(('record_id', 'shipping_records'), fks, '旧 FK 必须去掉')
            self.assertEqual(rows, 1, '历史事件不能丢')
        finally:
            _db.DB_PATH = orig
            for ext in ('', '-wal', '-shm'):
                p = tmp.name + ext
                if os.path.exists(p):
                    try:
                        os.unlink(p)
                    except OSError:
                        pass


if __name__ == '__main__':
    unittest.main()
