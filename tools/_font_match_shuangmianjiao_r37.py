# -*- coding: utf-8 -*-
"""双面胶 031137（截图行5）字形零猜测校验：
  同截图数字模板 + 宋体 12px 点阵渲染，定死 10mmB0 的 0/O 与 （央士） 全/半角。
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T07-34-20-265Z-4bcf263f.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)
Y0, Y1 = 82 + 2, 101 - 2
W = 6


def cell(x0, x1):
    t = INK[Y0:Y1, x0:x1]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def glyph(col_start, j):
    return cell(188 + W * j, 188 + W * (j + 1)) if col_start == 'code' else \
           cell(431 + W * j, 431 + W * (j + 1))


def dice(A, B):
    if A is None or B is None:
        return 1.0 if A is B else 0.0
    if A.shape != B.shape:
        return 0.0
    return 2 * (A & B).sum() / (A.sum() + B.sum())


def render(s):
    im = Image.new('L', (260, 24), 0)
    ImageDraw.Draw(im).text((0, 0), s, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    return ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def best_dice(target, s, dxmax=8, dymax=4):
    r = render(s)
    best = (0, None)
    for dy in range(-dymax, dymax + 1):
        for dx in range(0, dxmax + 1):
            m = np.zeros((target.shape[0] + 8, target.shape[1] + 8), bool)
            py, px = 2 + dy, 2 + dx
            h, w = r.shape
            if py < 0 or px < 0 or py + h > m.shape[0] or px + w > m.shape[1]:
                continue
            m[py:py + h, px:px + w] = r
            t = np.zeros_like(m)
            t[2:2 + target.shape[0], 2:2 + target.shape[1]] = target
            d = 2 * (m & t).sum() / (m.sum() + t.sum() + 1e-9)
            if d > best[0]:
                best = (d, (dx, dy, r.shape))
    return best


print('=== 1. 规格 10mmB0：末字符 0 vs O ===')
spec_last = cell(431 + W * 5, 431 + W * 6)
code_zero = cell(188, 188 + W)                  # 编号 031137 首位 = 数字 0
for ch in '0O':
    print('  spec-last vs render(%r) dice = %.4f' % (ch, dice(spec_last, render(ch))))
print('  spec-last vs 编号首位 0 dice = %.4f' % dice(spec_last, code_zero))
print('  spec-last shape =', spec_last.shape, '| code_zero shape =', code_zero.shape)

print()
print('=== 2. 型号区整串重建 ===')
model_cell = cell(588, 702)
print('  screenshot model ink shape =', model_cell.shape)
for s in ['（央士）', '(央士)', '（央士) ', '（央土）', '（夹士）']:
    d, arg = best_dice(model_cell, s)
    print('  %-10r best dice = %.4f  arg=%s' % (s, d, arg))

print()
print('=== 3. 品名 / 规格 / 编号 / 单位整串重建 ===')
for label, x0, x1, s in [('name', 270, 428, '高粘双面胶'),
                          ('spec', 431, 585, '10mmB0'),
                          ('code', 188, 267, '031137'),
                          ('base', 705, 797, '件'),
                          ('aux', 901, 999, '1件')]:
    t = cell(x0, x1)
    d, arg = best_dice(t, s) if t is not None else (0, None)
    print('  %-5s %-10r ink=%-12s dice=%.4f arg=%s'
          % (label, s, t.shape if t is not None else None, d, arg))

print()
print('=== 4. 全角/半角括号字符簇宽度 ===')
t = INK[Y0:Y1, 588:702]
prof = t.sum(axis=0)
nz = [i for i, v in enumerate(prof) if v > 0]
runs, s0, pr = [], None, None
for i in nz:
    if s0 is None:
        s0 = pr = i
    elif i <= pr + 1:
        pr = i
    else:
        runs.append((588 + s0, 588 + pr, pr - s0 + 1)); s0 = pr = i
if s0 is not None:
    runs.append((588 + s0, 588 + pr, pr - s0 + 1))
print('  clusters (x0,x1,width) =', runs)
print('  半角 ( + 汉字 + 汉字 + ) ≈ 3+12+12+3 = 30px；全角 ≈ 12*4 = 48px')
