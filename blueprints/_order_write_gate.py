# -*- coding: utf-8 -*-
"""三单写端点的角色门(表驱动)(A 档 2026-12-16 · 独立复核补漏)。

背景(2026-12-16 独立复核实机复现):
    本批先把「三单共享实现」的 6 个写端点接上了角色门(blueprints/_order_api_common.py),
    但**三单蓝图自己**的写端点(建单 / 加明细 / 改单头 / 传图 / fuzzy-match / re-ocr /
    ai-judge / ai-match …)一处都没接 —— 实测最低权限的「打码」员工:
        POST   /api/v1/shipping-orders             → 201(建单)
        POST   /api/v1/shipping-orders/<id>/records → 201(加明细)
        PATCH  /api/v1/shipping-orders/<id>         → 200(改单头)
        DELETE /api/v1/shipping-orders/records/<id> → 200(删明细)
    → 「谁能放行谁就该有责」这条口径,在最核心的订单写口上根本不成立。

为什么不逐个端点插 `has()`:
    写端点有一百多个,逐个插漏一个就是一个洞(本批已经漏了一轮)。
    改成**表驱动的前置闸门**:蓝图级 before_request,按「方法 + 路径」查表,
    命中即要求对应 Action。三单同构 → 一张表覆盖三单,口径只有这一处。

角色口径(全部集中在 models/_permissions.py):
    · EDIT_ORDER    单据修改(建单/改单头/加删明细/改数量/AI 判定写状态)
    · CAPTURE       现场采集(拍照/摆放图/打点/拷贝纸)—— 只加证据,不改单据
    · MANUAL_VERIFY 人工核查(把红黄牌翻成绿牌)
    · DELETE_IMAGE  删行级图(= 删证据)

⚠ 闸门放在端点**最前面**:未授权时不该泄露「这条记录存不存在」(403 而不是 404)。
"""
import re

from flask import jsonify, request

from blueprints._perm import Action, deny_msg, has

# 三单同构 → 一张表覆盖。(方法, 路径正则, 需要的 Action)
_K = r'(?:shipping|inbound|loading)-orders'
_RULES = (
    # ── ① 单据修改(建单 / 改单头 / 加删明细 / 改数量)────────────────
    ('POST',   r'^/api/v1/%s$' % _K,                      Action.EDIT_ORDER),   # 建单
    ('POST',   r'^/api/v1/%s/\d+/duplicate$' % _K,        Action.EDIT_ORDER),   # 复制单
    ('PATCH',  r'^/api/v1/%s/\d+$' % _K,                  Action.EDIT_ORDER),   # 改单头/锁
    ('DELETE', r'^/api/v1/%s/\d+$' % _K,                  Action.EDIT_ORDER),   # 删订单
    ('POST',   r'^/api/v1/%s/\d+/records$' % _K,          Action.EDIT_ORDER),   # 加明细
    ('POST',   r'^/api/v1/%s/\d+/records/batch$' % _K,    Action.EDIT_ORDER),   # 批量加明细
    ('PUT',    r'^/api/v1/%s/records/\d+$' % _K,          Action.EDIT_ORDER),   # 改明细
    ('DELETE', r'^/api/v1/%s/records/\d+$' % _K,          Action.EDIT_ORDER),   # 删明细
    ('DELETE', r'^/api/v1/%s/\d+/records$' % _K,          Action.EDIT_ORDER),   # 删整单明细
    ('PATCH',  r'^/api/v1/%s/records/\d+/move$' % _K,     Action.EDIT_ORDER),   # 移动明细
    ('DELETE', r'^/api/v1/%s/images/\d+$' % _K,           Action.DELETE_IMAGE),  # 删行级图
    # ── ② 每日盘点手填值 / 文本识别补充 ────────────────────────────
    ('POST',   r'^/api/v1/%s/daily-check$' % _K,          Action.EDIT_ORDER),
    ('DELETE', r'^/api/v1/%s/daily-check/\d{4}-\d{2}-\d{2}$' % _K, Action.EDIT_ORDER),
    ('POST',   r'^/api/v1/text-recognize-supplements$',   Action.EDIT_ORDER),
    ('PATCH',  r'^/api/v1/text-recognize-supplements/\d+$', Action.EDIT_ORDER),
    ('DELETE', r'^/api/v1/text-recognize-supplements/\d+$', Action.EDIT_ORDER),
    # ── ③ AI 判定(会写 match_status —— 绿牌只能从这里来)────────────
    ('POST',   r'^/api/v1/%s/images/\d+/(?:fuzzy-match|re-ocr|ai-judge)$' % _K, Action.EDIT_ORDER),
    ('POST',   r'^/api/v1/%s/\d+/ai-match$' % _K,         Action.EDIT_ORDER),
    ('POST',   r'^/api/v1/%s/ai-recognize$' % _K,         Action.EDIT_ORDER),
    ('POST',   r'^/api/v1/%s/images/\d+/generate-prompt-suggestion$' % _K, Action.EDIT_ORDER),
    ('POST',   r'^/api/v1/category-prompts$',             Action.EDIT_ORDER),
    ('DELETE', r'^/api/v1/category-prompts/\d+$',         Action.EDIT_ORDER),
    # ── ④ 人工核查(共享模块里已有门,这里兜底防漏)──────────────────
    ('POST',   r'^/api/v1/%s/images/\d+/manual-verify$' % _K,   Action.MANUAL_VERIFY),
    ('POST',   r'^/api/v1/%s/records/\d+/verify-warning$' % _K, Action.MANUAL_VERIFY),
    # ── ⑤ 现场采集(只加证据,不改单据)—— 移动端拍照/摆位走这些 ──────
    ('POST',   r'^/api/v1/%s/\d+/images$' % _K,                   Action.CAPTURE),  # 订单级整体图
    ('POST',   r'^/api/v1/%s/records/\d+/images$' % _K,           Action.CAPTURE),  # 行级标签图
    ('POST',   r'^/api/v1/%s/records/\d+/copy-paper-images$' % _K, Action.CAPTURE),  # 拷贝纸图
    ('POST',   r'^/api/v1/%s/records/\d+/placement-images$' % _K, Action.CAPTURE),  # 摆放图
    ('POST',   r'^/api/v1/%s/placement-images/\d+/(?:marks|mark-scale|loose-count|manual-count|unload)$' % _K, Action.CAPTURE),
    ('POST',   r'^/api/v1/%s/placement-images/\d+/detect$' % _K, Action.CAPTURE),
    ('DELETE', r'^/api/v1/%s/placement-images/\d+/marks/last$' % _K, Action.CAPTURE),
    ('DELETE', r'^/api/v1/%s/placement-images/\d+$' % _K,          Action.CAPTURE),
)

_COMPILED = tuple((m, re.compile(p), a) for m, p, a in _RULES)


def required_action(method, path):
    """这个「方法 + 路径」需要哪个 Action?不需要 → None。"""
    for m, rx, action in _COMPILED:
        if m == method and rx.match(path):
            return action
    return None


def install_order_write_gate(bp):
    """给三单蓝图装上前置角色门(蓝图级 before_request)。"""

    @bp.before_request
    def _order_write_role_gate():
        action = required_action(request.method, request.path)
        if action is None:
            return None
        if has(action):
            return None
        return jsonify({'success': False, 'error': deny_msg(action)}), 403

    return bp


__all__ = ['required_action', 'install_order_write_gate']
