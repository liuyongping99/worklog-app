# -*- coding: utf-8 -*-
"""牛皮胶 3 行：同截图数字点阵模板逐格 OCR + 争议末字母候选比对.

整串 simsun 渲染对 ASCII 有约 1px 宽差，故编号/规格/数量一律用本截图
编号列 031501/031503/031502 的 0-9 点阵模板做逐像素 dice 定死。
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T09-20-25-881Z-59a04bb6.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
W = 6
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)


def yr(i):
    return (32 + 19 * (i - 1) + 1, 32 + 19 * i - 1)


def glyph(i, j, x0):
    y0, y1 = yr(i)
    t = INK[y0:y1, x0 + W * j:x0 + W * (j + 1)]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None or A.shape != B.shape:
        return 0.0
    return 2 * (A & B).sum() / (A.sum() + B.sum())


def rend(ch):
    im = Image.new('L', (40, 24), 0)
    ImageDraw.Draw(im).text((0, 0), ch, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    return ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


# ---- 同截图数字模板（编号列起点 220）----
# 行1=031501 行2=031503 行3=031502
T = {}
for d, (i, j) in {'0': (1, 0), '3': (1, 1), '1': (1, 2), '5': (1, 3),
                  '3b': (2, 5), '2': (3, 5)}.items():
    T[d] = glyph(i, j, 220)
# 规格行2/3 '72mm'（起点 463）补 7 / m；辅助单位行1 '1件=40个' 补 4
T['7'] = glyph(2, 0, 463)
T['2b'] = glyph(2, 1, 463)
T['m'] = glyph(2, 2, 463)
T['4'] = glyph(1, 3, 956 + 0) if False else None  # 变宽串，另行取
# 库存 '0.25'（起点 1056）补 2/5 校验；辅助数量 '10个'（起点 1180）补 1/0 校验
T['2c'] = glyph(1, 2, 1056)
T['5b'] = glyph(1, 3, 1056)

DIGITS = {k: v for k, v in T.items() if k in '0123457' and v is not None}
print('=== 模板形状 ===')
for k, v in T.items():
    print('  %-4s %s' % (k, v.shape if v is not None else None))


def ocr(i, x0, n, ts):
    out, low = [], []
    for j in range(n):
        g = glyph(i, j, x0)
        if g is None:
            out.append(' ')
            continue
        s, c = max(((dice(g, t), ch) for ch, t in ts.items() if t is not None),
                   key=lambda x: x[0])
        if s < 0.80:
            out.append('?')
            low.append((j, round(s, 3), c))
        else:
            out.append(c)
    return ''.join(out).rstrip(), low


print('\n=== 编号列 3 行 OCR（起点 220，6 格）===')
CODES = []
for i in range(1, 4):
    s, low = ocr(i, 220, 6, {**DIGITS, 'm': T['m']})
    CODES.append(s)
    print('  行%d OCR=%r low=%s' % (i, s, low or ''))
print('  编号清单 =', CODES)

print('\n=== 规格列 行1（起点 462，6 格；模板含 0/1/2/3/4/5/7/m + 渲染 * r y z v）===')
rend_t = {ch: rend(ch) for ch in '*ryzvx'}
for x0 in (461, 462, 463):
    s, low = ocr(1, x0, 6, {**DIGITS, 'm': T['m'], **rend_t})
    print('  x0=%d OCR=%r low=%s' % (x0, s, low or ''))

print('\n=== 规格列 行2/3（起点 463，4 格）===')
for i in (2, 3):
    for x0 in (462, 463, 464):
        s, low = ocr(i, x0, 4, {**DIGITS, 'm': T['m']})
        print('  行%d x0=%d OCR=%r low=%s' % (i, x0, s, low or ''))

print('\n=== 库存数量 行1（起点 1056，4 格；点号另判）===')
for x0 in (1055, 1056, 1057):
    s, low = ocr(1, x0, 4, DIGITS)
    print('  x0=%d OCR=%r low=%s' % (x0, s, low or ''))

print('\n=== 辅助数量 行1 首位数字（起点 1180，2 格数字）===')
for x0 in (1179, 1180, 1181):
    s, low = ocr(1, x0, 2, DIGITS)
    print('  x0=%d OCR=%r low=%s' % (x0, s, low or ''))

print('\n=== 行1 规格末字符：截图格 vs 候选 ===')
last = glyph(1, 5, 462)
print('  screenshot last shape =', last.shape if last is not None else None)
for ch in 'ryzvx':
    print('    render(%r) %-12s dice=%.4f' % (ch, str(rend(ch).shape), dice(last, rend(ch))))
# 同截图里的 y（行3型号 '100y' 里的 y，起点 620 变宽串，定位 x≈688..694）
print('  --- 与同截图行3型号 y 对比 ---')
for x in range(680, 700):
    y0, y1 = yr(3)
    t = INK[y0:y1, x:x + 6]
    ys2, xs2 = np.where(t)
    if not len(xs2):
        continue
    g = t[ys2.min():ys2.max() + 1, xs2.min():xs2.max() + 1]
    d = dice(last, g)
    if d > 0.6:
        print('    x=%d shape=%s dice_vs_last=%.4f' % (x, g.shape, d))

print('\n=== 行3 型号：变宽逐格解析（起点 620）===')
# 期望 '10个/件*100y/个'：6,6,12,6,12,6,6,6,6,6,6,12
seq = ['1', '0', '个', '/', '件', '*', '1', '0', '0', 'y', '/', '个']
widths = [6, 6, 12, 6, 12, 6, 6, 6, 6, 6, 6, 12]
x = 620
y0, y1 = yr(3)
for ch, w in zip(seq, widths):
    t = INK[y0:y1, x:x + w]
    ys2, xs2 = np.where(t)
    if len(xs2):
        g = t[ys2.min():ys2.max() + 1, xs2.min():xs2.max() + 1]
        print('  x=%-4d w=%-3d expect=%-2s ink_bbox_w=%-3d ink=%d' % (x, w, ch, g.shape[1], g.sum()))
    else:
        print('  x=%-4d w=%-3d expect=%-2s EMPTY' % (x, w, ch))
    x += w
print('  end x =', x, '| screenshot model bbox end = 707')

print('\n=== 行3 型号 ASCII 数字逐格 dice（668..694 区）===')
for x0 in (668, 669, 670, 671, 672, 673):
    g = glyph(3, 0, x0)
    if g is None:
        continue
    best = sorted(((round(dice(g, t), 4), c) for c, t in DIGITS.items()), reverse=True)[:3]
    print('  x0=%-4d shape=%-10s top=%s' % (x0, str(g.shape), best))
