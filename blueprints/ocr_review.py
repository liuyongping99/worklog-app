# -*- coding: utf-8 -*-
"""OCR 样本审核页蓝图（golden set 人工定性入口）。

设计契约（2026-12-14）：
  1. 样本来源实时只读查 `ocr_match_event`，逻辑与 scratchtools/_export_ocr_samples.py
     同源（三元组关联图片表、品名回填、OCR 原文回填、退化类型反推），不在库里存样本副本。
  2. 审核结论**不写主库**，存独立 JSON（scratchtools/ocr_review_decisions.json），
     零备份风险，供后续 golden set / pytest 门禁读取。
  3. 页面核心是**展示原图**——用户必须看着图才能判断是「识别错误」还是「业务放行」。
     原图 URL 复用 /upload/<相对路径>，断链的显示占位，不硬凑。
  4. 三档结论：识别错误-纳入 / 业务放行-排除 / 存疑。「业务放行」永不进 golden set。

端点：
  GET  /ocr-review                       渲染审核页
  GET  /api/v1/ocr-review/samples        样本列表（含审核状态）JSON
  POST /api/v1/ocr-review/decision       写入/更新一条审核结论
  GET  /api/v1/ocr-review/decisions      导出全部审核结论 JSON
"""
import json
import os
import sys
from datetime import datetime

from flask import Blueprint, render_template, request, jsonify, current_app

from models._db import get_db
from models._paths import BASE_DIR, to_relative_path

bp = Blueprint('ocr_review', __name__)

# 审核结论独立存储（不碰主库）
DECISIONS_PATH = os.environ.get(
    'OCR_REVIEW_DECISIONS',
    os.path.join(BASE_DIR, 'scratchtools', 'ocr_review_decisions.json'),
)

VALID_DECISIONS = ('识别错误-纳入', '业务放行-排除', '存疑')

# 退化类型 -> 实际走的 OCR 算法说明（与 ocr_engine.extract_text 三分支同源）。
# 注意：事件表未记录当时真实 kind，这里的 kind 是按品名反推的「应走算法」，
# 页面必须带 source 标注，不得冒充实录。
OCR_ALGORITHMS = {
    'form_nolines': {
        'name': '无表格线分行 OCR（褶皱/磅布三文治）',
        'short': '分行OCR（_wrinkle_ocr 激进实例）',
        'model': '_wrinkle_ocr（检测阈值 0.15/0.30，激进）',
        'method': '按行带切分逐行识别 → 再跑一遍反光抑制图逐行识别 → 逐行合并补全（防漏「厚度」行）；结果与整图 OCR 择优取字符多者。',
        'applicable': '黑/白磅布三文治、B级磅布三文治、7P环保磅布三文治（实物照片、无表格线、易褶皱/塑膜反光）',
        'passes': '分行 ×2（原图 + glare 兜底）+ 整图择优',
    },
    'glare': {
        'name': '反光抑制 OCR（无纺布）',
        'short': '反光抑制（_ocr 标准实例）',
        'model': '_ocr（检测阈值 0.2/0.4，标准）',
        'method': '多尺度 Retinex 去光照（log(I)−log(blur(I))）抑制透明膜高光后，走整图 OCR。',
        'applicable': '无纺布（透明膜包裹、高光淹没黑字）',
        'passes': '1 遍（预处理后整图）',
    },
    'redstamp': {
        'name': '红章擦除 OCR（杂胶/纯胶）',
        'short': '红章擦除（_ocr 标准实例）',
        'model': '_ocr（检测阈值 0.2/0.4，标准）',
        'method': '原图 / 红章擦除 / 锐化（抓手写数字）/ 灰度（去红通道污染）四遍 OCR 取优；打分首键为厚度正则「数字.数字」，专压红章把 0.8 串成 928 的错读； winner 首行被擦掉时从原图借回。',
        'applicable': '杂胶、纯胶、环保磅布三文治（带检验合格红章、印刷体+手写体混排）',
        'passes': '4 遍取优（原图/擦红/锐化/灰度）',
    },
    'default': {
        'name': '默认整图 OCR（无退化处理）',
        'short': '默认整图（_ocr 标准实例）',
        'model': '_ocr（检测阈值 0.2/0.4，标准）',
        'method': '不做退化预处理，整图直接 OCR，按 Y 坐标聚类行数后拼接文本。',
        'applicable': '未命中退化白名单的普通商品',
        'passes': '1 遍（整图）',
    },
    'unknown': {
        'name': '算法未知（品名缺失，无法判定）',
        'short': '未知',
        'model': '—',
        'method': '该事件品名为空，无法按品名反推退化类型；需人工看图判断。',
        'applicable': '—',
        'passes': '—',
    },
}


