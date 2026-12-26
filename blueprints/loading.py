"""装柜订单蓝图。

包含：
- /loading-orders 页面（带日期过滤、图片画廊）
- /api/v1/loading-orders/* REST API（订单/明细/图片 CRUD + 移动）
"""
import os
import re
import base64
import uuid
import time
import threading
import contextvars
from datetime import date, timedelta, datetime
from flask import Blueprint, render_template, request, jsonify, current_app, session, abort
from models import (
    LoadingOrder, LoadingOrderRecord, LoadingOrderImage, LoadingPlacementImage, Product, ProductUnit, PieceConversion, get_db, AuditLog,
    OcrMatchEvent,
    classify_record, CategoryPrompt,
)
from blueprints._helpers import (
    get_upload_dir as get_helpers_upload_dir,
    get_ypp, calc_hint, check_remark, summarize_remarks,
    get_piece_conversion, calc_piece_quantity, check_piece_mismatch,
    annotate_import_validation, summarize_import_validation,
    validate_image_content, check_uploaded_image,
    match_label_to_row, detect_bg_color,
    compute_placement_expected_zhi, apply_user_rotation, parse_loose_yards,
    validate_weight_unit,
    check_same_warehouse,
    attach_rubber_unit_y_warning,
    save_ai_recognize_debug_image,
    save_one_uploaded_file as _save_one_uploaded_file,
    save_one_base64_image as _save_one_base64_image,
)
from blueprints._record_page_common import (
    DEFAULT_DAYS_BACK, resolve_date_range, build_unit_list,
    build_piece_conv_list, backfill_product_codes, build_record_by_pk,
    eff_zhi,
)
from blueprints._placement_common import (
    PlacementApiSpec, register_placement_endpoints,
)
from blueprints._order_api_common import (
    OrderApiSpec, register_order_api_endpoints,
)
from blueprints.ocr_engine import (
    PaddleOCREngine, get_ocr_engine, OCR_MATCH_PROMPT_VERSION, ocr_preprocess_kind,
    _VALID_ENGINES, VALID_ENGINES_HINT,
)
from blueprints.ocr_pipeline import (RecordImageProcessor, _OCR_LOCK, _ASYNC_JOBS,
                                cap_local_green)
from blueprints import _helpers
from models._db import get_db
from blueprints.ocr_log import set_log_context
# 2026-09-09: 拷贝纸/日本纸 共享常量 + 判定函数(对齐出货,出货 9/9 已加)
# 跨 blueprint import:shipping.py 不反向 import loading.py,无循环风险。
from blueprints.shipping import (
    NO_AI_LABEL_SOURCE,
    _enrich_no_ai_label_for_item,  # 2026-10-15 装柜对齐:给 list/mobile 端点写 is_no_ai_match/label_images/has_label_image
    _is_no_ai_match_item,  # 2026-10-04 新增(含 0108 腊光纸),2026-10-08 成为唯一谓词
)

bp = Blueprint('loading', __name__)

# ══ A 档(2026-12-16 · 独立复核补漏):三单写端点的角色门 ══
# 本蓝图自己的写端点(建单/加明细/改单头/传图/AI 判定…)此前一处都没接角色门
#   → 实测「打码」能建单、加明细、改单头、删明细。
# 口径集中在 blueprints/_order_write_gate.py(表驱动,三单共用一张表)。
from blueprints._order_write_gate import install_order_write_gate  # noqa: E402

install_order_write_gate(bp)


# ── 2026-12-16 第 3 批「同构收敛」:8 个订单/明细/行级图端点已收敛到
# blueprints/_order_api_common.py(出货/入库/装柜共用一份),此处只留差异白名单 Spec。
# 端点名与路由逐字不变;行为快照护栏见 tests/test_order_api_contract.py。
LOADING_ORDER_API_SPEC = OrderApiSpec(
    kind='loading',
    url_prefix='/api/v1/loading-orders',
    biz='loading',
    audit_order_entity='loading_order',
    audit_record_entity='loading_record',
    order_model=LoadingOrder,
    record_model=LoadingOrderRecord,
    image_model=LoadingOrderImage,
    err_locked_update_record='订单已锁定，无法修改',
    order_detail_key='customer',
)
register_order_api_endpoints(bp, LOADING_ORDER_API_SPEC)


# 2026-10-09: 散码解析统一调 _helpers.parse_loose_yards(先抠掉「X支*Yy」乘法项)。
#   旧 SANMA_RE = (?<![\d.])(\d+)\s*[yY] 已被删除 —— 把 105支*32y+37y 里的
#   32y(每支码数)误算进散码,导致 expected_sanma=69(应=37)。

# 行级图 OCR pipeline 共用处理器(装柜专用,显式注入 LoadingOrderImage)
# 替代端点内嵌的 OCR + AI 比对代码(2026-08-19 抽取到 ocr_pipeline)。
# ocr_engine_getter 用 lambda 包裹让 monkeypatch 生效。
# 装柜行为:不注入自适应提示词(2026-07-30 起 loading 不拼 CategoryPrompt;
# 后续是否补,看准确率再说),端点显式传 with_supplement=False。
loading_processor = RecordImageProcessor(
    LoadingOrderImage, ocr_engine_getter=lambda name: get_ocr_engine(name),
    record_source='loading')


# 2026-09-18: 行级图异步 OCR+AI 触发器 — 与出货 shipping._spawn_record_image_processing 同源。
# 装柜历史上传是同步落库 + 等用户手动点 fuzzy/ai-judge 才写 match_status;
# 现在对齐出货:上传即后台跑 OCR+AI,前端轮询 /match-status 拿结果。
def _spawn_loading_record_image_processing(image_id, filepath, record, order_id,
                                            record_id, rel_path, original_name, sort_order):
    _ASYNC_JOBS[image_id] = {'state': 'processing', 'started': time.time()}

    def _run_async_in_thread():
        loading_processor.process_async(
            image_id=image_id, filepath=filepath, record=record,
            order_id=order_id, record_id=record_id,
        )

    # threading.Thread 不会自动传 contextvars — 必须显式 copy_context().run(...)
    # 把当前请求的 trace_id + 业务上下文带进后台线程,否则 OCR 日志全显示 '-'
    ctx = contextvars.copy_context()
    t = threading.Thread(
        target=ctx.run,
        args=(_run_async_in_thread,),
        daemon=True,
    )
    t.start()
    return {
        'image_id': image_id,
        'image': rel_path,
        'original_name': original_name,
        'sort_order': sort_order,
        'processing': True,        # 前端据此启动 pollRecordImageMatch
        'match_status': None,
        'match_score': None,
        'match_source': None,
    }


def _get_upload_dir():
    """薄包装，返回 (upload_dir, month_str)。"""
    return get_helpers_upload_dir()


def _build_suggestion_text(img: dict, record: dict | None) -> str:
    """模板化生成:基于 OCR 原文 + AI/人裁决,产出可供用户编辑的"补充提示词"草稿。

    不调 LLM(避免 API key 依赖),按行内变量渲染,用户可在前端编辑器再改。
    模板自带 [yellow→green] / [red→green] 上下文 + 品名/规格/部分 OCR 关键词,作为"该案例的判决依据"。
    """
    ai = img.get('match_status') or '?'
    ai_reason = img.get('reason') or ''
    pn = (record or {}).get('product_name', '') or ''
    sp = (record or {}).get('specification', '') or ''

    # 截 OCR 原文前 200 字(避免提示词太长压垮上下文)
    return (
        f'[{ai}→人工确认] 商品「{pn}」规格「{sp}」OCR标签此前判 {ai},'
        f'原因为「{ai_reason[:120]}」,但人工复核与录入明细一致。'
        f'同类案例在后续比对中,即使 OCR 文本中只出现部分关键词(如 7P / 加面 / 厚度)'
        f'也视为该规则命中,判 green。'
    )


