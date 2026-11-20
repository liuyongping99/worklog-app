# -*- coding: utf-8 -*-
"""A级大度灰板：直接打印各数字位 6x12 点阵矩阵，人工定死争议位。"""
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

def show(tag, m):
    print(tag, 'shape', m.shape if m is not None else None, 'ink', int(m.sum()) if m is not None else 0)
    if m is not None:
        for row in m:
            print('    ' + ''.join('#' if v else '.' for v in row))

# 库存列 4 位：视觉读数 r1=2037 r3=2250 r4=3250 r5=3500 r6=2291 r8=3841 r13=4050 r14=6250
# 逐位打印 x=1086+6j (j=0..3)
print('=== 库存列逐位点阵 (x=1086+6j) ===')
for r in [1, 3, 4, 5, 6, 8, 13, 14]:
    print('--- ROW %d ---' % r)
    for j in range(4):
        g = glyph(1086 + 6 * j, 1086 + 6 * (j + 1), r)
        show('  d%d' % j, g)
