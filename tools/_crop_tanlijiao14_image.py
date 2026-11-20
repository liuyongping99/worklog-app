# -*- coding: utf-8 -*-
"""弹力胶1.4 截图分块放大（源图 1312x720）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T06-29-59-839Z-4cae0211.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_tanlijiao14'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size
print('SRC', im.size)


def crop(name, box, scale):
    x = im.crop(box)
    b = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    b.save(p)
    print(name, box, '->', b.size)


# 全图（2x，看结构与表格边界）
crop('full_2x', (0, 0, W, H), 2)
# 表头
crop('header_10x', (100, 0, W, 30), 10)
# 左侧分类树
crop('tree_6x', (0, 0, 150, H), 6)
# 数据区左右分块（先按 9 行一段，4 段）
for i, (ya, yb) in enumerate([(18, 190), (190, 360), (360, 530), (530, 720)], 1):
    crop('left_%02d_%02d_8x' % ((i - 1) * 10 + 1, min(i * 10, 36)), (100, ya, 660, yb), 8)
    crop('right_%02d_%02d_8x' % ((i - 1) * 10 + 1, min(i * 10, 36)), (640, ya, W, yb), 8)
# 底部边缘
crop('bottom_edge_12x', (100, 660, W, H), 12)
print('DONE')
