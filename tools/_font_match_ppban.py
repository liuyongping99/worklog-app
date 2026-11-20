# -*- coding: utf-8 -*-
"""PP板：品名括号全/半角客观比对
方法：对第1行与第24行 name 单元格做墨迹列投影，得到字符簇；
再用宋体 simsun 渲染 半角/全角 两种候选，比较括号段宽度。
"""
from PIL import Image, ImageDraw, ImageFont

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-59-06-810Z-ab20fac5.png'
im = Image.open(SRC).convert('RGB')
NAME = (291, 447)
BANDS = [(33 + 19 * i, 33 + 19 * (i + 1)) for i in range(30)]


def clusters(img, thr=150):
    px = img.load()
    w, h = img.size
    cols = []
    for x in range(w):
        n = sum(1 for y in range(h) if all(v < thr for v in px[x, y][:3]))
        cols.append(n)
    out = []
    s = None
    for i, n in enumerate(cols):
        if n > 0 and s is None:
            s = i
        elif n == 0 and s is not None:
            out.append((s, i - 1))
            s = None
    if s is not None:
        out.append((s, w - 1))
    return out


for rowno in (1, 24, 25, 30):
    y0, y1 = BANDS[rowno - 1]
    cell = im.crop((NAME[0], y0, NAME[1], y1))
    c = clusters(cell)
    print('ROW %02d name clusters(%d):' % (rowno, len(c)), c)

print()
print('=== 宋体渲染候选（size 12 / 13）===')
for size in (12, 13):
    for tag, s in [('half', 'PP板(片装)'), ('full', 'PP板（冲板）'),
                   ('half_chong', 'PP板(冲板)'), ('full_pian', 'PP板（片装）')]:
        f = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', size)
        img = Image.new('RGB', (200, 30), 'white')
        ImageDraw.Draw(img).text((0, -1), s, fill=(0, 0, 0), font=f)
        c = clusters(img)
        print('size=%d %-12s clusters(%d): %s' % (size, tag, len(c), c))

# 更高倍特写：第1行 / 第24行 括号区（相对 name 单元格 x=15..80）
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_ppban'
for rowno in (1, 24):
    y0, y1 = BANDS[rowno - 1]
    c = im.crop((NAME[0] + 10, y0, NAME[0] + 85, y1))
    big = c.resize((c.width * 40, c.height * 40), Image.Resampling.LANCZOS)
    p = OUT + r'\W%02d_bracket_40x.png' % rowno
    big.save(p)
    print('saved', p, big.size)
