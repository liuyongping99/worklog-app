# -*- coding: utf-8 -*-
"""猪皮纹HC 第三轮：尾数逐格点阵 OCR + 分隔符与品名H互证 + 辅助数量。"""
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

print('=== 分隔符点阵 vs 品名H (同截图互证) ===')
sep = glyph(481, 486, 1)      # 规格 x481-485 (行1 米白060?-0.6)
h_glyph = glyph(278, 289, 1)  # 品名第一个字符 HC 的 H
print('  sep shape', sep.shape if sep is not None else None)
print('  H(name) shape', h_glyph.shape if h_glyph is not None else None)
print('  dice(sep, H) = %.4f' % dice(sep, h_glyph))
# 打印 sep 点阵
if sep is not None:
    for row in sep: print('   ', ''.join('#' if v else '.' for v in row))

print('\n=== 规格小数点前后两位逐格 OCR ===')
# tail_x: 小数点后一位起点; pre_x: 小数点前一位起点
def tail_pre(r):
    if r <= 5 or (31 <= r <= 35): return 505, 493
    if r <= 10: return 487, 475
    if r == 36: return 517, 505
    return 481, 469
for r in range(1, 37):
    tx, px = tail_pre(r)
    tg = glyph(tx, tx+6, r); pg = glyph(px, px+6, r)
    tsc = cls(tg)[0]; psc = cls(pg)[0]
    print('  r%02d pre=%s(%.2f) tail=%s(%.2f)' % (r, psc[1], psc[0], tsc[1], tsc[0]))

print('\n=== 库存数量逐格 + 辅助数量单位 ===')
STOCK = {1:(1034,1036,['1','3']), 2:(1034,1036,['1','4']), 6:(1033,1037,['2','1','5']),
         7:(1033,1037,['5','5']), 8:(1033,1037,['2']), 9:(1034,1037,['7']),
         10:(1033,1037,['3','6','5']), 13:(1033,1037,['6']), 14:(1033,1037,['2','1','5']),
         23:(1033,1037,['3','5']), 28:(1034,1036,['1','9']), 29:(1033,1037,['8']),
         32:(1033,1037,['2','4','5']), 33:(1034,1036,['1','2','5']),
         34:(1034,1036,['1','8','5']), 36:(1034,1037,['7','3'])}
for r in STOCK:
    sub = INK[YS[r-1]+1:YS[r]-1, 1031:1075]; cnt = sub.sum(axis=0)
    xs = [1031+j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
        else: gs.append([x])
    info = []
    for gp in gs:
        g = glyph(gp[0], gp[-1]+1, r); sc = cls(g)
        info.append((sc[0][1], round(sc[0][0], 2)))
    print('  r%02d groups=%s' % (r, info))

print('\n=== 辅助数量整串(用编号模板+码点阵) r1/r6/r36 ===')
# 码模板来自辅助单位 r1 group (938,948)
ma = glyph(938, 949, 1)
for r in (1, 6, 36):
    sub = INK[YS[r-1]+1:YS[r]-1, 1154:1200]; cnt = sub.sum(axis=0)
    xs = [1154+j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
        else: gs.append([x])
    info = []
    for gp in gs:
        g = glyph(gp[0], gp[-1]+1, r)
        info.append((cls(g)[0][1], round(cls(g)[0][0], 2), round(dice(g, ma), 2)))
    print('  r%02d' % r, info)
