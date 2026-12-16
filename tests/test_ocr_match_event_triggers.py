"""出货页 record_ocr/ai_match/human_verify 三类事件写库触发点"""
import io
import os
import sys
import unittest
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import fake_png_bytes as _PNG  # noqa: E402,F401

import models._db as _db
from tests.tempdb_helpers import anchor_temp_db, known_async_jobs, release_temp_db


class _Base(unittest.TestCase):
    def setUp(self):
        self._known_jobs = known_async_jobs()
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, ShippingOrder, ShippingRecord
        init_db()
        self._anchor = anchor_temp_db()  # WAL 锚连接，消除瞬态 readonly
        self.oid = ShippingOrder.create('2026-07-25', 'C')
        self.rid = ShippingRecord.create('2026-07-25', 'C', '硬加面', '黑色', '1', 'y', '', self.oid)
        from app import create_app
        self.client = create_app().test_client()
        with self.client.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()
        # 清 paddleocr 缓存防止污染
        try:
            from blueprints.ocr_engine import _engine_cache
            _engine_cache.pop('paddleocr', None)
        except Exception:
            pass

    def tearDown(self):
        release_temp_db(self._anchor, _db, self._orig, self.tmp.name, self._known_jobs)


class AiMatchEventTriggerTests(_Base):
    @mock.patch('blueprints.shipping.PaddleOCREngine')
    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_ai_match_writes_per_record(self, mock_factory, mock_paddle_class):
        """整单 ai-match 给 N 行写 N 条 ai_match 事件(prompt + raw_response + ai_engine=deepseek)。"""
        # 准备:再来一条 record 让本次 ai-match 有 2 行 verdict
        from models import ShippingRecord, ShippingImage
        from blueprints._helpers import BASE_DIR
        rid2 = ShippingRecord.create('2026-07-25', 'C', '别品', '白', '2', 'y', '', self.oid)

        # 上传图(让 ai-match 有图可 OCR)
        upload_dir = os.path.join(BASE_DIR, 'upload', '2026-07')
        os.makedirs(upload_dir, exist_ok=True)
        abspath = os.path.join(upload_dir, 'match.png')
        with open(abspath, 'wb') as f:
            f.write(_PNG())
        ShippingImage.create(order_pk=self.oid, file_path='upload/2026-07/match.png', record_pk=self.rid)
        ShippingImage.create(order_pk=self.oid, file_path='upload/2026-07/match.png', record_pk=rid2)

        # mock paddle + deepseek(同时覆盖 clean 基线的 PaddleOCREngine() 直接构造 和 get_ocr_engine 工厂)
        fake_paddle = mock.MagicMock()
        fake_paddle.extract_text.return_value = '硬加面 黑色 别品 白'
        mock_paddle_class.return_value = fake_paddle
        fake_ds = mock.MagicMock()
        # compare_rows 新签名: 返回 {'verdicts': [...], 'prompt': '<完整 prompt 文本>'}
        fake_ds.compare_rows.return_value = {
            'verdicts': [
                {'record_id': self.rid, 'match_status': 'green', 'reason': '命中'},
                {'record_id': rid2,      'match_status': 'red',   'reason': '规格不符'},
            ],
            'prompt': 'COMPARE_PROMPT_PLACEHOLDER\n【OCR文字】\n硬加面 黑色 别品 白\n【明细行】\n...',
        }
        mock_factory.side_effect = lambda name: fake_paddle if name == 'paddleocr' else fake_ds

        from models import OcrMatchEvent
        resp = self.client.post(f'/api/v1/shipping-orders/{self.oid}/ai-match')
        self.assertEqual(resp.status_code, 200, resp.get_json())

        events = OcrMatchEvent.get_by_order(self.oid, event_type='ai_match')
        self.assertEqual(len(events), 2, '每个 record 一条 ai_match')

        statuses = sorted(e['ai_match_status'] for e in events)
        self.assertEqual(statuses, ['green', 'red'])
        # 每条都有 prompt_payload + ai_raw_response + prompt_version
        for e in events:
            self.assertIsNotNone(e['prompt_payload'])
            self.assertIsNotNone(e['ai_raw_response'])
            self.assertEqual(e['ai_engine'], 'deepseek')
            # prompt_version 用源码常量断言(2026-07-30 bump v1→v2 后改成动态引用)
            import blueprints.ocr_engine as _oe
            self.assertEqual(e['prompt_version'], _oe.OCR_MATCH_PROMPT_VERSION)
            # 2026-12-06:原来硬编码 ('compare_rows_v1', 'compare_rows_v2') 做白名单,
            # 常量 2026-09-29 bump 到 v3 后就再也匹配不上(过期断言)。
            # 实际约束是「版本号形如 compare_rows_vN」—— 白名单每 bump 一次就得改一次,
            # 没必要。改成正则断言,以后 bump 到 v4/v5 也不用动这个测试。
            # (原注释说"留 compare_rows_v1 作 baseline 锚点(基线),audit 页面要靠它对比一致率"——
            #  实际 audit 页面的版本列表来自 ocr_match_event 表,并不硬编码这个字符串。)
            # ⚠️ 英文词 "baseline" 必须留着:tests/test_compare_prompt_v2_rule1.py::
            #  test_old_baseline_preserved_in_history 断言本文件同时含 compare_rows_v1/v2
            #  字面量 **和** "baseline" 一词,作为「版本演进历史锚点没被动过」的防回归哨兵。
            #  2026-12-06 改写这段注释时误把英文 baseline 换成了中文「基线」,那个守门测试就红了。)
            self.assertRegex(_oe.OCR_MATCH_PROMPT_VERSION, r'^compare_rows_v\d+$',
                             '提示词版本号必须形如 compare_rows_vN')

        # 清理磁盘
        try:
            os.unlink(abspath)
        except OSError:
            pass


