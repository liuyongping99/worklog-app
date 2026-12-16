# -*- coding: utf-8 -*-
"""归零 + 启用 / 停用蓝图 —— 阶段 7。

页面:
  GET  /stock-zero                    归零页(勾商品 → 填原因 → 确认归零)

REST:
  POST /api/v1/stock/zero                   批量归零(写 adjust 流水)
  POST /api/v1/stock/counts/<id>/zero-all   盘点单内全表实盘数填 0(**不提交**)
  POST /api/v1/stock/<pid>/tracking         停用 / 纠错启用(⭐ A8 唯一入口)

⚠️ **业务逻辑全在 blueprints/stock_zeroing.py(服务层)**,
   本文件只做 HTTP 层:参数校验 → 调服务 → 返回 JSON / 渲染页面。
   事务、A1/A2/A4/A7/A8 契约都在服务层,蓝图不碰写库细节。

贯穿全局的约定:
  · **归零 / 停用 / 重新启用都会改账或改状态** → 一律要求已登录(A7)。
  · **归零强制填原因** —— 理由会原样写进每条 adjust 流水的 memo。
  · **重新启用只走盘点 / 归零** —— UI 上没有「直接重新启用」按钮(判据 5)。
  · **归零确认弹框要列全部受影响 SKU** —— 让人知道「这会把 N 个商品的库存清零」。
"""
from flask import (Blueprint, current_app, jsonify, render_template, request)

from models import ProductStock, StockCount, Warehouse
from models.audit import AuditLog
from models.products import ProductCategory

from blueprints._perm import Action, has
from blueprints.stock import (_fetch_stock_rows, _parse_stock_query,
                              _parse_tracking, _qs, _require_operator,
                              _require_session, _resolve_warehouse)
from blueprints.stock_zeroing import (ZeroError, parse_ids, set_tracking,
                                      zero_all_in_count, zero_products)

bp = Blueprint('stock_zero', __name__)
bp_api = Blueprint('stock_zero_api', __name__, url_prefix='/api/v1')

# 归零页默认只看「未启用」——
#   未启用的商品对外显示 0,归零它们 = 把「显示 0」明确成「真 0」,
#   这是库存刚上线时最常见的一批动作(货在库但从没盘过)。
DEFAULT_ONLY_TRACKING = '0'


# ── 参数解析 ──────────────────────────────────────────────────────
def _json_body():
    """取 JSON body;不是合法 JSON 就返回空 dict(由各端点自己判缺字段)。"""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


