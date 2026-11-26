# -*- coding: utf-8 -*-
"""卷装海绵329(加密)：编号逐格 dice 模板定死 + 疑难汉字候选比对 + 整行对齐裁图。"""
import os
from PIL import Image, ImageDraw, ImageFont

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T06-35-24-257Z-df53fc7f.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_haimian329'
im = Image.open(SRC).convert('RGB')
px = im.load()

# 数据行 i: y = 38 + 19*(i-1) .. 38 + 19*i
ROW_Y = lambda i: (38 + 19 * (i - 1), 38 + 19 * i)

def ink(x, y):
    r, g, b = px[x, y]
    return (r + g + b) < 420  # 深蓝字 + 深色网格，浅蓝底/白底排除

def char_boxes(i, x0=222, x1=302):
    y0, y1 = ROW_Y(i)
    cols = []
    for x in range(x0, x1):
        cols.append(sum(1 for y in range(y0 + 2, y1 - 2) if ink(x, y)))
    segs, s = [], None
    for k, v in enumerate(cols):
        if v > 0 and s is None:
            s = k
        elif v == 0 and s is not None:
            segs.append((x0 + s, x0 + k))
            s = None
    if s is not None:
        segs.append((x0 + s, x1))
    return segs

def bitmap(i, box):
    y0, y1 = ROW_Y(i)
    a, b = box
    return frozenset((x - a, y - (y0 + 2))
                     for y in range(y0 + 2, y1 - 2)
                     for x in range(a, b) if ink(x, y))

def dice(a, b):
    if not a and not b:
        return 1.0
    return 2.0 * len(a & b) / (len(a) + len(b))

# ---- 1. 编号列：切字符 + 聚类 ---------------------------------------------
print('=== CODE COLUMN: per-row char segments ===')
allbits = {}
for i in range(1, 22):
    segs = char_boxes(i)
    allbits[i] = [bitmap(i, s) for s in segs]
    print('row %2d: %d segs %s' % (i, len(segs), segs))

# 用行 1-12 目视已确认的编号建立 0-9 模板（取末两位的字符）
KNOWN = {1: '01', 2: '02', 3: '03', 4: '04', 5: '05', 6: '06',
         7: '07', 8: '08', 9: '09', 10: '10', 11: '11', 12: '12'}
tmpl = {}
for i, tail in KNOWN.items():
    bits = allbits[i]
    if len(bits) < 8:
        print('WARN row', i, 'segments', len(bits))
        continue
    for j, ch in enumerate(tail):
        tmpl.setdefault(ch, []).append(bits[6 + j])
print('TEMPLATE digits available =', sorted(tmpl))

print('=== TAIL-2 IDENTIFICATION (dice against same-image templates) ===')
for i in range(1, 22):
    bits = allbits[i]
    if len(bits) < 8:
        print('row %2d: CANNOT SPLIT (%d segs) -> manual' % (i, len(bits)))
        continue
    res = []
    for j in (6, 7):
        scores = sorted(((max(dice(bits[j], t) for t in ts), d)
                         for d, ts in tmpl.items()), reverse=True)
        res.append('%s:%.4f' % (scores[0][1], scores[0][0]))
        if scores[0][0] != 1.0:
            print('   row %2d pos%d NOT EXACT: %s' % (i, j, scores[:3]))
    print('row %2d tail = %s%s   [%s]' % (i, res[0][0], res[1][0], ', '.join(res)))

# ---- 2. 疑难汉字：裁字特写 + simsun 候选 dice ------------------------------
# 规格列 x 464-621，行 11「2mm黑加密」；字大约位于 x 490-510
for i in (11, 12, 19, 20, 21):
    y0, y1 = ROW_Y(i)
    c = im.crop((464, y0, 621, y1))
    c.resize((c.width * 10, c.height * 10), Image.LANCZOS).save(
        os.path.join(OUT, 'spec_row%02d_10x.png' % i))
    c2 = im.crop((621, y0, 761, y1))
    c2.resize((c2.width * 10, c2.height * 10), Image.LANCZOS).save(
        os.path.join(OUT, 'model_row%02d_10x.png' % i))

# ---- 3. 行 13/14/19/20/21 整行特写，验证跨列对齐 --------------------------
for i in (13, 14, 19, 20, 21):
    y0, y1 = ROW_Y(i)
    c = im.crop((174, y0, 1343, y1))
    c.resize((int(c.width * 3), int(c.height * 3)), Image.LANCZOS).save(
        os.path.join(OUT, 'fullrow_%02d_3x.png' % i))
print('SPEC/ROW CROPS ->', OUT)
