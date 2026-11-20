# -*- coding: utf-8 -*-
"""猪皮纹HC 点阵 OCR：编号列模板定死规格码，simsun 定死颜色汉字，数量小数定死。"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T13-20-09-662Z-6b83b747.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
YS = [35] + [54 + 19 * i for i in range(36)]  # 36 数据行: row r -> YS[r-1]..YS[r]

def glyph(x0, x1, r):
    sub = INK[YS[r-1]+1:YS[r]-1, x0:x1]
    ys, xs = np.where(sub)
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

# ---- 编号列 0-9 模板 (编号 070201..070236, 起点 x=197, 步长 6) ----
T = {}
for r in range(1, 37):
    s = '0702%02d' % r
    for j, ch in enumerate(s):
        g = glyph(197+6*j, 197+6*j+6, r)
        if g is not None: T.setdefault(ch, []).append(g)
print('T keys:', sorted(T.keys()), 'counts:', {k: len(v) for k, v in T.items()})

def cls(g):
    sc = [(max(dice(g, t) for t in ts), ch) for ch, ts in T.items()]
    sc.sort(reverse=True)
    return sc

# ---- 校验编号列自洽 ----
print('\n=== 编号列 OCR 自洽校验 (期望 070201..070236) ===')
bad = 0
for r in range(1, 37):
    pred = ''.join(cls(glyph(197+6*j, 197+6*j+6, r))[0][1] for j in range(6))
    exp = '0702%02d' % r
    if pred != exp:
        bad += 1
        print('  MISMATCH r%02d pred=%s exp=%s' % (r, pred, exp))
print('编号自洽:', 36-bad, '/36')

# ---- 规格列三位码 (无汉字行 r11..r30, 数字起点 x=439) ----
print('\n=== 规格三位码逐位 (无汉字行 r11-30, x=439/445/451) ===')
for r in range(11, 31):
    ds = []
    for x in (439, 445, 451):
        g = glyph(x, x+6, r); sc = cls(g)
        ds.append((sc[0][1], round(sc[0][0], 3)))
    print('  r%02d' % r, ds)

# ---- 规格首两位有汉字行 r1-10, r31-36: 先看是否有汉字(墨迹连通宽度) ----
print('\n=== 规格行墨迹 x 区间 (r1-10,31-36) ===')
for r in list(range(1, 11)) + list(range(31, 37)):
    sub = INK[YS[r-1]+1:YS[r]-1, 437:592]
    cnt = sub.sum(axis=0); xs = [437+j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
        else: gs.append([x])
    print('  r%02d' % r, [(g[0], g[-1]) for g in gs][:12])

# ---- 颜色汉字 simsun 比对: 取规格行前两个 12px 汉字位 ----
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)
def rend(ch):
    im = Image.new('L', (30, 24), 0); ImageDraw.Draw(im).text((0, 0), ch, font=FONT, fill=255)
    ar = np.array(im) > 110; ys, xs = np.where(ar)
    return ar[ys.min():ys.max()+1, xs.min():xs.max()+1]
# 汉字行: r1-5 米白, r6-10 黑色, r31-35 杏色, r36 红棕色(3字)
print('\n=== 颜色汉字比对 (汉字位 x439..451 / x452..463 / x464..476) ===')
for r, cands in [(1, '米白本白黑白'), (6, '黑米色'), (31, '杏色本白白色'), (36, '红棕色红标色红棕')]:
    for pos, (x0, x1) in enumerate([(439, 451), (452, 464), (465, 477)]):
        g = glyph(x0, x1, r)
        if g is None: continue
        sc = sorted(((round(dice(g, rend(c)), 3), c) for c in set(cands)), reverse=True)
        print('  r%02d pos%d ink=%s top=%s' % (r, pos, g.sum(), sc[:4]))

# ---- 数量列: 库存 x1031..1152, 用编号模板判数字, 点号单独判 ----
print('\n=== 库存数量点阵 (含小数) ===')
STOCK_ROWS = [1, 2, 6, 7, 8, 9, 10, 13, 14, 23, 28, 29, 32, 33, 34, 36]
for r in STOCK_ROWS:
    sub = INK[YS[r-1]+1:YS[r]-1, 1031:1152]
    cnt = sub.sum(axis=0); xs = [1031+j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x-gs[-1][-1] <= 1: gs[-1].append(x)
        else: gs.append([x])
    # 每个字符组用编号模板分类(点号会低置信)
    info = []
    for gp in gs:
        g = glyph(gp[0], gp[-1]+1, r)
        sc = cls(g)
        info.append(((gp[0], gp[-1]), sc[0][1], round(sc[0][0], 2)))
    print('  r%02d' % r, info)
