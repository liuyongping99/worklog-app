"""水电巡查记录回归测试（2026-12-03 新增功能）。

覆盖：
1. 状态推导 —— 有故障信息 = fault，无 = normal，用户手选优先；汇总统计
2. 增删改查 + 度数 REAL/NULL（留空绝不能被写成 0）
3. 页面 / 快速录入菜单可达
4. 度数严格校验：非数字、负数、无穷 → 拒绝保存，不隐式回退
5. 多图上传 / 删除 / 删记录级联清图（上传目录隔离到 tests/.tmp_up_img_upload/）
"""
import io
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

# 测试专用上传根（不在生产 upload/ 下，跑完逐个删）
TMP_ROOT = os.path.join(PROJECT_ROOT, 'tests', '.tmp_up_img_upload')
TMP_UPLOAD = os.path.join(TMP_ROOT, 'upload')
TMP_EBAK = os.path.join(TMP_ROOT, 'ebak')

from app import create_app
import blueprints._helpers as helpers
import blueprints.upload as upload_bp
import models.utility_patrol as up_model
from models import UtilityPatrol, UtilityPatrolImage
from models.tasks_flow import StaffDB
from models._db import get_db

from tests import fake_png_bytes as _MINIMAL_PNG


def _png_part(name='test.png'):
    return (io.BytesIO(_MINIMAL_PNG()), name)


def _table_cleanup(db):
    db.execute("DELETE FROM utility_patrol_images")
    db.execute("DELETE FROM utility_patrols")
    db.commit()


class UtilityPatrolModelTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()
        db = get_db()
        _table_cleanup(db)
        db.close()
        op = StaffDB.create(name='up-tester', role='文员', is_active=1)
        self.op_id = op['id']
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.op_id

    def tearDown(self):
        db = get_db()
        _table_cleanup(db)
        db.execute('DELETE FROM staff WHERE id = ?', (self.op_id,))
        db.commit()
        db.close()

    # ── 状态推导 / 汇总 ──────────────────────────────────────
    def test_status_derived_from_fault_info(self):
        self.assertEqual(UtilityPatrol.derive_status('3号水表渗漏'), UtilityPatrol.STATUS_FAULT)
        self.assertEqual(UtilityPatrol.derive_status(''), UtilityPatrol.STATUS_NORMAL)
        self.assertEqual(UtilityPatrol.derive_status('   '), UtilityPatrol.STATUS_NORMAL)

    def test_stats(self):
        UtilityPatrol.create('2026-12-01', '成品仓', fault_info='电箱跳闸')
        UtilityPatrol.create('2026-12-02', '车间')
        st = UtilityPatrol.stats()
        self.assertEqual(st['total'], 2)
        self.assertEqual(st['fault'], 1)
        self.assertEqual(st['normal'], 1)

    def test_update_manual_status_wins(self):
        rid = UtilityPatrol.create('2026-12-01', '成品仓', fault_info='电箱跳闸')
        self.assertEqual(UtilityPatrol.get_by_id(rid)['status'], UtilityPatrol.STATUS_FAULT)
        UtilityPatrol.update(rid, date='2026-12-01', location='成品仓',
                             fault_info='电箱跳闸', status='normal')
        self.assertEqual(UtilityPatrol.get_by_id(rid)['status'], UtilityPatrol.STATUS_NORMAL)
        UtilityPatrol.update(rid, date='2026-12-01', fault_info='仍有故障', status='')
        self.assertEqual(UtilityPatrol.get_by_id(rid)['status'], UtilityPatrol.STATUS_FAULT)

    # ── CRUD + 度数口径 ──────────────────────────────────────
    def test_crud_and_reading_values(self):
        rid = UtilityPatrol.create(
            '2026-12-03', '成品仓', water_reading=1234.5, electric_reading=88001.25,
            fault_info='水管接头渗水', remark='月度抄表', user_id=self.op_id)
        rec = UtilityPatrol.get_by_id(rid)
        self.assertEqual(rec['date'], '2026-12-03')
        self.assertEqual(rec['location'], '成品仓')
        self.assertAlmostEqual(rec['water_reading'], 1234.5)
        self.assertAlmostEqual(rec['electric_reading'], 88001.25)
        self.assertEqual(rec['fault_info'], '水管接头渗水')
        self.assertEqual(rec['remark'], '月度抄表')
        self.assertEqual(rec['status'], UtilityPatrol.STATUS_FAULT)
        self.assertEqual(rec['user_id'], self.op_id)

        self.assertTrue(UtilityPatrol.update(rid, date='2026-12-04', water_reading=0.0))
        rec = UtilityPatrol.get_by_id(rid)
        self.assertEqual(rec['date'], '2026-12-04')
        self.assertAlmostEqual(rec['water_reading'], 0.0)   # 「抄了 0」= 0.0
        self.assertTrue(UtilityPatrol.delete(rid))
        self.assertIsNone(UtilityPatrol.get_by_id(rid))

    def test_null_reading_is_not_zero(self):
        """没抄 = NULL，绝不能被隐式填成 0。"""
        rid = UtilityPatrol.create('2026-12-03', '车间')
        rec = UtilityPatrol.get_by_id(rid)
        self.assertIsNone(rec['water_reading'])
        self.assertIsNone(rec['electric_reading'])

    def test_get_all_sorted_by_date_desc(self):
        UtilityPatrol.create('2026-12-01', 'a')
        UtilityPatrol.create('2026-12-03', 'b')
        UtilityPatrol.create('2026-12-02', 'c')
        dates = [r['date'] for r in UtilityPatrol.get_all()]
        self.assertEqual(dates, ['2026-12-03', '2026-12-02', '2026-12-01'])

    # ── 路由 ────────────────────────────────────────────────
    def test_page_and_nav(self):
        r = self.client.get('/utility-patrols')
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn('水电巡查台账', body)
        self.assertIn('up-img-add', body)
        self.assertIn('/api/v1/utility-patrols/', body)

        home = self.client.get('/')
        self.assertEqual(home.status_code, 200)
        self.assertIn('/utility-patrols', home.get_data(as_text=True))

    def test_page_renders_readings_and_null_as_dash(self):
        """度数格式化：1234.5 不带多余零、0 显示 0、没抄显示 —；表头 8 列 + 图片子行 colspan=8。"""
        UtilityPatrol.create('2026-12-03', '成品仓', water_reading=1234.5, electric_reading=0.0)
        UtilityPatrol.create('2026-12-02', '车间')   # 两个度数都没抄
        html = self.client.get('/utility-patrols').get_data(as_text=True)
        self.assertIn('1234.5', html)
        self.assertIn('<span class="reading-empty">—</span>', html)
        self.assertIn('colspan="8"', html)
        head = html.split('id="upTable"', 1)[1].split('</thead>', 1)[0]
        # '<thead' 也以 '<th' 开头，且「故障信息」列没有 style；按两种写法分别数
        self.assertEqual(head.count('<th>') + head.count('<th style='), 8)

    def test_add_edit_delete_routes(self):
        r = self.client.post('/utility-patrols/add', data={
            'date': '2026-12-03', 'location': '成品仓',
            'water_reading': '1234.5', 'electric_reading': '88001.25',
            'fault_info': '电箱跳闸', 'remark': '',
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        recs = UtilityPatrol.get_all()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]['status'], UtilityPatrol.STATUS_FAULT)
        self.assertAlmostEqual(recs[0]['water_reading'], 1234.5)
        rid = recs[0]['id']

        self.client.post('/utility-patrols/edit/%d' % rid, data={
            'date': '2026-12-03', 'location': '成品仓A区',
            'water_reading': '1240', 'electric_reading': '',
            'fault_info': '', 'remark': '已修复', 'status': '',
        }, follow_redirects=True)
        rec = UtilityPatrol.get_by_id(rid)
        self.assertEqual(rec['location'], '成品仓A区')
        self.assertAlmostEqual(rec['water_reading'], 1240.0)
        self.assertIsNone(rec['electric_reading'])
        self.assertEqual(rec['status'], UtilityPatrol.STATUS_NORMAL)

        self.client.post('/utility-patrols/delete/%d' % rid, follow_redirects=True)
        self.assertEqual(len(UtilityPatrol.get_all()), 0)

    def test_add_rejects_bad_readings(self):
        """非数字 / 负数 / 无穷 → 整条拒绝，不落库、不隐式回退成 0。"""
        bad_cases = [
            {'water_reading': 'abc'},
            {'electric_reading': '-1'},
            {'water_reading': 'inf'},
            {'electric_reading': '12.3.4'},
        ]
        for extra in bad_cases:
            data = {'date': '2026-12-03', 'location': '车间',
                    'water_reading': '', 'electric_reading': '', 'fault_info': ''}
            data.update(extra)
            self.client.post('/utility-patrols/add', data=data, follow_redirects=True)
        self.assertEqual(len(UtilityPatrol.get_all()), 0)

    def test_add_requires_date(self):
        self.client.post('/utility-patrols/add', data={
            'date': '', 'water_reading': '10', 'electric_reading': '20',
        }, follow_redirects=True)
        self.assertEqual(len(UtilityPatrol.get_all()), 0)

    def test_edit_rejects_bad_reading_and_keeps_original(self):
        rid = UtilityPatrol.create('2026-12-03', '车间', water_reading=100.0)
        self.client.post('/utility-patrols/edit/%d' % rid, data={
            'date': '2026-12-03', 'water_reading': 'oops', 'electric_reading': '',
            'fault_info': '', 'status': '',
        }, follow_redirects=True)
        self.assertAlmostEqual(UtilityPatrol.get_by_id(rid)['water_reading'], 100.0)


