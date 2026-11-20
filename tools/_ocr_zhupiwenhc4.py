# -*- coding: utf-8 -*-
"""猪皮纹HC 第四轮：有汉字行三位码、行6-10分隔符、品名字符结构。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T13-20-09-662Z-6b83b747.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
YS = [35] + [54 + 19 * i for i in range(36)]

def glyph(x0, x1, r):
    sub = INK[YS[r-1]+1:YS[r]-1, x0:x1]; ys, xs = np.where(sub)
    return None if not len(xs) else sub[ys.min():ys.max()+1, xs.min():xs.max()+1]

def dice(A, B):
    if A is None or B is None: return 0.0
    if A.shape == B.shape: return 2*(A&B).sum()/(A.sum()+B.sum())
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]: A, B = B, A
    h, w = A.shape; H, W = B.shape; best = 0.0
    for dy in range(H-h+1):
        for dx in range(W-w+1):
            s = B[dy:dy+h, dx:dx+w]
            best = max(best, 2*(A&s).sum()/(A.sum()+s.sum()))
    return best

T = {}
for r in range(1, 37):
    s = '0702%02d' % r
    for j, ch in enumerate(s):
        g = glyph(197+6*j, 197+6*j+6, r)
        if g is not None: T.setdefault(ch, []).append(g)
def cls(g):
    return sorted(((max(dice(g, t) for t in ts), ch) for ch, ts in T.items()), reverse=True)

print('=== 有汉字行三位码 (米白r1-5 x463/469/475; 杏色r31-35 x463/470/475; 红棕r36 x475/481/487) ===')
for r, xs in [(1,(463,469,475)),(6,(463,0,0)),(31,(463,470,475)),(36,(475,481,487))]:
    out = []
    for x in xs:
        if x == 0: continue
        g = glyph(x, x+6, r)
        out.append((x, cls(g)[0][1], round(cls(g)[0][0], 3)))
    print('  r%02d' % r, out)

print('\n=== 行6-10 分隔符 x463 点阵 ===')
for r in range(6, 11):
    g = glyph(463, 468, r)
    print('  r%02d shape=%s ink=%d' % (r, g.shape if g is not None else None, g.sum() if g is not None else 0))
    if g is not None and r == 6:
        for row in g: print('   ', ''.join('#' if v else '.' for v in row))

print('\n=== 品名字符结构：逐 x 墨迹数 (行1 x275-380) ===')
sub = INK[YS[0]+1:YS[1]-1, 275:380]
cnt = sub.sum(axis=0)
line1 = ''.join(str(min(9, int(c))) for c in cnt)
print('   x:', ''.join(str((275+i)//10%10) for i in range(105)))
print('   x:', ''.join(str((275+i)%10) for i in range(105)))
print('   c:', line1)
print('\n=== 品名 ink groups 全范围 (行1/24/28, x275-436) ===')
for r in (1, 2, 24, 28):
    sub = INK[YS[r-1]+1:YS[r]-1, 275:436]; cnt = sub.sum(axis=0)
    xs = [275+j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
        else: gs.append([x])
    print('  r%02d' % r, [(g[0], g[-1]) for g in gs])

print('\n=== 基本条码列确认全空 (x828-929) ===')
for r in range(1, 37):
    n = INK[YS[r-1]+1:YS[r]-1, 829:928].sum()
    if n: print('  r%02d ink=%d' % (r, n))
print('  (以上应为空)')
