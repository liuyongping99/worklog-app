"""订单 / 明细 / 行级图端点的共享实现（出货 / 入库 / 装柜三单共用一份）。

第 3 批「同构收敛」（2026-12-16，续摆放图家族之后）：三单原本各抄一份
8 个零漂移端点（24 个函数、约 620 行），改一条规则要同步改三处。

收敛原则（与 blueprints/_placement_common.py、blueprints/_record_page_common.py 一致）：
  · **只收行为等价的骨架**；差异全部显式写进 OrderApiSpec 白名单。
  · **刻意不收口径不同的部分**（见下方清单）。
  · 收敛是**纯结构重构** —— 行为快照护栏见
    tests/test_order_api_contract.py（81 个用例 = 27 场景 × 3 单）。

本批收敛的 8 个形状（**零行为变化**，行为快照见 tests/test_order_api_contract.py）：
    PUT    /api/v1/{kind}-orders/records/{id}              改明细
    DELETE /api/v1/{kind}-orders/{order_id}                删订单
    DELETE /api/v1/{kind}-orders/images/{image_id}         删行级图
    POST   /api/v1/{kind}-orders/images/{image_id}/manual-verify   人工核查
    POST   /api/v1/{kind}-orders/records/{id}/verify-warning       单条警告核查
    GET    /api/v1/{kind}-orders/records/{id}/images-area          合并图片区
    GET    /api/v1/{kind}-orders/images/{image_id}/ocr-detail      OCR/AI 详情
    POST   /api/v1/{kind}-orders/records/{rid}/copy-paper-images  拷贝纸标签图

刻意不收（口径确实不同，本批**不**趁机统一）：
  1. 改明细的锁单文案 —— 出货「该订单已锁定，无法修改」，入库/装柜「订单已锁定，无法修改」。
  2. 删订单的审计 detail 键名 —— 出货/装柜 customer，入库 supplier。
  3. 人工核查的布尔解析 —— 出货/装柜用「强版」_as_bool（认字符串 'false'/'0'/'no'/'off'），
     入库历史上用「弱版」（只做 bool(val)）→ 字符串 'false' 在入库会被当成 True。
  4. 拷贝纸标签图的 source 常量 —— 值统一为 'copy_paper_label'（DB 字段值，不能改）。

刻意**不收**的两个形状（有语义漂移 = 历史缺陷，另立批次处理）：
  · DELETE /api/v1/{kind}-orders/records/{id}
      残留差异只有审计 detail：出货多写一个 removed_images 计数。
      （装柜「删明细不清行级图」的历史缺陷已于 2026-12-16 修掉。）
  · PATCH /api/v1/{kind}-orders/records/{id}/move
      残留差异只有锁单文案：出货「订单已锁定」，入库/装柜「订单已锁定，无法操作」。
      （装柜「下移两格」「不写审计日志」的历史缺陷已于 2026-12-16 修掉。）
"""
import os
from dataclasses import dataclass
from typing import Any, Callable

from flask import current_app, jsonify, request, session

from blueprints._helpers import (
    get_upload_dir,
    save_one_base64_image,
    save_one_uploaded_file,
    validate_weight_unit,
)
from blueprints.ocr_log import set_log_context
from blueprints._perm import Action, has
from models import LabelBgColorRule, OcrMatchEvent, Product, extract_color_from_ocr
from models._db import get_db
from models.audit import AuditLog

# 人工核查五分类（2026-12-19 建，2026-12-23 增 no_color_on_label）：三页弹框把「翻绿牌」动作细分成五类留痕。
# 只有 ocr_error 会额外写 ocr_review_decisions.json（供 golden set 同步脚本读）。
VALID_VERDICTS = ('ocr_error', 'ai_compare_error', 'business_pass', 'handwritten', 'no_color_on_label')


