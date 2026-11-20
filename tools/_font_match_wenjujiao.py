# -*- coding: utf-8 -*-
"""文具胶 2 行：候选字符串点阵重建比对，定死易错点（可复跑硬证据）。

字体宋体 12px 点阵（汉字/全角与 simsun.ttc size=12 逐像素 1.0）。
对每处歧义列出候选，分别渲染后与截图单元格墨迹做对齐搜索 dice，
取最高者；纯 ASCII 数字字形渲染与截图有 1px 宽差，故看候选相对高低。
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T07-58-13-154Z-1639aaf5.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)

COLS = {'code': (193, 274), 'name': (274, 435), 'spec': (435, 592),
        'model': (592, 732), 'base': (732, 827), 'aux': (928, 1029)}
ROWS = {'r1': (36, 55), 'r2': (55, 74)}


def cell(row, col):
    y0, y1 = ROWS[row]
    x0, x1 = COLS[col]
    t = INK[y0 + 1:y1 - 1, x0 + 1:x1 - 1]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def render(s):
    im = Image.new('L', (400, 24), 0)
    ImageDraw.Draw(im).text((0, 0), s, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    return ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def best_dice(target, s):
    r = render(s)
    best = (0, None)
    for dy in range(-3, 4):
        for dx in range(0, 7):
            h, w = r.shape
            H, W = target.shape
            m = np.zeros((max(H, h + 6) + 8, max(W, w + 12) + 8), bool)
            t = np.zeros_like(m)
            py, px = 2 + dy, 2 + dx
            if py < 0 or px < 0 or py + h > m.shape[0] or px + w > m.shape[1]:
                continue
            m[py:py + h, px:px + w] = r
            t[2:2 + H, 2:2 + W] = target
            d = 2 * (m & t).sum() / (m.sum() + t.sum() + 1e-9)
            if d > best[0]:
                best = (d, (dx, dy, r.shape))
    return best


CASES = [
    ('r1', 'code', '商品编号前缀', ['031301', '031306', '030601', '031302']),
    ('r2', 'code', '商品编号第2行', ['031302', '031301', '031307']),
    ('r1', 'name', '品名', ['文具胶', '文具肢', '文且胶']),
    ('r2', 'name', '品名第2行', ['文具胶', '文具肢']),
    ('r1', 'spec', '第1行规格', ['12*480r', '11*480r', '12*480x']),
    ('r2', 'spec', '第2行规格汉字', ['18*320r*大码', '18*320r*火码', '18*320r*大马']),
    ('r1', 'model', '第1行型号首数字/末尾', ['11*480r*38y', '12*480r*38y', '11*480r*38v']),
    ('r2', 'model', '第2行型号末尾', ['18*320r*35m', '18*320r*95m', '18*320r*35y', '18*320r*35n']),
    ('r1', 'base', '基本单位', ['条', '件', '卷']),
    ('r1', 'aux', '第1行辅助单位', ['1件=48条=480卷', '1件=48条=60卷', '1件=48条=48O卷']),
    ('r2', 'aux', '第2行辅助单位', ['1件=40条=320卷', '1件=40条=32O卷', '1件=40条=320圈']),
]

print('=== 候选点阵重建比对（dice 最高者为截图实际内容）===')
for row, col, label, cands in CASES:
    t = cell(row, col)
    scored = []
    for s in cands:
        d, arg = best_dice(t, s)
        scored.append((round(d, 4), s, arg[2]))
    scored.sort(reverse=True)
    print('  [%s %-5s] %-18s ink=%s' % (row, col, label, t.shape))
    for d, s, shape in scored:
        print('      %.4f  %-22r %s' % (d, s, shape))
    print('      -> WINNER = %r' % scored[0][1])
