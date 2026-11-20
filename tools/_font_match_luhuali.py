# -*- coding: utf-8 -*-
"""用系统字体渲染候选型号字符串，与截图实测墨迹簇比对，判定括号全/半角与空格。"""
from PIL import Image, ImageDraw, ImageFont

# 截图实测（相对 x=605），来自 tools/_ink_luhuali.py r02_model
REAL = [(4, 6), (10, 10), (15, 19), (21, 26), (33, 35), (39, 49),
        (51, 61), (65, 67), (75, 85), (87, 91), (93, 97), (99, 104)]

CANDS = {
    'A_fullwidth_nospace': '1.0-（蓝包）黑30y',
    'B_halfwidth_spaces':  '1.0- (蓝包) 黑30y',
    'C_halfwidth_nospace': '1.0-(蓝包)黑30y',
    'D_fullwidth_one_space': '1.0- （蓝包） 黑30y',
    'E_fullwidth_right_space': '1.0-（蓝包） 黑30y',
}

FONTS = [
    (r'C:\Windows\Fonts\simsun.ttc', 'simsun'),
    (r'C:\Windows\Fonts\msyh.ttc', 'msyh'),
]


def clusters(draw_img, w, h, thr=180):
    px = draw_img.load()
    cols = []
    for x in range(w):
        n = 0
        for y in range(h):
            r, g, b = px[x, y][:3]
            if r < thr and g < thr and b < thr:
                n += 1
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


for fp, fname in FONTS:
    try:
        test = ImageFont.truetype(fp, 13)
    except Exception as e:
        print(fname, 'LOAD FAIL', e)
        continue
    for size in (11, 12, 13, 14, 15):
        font = ImageFont.truetype(fp, size)
        for tag, s in CANDS.items():
            img = Image.new('RGB', (300, 40), 'white')
            d = ImageDraw.Draw(img)
            d.text((0, -1), s, fill=(0, 0, 0), font=font)
            cl = clusters(img, 300, 40)
            # 误差：簇数量差 + 起始位置差（只比前 12 个）
            n = min(len(cl), len(REAL))
            err = sum(abs(cl[i][0] - REAL[i][0]) for i in range(n))
            err += 40 * abs(len(cl) - len(REAL))
            print(f'{fname} size={size:<3} {tag:<24} clusters={len(cl)} err={err:<4} '
                  f'{[c[0] for c in cl[:12]]}')
    print()
print('REAL starts =', [c[0] for c in REAL])
