# -*- coding: utf-8 -*-
"""卷装324：编号逐格 dice + 辅助单位数字定死 + 关键特写。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T11-50-19-072Z-b2315553.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_324'
im = Image.open(SRC).convert('RGB')
px = im.load()
RB = [36, 55, 74, 93, 112, 131, 150, 169, 188, 207, 226, 245, 264, 283]
ROW_Y = lambda i: (RB[i-1], RB[i])

def ink(x, y):
    r, g, b = px[x, y]
    return (r + g + b) < 420

def segs(i, x0, x1):
    y0, y1 = ROW_Y(i)
    cols = [sum(1 for y in range(y0 + 2, y1 - 2) if ink(x, y)) for x in range(x0, x1)]
    out, s = [], None
    for k, v in enumerate(cols):
        if v > 0 and s is None:
            s = k
        elif v == 0 and s is not None:
            out.append((x0 + s, x0 + k))
            s = None
    if s is not None:
        out.append((x0 + s, x1))
    return out

def bits(i, box):
    y0, y1 = ROW_Y(i)
    a, b = box
    return frozenset((x - a, y - (y0 + 2)) for y in range(y0 + 2, y1 - 2)
                     for x in range(a, b) if ink(x, y))

def dice(a, b):
    if not a and not b:
        return 1.0
    return 2.0 * len(a & b) / (len(a) + len(b))

# ---- 编号列：前缀 050204 + 末两位逐格比对 ----
CODE_X = (291, 369)
EXPECT = dict((i, '%02d' % i) for i in range(1, 14))
allb = {}
for i in range(1, 14):
    allb[i] = [bits(i, s) for s in segs(i, *CODE_X)]
    if len(allb[i]) != 8:
        print('ROW %2d SEGMENTS = %d (expected 8)' % (i, len(allb[i])))

tmpl = {}
for i, tail in EXPECT.items():
    if len(allb[i]) != 8:
        continue
    for j, ch in enumerate(tail):
        tmpl.setdefault(ch, []).append(allb[i][6 + j])
print('TEMPLATE digits =', sorted(tmpl), '| samples =',
      {k: len(v) for k, v in sorted(tmpl.items())})

bad = []
for i in range(1, 14):
    b = allb[i]
    if len(b) != 8:
        bad.append((i, 'SEG', len(b)))
        continue
    tail, ds = '', []
    for j in (6, 7):
        best = max(((dice(b[j], t), d) for d, ts in tmpl.items() for t in ts))
        tail += best[1]
        ds.append(best[0])
    if tail != EXPECT[i] or min(ds) < 0.9999:
        bad.append((i, tail, EXPECT[i], min(ds)))
    print('row %2d = 050204%s [%s]' % (i, tail, '/'.join('%.4f' % d for d in ds)))
print('BAD =', bad)

# ---- 辅助单位：逐行分段，取等号后数字与同图编号点阵比对 ----
# 辅助单位列 x=1024..1125；前缀 "1支=" 后是码数
print('--- aux unit segments ---')
AUX_X = (1025, 1124)
for i in range(1, 14):
    ss = segs(i, *AUX_X)
    print('row %2d segs=%d %s' % (i, len(ss), ss))
    # 找 '=' 后的第一个数字段（排除 1/支/=）
    bs = [bits(i, s) for s in ss]
    after_eq = []
    for j in range(len(bs)):
        # 数字段用编号模板最高分 >0.6 判为数字，且位置在等号之后
        best = max(((dice(bs[j], t), d) for d, ts in tmpl.items() for t in ts))
        if best[0] > 0.6:
            after_eq.append((j, ss[j], best[1], best[0]))
    print('   digit segs:', [(j, x, d, '%.4f' % s) for j, x, d, s in after_eq])

# 行9 辅助单位首数字 vs 行7 (1支=47码) 的首数字，直接 dice
b7 = bits(7, segs(7, *AUX_X)[-3]) if len(segs(7, *AUX_X)) >= 3 else None
b9 = bits(9, segs(9, *AUX_X)[-3]) if len(segs(9, *AUX_X)) >= 3 else None
if b7 and b9:
    print('row7 vs row9 first-digit segments dice = %.4f' % dice(b7, b9))

# 关键特写
for i in (1, 2, 4, 6, 7, 8, 9, 10, 11, 12, 13):
    y0, y1 = ROW_Y(i)
    c = im.crop((1024, y0, 1125, y1))
    c.resize((c.width*14, c.height*14), Image.LANCZOS).save(os.path.join(OUT, 'auxunit_row%02d_14x.png' % i))
    c = im.crop((1248, y0, 1349, y1))
    c.resize((c.width*14, c.height*14), Image.LANCZOS).save(os.path.join(OUT, 'auxqty_row%02d_14x.png' % i))
print('CROPS ->', OUT)
