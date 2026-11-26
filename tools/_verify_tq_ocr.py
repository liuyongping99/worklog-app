# -*- coding: utf-8 -*-
"""TQ：编号逐格 dice 定死 + 规格数字点阵核对。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-25T03-22-32-747Z-94a9eafe.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_tq'
im = Image.open(SRC).convert('RGB')
px = im.load()
RB = [32, 51, 70, 89, 108, 127]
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

# ---- 编号列：0714 + 末两位，逐格比对 ----
CODE_X = (209, 281)
EXPECT = dict((i, '%02d' % i) for i in range(1, 6))
allb = {}
for i in range(1, 6):
    allb[i] = [bits(i, s) for s in segs(i, *CODE_X)]
    print('row %d code segs=%d %s' % (i, len(allb[i]), segs(i, *CODE_X)))

tmpl = {}
for i, tail in EXPECT.items():
    b = allb[i]
    if len(b) < 2:
        continue
    for j, ch in enumerate(tail):
        tmpl.setdefault(ch, []).append(b[-2 + j])
print('TEMPLATE digits =', sorted(tmpl), '| samples =', {k: len(v) for k, v in sorted(tmpl.items())})

bad = []
for i in range(1, 6):
    b = allb[i]
    if len(b) < 2:
        bad.append((i, 'SEG', len(b)))
        continue
    tail, ds = '', []
    for j in (-2, -1):
        best = max(((dice(b[j], t), d) for d, ts in tmpl.items() for t in ts))
        tail += best[1]
        ds.append(best[0])
    if tail != EXPECT[i] or min(ds) < 0.9999:
        bad.append((i, tail, EXPECT[i], min(ds)))
    print('row %d = 0714%s [%s]' % (i, tail, '/'.join('%.4f' % d for d in ds)))
print('CODE BAD =', bad)

# ---- 规格列：分段核对数字 ----
SPEC_X = (448, 598)
print('--- spec segments ---')
for i in range(1, 6):
    ss = segs(i, *SPEC_X)
    bs = [bits(i, s) for s in ss]
    labels = []
    for s, b in zip(ss, bs):
        best = max(((dice(b, t), d) for d, ts in tmpl.items() for t in ts))
        w = s[1] - s[0]
        labels.append((s, w, best[1] if best[0] > 0.6 else '?', '%.3f' % best[0]))
    print('row %d spec segs:' % i, labels)

print('CROPS ->', OUT)
