# -*- coding: utf-8 -*-
"""OCR 文本解析层：字段归一化 / 行分组 / 自适应阈值 / paddleocr 结果解析。

从 blueprints/ocr_engine.py 拆出（2026-12-10，拆分第 3 步）。
依赖 product_knowledge 层（_complete_product_value / _load_product_names /
_QTY_UNIT_RE / _UNIT_MAP / _SPEC_INDICATOR_RE），这些经门面 re-export 可见。
blueprints/ocr_engine.py 保留为兼容门面并 re-export 本模块全部符号。
"""
import logging
import re
from typing import Optional

import numpy as np

from blueprints.ocr.product_knowledge import (
    _QTY_UNIT_RE, _SPEC_INDICATOR_RE, _UNIT_MAP,
    _complete_product_value, _load_product_names,
)

logger = logging.getLogger('ocr.engine')

_KNOWN_FIELD_PREFIXES = [
    '品名', '厚度', '手感', '底布', '成份', '规格', '包装',
    '尺寸', '颜色', '成份含量', '门幅', '克重', '材质', '面料', '里料',
    '规格型号', '纱织', '纱支', '纱织密度', '规格参数',
]

_KNOWN_FIELD_PREFIX_SET = set(_KNOWN_FIELD_PREFIXES)

_RIGHT_FIRST_TO_PREFIX = {
    '名': '品', '度': '厚', '感': '手', '布': '底',
    '格': '规', '份': '成', '装': '包', '寸': '尺',
    '色': '颜', '料': '面', '量': '成', '幅': '门',
    '重': '克', '织': '纱', '支': '纱', '号': '规',
}

def _normalize_field_line(line_text):
    """v2.3: 基于右列首字推断字段名前缀的规范化。

    Examples:
      '品度：1.0mm'        -> '厚度：1.0mm'    (OCR 漏了'厚'前缀,反查修复)
      '口名：磅布三文治'    -> '品名：磅布三文治' (前 1 字相似修正)
      '主厚度：0.6mm'      -> '厚度：0.6mm'    (前 2 字 endswith 期望前缀)
      '手底布：磅布'       -> '底布：磅布'      (前 2 字 endswith 期望前缀)
      '厚手感：中性'        -> '手感：中性'      (前 2 字 endswith 期望前缀)
      '品名：磅布三文治'    -> 不改 (已对齐)
      '：加硬'             -> 不改 (无前缀,跳过)
    """
    import re as _re
    if not line_text:
        return line_text
    s = line_text.strip()
    # 提取前缀(0-3 个汉字,以第一个 ：或 : 切分)
    m = _re.match(r'^([\u4e00-\u9fff]{0,3})[：:](.*)$', s)
    if not m:
        return line_text
    pre, rest = m.group(1), m.group(2)
    rest_stripped = rest.lstrip('：:').strip()

    # Case 1: 前缀是字典已知全词 - 不动
    if pre in _KNOWN_FIELD_PREFIX_SET:
        return line_text

    # Case 2: 无前缀 - 不动
    if not pre:
        return line_text

    # Case 3+: 用右列首字反查
    right_first = rest_stripped[:1] if rest_stripped else ''
    expected = _RIGHT_FIRST_TO_PREFIX.get(right_first)

    if len(pre) == 1:
        # 单字前缀:校验与右列首字是否匹配
        if expected == pre:
            return line_text  # 已对齐
        if expected and rest_stripped:
            return expected + '：' + rest_stripped
    elif len(pre) >= 2:
        # 多字前缀(可能是「手底」「厚手」「主厚」等冗余);
        # 若以 expected 结尾,修剪前缀,只保留 expected。
        if expected and pre.endswith(expected) and rest_stripped:
            return expected + '：' + rest_stripped

    # Case 5: 都不匹配,RapidFuzz 兜底。
    # 同时尝试 fuzz.partial_ratio 应对 整词不似但子串重叠的场景
    # (例如「口名」vs「品名」仅 1/3 字匹配)。score_cutoff 放宽到 60。
    try:
        from rapidfuzz import process, fuzz
        best_ratio = process.extractOne(
            pre, _KNOWN_FIELD_PREFIXES, scorer=fuzz.ratio, score_cutoff=60)
        best_partial = process.extractOne(
            pre, _KNOWN_FIELD_PREFIXES, scorer=fuzz.partial_ratio, score_cutoff=60)
        best = best_ratio or best_partial
        if best:
            return best[0] + '：' + (rest_stripped or rest)
    except Exception:
        pass
    return line_text

