"""文件上传服务蓝图。

提供 /upload/<path> 路由，让上传的图片可通过 URL 访问。
"""
import os
from flask import Blueprint, send_from_directory

bp = Blueprint('upload', __name__)

from models._paths import UPLOAD_ROOT  # 上传根目录单一权威定义（models/_paths.py）


@bp.route('/upload/<path:filepath>')
def uploaded_file(filepath):
    """提供 upload 目录下文件的访问（支持子目录如 2026-05/xxx.jpg）"""
    upload_dir = UPLOAD_ROOT
    return send_from_directory(upload_dir, filepath)
