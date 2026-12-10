# -*- coding: utf-8 -*-
"""OCR 产品知识层：产品名加载 / 单位映射 / 口语关键词 / 候选筛选 / prompt 组装。

从 blueprints/ocr_engine.py 拆出（2026-12-10，拆分第 4 步，先于 text_parse）。
blueprints/ocr_engine.py 保留为兼容门面并 re-export 全部符号。
"""
import json as _json
import os as _os
import re
from typing import Optional

# rapidfuzz 在 _fuzzy_align_to_products 内延迟 import，与原文件行为一致。

_PRODUCT_DICT_PATH = _os.path.join(
    _os.path.dirname(_os.path.abspath(__file__)),
    '..', '..', '_product_dict.json')
_PRODUCT_NAME_FREQ = []  # [(name, count), ...] 按频次降序
try:
    with open(_PRODUCT_DICT_PATH, 'r', encoding='utf-8') as _f:
        _PRODUCT_NAME_FREQ = _json.load(_f)
    # 按 (频次降序, 名字长度降序) 排序 - 优先高频长词
    _PRODUCT_NAME_FREQ.sort(key=lambda x: (-x[1], -len(x[0])))
except Exception:
    pass

_PRODUCT_DICT_PATH = _os.path.join(
    _os.path.dirname(_os.path.abspath(__file__)),
    '..', '_product_dict.json')

_PRODUCT_NAME_FREQ = []  # [(name, count), ...] 按频次降序

def _complete_product_value(value, min_freq=5):
    """D4: 按业务词典补全 OCR 残缺的品名 value (不含色字前缀)。

    色字 (黑/白/...) 不在本函数补全范围内 — 改由 D5 (背景色补全) 处理,
    避免出货频次最高的颜色覆盖真实出货颜色。
    例如 OCR 输出 "磅布", 本函数补全为 "磅布三文治", 色字由 D5 加上。

    Args:
        value: OCR 输出的品名文本。
        min_freq: 词典最低出货频次门槛。
    Returns:
        补全后的品名 (若词典无匹配则原样返回)。
    """
    if not value or not _PRODUCT_NAME_FREQ:
        return value
    v = value.strip()
    if len(v) < 2:
        return value
    COLOR_PREFIXES = ('黑', '白', '红', '蓝', '黄', '灰', '绿', '紫', '棕')
    BRAND_PREFIXES = ('7P', 'TP', '环保', '订做', '定做', '订制')

    def _strip_color(n):
        for c in COLOR_PREFIXES:
            if n.startswith(c):
                return n[1:]
        return n

    # 关键修复: value 也可能带色字 (如 OCR 出 "白磅布"), 比较时需同时剥离。
    # 用 stripped_v (v 的剥离色字版本) 匹配 stripped (name 的剥离色字版本)。
    stripped_v = _strip_color(v)
    if len(stripped_v) < 2:
        return value
    best = None
    best_score = (-1, -1, 0)  # (无品牌前缀, 右邻字符数, freq)
    for name, freq in _PRODUCT_NAME_FREQ:
        if freq < min_freq:
            continue
        # 跳过品牌前缀词条 (7P环保磅布三文治 等), 避免给完整核心词硬加品牌前缀
        if name.startswith(BRAND_PREFIXES):
            continue
        stripped_name = _strip_color(name)
        if len(stripped_name) <= len(stripped_v):
            continue  # 词条不长于 value, 不会扩展
        if stripped_v not in stripped_name:
            continue
        idx = stripped_name.find(stripped_v)
        right_len = len(stripped_name) - idx - len(stripped_v)
        # 评分: 无品牌前缀 (强制 1, 已被上面 skip 排除), 右邻最长, 频次高
        score = (
            1,  # 已经全部无品牌前缀
            right_len,
            freq,
        )
        if score > best_score:
            best = stripped_name
            best_score = score
    if best:
        return best
    return value

_product_names_cache = None

def _load_product_names():
    """一次性加载所有产品名，按长度降序排列，确保"7P环保杂胶"优先于"杂胶"。"""
    global _product_names_cache
    if _product_names_cache is not None:
        return _product_names_cache
    try:
        from models._db import get_db
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "SELECT DISTINCT product_name FROM product "
            "WHERE product_name IS NOT NULL AND product_name != '' "
            "ORDER BY LENGTH(product_name) DESC"
        )
        _product_names_cache = [row[0] for row in cur.fetchall()]
        conn.close()
    except Exception:
        _product_names_cache = []
    return _product_names_cache

_yard_product_names_cache = None

def _load_yard_product_names():
    """加载按码(y)计量的产品名(is_usingyardforcounting=1)。

    用于在 LLM STRUCT_PROMPT 里注入码基产品清单,让 LLM 输出直接和
    API/存储口径对齐:码基产品 quantity=码数、unit=y、remark=「N支」。
    避免 LLM 把"45支"填进 quantity、码数填进 remark 造成字段错位。
    """
    global _yard_product_names_cache
    if _yard_product_names_cache is not None:
        return _yard_product_names_cache
    try:
        from models._db import get_db
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            "SELECT DISTINCT product_name FROM product_units "
            "WHERE is_usingyardforcounting=1 AND product_name IS NOT NULL AND product_name != '' "
            "ORDER BY LENGTH(product_name) DESC"
        )
        _yard_product_names_cache = [row[0] for row in cur.fetchall()]
        conn.close()
    except Exception:
        _yard_product_names_cache = []
    return _yard_product_names_cache