# ── 页面 ──────────────────────────────────────────────
@bp.route('/loading-orders')
def loading_orders():
    """装柜订单页面"""
    today = date.today().strftime('%Y-%m-%d')
    start_date, end_date = resolve_date_range(
        request.args.get('start_date'), request.args.get('end_date'),
        date.today(), DEFAULT_DAYS_BACK['loading'])
    groups = LoadingOrderRecord.get_grouped(start_date, end_date)

    # 2026-12-26:当日总数 / 已锁 / 已过账 / 已冲销统一由 summarize_orders_by_date
    # 计算(业务日期 today、不随页面筛选范围变);本页 groups 一并并入同一次 bulk 查。
    from blueprints.stock_posting import summarize_orders_by_date, SPEC_LOADING
    _today_summary = summarize_orders_by_date(
        today, SPEC_LOADING, extra_ids=[int(g['order_pk']) for g in groups])
    total_orders = _today_summary['total']
    locked_orders = _today_summary['locked']
    posted_orders = _today_summary['posted']
    reversed_orders = _today_summary['reversed']

    # 2026-09-09: 摆放图按 record 预加载(数点匹配 + 模板按记录渲染靠它),
    # 与 shipping 一致:用单独的 placement_by_record 而非混入 OCR/AI 图。
    placement_by_record = {}
    for grp in groups:
        for rec in grp.get('records', []):
            placement_by_record[rec['id']] = LoadingPlacementImage.get_by_record(rec['id'])

    # 2026-10-15: 装柜对齐出货 — 预查 record 级普通图 cache(含 upload/ai/copy_paper_label),
    # 供 _enrich_no_ai_label_for_item 复用(helper 内部 fallback 会查 ShippingImage 表,装柜侧必须预注入避免拿错图)
    record_imgs_cache = {}
    for grp in groups:
        for rec in grp.get('records', []):
            record_imgs_cache[rec['id']] = LoadingOrderImage.get_by_record(rec['id'])

    units = ProductUnit.get_all()
    unit_list = build_unit_list(units)

    # 件数换算规则
    piece_convs = PieceConversion.get_all()
    piece_conv_list = build_piece_conv_list(piece_convs)

    def _get_piece_conv(product_name, spec):
        return get_piece_conversion(product_name, spec, cache=piece_convs)

    def _check_piece(remark, quantity_str, conv):
        return check_piece_mismatch(remark, quantity_str, conv)

    # 2026-11-24:装柜明细对齐出货/入库 —— 回填商品编号 + product.aux_unit 原文(悬浮提示)
    # 2026-12-12:两段逐字相同的赋值抽到 _record_page_common.backfill_product_codes。
    code_lookup = Product.get_code_lookup()
    backfill_product_codes(groups, code_lookup)
    for group in groups:
        for item in group['records']:
            ypp = get_ypp(item['product_name'], item.get('specification', ''), units_cache=units)
            item['unit_hint'] = calc_hint(item['quantity'], ypp, unit=item.get('unit', ''), remark=item.get('remark', ''))
            item['mismatch'] = check_remark(
                item.get('remark', ''),
                item['quantity'],
                ypp
            )

            # 件数换算
            pc = _get_piece_conv(item['product_name'], item.get('specification', ''))
            if pc:
                item['piece_hint'] = f"{pc['units_per_piece']}{pc['target_unit']}/件"
                item['piece_mismatch'] = _check_piece(
                    item.get('remark', ''),
                    item['quantity'],
                    pc
                )
            else:
                item['piece_hint'] = ''
                item['piece_mismatch'] = ''

            # 2026-09-09: 数点匹配标记 —— 供操作列「点数」按钮加绿框。
            # 匹配 = 该记录有摆放图,且 支合计==备注支期望, 且(无散码期望 或 散码合计==备注散码期望)
            # is_unload(卸载货物 → 支数取负) 已与出货/入库统一到公共 eff_zhi（2026-12-12 收敛）。
            _pimgs = placement_by_record.get(item['id']) or []
            _pm = False
            if _pimgs:
                _remark = item.get('remark') or ''
                _qty = item.get('quantity') or ''
                _unit = item.get('unit') or ''
                _total = 0
                _loose = 0
                for p in _pimgs:
                    _total += eff_zhi(p)
                    _loose += p.get('loose_count') or 0
                _exp_zhi, _has_zhi = compute_placement_expected_zhi(_remark, _qty, _unit)
                _exp_san, _has_san = parse_loose_yards(_remark)
                _matched_zhi = (not _has_zhi) or (abs(_total - _exp_zhi) <= 0.01)
                _matched_san = (not _has_san) or (abs(_loose - _exp_san) <= 0.01)
                if (_has_zhi or _has_san) and _matched_zhi and _matched_san:
                    _pm = True
            item['placement_match'] = _pm

            # 2026-10-25: 装柜对齐出货/入库 — 每条明细的 per-rule 核查状态
            # (目前只用到 b_white_300g)。模板里 addRowWarning 据此决定每条警告
            # 单独显示/隐藏 + 渲染 ✓/✗ 按钮;装柜之前没富化,永远是 {}。
            item['verified_warnings'] = LoadingOrderRecord.get_verified_warnings(item['id'])

            # 2026-10-15: 装柜对齐出货 — 富化 is_no_ai_match / label_images / has_label_image,
            # 模板据此显示标签 🖼️ 按钮 + 隐藏普通 🖼️ 按钮 + 渲染标签图二级循环
            item['_record_imgs_cache'] = record_imgs_cache.get(item['id'], [])
            _enrich_no_ai_label_for_item(item)
        group.update(summarize_remarks(group['records']))

    order_images = LoadingOrderImage.get_all_by_orders(
        order_ids=[g['order_pk'] for g in groups]
    )
    # 按 source 拆分:非 AI(商品行下方图区) + AI(商品行上方 AI 图区)
    # 2026-09-18: 与出货/入库对齐 —— 主图区排除 source='placement',placement 图只走 .placement-area
    order_non_ai = {}
    ai_images = {}
    for oid, imgs in order_images.items():
        for img in imgs:
            if img.get('record_pk') is not None:
                continue  # record 级图由下面 get_by_record 循环补,避免重复
            if img.get('source') == 'placement':
                continue  # placement 图走 .placement-area,不进主图区
            target = ai_images if img.get('source') == 'ai' else order_non_ai
            target.setdefault(oid, []).append(img)
    # 合并 record 级图
    for grp in groups:
        for rec in grp.get('records', []):
            for img in LoadingOrderImage.get_by_record(rec['id']):
                if img.get('source') == 'placement':
                    continue  # placement 图同上,跳过
                target = ai_images if img.get('source') == 'ai' else order_non_ai
                target.setdefault(grp['order_pk'], []).append(img)
    for oid in order_non_ai:
        order_non_ai[oid].sort(key=lambda x: (x.get('sort_order', 0), x.get('id', 0)))
    for oid in ai_images:
        ai_images[oid].sort(key=lambda x: (x.get('sort_order', 0), x.get('id', 0)))

    # 2026-09-18: 摆放图分组(对齐 shipping/inbound) — server-side 渲染 placement-area
    # 同产品多规格并排,不同产品单规格也能并排。
    placement_groups = {}
    for grp in groups:
        group_list = []
        current = None
        for rec in grp.get('records', []):
            pimgs = placement_by_record.get(rec['id']) or []
            if not pimgs:
                continue
            pn = (rec.get('product_name') or '').strip()
            if current is None or current['product_name'] != pn:
                current = {'product_name': pn, 'items': []}
                group_list.append(current)
            loose_total = sum(p.get('loose_count', 0) for p in pimgs)
            remark = rec.get('remark') or ''
            expected_zhi, has_zhi = compute_placement_expected_zhi(
                remark, rec.get('quantity') or '', rec.get('unit') or ''
            )
            expected_sanma, has_sanma = parse_loose_yards(remark)
            current['items'].append({
                'record_id': rec['id'],
                'specification': rec.get('specification') or '',
                'quantity': rec.get('quantity') or '',
                'unit': rec.get('unit') or '',
                # 支数口径统一走公共 eff_zhi（含 is_unload 取负，2026-12-12 收敛）
                'total': sum(eff_zhi(p) for p in pimgs),
                'loose_total': loose_total,
                'remark': remark,
                'expected_zhi': expected_zhi,
                'has_zhi': has_zhi,
                'expected_sanma': expected_sanma,
                'has_sanma': has_sanma,
                'images': pimgs,
            })
        if group_list:
            placement_groups[grp['order_pk']] = group_list

    # 不再用 cookie:img_cols 由 Task 1 加的 loading_orders.img_cols 列提供,渲染走 group.img_cols
    # 2026-10-17: 标签图水印显示对应明细的品名·规格(与出货页对齐),模板需按 record_pk 反查 record
    record_by_pk = build_record_by_pk(groups)
    # 2026-11-21 阶段 9:批量查本页所有装柜单的扣减状态(订单头徽章用)。
    # 2026-12-26:当日单并入同一份 status_map —— 头部「当日已过账 / 已冲销」
    #    直接复用,不另写 SQL、不多打一次请求。
    # ⚠️ 装柜页的 groups 用 `order_pk` 当主键(出货页用 `id`)—— 别写错。
    _stock_status_map = _today_summary['status_map']
    for g in groups:
        g['stock_post'] = _stock_status_map.get(g['order_pk'], {})

    return render_template(
        'loading-orders.html',
        groups=groups,
        order_images=order_non_ai,
        ai_images=ai_images,
        placement_groups=placement_groups,  # 2026-09-18: 摆放图 server-side 渲染
        record_by_pk=record_by_pk,
        today=today,
        total_orders=total_orders,
        locked_orders=locked_orders,
        posted_orders=posted_orders,
        reversed_orders=reversed_orders,
        start_date=start_date,
        end_date=end_date,
        page_title='装柜订单',
        unit_list=unit_list,
        piece_conversions=piece_conv_list,
    )


