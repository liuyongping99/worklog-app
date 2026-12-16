"""摆放图端点的共享实现（出货 / 入库 / 装柜三单共用一份）。

第 3 批「同构收敛」（2026-12-16）：三单原本各抄一份 11 个摆放图端点
（33 个函数、约 690 行），改一条规则要同步改三处 —— 这是本项目里漂移
风险最高的一处复制（出货/装柜漏掉「锁单不许删摆放图」就是这么来的，
第 2 批正确性收口时才补上）。

收敛原则（沿用 blueprints/_record_page_common.py 的既定范式）：
  · **只收行为等价的骨架**；差异全部显式写进 PlacementApiSpec 白名单，
    由 Spec 带出来，而不是在共享层里「顺手统一」。
  · **刻意不收口径不同的部分**（见下方清单）。
  · 收敛是**纯结构重构**，零行为变化 —— 行为快照护栏见
    tests/test_order_placement_contract.py（60 个用例 = 20 场景 × 3 单）。

刻意不收（三单口径确实不同，本批**不**趁机统一）：
  1. 错误文案 —— 入库整套是英文（'placement image not found' / 'order locked'），
     出货/装柜是中文。前端入库页按这些文案提示用户，改了就是改用户可见文案。
  2. /mark-scale 是否回传 placement_match —— 入库本来就不回传（前端只读 d.scale）。
  3. /loose-count 的计数字段名 —— 入库叫 loose_count，出货/装柜叫 count；
     且入库不做数字校验（模型层兜底成 0），出货/装柜直接 400。
  4. /unload 的 is_unload 取值 —— 出货回传模型层整数(0/1)，入库/装柜回传布尔。
  5. 入库不支持 base64 粘贴上传（只收 multipart）。
  6. 入库摆放图文件名前缀 inb_placement_*（出货/装柜走公共 uuid 命名）。

已知等价差异（收敛后统一，理论上不可达）：
  · record_pk == 0 时装柜原样返回 record_id=0，收敛后统一为 None ——
    record_pk 是 SQLite 自增主键，不会取到 0。
"""
import os
from dataclasses import dataclass
from typing import Any, Callable

from flask import current_app, jsonify, request

from blueprints._helpers import (
    apply_user_rotation,
    compute_placement_expected_zhi,
    get_upload_dir,
    parse_loose_yards,
    save_one_base64_image,
)
from blueprints._record_page_common import eff_zhi
from blueprints.ocr_log import set_log_context
from models.audit import AuditLog


# =====================================================================
#  共用算法（原先三单各抄一份）
# =====================================================================

def detect_cylinder_circles(image_path, log_message='圆柱端面检测失败: %s'):
    """用 OpenCV HoughCircles 检测圆柱端面(正圆),返回归一化圆列表。

    每个圆: {x, y, rx, ry},其中 (x, y) 为圆心(相对宽/高 0~1),
    rx = 半径/宽, ry = 半径/高。检测不到或出错返回 []。
    仅适用于圆柱端面正对镜头(圆形可见)的摆放照。
    """
    try:
        import cv2
        import math
        img = cv2.imread(image_path)
        if img is None:
            return []
        h, w = img.shape[:2]
        scale = min(1.0, 1000.0 / max(w, h))
        small = cv2.resize(img, None, fx=scale, fy=scale) if scale < 1 else img
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        gray = cv2.medianBlur(gray, 5)
        min_r = max(6, int(min(small.shape[:2]) * 0.02))
        max_r = int(max(small.shape[:2]) * 0.48)
        found = []
        # 多次尝试不同累加阈值,提升召回(避免漏检),最后去重
        for p2 in (18, 28, 42):
            circles = cv2.HoughCircles(
                gray, cv2.HOUGH_GRADIENT, dp=1.2,
                minDist=int(min_r * 1.6), param1=50, param2=p2,
                minRadius=min_r, maxRadius=max_r,
            )
            if circles is None:
                continue
            for c in circles[0]:
                found.append((float(c[0]), float(c[1]), float(c[2])))
        uniq = []
        for (cx, cy, r) in found:
            dup = False
            for (ox, oy, or_) in uniq:
                if math.hypot(cx - ox, cy - oy) < (r + or_) * 0.5:
                    dup = True
                    break
            if not dup:
                uniq.append((cx, cy, r))
        result = []
        for (cx, cy, r) in uniq:
            result.append({
                'x': round(cx / (w * scale), 4),
                'y': round(cy / (h * scale), 4),
                'rx': round(r / (w * scale), 4),
                'ry': round(r / (h * scale), 4),
            })
        return result
    except Exception:
        current_app.logger.exception(log_message, image_path)
        return []


