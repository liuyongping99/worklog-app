# -*- coding: utf-8 -*-
"""A级大度灰板：用已验证的 0-9 模板对编号列逐格 OCR，定死乱序行。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T05-39-55-581Z-247d39a3.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 2] < 200) & (a[:, :, 0] < 120) & (a[:, :, 1] < 140)
Y = [34 + 19 * i for i in range(19)]

def glyph(x0, x1, r):
    sub = INK[Y[r - 1] + 1:Y[r] - 1, x0:x1]
    ys, xs = np.where(sub)
    return None if not len(xs) else sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]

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

# 从型号列 + 库存列建 0-9 模板（已知真值）
T = {}
MODEL_SEED = {1: '300', 2: '450', 3: '500', 4: '550', 5: '600', 6: '700', 7: '750',
              9: '800', 10: '800', 11: '800', 12: '800', 13: '800',
              14: '900', 15: '1000', 16: '1050', 17: '1200', 18: '1300'}
for r, s in MODEL_SEED.items():
    for j, ch in enumerate(s):
        g = glyph(649 + 6 * j, 649 + 6 * (j + 1), r)
        if g is not None:
            T.setdefault(ch, []).append(g)
STOCK_SEED = {1: '2037', 3: '2250', 4: '3250', 5: '3500', 6: '2291', 8: '3841', 13: '4050', 14: '6250'}
for r, s in STOCK_SEED.items():
    for j, ch in enumerate(s):
        g = glyph(1086 + 6 * j, 1086 + 6 * (j + 1), r)
        if g is not None:
            T.setdefault(ch, []).append(g)
print('T:', sorted(T.keys()))

def cls(g):
    sc = [(max(dice(g, t) for t in ts), ch) for ch, ts in T.items()]
    sc.sort(reverse=True)
    return sc

# 编号列：8 位 "010104xx"，列 x=201..246，起点需探测
# 用 r2 视觉 01010403：逐位试不同起点/step，找 8/8 自洽
print('\n=== 编号列起点/step 搜索（目标 r2=01010403）===')
for start in range(204, 211):
    for step in [5.0, 5.25, 5.5, 6.0]:
        got = ''
        conf = []
        for j in range(8):
            x0 = start + step * j
            g = glyph(int(round(x0)), int(round(x0 + step)), 2)
            sc = cls(g)
            if sc and sc[0][0] > 0.95:
                got += sc[0][1]
                conf.append(round(sc[0][0], 2))
            else:
                got += '?'
                conf.append(round(sc[0][0], 2) if sc else 0)
        if got == '01010403':
            print('  HIT start=%d step=%s got=%s conf=%s' % (start, step, got, conf))

# 用找到的最佳参数 OCR 全 18 行
print('\n=== 编号列逐行 OCR ===')
best = (206, 5.0)
for r in range(1, 19):
    got = ''
    for j in range(8):
        x0 = best[0] + best[1] * j
        g = glyph(int(round(x0)), int(round(x0 + best[1])), r)
        sc = cls(g)
        got += sc[0][1] if sc and sc[0][0] > 0.9 else ('?' if sc else '_')
    print('  r%02d = %s' % (r, got))
