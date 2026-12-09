# -*- coding: utf-8 -*-
"""临时脚本：起 posted-order-edit 分支的 5051 副本实例（浏览器实测用）。

隔离要点（**完全不碰生产库**）：
- 数据库：worktree 内全新空库 _bt5051.db，由 init_db() 建 schema + 播种
  （生产库 worklog.db 一概不读不写）
- 图片：BASE_DIR 指向 worktree 根 → 落到 worktree 的 upload/，
  不碰 D:\\worklog-app\\upload（生产上传目录铁律：只增不删）
- 端口：5051（不是生产的 5050）

⚠️ 一次性脚本，用完即删。
"""
import os
import sys

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)

TMP_DB = os.path.join(REPO, '_bt5051.db')

# ── 环境变量：让 app 用 worktree 内的临时库 ────────────────────
os.environ['WORKLOG_DB'] = TMP_DB
os.environ['PYTHONUTF8'] = '1'

# ── 起服务（create_app() 内部会 init_db() 建表）────────────────
from app import create_app  # noqa: E402

application = create_app()
print(f'[5051] 库 = {TMP_DB}')
print('[5051] 启动 http://127.0.0.1:5051')
application.run(debug=False, host='127.0.0.1', port=5051, use_reloader=False)
