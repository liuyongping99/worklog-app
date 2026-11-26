# -*- coding: utf-8 -*-
"""卷装海绵330：编号逐格 dice + 辅助单位82定死 + 型号mm/括号空格核对。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T11-27-08-153Z-eaaf0c8c.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_330'
im = Image.open(SRC).convert('RGB')
px = im.load()
RB = [29, 49, 68, 87, 106, 125, 144, 163, 182, 201, 220, 239]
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

# ---- 编号列：前缀 050203 + 末两位逐格比对 ----
CODE_X = (296, 374)
EXPECT = {
    1: '03', 2: '01', 3: '02', 4: '04', 5: '05', 6: '06',
    7: '11', 8: '07', 9: '08', 10: '09', 11: '10',
}
allb = {}
for i in range(1, 12):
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
prefix_ref = allb[1][0:6]
for i in range(1, 12):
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
    if tail != EXPECT[i] or min(ds) < 0.9999 or pre < 0.9999:
        bad.append((i, tail, EXPECT[i], min(ds), pre))
    print('row %2d = 050203%s [%s] prefix_dice=%.4f' %
          (i, tail, '/'.join('%.4f' % d for d in ds), pre))
print('BAD =', bad)

# ---- 辅助单位：行3/4 是 1支=82码 还是 1支=92码 / 1支=62码 ----
# 用末两位数字模板比对行3/4辅助单位里的两个数字段
AUX_X = (1031, 1129)
for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11):
    ss = segs(i, *AUX_X)
    bs = [bits(i, s) for s in ss]
    print('row %2d aux segments=%d %s' % (i, len(bs), [ (s[0],s[1]) for s in ss ]))
    if i in (3, 4):
        # 1支=82码 段序列：1 / 支 / = / 8 / 2 / 码  (等号可能与相邻粘连)
        for j, bb in enumerate(bs):
            best = max(((dice(bb, t), d) for d, ts in tmpl.items() for t in ts))
            if best[0] > 0.5:
                print('   seg[%d] digit=%s dice=%.4f' % (j, best[1], best[0]))

# ---- 型号 mm 核对：行3 型号 4.7mm*94y，逐段列出并比对连续两个 m ----
MODEL_X = (695, 832)
for i in (3, 4, 5, 8, 9, 10, 11):
    ss = segs(i, *MODEL_X)
    bs = [bits(i, s) for s in ss]
    print('row %2d model segments=%d %s' % (i, len(bs), [(s[0],s[1]) for s in ss]))

# ---- 规格括号：行7-11「3mm高弹（黑色）」中「弹」与括号间是否有空格 ----
SPEC_X = (538, 692)
for i in (7, 8, 9, 10, 11):
    ss = segs(i, *SPEC_X)
    print('row %2d spec segments=%d %s' % (i, len(ss), [(s[0],s[1]) for s in ss]))

# 关键特写
for i in (3, 4):
    y0, y1 = ROW_Y(i)
    c = im.crop((1029, y0, 1130, y1))
    c.resize((c.width*14, c.height*14), Image.LANCZOS).save(os.path.join(OUT, 'aux82_row%02d_14x.png' % i))
for i in (3, 4):
    y0, y1 = ROW_Y(i)
    c = im.crop((693, y0, 833, y1))
    c.resize((c.width*12, c.height*12), Image.LANCZOS).save(os.path.join(OUT, 'model_row%02d_12x.png' % i))
for i in (7, 11):
    y0, y1 = ROW_Y(i)
    c = im.crop((536, y0, 693, y1))
    c.resize((c.width*12, c.height*12), Image.LANCZOS).save(os.path.join(OUT, 'spec_black_row%02d_12x.png' % i))
print('CROPS ->', OUT)