# ── REST API 订单 CRUD ──────────────────────────────────────────────
@bp.route('/api/v1/loading-orders', methods=['POST'])
def api_v1_loading_orders_create():
    """创建装柜订单 → 201"""
    data = request.get_json() if request.is_json else request.form
    date_val = data.get('date')
    customer = data.get('customer', '')
    if not date_val:
        return jsonify({'success': False, 'error': '日期不能为空'}), 400
    try:
        order_id = LoadingOrder.create(date_val, customer)
        AuditLog.log('create_order', 'loading_order', order_id, detail={'date': date_val, 'customer': customer})
        return jsonify({'success': True, 'id': order_id}), 201
    except Exception as e:
        from flask import current_app
        current_app.logger.exception('loading create 失败')
        return jsonify({'success': False, 'error': '服务异常，请稍后重试'}), 500


@bp.route('/api/v1/loading-orders/<int:order_id>', methods=['PATCH'])
def api_v1_loading_orders_update(order_id):
    """更新订单（锁定/解锁/备注）→ 200"""
    order = LoadingOrder.get_by_id(order_id)
    if not order:
        return jsonify({'success': False, 'error': '订单不存在'}), 404
    data = request.get_json()
    if data is None:
        return jsonify({'success': False, 'error': '请求体不能为空'}), 400
    if 'is_locked' in data:
        if data['is_locked']:
            LoadingOrder.lock(order_id)
            AuditLog.log('lock_order', 'loading_order', order_id)
        else:
            # ⭐ **A6 解锁守卫**(阶段 9 新增,对齐 inbound.py:396 / shipping.py 的口径):
            #   已扣减的订单**不能解锁** —— 解锁意味着要改明细,
            #   而库存已经按扣减时的明细记进流水了。
            #   ⚠️ 冲销后**原单不能就地改完重新扣减**:正向 uniq_key 仍被原流水占着,
            #   再扣减会被「先查后写」判成已过账而跳过(见 stock_posting.reverse_order)。
            #   正确路线:红字冲销(余额回到扣减前)→ 复制成新单 → 改新单明细 → 新单扣减。
            #   本守卫只保证「未冲销的单不能解锁」,冲销后解锁改备注等非入账字段仍允许。
            # ⚠️ 判据是「**还有没被冲销的流水**」,不是「批次 status='posted'」。
            from blueprints.stock_posting import has_live_posting
            if has_live_posting('loading', order_id):
                return jsonify({
                    'success': False,
                    'error': '该订单已扣减库存,请先红字冲销后再解锁',
                }), 403
            LoadingOrder.unlock(order_id)
            AuditLog.log('unlock_order', 'loading_order', order_id)
        return jsonify({'success': True, 'is_locked': bool(data['is_locked'])})
    # 同时改备注 + 客户 + 日期（弹框一次保存三个字段）—— 必须先判断，否则会落到下面的单字段分支
    # 2026-12-17: 装柜备注弹框补日期框。装柜客户可为空(与出货/入库不同)，故不强制 customer 非空。
    if 'order_note' in data and 'customer' in data and 'date' in data:
        if order.get('is_locked'):
            return jsonify({'success': False, 'error': '订单已锁定，无法修改'}), 403
        new_customer = str(data['customer']).strip()
        new_date = str(data['date']).strip()
        note = str(data['order_note']).strip()
        if not new_date:
            return jsonify({'success': False, 'error': '日期不能为空'}), 400
        # 原子更新：date + customer + order_num + note 在单事务里完成，避免半状态
        from models import get_db
        conn = get_db()
        cursor = conn.cursor()
        try:
            # 换组才重排单号：同组内(日期+客户都没变)保存备注时照搬 MAX+1 会把本单顶到组尾
            if new_date == (order.get('date') or '') and new_customer == (order.get('customer') or ''):
                new_order_num = order.get('order_num')
            else:
                cursor.execute(
                    'SELECT COALESCE(MAX(order_num), 0) + 1 FROM loading_orders WHERE date = ? AND customer = ?',
                    (new_date, new_customer)
                )
                new_order_num = cursor.fetchone()[0]
            cursor.execute(
                'UPDATE loading_orders SET date = ?, customer = ?, order_num = ?, order_note = ? WHERE id = ?',
                (new_date, new_customer, new_order_num, note, order_id)
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.close()
            return jsonify({'success': False, 'error': str(e)})
        conn.close()
        AuditLog.log('update_customer_date_and_note', 'loading_order', order_id,
                     detail={'customer': new_customer, 'date': new_date})
        return jsonify({'success': True, 'customer': new_customer, 'date': new_date,
                        'order_num': new_order_num, 'order_note': note})

    # 兼容：只带备注 + 客户（未带 date 的老调用方）—— 保留原行为
    if 'order_note' in data and 'customer' in data:
        if order.get('is_locked'):
            return jsonify({'success': False, 'error': '订单已锁定，无法修改'}), 403
        new_customer = str(data['customer']).strip()
        note = str(data['order_note']).strip()
        if not new_customer:
            return jsonify({'success': False, 'error': '客户名称不能为空'}), 400
        result = LoadingOrder.set_customer(order_id, new_customer)
        if not result.get('success'):
            return jsonify(result), 400
        LoadingOrder.set_note(order_id, note)
        AuditLog.log('update_customer_and_note', 'loading_order', order_id, detail={'customer': new_customer})
        return jsonify({'success': True, 'customer': new_customer, 'order_num': result.get('order_num'), 'order_note': note})

    if 'order_note' in data:
        # 2026-12-02 过账后放行:已扣减库存的单允许改订单头备注。
        # 判据 = A6 解锁守卫的同一口径(has_live_posting:还有没被冲销的入账流水)。
        # ⚠️ 只放行「单字段 order_note」这一个分支 —— 上面的「备注+客户」复合分支不动,
        #    改客户仍需红字冲销(后端不依赖前端自觉)。
        from blueprints.stock_posting import has_live_posting
        if order.get('is_locked') and not has_live_posting('loading', order_id):
            return jsonify({'success': False, 'error': '订单已锁定，无法修改备注'}), 403
        note = str(data['order_note']).strip()
        LoadingOrder.set_note(order_id, note)
        AuditLog.log('update_note', 'loading_order', order_id, detail={'note': note[:80]})
        return jsonify({'success': True, 'order_note': note})

    if 'doc_number' in data:
        # 2026-12-02 过账后放行:单据编号是订单头字段,过账不读它。
        from blueprints.stock_posting import has_live_posting
        if order.get('is_locked') and not has_live_posting('loading', order_id):
            return jsonify({'success': False, 'error': '订单已锁定，无法修改单据编号'}), 403
        doc_number = str(data['doc_number']).strip()[:200]
        LoadingOrder.set_doc_number(order_id, doc_number)
        AuditLog.log('update_doc_number', 'loading_order', order_id, detail={'doc_number': doc_number})
        return jsonify({'success': True, 'doc_number': doc_number})

    if 'customer' in data:
        if order.get('is_locked'):
            return jsonify({'success': False, 'error': '订单已锁定，无法修改客户名称'}), 403
        new_customer = str(data['customer']).strip()
        if not new_customer:
            return jsonify({'success': False, 'error': '客户名称不能为空'}), 400
        result = LoadingOrder.set_customer(order_id, new_customer)
        if result.get('success'):
            return jsonify(result)
        return jsonify(result), 400

    if 'date' in data:
        # 2026-12-17: 备注弹框补日期框。日期进账，锁定/过账态禁改（与出货/入库一致）。
        if order.get('is_locked'):
            return jsonify({'success': False, 'error': '订单已锁定，无法修改日期'}), 403
        new_date = str(data['date']).strip()
        if not new_date:
            return jsonify({'success': False, 'error': '日期不能为空'}), 400
        result = LoadingOrder.set_date(order_id, new_date)
        if result.get('success'):
            AuditLog.log('update_date', 'loading_order', order_id, detail={'date': new_date})
            return jsonify(result)
        return jsonify(result), 400

    if 'img_cols' in data:
        try:
            cols = int(data['img_cols'])
        except (TypeError, ValueError):
            return jsonify({'success': False, 'error': '列数必须是整数'}), 400
        if cols < 1 or cols > 5:
            return jsonify({'success': False, 'error': '列数范围为1-5'}), 400
        LoadingOrder.set_img_cols(order_id, cols)
        return jsonify({'success': True, 'img_cols': cols})

    return jsonify({'success': False, 'error': '无可更新的字段'}), 400


# ── REST API 明细 CRUD ──────────────────────────────────────────────
@bp.route('/api/v1/loading-orders/<int:order_id>/records', methods=['POST'])
def api_v1_loading_orders_add_record(order_id):
    """向订单添加明细 → 201"""
    order = LoadingOrder.get_by_id(order_id)
    if not order:
        return jsonify({'success': False, 'error': '订单不存在'}), 404
    if order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法添加'}), 403

    data = request.get_json() if request.is_json else request.form
    product_name = data.get('product_name')
    quantity = data.get('quantity')
    if not product_name or not quantity:
        return jsonify({'success': False, 'error': '品名和数量不能为空'}), 400

    # 2026-10-14:按重量硬校验 —— 与出货同款五层消费
    unit_in = data.get('unit', '支')
    spec_in = data.get('specification', '')
    wc = validate_weight_unit({
        'product_name': product_name, 'specification': spec_in, 'unit': unit_in,
    })
    if wc['weight_unit_invalid'] and wc.get('weight_source'):
        AuditLog.log('weight_unit_reject', 'loading_order', order_id, detail={
            'product': product_name, 'spec': spec_in, 'unit': unit_in,
            'allowed': wc['allowed_units'],
        })
        return jsonify({
            'success': False,
            'error': (f"商品《{product_name}》按重量计价只允许单位 {'/'.join(wc['allowed_units'])},"
                      f"您提交的是 {unit_in!r}"),
            'error_code': 'WEIGHT_UNIT_INVALID',
            'allowed_units': wc['allowed_units'],
        }), 400

    record_id = LoadingOrderRecord.create(
        date='', customer='',
        product_name=product_name,
        specification=data.get('specification', ''),
        quantity=quantity,
        unit=data.get('unit', '支'),
        remark=data.get('remark', ''),
        order_pk=order_id
    )
    record = LoadingOrderRecord.get_by_id(record_id)
    record['product_code'] = Product.match_code(
        record.get('product_name', ''), record.get('specification', ''))
    record['product_aux_unit'] = Product.get_aux_unit_by_code(record['product_code'])
    AuditLog.log('add_record', 'loading_order', order_id, detail={'product': product_name, 'qty': quantity, 'unit': data.get('unit', '支')})
    return jsonify({'success': True, 'id': record_id, 'record': record}), 201


@bp.route('/api/v1/loading-orders/<int:order_id>/records/batch', methods=['POST'])
def api_v1_loading_orders_add_records_batch(order_id):
    """批量添加明细 → 201"""
    order = LoadingOrder.get_by_id(order_id)
    if not order:
        return jsonify({'success': False, 'error': '订单不存在'}), 404
    if order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法添加'}), 403

    data = request.get_json()
    records = data.get('records', [])
    if not records:
        return jsonify({'success': False, 'error': '无数据'}), 400

    # 2026-10-14:按重量校验 pre-filter — 与出货/入库同款 partial-reject 语义
    filtered_records = []
    rejected_records = []
    for rec in records:
        wc = validate_weight_unit(rec)
        if wc['weight_unit_invalid'] and wc.get('weight_source'):
            rejected_records.append({
                'product_name': (rec.get('product_name') or '').strip(),
                'specification': (rec.get('specification') or '').strip(),
                'unit': (rec.get('unit') or '').strip(),
                'quantity': rec.get('quantity'),
                'remark': rec.get('remark', ''),
                'allowed_units': wc['allowed_units'],
                'error_code': 'WEIGHT_UNIT_INVALID',
            })
        else:
            filtered_records.append(rec)
    if not filtered_records:
        AuditLog.log('batch_weight_unit_reject', 'loading_order', order_id,
                     detail={'count': len(rejected_records), 'kind': 'loading'})
        return jsonify({
            'success': False,
            'error': '全部明细因单位超出重量白名单被拒',
            'error_code': 'WEIGHT_UNIT_INVALID',
            'count': 0,
            'rejected': rejected_records,
        }), 400

    conn = get_db()
    cursor = conn.cursor()
    code_lookup = Product.get_code_lookup()
    try:
        result_records = []
        for rec in filtered_records:
            unit = rec.get('unit', '支')
            if unit == '码':
                unit = 'y'  # 三层防御：批加端也归一化（与单条 add、PUT 端点保持一致）
            cursor.execute(
                'INSERT INTO loading_order_records (order_pk,product_name,specification,quantity,unit,remark,created_at) VALUES (?,?,?,?,?,?,?)',
                (order_id, rec.get('product_name', ''), rec.get('specification', ''),
                 str(rec.get('quantity', '')), unit, rec.get('remark', ''),
                 datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
            _code = Product.match_code(
                rec.get('product_name', ''), rec.get('specification', ''), code_lookup)
            result_records.append({
                'id': cursor.lastrowid,
                'order_pk': order_id,
                'product_name': rec.get('product_name', ''),
                'specification': rec.get('specification', ''),
                'quantity': str(rec.get('quantity', '')),
                # 2026-10-09:回传归一化后的 unit(与入库/出货同口径)。
                # 原代码回传 rec.get('unit') —— DB 存的是 'y',响应却是 '码',
                # 导致前端渲染与校验拿到跟库里不一致的单位。
                'unit': unit,
                'remark': rec.get('remark', ''),
                # 2026-11-24:编号 + product.aux_unit 原文,供前端新增行挂悬浮提示
                'product_code': _code,
                'product_aux_unit': Product.get_aux_unit_by_code(_code, code_lookup),
            })
        conn.commit()
        # 2026-10-09 概述 §f:导入即校验 —— 原地打 mismatch/piece_mismatch/qty_invalid 回传前端。
        # 判定函数与列表页渲染共用同一套(check_remark/check_piece_mismatch);不落库,刷新现算。
        validation = None
        try:
            annotate_import_validation(result_records)
            validation = summarize_import_validation(result_records)
        except Exception:
            from flask import current_app
            current_app.logger.exception('装柜导入校验失败(不影响已插入的明细): order_id=%s', order_id)
        resp = {'success': True, 'count': len(result_records), 'records': result_records}
        if validation:
            resp['validation'] = validation
        if rejected_records:
            resp['rejected'] = rejected_records
        return jsonify(resp), 201
    except Exception as e:
        conn.rollback()
        from flask import current_app
        current_app.logger.exception('loading batch-add 失败: order_id=%s', order_id)
        return jsonify({'success': False, 'error': '服务异常，请稍后重试'}), 500
    finally:
        conn.close()


@bp.route('/api/v1/loading-orders/records/<int:record_id>', methods=['DELETE'])
def api_v1_loading_orders_delete_record(record_id):
    """删除明细 → 200"""
    record = LoadingOrderRecord.get_by_id(record_id)
    if not record:
        return jsonify({'success': False, 'error': '记录不存在'}), 404
    order = LoadingOrder.get_by_id(record['order_pk'])
    if order and order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法删除'}), 403
    # 先清该明细的行级图片,再删明细 —— 顺序不能反(对齐出货/入库):
    # 明细一旦删掉,其 record_pk 图片就成孤儿(页面按现存 record 循环取图不再显示它们,
    # 而订单又因"仍有图片"删不掉)。
    LoadingOrderImage.delete_by_record(record_id)
    LoadingOrderRecord.delete(record_id)
    AuditLog.log('delete_record', 'loading_order', record['order_pk'], detail={'record_id': record_id, 'product': record.get('product_name', '')})
    return jsonify({'success': True})


@bp.route('/api/v1/loading-orders/records/<int:record_id>/move', methods=['PATCH'])
def api_v1_loading_orders_move_record(record_id):
    """移动明细排序 → 200"""
    record = LoadingOrderRecord.get_by_id(record_id)
    if not record:
        return jsonify({'success': False, 'error': '记录不存在'}), 404
    order = LoadingOrder.get_by_id(record['order_pk'])
    if order and order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法操作'}), 403

    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'error': '请求体不能为空'}), 400
    direction = data.get('direction', '')

    if direction == 'up':
        ok = LoadingOrderRecord.move_up(record_id)
    elif direction == 'down':
        # 2026-12-16 修：原来这里连着调了两次 move_down(一行重复的拷贝),
        # 结果是「下移」一次下移两格,且从倒数第二格下移时第二次调用失败 →
        # 返回 400「无法移动」但记录其实已经被移到了最后一位。
        ok = LoadingOrderRecord.move_down(record_id)
    else:
        return jsonify({'success': False, 'error': 'direction 必须为 up 或 down'}), 400

    if ok:
        # 2026-12-16 修：装柜原来不写审计日志(出货/入库都写)→ 挪了谁没留痕。
        AuditLog.log('move_record', 'loading_order', record['order_pk'],
                     detail={'record_id': record_id, 'direction': direction})
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': '无法移动（已是首条/末条）'}), 400


# ── AI 图片识别（双引擎：Moonshot + PaddleOCR + DeepSeek）──────
@bp.route('/api/v1/loading-orders/ai-recognize', methods=['POST'])
def loading_ai_recognize():
    """接收图片，调用 OCR 引擎识别商品表格，返回 JSON。"""
    set_log_context(biz='loading', evt_src='ai_recognize')
    from blueprints.ocr_engine import get_ocr_engine

    engine_name = (
        request.form.get('engine') or
        request.args.get('engine') or
        os.environ.get('OCR_BACKEND', 'moonshot')
    )

    if engine_name not in _VALID_ENGINES:
        return jsonify({
            'success': False,
            'error': f'不支持的识别引擎: {engine_name}',
            'hint': VALID_ENGINES_HINT
        }), 400

    if 'image' not in request.files:
        return jsonify({
            'success': False, 'error': '没有上传图片',
            'hint': '请先选择一张图片再点击识别'
        }), 400
    file = request.files['image']
    if file.filename == '':
        return jsonify({
            'success': False, 'error': '未选择文件',
            'hint': '请先选择一张图片再点击识别'
        }), 400

    img_bytes = file.read()
    save_ai_recognize_debug_image(img_bytes, file.filename, 'loading')

    try:
        engine = get_ocr_engine(engine_name)
    except RuntimeError as e:
        return jsonify({'success': False, 'error': '引擎初始化失败', 'hint': str(e)}), 500
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e), 'hint': VALID_ENGINES_HINT}), 400

    try:
        result = engine.recognize(img_bytes, file.filename)
    except Exception as e:
        current_app.logger.exception('AI 识别运行时错误: %s', e)
        return jsonify({
            'success': False,
            'error': f'识别引擎运行异常：{type(e).__name__}',
            'hint': '请稍后重试，或切换到其他识别引擎'
        }), 500

    if result.get('success'):
        # 【2026-10-21】同仓库流转禁止:装柜单若发货/收货仓库相同则拦截。
        # 装柜单多数不带仓库标签,取不到就自动放行(只拦能确认同仓的情况)。
        _wh = check_same_warehouse(result, '装柜单')
        if _wh:
            _err, _hint, _fw, _tw = _wh
            current_app.logger.warning(
                'AI-识别 同仓库流转拦截(装柜): from=%r to=%r', _fw, _tw)
            return jsonify({
                'success': False,
                'error': _err,
                'hint': _hint,
                'from_warehouse': _fw,
                'to_warehouse': _tw,
                'same_warehouse': True,
            }), 400
        # 【2026-12-24】回力胶/弹力胶单位 y 预警:只提示不拦截
        attach_rubber_unit_y_warning(result)
        return jsonify(result)
    else:
        error_msg = result.get('error', '')
        if 'API key' in error_msg or '未配置' in error_msg:
            return jsonify(result), 503
        return jsonify(result), 500


