"""商品管理蓝图。

包含：
- /product-units (页面 + CRUD)
- /product-categories (页面 + CRUD)
- /products (页面)
- /api/v1/products (RESTful JSON API)
"""
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from blueprints._perm import Action, has
from models import ProductUnit, ProductCategory, Product, Warehouse, ProductStock
from models.products import ProductConflictError

bp = Blueprint('products', __name__)


# ── 商品单位 ──────────────────────────────────────────────
@bp.route('/product-units')
def product_units():
    units = ProductUnit.get_all()
    return render_template('product-units.html', units=units, page_title='商品单位')


@bp.route('/product-units/add', methods=['POST'])
def product_units_add():
    name = request.form.get('product_name', '').strip()
    yards_str = request.form.get('yards_per_piece', '').strip()
    use_yard = request.form.get('is_usingyardforcounting') == '1'
    use_weight = request.form.get('is_usingweightforcounting') == '1'
    allowed_units_raw = request.form.get('allowed_units', '').strip()
    spec_kw = request.form.get('spec_keyword', '').strip() or None
    # 归一化 allowed_units:把「kg,斤」/「kg、斤」/「kg 斤」统一成 ['kg','斤']
    allowed_units_str = _normalize_allowed_units_str(allowed_units_raw) if use_weight else ''
    if name and yards_str:
        try:
            yards_val = int(round(float(yards_str) * 100))
            ProductUnit.create(name, yards_val, use_yard, spec_kw,
                               is_usingweightforcounting=use_weight,
                               allowed_units=allowed_units_str)
            label = f'{name}' + (f'（{spec_kw}）' if spec_kw else '')
            if use_weight:
                label += f' [按重量:{allowed_units_str or "(空)"}]'
            flash(f'已添加商品单位: {label}', 'success')
        except (ValueError, TypeError):
            flash('请输入有效的码数值', 'error')
    return redirect(url_for('products.product_units'))


@bp.route('/product-units/edit', methods=['POST'])
def product_units_edit():
    product_name = request.form.get('product_name', '')
    old_spec_kw = request.form.get('old_spec_keyword', '')
    old_spec_kw = old_spec_kw.strip() if old_spec_kw else None
    yards_str = request.form.get('yards_per_piece', '').strip()
    use_yard = request.form.get('is_usingyardforcounting') == '1'
    use_weight = request.form.get('is_usingweightforcounting') == '1'
    allowed_units_raw = request.form.get('allowed_units', '').strip()
    allowed_units_str = _normalize_allowed_units_str(allowed_units_raw) if use_weight else ''
    if product_name and yards_str:
        try:
            yards_val = int(round(float(yards_str) * 100))
            ProductUnit.update(product_name, yards_val, use_yard, old_spec_kw,
                               is_usingweightforcounting=use_weight,
                               allowed_units=allowed_units_str)
            flash(f'已更新 {product_name}', 'success')
        except (ValueError, TypeError):
            flash('请输入有效的码数值', 'error')
    return redirect(url_for('products.product_units'))


def _normalize_allowed_units_str(raw):
    """把 'kg,斤' / 'kg、斤' / 'kg 斤' 统一成 JSON '["kg","斤"]';空返回 ''"""
    if not raw:
        return ''
    import json as _json
    parts = [p.strip() for p in raw.replace('、', ',').replace(' ', ',').split(',') if p.strip()]
    if not parts:
        return ''
    return _json.dumps(parts, ensure_ascii=False)


@bp.route('/product-units/delete', methods=['POST'])
def product_units_delete():
    product_name = request.form.get('product_name', '')
    spec_keyword = request.form.get('spec_keyword', '')
    spec_keyword = spec_keyword.strip() if spec_keyword else None
    if product_name:
        ProductUnit.delete(product_name, spec_keyword)
        flash(f'已删除 {product_name}', 'success')
    return redirect(url_for('products.product_units'))


