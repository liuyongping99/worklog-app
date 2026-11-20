# -*- coding: utf-8 -*-
"""A级大度灰板点阵 OCR：建 0-9 数字模板，逐格定死编号/库存/型号争议位。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T05-39-55-581Z-247d39a3.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 2] < 200) & (a[:, :, 0] < 120) & (a[:, :, 1] < 140)
Y = [34] + [34 + 19 * i for i in range(18)]  # row r -> Y[r-1]..Y[r]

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

def groups(x0, x1, r, gap=0):
    sub = INK[Y[r - 1] + 1:Y[r] - 1, x0:x1]
    cnt = sub.sum(axis=0)
    xs = [x0 + j for j in range(len(cnt)) if cnt[j] > 0]
    gs = []
    for x in xs:
        if gs and x - gs[-1][-1] <= gap:
            gs[-1].append(x)
        else:
            gs.append([x])
    return [(g[0], g[-1]) for g in gs]

def show(tag, m):
    print(tag, 'shape', m.shape if m is not None else None, 'ink', int(m.sum()) if m is not None else 0)
    if m is not None:
        for row in m:
            print('    ' + ''.join('#' if v else '.' for v in row))

# ---- 建 0-9 模板：从多个已知串采集，逐位 bbox 分类 ----
# 编号列 8 位 "010104xx"：前 6 位 0/1/4 已知，后两位含 2,3,5,6,7,8,9,0,1,4
# 库存列已知值来自视觉（待验证）：2037,2250,3250,3500,2291,3841,4050,6250
# 型号列已知：300/450/500/550/600/700/750/800/900/1000/1050/1200/1300 与括号串
T = {}
def add_seed(s, x0, x1, r, step):
    for j, ch in enumerate(s):
        if not ch.isdigit():
            continue
        g = glyph(x0 + step * j, x0 + step * (j + 1), r)
        if g is not None:
            T.setdefault(ch, []).append(g)

# 编号列起点 x=206? 视觉放大编号从 x≈206 开始，8位占 ≈40px → step≈5
# 先用逐组 bbox 而非固定 step 建模板更稳：从编号列已知串按连通组切
for r in range(1, 19):
    gs = groups(204, 246, r, gap=1)
    # 已知编号串（视觉读数，含乱序）
    pass

# 改用固定 step 探测：打印 r1,r2 的连通组以定 step
print('=== probe code groups (gap=1) ===')
for r in [1, 2, 3, 10, 11, 12, 13, 18]:
    print(' r%02d' % r, groups(204, 246, r, gap=1))

print('=== probe stock groups (gap=0) ===')
for r in [1, 3, 4, 5, 6, 8, 13, 14]:
    print(' r%02d' % r, groups(1084, 1112, r, gap=0))

print('=== probe model groups (gap=0) ===')
for r in [1, 2, 9, 10, 11, 12, 13]:
    print(' r%02d' % r, groups(647, 645 + 140, r, gap=0)[:20])
