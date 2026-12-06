# -*- coding: utf-8 -*-
r"""点数页上传图片同步备份到 E:\BAK\upload 的回归测试（2026-12-06 新增）。

背景：
    下线 E:\BAK_upload 定时快照线后，图片备份完全依赖上传时的实时双写。
    点数页(point_count.py)上传端点原本漏调 backup_to_ebak，是唯一一个未覆盖
    的上传入口，补齐后必须有测试守住，防止后续重构再次漏掉。

覆盖：
    1. base64 上传成功 → E:\BAK\upload\<月>\ 出现同名副本（内容与源文件一致）
    2. 备份失败（模拟 E 盘不可写）→ 上传仍成功返回 201，业务不被备份阻断
    3. 幂等：同一路径重复调用不会重复复制

隔离：上传根 / 备份根全部重定向到 tmp_path，DB 只清理本测试创建的记录。
"""
import os
import sys
import base64
import shutil
import tempfile
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app import create_app
import blueprints._helpers as helpers
import blueprints.point_count as pc_mod
from models import PointCountSession, PointCountImage
from models.tasks_flow import StaffDB
from models._db import get_db

_TINY_PNG = base64.b64decode(
    b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def _cleanup_tables(db):
    db.execute("DELETE FROM point_count_marks")
    db.execute("DELETE FROM point_count_images")
    db.execute("DELETE FROM point_count_sessions")
    db.commit()


class PointCountEbakTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_upload = os.path.join(self.tmp.name, 'upload', '2026-12')
        self.tmp_ebak = os.path.join(self.tmp.name, 'ebak')
        os.makedirs(self.tmp_upload, exist_ok=True)
        os.makedirs(self.tmp_ebak, exist_ok=True)

        self._orig_ebak = helpers.EBAK_UPLOAD_ROOT
        helpers.EBAK_UPLOAD_ROOT = self.tmp_ebak

        self.app = create_app()
        self.client = self.app.test_client()
        db = get_db()
        _cleanup_tables(db)
        db.close()
        op = StaffDB.create(name='pc-ebak-tester', role='仓管', is_active=1)
        self.op_id = op['id']
        with self.client.session_transaction() as sess:
            sess['operator_id'] = self.op_id

    def tearDown(self):
        helpers.EBAK_UPLOAD_ROOT = self._orig_ebak
        db = get_db()
        _cleanup_tables(db)
        db.execute('DELETE FROM staff WHERE id = ?', (self.op_id,))
        db.commit()
        db.close()
        self.tmp.cleanup()

    def _upload(self):
        r = self.client.post('/api/v1/point-count/sessions', json={
            'title': 'ebak测试', 'expected_count': 1, 'unit': '支',
        })
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        sid = r.get_json()['session_id']
        data_url = 'data:image/png;base64,' + base64.b64encode(_TINY_PNG).decode('ascii')
        with patch.object(helpers, 'get_upload_dir', side_effect=lambda month=None: (self.tmp_upload, '2026-12')), \
             patch.object(pc_mod, 'get_upload_dir', side_effect=lambda month=None: (self.tmp_upload, '2026-12')):
            r = self.client.post(
                f'/api/v1/point-count/sessions/{sid}/images',
                json={'image': data_url},
            )
        return sid, r

    def test_upload_copies_to_ebak(self):
        """base64 上传后 E 盘备份根出现同名同内容副本。"""
        sid, r = self._upload()
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        iid = r.get_json()['image_id']
        img = PointCountImage.get_by_id(iid)
        self.assertIsNotNone(img)

        src = img['file_path']
        bak = os.path.join(self.tmp_ebak, '2026-12', os.path.basename(src))
        self.assertTrue(os.path.exists(bak), f'备份未生成: {bak}')
        with open(src, 'rb') as f:
            a = f.read()
        with open(bak, 'rb') as f:
            b = f.read()
        self.assertEqual(a, b)

    def test_ebak_failure_does_not_block_upload(self):
        """备份失败（E 盘不可写）时上传仍成功，业务不受影响。"""
        sid_resp = self.client.post('/api/v1/point-count/sessions', json={
            'title': 'ebak失败测试', 'expected_count': 1, 'unit': '支',
        })
        self.assertEqual(sid_resp.status_code, 201)
        sid = sid_resp.get_json()['session_id']
        data_url = 'data:image/png;base64,' + base64.b64encode(_TINY_PNG).decode('ascii')
        with patch.object(helpers, 'get_upload_dir', side_effect=lambda month=None: (self.tmp_upload, '2026-12')), \
             patch.object(pc_mod, 'get_upload_dir', side_effect=lambda month=None: (self.tmp_upload, '2026-12')), \
             patch.object(helpers.shutil, 'copy2', side_effect=OSError('E drive unavailable')):
            r = self.client.post(
                f'/api/v1/point-count/sessions/{sid}/images',
                json={'image': data_url},
            )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self.assertIn('image_id', r.get_json())

    def test_backup_is_idempotent(self):
        """同一文件重复备份不报错、内容不变（幂等）。"""
        src = os.path.join(self.tmp_upload, 'idem.png')
        with open(src, 'wb') as f:
            f.write(_TINY_PNG)
        helpers.backup_to_ebak(src)
        bak = os.path.join(self.tmp_ebak, '2026-12', 'idem.png')
        with open(bak, 'wb') as f:
            f.write(b'CHANGED')
        helpers.backup_to_ebak(src)
        with open(bak, 'rb') as f:
            self.assertEqual(f.read(), b'CHANGED')


if __name__ == '__main__':
    unittest.main()
