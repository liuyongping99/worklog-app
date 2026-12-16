# -*- coding: utf-8 -*-
"""upload/ 图片的**签名 URL**(A 档 2026-12-16)。

背景(2026-12-16 实机复现):
    此前 /upload/** 的闸门是「有 operator_id **或** session['mobile_guest']」。
    而 mobile_guest 是个**全局布尔** —— 任何人访问一次 /m/ 就被打上标记,
    之后就能下载 upload/ 下**任意**文件(实测 1.15MB 标签照 200 直接取走)。
    →「只拿到 URL 的人取不到」这个设计意图**根本没成立**。

现在改成行业里通行的**签名 URL**(S3 presigned URL / Cloudflare signed URL 同款思路):
    · 服务端渲染免登录页面时,给每个图片 URL 附一个 HMAC 签名 + 过期时间;
    · /upload/ 端点对**匿名**请求只认「签名有效且未过期」的 URL;
    · 签名绑定**具体路径** —— 拿到 A 图的签名不能拿去下 B 图;
    · 签名有 TTL —— 截图外传的链接过一阵子自己失效;
    · 已登录用户(有 operator_id)不受影响 —— 走老路直接放行。

为什么不用「路径白名单存在 session 里」:
    那要维护服务端会话状态(进程重启即失效、且 session cookie 会被撑大),
    而签名 URL 是**无状态**的 —— 进程随便重启都照样能用。

⚠️ 签名密钥用 SECRET_KEY(app.py 缺它就启动失败)→ 换密钥 = 旧签名全部失效。
"""
import hashlib
import hmac
import time
from urllib.parse import quote, unquote

from flask import current_app

# 签名有效期(秒)。移动端页面是「当场看图」,1 小时足够;
# 过期后刷新页面会拿到新签名(模板每次渲染都重新签)。
DEFAULT_TTL = 3600


def _secret() -> bytes:
    key = current_app.secret_key or current_app.config.get('SECRET_KEY') or ''
    if isinstance(key, str):
        key = key.encode('utf-8')
    return key or b''


def _normalize(rel_path: str) -> str:
    return (rel_path or '').replace('\\', '/').lstrip('/')


def _signature(rel_path: str, exp: int) -> str:
    payload = ('%s|%d' % (rel_path, exp)).encode('utf-8')
    return hmac.new(_secret(), payload, hashlib.sha256).hexdigest()


def sign_query(rel_path: str, expires_in: int = DEFAULT_TTL) -> str:
    """相对路径 → 查询串(sig=...&exp=...)。"""
    rel_path = _normalize(rel_path)
    exp = int(time.time()) + int(expires_in)
    return 'sig=%s&exp=%d' % (_signature(rel_path, exp), exp)


def upload_url(rel_path: str, expires_in: int = DEFAULT_TTL) -> str:
    """相对路径 → 带签名的完整 URL(给模板 <img src=...> 用)。"""
    rel_path = _normalize(rel_path)
    if not rel_path:
        return ''
    return '/upload/%s?%s' % (quote(rel_path), sign_query(rel_path, expires_in))


def verify_signature(rel_path: str, sig: str, exp: str) -> bool:
    """校验签名与有效期。任何一个不满足 → False(绝不 fail-open)。

    ⚠️ 路径可能以**编码**或**解码**两种形态到达服务端
       (werkzeug 的 PATH_INFO 是 URL 编码的,部分服务器会先解码),
       所以两种形态都试一遍 —— 否则会出现「有的图能看、有的图 401」的玄学问题。
    """
    if not sig or not exp:
        return False
    if not _secret():
        # 没有密钥 → 一律拒绝(绝不 fail-open)。
        # 正常情况下 app.py 缺 SECRET_KEY 就启动失败,这里只是兜底。
        return False
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_i < int(time.time()):
        return False
    raw = _normalize(rel_path)
    for candidate in (raw, _normalize(unquote(raw))):
        if hmac.compare_digest(_signature(candidate, exp_i), str(sig)):
            return True
    return False