# ── 页面 ──────────────────────────────────────────────────────────
@bp.route('/stock-zero')
def stock_zero_page():
    """归零页 —— 勾商品 → 填原因 → 确认归零。

    ⚠️ 错误分支也必须把模板用到的每个变量都传全 ——
       Jinja2 的 Undefined **属性访问会抛 UndefinedError**,漏一个就 500 而不是 400。
    """
    args = request.args
    # 库存页「⭕ 归零所选」会把勾选的 id 带过来 → 归零页锁定这几行并默认勾上
    preselected = parse_ids(args.get('ids'))

    if 'only_tracking' in args:
        only_tracking = args.get('only_tracking')
    else:
        only_tracking = DEFAULT_ONLY_TRACKING
    if preselected:
        # ⭐ 带 id 过来时**强制看全部**:带过来的 SKU 可能处于任意启用状态,
        #    用默认的「仅看未启用」会把它们藏起来 → 用户到了页面「已选 0 个」,
        #    完全不知道发生了什么。而且它们可能不在当前分页里 —— 所以用
        #    product_ids 过滤把列表**锁定**成这几行,保证看得见、勾得上。
        only_tracking = ''

    try:
        warehouse = _resolve_warehouse(args.get('warehouse_id'))
        # 复用库存页那套查询解析(口径一处定义,不会分叉)。
        # ⚠️ 归零页默认「仅看未启用」,跟库存页默认「全部」不同 ——
        #    所以把 only_tracking **覆盖**传进去,而不是改 request.args。
        forced = _parse_tracking(only_tracking)
        params = _parse_stock_query(only_tracking=forced,
                                    product_ids=preselected or None)
    except ValueError as e:
        return render_template(
            'stock-zero.html', page_title='归零',
            error=str(e), warehouses=[], warehouses_count=0, warehouse=None,
            category_tree=[], rows=[], only_tracking=only_tracking, q='',
            category_id='', preselected=preselected,
            stats={'total': 0, 'tracking': 0,
                   'untracked': 0, 'with_stock': 0},
            stats_all={'total': 0, 'tracking': 0,
                       'untracked': 0, 'with_stock': 0},
            total=0, page=1, pages=1, page_size=100, qs=_qs), 400

    rows = _fetch_stock_rows(params)
    wid = int(warehouse['id'])
    stats = ProductStock.stats_by_warehouse(
        wid, only_tracking=params['only_tracking'],
        category_ids=params['category_ids'], q=params['q'])
    stats_all = ProductStock.stats_by_warehouse(wid)
    warehouses = Warehouse.list_all()

    return render_template(
        'stock-zero.html',
        page_title='归零',
        warehouses=warehouses,
        warehouses_count=len(warehouses),
        warehouse=warehouse,
        category_tree=ProductCategory.get_tree(),
        rows=rows,
        stats=stats,
        stats_all=stats_all,
        total=params['total'],
        page=params['page'],
        pages=params['pages'],
        page_size=params['page_size'],
        only_tracking=params['only_tracking'],
        q=params['q'] or '',
        category_id=args.get('category_id', ''),
        preselected=preselected,
        qs=_qs,
    )


# ── REST · 批量归零(7.1)───────────────────────────────────────────
@bp_api.route('/stock/zero', methods=['POST'])
def api_stock_zero():
    """批量归零 —— 余额清成 0 + 置为「已启用」(真 0),写 adjust 流水。

    ⭐ **A7**:必须已登录(操作人自动注入 audit_log + 流水)。
    ⭐ **A8**:归零**就是**启用入口之一。
    ⭐ 归零**强制填原因**。

    body: {warehouse_id, product_ids: [1,2,3], reason: '这批货清仓了'}
    """
    operator_id, operator_name = _require_operator()
    if operator_id is None:
        return jsonify({'success': False, 'error': '未登录,请先选择身份'}), 401
    # 2026-12-16 A 档:归零/启停 = 改账面数或改启用状态 → 文员/调度/仓管。
    if not has(Action.STOCK_POST):
        return jsonify({'success': False, 'error': '无权限执行库存改账'}), 403

    data = _json_body()
    product_ids = data.get('product_ids') or []
    if not isinstance(product_ids, (list, tuple)):
        return jsonify({'success': False, 'error': 'product_ids 必须是数组'}), 400
    if not product_ids:
        return jsonify({'success': False, 'error': '没有选中任何商品'}), 400

    try:
        warehouse = _resolve_warehouse(data.get('warehouse_id'))
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400

    try:
        result = zero_products(
            int(warehouse['id']), product_ids,
            reason=data.get('reason') or '',
            operator_id=operator_id, operator_name=operator_name,
        )
    except ZeroError as e:
        return jsonify({'success': False, 'error': e.message}), e.status
    except Exception:
        current_app.logger.exception('批量归零失败: warehouse=%s', warehouse['id'])
        return jsonify({'success': False,
                        'error': '归零失败,数据已回滚,请稍后重试'}), 500

    AuditLog.log('stock_zero', 'warehouse', int(warehouse['id']), detail={
        'zeroed': result['zeroed'],
        'skipped': result['skipped'],
        'total': result['total'],
        'reason': result['reason'],
        'occurred_at': result['occurred_at'],
        'products': [
            {'product_id': r['product_id'], 'product_code': r['product_code'],
             'product_name': r['product_name'],
             'old_quantity': r['old_quantity']}
            for r in result['rows']
        ],
    })
    result['success'] = True
    result['message'] = (
        f'已归零 {result["zeroed"]} 个商品'
        + (f',跳过 {result["skipped"]} 个(本来就是 0)' if result['skipped'] else '')
    )
    return jsonify(result)