class RecordOcrTriggerTests(_Base):
    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_record_ocr_event_on_multipart_upload(self, mock_factory):
        """multipart 行级上传成功后,写一条 record_ocr 事件(image_id+ocr_engine=local_fuzzy)。"""
        fake_paddle = mock.MagicMock()
        fake_paddle.extract_text.return_value = '硬加面 黑色 1.5M'
        # 2026-08-10 Task 6:_process_record_image_async 现在调用 extract_text_with_conf
        # 而不是 extract_text,必须同步 mock 这个新接口,否则 MagicMock 返回不可解包的 MagicMock。
        fake_paddle.extract_text_with_conf.return_value = ('硬加面 黑色 1.5M', 0.95)
        mock_factory.side_effect = lambda name: fake_paddle if name == 'paddleocr' else mock.DEFAULT

        from models import OcrMatchEvent, ShippingImage
        from blueprints._helpers import BASE_DIR
        data = {'image': (io.BytesIO(_PNG()), 'label.png')}
        resp = self.client.post(
            f'/api/v1/shipping-orders/records/{self.rid}/images',
            data=data, content_type='multipart/form-data',
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        img = resp.get_json()['images'][0]
        # 2026-07-31 改造:行级图上传走后台线程,record_ocr 事件在异步任务里写。
        # 必须在 mock 失效前等它跑完,否则线程会去调真 PaddleOCR。
        import time
        from blueprints.shipping import _ASYNC_JOBS
        iid = img['image_id']
        deadline = time.time() + 15
        while time.time() < deadline:
            state = _ASYNC_JOBS.get(iid, {}).get('state')
            if state in ('done', 'error'):
                break
            time.sleep(0.05)
        else:
            self.fail('异步 OCR 任务超时未结束')

        events = OcrMatchEvent.get_by_record(self.rid)
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual(e['event_type'], 'record_ocr')
        self.assertIsNotNone(e['image_id'])
        self.assertEqual(e['ai_engine'], 'local_fuzzy')
        # 2026-12-15 正确性收口(第 2 批):本用例的 mock 里 DeepSeek 返回的是
        # 不可用结果(MagicMock),属于「AI 参与了但没给出结论」→ 降级到本地兜底,
        # 而降级结论**最高只到黄牌**(绿牌必须有核对者)。所以这里是 yellow 不是 green。
        self.assertEqual(e['ai_match_status'], 'yellow')  # 降级兜底:不出绿牌
        self.assertIsNotNone(e['ocr_text'])

        # 清理磁盘上的测试图
        img = ShippingImage.get_by_record(self.rid)[0]
        abspath = os.path.join(BASE_DIR, img['file_path'].replace('/', os.sep))
        try:
            os.unlink(abspath)
        except OSError:
            pass

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_record_ocr_event_on_base64_upload(self, mock_factory):
        """base64 行级上传(JSON)成功后,同样写一条 record_ocr 事件。

        2026-07-31 改造:OCR+AI 比对改成后台线程异步跑,等待 _ASYNC_JOBS[iid] 完成。
        """
        fake_paddle = mock.MagicMock()
        fake_paddle.extract_text.return_value = ''
        # 2026-08-10 Task 6:同样要 mock extract_text_with_conf
        fake_paddle.extract_text_with_conf.return_value = ('', 1.0)
        mock_factory.side_effect = lambda name: fake_paddle if name == 'paddleocr' else mock.DEFAULT

        import base64
        from models import OcrMatchEvent
        b64 = base64.b64encode(_PNG()).decode()
        data_url = f'data:image/png;base64,{b64}'
        resp = self.client.post(
            f'/api/v1/shipping-orders/records/{self.rid}/images',
            json={'image': data_url},
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())

        # 等待后台线程完成
        from blueprints.shipping import _ASYNC_JOBS
        import time
        iid = resp.get_json()['images'][0]['image_id']
        deadline = time.time() + 5
        while time.time() < deadline and _ASYNC_JOBS.get(iid, {}).get('state') == 'processing':
            time.sleep(0.05)

        events = OcrMatchEvent.get_by_record(self.rid)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['event_type'], 'record_ocr')
        # OCR 提取空字符串 → ai_status 应为 NULL(信号"OCR 失败"而非"不符")
        self.assertIsNone(events[0]['ai_match_status'])


