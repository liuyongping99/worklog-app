# -*- coding: utf-8 -*-
"""双面胶截图：点阵字形模板匹配，定死争议字符。

目标：
  T1 型号末尾字符（r / z / 1 / I / 支 ...）
  T2 型号括号里第 1 个汉字（央 / 夹 / 典 / 曲 ...）
  T3 型号括号里第 2 个汉字（士 / 土 / 工 ...）
  T4 规格 B0 的末字符（0 / O）
  T5/T6 左右括号（半角 / 全角）
"""
import os
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T06-23-18-705Z-d659d5cc.png'
FD = r'C:\Windows\Fonts'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
ink = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)


def yr(i):
    return (30 + 19 * (i - 1) + 1, 30 + 19 * i - 1)


def bbox_crop(arr):
    ys, xs = np.where(arr)
    if len(xs) == 0:
        return None
    return arr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def norm(arr, n=32):
    im = Image.fromarray((arr * 255).astype('uint8'))
    return np.array(im.resize((n, n), Image.NEAREST)) > 127


def dice(A, B):
    a, b = norm(A), norm(B)
    return 2 * (a & b).sum() / (a.sum() + b.sum() + 1e-9)


def template(box):
    x0, y0, x1, y1 = box
    return bbox_crop(ink[y0:y1, x0:x1])


def render(ch, fontpath, size):
    img = Image.new('L', (80, 80), 0)
    d = ImageDraw.Draw(img)
    d.text((10, 10), ch, font=ImageFont.truetype(fontpath, size), fill=255)
    return bbox_crop(np.array(img) > 110)


FONTS = ['simsun.ttc', 'simhei.ttf', 'msyh.ttc', 'msyhbd.ttc',
         'arial.ttf', 'times.ttf', 'cour.ttf', 'consola.ttf', 'simkai.ttf']
SIZES = [11, 12, 13, 14, 15, 16, 18, 20]

TARGETS = [
    ('T1 型号末尾字符', (692, yr(1)[0], 700, yr(1)[1]),
     list('rz12IltfszcC') + ['支', '卷', '工']),
    ('T2 括号第1汉字', (698, yr(33)[0], 710, yr(33)[1]),
     list('央夹英典曲申由甲里果奥吴')),
    ('T3 括号第2汉字', (710, yr(33)[0], 723, yr(33)[1]),
     list('士土工王干于千十')),
    ('T4 规格 B0 末字符', (480, yr(1)[0], 489, yr(1)[1]),
     list('0OoD') + ['口']),
    ('T5 左括号', (690, yr(33)[0], 699, yr(33)[1]),
     ['(', '（', '[', '【']),
    ('T6 右括号', (722, yr(33)[0], 731, yr(33)[1]),
     [')', '）', ']', '】']),
]

for label, box, cands in TARGETS:
    t = template(box)
    print('\n===', label, '| template shape =', t.shape if t is not None else None, '===')
    if t is None:
        continue
    results = []
    for ch in dict.fromkeys(cands):
        for fn in FONTS:
            fp = os.path.join(FD, fn)
            if not os.path.exists(fp):
                continue
            for sz in SIZES:
                r = render(ch, fp, sz)
                if r is None:
                    continue
                results.append((dice(t, r), ch, fn, sz, r.shape))
    results.sort(reverse=True, key=lambda x: x[0])
    for s, ch, fn, sz, shape in results[:8]:
        print('  %.4f  %-3r %-14s size=%-3d shape=%s' % (s, ch, fn, sz, shape))
    # 按字符聚合最优分
    best = {}
    for s, ch, fn, sz, shape in results:
        if ch not in best or s > best[ch][0]:
            best[ch] = (s, fn, sz)
    print('  TOP BY CHAR:', sorted(((v[0], k) for k, v in best.items()), reverse=True)[:6])