# ── REST · 盘点单内全表归零(7.2)──────────────────────────────────
@bp_api.route('/stock/counts/<int:count_id>/zero-all', methods=['POST'])
def api_count_zero_all(count_id: int):
    """把盘点单内所有行的实盘数填 0(**不提交**)。

    ⚠️ 这一步**不过账** —— 单据还是「进行中」,填错了可以改。
       真正生效是点「提交盘点」。

    body: {}（不需要参数）
    """
    guard = _require_session()
    if guard:
        return guard

    count = StockCount.get_by_id(count_id)
    if not count:
        return jsonify({'success': False, 'error': '盘点单不存在'}), 404
    if count.get('status') != 'open':
        return jsonify({'success': False, 'error': '盘点单已提交,不能再改'}), 409

    try:
        result = zero_all_in_count(count_id)
    except ZeroError as e:
        return jsonify({'success': False, 'error': e.message}), e.status
    except Exception:
        current_app.logger.exception('全表归零填数失败: count=%s', count_id)
        return jsonify({'success': False, 'error': '操作失败,请稍后重试'}), 500

    result['success'] = True
    return jsonify(result)


# ── REST · 启用 / 停用(7.3 · ⭐ A8)───────────────────────────────
@bp_api.route('/stock/<int:product_id>/tracking', methods=['POST'])
def api_stock_tracking(product_id: int):
    """停用 / 重新启用库存计算。

    ⭐ **A8 唯一入口** —— 重新启用**只能**走盘点 / 归零:
      · `enable=false` → 停用:对外显示 0,内部累计保留,**不写流水**
      · `enable=true`  → 必须同时给 `actual_quantity`(实盘数),
                         余额按实盘数**重算**(不是停用期累计)← 判据 3 / 5
                         不给 → 400,提示走盘点单 / 归零

    body: {warehouse_id, enable: true|false, actual_quantity, reason}
    """
    operator_id, operator_name = _require_operator()
    if operator_id is None:
        return jsonify({'success': False, 'error': '未登录,请先选择身份'}), 401
    # 2026-12-16 A 档:归零/启停 = 改账面数或改启用状态 → 文员/调度/仓管。
    if not has(Action.STOCK_POST):
        return jsonify({'success': False, 'error': '无权限执行库存改账'}), 403

    data = _json_body()
    enable = data.get('enable')
    if not isinstance(enable, bool):
        return jsonify({'success': False,
                        'error': 'enable 必须是 true(启用)或 false(停用)'}), 400

    try:
        warehouse = _resolve_warehouse(data.get('warehouse_id'))
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400

    try:
        result = set_tracking(
            int(warehouse['id']), product_id, enable,
            actual_quantity=data.get('actual_quantity'),
            reason=data.get('reason') or '',
            operator_id=operator_id, operator_name=operator_name,
        )
    except ZeroError as e:
        return jsonify({'success': False, 'error': e.message}), e.status
    except Exception:
        current_app.logger.exception('启停失败: product=%s', product_id)
        return jsonify({'success': False,
                        'error': '操作失败,数据已回滚,请稍后重试'}), 500

    AuditLog.log(
        'stock_enable' if enable else 'stock_disable',
        'product', product_id,
        detail={
            'warehouse_id': int(warehouse['id']),
            'enable': enable,
            'changed': result['changed'],
            'quantity': result['quantity'],
            'internal_total': result['internal_total'],
            'reason': (data.get('reason') or '').strip(),
        })
    result['success'] = True
    return jsonify(result)