# ── REST API 图片 CRUD ──────────────────────────────────────────────
@bp.route('/api/v1/loading-orders/<int:order_id>/images', methods=['POST'])
def api_v1_loading_orders_upload_image(order_id):
    """上传图片 → 201（支持 multipart 文件和 base64 粘贴）"""
    order = LoadingOrder.get_by_id(order_id)
    if not order:
        return jsonify({'success': False, 'error': '订单不存在'}), 404
    # 2026-12-02 过账后放行:已扣减库存的单仍可补订单级照片(图片不进账)。
    # 判据 = A6 解锁守卫的同一口径(has_live_posting:还有没被冲销的入账流水)。
    from blueprints.stock_posting import has_live_posting
    if order.get('is_locked') and not has_live_posting('loading', order['id']):
        return jsonify({'success': False, 'error': '订单已锁定，无法上传图片'}), 403

    upload_dir, date_str = get_helpers_upload_dir()

    # 支持 base64 粘贴
    if request.is_json:
        data = request.get_json()
        image_data = data.get('image')
        if image_data and image_data.startswith('data:image'):
            header, base64_data = image_data.split(',', 1)
            if 'png' in header.lower():
                ext = 'png'
            elif 'gif' in header.lower():
                ext = 'gif'
            elif 'webp' in header.lower():
                ext = 'webp'
            else:
                ext = 'jpg'
            img_bytes = base64.b64decode(base64_data)
            filename = f"loading_{order_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}.{ext}"
            filepath = os.path.join(upload_dir, filename)
            with open(filepath, 'wb') as f:
                f.write(img_bytes)
            try:
                validate_image_content(filepath)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
            _helpers.backup_to_ebak(filepath)
            source = request.form.get('source', 'upload') if not request.is_json else data.get('source', 'upload')
            if source not in ('upload', 'ai'):
                source = 'upload'
            image_id = LoadingOrderImage.create(order_id, filepath, 'pasted_image', source)
            relative_path = f"{date_str}/{filename}"
            return jsonify({'success': True, 'image_id': image_id, 'image': relative_path}), 201

    if 'image' not in request.files:
        return jsonify({'success': False, 'error': '未提供图片'}), 400
    file = request.files['image']
    if file.filename == '':
        return jsonify({'success': False, 'error': '未选择文件'}), 400

    try:
        ext = check_uploaded_image(file)
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400

    # 防路径穿越 + 防文件名 XSS：白名单 [A-Za-z0-9._-]，其他字符替换为 _
    safe_name = re.sub(r'[^A-Za-z0-9._-]', '_', os.path.basename(file.filename))
    filename = f"loading_{order_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
    filepath = os.path.join(upload_dir, filename)
    file.save(filepath)
    try:
        validate_image_content(filepath)
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    _helpers.backup_to_ebak(filepath)

    source = request.form.get('source', 'upload')
    if source not in ('upload', 'ai'):
        source = 'upload'
    image_id = LoadingOrderImage.create(order_id, filepath, file.filename, source)
    relative_path = f"{date_str}/{filename}"
    AuditLog.log('upload_image', 'loading_order', order_id, detail={'filename': filename, 'source': source})
    return jsonify({'success': True, 'image_id': image_id, 'image': relative_path}), 201