def compute_placement_match(record: dict, pimgs: list) -> bool:
    """单条 record 的 placement 匹配判定(供主页渲染 + 各 placement mutation 端点回报)。

    匹配 = 该记录有摆放图,且(支匹配 且 散码匹配);支/散码若无期望则该项跳过。
    容差 0.01 容忍浮点累计误差。
    """
    if not pimgs:
        return False
    record = record or {}
    remark = record.get('remark') or ''
    qty = record.get('quantity') or ''
    unit = record.get('unit') or ''
    total = sum(eff_zhi(p) for p in pimgs)
    loose = sum(p.get('loose_count', 0) for p in pimgs)
    exp_zhi, has_zhi = compute_placement_expected_zhi(remark, qty, unit)
    exp_san, has_san = parse_loose_yards(remark)
    matched_zhi = (not has_zhi) or (abs(total - exp_zhi) <= 0.01)
    matched_san = (not has_san) or (abs(loose - exp_san) <= 0.01)
    return bool((has_zhi or has_san) and matched_zhi and matched_san)


# =====================================================================
#  差异白名单
# =====================================================================

@dataclass(frozen=True)
class PlacementApiSpec:
    """三单摆放图端点的差异白名单。

    字段分三组：
      · 身份（谁）  ：kind / url_prefix / biz / audit_entity
      · 依赖（用谁）：placement_model / record_model / order_model / save_upload
      · 差异（哪里不一样）：文案 + 行为开关

    差异**全部显式列出**；共享层不做任何「顺手统一」。
    """
    # ── 身份 ──
    kind: str
    url_prefix: str
    biz: str
    audit_entity: str
    # ── 依赖 ──
    placement_model: Any
    record_model: Any
    order_model: Any
    save_upload: Callable
    # ── 文案（刻意不统一）──
    err_image_not_found: str
    err_record_not_found: str
    err_locked_upload: str
    err_locked_delete: str
    err_no_image: str
    err_scale_not_number: str
    err_count_not_number: str
    err_xy_not_number: str
    err_xy_out_of_range: str
    # ── 行为开关（刻意不统一）──
    supports_base64: bool = True
    mark_scale_include_match: bool = True
    loose_count_key: str = 'count'
    loose_count_validate: bool = True
    unload_return_int: bool = True
    detect_log_message: str = '圆柱端面检测失败: %s'


# =====================================================================
#  端点实现（11 个，三单共用）
# =====================================================================

