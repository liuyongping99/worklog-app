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
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from dotenv import load_dotenv

# ⚠️ 必须在任何业务模块 import **之前**加载 .env(2026-12-06 调整):
#   业务模块在 import 期读 os.environ 是常见写法,若 load_dotenv 排在
#   models / blueprints 之后,那些模块会拿到「.env 还没加载」的空值。
#   典型受害者: blueprints/ocr_engine.py 早期把 API Key 写进类属性
#   (现已改为描述符惰性读,但同样的坑值得在入口处堵死)。
#   noqa: E402 —— 顺序有意为之,勿调整。
load_dotenv()

from flask import Flask, redirect, request, session, url_for  # noqa: E402
from models import init_db, Notice  # noqa: E402
from logging_setup import init_logging  # noqa: E402


def create_app():
    app = Flask(__name__)
    # 优先用 .env 里的 SECRET_KEY，没设的话 fallback 到 dev 默认值
    app.secret_key = os.environ.get('SECRET_KEY', 'worklog-dev-secret-change-me')

    # === 缓存破坏机制（开发环境）===
    app.config['TEMPLATES_AUTO_RELOAD'] = True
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

    # === 登录闸门：保护除了 /login /logout /static /api 之外的所有页面 (T6) ===
    # 单人用场景也给登录"选身份"加一道闸门,
    # 目的:1) 记录谁在操作;2) 让多人化只需加密码层、不用改 gate。
    # 注意:API (REST /api/v1/*) 不在此处拦截 — 写操作由下方
    #   _require_operator_for_api_mutations 统一返回 401,其余端点自己返回 401。
    _AUTH_PUBLIC_PREFIXES = ("/static", "/api/", "/m/", "/upload/")
    _AUTH_PUBLIC_PATHS = ("/login", "/logout", "/favicon.ico")

    @app.before_request
    def _require_login():
        # 1. 公开路径直接放行
        p = request.path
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

    # === API 写操作闸门：必须有操作人身份 ===
    # _require_login 对 /api/ 整体放行,写操作却要能追溯到人 ——
    # 否则 audit / 库存流水里的 operator_id 写成 None,事后无法追责。
    # 作用域刻意收窄:仅 /api/v1/ 下的变更方法;GET(含只读查询)与
    # OPTIONS(CORS 预检)不受影响,页面路由 /m/* 也不受影响(它们自带写 session 的入口)。
    _API_MUTATION_PREFIX = "/api/v1/"
    _API_MUTATION_METHODS = frozenset(("POST", "PATCH", "PUT", "DELETE"))

    @app.before_request
    def _require_operator_for_api_mutations():
        if not request.path.startswith(_API_MUTATION_PREFIX):
            return None
        if request.method not in _API_MUTATION_METHODS:
            return None
        if session.get("operator_id") is None:
            from flask import jsonify
            return jsonify({'success': False, 'error': '未登录,请先选择身份'}), 401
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
    print('\n  丰源工作台已启动')
    print('  访问地址: http://127.0.0.1:5050')
    print('  局域网访问: http://192.168.1.149:5050  (需先放行防火墙)\n')
    # host='0.0.0.0' 让 Flask 同时监听所有网卡接口,本机 + 局域网都能访问
    app.run(debug=True, host='0.0.0.0', port=5050)
