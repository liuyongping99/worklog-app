# -*- coding: utf-8 -*-
"""美纹纸 11 行：候选字符串点阵重建比对 + 同截图数字模板逐格 OCR（可复跑硬证据）。

截图坐标（2026-11-16 09:05）：
  竖线 160/201/283/444/601/741/836/937/1038/1161/1262/1323
  行 i 的 y = 36+19*(i-1) .. 36+19*i（表头 17..36）
  等宽 6px/字符：编号起点 205，规格起点 447，型号起点 604/605

字体宋体 12px 点阵（汉字与 simsun.ttc size=12 逐像素 1.0）。
ASCII 数字渲染与截图有约 1px 宽差，故看候选相对高低；
数字 0/6/8 的最终判定另外用「同截图编号列模板」逐像素 dice 定死。
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T09-05-43-596Z-64fbcb2c.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)

COLS = {'code': (201, 283), 'name': (283, 444), 'spec': (444, 601),
        'model': (601, 741), 'base': (741, 836), 'aux': (937, 1038),
        'stock': (1038, 1161), 'auxqty': (1161, 1262), 'price': (1262, 1323)}


def yr(i):
    return (36 + 19 * (i - 1) + 1, 36 + 19 * i - 1)


def cell(i, col):
    y0, y1 = yr(i)
    x0, x1 = COLS[col]
    t = INK[y0:y1, x0 + 1:x1 - 1]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def render(s):
    im = Image.new('L', (500, 24), 0)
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
    ('code', 1, '行1 编号前缀', ['031401', '031406', '030601', '031301']),
    ('code', 2, '行2 编号', ['031402', '031401', '031407']),
    ('name', 1, '品名', ['美纹纸', '美纹纸 ', '美文纸']),
    ('base', 1, '基本单位', ['件', '条', '卷']),
    ('aux', 1, '辅助单位', ['1件', '1件 ', '1卷']),
    ('spec', 1, '行1 规格', ['6mm', '8mm', '6mn']),
    ('spec', 3, '行3 规格', ['10mm', '16mm', '10mn']),
    ('spec', 4, '行4 规格', ['15mm', '12mm', '13mm']),
    ('spec', 5, '行5 规格', ['12mm', '15mm', '22mm']),
    ('spec', 6, '行6 规格', ['24mm', '22mm', '21mm']),
    ('spec', 7, '行7 规格', ['18mm', '10mm', '13mm']),
    ('spec', 9, '行9 规格', ['22mm', '20mm', '24mm']),
    ('spec', 10, '行10 规格', ['40mm', '4Omm', '10mm']),
    ('spec', 11, '行11 规格', ['50mm', '5Omm', '30mm']),
    ('model', 1, '行1 型号', ['6mm*13y', '6mm*13v', '6mm*18y']),
    ('model', 2, '行2 型号末尾', ['8mm*13y*336r', '8mm*13y*33br', '8mm*13y*336x', '8mm*18y*336r']),
    ('model', 3, '行3 型号 7y/17y', ['10mm*7y*264r', '10mm*17y*264r', '10mm*7y*264x']),
    ('model', 4, '行4 型号 168r/160r', ['13.5mm*10y*168r', '13.5mm*10y*160r', '13.5mm*10y*166r', '13.5mm*19y*168r']),
    ('model', 5, '行5 型号 12mm/12.0mm', ['12mm*10y*168r', '12.0mm*10y*160r', '12mm*10y*160r', '12.0mm*10y*168r']),
    ('model', 6, '行6 型号 108r/168r', ['22.5mm*19y*108r', '22.5mm*19y*168r', '22.5mm*19y*100r', '22.5mm*10y*108r']),
    ('model', 10, '行10 型号', ['40mm', '4Omm', '40mn']),
    ('model', 11, '行11 型号', ['50mm', '5Omm', '50mn']),
    ('stock', 2, '行2 库存数量', ['2', '1', '3']),
    ('auxqty', 2, '行2 辅助数量', ['2件', '1件', '2件 ']),
    ('stock', 4, '行4 库存数量', ['1', '2', '7']),
    ('auxqty', 4, '行4 辅助数量', ['1件', '2件', '1件 ']),
    ('price', 1, '预设售价', ['****', '***', '*****']),
]

print('=== 候选点阵重建比对（dice 最高者为截图实际内容）===')
winners = {}
for col, i, label, cands in CASES:
    t = cell(i, col)
    if t is None:
        print('  [%s r%-2d] %-20s EMPTY (NULL)' % (col, i, label))
        continue
    scored = []
    for s in cands:
        d, arg = best_dice(t, s)
        scored.append((round(d, 4), s, arg[2]))
    scored.sort(reverse=True)
    winners[(col, i)] = scored[0][1]
    print('  [%-6s r%-2d] %-20s ink=%s' % (col, i, label, t.shape))
    for d, s, shape in scored:
        print('      %.4f  %-24r %s' % (d, s, shape))
    print('      -> WINNER = %r' % scored[0][1])

# ---- 同截图数字模板逐格 OCR：定死型号里的 0/6/8 ----
X0 = 604
W = 6


def glyph(i, j, x0=X0):
    y0, y1 = yr(i)
    t = INK[y0:y1, x0 + W * j:x0 + W * (j + 1)]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape != B.shape:
        return 0.0
    return 2 * (A & B).sum() / (A.sum() + B.sum())


# 编号列字符起点 205：行1=031401 -> 0,3,1,4,0,1；行8=031408 提供 8
def gcode(i, j):
    return glyph(i, j, 205)


T = {'0': gcode(1, 0), '3': gcode(1, 1), '1': gcode(1, 2),
     '4': gcode(1, 3), '2': gcode(2, 5), '5': gcode(5, 5),
     '6': gcode(6, 5), '7': gcode(7, 5), '8': gcode(8, 5),
     '9': gcode(9, 5)}
print('\n=== 同截图编号列模板形状 ===')
for k in sorted(T):
    print('  %r %s' % (k, T[k].shape if T[k] is not None else None))

print('\n=== 型号列数字逐格 dice（0 / 6 / 8 判定）===')
# 行4 = 13.5mm*10y*168r -> j11=1 j12=6 j13=8
# 行5 = 12mm*10y*168r   -> j9=1  j10=6 j11=8
# 行6 = 22.5mm*19y*108r -> j11=1 j12=0 j13=8
for i, js in [(4, (11, 12, 13)), (5, (9, 10, 11)), (6, (11, 12, 13)),
              (2, (8, 9, 10)), (3, (8, 9, 10))]:
    print('  行%-2d' % i)
    for j in js:
        g = glyph(i, j)
        if g is None:
            print('    j%-2d EMPTY' % j)
            continue
        scores = sorted(((round(dice(g, t), 4), c) for c, t in T.items()
                         if t is not None), reverse=True)[:4]
        print('    j%-2d shape=%-10s dice=%s' % (j, str(g.shape), scores))

print('\n=== 11 行编号整列 OCR（应 031401..031411）===')
bad = []
for i in range(1, 12):
    out = []
    for j in range(6):
        g = gcode(i, j)
        if g is None:
            out.append(' ')
            continue
        s, c = max(((dice(g, t), ch) for ch, t in T.items() if t is not None),
                   key=lambda x: x[0])
        out.append(c if s >= 0.80 else '?')
    s = ''.join(out)
    exp = '0314%02d' % i
    ok = (s == exp)
    if not ok:
        bad.append((i, s))
    print('  行%2d OCR=%-8r expect=%-8r %s' % (i, s, exp, 'OK' if ok else 'MISMATCH'))
print('  mismatches =', bad)
