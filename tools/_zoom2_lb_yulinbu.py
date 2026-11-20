# -*- coding: utf-8 -*-
"""LB鱼鳞布特软 收口特写：型号列空值 / 行31规格 / 底部边界 / 辅助单位"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T07-13-02-906Z-59011366.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_lb_yulinbu'
im = Image.open(SRC).convert('RGB')


def c(name, box, s):
    p = im.crop(box)
    big = p.resize((p.width * s, p.height * s), Image.Resampling.LANCZOS)
    path = os.path.join(OUT, name + '.png')
    big.save(path)
    print(name, box, '->', big.size)


# 型号列（623..740）上下两段，确认 35 行全空
c('model_01_18_12x', (623, 37, 740, 379), 12)
c('model_19_35_12x', (623, 379, 740, 702), 12)
# 品名列（305..466）两段，确认全是 LB特软
c('name_01_18_12x', (305, 37, 466, 379), 12)
c('name_19_35_12x', (305, 379, 466, 702), 12)
# 行 31/32 规格 24x
c('row31_spec_24x', (466, 607, 623, 626), 24)
c('row32_spec_24x', (466, 626, 623, 645), 24)
# 辅助单位整列两段
c('auxunit_01_18_12x', (936, 37, 1037, 379), 12)
c('auxunit_19_35_12x', (936, 379, 1037, 702), 12)
# 底边：确认第35行后无第36行
c('bottom_edge_12x', (178, 683, 1347, 709), 12)
print('DONE')
