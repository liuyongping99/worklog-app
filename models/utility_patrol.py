"""水电巡查记录:水表/电表抄表度数与巡查故障台账(2026-12-03 新增)。

要素:
    date             巡查日期
    location         巡查部位/表位(成品仓 / 车间 / 办公楼…)
    water_reading    水表度数(REAL,可空 = 本次没抄)
    electric_reading 电表度数(REAL,可空 = 本次没抄)
    fault_info       故障信息(漏水 / 跳闸 / 表具异常…,可空)
    status           状态:normal=正常 / fault=有故障
    remark           备注

status 由后端按「故障信息是否为空」自动推导(有故障信息=fault,没有=normal),
不用用户手选 —— 避免出现「写了故障却标成正常」这种自相矛盾的记录。
用户也可以手动改状态,手动改过之后以用户为准(见 update 的 status 参数)。

度数为 REAL 且允许 NULL:抄表读数常有小数,「没抄」与「抄了 0」必须能区分,
因此不做 0 填充、不做隐式回退(校验在 blueprints/basic_records.py)。

表结构见 models/_init.py 的 utility_patrols / utility_patrol_images。
"""
import os
from datetime import datetime
from typing import Optional

from . import _paths
from ._db import get_db
from ._files import _safe_remove_file

# 上传根目录（与 blueprints/_helpers.get_upload_dir() 的 BASE_DIR/upload 同一处）
# 模块级常量：测试可把它指向临时目录，避免测试文件落到生产 upload/ 目录
UPLOAD_ROOT = _paths.UPLOAD_ROOT  # 上传根目录单一权威定义（models/_paths.py，2026-12-13 收敛）