_FORM_ROW_PREFIXES = ['品名', '厚度', '手感', '底布']

def _value_matches_expected_row(value, row_name):
    """值是否匹配指定行的预期内容类型。

    Args:
        value: 字段冒号后的值(已 strip)。
        row_name: 期期的字段名(品名/厚度/手感/底布)。
    Returns:
        bool
    """
    import re as _re
    if not value:
        return False
    v = value.strip()
    if row_name == '手感':
        return v in ('加硬', '中性', '软性', '硬性', '加软', '硬', '软')
    if row_name == '厚度':
        return bool(_re.match(r'^\d+(\.\d+)?\s*m?m?$', v))
    if row_name in ('品名', '底布'):
        if '布' in v:
            return True
        for fab in ('棉', '涤', '麻', '丝', '绒', '无纺', '纺'):
            if fab in v:
                return True
        return False
    return False

def _normalize_row_by_position(lines, nrows=4):
    """Direction 2: 行位置 + 值模式 感知纠错。

    对 OCR 分行后的 nrows 行, 按行位置先验(磅布三文治固定顺序
    品名/厚度/手感/底布)配合值模式检测, 强制校正错误的字段名前缀。

    Args:
        lines: 行文本列表(每个含「：」或「:」分隔符)。
        nrows: 期期行数, 默认 4。
    Returns:
        校正后的行文本列表(同长度)。
    """
    out = list(lines)
    for i, ln in enumerate(out):
        if i >= len(_FORM_ROW_PREFIXES) or i >= nrows:
            break
        expected = _FORM_ROW_PREFIXES[i]
        if not ln:
            continue
        for sep in ('：', ':'):
            if sep in ln:
                pre, _, val = ln.partition(sep)
                pre = pre.strip()
                val = val.strip()
                # 1) 前缀已正确 -> 不动
                if pre == expected:
                    break
                # 2) 值非空且匹配期期行模式 -> 强制纠正
                if val and _value_matches_expected_row(val, expected):
                    out[i] = expected + '：' + val
                break
        else:
            # 行内无分隔符: 视为纯值行, 按位置补前缀
            ln_strip = ln.lstrip('：:').strip()
            if ln_strip and _value_matches_expected_row(ln_strip, expected):
                out[i] = expected + '：' + ln_strip
    return out

def _classify_line_value(val, prefix=''):
    """根据值(或前缀+值)分类到 4 行之一, 返回 品名/厚度/手感/底布/None。"""
    import re as _re
    if not val:
        return None
    v = val.strip()
    # 手感离散值
    if v in ('加硬', '中性', '软性', '硬性', '加软', '硬', '软'):
        return '手感'
    # 厚度: 数字+mm
    if _re.match(r'^\d+(\.\d+)?\s*m?m?$', v):
        return '厚度'
    # fabric: 含布或纺织字
    if '布' in v or any(fab in v for fab in ('棉', '涤', '麻', '丝', '绒')):
        if prefix == '品名':
            return '品名'
        if prefix == '底布':
            return '底布'
        return None  # ambiguous, 由 D3 按长度决定
    return None

def _is_prefix_junk_value(val):
    """识别竖向列粘连产物(如「名度感布」「度感布」「品厚手底」)。

    2026-12-16(事件 5337/1144):标签左列竖排「品厚手底」与右列首字竖列
    「名度感布」被整图 OCR 识别成独立行时,会被 D3 当作底布候选;它含行
    前缀特征字(名/厚/度/手/感/底)≥2 个,而合法品名/底布(磅布/磅布三文治/
    HA猪皮纹等)最多含 0~1 个(布不在此集合)。
    """
    if not val:
        return False
    return sum(1 for ch in val if ch in '名厚度手感底') >= 2


