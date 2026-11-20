# -*- coding: utf-8 -*-
"""生成「库存变更 · 状态机流转图」（单页 SVG 内嵌 HTML）。

口径来源：docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md  v3.1 §3.9
落地排期：docs/superpowers/plans/2026-11-16-库存管理-开发计划.md  v2.1 阶段 1.5/3/5/7
本脚本只产出图，不改 DB / 业务代码。可重复执行。
"""
import html as H
import os
import xml.etree.ElementTree as ET

S = []
OVERFLOW = []
LABWARN = []


def add(s):
    S.append(s)


def esc(s):
    return H.escape(str(s), quote=False)


PAL = {
    'init':   ('#f1f5f9', '#94a3b8', '#334155'),
    'active': ('#ecfdf5', '#21956c', '#14664d'),
    'db':     ('#eff6ff', '#3b82f6', '#1e40af'),
    'gate':   ('#fffbeb', '#d97706', '#92400e'),
    'bad':    ('#fef2f2', '#dc2626', '#991b1b'),
    'state':  ('#f5f3ff', '#8b5cf6', '#5b21b6'),
    'final':  ('#e2e8f0', '#64748b', '#1e293b'),
    'note':   ('#f8fafc', '#cbd5e1', '#475569'),
}
COL = {'green': '#21956c', 'amber': '#d97706', 'blue': '#3b82f6',
       'red': '#dc2626', 'gray': '#94a3b8', 'purple': '#8b5cf6'}
FONT = '"Microsoft YaHei","PingFang SC","Segoe UI",sans-serif'
W, HEIGHT = 1680, 1320


def text(x, y, s, fs=10, color='#1f2937', anchor='start', weight='normal'):
    add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{fs}" fill="{color}" '
        f'text-anchor="{anchor}" font-weight="{weight}">{esc(s)}</text>')


def wrap(s, w, fs):
    """按字符宽度粗估折行：汉字 1.0、ASCII 0.55。"""
    limit = max(6, (w - 14) / fs)
    out = []
    for seg in str(s).split('\n'):
        cur, cw = '', 0.0
        for ch in seg:
            c = 1.0 if ord(ch) > 0x2e80 else 0.55
            if cw + c > limit and cur:
                out.append(cur)
                cur, cw = ch, c
            else:
                cur += ch
                cw += c
        if cur:
            out.append(cur)
    return out


def strw(s, fs):
    return sum(1.0 if ord(c) > 0x2e80 else 0.55 for c in str(s)) * fs


add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {HEIGHT}" font-family={chr(39)}{FONT}{chr(39)}>')
add('<defs>')
for k, c in COL.items():
    add(f'<marker id="a-{k}" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M0 0 L10 5 L0 10 z" fill="{c}"/></marker>')
add('</defs>')
add(f'<rect x="0" y="0" width="{W}" height="{HEIGHT}" fill="#ffffff"/>')


# ---------------- 通用绘图 ----------------
def box(x, y, w, h, lines, kind='note', fs=9.5, bold_first=False, align='left'):
    """普通说明框；lines 为字符串列表，自动折行、垂直居中。"""
    f, st, tc = PAL[kind]
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{f}" '
        f'stroke="{st}" stroke-width="1.25"/>')
    flat = []
    for i, ln in enumerate(lines):
        for seg in wrap(ln, w - 16, fs):
            flat.append((seg, i))
    lh = fs + 3.6
    y0 = y + (h - len(flat) * lh) / 2 + fs
    for j, (seg, idx) in enumerate(flat):
        text(x + 8 if align == 'left' else x + w / 2, y0 + j * lh, seg, fs,
             tc if idx == 0 and bold_first else '#475569',
             'start' if align == 'left' else 'middle',
             'bold' if idx == 0 and bold_first else 'normal')
    last = y0 + (len(flat) - 1) * lh
    if last > y + h - 2:
        OVERFLOW.append((x, y, w, h, len(flat), round(last - (y + h), 1)))


