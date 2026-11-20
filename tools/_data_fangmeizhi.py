# -*- coding: utf-8 -*-
"""防霉纸节点截图清单（3 行，全部新增；节点 id=56 / 编码 0403 当前为空）。

列映射：序号|商品编号|商品全名|规格|型号|基本单位|基本条码|辅助单位|库存数量|辅助数量|预设售价1
- 型号、基本条码、库存数量、辅助数量全空
- 预设售价 ******（脱敏显示）→ 不写库
- 辅助单位：行1 '1件=10卷'、行2 '1包=200张'、行3 '1包=2000张'（等号、位数经放大逐字确认）
- 括号全部半角；本批无括号
"""

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "040301", "防霉纸", "25*25", None, "卷", "1件=10卷", None, None),
    (2, "040302", "防霉纸", "40*60", None, "张", "1包=200张",  None, None),
    (3, "040303", "防霉纸", "8*16",  None, "张", "1包=2000张", None, None),
]

print("=" * 76)
print("行 编号     品名   规格    型号   基本 辅助单位      库存 辅数量")
print("=" * 76)
for r in ROWS:
    print("%-2d %-9s %-6s %-7s %-6s %-4s %-14s %-5s %s" %
          (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8]))
print("=" * 76)
codes = [r[1] for r in ROWS]
print("ROWS:", len(ROWS), "UNIQUE CODES:", len(set(codes)))
print("CODE SET:", sorted(codes))
print("FW BRACKET:", all("（" not in x and "）" not in x for r in ROWS for x in (r[2], r[3])))
print("ALL MODEL/QTY NULL:", all(r[4] is None and r[7] is None and r[8] is None for r in ROWS))