def _reorder_by_value(lines, nrows=4):
    """D3: 按值分类后, 按 _FORM_ROW_PREFIXES 顺序输出 4 行。

    即使 OCR 错把厚度值放到了品名行, D3 仍按值的实际类型重排。
    品名/底布 ambiguous 时用长度消歧: 长的当品名, 短的当底布。
    """
    by_field = {'品名': [], '厚度': [], '手感': [], '底布': []}
    fabric_pool = []
    for ln in lines:
        pre, val = '', ''
        for sep in ('：', ':'):
            if sep in ln:
                pre, _, val = ln.partition(sep)
                pre = pre.strip()
                val = val.strip()
                break
        else:
            val = ln.lstrip('：:').strip()
        # 2026-12-16: 丢弃「名度感布」类竖向列粘连噪声,避免它按长度抢走底布
        if val and _is_prefix_junk_value(val):
            continue
        f = _classify_line_value(val, prefix=pre)
        if f and f in by_field:
            by_field[f].append(val)
        elif '布' in val or any(fab in val for fab in ('棉', '涤', '麻', '丝', '绒')):
            fabric_pool.append(val)
    # 品名/底布消歧
    all_fab = (by_field['品名'] + by_field['底布'] + fabric_pool)
    if len(all_fab) >= 2:
        all_fab_sorted = sorted(set(all_fab), key=lambda x: -len(x))
        # 已正确分类的保留; ambiguous 的按长度分配
        if not by_field['品名']:
            by_field['品名'] = [all_fab_sorted[0]]
        if not by_field['底布']:
            remaining = [v for v in all_fab_sorted[1:] if v not in by_field['品名']]
            by_field['底布'] = remaining[:1]
    out = []
    for f in _FORM_ROW_PREFIXES:
        items = by_field[f]
        if items:
            out.append(f + '：' + items[0])
        else:
            out.append('')
    return out

def _apply_business_dict(lines):
    """D4: 对每行应用业务词典补全。

    只对品名行 (前缀含「品名」) 的 value 调用 _complete_product_value。
    其他字段 (厚度/手感/底布) 都是离散或结构化值, 不走词典补全。
    """
    out = []
    for ln in lines:
        if not ln:
            out.append(ln)
            continue
        # 找分隔符
        pre, _, val = '', '', ''
        for sep in ('：', ':'):
            if sep in ln:
                pre, _, val = ln.partition(sep)
                break
        else:
            val = ln.lstrip('：:').strip()
        pre = pre.strip()
        if pre == '品名' and val:
            new_val = _complete_product_value(val)
            if new_val != val:
                out.append('品名：' + new_val)
                continue
        out.append(ln)
    return out

def _extract_lines(ocr_result):
    """从 PaddleOCR 结果中提取文本行，返回 [(text, y_center, x_min), ...]。

    PaddleOCR 3.x 返回格式: [page_results]
    每个 page_result 是 [[[bbox], [text, confidence]], ...]
    """
    if not ocr_result or not ocr_result[0]:
        return []
    lines = []
    for item in ocr_result[0]:
        if not item or len(item) < 2:
            continue
        bbox = item[0]          # [[x0,y0],[x1,y1],[x2,y2],[x3,y3]]
        text = item[1][0]       # 识别的文本
        if not text or not text.strip():
            continue
        ys = [p[1] for p in bbox]
        xs = [p[0] for p in bbox]
        y_center = sum(ys) / len(ys)
        x_min = min(xs)
        lines.append((text.strip(), y_center, x_min))
    # 按 Y 坐标（上到下）、X 坐标（左到右）排序
    lines.sort(key=lambda t: (t[1], t[2]))
    return lines

def _group_into_rows(lines, y_threshold=None):
    """将同行的文本片段拼接。Y 坐标差距 < y_threshold 视为同行。

    Args:
        lines: list[(text, y_center, x_min)] 已排序的 OCR 文本行
        y_threshold: float | None — 显式数值 (>0) → 固定阈值 (与历史兼容,适合已知版面的回归测试)
            * None 或 0/负数 → 调用 _adaptive_y_threshold() 自适应推断.
              这是 2026-08-24 的默认行为:出货单/送货单的表格行距
              会随图片缩放/字号变化,固定 30 经常把相邻表格行合并.
    """
    if not lines:
        return []
    if y_threshold is None or y_threshold <= 0:
        y_threshold = _adaptive_y_threshold([l[1] for l in lines])
    rows = []
    current_row = [lines[0]]
    current_y = lines[0][1]
    for item in lines[1:]:
        _, y, _ = item
        if abs(y - current_y) < y_threshold:
            current_row.append(item)
        else:
            current_row.sort(key=lambda t: t[2])
            rows.append(' '.join(t[0] for t in current_row if t[0]))
            current_row = [item]
            current_y = y
    # 最后一行
    current_row.sort(key=lambda t: t[2])
    rows.append(' '.join(t[0] for t in current_row if t[0]))
    return rows