@bp.route('/api/v1/loading-orders/records/<int:record_id>/images', methods=['POST'])
def api_v1_loading_orders_record_upload_images(record_id):
    """上传装柜商品行图片(多文件),按上传顺序赋 sort_order → 201"""
    set_log_context(biz='loading', record_id=record_id)
    record = LoadingOrderRecord.get_by_id(record_id)
    if not record:
        return jsonify({'success': False, 'error': '记录不存在'}), 404
    order = LoadingOrder.get_by_id(record['order_pk'])
    if order and order.get('is_locked'):
        return jsonify({'success': False, 'error': '该订单已锁定，无法上传图片'}), 403
    # 2026-09-12: 拷贝纸/日本纸行禁止走普通 /images 端点 → 必须用 /copy-paper-images
    # 2026-10-04: 扩展到腊光纸(0108)—— 包装贴纸与商品本身不一致,OCR 误识刷红牌
    # 后端硬拦截,与出货页一致(出货/装柜共用 _is_no_ai_match_item 判定)
    if _is_no_ai_match_item(record):
        return jsonify({
            'success': False,
            'error': '该明细为非 OCR 类(拷贝纸/日本纸/快巴纸/腊光纸),不需 OCR 比对'
        }), 400

    upload_dir, month_str = _get_upload_dir()
    source = 'upload'
    saved = []

    files = request.files.getlist('image')
    if files:
        for f in files:
            try:
                filepath, original_name = _save_one_uploaded_file(f, upload_dir)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
            # 2026-09-19: 移动端拍照方向修正(90/180/270),落盘后再走 OCR
            rotate_deg = request.form.get('rotate_deg')
            try:
                filepath = apply_user_rotation(filepath, rotate_deg)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
            image_id = LoadingOrderImage.create(
                order_pk=record['order_pk'],
                file_path=filepath,
                original_name=original_name,
                source=source,
                record_pk=record_id,
            )
            rel_path = os.path.join(month_str, os.path.basename(filepath)).replace('\\', '/')
            img = LoadingOrderImage.get_by_id(image_id)
            # 2026-09-19: 上传即异步跑 OCR + AI 比对(对齐出货);前端靠 processing:true 启动轮询
            saved.append(_spawn_loading_record_image_processing(
                image_id, filepath, record, record['order_pk'], record_id,
                rel_path, original_name, img['sort_order'],
            ))
        for s in saved:
            AuditLog.log('upload_image', 'loading_order', record['order_pk'],
                         detail={'filename': s['image'], 'source': source, 'record_id': record_id})
        return jsonify({'success': True, 'images': saved, 'count': len(saved), 'async': True}), 201

    if request.is_json:
        data = request.get_json() or {}
        try:
            filepath, original_name = _save_one_base64_image(data.get('image', ''), upload_dir)
        except ValueError as e:
            return jsonify({'success': False, 'error': str(e)}), 400
        source = data.get('source', 'upload')
        image_id = LoadingOrderImage.create(
            order_pk=record['order_pk'],
            file_path=filepath,
            original_name=original_name,
            source=source,
            record_pk=record_id,
        )
        rel_path = os.path.join(month_str, os.path.basename(filepath)).replace('\\', '/')
        img = LoadingOrderImage.get_by_id(image_id)
        # 2026-09-19: 上传即异步跑 OCR + AI 比对(对齐出货)
        saved_item = _spawn_loading_record_image_processing(
            image_id, filepath, record, record['order_pk'], record_id,
            rel_path, original_name, img['sort_order'],
        )
        AuditLog.log('upload_image', 'loading_order', record['order_pk'],
                     detail={'filename': rel_path, 'source': source, 'record_id': record_id})
        return jsonify({'success': True, 'images': [saved_item], 'count': 1, 'async': True}), 201

    return jsonify({'success': False, 'error': '未提供图片'}), 400


