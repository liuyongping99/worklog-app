# -*- coding: utf-8 -*-
"""特规海绵：编号逐格 dice 定死 + 行29/30 辅助单位 188/180 定死 + 关键特写。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T08-24-52-496Z-28904312.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_tegui'
im = Image.open(SRC).convert('RGB')
px = im.load()
ROW_Y = lambda i: (38 + 19 * (i - 1), 38 + 19 * i)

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

# ---- 编号列：前缀 + 末两位逐格比对 ---------------------------------------
CODE_X = (303, 385)
EXPECT = {
    1: '01', 2: '02', 3: '03', 4: '04', 5: '05', 6: '06',
    7: '07', 8: '08', 9: '09', 10: '27', 11: '28', 12: '10',
    13: '11', 14: '12', 15: '13', 16: '14', 17: '15', 18: '16',
    19: '17', 20: '18', 21: '19', 22: '20', 23: '21', 24: '22',
    25: '23', 26: '24', 27: '25', 28: '26', 29: '29', 30: '32',
    31: '30', 32: '35', 33: '33', 34: '31', 35: '34', 36: '36',
}
allb = {}
for i in range(1, 37):
    allb[i] = [bits(i, s) for s in segs(i, *CODE_X)]
    if len(allb[i]) != 8:
        print('ROW %2d SEGMENTS = %d (expected 8)' % (i, len(allb[i])))

# 模板：从末两位已知行提取 0-9 点阵
tmpl = {}
for i, tail in EXPECT.items():
    if len(allb[i]) != 8:
        continue
    for j, ch in enumerate(tail):
        tmpl.setdefault(ch, []).append(allb[i][6 + j])
print('TEMPLATE digits =', sorted(tmpl), '| samples =',
      {k: len(v) for k, v in sorted(tmpl.items())})

bad = []
prefix_ref = allb[1][0:6]
for i in range(1, 37):
    b = allb[i]
    if len(b) != 8:
        bad.append((i, 'SEG', len(b)))
        continue
    pre = min(dice(b[j], prefix_ref[j]) for j in range(6))
    tail, ds = '', []
    for j in (6, 7):
        best = max(((dice(b[j], t), d) for d, ts in tmpl.items() for t in ts))
        tail += best[1]
        ds.append(best[0])
    if tail != EXPECT[i] or min(ds) != 1.0 or pre != 1.0:
        bad.append((i, tail, EXPECT[i], min(ds), pre))
    print('row %2d = 050205%s [%s] prefix_dice=%.4f' %
          (i, tail, '/'.join('%.4f' % d for d in ds), pre))
print('BAD =', bad)

# ---- 行29/30 辅助单位：第2、3位是否同一个字（188 vs 180）-----------------
for i in (29, 30):
    y0, y1 = ROW_Y(i)
    c = im.crop((1039, y0, 1140, y1))
    c.resize((c.width * 14, c.height * 14), Image.LANCZOS).save(
        os.path.join(OUT, 'aux_row%02d_14x.png' % i))
    ss = segs(i, 1039, 1140)
    bs = [bits(i, s) for s in ss]
    print('row %d aux segments =' % i, ss, 'count', len(bs))
    # 找出连续 3 个数字段（1支=NNN码）：通常段序列中包含 1, 支, =, N, N, N, 码
    for p in range(len(bs) - 2):
        d12 = dice(bs[p], bs[p + 1])
        d23 = dice(bs[p + 1], bs[p + 2])
        if d12 > 0.5 or d23 > 0.5:
            print('   pos %d..%d dice12=%.4f dice23=%.4f' % (p, p + 2, d12, d23))

# 全名空格核对特写
for i in (1, 2, 29, 30, 31, 34):
    y0, y1 = ROW_Y(i)
    c = im.crop((385, y0, 546, y1))
    c.resize((c.width * 10, c.height * 10), Image.LANCZOS).save(
        os.path.join(OUT, 'name_row%02d_10x.png' % i))
print('CROPS ->', OUT)