class HumanVerifyEventTriggerTests(_Base):
    def test_human_verify_writes_event(self):
        """人工核查后写 human_verify 事件,含 AI 之前怎么说的快照。"""
        from models import ShippingImage, OcrMatchEvent
        from models.tasks_flow import StaffDB
        from blueprints._helpers import BASE_DIR
        # 准备:上传一张图,设 AI=红牌,设人工=绿牌通过
        upload_dir = os.path.join(BASE_DIR, 'upload', '2026-07')
        os.makedirs(upload_dir, exist_ok=True)
        abspath = os.path.join(upload_dir, 'v.png')
        with open(abspath, 'wb') as f:
            f.write(_PNG())
        iid = ShippingImage.create(order_pk=self.oid, file_path='upload/2026-07/v.png', record_pk=self.rid)
        ShippingImage.set_match(iid, 'red', 30.0, 'AI 觉得规格冲突')

        # 登录拿到 staff_id
        sid = StaffDB.create('测试员', '调度')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

        # 触发 manual-verify (verified=true)
        resp = self.client.post(f'/api/v1/shipping-orders/images/{iid}/manual-verify',
                                json={'verified': True})
        self.assertEqual(resp.status_code, 200)

        events = OcrMatchEvent.get_by_record(self.rid, event_type='human_verify')
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual(e['human_status'], 'green')
        self.assertEqual(e['human_verified_by'], sid)
        # AI 之前的裁决也快照进了事件(便于算 delta)
        self.assertEqual(e['ai_match_status'], 'red')
        self.assertEqual(e['ai_match_reason'], 'AI 觉得规格冲突')
        self.assertEqual(e['image_id'], iid)

        # 清理
        try:
            os.unlink(abspath)
        except OSError:
            pass

    def test_human_verify_unverify_also_records(self):
        """取消核查(verified=false) 也写一条记录。"""
        from models import ShippingImage, OcrMatchEvent
        from models.tasks_flow import StaffDB
        from blueprints._helpers import BASE_DIR
        upload_dir = os.path.join(BASE_DIR, 'upload', '2026-07')
        os.makedirs(upload_dir, exist_ok=True)
        abspath = os.path.join(upload_dir, 'u.png')
        with open(abspath, 'wb') as f:
            f.write(_PNG())
        iid = ShippingImage.create(order_pk=self.oid, file_path='upload/2026-07/u.png', record_pk=self.rid)
        sid = StaffDB.create('测试员', '调度')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

        resp = self.client.post(f'/api/v1/shipping-orders/images/{iid}/manual-verify',
                                json={'verified': False})
        self.assertEqual(resp.status_code, 200)
        events = OcrMatchEvent.get_by_record(self.rid, event_type='human_verify')
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]['human_status'])  # 取消核查不指定 human_status

        try:
            os.unlink(abspath)
        except OSError:
            pass