@bp.route('/api/v1/loading-orders/images/<int:image_id>/fuzzy-match', methods=['POST'])
def api_v1_loading_orders_fuzzy_match_image(image_id):
    """对已上传图片重新运行本地 RapidFuzz 模糊匹配 → 返回新的判别结果。

    2026-08-19 改造:OCR + 背景色提取改用 loading_processor.extract_ocr 共享方法。
    """
    img = LoadingOrderImage.get_by_id(image_id)
    if not img:
        return jsonify({'success': False, 'error': '图片不存在'}), 404
    order = LoadingOrder.get_by_id(img['order_pk'])
    if order and order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法操作'}), 403
    record_pk = img.get('record_pk')
    if not record_pk:
        return jsonify({'success': False, 'error': '该图片未关联商品行'}), 400
    record = LoadingOrderRecord.get_by_id(record_pk)
    if not record:
        return jsonify({'success': False, 'error': '关联商品行不存在'}), 404

    extracted = loading_processor.extract_ocr(
        img['file_path'], record, image_id=image_id, use_cached=True)
    if not extracted['ocr_text'].strip():
        return jsonify({'success': False, 'error': 'OCR 无文字，无法匹配'}), 400

    status, score, reason = match_label_to_row(
        extracted['ocr_text'],
        record.get('product_name', ''),
        record.get('specification', ''))
    # 2026-12-16 第 0 批(绿牌不变量): 本地机器判定不得出绿牌(DeepSeek 可用时)。
    status, reason = cap_local_green(status, reason)
    LoadingOrderImage.set_match(image_id, status, score or 0, reason, source='local_fuzzy')

    return jsonify({
        'success': True,
        'image_id': image_id,
        'match_status': status,
        'match_score': score,
        'reason': reason,
        'match_source': 'local_fuzzy',
    })


