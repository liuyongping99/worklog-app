# -*- coding: utf-8 -*-
"""双面胶截图 36 行：用同截图内部的字形模板逐格自动归类（零猜测）。

字体 = 宋体 12px 点阵；同一字符串在同一截图里渲染逐像素一致
（已验证：`0` vs `0` dice=1.0，汉字「央」「士」与 simsun.ttc 12px dice=1.0）。
取每列若干已知行作为模板，对 36 行做 bbox + 像素精确比对，
输出每行的品名 / 基本单位 / 辅助单位 / 条码 / 库存 / 辅助数量 / 售价归类。
"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T06-23-18-705Z-d659d5cc.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)

COLS = {'no': (171, 212), 'code': (212, 294), 'name': (294, 455),
        'spec': (455, 612), 'model': (612, 729), 'base': (729, 824),
        'barcode': (824, 925), 'aux': (925, 1026), 'stock': (1026, 1149),
        'auxqty': (1149, 1250), 'price': (1250, 1311)}


def yr(i):
    return (30 + 19 * (i - 1) + 1, 30 + 19 * i - 1)


def cell(i, cn, pad=2):
    x0, x1 = COLS[cn]
    y0, y1 = yr(i)
    t = INK[y0:y1, x0 + pad:x1 - pad]
    ys, xs = np.where(t)
    if len(xs) == 0:
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0 if A is B else -1
    if A.shape != B.shape:
        return 0
    return 2 * (A & B).sum() / (A.sum() + B.sum())


TEMPLATES = {
    'name': {1: '双面胶', 33: '高粘双面胶'},
    'base': {1: '件', 10: '卷'},
    'aux': {1: '1件', 4: '1件=6条', 10: '1卷', 15: '1件=756卷'},
    'price': {1: '****'},
}

for cn, tpl in TEMPLATES.items():
    print('\n=== 列 %s 模板 ===' % cn)
    for r, label in tpl.items():
        t = cell(r, cn)
        print('  r%-2d %-12r shape=%s' % (r, label, t.shape if t is not None else None))

print('\n=== 36 行归类 ===')
print('row | %-10s | %-4s | %-14s | %-8s %-8s %-8s' %
      ('品名', '单位', '辅助单位', '条码', '库存', '售价'))
results = {}
for i in range(1, 37):
    def best(cn):
        t = cell(i, cn)
        scores = [(dice(t, cell(r, cn)), label)
                  for r, label in TEMPLATES[cn].items()]
        return max(scores, key=lambda x: x[0])
    name = best('name')
    base = best('base')
    aux = best('aux')
    price = best('price')
    barcode = '空' if cell(i, 'barcode') is None else '有值'
    stock = '空' if cell(i, 'stock') is None else '有值'
    auxqty = '空' if cell(i, 'auxqty') is None else '有值'
    print('%3d | %-10s(%.2f) | %-4s(%.2f) | %-14s(%.2f) | %-8s %-8s %-8s %s(%.2f)' %
          (i, name[1], name[0], base[1], base[0], aux[1], aux[0],
           barcode, stock, auxqty, price[1], price[0]))
    results[i] = (name, base, aux)
    for cn, val in (('name', name), ('base', base), ('aux', aux), ('price', price)):
        if val[0] < 0.999:
            print('     !! UNMATCHED %s score=%.4f' % (cn, val[0]))

print('\n=== 汇总 ===')
for cn, key in (('name', 0), ('base', 1), ('aux', 2)):
    from collections import Counter
    idx = {'name': 0, 'base': 1, 'aux': 2}[cn]
    c = Counter(v[idx][1] for v in results.values())
    print(' ', cn, dict(c))