def _algo_of(kind, kind_source):
    """把 kind 映射成中文算法说明，并如实标注来源是反推还是实录。"""
    key = 'default' if kind.startswith('default') else (kind or 'unknown')
    info = dict(OCR_ALGORITHMS.get(key, OCR_ALGORITHMS['unknown']))
    info['kind'] = kind or ''
    info['source'] = kind_source or ''
    info['is_inferred'] = True  # 当前所有 kind 都是品名反推，非事件实录
    return info


# 三页图片表 + 明细表映射
PAGES = {
    'shipping': ('shipping_images', 'shipping_records'),
    'inbound': ('inbound_images', 'inbound_records'),
    'loading': ('loading_order_images', 'loading_order_records'),
}


def _kind_of(product_name):
    """退化类型反推（按品名，与 ocr_preprocess_kind 同源）。"""
    if not product_name:
        return ('', '空品名')
    try:
        from blueprints.ocr_engine import ocr_preprocess_kind
        kind = ocr_preprocess_kind(product_name)
        if kind:
            return (kind, '品名反推')
    except Exception:
        pass
    name = product_name
    if any(v in name for v in ('白磅布三文治', '黑磅布三文治', 'B级 磅布三文治', '7P环保磅布三文治')):
        return ('form_nolines', '本地子串')
    if '无纺布' in name:
        return ('glare', '本地子串')
    if any(v in name for v in ('杂胶', '纯胶', '环保磅布三文治', '鱼鳞布', 'LB特软',
                               '环保路华里', '路华里', 'HA猪皮纹', '环保HA猪皮纹')):
        return ('redstamp', '本地子串')
    return ('default(无退化处理)', '品名未命中白名单')


def _build_page_index(conn):
    index = {}
    for page, (img_table, rec_table) in PAGES.items():
        rec_map = {}
        try:
            for rid, pn, sp in conn.execute(
                f'SELECT id, product_name, specification FROM {rec_table}'
            ).fetchall():
                rec_map[rid] = (pn or '', sp or '')
        except Exception as e:
            print(f'[WARN] {rec_table}: {e}', file=sys.stderr)
        try:
            rows = conn.execute(
                f'SELECT id, record_pk, order_pk, file_path FROM {img_table}'
            ).fetchall()
        except Exception as e:
            print(f'[WARN] {img_table}: {e}', file=sys.stderr)
            continue
        for iid, rpk, opk, fpath in rows:
            pn, sp = rec_map.get(rpk, ('', ''))
            index.setdefault(iid, []).append((page, rpk, opk, fpath, pn, sp))
    return index


def _resolve_image(index, iid, rid, oid):
    cands = index.get(iid, [])
    if not cands:
        return ('', '', False, '未找到', '', '')
    for page, rpk, opk, fpath, pn, sp in cands:
        if rpk == rid and opk == oid:
            return (page, fpath, bool(fpath and os.path.exists(fpath)), '三元组', pn, sp)
    for page, rpk, opk, fpath, pn, sp in cands:
        if rpk == rid:
            return (page, fpath, bool(fpath and os.path.exists(fpath)), '记录ID', pn, sp)
    page, rpk, opk, fpath, pn, sp = cands[0]
    return (page, fpath, bool(fpath and os.path.exists(fpath)), '仅图ID(可能串页)', pn, sp)


def _load_decisions():
    if not os.path.exists(DECISIONS_PATH):
        return {}
    try:
        with open(DECISIONS_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_decisions(data):
    tmp = DECISIONS_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DECISIONS_PATH)


