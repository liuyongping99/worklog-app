"""
丰源工作台 - Flask + SQLite（应用入口）

业务路由已拆分到 blueprints/ 目录，本文件只保留：
- Flask app 工厂
- 全局上下文（inject_notices）
- 缓存控制（add_cache_control_headers）
- 上传配置
- init_db()

各业务模块的端点：
- blueprints/basic_records.py — 工作经验/错误经验/待办/车辆维护/消防检查/水电巡查
- blueprints/info_pages.py — 首页/价格板/通知彩色版/工作流/仓库/计数要点/换单要点/开单要点/当前缺货
- blueprints/notice.py — 公司通知 + REST API
- blueprints/products.py — 商品单位/商品类型/产品管理 + REST API
- blueprints/shipping.py — 出货记录 + REST API + AI 识别
- blueprints/inbound.py — 入库记录 + REST API
- blueprints/loading.py — 装柜订单 + REST API
- blueprints/upload.py — 静态文件访问
"""
import os
import re
import socket
import time
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from dotenv import load_dotenv

# ⚠️ 必须在任何业务模块 import **之前**加载 .env(2026-12-06 调整):
#   业务模块在 import 期读 os.environ 是常见写法,若 load_dotenv 排在
#   models / blueprints 之后,那些模块会拿到「.env 还没加载」的空值。
#   典型受害者: blueprints/ocr_engine.py 早期把 API Key 写进类属性
#   (现已改为描述符惰性读,但同样的坑值得在入口处堵死)。
#   noqa: E402 —— 顺序有意为之,勿调整。
load_dotenv()


# ── 启动配置（环境变量驱动，2026-12-14 安全收口）────────────────────────
# 为什么改成环境变量：原先 host/debug 写死在 `app.run()` 里，
# 生产进程直接以 debug=True + 0.0.0.0 起服务 —— Werkzeug 交互式调试器
# 会跟着挂到局域网上，任何能连到端口的人都能打开 /console 执行任意 Python。
# 现在拆成四个独立开关，默认值全部是「安全的那一侧」。
def _env_flag(name, default='0'):
    """把环境变量当布尔读：1 / true / yes / on 为真，其余为假。"""
    return (os.environ.get(name) or default).strip().lower() in ('1', 'true', 'yes', 'on')


def _startup_config():
    """解析启动参数 → (debug, host, port, interactive_debugger)

    FLASK_DEBUG                    调试模式（详细错误页 + reloader）。默认 0
    WORKLOG_HOST                   监听地址。默认 0.0.0.0（手机要能连）
    WORKLOG_PORT                   监听端口。默认 5050
    WORKLOG_INTERACTIVE_DEBUGGER   Werkzeug 交互式控制台（= 任意代码执行面）。
                                    默认 0；即使显式打开，也强制只绑本机回环。
    """
    debug = _env_flag('FLASK_DEBUG')
    host = (os.environ.get('WORKLOG_HOST') or '0.0.0.0').strip()
    try:
        port = int((os.environ.get('WORKLOG_PORT') or '5050').strip() or 5050)
    except ValueError:
        port = 5050
    interactive = _env_flag('WORKLOG_INTERACTIVE_DEBUGGER')
    if interactive and host not in ('127.0.0.1', 'localhost', '::1'):
        # 控制台能在浏览器里执行任意 Python —— 绝不能绑到局域网地址上
        interactive = False
        print('[安全] WORKLOG_INTERACTIVE_DEBUGGER=1 但 WORKLOG_HOST=%s 不是本机地址 '
              '→ 已禁用交互式控制台' % host)
    return debug, host, port, interactive


def _lan_ip():
    """本机局域网 IP（取不到就返回空串，不影响启动）。"""
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return ''


from flask import (Flask, current_app, has_request_context, redirect,  # noqa: E402
                   request, session, url_for)
from flask.sessions import SecureCookieSessionInterface  # noqa: E402
from models import init_db, Notice  # noqa: E402
from logging_setup import init_logging  # noqa: E402