def state(x, y, w, h, name, code='', lines=(), kind='init', initial=False,
          final=False, fs=9.4):
    """状态节点：状态名 + 字段值 + 说明行。"""
    f, st, tc = PAL[kind]
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{f}" '
        f'stroke="{st}" stroke-width="1.5"/>')
    if final:
        add(f'<rect x="{x+3.5}" y="{y+3.5}" width="{w-7}" height="{h-7}" rx="7" '
            f'fill="none" stroke="{st}" stroke-width="0.9"/>')
        text(x + w - 8, y + 15, '终态', 8, st, 'end')
    text(x + 10, y + 19, name, 12.2, tc, weight='bold')
    yy = y + 33
    if code:
        text(x + 10, yy, code, 8.8, st)
        yy += 13
    for ln in lines:
        for seg in wrap(ln, w - 18, fs):
            text(x + 10, yy, seg, fs, '#475569')
            yy += fs + 3.2
    if yy - (fs + 3.2) > y + h - 3:
        OVERFLOW.append((x, y, w, h, 'state', round(yy - (fs + 3.2) - (y + h), 1)))
    if initial:
        add(f'<circle cx="{x-15}" cy="{y+20}" r="5.5" fill="#334155"/>')
        add(f'<path d="M{x-9} {y+20} L{x-2} {y+20}" stroke="#334155" '
            f'stroke-width="1.5" fill="none" marker-end="url(#a-gray)"/>')


def trans(x1, x2, y, l1, l2='', color='green', reverse=False, dash=False,
          fs1=9.4, fs2=8.4):
    """状态转换箭头：上方=事件，下方=守卫/动作。"""
    a, b = (x2, x1) if reverse else (x1, x2)
    d = ' stroke-dasharray="5 4"' if dash else ''
    add(f'<path d="M{a} {y} L{b} {y}" stroke="{COL[color]}" stroke-width="1.7" '
        f'fill="none" marker-end="url(#a-{color})"{d}/>')
    mid = (x1 + x2) / 2
    text(mid, y - 7, l1, fs1, COL[color], 'middle', 'bold')
    if l2:
        text(mid, y + 11, l2, fs2, '#64748b', 'middle')
    for lab, fs in ((l1, fs1), (l2, fs2)):
        if lab and strw(lab, fs) > abs(x2 - x1) + 26:
            LABWARN.append((lab[:28], round(strw(lab, fs)), abs(x2 - x1)))


def forbid(x1, x2, y, label, x_mark=None, color='red'):
    """被禁止的转换：红色虚线 + ✕ 终止符（不连到目标状态）。"""
    add(f'<path d="M{x1} {y} L{x2} {y}" stroke="{COL[color]}" stroke-width="1.6" '
        f'fill="none" stroke-dasharray="5 4" marker-end="url(#a-{color})"/>')
    xm = x_mark if x_mark is not None else x2
    add(f'<circle cx="{xm}" cy="{y}" r="9" fill="#fef2f2" stroke="{COL[color]}" stroke-width="1.4"/>')
    text(xm, y + 3.4, '✕', 11, COL[color], 'middle', 'bold')
    text((x1 + x2) / 2, y - 9, label, 8.8, COL[color], 'middle', 'bold')


def selfloop(x, y, w, label, color='gray', fs=8.5, up=18):
    """自转换：节点上方回环。"""
    add(f'<path d="M{x+18} {y} L{x+18} {y-up} L{x+w-18} {y-up} L{x+w-18} {y}" '
        f'stroke="{COL[color]}" stroke-width="1.3" fill="none" '
        f'stroke-dasharray="4 3" marker-end="url(#a-{color})"/>')
    text(x + w / 2, y - up - 5, label, fs, '#64748b', 'middle')


def lane(y0, h, num, title, sub, accent):
    add(f'<rect x="24" y="{y0}" width="1632" height="{h}" rx="12" fill="#f8fafc" '
        f'stroke="#dbe3ec" stroke-width="1.3"/>')
    add(f'<rect x="24" y="{y0}" width="6" height="{h}" rx="3" fill="{accent}"/>')
    add(f'<circle cx="52" cy="{y0+24}" r="12" fill="{accent}"/>')
    text(52, y0 + 28, num, 11, '#ffffff', 'middle', 'bold')
    text(72, y0 + 29, title, 13, '#0f172a', weight='bold')
    for i, seg in enumerate(wrap(sub, 148, 9)):
        text(32, y0 + 50 + i * 12.5, seg, 9, '#64748b')
    text(32, y0 + h - 12, '状态 → 转换 → 状态', 8.3, '#94a3b8')


