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

from flask import Blueprint, send_from_directory, session, jsonify

from models._paths import BASE_DIR as _AUTH_BASE_DIR, UPLOAD_ROOT as _AUTH_UPLOAD_ROOT

bp = Blueprint('upload', __name__)

# 可补丁的模块级变量（测试隔离上传目录时改这两个）
BASE_DIR = _AUTH_BASE_DIR
UPLOAD_ROOT = _AUTH_UPLOAD_ROOT

# 2026-12-14 安全:这些子目录**不对外提供**。
#   voice-debug/ —— 语音调试的原始录音(webm + 裸 pcm,含客户口述内容),
#                  目录名是可猜的时间戳。已把新的写入点迁到 log/ 下,
#                  这里再挡一次,防止历史遗留文件继续被匿名下载。
_BLOCKED_PREFIXES = ('voice-debug',)


@bp.before_request
def _require_session_for_upload():
    """upload/ 下的文件不是公开资源 —— 需要「已登录」或「移动端匿名访客」。

    为什么不是纯公开:upload/ 里是出货/入库标签照、客户单据、内部录音,
    路径一旦从别处泄漏出去(截图、转发、日志)就能被匿名直接取走。

    为什么保留「移动端匿名访客」豁免:/m/* 的页面是**有意免登录**的
    (微信里点链接直接用),而这些页面把图片用 <img src="/upload/..."> 直接
    内联渲染 —— 若强制登录,移动端整页图片全挂。
    app.py 在渲染 /m/* 页面时会打上 session['mobile_guest'] 标记,
    所以「先打开过移动端页面的人」能正常看图,「只拿到 URL 的人」取不到。
    """
    if session.get('operator_id') is None and not session.get('mobile_guest'):
        return jsonify({'success': False, 'error': '未登录,请先选择身份'}), 401
    return None


@bp.route('/upload/<path:filepath>')
def uploaded_file(filepath):
    """提供 upload 目录下文件的访问（支持子目录如 2026-05/xxx.jpg）"""
    # 被封的子目录直接 404（不要泄露「存在但禁止访问」）
    head = (filepath or '').replace('\\', '/').split('/')[0].lower()
    if head in _BLOCKED_PREFIXES:
        return jsonify({'success': False, 'error': '不存在'}), 404
    # 用 os.path.join 而非字符串拼接：Windows 下 BASE_DIR 可能带尾分隔符
    upload_dir = os.path.join(UPLOAD_ROOT, '')
    return send_from_directory(upload_dir, filepath)
