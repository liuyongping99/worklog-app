"""阶段 9 浏览器实测用临时实例启动器（一次性工具）。

目的:
    在 5051 端口起一个独立 Flask 实例, 数据库指向生产库的**副本**,
    避免浏览器实测往生产库写测试数据(过账流水/库存余额)。

用法:
    python tools/_stage9_live_server.py [端口]      # 默认 5051
    python tools/_stage9_live_server.py 5051 --keep  # 保留副本库(默认保留,便于事后核对)

原理:
    - models/_db.py 的 DB_PATH 读环境变量 WORKLOG_DB, 所以只要在 import app 之前设好即可
    - app.py 的 __main__ 硬编码 5050 + debug=True(reloader), 这里不走 __main__,
      直接 create_app() 后 app.run(port=..., debug=False), 避免 reloader 起两个进程
    - 副本用 SQLite 官方 backup API 做, 保证 WAL 模式下的一致快照
"""
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROD_DB = ROOT / 'worklog.db'
LIVE_DB = ROOT / '_stage9_live.db'


def make_copy():
    """用 SQLite backup API 做一致快照副本(生产库是 WAL 模式, 直接 copy 文件会丢 WAL 里的数据)。"""
    if LIVE_DB.exists():
        LIVE_DB.unlink()
    for ext in ('-wal', '-shm'):
        p = LIVE_DB.with_name(LIVE_DB.name + ext)
        if p.exists():
            p.unlink()
    src = sqlite3.connect(str(PROD_DB))
    dst = sqlite3.connect(str(LIVE_DB))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return LIVE_DB


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5051
    fresh = '--fresh' in sys.argv

    # ⚠️ 默认**复用**已有副本库(实测数据都在里面);
    #    加 --fresh 才重新从生产库拷贝(会清掉之前的实测数据)。
    if fresh or not LIVE_DB.exists():
        make_copy()
    else:
        print('\n  [阶段9临时实例] 复用已有副本库: %s' % LIVE_DB)

    # 必须在 import app / models 之前设, _db.py 在 import 时就绑定 DB_PATH
    os.environ['WORKLOG_DB'] = str(LIVE_DB)

    sys.path.insert(0, str(ROOT))
    from app import create_app

    app = create_app()
    print('\n  [阶段9临时实例] 已启动')
    print('  访问地址: http://127.0.0.1:%d' % port)
    print('  数据库副本: %s' % LIVE_DB)
    print('  生产库 %s 不受影响\n' % PROD_DB)
    # debug=False: 不起 reloader, 避免双进程抢同一个副本库
    app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()