class UtilityPatrol:
    """水电巡查记录模型。"""

    STATUS_NORMAL = 'normal'
    STATUS_FAULT = 'fault'

    STATUS_LABEL = {
        STATUS_NORMAL: '正常',
        STATUS_FAULT: '有故障',
    }

    @staticmethod
    def derive_status(fault_info: str) -> str:
        """按故障信息推导状态:填了故障 → fault,没填 → normal。"""
        return UtilityPatrol.STATUS_FAULT if (fault_info or '').strip() else UtilityPatrol.STATUS_NORMAL

    @staticmethod
    def create(date: str, location: str = '',
               water_reading: Optional[float] = None,
               electric_reading: Optional[float] = None,
               fault_info: str = '', remark: str = '',
               status: str = '', user_id: Optional[int] = None) -> int:
        """新建一条水电巡查记录,返回记录 id。"""
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        st = status if status in (UtilityPatrol.STATUS_NORMAL, UtilityPatrol.STATUS_FAULT) \
            else UtilityPatrol.derive_status(fault_info)
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO utility_patrols '
            '(date, location, water_reading, electric_reading, fault_info, status, '
            'remark, user_id, created_at, updated_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (date, location or '', water_reading, electric_reading,
             fault_info or '', st, remark or '', user_id, now, now))
        record_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return int(record_id) if record_id is not None else 0

    @staticmethod
    def get_all():
        """全部记录,按日期倒序(同日期按 id 倒序)。"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM utility_patrols ORDER BY date DESC, id DESC')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_by_id(record_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM utility_patrols WHERE id = ?', (record_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def update(record_id: int, date: str, location: str = '',
               water_reading: Optional[float] = None,
               electric_reading: Optional[float] = None,
               fault_info: str = '', remark: str = '',
               status: str = '') -> bool:
        """修改一条记录,返回是否真的改动了(记录不存在时为 False)。

        status 传空 → 按故障信息重新推导;传了合法值 → 以用户为准。
        """
        st = status if status in (UtilityPatrol.STATUS_NORMAL, UtilityPatrol.STATUS_FAULT) \
            else UtilityPatrol.derive_status(fault_info)
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE utility_patrols SET date = ?, location = ?, water_reading = ?, '
            'electric_reading = ?, fault_info = ?, status = ?, remark = ?, '
            'updated_at = ? WHERE id = ?',
            (date, location or '', water_reading, electric_reading,
             fault_info or '', st, remark or '',
             datetime.now().strftime('%Y-%m-%d %H:%M:%S'), record_id))
        changed = conn.total_changes > 0
        conn.commit()
        conn.close()
        return changed

    @staticmethod
    def delete(record_id: int) -> bool:
        """删除一条记录 —— 级联删除其图片（DB 行 + 物理文件）。"""
        UtilityPatrolImage.delete_by_record(record_id)
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM utility_patrols WHERE id = ?', (record_id,))
        changed = conn.total_changes > 0
        conn.commit()
        conn.close()
        return changed

    @staticmethod
    def stats(records=None) -> dict:
        """汇总:总条数 / 有故障数 / 正常数。"""
        records = records if records is not None else UtilityPatrol.get_all()
        fault_n = sum(1 for r in records if r.get('status') == UtilityPatrol.STATUS_FAULT)
        normal_n = sum(1 for r in records if r.get('status') == UtilityPatrol.STATUS_NORMAL)
        return {'total': len(records), 'fault': fault_n, 'normal': normal_n}


class UtilityPatrolImage:
    """水电巡查记录图片(表盘照片 / 故障现场照片)。

    存相对路径(month_dir + file_name)而非绝对盘符路径 —— 规避踩坑点
    (`*_images.file_path` 存绝对路径,换盘符必须跑迁移脚本改写全库)。

    物理文件落在 <BASE_DIR>/upload/<YYYY-MM>/<file_name>,URL 为
    /upload/<month_dir>/<file_name>(由 blueprints/upload.py 提供服务)。
    """

    @staticmethod
    def create(record_pk: int, file_name: str, month_dir: str = '', original_name: str = '') -> int:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO utility_patrol_images (record_pk, file_name, month_dir, original_name, created_at) '
            'VALUES (?, ?, ?, ?, ?)',
            (record_pk, file_name, month_dir, original_name,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        image_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return int(image_id) if image_id is not None else 0

    @staticmethod
    def get_by_record(record_pk: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM utility_patrol_images WHERE record_pk = ? ORDER BY id ASC', (record_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_by_id(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM utility_patrol_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def get_all():
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM utility_patrol_images ORDER BY id ASC')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def build_url(img: dict) -> str:
        """DB 行 → 可访问的 URL(/upload/<YYYY-MM>/<file_name>)。"""
        month = (img.get('month_dir') or '').strip().strip('/')
        name = (img.get('file_name') or '').strip().strip('/')
        return '/upload/%s/%s' % (month, name) if month else '/upload/%s' % name

    @staticmethod
    def abs_path(img: dict) -> str:
        """DB 行 → 物理文件绝对路径。"""
        month = (img.get('month_dir') or '').strip().strip('/')
        name = (img.get('file_name') or '').strip().strip('/')
        return os.path.join(UPLOAD_ROOT, month, name)

    @staticmethod
    def delete(image_id: int) -> bool:
        """删除一张图片:DB 行 + 物理文件(文件进回收站,可恢复)。"""
        img = UtilityPatrolImage.get_by_id(image_id)
        if not img:
            return False
        _safe_remove_file(UtilityPatrolImage.abs_path(img), UPLOAD_ROOT)
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM utility_patrol_images WHERE id = ?', (image_id,))
        conn.commit()
        conn.close()
        return True

    @staticmethod
    def delete_by_record(record_pk: int) -> int:
        """级联删除某条巡查记录的全部图片,返回删除数量。"""
        images = UtilityPatrolImage.get_by_record(record_pk)
        for img in images:
            _safe_remove_file(UtilityPatrolImage.abs_path(img), UPLOAD_ROOT)
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM utility_patrol_images WHERE record_pk = ?', (record_pk,))
        conn.commit()
        conn.close()
        return len(images)

    @staticmethod
    def remove_file(filepath: str) -> bool:
        """删除一个已落盘但尚未入库的上传文件(上传中途失败时的回滚)。"""
        return _safe_remove_file(filepath, UPLOAD_ROOT)
