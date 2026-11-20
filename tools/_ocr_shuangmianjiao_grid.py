# -*- coding: utf-8 -*-
"""双面胶截图 36 行：同截图数字/字母点阵模板的逐格 OCR（交叉校验人工清单）。

字体宋体 12px 点阵，半角字符格宽 6px、汉字/全角括号 12px。
模板全部取自本截图内部（编号 031101..031109 覆盖数字 0..9，
行1 型号/规格提供 . m * y r B），故同字符串 dice=1.0。
仅对纯 ASCII 的编号/规格/型号(行1..32)自动识别；行33..36 型号含
全角括号与汉字，已由 _string_match_shuangmianjiao.py 整串重建定死。
"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T06-23-18-705Z-d659d5cc.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)

COLS = {'code': (212, 294, 215), 'spec': (455, 612, 457), 'model': (612, 729, 614)}
W = 6


def yr(i):
    return (30 + 19 * (i - 1) + 1, 30 + 19 * i - 1)


def glyph(i, cn, j):
    x0, x1, s = COLS[cn]
    y0, y1 = yr(i)
    t = INK[y0:y1, s + W * j:s + W * (j + 1)]
    ys, xs = np.where(t)
    if len(xs) == 0:
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 1.0 if A is B else 0.0
    if A.shape != B.shape:
        return 0.0
    return 2 * (A & B).sum() / (A.sum() + B.sum())


# ---- 模板库（全部来自本截图） ---------------------------------------------
T = {}
# 数字 0..9：编号行 1..9 的第 5 格是 1..9，第 0 格/第 1 格是 0/3
for d in range(1, 10):
    T[str(d)] = glyph(d, 'code', 5)
T['0'] = glyph(1, 'code', 0)
T['3'] = glyph(1, 'code', 1)
# 行1 规格 '3mmB0' -> m, B
T['m'] = glyph(1, 'spec', 1)
T['B'] = glyph(1, 'spec', 3)
# 行1 型号 '2.7mm*18y*480r' -> . * r ；行9 型号 '15mm*18y' 末格 -> y
T['.'] = glyph(1, 'model', 1)
T['*'] = glyph(1, 'model', 5)
T['*2'] = glyph(1, 'model', 9)          # 紧跟 y 下伸的星号，切格后宽度 6
T['r'] = glyph(1, 'model', 13)
T['y'] = glyph(9, 'model', 7)
LABEL = {k: ('*' if k.startswith('*') else k) for k in T}

print('=== 模板形状 ===')
for k in sorted(T):
    print('  %-3r %s' % (k, T[k].shape if T[k] is not None else None))


def ocr(i, cn, maxj=20, thresh=0.80):
    out, low = [], []
    for j in range(maxj):
        g = glyph(i, cn, j)
        if g is None or (g.sum() < 3 and g.shape != (1, 1)):  # 噪声；但保留小数点 1x1
            out.append(' ')
            continue
        best = max(((dice(g, t), ch) for ch, t in T.items()), key=lambda x: x[0])
        if best[0] < thresh:
            out.append('?')
            low.append((j, round(best[0], 3), best[1], g.shape))
        else:
            out.append(LABEL[best[1]])
    return ''.join(out).rstrip(), low


print('\n=== 编号 OCR（应为 031101..031136）===')
bad = []
for i in range(1, 37):
    s, low = ocr(i, 'code', 6)
    want = '0311%02d' % i
    flag = 'OK' if s == want else 'DIFF'
    if s != want or low:
        bad.append((i, s, want, low))
    print('  %2d %s %-8s want=%s %s' % (i, flag, repr(s), want, low if low else ''))
print('  编号不符行数 =', len(bad))

print('\n=== 规格 OCR（36 行）===')
specs = []
for i in range(1, 37):
    s, low = ocr(i, 'spec', 10)
    specs.append(s)
    print('  %2d %-10r %s' % (i, s, low if low else ''))
print('  SPECS =', specs)

print('\n=== 型号 OCR（行 1..32，纯 ASCII）===')
models = []
for i in range(1, 33):
    s, low = ocr(i, 'model', 15 if i <= 8 else 8)
    models.append(s)
    print('  %2d %-24r %s' % (i, s, low if low else ''))
print('  MODELS =', models)

print('\n=== 行 33..36 型号：ASCII 前缀 OCR + 括号/汉字区与行33 比对 ===')


def region(i, x0, x1):
    y0, y1 = yr(i)
    t = INK[y0:y1, x0:x1]
    ys, xs = np.where(t)
    if len(xs) == 0:
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


ref_tail = region(33, 687, 729)          # '（央士）' 的墨迹
print('  ref tail shape =', ref_tail.shape if ref_tail is not None else None)
for i in range(33, 37):
    pre, low = ocr(i, 'model', 12)
    tail = region(i, 687, 729)
    print('  %2d ASCII=%-14r tail_dice=%.4f tail_shape=%s %s'
          % (i, pre, dice(tail, ref_tail), tail.shape if tail is not None else None,
             low if low else ''))
