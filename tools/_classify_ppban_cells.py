# -*- coding: utf-8 -*-
"""PP板：逐行机器化分类 name 括号写法 与 model 字符串，避免视觉误判
name: 半角 (片装) -> 7 簇；全角 （冲板） -> 8 簇；无括号 PP板 -> 3 簇
model: 0.914米*1.2米 -> 11 簇；空 -> 0 簇
"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-59-06-810Z-ab20fac5.png'
im = Image.open(SRC).convert('RGB')
BANDS = [(33 + 19 * i, 33 + 19 * (i + 1)) for i in range(30)]
NAME = (291, 447)
MODEL = (609, 721)


def clusters(x0, x1, y0, y1, thr=150):
    cell = im.crop((x0, y0, x1, y1))
    px = cell.load()
    w, h = cell.size
    cols = [sum(1 for y in range(h) if all(v < thr for v in px[x, y][:3])) for x in range(w)]
    out, s = [], None
    for i, n in enumerate(cols):
        if n > 0 and s is None:
            s = i
        elif n == 0 and s is not None:
            out.append((s, i - 1)); s = None
    if s is not None:
        out.append((s, w - 1))
    return out


def ink_width(c):
    return sum(b - a + 1 for a, b in c)


HALF = [(0, 4), (6, 10), (12, 22), (26, 28), (30, 40), (42, 52), (55, 57)]
FULL = [(0, 4), (6, 10), (12, 22), (30, 32), (36, 38), (40, 46), (48, 58), (62, 64)]


def classify(c):
    if not c:
        return 'EMPTY'
    if len(c) == 3 and c[0] == (0, 4):
        return 'PLAIN'
    if len(c) == len(FULL) and all(abs(c[i][0] - FULL[i][0]) <= 2 for i in range(len(FULL))):
        return 'FULL'
    if len(c) == len(HALF) and all(abs(c[i][0] - HALF[i][0]) <= 2 for i in range(len(HALF))):
        return 'HALF'
    return 'OTHER(%d)' % len(c)


print('row | name_cls | name_clusters | model_cls(簇数/墨迹宽)')
for i, (y0, y1) in enumerate(BANDS):
    n = i + 1
    cn = clusters(NAME[0], NAME[1], y0, y1)
    cm = clusters(MODEL[0], MODEL[1], y0, y1)
    mn = 'EMPTY' if not cm else ('SHARED_0.914' if len(cm) == 11 else 'OTHER(%d)' % len(cm))
    print('%2d  | %-8s | %-58s | %-16s w=%d' % (
        n, classify(cn), str(cn), mn, ink_width(cm)))