# ---------------- Header ----------------
text(28, 42, '库存变更 · 状态机流转图（V1）', 24, '#0f172a', weight='bold')
text(28, 66, '四组独立状态机 + 一层统一事务出口；箭头标注「事件 [守卫] / 动作」，红虚线 ✕ = 被禁止的转换。'
     '口径：多仓过账方案 v3.1 §3.9 ｜ 绘制 2026-11-16', 10.5, '#64748b')
lx, ly = 1000, 20
legend = [('init', '状态节点（灰=初始）'), ('active', '活跃态'), ('db', 'DB 持久态'),
          ('gate', '决策闸门'), ('final', '终态（双框）'), ('bad', '禁止 / 红线')]
for i, (k, lab) in enumerate(legend):
    x = lx + (i % 3) * 218
    y = ly + (i // 3) * 27
    f, st, _ = PAL[k]
    add(f'<rect x="{x}" y="{y}" width="17" height="13" rx="4" fill="{f}" stroke="{st}" stroke-width="1.4"/>')
    text(x + 23, y + 11, lab, 9.8, '#475569')
text(1030, 88, '● 初态圆点   → 允许转换   ┄✕ 禁止转换   ⟳ 自转换', 9.5, '#94a3b8')
add('<line x1="24" y1="104" x2="1656" y2="104" stroke="#e2e8f0" stroke-width="1.5"/>')

GX = [206, 502, 798, 1094]   # 状态节点栅格
NW = 176
RX, RW = 1300, 340          # 右侧说明框


# ================= ① 单据状态机 =================
Y1, H1 = 116, 200
lane(Y1, H1, '1', '单据状态机', 'inbound_orders.is_locked\n× stock_postings.status', COL['green'])
ny, nh = 176, 88
state(GX[0], ny, NW, nh, 'DRAFT · 未锁定', "is_locked = 0",
      ['明细可增删改', '此时点过账 → 409'], 'init', initial=True)
state(GX[1], ny, NW, nh, 'LOCKED · 已锁定', "is_locked = 1",
      ['核查完成', '明细增删改被守卫'], 'active')
state(GX[2], ny, NW, nh, 'POSTED · 已过账', "postings.status='posted'",
      ['ledger 正向流水已写', '不可解锁（A6）'], 'db')
state(GX[3], ny, NW, nh, 'REVERSED · 已冲销', "status='reversed'",
      ['写负数量流水', '原行不再正向过账'], 'final', final=True)

ay = ny + nh / 2
trans(GX[0] + NW, GX[1], ay, '锁定', '[核查完成]', 'green')
trans(GX[1] + NW, GX[2], ay, '📥 过账', '[已锁定·仓有效·无批次]', 'blue')
trans(GX[2] + NW, GX[3], ay, '↩ 红字冲销', '[二次确认]', 'red')

# 禁止回流：POSTED --解锁--> LOCKED，被 403 拦截
add(f'<path d="M876 {ny+nh} L876 288 L580 288 L580 {ny+nh}" stroke="{COL["red"]}" '
    f'stroke-width="1.5" fill="none" stroke-dasharray="5 4" marker-end="url(#a-red)"/>')
text(728, 283, '⛔ 解锁 [存在 posted 批次] → 403「请先红字冲销」(A6)', 9, COL['red'], 'middle', 'bold')

box(RX, 164, RW, 112, [
    '⛔ 被拒绝的转换（守卫）',
    'DRAFT ──过账──▶ 409「请先核查并锁定」',
    'POSTED ──解锁──▶ 403「请先红字冲销」',
    '强行改明细 → 幂等跳过，库存静默不更新',
    '冲销后改数须走新单 / 新流水（uniq_key 已占用）',
], 'bad', 9.2, bold_first=True)
text(206, 306, '明细守卫只看 is_locked；过账不改变 is_tracking（§4.2）  ·  一单一仓：warehouse_id 只加在订单头  ·  出货 / 装柜 V1 不进此状态机', 9.3, '#64748b')


# ================= ② 明细行状态机 =================
Y2, H2 = 328, 232
lane(Y2, H2, '2', '明细行状态机', 'stock_ledger\n/ skips.resolved\n/ is_reversal', COL['blue'])
ay2, ah2 = 390, 76
by2, bh2 = 486, 62
state(GX[0], ay2, NW, ah2, 'UNPOSTED 未过账', '无正向 ledger',
      ['按 sort_order 逐行取'], 'init', initial=True)
state(GX[1], ay2, NW, ah2, '闸门 · 判定', 'resolve_product',
      ['+ convert_to_base_unit'], 'gate')
state(GX[2], ay2, NW, ah2, 'POSTED 已入账', 'ledger 正向流水',
      ['普通 INSERT（禁 OR 策略）'], 'db')
state(GX[3], ay2, NW, ah2, 'REVERSED 已红冲', 'is_reversal = 1',
      ['原行不改 · 终态'], 'final', final=True)
state(GX[1], by2, NW, bh2, 'SKIPPED 已跳过', 'skips.resolved = 0',
      ['reason: no_product…'], 'bad')
state(GX[2], by2, NW, bh2, 'RESOLVED 已修复', 'skips.resolved = 1',
      ['补建档 / 补归一 / 补换算'], 'active')

my = ay2 + ah2 / 2
trans(GX[0] + NW, GX[1], my, '取行', '[按 sort_order]', 'green')
trans(GX[1] + NW, GX[2], my, '✅ 三关全过', '[SKU·数量·折算]', 'blue')
trans(GX[2] + NW, GX[3], my, '↩ 红冲', '[写反向流水]', 'red')
selfloop(GX[2], ay2, NW, '⟳ 重复点过账 → 幂等跳过（先查后写）', 'gray', 8.4, 18)

# 闸门 → SKIPPED（下折）
add(f'<path d="M580 {ay2+ah2} L580 {by2}" stroke="{COL["red"]}" stroke-width="1.6" '
    f'fill="none" marker-end="url(#a-red)"/>')
text(590, 478, '❌ 记 skip + reason', 8.6, COL['red'])
# SKIPPED → RESOLVED
trans(GX[1] + NW, GX[2], by2 + bh2 / 2, '修数据', '[resolved = 1]', 'green')
# RESOLVED → POSTED（上折，补过账）
add(f'<path d="M876 {by2} L876 {ay2+ah2}" stroke="{COL["green"]}" stroke-width="1.6" '
    f'fill="none" marker-end="url(#a-green)"/>')
text(886, 478, '补过账', 8.6, COL['green'])

box(RX, 380, RW, 164, [
    '两类跳过 · 别混（§4.3）',
    '✅ 可补：no_product / no_conversion /',
    '    bad_base_unit / bad_qty（数据问题）',
    '❌ 不可补：not_tracking',
    '    实盘数已含这批货，补了会重复计入',
    '再点一次「过账」= 补过账；已入账行走幂等',
    '⚠️ R14：product 悬空 FK 阻塞「补建档」',
], 'note', 9.1, bold_first=True)
text(206, 552, '写入契约：stock_ledger 一律普通 INSERT，禁用 OR REPLACE / OR IGNORE / ON CONFLICT（§3.3）', 9.2, '#64748b')


# ================= ③ is_tracking 状态机 =================
Y3, H3 = 572, 230
lane(Y3, H3, '3', '跟踪状态机', 'product_stock\n.is_tracking\n（仓 × SKU）', COL['purple'])
ty, th = 630, 96
state(220, ty, 330, th, '未启用 · NOT_TRACKING', 'is_tracking = 0',
      ['对外显示 0 · 不参与缺货判断', '这是「没算」，不是「真 0」'], 'init', initial=True)
state(1060, ty, 330, th, '已启用 · TRACKING', 'is_tracking = 1',
      ['对外 = quantity · 参与缺货判断', 'tracking_started_at = now'], 'state')

trans(550, 1060, 650, '盘点 / 归零（唯一入口）',
      '[写 adjust 对齐实际数]  is_tracking = 1', 'purple', fs1=10, fs2=8.6)
trans(1060, 550, 706, '停用', '[这个数我不敢信] 置 0，流水全部保留', 'gray', reverse=True, fs1=10, fs2=8.6)
forbid(550, 1010, 742, '⛔ 只置 flag 直接启用 / 显示内部累计 → A8 禁止（唯一入口 = 盘点 / 归零）', x_mark=1030)

selfloop(270, ty, 210, '⟳ 过账：流水照记·内部累计·对外 0（绝不自动启用）', 'gray', 8.2, 22)
selfloop(1110, ty, 210, '⟳ 过账 +quantity；冲销到 0 仍是 1（真 0）', 'gray', 8.2, 22)
text(220, 772, '⭐ 盘点填「当前实际数」，天然包含未启用期间已入的货 → 不需要补过账、不会重复计入（§3.2）', 9.5, '#5b21b6')
text(220, 790, '停用期间的累计同样「不敢信」→ 重新启用只能再走 ④ 盘点 / 归零写 adjust，不提供快捷启用（A8）', 9.5, '#991b1b')


# ================= ④ 盘点单状态机 =================
Y4, H4 = 814, 196
lane(Y4, H4, '4', '盘点单状态机', 'stock_counts.status\nopen / closed', COL['amber'])
cy, ch = 866, 74
state(GX[0], cy, NW, ch, 'OPEN · 建单', "status = 'open'",
      ['as_of 冻结时点', 'book_quantity 快照'], 'init', initial=True)
state(GX[1], cy, NW, ch, '录入中', 'actual_quantity',
      ['PC 粘贴 / 导出表', '/m/stock-count 现场录'], 'active')
state(GX[2], cy, NW, ch, '提交闸门', 'POST .../submit',
      ['基准 + 期间变动', '逐笔人工确认'], 'gate')
state(GX[3], cy, NW, ch, 'CLOSED · 已提交', "status = 'closed'",
      ['delta≠0 写 adjust', 'is_tracking = 1'], 'final', final=True)
cyy = cy + ch / 2
trans(GX[0] + NW, GX[1], cyy, '建单', '[勾 SKU + as_of]', 'green')
trans(GX[1] + NW, GX[2], cyy, '录实盘数', '[NULL = 待录]', 'amber')
trans(GX[2] + NW, GX[3], cyy, '提交', '[delta 计算]', 'purple')

box(RX, 856, RW, 118, [
    'A5 · 时点公式（顺序无关）',
    '基准余额 = SUM(ledger WHERE occurred_at ≤ as_of)',
    '期间变动 = SUM(ledger WHERE occurred_at > as_of)',
    'delta = 实盘 − 基准 − 期间变动',
    '先数货后入库 / 先入库后数货 → 结果一致',
], 'gate', 9.1, bold_first=True)
text(206, 984, '重复提交 → 409  ·  草稿保护：只有 submit 才写库存流水  ·  open 期间可选简案：禁止对该范围 SKU 过账', 9.3, '#64748b')


# ================= ⑤ 统一写入层 =================
Y5, H5 = 1022, 170
lane(Y5, H5, '5', '统一写入层', '所有状态转换共用\n的事务出口 · 不变量', COL['blue'])
cells = [
    ('BEGIN IMMEDIATE · 单一连接',
     ['模型层不得自行 commit / close（A2）', '中途异常 → 4 张表全回滚']),
    ('4 表原子写',
     ['postings(1) + ledger(N 普通 INSERT)', 'product_stock(原子 +?) + skips(M)']),
    ('ledger 只追加（A3）',
     ['3 条守卫触发器禁 UPDATE/DELETE/REPLACE', '触发器只做守卫，不承载业务计算']),
    ('账可验证（A1 / A4 / A7）',
     ['balance_after 链 + occurred_at = 订单 date', 'abs(qty − SUM(ledger)) < 1e-6']),
]
for i, (head, lines) in enumerate(cells):
    x = 206 + i * 368
    f, st, tc = PAL['db' if i < 3 else 'active']
    add(f'<rect x="{x}" y="1074" width="344" height="70" rx="8" fill="{f}" '
        f'stroke="{st}" stroke-width="1.3"/>')
    text(x + 10, 1093, head, 11, tc, weight='bold')
    for j, ln in enumerate(lines):
        for seg in wrap(ln, 328, 9):
            text(x + 10, 1108 + j * 15, seg, 9, '#475569')
text(206, 1170, 'verify_stock_balance.py 每阶段收尾必跑  ·  AuditLog.log() 自动注入 operator_id  ·  归零强制填 memo 原因  ·  stock_schema_check.py 扫触发器 SQL 白名单', 9.3, '#64748b')


# ================= Footer =================
add('<line x1="24" y1="1202" x2="1656" y2="1202" stroke="#e2e8f0" stroke-width="1.5"/>')
text(28, 1224, 'V1 边界 / V2 预留', 12.5, '#0f172a', weight='bold')
box(28, 1234, 800, 34, ['✅ V1：入库过账(+)、红冲、盘点、归零、停用/重新启用、只读库存页、对账、审计留痕'], 'active', 9.4)
box(28, 1272, 800, 34, ['⛔ V1 不做：出货/装柜扣减、仓间调拨、金额成本账、allocated/available、批次效期、收发存汇总'], 'bad', 9.4)
box(846, 1234, 810, 72, [
    '┄ V2（虚线）：出货 / 装柜扣减 = 同构状态机、符号相反，写 outbound / loading 流水；',
    '扣减后 quantity 变负标红提示。调拨需成对流水 + pair_id，不是加个 biz_type 就行。',
    '唯一口径：多仓过账方案 §3.9（v3.1）｜落地：开发计划阶段 1.5 / 3 / 5 / 7｜本图是设计态，非已实现',
], 'note', 9.2)

add('</svg>')
svg = '\n'.join(S)

TPL = '''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>库存变更 · 状态机流转图（V1）</title>
<style>
  :root{--bg:#f1f5f9;--ink:#0f172a;--muted:#64748b}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font-family:"Microsoft YaHei","PingFang SC","Segoe UI",sans-serif}
  .toolbar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:10px;padding:10px 18px;
    background:rgba(255,255,255,.94);border-bottom:1px solid #e2e8f0;backdrop-filter:blur(6px)}
  .toolbar b{font-size:14px;margin-right:8px}
  .toolbar span{font-size:12px;color:var(--muted);margin-right:auto}
  button{font:inherit;font-size:12px;padding:6px 14px;border:1px solid #cbd5e1;border-radius:7px;background:#fff;cursor:pointer;color:#334155}
  button:hover{background:#ecfdf5;border-color:#21956c;color:#14664d}
  .canvas{max-width:1680px;margin:16px auto 24px;background:#fff;box-shadow:0 6px 28px rgba(15,23,42,.10);border-radius:10px;overflow:hidden}
  svg{display:block;width:100%;height:auto}
  .tip{max-width:1680px;margin:0 auto;padding:0 18px 24px;font-size:12px;color:var(--muted);line-height:1.85}
  @page{size:A3 landscape;margin:6mm}
  @media print{body{background:#fff}.toolbar,.tip{display:none}.canvas{box-shadow:none;margin:0;max-width:none;border-radius:0}}
</style>
</head>
<body>
<div class="toolbar"><b>库存变更 · 状态机流转图</b><span>5 条泳道 · 4 组状态机 + 统一事务出口 · 可缩放 / A3 横向打印 / 导出 SVG</span>
<button onclick="window.print()">🖨 打印</button><button onclick="dl()">⬇ 下载 SVG</button></div>
<div class="canvas" id="c">%%SVG%%</div>
<div class="tip">读图顺序：① 单据状态机（is_locked × postings.status）→ ② 明细行（跳过 / 幂等 / 红冲）→ ③ 跟踪状态机（is_tracking，唯一启用入口）→ ④ 盘点单（open / closed）→ ⑤ 所有转换共用的事务出口。<br>
箭头上方是<b>事件</b>，下方是<b>[守卫] / 动作</b>；红虚线 ✕ 表示被禁止的转换；⟳ 是自转换（状态不变但流水仍写）。口径以 <code>docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md</code> §3.9（v3.1）为唯一来源，本图为设计态，不表示已实现。</div>
<script>
function dl(){const s=document.querySelector('#c svg').outerHTML;const b=new Blob(['<?xml version="1.0" encoding="UTF-8"?>\\n'+s],{type:'image/svg+xml;charset=utf-8'});
const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='库存状态机流转图.svg';a.click();URL.revokeObjectURL(a.href);}
</script>
</body></html>'''

out_path = 'D:/WORKLOG-APP/库存变更流程图.html'
open(out_path, 'w', encoding='utf-8', newline='\n').write(TPL.replace('%%SVG%%', svg))

ET.fromstring(svg)
print('SVG XML 良构: OK')
print('输出:', out_path, '|', os.path.getsize(out_path), 'bytes | 节点片段', len(S))
print('节点文字溢出:', len(OVERFLOW), OVERFLOW[:8])
print('转换标签过宽:', len(LABWARN), LABWARN[:8])