def _adaptive_y_threshold(ys):
    """根据相邻 Y 坐标的 gap 分布,自适应推断行分组阈值.

    适用场景:带表格线的出货单/送货单/装车单 ——
    文本行距可随图片缩放/字号变化,固定阈值 (原 30) 经常把相邻
    表格行误合并。算法利用「行内 vs 行间」两类 gap 在数值上的双峰分布
    找天然分界,比固定阈值稳定。

    算法:
        1. 把所有相邻 Y 坐标的差值排成有序序列 gaps (亚像素抖动已 round)。
        2. 找相邻 gaps 之间的最大跳跃 (max_jump):
           跳跃点左侧都是「行内 gap」(0~3 像素),
           跳跃点右侧都是「行间 gap」(>= 15 像素) —— 这是表格行天然的边界。
        3. 阈值 =「行间 gap 最小值」× 0.6 (留 40% 余量给图片缩放/抖动),
           clamp 到 [5, 20] 区间。
           2026-09-18 调整:原 [10, 35] 区间对 8-12px 紧凑表格行(典型装车单)
           会把相邻行误合并;放宽下界到 5 让短行距也能分开,收紧上界到 20
           避免行内波动被错判为跨行。
        4. 兜底:gap 分布均匀 (无明显跳跃) → 用中位数 × 0.6 推断;
           数据极少 (< 2 个 Y) → 返回 18。

    Args:
        ys: list[float] — 来自 _extract_lines() 的 y_center 序列。

    Returns:
        float — 自适应阈值(像素)。
    """
    if len(ys) < 2:
        return 18.0
    # round(1) 把同一行的微小抖动 (亚像素) 合并,避免噪声产生假 gap。
    ys_unique = sorted(set(round(float(y), 1) for y in ys))
    if len(ys_unique) < 2:
        return 18.0
    gaps = sorted(
        ys_unique[i + 1] - ys_unique[i] for i in range(len(ys_unique) - 1)
    )
    if not gaps:
        return 18.0
    if len(gaps) == 1:
        # 仅有 2 条 Y,无法定位「行内/行间」边界,按其 60% 推断。
        return max(5.0, min(gaps[0] * 0.6, 20.0))
    # 找最大跳跃 —— 行内 → 行间 的天然分界点。
    max_jump = 0.0
    jump_idx = -1
    for i in range(1, len(gaps)):
        jump = gaps[i] - gaps[i - 1]
        if jump > max_jump:
            max_jump = jump
            jump_idx = i
    if jump_idx > 0 and jump_idx < len(gaps):
        # 跳跃点之后的最小 gap =「行间下界」,这是最安全的阈值锚点。
        threshold = gaps[jump_idx] * 0.6
        return max(5.0, min(threshold, 20.0))
    # 兜底:gap 分布均匀 → 用中位数 60% 推断。
    threshold = gaps[len(gaps) // 2] * 0.6
    return max(8.0, min(threshold, 35.0))

def _parse_row(row_text):
    """解析单行文本：找数量+单位锚点 → 切三段。

    返回 None 表示该行没有可识别的数量+单位。
    """
    matches = list(_QTY_UNIT_RE.finditer(row_text))
    if not matches:
        return None
    # 取最后一个匹配（数量通常在行尾）
    last = matches[-1]
    quantity = last.group(1)
    unit_raw = last.group(2)
    unit = _UNIT_MAP.get(unit_raw, unit_raw)
    before = row_text[:last.start()].strip()
    after = row_text[last.end():].strip()
    # 清理 before 中的行号前缀
    before = re.sub(r'^[\d.、，,;；\s]+', '', before)
    # 清理 remark 尾部干扰
    after = after.strip('，,。.·-— ')
    return {'pre_text': before, 'quantity': quantity, 'unit': unit, 'remark': after}

def _split_name_spec(pre_text, product_names):
    """从 OCR 文本中拆出品名和规格。

    策略（优先级降序）：
    1. 精确匹配已知产品名（最长优先，已由 product_names 排序保证）
    2. 规格特征正则：找到第一个规格特征，之前为品名、之后为规格
    3. 兜底：整段当品名
    """
    if not pre_text:
        return '未知商品', ''
    pre_lower = pre_text.lower()

    # 策略 1: 子串匹配（最长优先）
    for name in product_names:
        name_lower = name.lower()
        if name_lower in pre_lower:
            spec = pre_lower.replace(name_lower, '', 1).strip()
            spec = spec.strip('- _/、，,·')
            return name, spec or ''

    # 策略 2: 规格特征
    spec_match = _SPEC_INDICATOR_RE.search(pre_text)
    if spec_match:
        name_part = pre_text[:spec_match.start()].strip()
        spec_part = pre_text[spec_match.start():].strip()
        return name_part or '未知商品', spec_part

    # 策略 3: 兜底
    return pre_text, ''

def parse_paddleocr_result(ocr_result):
    """PaddleOCR 原始结果 → 结构化商品列表。

    返回 [{"product_name": ..., "specification": ..., "quantity": ..., "unit": ..., "remark": ...}, ...]
    """
    product_names = _load_product_names()
    lines = _extract_lines(ocr_result)
    rows = _group_into_rows(lines)

    items = []
    for row_text in rows:
        if not row_text:
            continue
        parsed = _parse_row(row_text)
        if parsed is None:
            continue
        prod_name, spec = _split_name_spec(parsed['pre_text'], product_names)
        items.append({
            'product_name': prod_name,
            'specification': spec,
            'quantity': parsed['quantity'],
            'unit': parsed['unit'],
            'remark': parsed['remark']
        })
    return items

def paddleocr_raw_text(ocr_result):
    """PaddleOCR 原始结果 → 按行拼接的纯文本(每行一行)。

    与 parse_paddleocr_result 同源(共用 _extract_lines + _group_into_rows),
    但不做商品行解析,只还原版面文字。用途:纯 paddleocr 引擎 recognize()
    回传 ocr_text,让 _helpers.check_same_warehouse 的「同仓库流转」正则
    也覆盖到本地引擎(2026-10-21)。同一份 OCR 结果被调用两次都是纯 CPU
    运算,不重跑模型。
    """
    if not ocr_result or not ocr_result[0]:
        return ''
    rows = _group_into_rows(_extract_lines(ocr_result))
    return '\n'.join(r for r in rows if r)

_SUMMARY_KEYWORDS_RE = re.compile(
    r'合计|总计|小计|总数量|总金额|总共|共\d|^共|^总|^TOTAL|^SUM|^Grand|^Subtotal|'
    r'累计|汇总|合\s*计|总\s*计|^\d+\s*[支yYkg件箱桶张块]\s*$'  # 纯"150支"格式
)

_SUMMARY_IN_REMARK_RE = re.compile(
    r'^(合计|总计|小计|总数量|总金额|总共|共\d+|TOTAL|SUM)[：:\s]*\d*'
)

def _filter_summary_items(items):
    """后处理安全网：过滤 LLM 未能跳过的汇总行。

    步骤:
      1. product_name 匹配汇总关键词(合计/总计/共X支/纯数字名)
      2. 清理 remark/specification 中被误填的汇总数据

    注意:不再做"中位数×3 离群值"检测(2026-09-03 拆除)。
    原因:码基/大批量出货单里,真实商品的 qty 跨度常 > 3x 中位数(如
    露华里 2400 码 vs 环保磅布三文治 300 码),该启发式假阳率太高。
    如果 LLM 给汇总行填了真实品名(步骤 1 漏),由用户在「AI 识别结果
    预览」弹窗里手动删,不应让安全网静默丢商品。

    Returns:
        (filtered_items, removed_count)
    """
    if not items:
        return items, 0

    clean = []
    removed = 0

    for it in items:
        name = (it.get('product_name') or '').strip()
        spec = (it.get('specification') or '').strip()
        remark = (it.get('remark') or '').strip()
        qty_str = (it.get('quantity') or '0').strip()

        # ── 检测 1: product_name 匹配汇总关键词 ──
        if _SUMMARY_KEYWORDS_RE.search(name):
            removed += 1
            continue

        # ── 检测 2: 无品名特征(空名或纯数字+单位) ──
        if not name or re.match(r'^[\d.,]+\s*[支yYkg件箱桶张块个]?$', name):
            removed += 1
            continue

        # ── 检测 3: remark 被填入了汇总数据 ──
        if _SUMMARY_IN_REMARK_RE.search(remark):
            # 把汇总数据从 remark 清掉,保留行
            it['remark'] = re.sub(
                r'^(合计|总计|小计|总数量|总金额|总共|共\d+|TOTAL|SUM)[：:\s]*\d*\s*[支yYkg件箱桶张块个]?\s*$',
                '', remark
            ).strip()
            # 清完后如果变空了就保持空
            if not it['remark']:
                it['remark'] = ''

        # ── 检测 4: specification 里只有"共X支"之类的汇总文本 ──
        if _SUMMARY_KEYWORDS_RE.search(spec):
            it['specification'] = ''
            # 不删除行,只清规格

        clean.append(it)

    return clean, removed

