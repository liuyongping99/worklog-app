# -*- coding: utf-8 -*-
"""卷装海绵330：辅助单位等号后两位数字用同图编号点阵逐格定死。"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T11-27-08-153Z-eaaf0c8c.png'
im = Image.open(SRC).convert('RGB')
px = im.load()
RB = [29, 49, 68, 87, 106, 125, 144, 163, 182, 201, 220, 239]
ROW_Y = lambda i: (RB[i-1], RB[i])

def ink(x, y):
    r, g, b = px[x, y]
    return (r + g + b) < 420

def bits(box_y, box_x):
    y0, y1 = box_y
    a, b = box_x
    return frozenset((x - a, y - y0) for y in range(y0, y1) for x in range(a, b) if ink(x, y))

def dice(a, b):
    if not a and not b:
        return 1.0
    return 2.0 * len(a & b) / (len(a) + len(b))

# 编号列末两位点阵：行9末位=8，行10末位=9（已知定死）
def code_digit_bits(row, pos):
    y0, y1 = ROW_Y(row)
    cols = [sum(1 for y in range(y0+2, y1-2) if ink(x, y)) for x in range(296, 374)]
    segs, s = [], None
    for k, v in enumerate(cols):
        if v > 0 and s is None:
            s = k
        elif v == 0 and s is not None:
            segs.append((296+s, 296+k))
            s = None
    if s is not None:
        segs.append((296+s, 374))
    return bits((y0+2, y1-2), segs[pos])

digit_tmpl = {
    '8': code_digit_bits(9, 7),   # 05020308 末位
    '9': code_digit_bits(10, 7),  # 05020309 末位
    '2': code_digit_bits(3, 7),   # 05020302 末位
    '3': code_digit_bits(1, 7),   # 05020303 末位
}
print('digit template sizes:', {k: len(v) for k, v in digit_tmpl.items()})

# 辅助单位：从 14x 图判断等号后第一个字符在 x≈1055..1061（与"="粘连段后半）
# 打印行3/4 辅助单位 x=1030..1080 的逐列墨迹，找 "=" 与数字分界
for row in (3, 4):
    y0, y1 = ROW_Y(row)
    prof = [(x, sum(1 for y in range(y0+2, y1-2) if ink(x, y))) for x in range(1030, 1085)]
    print('row %d aux column ink profile:' % row)
    print('  ', ' '.join('%d:%d' % (x, n) for x, n in prof if n > 0))

# 直接取 x=1055..1061 (候选首数字) 与 x=1062..1067 (候选次数字) 比对模板
for row in (3, 4):
    y0, y1 = ROW_Y(row)
    for label, xr in [('first', (1056, 1062)), ('second', (1062, 1068))]:
        b = bits((y0+2, y1-2), xr)
        scores = sorted(((dice(b, t), d) for d, t in digit_tmpl.items()), reverse=True)
        print('row %d %s %s size=%d scores=%s' %
              (row, label, xr, len(b), [(d, '%.4f' % s) for s, d in scores]))
