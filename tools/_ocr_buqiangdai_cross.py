# -*- coding: utf-8 -*-
"""补强带：同一字符互证（同截图点阵，dice=1.0000）——不依赖 simsun 渲染。

编号列含 0/1/2/3/4/5；规格/型号里的 8/7 用跨单元格相同字符互证定死：
  规格行3 的 8  == 型号行1 的 8（180）
  型号 0        == 编号列 0
  型号 1        == 编号列 1
  型号 2        == 编号列 2
"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T06-10-01-566Z-5afe4f7d.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
Y = [17, 36, 55, 74, 93, 112, 131]


def cell(i, x0, w=6):
    t = INK[Y[i] + 1:Y[i + 1] - 1, x0:x0 + w]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape == B.shape:
        return 2 * (A & B).sum() / (A.sum() + B.sum())
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]:
        A, B = B, A
    h, w = A.shape
    H, WD = B.shape
    best = 0.0
    for dy in range(H - h + 1):
        for dx in range(WD - w + 1):
            sub = B[dy:dy + h, dx:dx + w]
            best = max(best, 2 * (A & sub).sum() / (A.sum() + sub.sum()))
    return best


def show(tag, m):
    print('%s shape=%s ink=%d' % (tag, m.shape if m is not None else None, m.sum() if m is not None else 0))
    if m is not None:
        for r in m:
            print('    ' + ''.join('#' if v else '.' for v in r))


# 编号列模板：(字符, 行, 第几格)，起点 x=209
T = {c: cell(i, 209 + 6 * j) for c, i, j in [
    ('0', 1, 0), ('3', 1, 1), ('2', 1, 2), ('1', 1, 5), ('4', 3, 5), ('5', 4, 5)]}

print('=== 编号模板点阵 ===')
for c, m in T.items():
    show('  T[%s]' % c, m)

# 规格第2位：x=457；型号数字位：x=662(百十个位的 8/1/0 在 662/668/674)
Q = {
    '规格行1-2位': cell(1, 457), '规格行2-2位': cell(2, 457),
    '规格行3-2位': cell(3, 457),   # 争议：18 vs 16
    '规格行4-2位': cell(4, 457), '规格行5-2位': cell(5, 457),
    '型号行1-第10格': cell(1, 662), '型号行1-第11格': cell(1, 668), '型号行1-第12格': cell(1, 674),
    '型号行5-第10格': cell(5, 662), '型号行5-第11格': cell(5, 668), '型号行5-第12格': cell(5, 674),
}
print('\n=== 争议格点阵 ===')
for k in ['规格行3-2位', '型号行1-第10格', '型号行1-第11格', '型号行1-第12格',
          '型号行5-第10格', '型号行5-第11格', '型号行5-第12格']:
    show('  ' + k, Q[k])

print('\n=== 与编号列模板 dice（1.0000 = 同字符铁证）===')
for k in ['规格行1-2位', '规格行2-2位', '规格行3-2位', '规格行4-2位', '规格行5-2位',
          '型号行1-第10格', '型号行1-第11格', '型号行1-第12格',
          '型号行5-第10格', '型号行5-第11格', '型号行5-第12格']:
    top = sorted(((round(dice(Q[k], m), 4), c) for c, m in T.items()), reverse=True)[:3]
    print('  %-16s top=%s' % (k, top))

print('\n=== 跨单元格「同一字符」互证 ===')
PAIRS = [
    ('规格行3-2位', '型号行1-第10格'),   # 都是 8 → dice 应为 1.0000
    ('规格行3-2位', '型号行5-第10格'),   # 8 vs 1 → 应明显不等
    ('型号行1-第11格', 'T0'),            # 0
    ('型号行5-第11格', 'T0'),            # 0
    ('型号行1-第12格', 'T0'),            # r vs 0 → 不等
    ('型号行1-第9格', 'T1'),
]
# 补取第9格
Q['型号行1-第9格'] = cell(1, 656); T1 = T['1']
for p1, p2 in PAIRS:
    A = Q.get(p1)
    B = Q.get(p2)
    if B is None:
        B = T.get(p2)
    print('  %-18s vs %-18s dice=%.4f' % (p1, p2, dice(A, B)))

print('\n=== 规格全列：d1d2 用编号模板逐格 ===')
for i in range(1, 6):
    s = ''
    for j in range(2):
        g = cell(i, 451 + 6 * j)
        c, _ = max(((c, dice(g, m)) for c, m in T.items()), key=lambda x: x[1])
        s += c
    print('  行%d 规格前两位 = %s' % (i, s))

print('\n=== 型号全列：数字位用编号模板，其余按同位置互证组 ===')
for i in range(1, 6):
    s = ''
    for j in range(12):
        g = cell(i, 608 + 6 * j)
        c, d = max(((c, dice(g, m)) for c, m in T.items()), key=lambda x: x[1])
        s += c if d > 0.85 else '?'
    print('  行%d 型号模板位 = %s' % (i, s))