def register_placement_endpoints(bp, spec: PlacementApiSpec):
    """把 11 个摆放图端点注册到 bp（出货/入库/装柜共用同一份实现）。

    端点名与路由与收敛前**逐字一致**（api_v1_<kind>_orders_placement_*），
    避免任何依赖端点名的调用方失效。
    """

    # ── 内部工具 ────────────────────────────────────────────
    def _get_or_404(image_id):
        """返回 (img, err_response)；err_response 非 None 时调用方直接 return。"""
        img = spec.placement_model.get_by_id(image_id)
        if not img:
            return None, (jsonify({'success': False,
                                    'error': spec.err_image_not_found}), 404)
        return img, None

    def _match_response(img):
        """placement 端点 mutation 后的标准回报字段（record_id + placement_match）。"""
        record_pk = (img or {}).get('record_pk')
        if not record_pk:
            return {'record_id': None, 'placement_match': False}
        record = spec.record_model.get_by_id(record_pk)
        pimgs = spec.placement_model.get_by_record(record_pk)
        return {
            'record_id': record_pk,
            'placement_match': compute_placement_match(record or {}, pimgs),
        }

    # ── 1. 上传摆放图 ───────────────────────────────────────
    def api_record_placement_upload(record_id):
        """上传商品行的摆放图(多文件/单 base64),不触发 OCR,source='placement' → 201"""
        set_log_context(biz=spec.biz, record_id=record_id)
        record = spec.record_model.get_by_id(record_id)
        if not record:
            return jsonify({'success': False,
                            'error': spec.err_record_not_found}), 404
        order = spec.order_model.get_by_id(record['order_pk'])
        if order and order.get('is_locked'):
            return jsonify({'success': False, 'error': spec.err_locked_upload}), 403

        upload_dir, month_str = get_upload_dir()
        saved = []
        files = request.files.getlist('image')
        if files:
            for f in files:
                try:
                    filepath, original_name = spec.save_upload(f, upload_dir)
                except ValueError as e:
                    return jsonify({'success': False, 'error': str(e)}), 400
                rotate_deg = request.form.get('rotate_deg')
                try:
                    filepath = apply_user_rotation(filepath, rotate_deg)
                except ValueError as e:
                    return jsonify({'success': False, 'error': str(e)}), 400
                image_id = spec.placement_model.create(
                    order_pk=record['order_pk'], record_pk=record_id,
                    file_path=filepath, original_name=original_name,
                )
                rel_path = os.path.join(month_str, os.path.basename(filepath)).replace('\\', '/')
                img = spec.placement_model.get_by_id(image_id)
                saved.append({
                    'image_id': image_id, 'image': rel_path, 'original_name': original_name,
                    'sort_order': img['sort_order'], 'circles': [],
                })
        elif spec.supports_base64 and request.is_json:
            data = request.get_json() or {}
            try:
                filepath, original_name = save_one_base64_image(
                    data.get('image', ''), upload_dir)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
            rotate_deg = data.get('rotate_deg')
            try:
                filepath = apply_user_rotation(filepath, rotate_deg)
            except ValueError as e:
                return jsonify({'success': False, 'error': str(e)}), 400
            image_id = spec.placement_model.create(
                order_pk=record['order_pk'], record_pk=record_id,
                file_path=filepath, original_name=original_name,
            )
            rel_path = os.path.join(month_str, os.path.basename(filepath)).replace('\\', '/')
            saved.append({
                'image_id': image_id, 'image': rel_path, 'original_name': original_name,
                'circles': [],
            })
        else:
            return jsonify({'success': False, 'error': spec.err_no_image}), 400

        for s in saved:
            AuditLog.log('upload_placement_image', spec.audit_entity, record['order_pk'],
                         detail={'filename': s['image'], 'record_id': record_id})
        return jsonify({'success': True, 'images': saved, 'count': len(saved)}), 201

    # ── 2. 列出某行的全部摆放图 ─────────────────────────────
    def api_record_placement_list(record_id):
        """列出某商品行所有摆放图(含计数点)。"""
        images = spec.placement_model.get_by_record(record_id)
        return jsonify({'success': True, 'images': images})

    # ── 3. 删除摆放图 ───────────────────────────────────────
    def api_placement_delete(image_id):
        """删除一张摆放图(连带计数点 + 物理文件)。

        锁单的订单不允许删摆放图 —— 删图 = 删证据(连带清掉这张图上的全部
        计数点),与「上传摆放图」同属**改单据内容**,必须受 is_locked 保护。
        ⚠️ 现场**点数 / 录散码 / 勾卸载**不在此列 —— 那是发货流程的一部分,
        生产库实测 83% 的计数点都发生在已锁单上,一刀切拦会打断现场作业;
        那一类改动改走「留痕」口径(见 models/order_placements.py)。
        """
        img, err = _get_or_404(image_id)
        if err:
            return err
        order = spec.order_model.get_by_id(img['order_pk'])
        if order and order.get('is_locked'):
            return jsonify({'success': False, 'error': spec.err_locked_delete}), 403
        spec.placement_model.delete(image_id)
        return jsonify({'success': True})

    # ── 4. 取单张摆放图 ─────────────────────────────────────
    def api_placement_get(image_id):
        """获取单张摆放图(含计数点)。"""
        img, err = _get_or_404(image_id)
        if err:
            return err
        return jsonify({'success': True, 'image': img})

    # ── 5. OpenCV 重检圆柱端面 ──────────────────────────────
    def api_placement_detect(image_id):
        """重新用 OpenCV 检测圆柱端面(可反复重试以提高召回)。返回 circles。"""
        img, err = _get_or_404(image_id)
        if err:
            return err
        circles = detect_cylinder_circles(img['file_path'], spec.detect_log_message)
        spec.placement_model.set_circles(image_id, circles)
        return jsonify({'success': True, 'circles': circles})

    # ── 6. 计数点缩放 ───────────────────────────────────────
    def api_placement_mark_scale(image_id):
        """设置该摆放图计数数字的整体系缩放比例(弹框放大/缩小按钮)。body: {scale}。"""
        img, err = _get_or_404(image_id)
        if err:
            return err
        data = request.get_json() or {}
        try:
            scale = float(data.get('scale', 1))
        except (TypeError, ValueError):
            return jsonify({'success': False,
                            'error': spec.err_scale_not_number}), 400
        scale = spec.placement_model.set_mark_scale(image_id, scale)
        body = {'success': True, 'scale': scale,
                'marks': spec.placement_model.get_marks(image_id)}
        if spec.mark_scale_include_match:
            body.update(_match_response(img))
        return jsonify(body)

    # ── 7. 散码数 ───────────────────────────────────────────
    def api_placement_loose_count(image_id):
        """设置该摆放图的散码数量(点数弹框内「散码」按钮录入)。body: {count}。"""
        img, err = _get_or_404(image_id)
        if err:
            return err
        data = request.get_json() or {}
        if spec.loose_count_validate:
            try:
                count = int(round(float(data.get('count', 0))))
            except (TypeError, ValueError):
                return jsonify({'success': False,
                                'error': spec.err_count_not_number}), 400
        else:
            count = data.get('count', 0)
        count = spec.placement_model.set_loose_count(image_id, count)
        return jsonify({'success': True, spec.loose_count_key: count,
                        **_match_response(img)})

    # ── 8. 直接输入支数 ─────────────────────────────────────
    def api_placement_manual_count(image_id):
        """设置该摆放图直接输入的支数(点数弹框内「输入支数」按钮录入)。body: {count}。

        count 为 null / 空字符串 → 清除直接输入,回退到点击计数(n_marks);
        为整数(含 0) → 以该值为准,并清空点击计数点(二者互斥)。
        """
        img, err = _get_or_404(image_id)
        if err:
            return err
        data = request.get_json() or {}
        raw = data.get('count')
        if raw is None or raw == '':
            count = None
        else:
            try:
                count = int(round(float(raw)))
            except (TypeError, ValueError):
                return jsonify({'success': False,
                                'error': spec.err_count_not_number}), 400
        count = spec.placement_model.set_manual_count(image_id, count)
        return jsonify({'success': True, 'manual_count': count, **_match_response(img)})

    # ── 9. 点一枚计数点 ─────────────────────────────────────
    def api_placement_mark_add(image_id):
        """在摆放图上点一枚计数点。body: {x_ratio, y_ratio, r}(0~1)。返回最新计数点列表。"""
        img, err = _get_or_404(image_id)
        if err:
            return err
        data = request.get_json() or {}
        try:
            x = float(data.get('x_ratio'))
            y = float(data.get('y_ratio'))
        except (TypeError, ValueError):
            return jsonify({'success': False,
                            'error': spec.err_xy_not_number}), 400
        if not (0 <= x <= 1) or not (0 <= y <= 1):
            return jsonify({'success': False,
                            'error': spec.err_xy_out_of_range}), 400
        r = data.get('r')
        if r is not None:
            try:
                r = float(r)
            except (TypeError, ValueError):
                r = 0.0
            if not (0 <= r <= 1):
                r = 0.0
        else:
            r = 0.0
        spec.placement_model.add_mark(image_id, x, y, mark_r=r)
        return jsonify({'success': True,
                        'marks': spec.placement_model.get_marks(image_id),
                        **_match_response(img)})

    # ── 10. 撤销最近一枚计数点 ──────────────────────────────
    def api_placement_mark_undo(image_id):
        """撤销最近一枚计数点(连续可撤销)。返回剩余计数点列表。"""
        img, err = _get_or_404(image_id)
        if err:
            return err
        marks = spec.placement_model.delete_last_mark(image_id)
        return jsonify({'success': True, 'marks': marks, **_match_response(img)})

    # ── 11. 勾选 / 取消「卸载货物」 ──────────────────────────
    def api_placement_unload(image_id):
        """勾选 / 取消「卸载货物」(点数弹框内卸载 checkbox)。body: {unload: bool}。

        is_unload=1 时,record 总数扣减(模型层 signed_count 取负);影响 placement_match。
        """
        img, err = _get_or_404(image_id)
        if err:
            return err
        data = request.get_json() or {}
        raw = data.get('unload')
        flag = bool(raw) if raw is not None else False
        stored = spec.placement_model.set_unload(image_id, flag)
        is_unload = stored if spec.unload_return_int else bool(stored)
        return jsonify({'success': True, 'is_unload': is_unload, **_match_response(img)})

    # ── 路由注册（端点名与收敛前逐字一致）──────────────────
    prefix = spec.url_prefix
    rules = [
        (prefix + '/records/<int:record_id>/placement-images', 'POST',
         'api_v1_%s_orders_record_placement_upload' % spec.kind,
         api_record_placement_upload),
        (prefix + '/records/<int:record_id>/placement-images', 'GET',
         'api_v1_%s_orders_record_placement_list' % spec.kind,
         api_record_placement_list),
        (prefix + '/placement-images/<int:image_id>', 'DELETE',
         'api_v1_%s_orders_placement_delete' % spec.kind, api_placement_delete),
        (prefix + '/placement-images/<int:image_id>', 'GET',
         'api_v1_%s_orders_placement_get' % spec.kind, api_placement_get),
        (prefix + '/placement-images/<int:image_id>/detect', 'POST',
         'api_v1_%s_orders_placement_detect' % spec.kind, api_placement_detect),
        (prefix + '/placement-images/<int:image_id>/mark-scale', 'POST',
         'api_v1_%s_orders_placement_mark_scale' % spec.kind, api_placement_mark_scale),
        (prefix + '/placement-images/<int:image_id>/loose-count', 'POST',
         'api_v1_%s_orders_placement_loose_count' % spec.kind, api_placement_loose_count),
        (prefix + '/placement-images/<int:image_id>/manual-count', 'POST',
         'api_v1_%s_orders_placement_manual_count' % spec.kind, api_placement_manual_count),
        (prefix + '/placement-images/<int:image_id>/marks', 'POST',
         'api_v1_%s_orders_placement_mark_add' % spec.kind, api_placement_mark_add),
        (prefix + '/placement-images/<int:image_id>/marks/last', 'DELETE',
         'api_v1_%s_orders_placement_mark_undo' % spec.kind, api_placement_mark_undo),
        (prefix + '/placement-images/<int:image_id>/unload', 'POST',
         'api_v1_%s_orders_placement_unload' % spec.kind, api_placement_unload),
    ]
    for rule, methods, endpoint, view in rules:
        view.__name__ = endpoint
        bp.add_url_rule(rule, endpoint=endpoint, view_func=view, methods=[methods])


__all__ = [
    'PlacementApiSpec', 'register_placement_endpoints',
    'detect_cylinder_circles', 'compute_placement_match',
]