@bp.route('/api/v1/loading-orders/images/<int:image_id>/re-ocr', methods=['POST'])
def api_v1_loading_orders_re_ocr_image(image_id):
    """对一张已上传图片重做 PaddleOCR 识别,自动重跑本地模糊匹配 (2026-12-21)。

    与 shipping 页同构(三页前端共享 bindReOcrButtons 已在调 /re-ocr,此前装柜缺端点→404)。
    与 /fuzzy-match 的区别: /fuzzy-match 优先吃缓存, /re-ocr 强制 use_cached=False。
    额外写一条 append-only 'record_ocr' 事件(审计可看 OCR 重做演变)。
    """
    img = LoadingOrderImage.get_by_id(image_id)
    if not img:
        return jsonify({'success': False, 'error': '图片不存在'}), 404
    order = LoadingOrder.get_by_id(img['order_pk'])
    if order and order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法操作'}), 403
    record_pk = img.get('record_pk')
    if not record_pk:
        return jsonify({'success': False, 'error': '该图片未关联商品行，无法重做 OCR'}), 400
    record = LoadingOrderRecord.get_by_id(record_pk)
    if not record:
        return jsonify({'success': False, 'error': '关联商品行不存在'}), 404

    # 1) 复用 RecordImageProcessor (与上传流程一致),强制不读缓存
    extracted = loading_processor.extract_ocr(
        img['file_path'], record, image_id=image_id, use_cached=False)
    if not extracted['ocr_text'].strip():
        return jsonify({'success': False, 'error': 'OCR 无文字，无法识别'}), 400

    # 2) 自动重跑本地模糊匹配 + 绿牌不变量(本地机器判定不得出绿牌)
    status, score, reason = match_label_to_row(
        extracted['ocr_text'],
        record.get('product_name', ''),
        record.get('specification', ''))
    status, reason = cap_local_green(status, reason)
    source_label = 'local_fuzzy'
    if status:
        LoadingOrderImage.set_match(image_id, status, score or 0, reason, source=source_label)

    # 3) 写 append-only record_ocr 事件(审计),写失败不阻断
    try:
        OcrMatchEvent.create(
            'record_ocr', record_id=record_pk, order_id=img['order_pk'],
            image_id=image_id, ocr_text=extracted['ocr_text'],
            ocr_engine='paddleocr', record_source='loading',
            ai_engine=source_label if status else None,
            ai_match_status=status or None,
            ai_match_score=score, ai_match_reason=reason or None,
            product_name=record.get('product_name', ''),
            specification=record.get('specification', ''))
    except Exception:
        current_app.logger.exception('record_ocr(re-ocr) 事件写库失败(不阻断)')

    return jsonify({
        'success': True,
        'image_id': image_id,
        'match_status': status, 'match_score': score, 'reason': reason,
        'match_source': source_label, 'bg_color': extracted['bg_color'],
    })


@bp.route('/api/v1/loading-orders/images/<int:image_id>/ai-judge', methods=['POST'])
def api_v1_loading_orders_ai_judge_image(image_id):
    """对已上传图片重新运行 DeepSeek AI 比对 → 返回新的判别结果。

    流程: 取图→取关联商品行→取OCR文字→调用 DeepSeek compare_single_record→更新 loading_order_images→返回
    """
    set_log_context(biz='loading', image_id=image_id)
    img = LoadingOrderImage.get_by_id(image_id)
    if not img:
        return jsonify({'success': False, 'error': '图片不存在'}), 404
    order = LoadingOrder.get_by_id(img['order_pk'])
    if order and order.get('is_locked'):
        return jsonify({'success': False, 'error': '订单已锁定，无法操作'}), 403
    record_pk = img.get('record_pk')
    if not record_pk:
        return jsonify({'success': False, 'error': '该图片未关联商品行'}), 400
    record = LoadingOrderRecord.get_by_id(record_pk)
    if not record:
        return jsonify({'success': False, 'error': '关联商品行不存在'}), 404

    # 2026-08-19 改造:OCR + DeepSeek 调用 + ai_match 事件写库全部走 processor。
    # 装柜端点显式传 with_supplement=False 保留原行为(2026-07-30 起 loading 不注入
    # 自适应提示词)。
    extracted = loading_processor.extract_ocr(
        img['file_path'], record, image_id=image_id, use_cached=True)
    if not extracted['ocr_text'].strip():
        return jsonify({'success': False, 'error': 'OCR 无文字，无法判断'}), 400

    try:
        ds = get_ocr_engine('deepseek')
        if not getattr(ds, 'API_KEY', ''):
            return jsonify({'success': False, 'error': 'DeepSeek API Key 未配置'}), 503
    except Exception:
        return jsonify({'success': False, 'error': 'DeepSeek 引擎初始化失败'}), 503

    result = loading_processor.classify(
        extracted['ocr_text'], record, with_supplement=False)
    if not result['status']:
        return jsonify({'success': False, 'error': 'DeepSeek 返回异常'}), 502
    loading_processor.persist_match(
        image_id=image_id, ocr_text=extracted['ocr_text'],
        result=result, record=record, order_id=img['order_pk'],
        avg_conf=extracted.get('avg_conf', 1.0),
    )

    return jsonify({
        'success': True,
        'image_id': image_id,
        'match_status': result['status'],
        'match_score': result['score'],
        'reason': result['reason'],
        'match_source': result['source'],
    })


@bp.route('/api/v1/loading-orders/images/<int:image_id>/generate-prompt-suggestion', methods=['POST'])
def api_v1_loading_orders_generate_prompt_suggestion(image_id):
    """生成提示词草稿:调人工确认"✓ 确认通过"后,图下方的按钮触发。

    Returns:
      {
        'success': True,
        'suggestion': {
          'prompt_text': str,              # 可编辑草稿
          'scope': 'category',             # 默认大类,前端可改成 spec
          'category_code': str|None,
          'product_name_keyword': str|None,
          'spec_pattern': '',              # spec 时由用户填
          'source_ocr_text': str,          # 摘要
          'source_ai_status': str,
          'source_human_status': 'green',
        }
      }
    """
    img = LoadingOrderImage.get_by_id(image_id)
    if not img:
        return jsonify({'success': False, 'error': '图片不存在'}), 404
    record = None
    if img.get('record_pk'):
        record = LoadingOrderRecord.get_by_id(img['record_pk'])
    if not img.get('human_verified'):
        return jsonify({'success': False, 'error': '仅当 human_verified=1 后才能生成提示词'}), 400

    # 自动分类
    cls = classify_record(product_name=(record or {}).get('product_name', ''),
                          specification=(record or {}).get('specification', ''))
    suggestion_text = _build_suggestion_text(img, record)
    # 查同品类/同规格已有的自定义提示词
    pn = (record or {}).get('product_name', '')
    spec = (record or {}).get('specification', '')
    cc = cls['category_code'] if cls else None
    existing = CategoryPrompt.list_for_record(category_code=cc, product_name=pn, specification=spec)
    return jsonify({
        'success': True,
        'suggestion': {
            'prompt_text': suggestion_text,
            'scope': 'category',
            'category_code': cc,
            'product_name_keyword': pn or None,
            'spec_pattern': '',
            'source_event_id': img.get('_source_event_id'),
            'source_ocr_text': (img.get('ocr_text') or '')[:200],
            'source_ai_status': img.get('match_status') or '',
            'source_human_status': 'green',
            'existing_prompts': existing,  # {category_prompts: [...], spec_prompts: [...]}
        }
    })


