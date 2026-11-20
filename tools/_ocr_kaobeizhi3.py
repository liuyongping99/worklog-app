# -*- coding: utf-8 -*-
"""拷贝纸汉字确认：基本单位令/张 + 型号r12的'张' + 辅助数量单位。"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T05-02-40-891Z-e1f586f1.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 2] < 200) & (a[:, :, 0] < 120) & (a[:, :, 1] < 140)
Y = [17, 37] + [56 + 19 * i for i in range(15)] + [322]
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)


def glyph(x0, x1, r):
    sub = INK[Y[r] + 1:Y[r + 1] - 1, x0:x1]
    ys, xs = np.where(sub)
    if not len(xs):
        return None
    return sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def rend(ch):
    im = Image.new('L', (40, 24), 0)
    ImageDraw.Draw(im).text((0, 0), ch, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    return ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(xs) else None


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape == B.shape:
        return 2 * (A & B).sum() / (A.sum() + B.sum())
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]:
        A, B = B, A
    h, w = A.shape
    H, W = B.shape
    best = 0.0
    for dy in range(H - h + 1):
        for dx in range(W - w + 1):
            s = B[dy:dy + h, dx:dx + w]
            best = max(best, 2 * (A & s).sum() / (A.sum() + s.sum()))
    return best


def show(tag, m):
    print(tag, m.shape, int(m.sum()))
    for row in m:
        print('    ' + ''.join('#' if v else '.' for v in row))


print('=== 基本单位列 x759..852 每行整格 bbox + 令/张比对 ===')
CAND = ['令', '张', '件', '支', '码', '个', '本', '卷', '桶']
for r in range(1, 16):
    g = glyph(759, 852, r)
    if g is None:
        print('  r%02d EMPTY' % r)
        continue
    scores = sorted(((dice(g, rend(c)), c) for c in CAND), reverse=True)[:3]
    print('  r%02d shape=%-9s ink=%-3d top=%s' % (
        r, str(g.shape), int(g.sum()), [(round(s, 4), c) for s, c in scores]))

print('\n=== 辅助单位列 x955..1054 每行「1令/1张」===  (数字1 + 汉字) ===')
for r in [1, 11, 12, 13, 14, 15]:
    d = glyph(955, 970, r)
    h = glyph(970, 1054, r)
    if h is not None:
        scores = sorted(((dice(h, rend(c)), c) for c in CAND), reverse=True)[:3]
        print('  r%02d digit=%s hanzi shape=%s top=%s' % (
            r, '1' if d is not None and dice(d, rend('1')) > 0.9 else '?',
            str(h.shape), [(round(s, 4), c) for s, c in scores]))

print('\n=== 型号 r12 x621..757 第9-11格 (480后) 点阵 ===')
# 型号 r12 = 104*74*480???17?  -> j8,j9,j10 是 480 后三格
for j in [8, 9, 10, 11, 12, 13, 14, 15]:
    g = glyph(621 + 6 * j, 621 + 6 * (j + 1), 12)
    if g is not None:
        show('  r12 j%d' % j, g)

print('\n=== 规格 r13/r14 尾部 cm/CM 点阵 ===')
for r in [13, 14, 15]:
    for j in range(5, 11):
        g = glyph(464 + 6 * j, 464 + 6 * (j + 1), r)
        if g is not None:
            show('  r%02d spec j%d' % (r, j), g)
