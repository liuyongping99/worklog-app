# -*- coding: utf-8 -*-
"""缺色标签 · 背景色→审核确认颜色映射（2026-12-23）。

背景：
  - 部分商品标签上不写颜色，靠标签/包装背景色（黑/白）区分颜色；
  - detect_bg_color() 已能检测 black/white 并由 ocr_pipeline 拼 `[标签背景: 黑色/白色]`
    送给 LLM，但 COMPARE_PROMPT 规则 2 只认 OCR 文字里的颜色词，
    这类图仍会因「颜色缺失」被判 yellow；
  - 背景色与实物的对应关系因商品而异（如黑塑料袋包白磅布三文治），
    不能硬编码，必须由人工审核通过后固化成可维护的记忆。

表 label_bg_color_rules 的唯一键 = (product_name_keyword, bg_color)，
匹配粒度 = 品名关键词包含匹配、最长关键词优先（详情见 match_rule）。
"""
import re
from datetime import datetime

from ._db import get_db

VALID_BG_COLORS = ('black', 'white')
BG_COLOR_CN = {'black': '黑色', 'white': '白色'}

# 完整的「X色」词优先；单字颜色词次之（不含「米」——规格里的「1.5米」是长度单位）。
_FULL_COLOR_WORDS = (
    '黑色', '白色', '红色', '蓝色', '绿色', '黄色', '灰色',
    '紫色', '棕色', '米色', '杏色', '粉色', '橙色',
)
_SINGLE_COLOR_CHARS = ('黑', '白', '红', '蓝', '绿', '黄', '灰', '紫', '棕', '杏', '粉', '橙')
_COLOR_TO_CN = {
    '黑': '黑色', '白': '白色', '红': '红色', '蓝': '蓝色', '绿': '绿色',
    '黄': '黄色', '灰': '灰色', '紫': '紫色', '棕': '棕色',
    '米': '米色', '杏': '杏色', '粉': '粉色', '橙': '橙色',
}


def _now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def extract_color_from_spec(specification):
    """从明细行规格里抽取颜色词，规范化为「X色」；抽不到返回 None。

    例：
      '0.8白硬加面'  -> '白色'
      '1.2-黑中加面' -> '黑色'
      '1.5米*850码'  -> None
      '0.4米白'      -> '白色'（完整词/单字按最早出现位置取）
    """
    text = (specification or '').strip()
    if not text:
        return None

    hits = []
    for word in _FULL_COLOR_WORDS:
        pos = text.find(word)
        if pos >= 0:
            hits.append((pos, -len(word), word))
    for ch in _SINGLE_COLOR_CHARS:
        pos = text.find(ch)
        if pos >= 0:
            hits.append((pos, -1, _COLOR_TO_CN[ch]))
    if not hits:
        return None
    hits.sort(key=lambda x: (x[0], x[1]))
    return hits[0][2]


# extract_ocr 拼在 OCR 文字末尾的背景色标记，抽标签颜色词时必须剔除，
# 否则「[标签背景: 黑色]」会被误当成标签上写了颜色。
BG_TEXT_RE = re.compile(r'\[标签背景:\s*(黑色|白色)\]')


def extract_color_from_ocr(ocr_text):
    """从标签 OCR 文字中抽取颜色词；剔除背景色标记行后复用规格颜色词口径。

    与 extract_color_from_spec 共用同一套颜色词表和优先级（单一源头）。
    标签已写颜色（如「1.0黑色」）时返回「黑色」；纯缺色标签返回 None。
    """
    return extract_color_from_spec(BG_TEXT_RE.sub('', ocr_text or ''))