_UNIT_MAP = {
    '支': '支', '个': '支', '只': '支',
    'y': 'y', 'Y': 'y', '码': 'y',
    'kg': 'kg', 'KG': 'kg', 'Kg': 'kg',
    '桶': '桶', '件': '件', '箱': '箱',
    '张': '张', '块': '块', '卷': '卷', '令': '令', '斤': '斤',
}

_UNIT_KEYS = sorted(_UNIT_MAP.keys(), key=len, reverse=True)

_QTY_UNIT_RE = re.compile(
    r'(\d+(?:\.\d+)?)\s*(' + '|'.join(re.escape(k) for k in _UNIT_KEYS) + r')(?!\w)'
)

_SPEC_INDICATOR_RE = re.compile(
    r'\d+\.?\d*\s*[×xX\*]\s*\d+'          # 1.2×1.8m
    r'|\d+\.?\d*\s*[mM]\b'                 # 2m
    r'|\d+\s*[gG]\b'                       # 50g
    r'|\d+[#＃]\b'                          # 014#
    r'|[\d.]+(?:mm|cm|kg|Y|y)\b'           # 15kg, 100Y
    r'|\b[黑红蓝绿黄白杏米棕灰金银][色]?'    # 颜色
    r'|\b(?:软|硬|中|加面|双|单|消光|亮光|中性|粗|网)\b'  # 材质手感
)

_CN_KEYWORD_RE = re.compile(r'[一-龥]{2,4}')  # 2~4 字中文短语,过滤单字噪声(旧版,留作历史)

_CN_KEYWORD_BASE_RE = re.compile(r'[一-龥]{2,}')  # ≥2 字中文段(2026-09-22 口语化改造)

_SPOKEN_STOPWORDS = frozenset({
    '那个', '这个', '什么', '哪种', '这种', '那种', '一种', '一点',
    '一个', '几个', '一些', '一样', '面的', '点的', '一点的',
    '那个的', '这个的', '的', '了', '着', '过', '是',
})

_MAX_PRODUCT_CANDIDATES = 15  # 候选产品上限 — 控制 prompt 长度 ≤ ~500 chars

def _extract_spoken_keywords(text):
    """从口语化输入里抽取业务关键词(2~6 字),用于 LIKE 查 product 表。

    抽取规则(2026-09-22 改造,见上):
      - 扫所有 ≥2 字中文段,跳过口语虚词
      - 加末尾 2-3 字核心后缀(产品名通常是「修饰+核心」,如「黑皮糠纸」→「皮糠」+「皮糠纸」)
      - 加中间 2 字业务子串(跳过首 1-2 字修饰词)

    实测:7 个口语化用例从 0 召回到 15 命中,标准用例不受影响。
    """
    if not text:
        return []
    seen = set()
    for m in _CN_KEYWORD_BASE_RE.finditer(text):
        w = m.group()
        if w in _SPOKEN_STOPWORDS or len(w) < 2:
            continue
        seen.add(w)
        # 末尾 2-3 字核心后缀(「白杂胶」→「杂胶」)
        if len(w) >= 3:
            seen.add(w[-2:])
        if len(w) >= 4:
            seen.add(w[-3:])
        # 中间 2 字业务子串(跳过首 1-2 字修饰词「黑/白/那个」)
        if len(w) >= 4:
            for s in range(1, len(w) - 1):
                if len(w) - s >= 2:
                    seen.add(w[s:s + 2])
    return [kw for kw in seen if len(kw) >= 2]

def _select_relevant_products(text, max_n=_MAX_PRODUCT_CANDIDATES):
    """根据输入文本,从 product 表预过滤出最相关的 N 行。

    算法:
      1. 用 _extract_spoken_keywords 抽口语关键词(2026-09-22 改造)
      2. 对每个关键词,在 product.product_name / product.specification 上做 LIKE %kw%
      3. 命中行按"被多少个不同关键词命中"排序(命中多 > 命中少)
      4. 同命中数时按 product_name 长度 asc(短名优先,通常标准名)
      5. 取前 max_n 行,返回 [(product_name, specification), ...]

    性能:< 50ms。文本里没有任何中文关键词(如纯阿拉伯数字)时,返回 []。
    """
    keywords = _extract_spoken_keywords(text)
    if not keywords:
        return []
    try:
        from models._db import get_db as _get_db
        conn = _get_db()
        cur = conn.cursor()
        # 一次查全部,Python 端算命中数 — LIKE 通配是同一字段多次 OR,
        # SQLite 单条语句 + 命中数字典比多次 SQL COUNT 快得多。
        cur.execute(
            'SELECT product_name, specification FROM product '
            'WHERE product_name IS NOT NULL OR specification IS NOT NULL'
        )
        rows = cur.fetchall()
        conn.close()
    except Exception:
        # DB 不可用时降级为「不注入候选」,不影响主流程
        return []
    scored = {}  # (pn, spec) -> 命中关键词数
    for r in rows:
        pn = (r[0] or '').strip()
        sp = (r[1] or '').strip()
        if not pn and not sp:
            continue
        combined = pn + ' ' + sp
        hits = sum(1 for kw in keywords if kw in combined)
        if hits > 0:
            key = (pn, sp)
            if key not in scored or scored[key] < hits:
                scored[key] = hits
    # 排序:命中数 desc, 同命中数时按 pn 长度 asc(短名优先, 通常是标准名)
    ranked = sorted(scored.items(), key=lambda kv: (-kv[1], len(kv[0][0])))
    return [(k[0], k[1]) for k, _ in ranked[:max_n]]