def _last_record_ocr_text(image_id, record_source):
    """取该行级图最近一次 record_ocr 的 ocr_text（无则空串）。"""
    if not image_id:
        return ''
    conn = get_db()
    try:
        row = conn.execute(
            'SELECT ocr_text FROM ocr_match_event '
            'WHERE image_id = ? AND event_type = ? AND record_source = ? '
            'AND ocr_text IS NOT NULL ORDER BY id DESC LIMIT 1',
            (image_id, 'record_ocr', record_source or 'shipping'),
        ).fetchone()
        return (row['ocr_text'] or '') if row else ''
    finally:
        conn.close()


def _write_ocr_error_decision(event_id, reviewer, note):
    """OCR错误 → 写审核结论 JSON（识别错误-纳入），供 golden set 同步脚本读。

    延迟 import 避开蓝图循环；写失败只记日志、不抛回（不阻断放行，
    与 human_verify 事件「留痕失败不置绿」的硬约束不同——这里放行已成立），
    返回 bool 供审计日志标注。
    """
    if not event_id:
        current_app.logger.warning('OCR错误判定无 event_id，跳过 decisions 写入')
        return False
    try:
        from blueprints.ocr_review import (
            DECISIONS_PATH, _load_decisions, _save_decisions)
        from datetime import datetime
        data = _load_decisions()
        data[str(event_id)] = {
            'decision': '识别错误-纳入',
            'reviewer': reviewer or '',
            'note': note or '',
            'source': 'manual_verify_verdict',
            'reviewed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        }
        _save_decisions(data)
        return True
    except Exception:
        current_app.logger.exception('OCR错误判定写 decisions.json 失败')
        return False


def as_bool(value, default=True):
    """把 JSON 里可能出现的多种"假值写法"统一成 bool。

    坑:bool('false') / bool('0') 在 Python 里都是 True —— 前端只要把布尔序列化成字符串
    (常见于 FormData、某些 fetch 封装、手写 JSON),取消操作就会被反向解读成"确认"。
    这里显式识别字符串假值,数字 0 与 None 也算假。
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ('false', '0', 'no', 'off', '')
    return bool(value)


@dataclass(frozen=True)
class OrderApiSpec:
    """三单订单/明细/行级图端点的差异白名单。

    字段分三组：
      · 身份（谁）  ：kind / url_prefix / biz / audit_*_entity
      · 依赖（用谁）：order_model / record_model / image_model
      · 差异（哪里不一样）：文案 + 行为开关
    """
    # ── 身份 ──
    kind: str
    url_prefix: str
    biz: str
    audit_order_entity: str       # shipping_order / inbound_order / loading_order
    audit_record_entity: str      # shipping_record / inbound_record / loading_record
    # ── 依赖 ──
    order_model: Any
    record_model: Any
    image_model: Any
    # 来源单标记 —— 三单共用 ocr_match_event,明细 id 空间重叠,
    # 事件必须标明来源单,否则查询会取到别的单的 AI 判定(2026-12-16 第 0 批)。
    # ⚠️ dataclass 要求「有默认值的字段」必须排在无默认值字段之后,故放在这里。
    record_source: str = 'shipping'
    # ── 文案（刻意不统一）──
    err_record_not_found: str = '记录不存在'
    err_order_not_found: str = '订单不存在'
    err_image_not_found: str = '图片不存在'
    err_locked_update_record: str = '订单已锁定，无法修改'
    err_locked_delete_order: str = '订单已锁定，无法删除'
    err_locked_delete_image: str = '订单已锁定，无法删除图片'
    err_locked_manual_verify: str = '订单已锁定，无法操作'
    err_body_empty: str = '请求体不能为空'
    err_rule_id: str = 'rule_id 不能为空'
    err_source_label: str = 'source 只支持 label'
    err_no_image: str = '未提供图片(image)'
    err_copy_paper_locked: str = '该订单已锁定,无法上传拷贝纸/日本纸'
    # ── 行为开关（刻意不统一）──
    order_detail_key: str = 'customer'          # 删订单审计 detail 的键名
    # 人工核查的布尔解析。2026-12-16 起三单统一用强版 as_bool ——
    # 入库原来的弱版(只做 bool(val))会把字符串 'false' 判成 True,
    # 「取消核查」变成「确认核查」,已删除(见 tests/test_correctness_batch3.py)。
    as_bool_impl: Callable = as_bool


def register_order_api_endpoints(bp, spec: OrderApiSpec):
    """把 8 个订单/明细/行级图端点注册到 bp（三单共用同一份实现）。

    端点名与路由与收敛前**逐字一致**（api_v1_<kind>_orders_*），
    避免任何依赖端点名的调用方失效。
    """

    # ── 1. PUT 改明细 ───────────────────────────────────────
    def api_update_record(record_id):
        """更新明细 → 200"""
        # 2026-12-16 A 档:改单据 = 写生产数据 → 只有文员/调度/仓管。
        #   放在**最前面**:未授权时连「记录存不存在」都不该泄露(403 vs 404)。
        if not has(Action.EDIT_ORDER):
            return jsonify({'success': False, 'error': '无权限修改订单'}), 403
        record = spec.record_model.get_by_id(record_id)
        if not record:
            return jsonify({'success': False, 'error': spec.err_record_not_found}), 404
        order = spec.order_model.get_by_id(record['order_pk'])
        if order and order.get('is_locked'):
            return jsonify({'success': False,
                            'error': spec.err_locked_update_record}), 403

        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'error': spec.err_body_empty}), 400

        if data.get('unit') == '码':
            data['unit'] = 'y'

        # 2026-10-13:按重量类别硬校验 —— 仅当本次更新带 unit 字段才拦截。
        # 已存在记录的商品名/规格可能已变更(理论上 record 的 product_name 由
        # 其它端点管理;此处沿用现有 record 的标识)。
        if 'unit' in data:
            wc = validate_weight_unit({
                'product_name': record.get('product_name', ''),
                'specification': record.get('specification', ''),
                'unit': data.get('unit', ''),
            })
            if wc['weight_unit_invalid'] and wc.get('weight_source'):
                AuditLog.log('weight_unit_reject_update', spec.audit_order_entity,
                             record.get('order_pk'),
                             detail={'record_id': record_id,
                                     'product': record.get('product_name', ''),
                                     'unit': data.get('unit'),
                                     'allowed': wc['allowed_units']})
                return jsonify({
                    'success': False,
                    'error': (f"商品《{record.get('product_name', '')}》按重量计价"
                              f"只允许单位 {'/'.join(wc['allowed_units'])},"
                              f"不允许改为 {data.get('unit')!r}"),
                    'error_code': 'WEIGHT_UNIT_INVALID',
                    'allowed_units': wc['allowed_units'],
                }), 400

        spec.record_model.update(record_id, data)
        updated = spec.record_model.get_by_id(record_id)
        # 2026-11-14:改品名/规格后商品编号要重算 —— 前端行内编辑保存后刷新编号列
        updated['product_code'] = Product.match_code(
            updated.get('product_name', ''), updated.get('specification', ''))
        updated['product_aux_unit'] = Product.get_aux_unit_by_code(updated['product_code'])
        AuditLog.log('update_record', spec.audit_order_entity, updated['order_pk'],
                     detail={'record_id': record_id})
        return jsonify({'success': True, 'record': updated})

    # ── 3. DELETE 删订单 ───────────────────────────────────
    def api_delete_order(order_id):
        """删除订单 → 200（有明细或图片时拒绝）"""
        # 2026-12-16 A 档:删单是不可逆操作 → 文员/调度/仓管。
        if not has(Action.EDIT_ORDER):
            return jsonify({'success': False, 'error': '无权限删除订单'}), 403
        order = spec.order_model.get_by_id(order_id)
        if not order:
            return jsonify({'success': False, 'error': spec.err_order_not_found}), 404
        if order.get('is_locked'):
            return jsonify({'success': False, 'error': spec.err_locked_delete_order}), 403
        result = spec.order_model.delete(order_id)
        if not result.get('success'):
            return jsonify(result), 400
        AuditLog.log('delete_order', spec.audit_order_entity, order_id,
                     detail={spec.order_detail_key: order.get(spec.order_detail_key)})
        return jsonify({'success': True})

    # ── 5. DELETE 删行级图 ──────────────────────────────────
    def api_delete_image(image_id):
        """删除记录图片 → 200"""
        # 2026-12-16 A 档:删图 = 删证据(标签照/摆放图)→ 文员/调度/仓管。
        if not has(Action.DELETE_IMAGE):
            return jsonify({'success': False, 'error': '无权限删除图片'}), 403
        img = spec.image_model.get_by_id(image_id)
        if not img:
            return jsonify({'success': False, 'error': spec.err_image_not_found}), 404
        order = spec.order_model.get_by_id(img['order_pk'])
        if order and order.get('is_locked'):
            return jsonify({'success': False,
                            'error': spec.err_locked_delete_image}), 403
        if spec.image_model.delete(image_id):
            AuditLog.log('delete_image', spec.audit_order_entity, img['order_pk'],
                         detail={'image_id': image_id})
            return jsonify({'success': True})
        return jsonify({'success': False, 'error': spec.err_image_not_found}), 404

    # ── 6. POST 人工核查 ────────────────────────────────────
    def api_manual_verify_image(image_id):
        """人工覆盖 AI 比对结果(把红牌标记为已确认)→ 200

        Body (可选): {"verified": true|false, "reason": "人工核查说明", "verdict": "五分类之一"}，默认 true。
        副作用:写 <表>.human_verified + 写 human_verify 事件(含 verdict) + 写审计日志。
        verdict ∈ VALID_VERDICTS；ocr_error 额外写 ocr_review_decisions.json 供 golden set 读。
        不传 verdict 时兼容旧行为（视为 business_pass，不写 decisions）。

        ⚠️ 2026-12-16 第 0 批(绿牌不变量 · 留痕完整性):
          「绿牌 = 已核对无误」要成立, 必须留下**谁**、**何时**、**为什么**。
          改动前有三个洞:
            ① human_reason 从不写入 → 审核页只能显示「人工翻绿(理由未知)」
            ② OcrMatchEvent.create 内部吞异常并**返回 None**, 调用方的
               try/except 永远不触发 → 「事件写失败也照样置绿」
            ③ 置绿与留痕不原子 → 留痕失败 = 绿牌没有凭据
          现在:
            - human_reason 一律落库(后端已支持 body.reason)
            - 判**返回值**而不是靠异常 → 留痕失败时**不置绿**, 退回待确认并报错
            - ⚠️ 订单级共享图(record_pk 为 NULL)没有明细行可核对,
              ocr_match_event.record_id 是 NOT NULL → 事件本就写不进去,
              这条路径沿用旧行为(尽力写、不阻断), 只在有 record_pk 时强制留痕。
        """
        # 2026-12-16 A 档:人工核查 = 把红/黄牌翻成绿牌 = 唯一的「放行」动作,
        #   谁能放行谁就该有责 → 文员/调度/仓管。
        if not has(Action.MANUAL_VERIFY):
            return jsonify({'success': False,
                            'error': '无权限执行人工核查'}), 403
        img = spec.image_model.get_by_id(image_id)
        if not img:
            return jsonify({'success': False, 'error': spec.err_image_not_found}), 404
        order = spec.order_model.get_by_id(img['order_pk'])
        if order and order.get('is_locked'):
            return jsonify({'success': False,
                            'error': spec.err_locked_manual_verify}), 403
        data = request.get_json(silent=True) or {}
        verified = spec.as_bool_impl(data.get('verified'), default=True)
        human_reason = (data.get('reason') or '').strip() or None
        record_pk = img.get('record_pk')

        # 五分类判定（2026-12-19 建，2026-12-23 增「标签未标明颜色」）：前端弹框传 verdict；未传 = 旧行为（业务放行）。
        # 非法值一律 400，避免悄悄落库成脏枚举。
        verdict = data.get('verdict')
        if verdict is not None:
            verdict = str(verdict).strip()
            if verdict not in VALID_VERDICTS:
                return jsonify({'success': False,
                                'error': f'verdict 非法，允许: {", ".join(VALID_VERDICTS)}'}), 400

        # append-only human_verify 事件(先读 AI 当前状态快照)
        # ⚠️ OcrMatchEvent.create 内部吞异常并返回 None(失败) —— 必须判返回值,
        #    只靠 try/except 那条路径永远不会触发(这是改动前的第 ② 个洞)。
        event_id = None
        try:
            ai_snapshot = spec.image_model.get_by_id(image_id)
            ai_status = ai_snapshot.get('match_status') if ai_snapshot else None
            ai_reason = ai_snapshot.get('reason') if ai_snapshot else None
            event_id = OcrMatchEvent.create(
                'human_verify',
                record_id=record_pk,  # 行级图才有 record_pk,订单级共享图为 None
                order_id=img['order_pk'],
                image_id=image_id,
                record_source=spec.record_source,
                ai_match_status=ai_status,
                ai_match_reason=ai_reason,
                human_status='green' if verified else None,  # 取消核查不写状态
                human_reason=human_reason,
                human_verified_by=session.get('operator_id'),
                verdict=verdict,  # 五分类留痕；未传 = NULL（旧行为）
            )
        except Exception:
            current_app.logger.exception('human_verify 事件写库异常')

        if record_pk and event_id is None:
            # 留痕失败 → 不置绿(绿牌必须有凭据), 退回待确认
            current_app.logger.error(
                'human_verify 事件写库失败, 不置绿: image_id=%s operator=%s',
                image_id, session.get('operator_id'))
            AuditLog.log(
                'manual_verify_event_failed', spec.audit_order_entity, img['order_pk'],
                detail={'image_id': image_id,
                        'operator_id': session.get('operator_id')},
            )
            return jsonify({'success': False,
                            'error': '核查留痕写入失败,本次确认未生效,请重试'}), 500

        spec.image_model.set_human_verified(image_id, verified)

        # 2026-12-23: 审核通过自动记忆「背景色 → 审核确认颜色」
        # 仅限**缺色标签**（OCR 文字剔除 [标签背景: ...] 后未写颜色词），
        # 与 ocr_pipeline._bg_color_rule_supplement 的注入门控同源；
        # 标签已明写颜色时不得拿明细规格颜色反写记忆，否则会泛化覆盖后续同品名标签。
        # 从明细行规格自动抽颜色词，与本次图片已检测的背景色绑定；
        # 抽不到颜色不写（不臆测）。失败不阻断放行（放行已成立），只记日志 + 审计标注。
        bg_color_rule = None
        if verified and img.get('bg_color') and record_pk:
            try:
                rec = spec.record_model.get_by_id(record_pk)
                if rec:
                    ocr_text = _last_record_ocr_text(image_id, spec.record_source)
                    if not extract_color_from_ocr(ocr_text):
                        bg_color_rule = LabelBgColorRule.upsert_from_verify(
                            rec.get('product_name'), rec.get('specification'),
                            img['bg_color'], event_id=event_id)
            except Exception:
                current_app.logger.exception(
                    '写入背景色颜色记忆失败(不阻断) image_id=%s', image_id)

        # OCR错误 → 额外写 ocr_review_decisions.json（golden set 源）。
        # 失败不阻断放行（放行已成立），只记日志 + 审计标注。
        decision_written = None
        if verdict == 'ocr_error' and verified:
            decision_written = _write_ocr_error_decision(
                event_id, session.get('operator_id'), human_reason)

        AuditLog.log(
            'manual_verify_image', spec.audit_order_entity, img['order_pk'],
            detail={'image_id': image_id, 'human_verified': 1 if verified else 0,
                    'human_reason': human_reason, 'event_id': event_id,
                    'verdict': verdict, 'decision_written': decision_written,
                    'bg_color_rule': bg_color_rule['id'] if bg_color_rule else None},
        )
        # ⚠️ 响应体保持原样(不返回 human_reason/verdict)—— 契约快照是三单共享实现的
        #    行为基线, 改响应体属于契约变更; 理由的价值在**落库**(审核页可显示),
        #    不在响应里 → 落库 + 审计日志即可。
        return jsonify({'success': True, 'image_id': image_id, 'human_verified': verified})

    # ── 7. POST 单条警告核查 ────────────────────────────────
    def api_record_verify_warning(record_id):
        """切换某条校验规则的核查状态（与出货 /api/v1/<kind>-orders/... 同语义）。

        Body: {rule_id, verified}
        - verified=true → 把 rule_id 写入 verified_warnings(JSON),警告折叠到下方
        - verified=false → 从 verified_warnings 移除 rule_id,警告重新弹出
        与整行 verified 字段并存:verified=1 仍代表"整行所有警告已核查"。
        """
        # 2026-12-16 A 档:逐条「已核查」同样是人工放行动作 → 同 manual-verify。
        if not has(Action.MANUAL_VERIFY):
            return jsonify({'success': False,
                            'error': '无权限执行人工核查'}), 403
        record = spec.record_model.get_by_id(record_id)
        if not record:
            return jsonify({'success': False, 'error': spec.err_record_not_found}), 404
        data = request.get_json() or {}
        rule_id = (data.get('rule_id') or '').strip()
        verified = bool(data.get('verified'))
        if not rule_id:
            return jsonify({'success': False, 'error': spec.err_rule_id}), 400
        current = spec.record_model.set_verified_warning(record_id, rule_id, verified)
        AuditLog.log(
            'verify_warning' if verified else 'unverify_warning',
            spec.audit_record_entity,
            record_id,
            detail={'rule_id': rule_id}
        )
        return jsonify({'success': True, 'verified_warnings': current,
                        'rule_id': rule_id, 'verified': verified})

    # ── 8. GET 合并图片区 ───────────────────────────────────
    def api_record_images_area(record_id):
        """某 record 的合并图片区:该 record 专属图 + 订单共享图,统一排序"""
        record = spec.record_model.get_by_id(record_id)
        if not record:
            return jsonify({'success': False, 'error': spec.err_record_not_found}), 404
        items = spec.image_model.get_combined_for_record(record['order_pk'], record_id)
        # 把每条 record_pk=None 的项标 scope=order,非 None 标 scope=record,便于前端 tooltip 决策
        for it in items:
            it['scope'] = 'order' if it.get('record_pk') is None else 'record'
        return jsonify({'success': True, 'images': items, 'count': len(items)})

    # ── 9. GET OCR/AI 详情 ──────────────────────────────────
    def api_image_ocr_detail(image_id):
        """图片 AI 比对详情:返回 OCR 原文 + 提示词 + 推理结果(给前端「详情」按钮用)。

        Returns:
          {
            'success': True,
            'detail': {
              'image_id', 'record_id', 'order_id',
              'product_name', 'specification',
              'match_status', 'match_reason',
              'human_verified',
              'ocr':  {ocr_text, ocr_engine, ai_match_status, ai_match_reason, created_at} | None,
              'ai':   {prompt_payload, ai_raw_response, ai_match_reason, ai_match_status,
                        ai_engine, prompt_version, created_at} | None,
              'human':{human_status, human_reason, operator_name, created_at} | None,
            }
          }

        - ocr 段取自最新 record_ocr 事件(同 image_id);
        - ai 段取自最新 ai_match 事件(同 record_id, 跨 image 共享);DeepSeek 调用过才有
        - human 段取自最新 human_verify 事件(同 image_id);有人点过才有
        """
        img = spec.image_model.get_by_id(image_id)
        if not img:
            return jsonify({'success': False, 'error': spec.err_image_not_found}), 404
        record = None
        if img.get('record_pk'):
            record = spec.record_model.get_by_id(img['record_pk'])

        def _latest_event(event_type: str, image_id_arg=None, record_id_arg=None,
                          order_id_arg=None):
            """取某类型下对应 image/record 的最新事件(没事件返回 None)。"""
            ev = None
            if image_id_arg is not None:
                ev = OcrMatchEvent.get_latest_by_image(image_id_arg, event_type=event_type)
            elif record_id_arg is not None:
                # ⚠️ 必须带 order_id —— 三单明细 id 空间重叠, 只按 record_id 查
                # 会取到**别的单**同 id 记录的 AI 判定(2026-12-16 第 0 批)。
                # (record_id, order_id) 联合实测可唯一定位单, 且对历史数据同样准确。
                ev = OcrMatchEvent.get_latest_by_record(
                    record_id_arg, event_type=event_type, order_id=order_id_arg)
            if ev:
                # record_source 是**内部标注**(这条事件属于哪一单),
                # 不进对外响应 → 保持三单共享端点的响应契约不变。
                ev = {k: v for k, v in ev.items() if k != 'record_source'}
            return ev

        ocr_event = _latest_event('record_ocr', image_id_arg=image_id)
        ai_event = _latest_event('ai_match', record_id_arg=img.get('record_pk'),
                                  order_id_arg=img.get('order_pk'))
        human_event = _latest_event('human_verify', image_id_arg=image_id)

        def _staff_name(staff_id):
            if not staff_id:
                return None
            conn = get_db()
            cur = conn.cursor()
            cur.execute('SELECT name FROM staff WHERE id=?', (staff_id,))
            row = cur.fetchone()
            conn.close()
            return row['name'] if row else None

        # 2026-12-14 安全:匿名调用(免登录移动端 /m/*)时裁掉敏感字段。
        #   prompt_payload = 完整 AI 提示词(还带整单所有行 + 自适应提示词)
        #   ai_raw_response = 大模型原始返回
        #   operator_name  = 人工核查人姓名
        # 移动端 UI( mobile_detail.js )只用 ocr_text / 状态 / 推理理由,
        # 裁掉这三项不影响显示 —— 但对已登录用户全部保留。
        _anonymous = session.get('operator_id') is None
        _ai_detail = dict(ai_event) if ai_event else None
        if _ai_detail and _anonymous:
            _ai_detail.pop('prompt_payload', None)
            _ai_detail.pop('ai_raw_response', None)
        _human_detail = (dict(human_event) if human_event else None)
        if _human_detail:
            # 契约冻结：verdict 是本轮新增的留痕列，不属于 ocr_detail 响应体
            # （行为快照 tests/test_order_api_contract.py 三单共用）→ 在此剔除。
            _human_detail.pop('verdict', None)
            if _anonymous:
                _human_detail.pop('operator_name', None)
            else:
                _human_detail['operator_name'] = _staff_name(human_event.get('human_verified_by'))

        return jsonify({
            'success': True,
            'detail': {
                'image_id': image_id,
                'record_id': img.get('record_pk'),
                'order_id': img.get('order_pk'),
                'product_name': (record or {}).get('product_name', '') or '',
                'specification': (record or {}).get('specification', '') or '',
                'match_status': img.get('match_status') or '',
                'match_reason': img.get('reason') or '',
                'human_verified': bool(img.get('human_verified')),
                # 2026-07-30 UX 一致性:与 refreshRowMatchBadge 升级逻辑对齐
                #   - yellow/red + human_verified=1 → green (人工覆盖)
                #   - 其他情况 → 透传 match_status
                'effective_match_status': (
                    'green'
                    if img.get('human_verified') and img.get('match_status') in ('yellow', 'red')
                    else (img.get('match_status') or '')
                ),
                'ocr': (dict(ocr_event) if ocr_event else None),
                'ai': _ai_detail,
                'human': _human_detail,
            }
        })

    # ── 10. POST 拷贝纸/日本纸 标签图 ───────────────────────
    def api_record_copy_paper_upload(rid):
        """上传拷贝纸/日本纸 标签照 → 写 <表>(source='copy_paper_label')。

        完全跳过 OCR pipeline(不做 OCR/AI 比对,仅供人工留档)。
        支持 multipart(字段名 `image`,移动端历史用 `file`)与 JSON base64(`image` 字段)。
        锁单 → 403;记录不存在 → 404;无图 → 400。
        """
        # source 常量的唯一权威定义在 blueprints/shipping.py —— 函数内 import 避免循环依赖
        from blueprints.shipping import NO_AI_LABEL_SOURCE

        # 2026-12-16 A 档补漏:往订单上挂图 = **现场采集**(只加证据,不改单据数字)
        #   → 文员/调度/仓管/司机/搬运都可:现场拍照是搬运/司机的活,
        #   用「改单据」口径会把现场作业卡死(移动端拷贝纸上传走的就是这条路径)。
        if not has(Action.CAPTURE):
            return jsonify({'success': False, 'error': '无权限上传图片'}), 403
        set_log_context(biz=spec.biz, record_id=rid, evt_src='copy_paper_upload')
        record = spec.record_model.get_by_id(rid)
        if not record:
            return jsonify({'success': False, 'error': spec.err_record_not_found}), 404
        order = spec.order_model.get_by_id(record['order_pk'])
        if order and order.get('is_locked'):
            return jsonify({'success': False,
                            'error': spec.err_copy_paper_locked}), 403

        upload_dir, month_str = get_upload_dir()

        # source 兼容:历史前端会传 'label'('count' 已随张数路径废弃),统一忽略
        if request.is_json:
            _payload = request.get_json(silent=True) or {}
            source = (_payload.get('source') or '').strip()
        else:
            source = (request.form.get('source') or '').strip()
        if source not in ('', 'label'):
            return jsonify({'success': False, 'error': spec.err_source_label}), 400

        # 两种格式都支持:multipart(字段名 `image`,移动端历史用 `file`)或 JSON base64
        files = request.files.getlist('image') or request.files.getlist('file')
        if files:
            try:
                filepath, original_name = save_one_uploaded_file(files[0], upload_dir)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
        elif request.is_json:
            _payload = request.get_json(silent=True) or {}
            try:
                filepath, original_name = save_one_base64_image(
                    _payload.get('image', ''), upload_dir)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
        else:
            return jsonify({'success': False, 'error': spec.err_no_image}), 400

        # 2026-09-09: 直接落 <表>,source='copy_paper_label'
        new_id = spec.image_model.create(
            record['order_pk'], filepath, original_name,
            source=NO_AI_LABEL_SOURCE, record_pk=rid)
        img = spec.image_model.get_by_id(new_id)
        rel_path = os.path.join(month_str, os.path.basename(filepath)).replace('\\', '/')
        img['file_path'] = filepath  # 全路径(与摆放图一致)
        img['relative_path'] = rel_path
        AuditLog.log('upload_copy_paper_image', spec.audit_order_entity,
                     record['order_pk'],
                     detail={'filename': rel_path,
                             'source': NO_AI_LABEL_SOURCE, 'record_id': rid})
        return jsonify({'success': True, 'image': img})

    # ── 路由注册（端点名与收敛前逐字一致）──────────────────
    prefix = spec.url_prefix
    k = spec.kind
    rules = [
        (prefix + '/records/<int:record_id>', 'PUT',
         'api_v1_%s_orders_update_record' % k, api_update_record),
        (prefix + '/<int:order_id>', 'DELETE',
         'api_v1_%s_orders_delete' % k, api_delete_order),
        (prefix + '/images/<int:image_id>', 'DELETE',
         'api_v1_%s_orders_delete_image' % k, api_delete_image),
        (prefix + '/images/<int:image_id>/manual-verify', 'POST',
         'api_v1_%s_orders_manual_verify_image' % k, api_manual_verify_image),
        (prefix + '/records/<int:record_id>/verify-warning', 'POST',
         'api_v1_%s_orders_record_verify_warning' % k, api_record_verify_warning),
        (prefix + '/records/<int:record_id>/images-area', 'GET',
         'api_v1_%s_orders_record_images_area' % k, api_record_images_area),
        (prefix + '/images/<int:image_id>/ocr-detail', 'GET',
         'api_v1_%s_orders_image_ocr_detail' % k, api_image_ocr_detail),
        (prefix + '/records/<int:rid>/copy-paper-images', 'POST',
         'api_v1_%s_orders_record_no_ai_label_upload' % k, api_record_copy_paper_upload),
    ]
    for rule, methods, endpoint, view in rules:
        view.__name__ = endpoint
        bp.add_url_rule(rule, endpoint=endpoint, view_func=view, methods=[methods])


__all__ = ['OrderApiSpec', 'register_order_api_endpoints', 'as_bool']
