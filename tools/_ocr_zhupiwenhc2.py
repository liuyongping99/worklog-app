# -*- coding: utf-8 -*-
"""猪皮纹HC 第二轮点阵：规格后缀小数、#字符、单位码、品名空格、辅助数量、r36红棕色。"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T13-20-09-662Z-6b83b747.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
YS = [35] + [54 + 19 * i for i in range(36)]
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)

def glyph(x0, x1, r):
    sub = INK[YS[r-1]+1:YS[r]-1, x0:x1]; ys, xs = np.where(sub)
    return None if not len(xs) else sub[ys.min():ys.max()+1, xs.min():xs.max()+1]

def rend(ch):
    im = Image.new('L', (30, 24), 0); ImageDraw.Draw(im).text((0, 0), ch, font=FONT, fill=255)
    ar = np.array(im) > 110; ys, xs = np.where(ar)
    return ar[ys.min():ys.max()+1, xs.min():xs.max()+1]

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

# 编号列数字模板
T = {}
for r in range(1, 37):
    s = '0702%02d' % r
    for j, ch in enumerate(s):
        g = glyph(197+6*j, 197+6*j+6, r)
        if g is not None: T.setdefault(ch, []).append(g)
def cls(g):
    return sorted(((max(dice(g, t) for t in ts), ch) for ch, ts in T.items()), reverse=True)

print('=== 规格分隔符 # vs H (r1 x481-486) ===')
g = glyph(481, 486, 1)
print('  glyph shape', g.shape if g is not None else None)
for c in '#Hh井': print('   %s dice=%.4f' % (c, dice(g, rend(c))))

print('\n=== 规格后缀小数 (每格6px, 有汉字行从x487, 无汉字行从x457) ===')
# 有汉字行(r1-5,31-36): -0.x 位于 x487 附近; 用视觉已知行做样本
# 直接对每个候选整串渲染比对更稳: 取后缀区间墨迹, 与 '-0.6' '-0.8' '-1.0' '-1.2' '-1.4' 比对
suffix_cands = ['-0.6', '-0.8', '-1.0', '-1.2', '-1.4']
for r in range(1, 37):
    # 后缀起点: 有汉字行(1-5,6-10,31-36)约 x487/x481..., 无汉字行(11-30)约 x476
    if r <= 5 or r >= 31:
        x0 = 487
    elif r <= 10:
        x0 = 481
    else:
        x0 = 476
    sub = INK[YS[r-1]+1:YS[r]-1, x0:540]
    ys, xs = np.where(sub)
    if not len(xs): continue
    g = sub[ys.min():ys.max()+1, xs.min():xs.max()+1]
    best = max(((dice(g, rend(c)), c) for c in suffix_cands))
    print('  r%02d x%d shape=%s ink=%d best=%s (%.3f)' % (r, x0, g.shape, g.sum(), best[1], best[0]))

print('\n=== 基本单位 码 (x733-828, r1) ===')
g = glyph(742, 835, 1)  # 放宽
for c in '码辆件支个张片': print('   %s dice=%.4f' % (c, dice(g, rend(c))))

print('\n=== 辅助单位 1码 (x929-1030, r1): 先找字符区间 ===')
sub = INK[YS[0]+1:YS[1]-1, 929:1030]; cnt = sub.sum(axis=0)
xs = [929+j for j in range(len(cnt)) if cnt[j] > 0]
gs = []
for x in xs:
    if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
    else: gs.append([x])
print('  aux ink groups', [(g[0], g[-1]) for g in gs])
for gp in gs:
    g = glyph(gp[0], gp[-1]+1, 1)
    print('   group', (gp[0], gp[-1]), 'top', [(round(s,3),c) for s,c in cls(g)[:3]], '码dice=%.3f' % dice(g, rend('码')))

print('\n=== 品名 HC 后空格 (x275-436, r1 字符区间) ===')
sub = INK[YS[0]+1:YS[1]-1, 275:436]; cnt = sub.sum(axis=0)
xs = [275+j for j in range(len(cnt)) if cnt[j] > 0]
gs = []
for x in xs:
    if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
    else: gs.append([x])
print('  name ink groups', [(g[0], g[-1]) for g in gs])

print('\n=== r36 红棕色三字 (x439-475 每12px) ===')
for x0 in (439, 451, 463):
    g = glyph(x0, x0+12, 36)
    sc = sorted(((round(dice(g, rend(c)), 4), c) for c in '红棕标色综猪'), reverse=True)
    print('  x%d top=%s' % (x0, sc[:5]))

print('\n=== 辅助数量 r1/r6 (x1154-1253) ===')
for r in (1, 6, 36):
    sub = INK[YS[r-1]+1:YS[r]-1, 1154:1253]; cnt = sub.sum(axis=0)
    xs = [1154+j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
        else: gs.append([x])
    print('  r%02d groups' % r, [(g[0], g[-1]) for g in gs][:12])
