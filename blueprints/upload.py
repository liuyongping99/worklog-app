"""文件上传服务蓝图。

提供 /upload/<path> 路由，让上传的图片可通过 URL 访问。

路径口径（2026-12-13 收敛）：
- 仓库根目录 / 上传根目录的**唯一定义**在 `models/_paths.py`。
- 本模块暴露两个**可补丁**的模块级变量，读取端与写入端保持同源：
    `UPLOAD_ROOT` —— 上传根目录（测试隔离时 patch 它即可改住读取端）
    `BASE_DIR`   —— 仓库根目录（与 _helpers 同名，便于与旧 patch 点对齐）
  写入端 `_helpers.get_upload_dir()` 读 `_helpers.BASE_DIR`；
  读取端这里读**本模块**的 `UPLOAD_ROOT`。
  两者当前都指向 `BASE_DIR/upload`，故一致；测试隔离时两个 patch 点都给出即可。
"""
import os

from flask import Blueprint, send_from_directory

from models._paths import BASE_DIR as _AUTH_BASE_DIR, UPLOAD_ROOT as _AUTH_UPLOAD_ROOT

bp = Blueprint('upload', __name__)

# 可补丁的模块级变量（测试隔离上传目录时改这两个）
BASE_DIR = _AUTH_BASE_DIR
UPLOAD_ROOT = _AUTH_UPLOAD_ROOT


@bp.route('/upload/<path:filepath>')
def uploaded_file(filepath):
    """提供 upload 目录下文件的访问（支持子目录如 2026-05/xxx.jpg）"""
    # 用 os.path.join 而非字符串拼接：Windows 下 BASE_DIR 可能带尾分隔符
    upload_dir = os.path.join(UPLOAD_ROOT, '')
    return send_from_directory(upload_dir, filepath)
