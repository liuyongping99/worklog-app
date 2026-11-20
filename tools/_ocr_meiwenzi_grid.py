# -*- coding: utf-8 -*-
"""美纹纸 11 行：规格列 / 数量列 / 行10型号 的同截图数字模板逐格 OCR。

整串 simsun 渲染比对对 ASCII 有约 1px 宽差，在 10mm↔16mm、24mm↔22mm、
1件↔2件 这类「只差一位数字」的候选上会误判，故最终判定一律用
本截图编号列 031401..031411 的 0-9 点阵模板做逐像素 dice。
"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T09-05-43-596Z-64fbcb2c.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
W = 6


def yr(i):
    return (36 + 19 * (i - 1) + 1, 36 + 19 * i - 1)


def glyph(i, j, x0):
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


# 数字模板全部取自本截图编号列（起点 205）：行1=031401, 行2..9 末位=2..9
T = {}
for d, (i, j) in {'0': (1, 0), '3': (1, 1), '1': (1, 2), '4': (1, 3),
                  '2': (2, 5), '5': (5, 5), '6': (6, 5), '7': (7, 5),
                  '8': (8, 5), '9': (9, 5)}.items():
    T[d] = glyph(i, j, 205)
# 字母模板取自型号行1 '6mm*13y'（起点 604）
T['m'] = glyph(1, 1, 604)
T['*'] = glyph(1, 3, 604)
T['y'] = glyph(1, 6, 604)
T['r'] = glyph(2, 11, 604)


def ocr(i, x0, n, ts):
    """逐格 OCR，返回 (字符串, 总置信, 低置信格)"""
    out, total, low = [], 0.0, []
    for j in range(n):
        g = glyph(i, j, x0)
        if g is None:
            out.append(' ')
            continue
        s, c = max(((dice(g, t), ch) for ch, t in ts.items() if t is not None),
                   key=lambda x: x[0])
        total += s
        if s < 0.80:
            out.append('?')
            low.append((j, round(s, 3), c))
        else:
            out.append(c)
    return ''.join(out).rstrip(), round(total, 3), low


def best_x0(i, lo, hi, n, ts):
    cands = []
    for x0 in range(lo, hi + 1):
        s, tot, low = ocr(i, x0, n, ts)
        cands.append((tot, x0, s, low))
    cands.sort(reverse=True)
    return cands


DIGITS = {k: v for k, v in T.items() if k.isdigit()}

print('=== 规格列 11 行（数字模板 + m；起点 446..449 自适应）===')
SPEC = []
for i in range(1, 12):
    tot, x0, s, low = best_x0(i, 446, 449, 5, {**DIGITS, 'm': T['m']})[0]
    SPEC.append(s)
    print('  行%2d  x0=%-4d  OCR=%-8r score=%-7s low=%s' % (i, x0, s, tot, low or ''))
print('  规格清单 =', SPEC)

print('\n=== 型号列 行10/11（起点 603..606）===')
for i in (10, 11):
    tot, x0, s, low = best_x0(i, 603, 606, 5, {**DIGITS, 'm': T['m']})[0]
    print('  行%2d  x0=%-4d  OCR=%-8r score=%-7s low=%s' % (i, x0, s, tot, low or ''))

print('\n=== 型号列 行1..6 数字逐格（起点 604/605）===')
for i in range(1, 7):
    for x0 in (604, 605):
        s, tot, low = ocr(i, x0, 15, {**DIGITS, 'm': T['m'], '*': T['*'],
                                      'y': T['y'], 'r': T['r']})
        print('  行%2d x0=%d OCR=%-18r score=%-7s low=%s' % (i, x0, s, tot, low or ''))

print('\n=== 库存数量（行2/行4）===')
for i in (2, 4):
    for x0 in (1039, 1040, 1041, 1042):
        g = glyph(i, 0, x0)
        sc = sorted(((round(dice(g, t), 4), c) for c, t in DIGITS.items()), reverse=True)[:3]
        print('  行%d x0=%-5d shape=%-10s top=%s' % (i, x0, str(g.shape if g is not None else None), sc))

print('\n=== 辅助数量首位数字（行2/行4，起点 1162..1166）===')
for i in (2, 4):
    for x0 in (1162, 1163, 1164, 1165, 1166):
        g = glyph(i, 0, x0)
        sc = sorted(((round(dice(g, t), 4), c) for c, t in DIGITS.items()), reverse=True)[:3]
        print('  行%d x0=%-5d shape=%-10s top=%s' % (i, x0, str(g.shape if g is not None else None), sc))
