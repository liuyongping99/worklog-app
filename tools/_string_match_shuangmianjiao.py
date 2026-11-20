# -*- coding: utf-8 -*-
"""双面胶截图：用 simsun.ttc 12px 点阵重建整串，逐像素比对定死写法。

_font_match_shuangmianjiao.py 证明截图字体 = 宋体 12px 点阵
（汉字「央」「士」bbox crop 与 simsun.ttc size=12 渲染 dice=1.0000）。
本脚本据此重建候选字符串，与截图墨迹做平移对齐后的逐像素比对：
  * 行 1 型号：末尾 r / z、小数点后有无空格
  * 行 1 规格：B0 / BO
  * 行 33 型号：r 后是「空格+半角括号」「全角括号」「无空格半角括号」
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T06-23-18-705Z-d659d5cc.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)


def yr(i):
    return (30 + 19 * (i - 1) + 1, 30 + 19 * i - 1)


def render(s):
    img = Image.new('L', (260, 30), 0)
    ImageDraw.Draw(img).text((0, 0), s, font=FONT, fill=255)
    return np.array(img) > 110


def best_score(s, x0, x1, y0, y1):
    target = INK[y0:y1, x0:x1]
    rr = render(s)
    ys, xs = np.where(rr)
    if len(xs) == 0:
        return 0, None
    # 渲染墨迹裁剪到 bbox（保留内部空格造成的位移）
    sub = rr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    best, arg = 0, None
    for dy in range(-2, 7):
        for dx in range(-2, 9):
            m = np.zeros_like(target)
            h, w = sub.shape
            ty0, tx0 = max(0, dy), max(0, dx)
            ty1, tx1 = min(target.shape[0], dy + h), min(target.shape[1], dx + w)
            if ty1 <= ty0 or tx1 <= tx0:
                continue
            m[ty0:ty1, tx0:tx1] = sub[ty0 - dy:ty1 - dy, tx0 - dx:tx1 - dx]
            inter = (m & target).sum()
            dice = 2 * inter / (m.sum() + target.sum() + 1e-9)
            if dice > best:
                best, arg = dice, (dx, dy, sub.shape)
    return best, arg


CASES = [
    ('行1 型号', 612, 729, 1,
     ['2.7mm*18y*480r', '2.7mm*18y*480z', '2. 7mm*18y*480r',
      '2.7mm*18y*480r ', '2.7mm*18y*480I']),
    ('行1 规格', 455, 612, 1,
     ['3mmB0', '3mmBO', '3mmBo', '3mmB0 ', '3mmBO ']),
    ('行33 型号', 612, 729, 33,
     ['3mm*13y*810r (央士)', '3mm*13y*810r(央士)',
      '3mm*13y*810r（央士）', '3mm*13y*810r （央士）',
      '3mm*13y*810r (央土)']),
    ('行35 型号', 612, 729, 35,
     ['6mm*24m*528r (央士)', '6mm*24y*528r (央士)',
      '6mm*24m*528r（央士）']),
]

for label, x0, x1, row, cands in CASES:
    y0, y1 = yr(row)
    print('\n===', label, '(x %d..%d, y %d..%d) ===' % (x0, x1, y0, y1))
    out = []
    for s in cands:
        sc, arg = best_score(s, x0, x1, y0, y1)
        out.append((sc, s, arg))
    for sc, s, arg in sorted(out, reverse=True):
        print('  %.4f  %-30r %s' % (sc, s, arg))
