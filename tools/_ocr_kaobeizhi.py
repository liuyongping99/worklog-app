# -*- coding: utf-8 -*-
"""拷贝纸截图点阵 OCR：用编号列数字模板 + 同截图字符互证定死争议位。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T05-02-40-891Z-e1f586f1.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
# 深蓝墨迹（本截图文字为深蓝而非纯黑）
INK = (a[:, :, 2] < 200) & (a[:, :, 0] < 120) & (a[:, :, 1] < 140)
Y = [17, 37] + [56 + 19 * i for i in range(15)] + [322]


def glyph(x0, x1, r):
    sub = INK[Y[r] + 1:Y[r + 1] - 1, x0:x1]
    ys, xs = np.where(sub)
    if not len(xs):
        return None
    return sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape == B.shape:
        return 2 * (A & B).sum() / (A.sum() + B.sum())
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]:
        A, B = B, A
    h, w = A.shape
    H, W = B.shape
    best = 0.0
    for dy in range(H - h + 1):
        for dx in range(W - w + 1):
            s = B[dy:dy + h, dx:dx + w]
            best = max(best, 2 * (A & s).sum() / (A.sum() + s.sum()))
    return best


def show(tag, m):
    print(tag, 'shape', m.shape if m is not None else None, 'ink', int(m.sum()) if m is not None else 0)
    if m is not None:
        for row in m:
            print('    ' + ''.join('#' if v else '.' for v in row))


# ---- 1. 编号列模板：010701..010715 已知，按 6.2px 步长逐位 ----
CODE_SEED = {'%02d' % i: '0107%02d' % i for i in range(1, 16)}
T = {}
xs_code = [222 + 6 * j for j in range(6)]  # 222,228,234,240,246,252 (实际墨迹偏移在格内自动 bbox)
for r, s in CODE_SEED.items():
    for j, ch in enumerate(s):
        g = glyph(xs_code[j], xs_code[j] + 6, int(r))
        if g is not None:
            T.setdefault(ch, []).append(g)
print('template digits:', sorted(T.keys()), {k: len(v) for k, v in T.items()})


def cls(g):
    if g is None:
        return []
    return sorted(((max(dice(g, t) for t in ts), ch) for ch, ts in T.items()), reverse=True)


# ---- 2. 编号列自洽校验 ----
print('\n=== CODE OCR (self-check) ===')
code_ok = 0
for i in range(1, 16):
    got = ''.join(cls(glyph(xs_code[j], xs_code[j] + 6, i))[0][1] for j in range(6))
    exp = '0107%02d' % i
    code_ok += (got == exp)
    print('  r%02d got=%s exp=%s %s' % (i, got, exp, 'OK' if got == exp else '**FAIL**'))
print('CODE', code_ok, '/15')

# ---- 3. 关键争议字符点阵输出 + 模板分类 ----
print('\n=== DISPUTED GLYPHS ===')
# 库存列起点 1058，步长 6；辅助数量 1181
# 规格起点 464，型号起点 621
cases = [
    ('STOCK r7 digit1 (840 vs 940)', 1058, 1064, 7),
    ('STOCK r1 digit1', 1058, 1064, 1),
    ('STOCK r3 digit1', 1058, 1064, 3),
    ('STOCK r6 digit1', 1058, 1064, 6),
    ('STOCK r9 digit1', 1058, 1064, 9),
    ('SPEC r1 digit2 (84)', 470, 476, 1),
    ('MODEL r2 digit1 (98)', 621, 627, 2),
    ('MODEL r2 digit2 (98)', 627, 633, 2),
    ('MODEL r3 digit1 (98)', 621, 627, 3),
    ('MODEL r4 digit1 (88)', 621, 627, 4),
    ('MODEL r4 digit2 (88)', 627, 633, 4),
    ('MODEL r5 digit1 (98)', 621, 627, 5),
    ('MODEL r7 digit2 (104)', 627, 633, 7),
    ('MODEL r12 digit3 (480)', 633, 639, 12),
]
for tag, x0, x1, r in cases:
    g = glyph(x0, x1, r)
    top = cls(g)[:4]
    print('%-34s top=%s' % (tag, [(round(s, 4), c) for s, c in top]))
# 打印最关键的 6 个字符点阵
for tag, x0, x1, r in [
    ('STOCK_r7_d1', 1058, 1064, 7),
    ('STOCK_r1_d1', 1058, 1064, 1),
    ('SPEC_r1_d2', 470, 476, 1),
    ('MODEL_r2_d1', 621, 627, 2),
    ('MODEL_r2_d2', 627, 633, 2),
    ('MODEL_r4_d1', 621, 627, 4),
]:
    show('--- ' + tag, glyph(x0, x1, r))

# ---- 4. 争议字符互证：8 vs 9 用同截图内已知 8/9 ----
print('\n=== 8/9 CROSS CHECK ===')
# 收集全表所有字符格的模板分类统计
def collect(x0, step, maxj, rows, tag):
    for r in rows:
        for j in range(maxj):
            g = glyph(x0 + step * j, x0 + step * (j + 1), r)
            if g is not None:
                top = cls(g)
                if top and top[0][0] >= 0.9999:
                    print('  %s r%02d j%d = %s' % (tag, r, j, top[0][1]))

collect(621, 6, 18, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], 'MODEL')
