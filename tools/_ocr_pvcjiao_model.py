# -*- coding: utf-8 -*-
"""PVC胶片 型号列点阵 OCR：数字用编号列模板；后缀汉字用同截图互证。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T13-02-16-548Z-97bb434d.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
Y = [15] + [34 + 19 * i for i in range(28)]

def glyph(x0, x1, row):
    sub = INK[Y[row] + 1:Y[row + 1] - 1, x0:x1]
    ys, xs = np.where(sub)
    if not len(xs):
        return None
    return sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]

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

T = {}
seed = {2: '060302', 4: '060304', 5: '060305', 7: '060307', 8: '060308', 9: '060309', 10: '060310', 15: '060326'}
for r, s in seed.items():
    for j, ch in enumerate(s):
        T.setdefault(ch, []).append(glyph(205 + 6 * j, 205 + 6 * j + 6, r))

def classify(g):
    sc = sorted(((max(dice(g, t) for t in ts), ch) for ch, ts in T.items()), reverse=True)
    return sc[0]

# 型号列数字起点 x604..608, 点 x611, 第二位 x616..620
print('=== 型号列前段数字 OCR ===')
for r in range(1, 28):
    c1 = classify(glyph(604, 609, r))
    c2 = classify(glyph(615, 621, r))
    print('  row%02d = %s.%s conf(%.2f,%.2f)' % (r, c1[1], c2[1], c1[0], c2[0]))

# 后缀汉字：A级 (x622..638), 透明 (x622..644)
# 从规格列取模板：row11 的 A级, row16 的 透明
TA = glyph(465, 482, 11)   # A级
TT1 = glyph(465, 476, 16)  # 透
TT2 = glyph(477, 488, 16)  # 明
print('=== 型号列后缀汉字互证 ===')
for r in range(11, 28):
    # 型号后缀起点 x622；A级两格 x622..630,x630..639; 透明 x622..633,x634..645
    g1 = glyph(622, 631, r)
    g2 = glyph(631, 640, r)
    dA = max(dice(g1, TA), dice(g2, TA))
    t1 = glyph(622, 634, r)
    t2 = glyph(634, 646, r)
    dT = max(dice(t1, TT1), dice(t2, TT1))
    print('  row%02d A级dice=%.2f 透dice=%.2f' % (r, dA, dT))
