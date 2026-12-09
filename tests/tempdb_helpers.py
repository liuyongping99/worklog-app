"""临时库测试基座：WAL 锚连接 + 后台 OCR 任务收尾。

背景（2026-12-07 实测）：
    一批测试在 setUp 里把 `models._db.DB_PATH` 切到 tempfile，init_db() 建表后
    所有连接关闭 → SQLite checkpoint 并删除 -wal/-shm。随后行级图上传端点在
    `_spawn_record_image_processing()` 起后台 OCR 线程，主线程紧接着调
    `AuditLog.log()` 写库；两条连接并发切 journal_mode 时，其中一条会撞上
    瞬态 `sqlite3.OperationalError: attempt to write a readonly database`，
    上传请求返回 500。teardown 时后台线程还持有句柄，Windows 上 os.unlink 报
    WinError 32，且路径还原后线程会写错库。

修法：
    1. init_db() 后保持一条锚连接到 teardown，让 -wal/-shm 常驻，消除竞态；
    2. tearDown 只等「本测试新触发」的后台任务（忽略全局 _ASYNC_JOBS 残留）；
    3. 关锚连接 → 还原 DB_PATH → gc.collect() → 删临时库及 -wal/-shm。

用法（unittest.TestCase 子类）：
    class MyTests(TempDbTestCase):
        def setUp(self):
            super().setUp()
            # 之后照常用 _db.DB_PATH（已指向临时库）
        def tearDown(self):
            super().tearDown()

    非继承用法：直接调 `anchor = anchor_temp_db()` 拿锚连接，
    teardown 调 `release_temp_db(anchor, orig_path, tmp_path, known_jobs, conn)`。
"""
import gc
import os
import time


def anchor_temp_db():
    """在 init_db() 之后调用：建立并返回 WAL 锚连接。"""
    from models._db import get_db
    return get_db()


def known_async_jobs():
    """记录当前 _ASYNC_JOBS 的 (id, started) 对。

    ⚠️ 不能只记 id：每个测试新建临时库，image_id 都从 1 开始重编号，
    旧库遗留的 id=1 会让新库的 id=1 被误判为「旧任务」而漏等。
    started 时间戳跨库不会重复，用它做身份判定。
    """
    from blueprints.shipping import _ASYNC_JOBS
    return {(iid, job.get('started')) for iid, job in _ASYNC_JOBS.items()}


def drain_new_jobs(known, timeout=15):
    """等待本测试新触发的后台 OCR 任务结束，忽略历史残留。"""
    from blueprints.shipping import _ASYNC_JOBS
    def pending_ids():
        return [iid for iid, j in list(_ASYNC_JOBS.items())
                if (iid, j.get('started')) not in known
                and j.get('state') == 'processing']
    pending = pending_ids()
    deadline = time.time() + timeout
    while pending and time.time() < deadline:
        time.sleep(0.02)
        pending = pending_ids()
    return pending  # 空 = 全部结束；非空 = 超时（调用方可警告）


def release_temp_db(anchor, db_module, orig_path, tmp_path, known):
    """teardown：收尾后台线程 → 关锚连接 → 还原路径 → GC → 删库文件。"""
    drain_new_jobs(known)
    if anchor is not None:
        anchor.close()
    db_module.DB_PATH = orig_path
    gc.collect()
    for ext in ('', '-wal', '-shm'):
        p = tmp_path + ext
        if os.path.exists(p):
            try:
                os.unlink(p)
            except OSError:
                pass


class TempDbTestCase(__import__('unittest').TestCase):
    """可直接继承的临时库测试基类；子类 setUp/tearDown 必须调 super()。"""

    def setUp(self):
        super().setUp()
        self._temp_known_jobs = known_async_jobs()
        self._temp_path = __import__('tempfile').NamedTemporaryFile(
            suffix='.db', delete=False).name
        self._temp_orig_path = None  # 子类切 DB_PATH 前记录
        self._temp_anchor = None     # 子类 init_db() 后调 _anchor() 设置

    def _anchor(self, db_module):
        """子类 init_db() 后调用：记录原路径并建立锚连接。"""
        self._temp_orig_path = db_module.DB_PATH if self._temp_orig_path is None else self._temp_orig_path
        db_module.DB_PATH = self._temp_path
        self._temp_anchor = anchor_temp_db()
        return self._temp_anchor

    def tearDown(self):
        if self._temp_orig_path is not None:
            import models._db as db_mod
            release_temp_db(self._temp_anchor, db_mod, self._temp_orig_path,
                            self._temp_path, self._temp_known_jobs)
        super().tearDown()