# ── 商品类型（分类） ──────────────────────────────────────────────
@bp.route('/product-categories')
def product_categories():
    tree = ProductCategory.get_tree()
    all_cats = ProductCategory.get_all()
    levels = ProductCategory.get_level_options()
    return render_template('product-categories.html',
                           tree=tree, all_cats=all_cats, levels=levels, page_title='商品类型')


@bp.route('/product-categories/add', methods=['POST'])
def product_categories_add():
    code = request.form.get('category_code', '').strip()
    name = request.form.get('category_name', '').strip()
    parent_id_str = request.form.get('parent_id', '').strip()
    level_str = request.form.get('level', '').strip()
    sort_order_str = request.form.get('sort_order', '0').strip()
    if not code or not name:
        flash('编码和名称不能为空', 'error')
        return redirect(url_for('products.product_categories'))
    parent_id = int(parent_id_str) if parent_id_str else None
    level = int(level_str) if level_str else 1
    sort_order = int(sort_order_str) if sort_order_str else 0
    ProductCategory.create(code, name, parent_id, level, sort_order)
    flash(f'已添加分类: {name}', 'success')
    return redirect(url_for('products.product_categories'))


@bp.route('/product-categories/edit/<int:category_id>', methods=['POST'])
def product_categories_edit(category_id):
    code = request.form.get('category_code', '').strip()
    name = request.form.get('category_name', '').strip()
    sort_order_str = request.form.get('sort_order', '0').strip()
    status_str = request.form.get('status', '1').strip()
    if not code or not name:
        flash('编码和名称不能为空', 'error')
        return redirect(url_for('products.product_categories'))
    ProductCategory.update(
        category_id,
        category_code=code,
        category_name=name,
        sort_order=int(sort_order_str) if sort_order_str else 0,
        status=int(status_str) if status_str else 1
    )
    flash(f'已更新分类: {name}', 'success')
    return redirect(url_for('products.product_categories'))


@bp.route('/product-categories/delete/<int:category_id>', methods=['POST'])
def product_categories_delete(category_id):
    cat = ProductCategory.get_by_id(category_id)
    if cat:
        ProductCategory.delete(category_id)
        flash(f'已删除分类及其子分类: {cat["category_name"]}', 'success')
    return redirect(url_for('products.product_categories'))


# ── 分类 API (RESTful v1) ──────────────────────────────────────────────
@bp.route('/api/v1/product-categories/<int:category_id>/children', methods=['GET'])
def api_v1_categories_children(category_id):
    """获取指定分类的直接子节点（JSON），用于分类树懒加载"""
    children = ProductCategory.get_children(category_id)
    # 每个子节点回复 has_children 标记（用于前端区分叶子/可展开）
    result = []
    for c in children:
        grandchildren = ProductCategory.get_children(c['id'])
        result.append({
            'id': c['id'],
            'category_code': c['category_code'],
            'category_name': c['category_name'],
            'level': c['level'],
            'parent_id': c['parent_id'],
            'has_children': len(grandchildren) > 0
        })
    return jsonify({'success': True, 'children': result})


# ── 产品管理 ──────────────────────────────────────────────
@bp.route('/products')
def products():
    """产品管理页面 — 只传前 2 层分类，更深层通过 API 懒加载"""
    roots = ProductCategory.get_children(None)  # 根节点们
    # 为每个根节点附带其子节点（即前 2 层）
    tree = []
    for r in roots:
        children = ProductCategory.get_children(r['id'])
        node = {
            'id': r['id'],
            'category_code': r['category_code'],
            'category_name': r['category_name'],
            'level': r['level'],
            'children': children,
            'has_children': len(children) > 0
        }
        # 为 level-2 节点标记是否有孙节点
        for c in node['children']:
            grandchildren = ProductCategory.get_children(c['id'])
            c['has_children'] = len(grandchildren) > 0
            c['children'] = []  # 不传，等前端懒加载
        tree.append(node)
    return render_template('products.html', categories=tree, page_title='产品管理')


