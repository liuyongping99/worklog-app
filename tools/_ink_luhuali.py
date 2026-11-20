# -*- coding: utf-8 -*-
"""露华里：型号单元格字符投影（判定括号全/半角与空格）"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-26-07-366Z-5be84e11.png'
im = Image.open(SRC).convert('RGB')
px = im.load()

# 行2 型号 y=54..73, x=605..722
for tag, (x0, x1, y0, y1) in {
    'r02_model': (605, 722, 54, 73),
    'r03_model': (605, 722, 73, 92),
    'r06_model': (605, 722, 130, 149),
    'r10_model': (605, 722, 206, 225),
    'r10_spec':  (448, 605, 206, 225),
    'r02_spec':  (448, 605, 54, 73),
}.items():
    cols = []
    for x in range(x0, x1):
        n = 0
        for y in range(y0, y1):
            r, g, b = px[x, y]
            # 深蓝文字：B 明显大于 R，且整体偏暗
            if b - r > 25 and r < 150 and g < 150:
                n += 1
        cols.append(n)
    # 墨迹簇（连续 n>0 段）
    clusters = []
    s = None
    for i, n in enumerate(cols):
        if n > 0 and s is None:
            s = i
        elif n == 0 and s is not None:
            clusters.append((x0 + s, x0 + i - 1, i - s))
            s = None
    if s is not None:
        clusters.append((x0 + s, x1 - 1, x1 - x0 - s))
    print(tag, 'ink clusters (x0,x1,width):', clusters)
    print('   gaps:', [(clusters[i][1] + 1, clusters[i + 1][0] - clusters[i][1] - 1)
                       for i in range(len(clusters) - 1)])
