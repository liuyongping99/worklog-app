# -*- coding: utf-8 -*-
"""PVC胶片 规格/型号列点阵 OCR：以编号列数字模板 + 同段字符互证定死规格数字。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T13-02-16-548Z-97bb434d.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
Y = [15] + [34 + 19 * i for i in range(28)]

def bands(x0, x1, row, gap=1):
    sub = INK[Y[row] + 1:Y[row + 1] - 1, x0:x1]
    cnt = sub.sum(axis=0)
    xs = [x0 + j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x - gs[-1][-1] <= gap:
            gs[-1].append(x)
        else:
            gs.append([x])
    return [(g[0], g[-1]) for g in gs]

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

# 编号列模板 0-9（用已知行区间 x=205+6j）
T = {}
seed = {2: '060302', 4: '060304', 5: '060305', 7: '060307', 8: '060308', 9: '060309', 10: '060310', 15: '060326'}
for r, s in seed.items():
    for j, ch in enumerate(s):
        T.setdefault(ch, []).append(glyph(205 + 6 * j, 205 + 6 * j + 6, r))

def classify(g):
    sc = sorted(((max(dice(g, t) for t in ts), ch) for ch, ts in T.items()), reverse=True)
    return sc[0] if sc else (0, '?')

print('=== 规格列数字点阵 OCR (x447..464) ===')
# 规格数字固定 3 字符: 第1位 x447..452, 点 x453..457, 第2位 x458..464
for r in range(1, 28):
    c1 = classify(glyph(447, 452, r))
    c2 = classify(glyph(458, 464, r))
    # 判断有无后缀汉字
    tail = bands(464, 601, r)
    suffix = '汉字' if tail else '无'
    print('  row%02d = %s.%s  conf(%.2f,%.2f) tail=%s %s' % (
        r, c1[1], c2[1], c1[0], c2[0], suffix, [(b[0], b[1]) for b in tail][:6]))

print('=== 型号列点阵 OCR (x601..741) ===')
for r in range(1, 28):
    bs = bands(602, 741, r)
    print('  row%02d bands:' % r, bs)
