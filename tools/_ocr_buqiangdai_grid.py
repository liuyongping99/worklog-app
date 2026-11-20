# -*- coding: utf-8 -*-
"""补强带 5 行：同截图点阵模板 + simsun 渲染，定死规格/型号易错字符。

截图 1330x426；列线 160/205/287/448/605/745/840/941/1042/1165/1266/1327
行线 17/36/55/74/93/112/131（表头17..36；数据行1..5）
等宽 ASCII 6px、汉字 12px；墨迹判据 R<120 & G<120 & B<175。
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T06-10-01-566Z-5afe4f7d.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
Y = [17, 36, 55, 74, 93, 112, 131]
W = 6
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)


def glyph(i, j, x0, w=W):
    y0, y1 = Y[i] + 1, Y[i + 1] - 1
    t = INK[y0:y1, x0 + w * j:x0 + w * (j + 1)]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def piece(i, x0, w):
    y0, y1 = Y[i] + 1, Y[i + 1] - 1
    t = INK[y0:y1, x0:x0 + w]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape == B.shape:
        return 2 * (A & B).sum() / (A.sum() + B.sum())
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]:
        A, B = B, A
    h, w = A.shape
    H, WD = B.shape
    best = 0.0
    for dy in range(H - h + 1):
        for dx in range(WD - w + 1):
            sub = B[dy:dy + h, dx:dx + w]
            best = max(best, 2 * (A & sub).sum() / (A.sum() + sub.sum()))
    return best


def rend(ch):
    im = Image.new('L', (40, 24), 0)
    ImageDraw.Draw(im).text((0, 0), ch, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    return ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


CAND = '0123456789*ymrg'
R = {c: rend(c) for c in CAND}

# ---- 1. 编号列 OCR（同截图模板 0/1/2/3/4/5）----
CODES = ['032001', '032003', '032004', '032005', '032002']
T = {}
for c, i, j in [('0', 1, 0), ('3', 1, 1), ('2', 1, 2), ('1', 1, 5),
                ('4', 3, 5), ('5', 4, 5)]:
    T[c] = glyph(i, j, 209)
print('=== 编号列 30 格同截图模板 OCR ===')
for i in range(1, 6):
    s = ''
    for j in range(6):
        g = glyph(i, j, 209)
        c, _ = max(((c, dice(g, t)) for c, t in T.items()), key=lambda x: x[1])
        s += c
    print('  行%d OCR=%s 期望=%s %s' % (i, s, CODES[i - 1], 'OK' if s == CODES[i - 1] else 'MISMATCH'))

# ---- 2. 规格列逐格：起点 x=451，格式「ddmm黑色」----
print('\n=== 规格列 d1 d2 m m 黑 色（x0=451）===')
for i in range(1, 6):
    parts = []
    for j in range(4):
        g = glyph(i, j, 451)
        top = sorted(((round(dice(g, R[c]), 4), c) for c in CAND), reverse=True)[:3]
        parts.append('%s%s' % (top[0][1], top))
    print('  行%d d1=%s d2=%s m1=%s m2=%s' % (i, *parts))

# ---- 3. 型号列逐格：起点 x=608，格式「ddmm*7y*dddr黑色」----
print('\n=== 型号列逐格（x0=608, 14 格）===')
# 用编号模板判数字位，simsun 判非数字位
MODEL_EXPECT = ['12mm*7y*180r', '12mm*7y*180r', '12mm*7y*180r', '12mm*7y*180r', '24mm*7y*110r']
for i in range(1, 6):
    out = ''
    detail = []
    for j in range(14):
        g = glyph(i, j, 608)
        top = sorted(((round(dice(g, R[c]), 4), c) for c in CAND), reverse=True)[:3]
        out += top[0][1]
        detail.append('%d:%s%s' % (j + 1, top[0][1], top))
    print('  行%d OCR=%s 期望=%s %s' % (i, out, MODEL_EXPECT[i - 1], 'OK' if out == MODEL_EXPECT[i - 1] else '?'))
    print('      ' + ' | '.join(detail))

# ---- 4. 争议位带平移 dice 精判 ----
print('\n=== 争议位精判 ===')
CASES = [
    ('规格行3 第2位 8 vs 6', 3, 457, '8', '6'),
    ('型号行5 第9位 1 vs 8', 5, 656, '1', '8'),
    ('型号行1 第10位 8 vs 9', 1, 662, '8', '9'),
    ('型号行1 第12位 r vs g', 1, 674, 'r', 'g'),
]
for title, i, x0, ch1, ch2 in CASES:
    g = piece(i, x0, 6)
    print('  %s: glyph shape=%s ink=%d | %s=%.4f %s=%.4f' % (
        title, g.shape if g is not None else None, g.sum() if g is not None else 0,
        ch1, dice(g, R[ch1]), ch2, dice(g, R[ch2])))
    # 同截图互证：该格与其它行同位置
    same = []
    for k in range(1, 6):
        if k == i:
            continue
        gk = piece(k, x0, 6)
        same.append('%d:%.4f' % (k, dice(g, gk)))
    print('      同位置各行 dice =', ' '.join(same))

# ---- 5. 同截图整串互证（行1-4 型号应完全相同）----
print('\n=== 行1-4 型号整串带逐格互证 ===')
for j in range(14):
    g1 = glyph(1, j, 608)
    ds = [round(dice(g1, glyph(k, j, 608)), 4) for k in (2, 3, 4)]
    print('  格%-2d 行1 vs 行2/3/4 = %s' % (j + 1, ds))
