"""Pytest 配置: 让测试用独立的测试库, 不污染生产数据.

行为:
- 第一个测试开始前: 从 worklog.db 复制一份到 worklog_test_<pid>.db (保留 schema)
- 整个测试 session 期间: WORKLOG_DB=worklog_test_<pid>.db
- 最后一个测试结束后: 删掉本 session 的测试库 (清理)

⭐ 测试库**按进程唯一**(worklog_test_<pid>.db), 不是固定的 worklog_test.db。
  原因: 同一台机器上可能同时有另一个 session 在跑 pytest。固定名会让两个
  session 抢同一个库 —— 后一个在 pytest_configure 里整体覆盖复制、在
  pytest_unconfigure 里删掉, 前一个 session 脚下的库凭空消失, 表现为
  一堆「像真回归」的红(no such table / product_categories 为空 / 明细找不到)。
  这在 docs/history/试运行复盘与改进方向.md 与 CLAUDE.md §32 都记过。
  唯一化后各 session 各用各的库, 并发互不干扰。

如果想保留测试 db 方便调试, 设环境变量 KEEP_TEST_DB=1(文件名带 pid, 看名字找)。
"""
import os
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

import pytest

# 项目根目录
ROOT = Path(__file__).resolve().parent.parent
# 源库路径可用 WORKLOG_PROD_DB 覆盖 —— git worktree 里没有自己的 worklog.db,
# 用它指向主仓库的库即可,不必在 worktree 里留第二份生产数据副本。
# 不设时行为与从前完全一致(用仓库根目录的 worklog.db)。
PROD_DB = Path(os.environ.get('WORKLOG_PROD_DB') or (ROOT / 'worklog.db'))
# 测试库按进程唯一 —— 见文件头 docstring 的「为什么不是固定名」。
# 想指定固定路径调试时设 WORKLOG_TEST_DB。
TEST_DB = Path(os.environ.get('WORKLOG_TEST_DB')
               or (ROOT / ('worklog_test_%d.db' % os.getpid())))
# 上一次 session 崩溃留下的孤儿测试库(超过 6 小时视为无主), 启动时顺手清掉。
_STALE_TEST_DB_SECONDS = 6 * 3600

# 库存账本 4 表 8 列（与 models/qty.py:QTY_COLUMNS 一致）。
# 生产库自 2026-11-25 起是 x10000 定点 INTEGER (user_version=2)；
# 但测试造数历史上直接把「人类数量」写进数量列（如 _seed_stock(pid, 30)），
# 若测试库跟着变定点，30 会被当成物理量读出 0.003，断言大面积失效。
# 因此测试库统一反向归一化回 REAL + user_version=0，保持历史测试口径不变；
# 定点口径由 tools/_qty_dual_mode_verify.py / _qty_write_probe.py /
# _qty_migrate_apply.py 的 SOP2 专门覆盖 —— 两种口径不混用。
# 需要专门跑定点测试时，设 KEEP_FIXED_TEST_DB=1 跳过归一化。
QTY_TABLES = {
    'stock_count_items': ('book_quantity', 'actual_quantity'),
    'product_stock': ('quantity',),
    'stock_ledger': ('quantity', 'raw_quantity', 'factor', 'balance_after'),
    'stock_postings': ('posted_qty',),
}


def _copy_db_consistent(src, dst):
    """用 sqlite3.backup() 复制，包含尚未 checkpoint 的 WAL 页（copy2 会漏）。"""
    s = sqlite3.connect('file:%s?mode=ro' % Path(src).as_posix(), uri=True)
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def _normalize_test_db_to_real(path):
    """定点测试库 → REAL 口径的反向迁移；仅 user_version>=2 时执行。"""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        if conn.execute('PRAGMA user_version').fetchone()[0] < 2:
            return False
        objs = [dict(o) for o in conn.execute(
            "SELECT type,name,sql FROM sqlite_master "
            "WHERE type IN ('index','trigger') AND sql IS NOT NULL "
            "AND tbl_name IN ('stock_count_items','product_stock',"
            "'stock_ledger','stock_postings')")]
        ddls = {t: conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
            for t in QTY_TABLES}
        conn.execute('PRAGMA foreign_keys=OFF')
        conn.execute('BEGIN IMMEDIATE')
        try:
            for t, cols in QTY_TABLES.items():
                ddl = ddls[t]
                new = re.sub(r'(CREATE TABLE\s+"?)%s("?)' % re.escape(t),
                             lambda m: m.group(1) + t + '_new' + m.group(2), ddl, count=1)
                for col in cols:
                    new, n = re.subn(r'(\b%s\s+)INTEGER' % re.escape(col), r'\1REAL', new)
                    assert n == 1, '%s.%s INTEGER 替换失败 (n=%d)' % (t, col, n)
                conn.execute(new)
                names = [r['name'] for r in conn.execute('PRAGMA table_info("%s")' % t)]
                expr = ', '.join(
                    'CAST("%s" AS REAL) / 10000' % c if c in cols else '"%s"' % c
                    for c in names)
                conn.execute('INSERT INTO "%s_new" (%s) SELECT %s FROM "%s"' % (
                    t, ','.join('"%s"' % c for c in names), expr, t))
                conn.execute('DROP TABLE "%s"' % t)
                conn.execute('ALTER TABLE "%s_new" RENAME TO "%s"' % (t, t))
            for o in objs:
                if o['type'] == 'index':
                    conn.execute(o['sql'])
            for o in objs:
                if o['type'] == 'trigger':
                    conn.execute(o['sql'])
            conn.execute('PRAGMA user_version = 0')
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return True
    finally:
        conn.close()


