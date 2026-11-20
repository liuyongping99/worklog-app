# -*- coding: utf-8 -*-
"""检测 LB鱼鳞布特软 截图的表格网格线，并生成「行号|编号|规格|库存|辅助数量」拼接图"""
import os
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T07-13-02-906Z-59011366.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_lb_yulinbu'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size
g = np.array(im.convert('L'))
dark = g < 232

print('SIZE', W, H)
# 调试：先看水平/垂直投影的分布，再定阈值
hp = dark[:, 175:1340].sum(axis=1)
vp = dark[20:705, :].sum(axis=0)
print('H top:', sorted([(int(v), y) for y, v in enumerate(hp)], reverse=True)[:12])
print('V top:', sorted([(int(v), x) for x, v in enumerate(vp)], reverse=True)[:12])
# 水平网格线
hlines = [y for y in range(H) if hp[y] > 900]
# 相邻像素合并成一条线
merged = []
for y in hlines:
    if merged and y - merged[-1][-1] <= 2:
        merged[-1].append(y)
    else:
        merged.append([y])
hlines = [int(round(sum(gp) / len(gp))) for gp in merged]
print('HORIZONTAL', hlines)
# 垂直网格线
vcand = [x for x in range(W) if vp[x] > 380]
vm = []
for x in vcand:
    if vm and x - vm[-1][-1] <= 2:
        vm[-1].append(x)
    else:
        vm.append([x])
vlines = [int(round(sum(gp) / len(gp))) for gp in vm]
print('VERTICAL', vlines)

# 水平线实测：37 起每 19px 一条，直到 702，共 35 个数据行
# （y=56 那条线因首行蓝底高亮漏检，用等差补齐）
rows = [(37 + i * 19, 37 + (i + 1) * 19) for i in range(35)]
print('ROW BANDS', len(rows), rows[:3], '...', rows[-3:])

# 需要拼接的列（原图绝对像素，来自垂直网格线实测）
COLS = [('rowno', 182, 224), ('code', 224, 305),
        ('spec', 466, 623), ('stock', 1037, 1160), ('auxqty', 1160, 1261)]


def join(tag, band_idx, scale, pad=8):
    idxs = band_idx
    cells = []
    for name, x0, x1 in COLS:
        cells.append((name, x0, x1))
    total_w = sum(x1 - x0 for _, x0, x1 in cells) + pad * (len(cells) - 1)
    ya = rows[idxs[0]][0]
    yb = rows[idxs[-1]][1]
    canvas = Image.new('RGB', (total_w, yb - ya), 'white')
    x = 0
    for name, x0, x1 in cells:
        part = im.crop((x0, ya, x1, yb))
        canvas.paste(part, (x, 0))
        x += (x1 - x0) + pad
    big = canvas.resize((canvas.width * scale, canvas.height * scale),
                        Image.Resampling.LANCZOS)
    p = os.path.join(OUT, 'J_%s_%dx.png' % (tag, scale))
    big.save(p)
    print('J', tag, 'rows', idxs[0] + 1, '..', idxs[-1] + 1,
          'y', ya, yb, '->', big.size, p)


# rows 全部是数据行（表头不在其中）
n = len(rows)
print('DATA ROWS =', n)
for i in range(0, n, 5):
    idxs = list(range(i, min(i + 5, n)))
    join('%02d_%02d' % (idxs[0] + 1, idxs[-1] + 1), idxs, 8)

# 单行特写：行 31/32 规格疑点、边界行数量
for rn in (1, 6, 9, 21, 25, 27, 28, 29, 30, 31, 32, 33, 34, 35):
    ya, yb = rows[rn - 1]
    p = im.crop((182, ya, 1261, yb))
    big = p.resize((p.width * 10, p.height * 10), Image.Resampling.LANCZOS)
    path = os.path.join(OUT, 'ROW_%02d_10x.png' % rn)
    big.save(path)
    print('ROW', rn, (ya, yb), '->', big.size)
print('DONE')