def _product_total_count():
    """product 表总行数 —— 供候选清单标题展示「全库共多少件」。

    2026-12-10：此前标题写死「全文 1145 件」，而库里已 2119 行。模型看到这个
    过时数字会误判「候选清单只覆盖全库 1%」，削弱「清单仅作参考」的约束力。
    改为每次实时 COUNT(*)，源头即 DB，不经任何换算。

    DB 不可用返回 None —— 调用方据此省略总数，不影响主流程。
    """
    try:
        from models._db import get_db as _get_db
        conn = _get_db()
        try:
            row = conn.execute('SELECT COUNT(*) FROM product').fetchone()
        finally:
            conn.close()
        return int(row[0]) if row else None
    except Exception:
        return None

def _fuzzy_align_to_products(items, candidates, name_threshold=95, spec_threshold=85):
    """LLM 输出后,用 RapidFuzz 把每行的 product_name/specification
    对照候选产品清单做近似匹配,贴近的强制替换为标准名/规格。

    阈值口径(2026-09-22 与用户确认):
      - product_name: 95 — 严格贴近才替换,避免「环保杂胶」被强行改成
        「7P环保杂胶」这种「业务语义偏差」型错配;LLM 输出保留更尊重
        用户原意(「环保」「7P」是不同业务类别,不能擅自加前缀)。
      - specification: 85 — 规格里有数字/字母/单位,小差异(空格/标点)
        经常是同款,贴近即可对齐;用户在前端可继续手动编辑。

    Returns: 改动后的 items 列表(原列表会被修改,无需深拷)
    """
    if not items or not candidates:
        return items
    try:
        from rapidfuzz import fuzz
    except ImportError:
        return items
    cand_names = [c[0] for c in candidates]
    cand_specs = [c[1] for c in candidates]
    for it in items:
        if not isinstance(it, dict):
            continue
        # product_name 对齐 — 严格阈值 95
        pn = (it.get('product_name') or '').strip()
        if pn:
            best = None
            best_score = 0
            for i, cand in enumerate(cand_names):
                if not cand:
                    continue
                # 只用 fuzz.ratio(全串比较),不用 partial_ratio —
                # partial 会把「环保杂胶」认成「7P环保杂胶」=100%,造成加前缀错配
                s = fuzz.ratio(pn, cand)
                if s > best_score:
                    best_score = s
                    best = cand
            if best and best_score >= name_threshold:
                it['product_name'] = best
        # specification 对齐 — 宽松阈值 85(规格短,空格/标点差异是噪声)
        sp = (it.get('specification') or '').strip()
        if sp:
            best = None
            best_score = 0
            for i, cand in enumerate(cand_specs):
                if not cand:
                    continue
                s = max(fuzz.ratio(sp, cand), fuzz.partial_ratio(sp, cand))
                if s > best_score:
                    best_score = s
                    best = cand
            if best and best_score >= spec_threshold:
                it['specification'] = best
    return items

def _compose_user_supplements(max_n: int = 50) -> str:
    """读 category_prompts 表 scope='text_recognize' 的全部活跃提示词,
    拼成一段要注入 prompt 末尾的「用户累积补充提示词」。

    设计:全局注入,不分关键词(详见 models/category_prompt.list_active_text_recognize_supplements)。
    用户每发现一个 LLM 错配 → 加一条约束 → 下次同类输入不再错。
    调用失败(DB 错误 / import 失败)返回空串,不影响主流程。

    Args:
        max_n: 最大注入条数,防止 prompt 爆涨(默认 50,够用 6+ 个月迭代)。
              超出按 id ASC 截断(老的先注入,业务语义固定优先)。

    Returns:
        拼好的 prompt 片段。无任何提示词时返回空串。
    """
    try:
        from models.category_prompt import CategoryPrompt
        items = CategoryPrompt.list_active_text_recognize_supplements(limit=max_n)
    except Exception:
        return ''
    items = [it for it in items if (it.get('prompt_text') or '').strip()]
    if not items:
        return ''
    lines = ['## 用户累积补充提示词(基于此前 bad case 修正,必须遵守)']
    for idx, it in enumerate(items, 1):
        txt = (it.get('prompt_text') or '').strip()
        if txt:
            lines.append(f'{idx}. {txt}')
    return '\n'.join(lines) + '\n\n'

