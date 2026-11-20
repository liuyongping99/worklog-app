# -*- coding: utf-8 -*-
"""A级大度灰板点阵 OCR：从型号列纯数字建 0-9 模板，逐格定死编号/库存争议位。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T05-39-55-581Z-247d39a3.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 2] < 200) & (a[:, :, 0] < 120) & (a[:, :, 1] < 140)
Y = [34 + 19 * i for i in range(19)]  # row r -> Y[r-1]..Y[r]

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

def show(tag, m):
    print(tag, 'shape', m.shape if m is not None else None, 'ink', int(m.sum()) if m is not None else 0)
    if m is not None:
        for row in m:
            print('    ' + ''.join('#' if v else '.' for v in row))

# 型号列纯数字行，step=6, 起点 x=649: 300/450/500/550/600/700/750 (r1-7), 900(r14),1000(r15),1050(r16),1200(r17),1300(r18)
# 括号行 r9-13 前 3 位也是 800
MODEL_SEED = {1: '300', 2: '450', 3: '500', 4: '550', 5: '600', 6: '700', 7: '750',
              9: '800', 10: '800', 11: '800', 12: '800', 13: '800',
              14: '900', 15: '1000', 16: '1050', 17: '1200', 18: '1300'}
T = {}
for r, s in MODEL_SEED.items():
    for j, ch in enumerate(s):
        g = glyph(649 + 6 * j, 649 + 6 * (j + 1), r)
        if g is not None:
            T.setdefault(ch, []).append(g)
print('T keys:', sorted(T.keys()), 'counts:', {k: len(v) for k, v in T.items()})

def cls(g):
    sc = [(max(dice(g, t) for t in ts), ch) for ch, ts in T.items()]
    sc.sort(reverse=True)
    return sc

# 校验型号自洽
print('\n=== 型号列自洽 ===')
bad = 0
for r, s in MODEL_SEED.items():
    got = ''.join(cls(glyph(649 + 6 * j, 649 + 6 * (j + 1), r))[0][1] for j in range(len(s)))
    if got != s:
        bad += 1
        print('  FAIL r%02d got=%s exp=%s' % (r, got, s))
print('型号自洽:', len(MODEL_SEED) - bad, '/', len(MODEL_SEED))

# 编号列：8位 010104xx，起点 x=206, step=6 → 206,212,218,224,230,236,242,248（但列宽到246? 实际表格列 201..246）
# 先看 r1 视觉是 01010402。用 step=5.0 试：206,211,216,221,226,231,236,241
print('\n=== 编号列 step 探测 ===')
for step in [5, 5.5, 6]:
    row = []
    for r in [1, 2, 11]:
        s = ''
        for j in range(8):
            x0 = 206 + step * j
            g = glyph(int(x0), int(x0 + step), r)
            sc = cls(g)
            s += sc[0][1] if sc and sc[0][0] > 0.8 else '?'
        row.append('r%d=%s' % (r, s))
    print(' step', step, row)

# 库存列 4 位数字 step=6, 起点 x=1086: 1086,1092,1098,1104
print('\n=== 库存数字逐格 (start=1086 step=6) ===')
STOCK_EXPECT = {1: '2037', 3: '2250', 4: '3250', 5: '3500', 6: '2291', 8: '3841', 13: '4050', 14: '6250'}
for r, exp in STOCK_EXPECT.items():
    got = ''
    detail = []
    for j in range(4):
        g = glyph(1086 + 6 * j, 1086 + 6 * (j + 1), r)
        sc = cls(g)
        got += sc[0][1] if sc else '?'
        detail.append((sc[0][1], round(sc[0][0], 3)) if sc else None)
    print('  r%02d got=%s exp=%s %s detail=%s' % (r, got, exp, 'OK' if got == exp else '**FAIL**', detail))

# 争议位点阵打印
print('\n=== 争议位矩阵 ===')
for tag, r, j in [('STOCK_r5_d2 (500 vs 850)', 5, 1), ('STOCK_r8_d2 (841 vs 641)', 8, 1),
                  ('STOCK_r1_d1 (037)', 1, 1)]:
    show(tag, glyph(1086 + 6 * j, 1086 + 6 * (j + 1), r))