class UtilityPatrolImagesTest(unittest.TestCase):
    """图片端点：上传目录全部指向 tests/.tmp_up_img_upload/，生产 upload/ 零触碰。"""

    def setUp(self):
        os.makedirs(TMP_UPLOAD, exist_ok=True)
        self._orig = {
            'helpers_base': helpers.BASE_DIR,
            'ebak': helpers.EBAK_UPLOAD_ROOT,
            'model_root': up_model.UPLOAD_ROOT,
            'upload_bp_root': upload_bp.UPLOAD_ROOT,
        }
        helpers.BASE_DIR = TMP_ROOT
        helpers.EBAK_UPLOAD_ROOT = TMP_EBAK
        up_model.UPLOAD_ROOT = TMP_UPLOAD
        upload_bp.UPLOAD_ROOT = TMP_UPLOAD

        self.app = create_app()
        self.client = self.app.test_client()
        self.op = StaffDB.create(name='up-img-tester', role='文员', is_active=1)
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.op['id']
        self.rid = UtilityPatrol.create(
            '2026-12-03', '成品仓', water_reading=12.5, fault_info='水表渗漏')
        self.upload_dir, self.month = helpers.get_upload_dir()

    def tearDown(self):
        UtilityPatrol.delete(self.rid)
        db = get_db()
        _table_cleanup(db)
        db.execute('DELETE FROM staff WHERE id = ?', (self.op['id'],))
        db.commit()
        db.close()
        helpers.BASE_DIR = self._orig['helpers_base']
        helpers.EBAK_UPLOAD_ROOT = self._orig['ebak']
        up_model.UPLOAD_ROOT = self._orig['model_root']
        upload_bp.UPLOAD_ROOT = self._orig['upload_bp_root']
        self._purge_tmp_tree()

    @staticmethod
    def _purge_tmp_tree():
        """清理测试产物（逐文件删，不递归删目录树）。"""
        for dirpath, _, filenames in os.walk(TMP_ROOT, topdown=False):
            for name in filenames:
                try:
                    os.remove(os.path.join(dirpath, name))
                except OSError:
                    pass
            try:
                os.rmdir(dirpath)
            except OSError:
                pass

    def _upload(self, files, record_id=None):
        rid = self.rid if record_id is None else record_id
        return self.client.post(
            f'/api/v1/utility-patrols/{rid}/images',
            data={'image': files},
            content_type='multipart/form-data',
        )

    def test_upload_requires_login(self):
        with self.client.session_transaction() as sess:
            sess.pop('operator_id', None)
        r = self._upload([_png_part()])
        self.assertEqual(r.status_code, 401, r.get_data(as_text=True))

    def test_upload_to_nonexistent_record_returns_404(self):
        r = self._upload([_png_part()], record_id=999999)
        self.assertEqual(r.status_code, 404, r.get_data(as_text=True))

    def test_upload_multiple_images(self):
        r = self._upload([_png_part('water.png'), _png_part('electric.png')])
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        data = r.get_json()
        self.assertEqual(data['count'], 2)
        rows = UtilityPatrolImage.get_by_record(self.rid)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row['month_dir'], self.month)
            self.assertFalse(os.path.isabs(row['file_name']))
            full = os.path.join(up_model.UPLOAD_ROOT, row['month_dir'], row['file_name'])
            self.assertTrue(os.path.exists(full), '上传后文件应存在: %s' % full)

    def test_upload_rejects_fake_image_and_rolls_back(self):
        before = set(os.listdir(self.upload_dir))
        r = self._upload([(io.BytesIO(b'not an image at all'), 'fake.png')])
        self.assertEqual(r.status_code, 400, r.get_data(as_text=True))
        self.assertEqual(len(UtilityPatrolImage.get_by_record(self.rid)), 0)
        self.assertEqual(before, set(os.listdir(self.upload_dir)), '半成品文件应被清理')

    def test_page_renders_image_urls(self):
        r = self._upload([_png_part('meter.png')])
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        url = r.get_json()['images'][0]['url']
        page = self.client.get('/utility-patrols')
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn(url, html)
        self.assertIn('up-img-add', html)
        self.assertIn('upOpenUpload', html)
        self.assertIn('upPasteZone', html)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_delete_image_removes_row_and_file(self):
        r = self._upload([_png_part('a.png'), _png_part('b.png')])
        imgs = r.get_json()['images']
        victim = UtilityPatrolImage.get_by_id(imgs[0]['id'])
        full = os.path.join(up_model.UPLOAD_ROOT, victim['month_dir'], victim['file_name'])
        self.assertTrue(os.path.exists(full))
        d = self.client.delete('/api/v1/utility-patrols/images/%d' % imgs[0]['id'])
        self.assertEqual(d.status_code, 200, d.get_data(as_text=True))
        self.assertIsNone(UtilityPatrolImage.get_by_id(imgs[0]['id']))
        self.assertFalse(os.path.exists(full))
        self.assertEqual(len(UtilityPatrolImage.get_by_record(self.rid)), 1)

    def test_delete_record_cascades_images(self):
        r = self._upload([_png_part('c.png')])
        self.assertEqual(r.status_code, 201)
        imgs = UtilityPatrolImage.get_by_record(self.rid)
        self.assertEqual(len(imgs), 1)
        full = os.path.join(up_model.UPLOAD_ROOT, imgs[0]['month_dir'], imgs[0]['file_name'])
        self.client.post('/utility-patrols/delete/%d' % self.rid, follow_redirects=True)
        self.assertIsNone(UtilityPatrol.get_by_id(self.rid))
        self.assertEqual(len(UtilityPatrolImage.get_by_record(self.rid)), 0)
        self.assertFalse(os.path.exists(full))


if __name__ == '__main__':
    unittest.main()