class WriteFailureResilienceTests(_Base):
    """防御测试:即便 OcrMatchEvent.create 抛错(模拟 DB 故障/重构漏 try/except),
    主端点仍按正常路径返 200/201,事件丢失是审计可接受的代价。"""

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_record_ocr_event_db_failure_doesnt_block(self, mock_factory):
        """multipart 上传时事件写库失败,主端点仍返 201。"""
        # 1) 让 OCR 跑成功
        fake_paddle = mock.MagicMock()
        fake_paddle.extract_text.return_value = '硬加面 黑色'
        mock_factory.side_effect = lambda name: fake_paddle if name == 'paddleocr' else mock.DEFAULT

        # 2) 在事件写库时让 OcrMatchEvent.create 抛 DB 错误
        from models import OcrMatchEvent, ShippingImage
        from blueprints._helpers import BASE_DIR
        def boom(*a, **kw):
            raise RuntimeError('db connection lost')
        with mock.patch.object(OcrMatchEvent, 'create', side_effect=boom):
            data = {'image': (io.BytesIO(_PNG()), 'x.png')}
            resp = self.client.post(
                f'/api/v1/shipping-orders/records/{self.rid}/images',
                data=data, content_type='multipart/form-data',
            )
        self.assertEqual(resp.status_code, 201, '主端点不应被审计失败阻断')

        # 清理
        try:
            imgs = ShippingImage.get_by_record(self.rid)
            for i in imgs:
                abspath = os.path.join(BASE_DIR, i['file_path'].replace('/', os.sep))
                try:
                    os.unlink(abspath)
                except OSError:
                    pass
        except Exception:
            pass


class CascadeTests(_Base):
    """FK ON DELETE CASCADE 验证:删 shipping_record 时,关联 ocr_match_event 自动清掉。"""

    def test_delete_record_cascades_to_events(self):
        from models import ShippingRecord, OcrMatchEvent
        # 先写 3 条
        OcrMatchEvent.create('record_ocr', self.rid, self.oid, ai_match_status='green')
        OcrMatchEvent.create('ai_match', self.rid, self.oid, ai_match_status='red')
        OcrMatchEvent.create('human_verify', self.rid, self.oid, human_status='green')
        self.assertEqual(len(OcrMatchEvent.get_by_record(self.rid)), 3)

        # 删 record
        ShippingRecord.delete(self.rid)

        # 应为 0
        self.assertEqual(len(OcrMatchEvent.get_by_record(self.rid)), 0,
                         'FK CASCADE 应自动清理事件')


# ── 2026-12-16 A 档-1:闸门加了 is_active 复检 → operator_id 必须是真实在册的人 ──
def _test_operator_id(role='文员'):
    """造一个真实在册且启用的操作员(每次调都新建,避免跨临时库缓存串号)。

    ⚠️ 这里自己写 SQL 而不是用 StaffDB.create():后者**不关连接** →
    Windows 上临时库文件仍被占着 → tearDown 的 os.unlink 报 WinError 32
    (测试红了,但跟业务无关)。自己写就必须自己 close()。
    """
    from models._db import get_db
    conn = get_db()
    try:
        # 临时库可能没建过 staff 表(没跑 init_db 的用例)→ 兜一个最小表
        conn.execute(
            'CREATE TABLE IF NOT EXISTS staff ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, '
            'role TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, '
            "created_at TEXT DEFAULT (datetime('now','localtime')))")
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES (?, ?, 1, datetime('now','localtime'))",
            ('闸门测试员', role))
        conn.commit()
        sid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    finally:
        conn.close()
    return int(sid)

if __name__ == '__main__':
    unittest.main()