class LabelBgColorRule:
    """label_bg_color_rules 表的数据访问。"""

    @staticmethod
    def list_rules(keyword=None, include_archived=False):
        sql = 'SELECT * FROM label_bg_color_rules WHERE 1=1'
        params = []
        if not include_archived:
            sql += " AND status = 'active'"
        if keyword:
            sql += ' AND (product_name_keyword LIKE ? OR approved_color LIKE ?)'
            kw = f'%{keyword}%'
            params.extend([kw, kw])
        sql += ' ORDER BY product_name_keyword, bg_color, id'
        conn = get_db()
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        conn.close()
        return rows

    @staticmethod
    def get_by_id(rule_id):
        conn = get_db()
        row = conn.execute(
            'SELECT * FROM label_bg_color_rules WHERE id = ?', (rule_id,)
        ).fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def match_rule(product_name, bg_color):
        """按品名关键词包含匹配、最长关键词优先，返回 active 规则或 None。

        仅当 bg_color ∈ ('black','white') 且 product_name 非空时才可能命中；
        同一 (product_name_keyword, bg_color) 唯一，长关键词覆盖短关键词。
        """
        if not product_name or bg_color not in VALID_BG_COLORS:
            return None
        conn = get_db()
        rows = conn.execute(
            "SELECT * FROM label_bg_color_rules "
            "WHERE bg_color = ? AND status = 'active'",
            (bg_color,),
        ).fetchall()
        conn.close()
        name = str(product_name).casefold()
        matches = [
            dict(r) for r in rows
            if r['product_name_keyword'] and r['product_name_keyword'].casefold() in name
        ]
        if not matches:
            return None
        matches.sort(key=lambda r: (len(r['product_name_keyword']), r['id']), reverse=True)
        return matches[0]

    @staticmethod
    def upsert(product_name_keyword, bg_color, approved_color, *,
               source='manual', source_event_id=None):
        """新增或更新一条映射（唯一键 product_name_keyword + bg_color）。"""
        kw = (product_name_keyword or '').strip()
        color = (approved_color or '').strip()
        if not kw:
            raise ValueError('商品关键词不能为空')
        if bg_color not in VALID_BG_COLORS:
            raise ValueError(f'背景色非法，允许: {", ".join(VALID_BG_COLORS)}')
        if not color:
            raise ValueError('审核确认颜色不能为空')
        now = _now()
        conn = get_db()
        conn.execute(
            """INSERT INTO label_bg_color_rules
               (product_name_keyword, bg_color, approved_color, source,
                source_event_id, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
               ON CONFLICT(product_name_keyword, bg_color) DO UPDATE SET
                 approved_color = excluded.approved_color,
                 source = excluded.source,
                 source_event_id = excluded.source_event_id,
                 status = 'active',
                 updated_at = excluded.updated_at""",
            (kw, bg_color, color, source, source_event_id, now, now),
        )
        conn.commit()
        row = conn.execute(
            'SELECT * FROM label_bg_color_rules '
            'WHERE product_name_keyword = ? AND bg_color = ?', (kw, bg_color)
        ).fetchone()
        conn.close()
        return dict(row) if row else None

    @classmethod
    def upsert_from_verify(cls, product_name, specification, bg_color, event_id=None):
        """审核通过时自动记忆：从规格抽颜色，写入 (品名, 背景色 → 颜色)。

        抽不到颜色时不写（不臆测），返回 None。
        """
        color = extract_color_from_spec(specification)
        if not color or not (product_name or '').strip() or bg_color not in VALID_BG_COLORS:
            return None
        return cls.upsert(
            product_name.strip(), bg_color, color,
            source='manual_verify', source_event_id=event_id,
        )

    @staticmethod
    def update(rule_id, *, product_name_keyword=None, bg_color=None, approved_color=None):
        row = LabelBgColorRule.get_by_id(rule_id)
        if not row:
            return None
        kw = (product_name_keyword if product_name_keyword is not None
              else row['product_name_keyword']).strip()
        bg = bg_color if bg_color is not None else row['bg_color']
        color = (approved_color if approved_color is not None
                 else row['approved_color']).strip()
        if not kw or not color:
            raise ValueError('商品关键词与审核确认颜色均不能为空')
        if bg not in VALID_BG_COLORS:
            raise ValueError(f'背景色非法，允许: {", ".join(VALID_BG_COLORS)}')
        conn = get_db()
        conn.execute(
            """UPDATE label_bg_color_rules
               SET product_name_keyword = ?, bg_color = ?, approved_color = ?,
                   source = 'manual', source_event_id = NULL, updated_at = ?
               WHERE id = ?""",
            (kw, bg, color, _now(), rule_id),
        )
        conn.commit()
        conn.close()
        return LabelBgColorRule.get_by_id(rule_id)

    @staticmethod
    def set_status(rule_id, status):
        if status not in ('active', 'archived'):
            raise ValueError('status 非法')
        conn = get_db()
        cur = conn.execute(
            'UPDATE label_bg_color_rules SET status = ?, updated_at = ? WHERE id = ?',
            (status, _now(), rule_id),
        )
        conn.commit()
        changed = cur.rowcount
        conn.close()
        return changed > 0

    @staticmethod
    def delete(rule_id):
        conn = get_db()
        cur = conn.execute('DELETE FROM label_bg_color_rules WHERE id = ?', (rule_id,))
        conn.commit()
        changed = cur.rowcount
        conn.close()
        return changed > 0
