# -*- coding: utf-8 -*-
"""弹力胶1.4：36行编号逐格 dice 定死（乱序）+ 关键规格数字特写。"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-25T10-42-01-259Z-c2cf065c.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_th14'
im = Image.open(SRC).convert('RGB')
px = im.load()
RB = [32] + [52 + 19*i for i in range(36)]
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
            out.append((x0 + s, x0 + k)); s = None
    if s is not None:
        out.append((x0 + s, x1))
    return out

def bits(i, box):
    y0, y1 = ROW_Y(i)
    a, b = box
    return frozenset((x - a, y - (y0 + 2)) for y in range(y0 + 2, y1 - 2)
                     for x in range(a, b) if ink(x, y))

def dice(a, b):
    if not a and not b: return 1.0
    return 2.0 * len(a & b) / (len(a) + len(b))

# 编号列 x=207..318，8位 020601xx；末两位逐格比对
CODE_X = (207, 265)  # 编号实际 x=210..257（8段）；318/288 起是全名首字，不能含进来
# 从分块图读到的期望值（按截图行序）
EXPECT = [
    '01','02','03','04','05','26','06','07','08','09','10','11',
    '25','36','29','12','13','14','15','16','37','17','18','19',
    '20','21','22','30','28','23','33','24','27','31','35','32'
]
assert len(EXPECT) == 36
allb = {}
for i in range(1, 37):
    allb[i] = [bits(i, s) for s in segs(i, *CODE_X)]
    if len(allb[i]) != 8:
        print('ROW %2d SEGMENTS = %d (expected 8)' % (i, len(allb[i])))

# 用前缀 020601 的各位（在所有行都相同的位置）建 0-9 模板；末两位用期望值自证
tmpl = {}
for i in range(1, 37):
    b = allb[i]
    if len(b) != 8: continue
    tail = EXPECT[i-1]
    for j, ch in enumerate(tail):
        tmpl.setdefault(ch, []).append(b[6 + j])
# 前缀位 0,2,0,6,0,1 也贡献模板
for i in range(1, 37):
    b = allb[i]
    if len(b) != 8: continue
    for j, ch in enumerate('020601'):
        tmpl.setdefault(ch, []).append(b[j])
print('TEMPLATE digits =', sorted(tmpl), '| samples =', {k: len(v) for k, v in sorted(tmpl.items())})

bad = []
for i in range(1, 37):
    b = allb[i]
    if len(b) != 8:
        bad.append((i, 'SEG', len(b))); continue
    tail, ds = '', []
    for j in (6, 7):
        best = max(((dice(b[j], t), d) for d, ts in tmpl.items() for t in ts))
        tail += best[1]; ds.append(best[0])
    if tail != EXPECT[i-1] or min(ds) < 0.9999:
        bad.append((i, tail, EXPECT[i-1], min(ds)))
    print('row %2d = 020601%s [%s]' % (i, tail, '/'.join('%.4f' % d for d in ds)))
print('BAD =', bad)
print('SET COMPLETE =', sorted(EXPECT) == sorted(['%02d' % i for i in range(1, 38) if i != 34]))