def _attach_stock(products):
    """给产品列表补 `stock` / `is_tracking`（当前仓快照，阶段 8）。

    ⭐ `stock` = **对外显示值**：is_tracking=0（未启用）时恒为 0
       （未启用 ≠ 真 0 —— 与库存页口径一致）。
    ⭐ `is_tracking` = 1 已启用 / 0 未启用，前端据此置灰。
    """
    if not products:
        return products
    warehouse = Warehouse.get_default()
    smap = {}
    if warehouse:
        smap = ProductStock.stock_map(warehouse['id'],
                                       [p['product_id'] for p in products])
    for p in products:
        st = smap.get(int(p['product_id']))
        tracking = int(st['is_tracking']) if st else 0
        p['is_tracking'] = tracking
        p['stock'] = float(st['quantity']) if st and tracking else 0.0
        # ⭐ 阶段 8：把两个「已退役」的数量字段**从响应里摘掉** ——
        #    `SELECT p.*` 会把它们带出来；留着就等于「还在对外提供」，
        #    前端/第三方随时可能又用错。库里保留不用 ≠ API 还给。
        p.pop('stock_quantity', None)
        p.pop('aux_quantity', None)
    return products


# ── 产品 API (RESTful v1) ──────────────────────────────────────────────
@bp.route('/api/v1/products', methods=['GET'])
def api_v1_products_list():
    """按分类查询产品列表（**带当前仓的库存快照**，阶段 8）。

    ⭐ 每个商品多两个字段：
       `stock`       —— 对外显示值（is_tracking=0 时恒为 0，与库存页口径一致）
       `is_tracking` —— 1=已启用 0=未启用（前端据此置灰）

    ⚠️ 阶段 8 之前，这里返回的 `stock_quantity` 是**建档时从目录图抄的期初数**
       （且前端还错除了一个 100）—— 早就不是实时库存了，退役。
    """
    category_id = request.args.get('category_id', '').strip()
    if category_id:
        try:
            products = Product.get_by_category(int(category_id))
        except (ValueError, TypeError):
            return jsonify({'success': False, 'error': 'category_id 必须是整数'}), 400
    else:
        products = Product.get_all()
    # 2026-12-16 A 档:成本价(cost_price)是敏感字段 —— 只有文员/调度/仓管看得到。
    #   商品主数据本身(品名/规格/编号/库存)是业务公共信息 → **不拦整个列表**,
    #   只把成本价摘掉(否则低权限角色连选品都做不了)。
    if not has(Action.VIEW_COST_PRICE):
        products = [{k: v for k, v in p.items() if k != 'cost_price'}
                    for p in products]
    return jsonify({'success': True, 'products': _attach_stock(products),
                    'warehouse': Warehouse.get_default()})


@bp.route('/api/v1/products', methods=['POST'])
def api_v1_products_create():
    """创建产品 → 201"""
    # 2026-12-16 A 档:建档要写 cost_price → 文员/调度/仓管。
    if not has(Action.VIEW_COST_PRICE):
        return jsonify({'success': False, 'error': '无权限维护商品主数据'}), 403
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'error': '请求体不能为空'}), 400
    product_code = data.get('product_code', '').strip()
    product_name = data.get('product_name', '').strip()
    category_id = data.get('category_id')
    if not product_code or not product_name or not category_id:
        return jsonify({'success': False, 'error': '产品编号、品名和分类不能为空'}), 400
    try:
        product_id = Product.create(
            product_code=product_code,
            product_name=product_name,
            category_id=int(category_id),
            specification=data.get('specification', ''),
            model=data.get('model', ''),
            barcode=data.get('barcode', ''),
            cost_price=data.get('cost_price'),
            base_unit=data.get('base_unit', ''),
            aux_unit=data.get('aux_unit', ''),
            conversion_rate=data.get('conversion_rate', ''),
            preset_price=data.get('preset_price'),
            status=data.get('status', 1)
        )
        product = Product.get_by_id(product_id)
        return jsonify({'success': True, 'id': product_id,
                        'product': _attach_stock([product])[0]}), 201
    except ProductConflictError as e:
        # 「品名+规格」重复 / 编号重复 —— 400 + 人话,别把 sqlite 原文吐给用户
        return jsonify({'success': False, 'error': e.message}), 400
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@bp.route('/api/v1/products/<int:product_id>', methods=['PUT'])
def api_v1_products_update(product_id):
    """更新产品 → 200"""
    # 2026-12-16 A 档:更新可改 cost_price → 文员/调度/仓管。
    if not has(Action.VIEW_COST_PRICE):
        return jsonify({'success': False, 'error': '无权限维护商品主数据'}), 403
    product = Product.get_by_id(product_id)
    if not product:
        return jsonify({'success': False, 'error': '产品不存在'}), 404
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'error': '请求体不能为空'}), 400
    try:
        Product.update(product_id, data)
    except ProductConflictError as e:
        return jsonify({'success': False, 'error': e.message}), 400
    updated = Product.get_by_id(product_id)
    if not has(Action.VIEW_COST_PRICE):
        updated = {k: v for k, v in updated.items() if k != 'cost_price'}
    return jsonify({'success': True, 'product': _attach_stock([updated])[0]})