def build_samples():
    """实时构建样本列表（只读主库）。"""
    conn = get_db()
    try:
        rows = conn.execute('''
            SELECT id AS event_id, event_type, record_id, image_id, order_id,
                   ocr_text, ocr_engine, ai_engine, ai_match_status, ai_match_score,
                   ai_match_reason, product_name, specification, prompt_version,
                   human_status, human_reason, created_at
            FROM ocr_match_event
            WHERE ai_match_status IN ('red','yellow') OR human_status = 'green'
            ORDER BY created_at DESC
        ''').fetchall()
        index = _build_page_index(conn)
        ocr_detail = {}
        for ev in conn.execute('''
            SELECT image_id, ocr_text, ocr_engine, ai_engine, ai_match_status,
                   ai_match_score, ai_match_reason, prompt_version
            FROM ocr_match_event
            WHERE image_id IS NOT NULL AND event_type = 'record_ocr'
            ORDER BY created_at ASC, id ASC
        ''').fetchall():
            ocr_detail[ev['image_id']] = ev
    finally:
        conn.close()

    seen = set()
    decisions = _load_decisions()
    out = []
    for r in rows:
        iid = r['image_id']
        key = (iid, r['record_id'], r['order_id'])
        if key in seen:
            continue
        seen.add(key)

        page, fpath, exists, match_way, pn_from_rec, sp_from_rec = _resolve_image(
            index, iid, r['record_id'], r['order_id'])
        product_name = r['product_name'] or pn_from_rec
        specification = r['specification'] or sp_from_rec
        kind, kind_src = _kind_of(product_name)
        algorithm = _algo_of(kind, kind_src)

        detail = ocr_detail.get(iid)
        ocr_text = r['ocr_text'] or (detail['ocr_text'] if detail else '') or ''
        ocr_engine = r['ocr_engine'] or (detail['ocr_engine'] if detail else '') or ''
        ai_engine = r['ai_engine'] or (detail['ai_engine'] if detail else '') or ''
        ai_score = r['ai_match_score'] if r['ai_match_score'] is not None else (
            detail['ai_match_score'] if detail and detail['ai_match_score'] is not None else '')
        ai_reason = r['ai_match_reason'] or (detail['ai_match_reason'] if detail else '') or ''
        ocr_from = '事件自带' if r['ocr_text'] else ('同图OCR回填' if ocr_text else '无')

        if r['ai_match_status'] in ('red', 'yellow') and r['human_status'] == 'green':
            category = '人工翻绿(理由未知)'
        elif r['ai_match_status'] in ('red', 'yellow'):
            category = 'AI不通过'
        else:
            category = 'AI绿但人工核查'

        event_id = r['event_id']
        dec = decisions.get(str(event_id), {})
        rel = to_relative_path(fpath)
        out.append({
            'event_id': event_id,
            'page': page,
            'category': category,
            'kind': kind,
            'kind_source': kind_src,
            'algorithm': algorithm,
            'match_way': match_way,
            'record_id': r['record_id'],
            'image_id': iid,
            'order_id': r['order_id'],
            'product_name': product_name,
            'specification': specification,
            'ocr_engine': ocr_engine,
            'ai_engine': ai_engine,
            'ocr_source': ocr_from,
            'ai_status': r['ai_match_status'] or '',
            'ai_score': ai_score,
            'ai_reason': ai_reason,
            'human_status': r['human_status'] or '',
            'image_exists': bool(exists),
            'image_url': ('/upload/' + rel) if (exists and rel) else '',
            'file_path': fpath or '',
            'ocr_text': ocr_text,
            'created_at': r['created_at'],
            'review': dec,
        })
    return out


@bp.route('/ocr-review')
def review_page():
    return render_template('ocr-review.html')


@bp.route('/api/v1/ocr-review/samples')
def api_samples():
    try:
        samples = build_samples()
    except Exception:
        current_app.logger.exception('build_samples 失败')
        return jsonify({'success': False, 'error': '样本查询失败'}), 500
    return jsonify({'success': True, 'samples': samples, 'total': len(samples)})


@bp.route('/api/v1/ocr-review/decision', methods=['POST'])
def api_decision():
    body = request.get_json(silent=True) or {}
    event_id = str(body.get('event_id', '')).strip()
    decision = str(body.get('decision', '')).strip()
    reviewer = str(body.get('reviewer', '')).strip()
    note = str(body.get('note', '')).strip()
    if not event_id or decision not in VALID_DECISIONS:
        return jsonify({'success': False, 'error': 'event_id 或 decision 非法'}), 400
    data = _load_decisions()
    data[event_id] = {
        'decision': decision,
        'reviewer': reviewer,
        'note': note,
        'reviewed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }
    try:
        _save_decisions(data)
    except Exception:
        current_app.logger.exception('写审核结论失败')
        return jsonify({'success': False, 'error': '保存失败'}), 500
    return jsonify({'success': True, 'decision': data[event_id]})


@bp.route('/api/v1/ocr-review/decisions')
def api_decisions():
    return jsonify({'success': True, 'decisions': _load_decisions()})