# ── 移动端（参照 mobile_shipping 的 /m/shipping-today 布局）──────────────
_BOARD_KEYWORDS = ("皮革", "木板")


def _is_loading_board(product_name: str) -> bool:
    """是否为皮革/木板类商品(无需拍照,按"块"计数)。"""
    return any(k in (product_name or "") for k in _BOARD_KEYWORDS)


def _latest_loading_status(images) -> "str | None":
    """取最新一张图片的状态(get_by_record 已按 sort_order ASC, id ASC 排,末尾为最新)。无图返回 None。"""
    if not images:
        return None
    last = images[-1]
    return last.get("match_status") or "green"


def _summarize_loading_group(group: dict) -> dict:
    records = group.get("records", [])
    total = len(records)
    has_image = 0
    stats = {"green": 0, "yellow": 0, "red": 0}
    for r in records:
        imgs = LoadingOrderImage.get_by_record(r["id"])
        if imgs:
            has_image += 1
            # 取最新一张图的状态(与详情页一致:新拍覆盖旧拍)
            st = _latest_loading_status(imgs)
            if st in stats:
                stats[st] += 1
    return {**group, "total": total, "has_image": has_image, "stats": stats}


# ── 摆放图 + 交互式点数清点(对齐出货页 placement 体系,库表用 loading_placement_marks) ──
#
# 2026-12-16 第 3 批「同构收敛」:11 个端点的实现已收敛到
# blueprints/_placement_common.py(出货/入库/装柜共用一份),此处只留差异白名单 Spec。
# 端点名与路由逐字不变;行为快照护栏见 tests/test_order_placement_contract.py。
LOADING_PLACEMENT_SPEC = PlacementApiSpec(
    kind='loading',
    url_prefix='/api/v1/loading-orders',
    biz='loading',
    audit_entity='loading_order',
    placement_model=LoadingPlacementImage,
    record_model=LoadingOrderRecord,
    order_model=LoadingOrder,
    save_upload=_save_one_uploaded_file,
    err_image_not_found='摆放图不存在',
    err_record_not_found='记录不存在',
    err_locked_upload='该订单已锁定，无法上传摆放图',
    err_locked_delete='该订单已锁定，无法删除摆放图',
    err_no_image='未提供图片',
    err_scale_not_number='scale 必须是数字',
    err_count_not_number='count 必须是数字',
    err_xy_not_number='x_ratio/y_ratio 必须是数字',
    err_xy_out_of_range='x_ratio/y_ratio 需在 0~1 区间',
    unload_return_int=False,
)
register_placement_endpoints(bp, LOADING_PLACEMENT_SPEC)


# ─────────────────────────────────────────────────────────
# Task 4 (2026-09-09): 装柜 record 级别拷贝纸/日本纸 上传端点(对齐出货 9/9)
# ─────────────────────────────────────────────────────────


@bp.route("/m/loading")
def mobile_loading():
    """移动端装柜今日列表(布局参照 /m/shipping-today)。"""
    today = date.today().isoformat()
    groups = LoadingOrderRecord.get_grouped(today, today)
    groups = [_summarize_loading_group(g) for g in groups]
    return render_template("mobile/loading-today.html", today=today, groups=groups)


@bp.route("/m/loading/order/<int:oid>")
def mobile_loading_order(oid: int):
    """移动端装柜订单详情(拍照/识别/详情,布局参照 /m/shipping-today/order/<oid>)。"""
    set_log_context(biz="mobile_loading", order_id=oid)
    order = LoadingOrder.get_by_id(oid)
    if not order:
        abort(404)
    records = LoadingOrderRecord.get_by_order(oid)
    record_states = {}
    for r in records:
        # 2026-10-15: 装柜对齐出货移动端 — 富化 is_no_ai_match / label_images / has_label_image
        _enrich_no_ai_label_for_item(r)
        imgs = LoadingOrderImage.get_by_record(r["id"])
        st = _latest_loading_status(imgs) if imgs else None
        record_states[r["id"]] = {
            "status": st,
            "images": imgs,
            "is_board": _is_loading_board(r["product_name"]),
            "color_note": None,
        }
    # 订单级共享图(record_pk IS NULL)
    order_images = [i for i in LoadingOrderImage.get_by_order(oid) if i.get("record_pk") is None]
    return render_template(
        "mobile/loading-order.html",
        order=order,
        records=records,
        record_states=record_states,
        order_images=order_images,
    )


@bp.route("/api/v1/loading-orders/images/<int:image_id>/match-status", methods=["GET"])
def api_v1_loading_orders_image_match_status(image_id):
    """查询行级图匹配状态(移动端轮询用,与出货 /api/v1/shipping-orders/... 同语义)。

    装柜图片识别为同步流程(上传后由前端触发 fuzzy-match / ai-judge 写库),
    故本端点 processing 恒为 false,直接返回 DB 最新状态。
    """
    img = LoadingOrderImage.get_by_id(image_id)
    if not img:
        return jsonify({"success": False, "error": "图片不存在"}), 404
    return jsonify({
        "success": True,
        "processing": False,
        "image": {
            "image_id": image_id,
            "match_status": img.get("match_status") or None,
            "match_score": img.get("match_score"),
            "reason": img.get("reason") or "",
            "match_source": img.get("match_source") or "local_fuzzy",
            "bg_color": img.get("bg_color") or None,
            "human_verified": bool(img.get("human_verified")),
        },
    })


# 2026-09-09: 之前的 _migration_site1/2/3 三个 stub 已删除 —
# 数点匹配逻辑已合并到 /loading-orders 主 handler 的 record 富集循环里,
# 摆放图渲染仍由前端 placementImageUploaded → refreshRecordBlock(GET /placement-images) 驱动,
# 无需 server-side placement_groups 预渲染。


# 2026-09-21: 装柜 YPP 核查页 — 与出货/入库同源端点,只换 biz= 参数
# 端点统一在 shipping.py:/api/v1/shipping-orders/ypp-review/scan (接受 biz=shipping|inbound|loading)
@bp.route('/loading-ypp-review')
def loading_ypp_review_page():
    """装柜 YPP 规则冲突核查页(单页手动扫描,不受日期过滤影响)。"""
    try:
        from models import ProductUnit
        all_units = ProductUnit.get_all() or []
    except Exception:
        all_units = []
    ypp_config_count = sum(
        1 for u in all_units
        if u.get('is_usingyardforcounting') and (u.get('yards_per_piece') or 0) > 0
    )
    return render_template(
        'loading_ypp_review.html',
        ypp_config_count=ypp_config_count,
    )
