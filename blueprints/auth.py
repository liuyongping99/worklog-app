"""登录选身份蓝图(T6)。

设计:
- **无密码**:本地单用户/小团队场景,选人即可登录,不引入 bcrypt/session token。
  后续多人化(阶段 4)再考虑密码 + 权限升级。
- session 存 `operator_id`(int,Staff.id),模板/blueprint 都从这里读操作员。
- /login 自己不被全局 before_request gate 拦截(在 app.py 里白名单)。

端点:
- GET  /login   渲染登录页(下拉列 active staff)
- POST /login   校验 staff_id,设 session,跳 /
- GET  /logout  清 session,跳 /login
"""
from flask import (
    Blueprint, render_template, request, redirect, url_for, session, flash,
)

from models.tasks_flow import StaffDB


bp = Blueprint("auth", __name__)


def _safe_next(raw):
    """站内相对路径校验(防开放重定向)。

    2026-12-16:移动端页面需要「选我」之后**回到原页面** —— 否则登录完被丢回首页,
    现场人员还得再找一遍单子。只允许站内绝对路径;"//host" 这种协议相对地址一律拒绝。
    """
    nxt = (raw or "").strip()
    if not nxt.startswith("/") or nxt.startswith("//"):
        return url_for("info_pages.index")
    return nxt


@bp.route("/login", methods=["GET"])
def login():
    """渲染登录页 — 不需要登录就能访问(否则套娃)。"""
    next_url = _safe_next(request.args.get("next"))
    # 已登录的用户访问 /login 时,直接跳(有 next 就回 next)
    if session.get("operator_id"):
        return redirect(next_url)
    staff_list = StaffDB.get_active()
    return render_template(
        "login.html",
        staff_list=staff_list,
        page_title="登录",
        next_url=next_url,
    )


@bp.route("/login", methods=["POST"])
def login_post():
    """提交登录表单:校验 staff_id(必须 is_active=1),设 session,跳 /"""
    raw = request.form.get("staff_id", "").strip()
    next_url = _safe_next(request.form.get("next"))
    if not raw:
        flash("请选择一个人", "error")
        return redirect(url_for("auth.login", next=next_url))
    try:
        staff_id = int(raw)
    except (ValueError, TypeError):
        flash("无效的人员 id", "error")
        return redirect(url_for("auth.login", next=next_url))

    staff = StaffDB.get_by_id(staff_id)
    if not staff or staff.get("is_active") != 1:
        flash("该人员不存在或已停用", "error")
        return redirect(url_for("auth.login", next=next_url))

    # 写入 session,后续请求的 inject_current_operator 会自动读取
    session["operator_id"] = staff["id"]
    session.permanent = True
    return redirect(next_url)


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    """清 session,跳回登录页。GET 用于 <a> 直链,POST 用于下拉菜单 fetch。"""
    session.pop("operator_id", None)
    flash("已退出登录", "success")
    return redirect(url_for("auth.login"))