def _cleanup_stale_test_dbs():
    """清掉上一次崩溃留下的孤儿测试库（worklog_test_*.db）。

    只删**超过 6 小时**的 —— 并行 session 正在用的库一定是新的，
    不会误删别人的脚下的库。
    """
    now = time.time()
    for p in ROOT.glob('worklog_test_*.db*'):
        try:
            if p.is_file() and (now - p.stat().st_mtime) > _STALE_TEST_DB_SECONDS:
                p.unlink()
        except OSError:
            pass


def pytest_configure(config):
    """Pytest 启动时执行一次。"""
    # 测试用固定的 SECRET_KEY:app.py 现在对缺失 SECRET_KEY **启动即失败**
    # (2026-12-14 安全收口 —— 不再回退到写死在代码里的公开常量,
    #  否则任何拿到代码副本的人都能伪造任意 operator_id 的 session cookie)。
    # CI 环境没有 .env,必须在这里补一个;setdefault 不会覆盖真实 .env 的值。
    os.environ.setdefault('SECRET_KEY', 'test-only-secret-key-not-for-production')
    _cleanup_stale_test_dbs()
    if not PROD_DB.exists():
        # 生产 db 不存在 — 让测试用自己的 schema 初始化
        TEST_DB.touch()
    else:
        # 复制一份作为测试起始状态（WAL 一致，避免漏未 checkpoint 的页）
        _copy_db_consistent(PROD_DB, TEST_DB)
        # 生产库已是定点时，测试库统一反向归一化回 REAL（见 QTY_TABLES 注释）
        if not os.environ.get('KEEP_FIXED_TEST_DB'):
            _normalize_test_db_to_real(TEST_DB)
    # 让 _db.py 优先用这个
    os.environ['WORKLOG_DB'] = str(TEST_DB)
    if os.environ.get('KEEP_TEST_DB'):
        print('[conftest] 保留测试库: %s' % TEST_DB)
    # 关键: _db.py 在 import 时就读取了 DB_PATH, 重设 env var 不会生效.
    # 必须 reload _db 模块, 让它重新读 env var.
    if 'models._db' in sys.modules:
        import importlib
        importlib.reload(sys.modules['models._db'])
        # 同步 reload 依赖 _db 的子模块 (它们 import 时绑定了 DB_PATH)
        for name in list(sys.modules):
            if name.startswith('models.') and name != 'models._db':
                try:
                    importlib.reload(sys.modules[name])
                except Exception:
                    pass


def _unlink_with_retry(path, attempts=4, delay=0.4):
    """删文件，Windows 上偶发「进程刚退、句柄还没放」→ 重试几次。

    删不掉不算致命：_cleanup_stale_test_dbs() 会在下次启动时把孤儿库清掉。
    """
    for i in range(attempts):
        try:
            if path.exists():
                path.unlink()
            return True
        except OSError:
            time.sleep(delay)
    return False


def pytest_unconfigure(config):
    """所有测试跑完清理。"""
    if TEST_DB.exists() and not os.environ.get('KEEP_TEST_DB'):
        _unlink_with_retry(TEST_DB)
        # WAL 模式的副作用文件
        for ext in ('-wal', '-shm'):
            aux = TEST_DB.with_name(TEST_DB.name + ext)
            if aux.exists():
                _unlink_with_retry(aux)


@pytest.fixture(autouse=True)
def _clear_paddle_ocr_cache(request):
    """每个测试前清掉 PaddleOCR 单例缓存。

    背景：NP0-1 把 PaddleOCREngine() 改成 get_ocr_engine('paddleocr') 单例缓存。
    但 PaddleOCR 未安装 / 模型加载失败时,首次真实调用会把"半初始化实例"或
    None 写进 _engine_cache['paddleocr'],污染同会话后续测试(出现 'NoneType'
    has no attribute 'shape')。清缓存放在 yield 之前,保证 setup 阶段即可用。
    """
    try:
        from blueprints.ocr_engine import _engine_cache
        _engine_cache.pop('paddleocr', None)
    except Exception:
        pass
    yield
    # teardown:再次清,防止该测试自身已污染 cache 影响下一组
    try:
        from blueprints.ocr_engine import _engine_cache
        _engine_cache.pop('paddleocr', None)
    except Exception:
        pass


@pytest.fixture
def client():
    """Flask test_client fixture。复用 conftest 已建好的 worklog_test.db。

    命名约定参考 Flask 官方 pytest 文档;提供后,所有需要
    `def test_xxx(client):` 的测试都能直接拿到 client。
    """
    from app import create_app
    return create_app().test_client()