def create_app():
    app = Flask(__name__)

    # === SECRET_KEY：缺失就启动失败，绝不回退到写死在代码里的常量 ===
    # 为什么不能回退：回退值在 git 里，任何拿到代码副本的人都能用它伪造
    # 任意 operator_id 的 session cookie —— 等于整套认证形同虚设。
    # 宁可启动不起来，也不能悄悄降级成「人人可伪造登录态」。
    _secret_key = (os.environ.get('SECRET_KEY') or '').strip()
    if not _secret_key:
        raise RuntimeError(
            'SECRET_KEY 未设置，已拒绝启动。\n'
            '  session 签名密钥缺失时若回退到写死在代码里的常量，任何拿到代码\n'
            '  副本的人都能伪造登录态。\n'
            '  请在 .env 里设置 SECRET_KEY，生成方法：\n'
            '    python -c "import secrets; print(secrets.token_hex(32))"'
        )
    app.secret_key = _secret_key

    # === session cookie 加固（2026-12-19）===
    # 背景：审计发现本项目**从未配置** SESSION_COOKIE_*，Flask 3.1.3 默认值是
    #   httponly=True（这个没问题）/ secure=False / samesite=None / 31 天长效。
    #   而本服务跑在局域网明文 HTTP（0.0.0.0:5050）上 → 31 天长效凭据在局域网裸奔。
    #
    # ⚠️ 关键约束：**不能硬设 SESSION_COOKIE_SECURE=True**。
    #   移动端 /m/* 走的是微信里点开的 http://<局域网IP>:5050（明文，无 TLS），
    #   浏览器遇到 Secure cookie 在 http:// 下**直接拒发** → 选完身份立刻掉登录。
    #   所以 secure 必须**跟随请求协议**：HTTPS 才带 Secure，明文就不带。
    #   （真正的传输层加密要靠反代 TLS，那是部署侧的事，见 .env.example 的说明。）
    app.config['SESSION_COOKIE_HTTPONLY'] = True      # 防 JS 读 cookie（显式写出来，别依赖默认值）
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'     # Lax：跨站 GET 仍带 cookie（登录后跳回原页要靠它），
                                                       #      跨站 POST **不带** → 顺带削掉一大半 CSRF 面。
                                                       #      不用 Strict：Strict 会让微信里点链接进来的首个请求不带 cookie。
    app.config['SESSION_COOKIE_SECURE'] = False        # 默认不带 Secure（明文局域网）
    # 31 天 → 12 小时（用户 2026-12-19 定：覆盖长班次与加班场景）。
    # 12 小时是「**闲置** 12 小时」而非「总共 12 小时」—— 有操作就自动续期
    # （SESSION_REFRESH_EACH_REQUEST=True），只有连续 12 小时没动才失效。
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=12)
    app.config['SESSION_REFRESH_EACH_REQUEST'] = True  # 有操作就续期

    # Secure 自适应：走 HTTPS 的请求（反代 TLS 终结后）才给 cookie 打 Secure 标记。
    # 用 before_request 动态改 app.config 的做法不可行（cookie 在响应期写出），
    # 所以改为**按请求判定**：这里只记录能力，真正决定在 save_session 时。
    # Flask 的 SESSION_COOKIE_SECURE 是静态配置 → 用自定义 SessionInterface 更精确。
    class _SecureAwareSessionInterface(SecureCookieSessionInterface):
        """按当前请求协议决定 session cookie 是否带 Secure 标记。

        为什么需要：Flask 的 SESSION_COOKIE_SECURE 是**全局静态**开关，
        硬设 True 会让明文 HTTP 的移动端拿不到 cookie（登录即掉线），
        硬设 False 又让将来上 TLS 后少了这层保护。唯一正确的做法是**按请求判定**。
        """

        def get_cookie_secure(self, app):
            # 有请求上下文时按请求协议判定；无上下文（如 CLI/测试）取全局配置。
            if has_request_context():
                if request.is_secure:
                    return True
                # 反代终结 TLS 时会带 X-Forwarded-Proto: https
                proto = request.headers.get('X-Forwarded-Proto', '')
                if proto.split(',')[0].strip().lower() == 'https':
                    return True
            return app.config.get('SESSION_COOKIE_SECURE', False)

    app.session_interface = _SecureAwareSessionInterface()

    # === 缓存破坏机制（开发环境）===
    # ⚠️ TEMPLATES_AUTO_RELOAD 原先恒为 True —— 每次渲染都去 stat 模板文件，
    #   在 133KB 的出货页上是实打实的开销，且生产不需要。改为跟随调试开关。
    app.config['TEMPLATES_AUTO_RELOAD'] = _env_flag('FLASK_DEBUG')
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

    # === 上传大小限制 ===
    # 注意:上传目录由 blueprints/_helpers.py 的 get_upload_dir() 集中管理,
    # 实际写到项目根的 upload/YYYY-MM/ 下,通过 blueprints/upload.py 的
    # /upload/<path> 路由对外暴露——这里不再用 app.config['UPLOAD_FOLDER']。
    app.config['MAX_CONTENT_LENGTH'] = 20 * 1024 * 1024  # 20MB max（单次请求含图片）

    # === 初始化日志（log/YYYYMM/ 下按天分文件）===
    # 放在 init_db() 之前 —— 这样建表过程出错也能落盘,事后看 log/ 排查
    init_logging(app)

    # === 初始化数据库 ===
    init_db()

    # === 数量显示：统一「普通十进制 + 最多 4 位小数 + 去尾零」 ===
    # 为什么不用 "%.4g"|format:printf %g 只有 4 位有效数字,
    #   · 数值 >= 1e4 自动切指数(27720 -> 2.772e+04)
    #   · 还丢精度(12345 -> 1.234e+04,27721 与 27720 显示一样)
    # 这是**显示层**统一口径,与 DB 存储类型无关:REAL / INTEGER / Decimal 都能吃。
    _QTY_STEP = Decimal('0.0001')

    @app.template_filter('qty')
    def qty_filter(value):
        """库存数量显示:绝不用科学计数法,不舍弃有效位。None -> 空串。"""
        if value is None:
            return ''
        try:
            d = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            return str(value)
        if not d.is_finite():
            return str(value)
        try:
            r = d.quantize(_QTY_STEP, rounding=ROUND_HALF_UP)
        except InvalidOperation:
            return format(d, 'f')
        # 绝对值 < 0.0001 的非零值不能被 4 位小数吞成 0
        if r == 0 and d != 0:
            return format(d, 'f')
        s = format(r, 'f').rstrip('0').rstrip('.')
        return s or '0'

    # === 全局上下文：所有模板都注入 notices 列表 ===
    @app.context_processor
    def inject_notices():
        try:
            notices = Notice.get_all()
        except Exception:
            notices = []
        return dict(all_notices=notices)

    # === 模板全局:图片签名 URL(A 档 2026-12-16) ===
    #   免登录页面(/m/*)里的 <img src="/upload/..."> 改成服务端签名,
    #   匿名只认「签名有效且未过期」的 URL —— 详见 blueprints/_upload_sign.py。
    from blueprints._upload_sign import upload_url as _upload_url
    app.jinja_env.globals['upload_url'] = _upload_url

    # === 全局上下文：注入当前操作员 (Task 6 / T6) ===
    # 模板里直接用 {{ current_operator.name }} / {{ current_operator.role }}
    # 未登录时为 None — 模板需自行判空(登录页 login.html 不依赖此值)。
    @app.context_processor
    def inject_current_operator():
        op_id = session.get("operator_id")
        op = None
        if op_id is not None:
            try:
                from models.tasks_flow import StaffDB
                op = StaffDB.get_by_id(op_id)
                # is_active=0 的"离职"人员不应再作为操作员显示(防御性)
                if op and op.get("is_active") != 1:
                    op = None
            except Exception:
                op = None
            # session 里的 staff 已被删除/查不到 — 清掉,避免模板永远拿不到 current_operator
            # (头像/nav 高亮等都会消失,看起来"什么都没了")
            if op is None:
                session.pop("operator_id", None)
        return dict(current_operator=op)

    # === A 档(2026-12-16):作用域身份(Scoped Identity) ===
    # /m/stock-count/identity 发的不是「完整登录」,而是**盘点专用**身份:
    #   只能调 /api/v1/stock/counts/*(盘点录数与提交),别的写口一律 403。
    # 目的:免登录页面给的这个身份**不能**顺手当成文员/调度用
    #   (此前任何人 POST 一下 staff_id 就能变注文员 → 改订单/导出审计/过账全开)。
    _SCOPE_ALLOWED = {
        'stock_count': ('/m/stock-count', '/api/v1/stock/counts',
                        '/static/', '/upload/', '/login', '/logout',
                        '/favicon.ico'),
    }

    def _scope_denied(path):
        """该路径是否**超出**当前作用域身份的授权范围(超出 → 返回 scope 名)。

        过期处理:作用域身份到期 → 清掉身份,当没登录处理(交给下面的闸门)。
        """
        scope = session.get('op_scope')
        if not scope:
            return None
        exp = session.get('op_scope_exp') or 0
        try:
            expired = float(exp) < time.time()
        except (TypeError, ValueError):
            expired = True
        if expired:
            session.pop('operator_id', None)
            session.pop('op_scope', None)
            session.pop('op_scope_exp', None)
            return None
        allowed = _SCOPE_ALLOWED.get(scope)
        if not allowed:
            return None
        for prefix in allowed:
            if path.startswith(prefix):
                return None
        return scope

    # === 登录闸门：保护除了 /login /logout /static /api 之外的所有页面 (T6) ===
    # 单人用场景也给登录"选身份"加一道闸门,
    # 目的:1) 记录谁在操作;2) 让多人化只需加密码层、不用改 gate。
    # 注意:API (REST /api/v1/*) 不在此处拦截 — 写操作由下方
    #   _require_operator_for_api_mutations 统一返回 401,其余端点自己返回 401。
    _AUTH_PUBLIC_PREFIXES = ("/static", "/api/", "/m/", "/upload/")
    _AUTH_PUBLIC_PATHS = ("/login", "/logout", "/favicon.ico")

    @app.before_request
    def _require_login():
        p = request.path
        # A 档:作用域身份(盘点)只能访问它被授权的那几页 —— 必须**先于**公开前缀判断,
        #   因为 /m/* 本来就在公开前缀里,否则作用域身份还能逛别的移动端页面。
        #   ⚠️ /api/ 路径例外:API 要回 403 JSON,不能 302 跳到 HTML 页
        #   (前端按 JSON 解析响应,收到跳转会当成「没登录」而不是「越权」)。
        if not p.startswith('/api/') and _scope_denied(p):
            return redirect(url_for('stock_count_mobile.mobile_stock_count_list'))
        # 1. 公开路径直接放行
        for prefix in _AUTH_PUBLIC_PREFIXES:
            if p.startswith(prefix):
                return None
        if p in _AUTH_PUBLIC_PATHS:
            return None
        # 2. 未登录 → 跳 /login
        if session.get("operator_id") is None:
            return redirect(url_for("auth.login"))
        # 3. session 里的 staff 已被删 / 不存在 / 被停用 → 清 session 再跳 /login
        # (必须在 before_request 里 redirect, 不能只在 context_processor 清掉 —
        #  那时请求已经通过闸门,页面会渲染但 current_operator=None, 看起来"什么都没了")
        try:
            from models.tasks_flow import StaffDB
            op = StaffDB.get_by_id(session["operator_id"])
            if not op or op.get("is_active") != 1:
                session.pop("operator_id", None)
                return redirect(url_for("auth.login"))
        except Exception:
            pass
        return None

    # === API 闸门：/api/v1/ 下**所有方法**都要有操作人身份 ===
    # 2026-12-14 收紧：原先只拦 POST/PATCH/PUT/DELETE，**GET 完全放行**，
    # 于是局域网内任何人无需登录就能：
    #   - GET /api/v1/audit/ocr-events/export.csv → 实测 9.3 MB / 292,498 行，
    #     含全量 OCR 原文 + AI 原始返回 + 人工核查人（20 个字段）
    #   - GET /api/v1/products → 1.31 MB 商品主数据（含成本价 cost_price）
    #   - GET .../images/<id>/ocr-detail → 完整提示词 + 大模型原始返回
    # 现在改成「/api/v1/ 全方法都要 session」，只对下面这份**显式白名单**放行。
    _API_PREFIX = "/api/v1/"
    _API_MUTATION_METHODS = frozenset(("POST", "PATCH", "PUT", "DELETE"))
    _API_READ_METHODS = frozenset(("GET", "HEAD"))

    # 匿名可读的 GET 白名单 —— 每条都对应「免登录移动端页面确实要调」的调用。
    # 新增免登录读接口必须在这里显式登记并写清理由；
    # 宁可多写一条，也不要默默放行（默默放行 = 又一次数据裸奔）。
    _API_PUBLIC_GET_RE = re.compile(
        r'^/api/v1/(?:shipping|inbound|loading)-orders/images/\d+/match-status$')
    # ocr-detail 也匿名放行（移动端点徽章看详情），但端点内部会把
    # prompt_payload / ai_raw_response / operator_name 裁掉 ——
    # 移动端 UI 只用 ocr_text + 状态 + 理由，裁掉不影响显示。
    _API_PUBLIC_GET_OCR_DETAIL_RE = re.compile(
        r'^/api/v1/(?:shipping|inbound|loading)-orders/images/\d+/ocr-detail$')

    def _is_public_api_read(path):
        """该路径是否在匿名读白名单里。"""
        return bool(_API_PUBLIC_GET_RE.match(path)
                    or _API_PUBLIC_GET_OCR_DETAIL_RE.match(path))

    @app.before_request
    def _require_operator_for_api_mutations():
        if not request.path.startswith(_API_PREFIX):
            return None
        op_id = session.get("operator_id")
        if op_id is None:
            if request.method in _API_MUTATION_METHODS:
                from flask import jsonify
                return jsonify({'success': False, 'error': '未登录,请先选择身份'}), 401
            if request.method in _API_READ_METHODS and not _is_public_api_read(request.path):
                from flask import jsonify
                return jsonify({'success': False, 'error': '未登录,请先选择身份'}), 401
            return None

        # 2026-12-16 A 档:停用/离职人员的 session 在 **API 侧**也必须失效。
        #   页面闸门(_require_login)有 is_active 复检,但它在公开前缀里
        #   对 /api/ 路径**不执行** → 停用后 API 侧仍完全可用(实测 200)。
        #   而 session 是 permanent(31 天有效)→ 离职员工的 cookie 还能用一周。
        #   ⚠️ 页面端与 API 端必须一致: 页面已拦、API 没拦 = 行为不一致。
        try:
            from models.tasks_flow import StaffDB
            op = StaffDB.get_by_id(op_id)
            if not op or op.get('is_active') != 1:
                session.pop('operator_id', None)
                from flask import jsonify
                return jsonify({'success': False, 'error': '身份已失效,请重新选择身份'}), 401
        except Exception:
            # 2026-12-16 A 档补漏(独立复核 F):**查不到人 ≠ 人还在**。
            #   原注释写的是「不直接放行写操作」,但代码是 pass → 实际是 fail-open
            #   (独立复核原文:「except: pass 是 fail-open(注释却称 fail-closed)」)。
            #   现在按「身份不可验证 = 无身份」处理:
            #   · 写操作 → 直接拒(fail-closed),并清掉不可信 session;
            #   · 读操作 → 放行(staff 表异常时不该整站瘫),但记错误日志。
            #   注:接了角色门的端点自己还有一道 can() 兜底(拿不到人也一律 403)。
            if request.method in _API_MUTATION_METHODS:
                from flask import jsonify
                session.pop('operator_id', None)
                current_app.logger.exception(
                    'API 闸门:身份复检失败 → 按无身份处理,本次写操作已拒')
                return jsonify({'success': False,
                                'error': '身份校验失败,请重新选择身份'}), 401
            current_app.logger.exception('API 闸门:身份复检失败(读操作放行)')
            return None

        # A 档:作用域身份(盘点)只能调 /api/v1/stock/counts/* —— 其余一律 403。
        #   注意这条在「已登录」分支里:匿名本来就被上面的 401 拦掉了。
        if _scope_denied(request.path):
            from flask import jsonify
            return jsonify({'success': False,
                            'error': '当前身份仅限盘点操作,请登录后再操作其他功能'}), 403
        return None

    # === 缓存控制 ===
    @app.after_request
    def add_cache_control_headers(response):
        if response.mimetype == 'text/html':
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        return response

    # === 每次请求结束清空业务上下文 + 重置 trace_id ===
    # 视图函数里调 set_log_context(...) 会写到主线程的 ContextVar;
    # Flask 默认不做 contextvars 隔离,得在这里兜底 —— 否则下一次请求
    # (或下一次测试)看到的业务上下文 / trace_id 就是上一次的值。
    @app.after_request
    def _reset_log_context(response):
        try:
            from blueprints.ocr_log import clear_log_context
            clear_log_context()
        except Exception:
            pass
        try:
            from logging_setup import _TRACE_ID
            _TRACE_ID.set(None)
        except Exception:
            pass
        return response

    # === 上传超限 413 友好返回 ===
    @app.errorhandler(413)
    def request_entity_too_large(e):
        from flask import jsonify, request
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': '上传文件过大，单次请求不能超过 20MB'}), 413
        return ('上传文件过大，单次请求不能超过 20MB', 413)

    # === 注册蓝图 ===
    # auth 必须最先注册 → 这样 url_for('auth.login') 之类的 endpoint
    # 在测试启动时就可解析(before_request 也会用到)
    from blueprints.auth import bp as auth_bp
    from blueprints.upload import bp as upload_bp
    from blueprints.basic_records import bp as basic_records_bp
    from blueprints.info_pages import bp as info_pages_bp
    from blueprints.notice import bp as notice_bp
    from blueprints.products import bp as products_bp
    from blueprints.shipping import bp as shipping_bp
    from blueprints.inbound import bp as inbound_bp
    from blueprints.loading import bp as loading_bp
    from blueprints.search import bp as search_bp
    from blueprints.task_flow import bp as task_flow_bp
    from blueprints.vehicles import bp as vehicles_bp
    from blueprints.staff import bp as staff_bp
    from blueprints.audit import bp as audit_bp
    from blueprints.ocr_review import bp as ocr_review_bp
    from blueprints.voice import bp as voice_bp
    from blueprints.category_prompts_manage import bp as cat_prompt_manage_bp
    from blueprints.label_bg_color import bp as label_bg_color_bp
    from blueprints.mobile_shipping import bp as mobile_shipping_bp
    from blueprints.point_count import bp as point_count_bp, bp_api as point_count_api_bp
    # 阶段 2:库存查询(只读)—— bp 走页面 /stock,bp_api 走 /api/v1/{warehouses,stock}
    from blueprints.stock import bp as stock_bp, bp_api as stock_api_bp
    # 阶段 5:盘点单(PC)—— 页面 /stock-count,bp_api 走 /api/v1/stock/counts
    from blueprints.stock_count import bp as stock_count_bp, bp_api as stock_count_api_bp
    # 阶段 6:盘点单(移动端)—— 页面 /m/stock-count;写操作复用阶段 5 的同一套 API
    from blueprints.stock_count_mobile import bp as stock_count_mobile_bp
    # 阶段 7:归零 + 启用/停用 —— 页面 /stock-zero,bp_api 走
    #   /api/v1/stock/zero、/api/v1/stock/<pid>/tracking
    from blueprints.stock_zero import bp as stock_zero_bp, bp_api as stock_zero_api_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(basic_records_bp)
    app.register_blueprint(info_pages_bp)
    app.register_blueprint(notice_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(shipping_bp)
    app.register_blueprint(inbound_bp)
    app.register_blueprint(loading_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(task_flow_bp)
    app.register_blueprint(vehicles_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(audit_bp)
    app.register_blueprint(ocr_review_bp)
    app.register_blueprint(voice_bp)
    app.register_blueprint(cat_prompt_manage_bp)
    app.register_blueprint(label_bg_color_bp)
    app.register_blueprint(mobile_shipping_bp)
    app.register_blueprint(point_count_bp)
    app.register_blueprint(point_count_api_bp)
    app.register_blueprint(stock_bp)
    app.register_blueprint(stock_api_bp)
    app.register_blueprint(stock_count_bp)
    app.register_blueprint(stock_count_api_bp)
    app.register_blueprint(stock_count_mobile_bp)
    app.register_blueprint(stock_zero_bp)
    app.register_blueprint(stock_zero_api_bp)

    return app


app = create_app()


if __name__ == '__main__':
    _debug, _host, _port, _interactive = _startup_config()
    _lan = _lan_ip()
    print('\n  丰源工作台已启动')
    print('  访问地址: http://127.0.0.1:%d' % _port)
    if _lan:
        print('  局域网访问: http://%s:%d  (需先放行防火墙)' % (_lan, _port))
    print('  调试模式: %s   交互式控制台: %s\n' % ('开' if _debug else '关',
                                                  '开(仅本机)' if _interactive else '关'))
    # ⚠️ use_reloader 与 use_debugger 是**两个独立开关**，别混为一谈：
    #   use_reloader=True  → 改代码自动重启（开发体验），**不暴露任何东西**
    #   use_debugger=True  → 挂 Werkzeug 交互式调试器（/console 可执行任意
    #                         Python + 错误页吐源码）—— 这才是真正的攻击面
    # 所以 FLASK_DEBUG=1 现在是**安全**的：自动重载照旧，浏览器里看不到源码，
    # 也没有可执行代码的 console。未捕获异常仍然把完整 traceback 打到
    # 控制台与 log/YYYYMM/app-*.log（不经过 HTTP 响应）。
    app.run(debug=_debug, use_reloader=_debug, use_debugger=_interactive,
            host=_host, port=_port)