@bp.route('/api/v1/products/<int:product_id>', methods=['DELETE'])
def api_v1_products_delete(product_id):
    """删除产品 → 200"""
    # 2026-12-16 A 档:删主数据 = 改单据 → 文员/调度/仓管。
    if not has(Action.EDIT_ORDER):
        return jsonify({'success': False, 'error': '无权限删除商品'}), 403
    product = Product.get_by_id(product_id)
    if not product:
        return jsonify({'success': False, 'error': '产品不存在'}), 404
    Product.delete(product_id)
    return jsonify({'success': True})


# ── 件数换算 ──────────────────────────────────────────────
@bp.route('/piece-conversions')
def piece_conversions():
    """件数换算管理页面"""
    from models import PieceConversion
    conversions = PieceConversion.get_all()
    return render_template('piece-conversions.html',
                           conversions=conversions,
                           page_title='件数换算')


@bp.route('/piece-conversions/add', methods=['POST'])
def piece_conversions_add():
    from models import PieceConversion
    product_name = request.form.get('product_name', '').strip()
    units_str = request.form.get('units_per_piece', '').strip()
    target_unit = request.form.get('target_unit', '').strip()
    spec_kw = request.form.get('spec_keyword', '').strip() or None
    model = request.form.get('model', '').strip() or None
    if not product_name or not units_str or not target_unit:
        flash('商品名、每件单位数和目标单位不能为空', 'error')
        return redirect(url_for('products.piece_conversions'))
    try:
        units_val = float(units_str)
        PieceConversion.create(product_name, units_val, target_unit, spec_kw, model)
        label = f'{product_name}' + (f'（{spec_kw}）' if spec_kw else '')
        flash(f'已添加件数换算: {label}（1件={units_val}{target_unit}）', 'success')
    except (ValueError, TypeError):
        flash('请输入有效的每件单位数', 'error')
    return redirect(url_for('products.piece_conversions'))


@bp.route('/piece-conversions/edit/<int:id>', methods=['POST'])
def piece_conversions_edit(id):
    from models import PieceConversion
    units_str = request.form.get('units_per_piece', '').strip()
    target_unit = request.form.get('target_unit', '').strip()
    if not units_str or not target_unit:
        flash('每件单位数和目标单位不能为空', 'error')
        return redirect(url_for('products.piece_conversions'))
    try:
        units_val = float(units_str)
        PieceConversion.update(id,
                               units_per_piece=units_val,
                               target_unit=target_unit,
                               product_name=request.form.get('product_name', '').strip(),
                               spec_keyword=request.form.get('spec_keyword', '').strip() or None,
                               model=request.form.get('model', '').strip() or None)
        flash(f'已更新件数换算 #{id}', 'success')
    except (ValueError, TypeError):
        flash('请输入有效的每件单位数', 'error')
    return redirect(url_for('products.piece_conversions'))


@bp.route('/piece-conversions/delete/<int:id>', methods=['POST'])
def piece_conversions_delete(id):
    from models import PieceConversion
    PieceConversion.delete(id)
    flash(f'已删除件数换算 #{id}', 'success')
    return redirect(url_for('products.piece_conversions'))
