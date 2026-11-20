# -*- coding: utf-8 -*-
"""香片节点截图清单（2 行，全部新增；节点 id=57 / 编码 0405 当前为空）。

列映射：序号|商品编号|商品全名|规格|型号|基本单位|基本条码|辅助单位|库存数量|辅助数量|预设售价1
- 行2 品名按图为「香袋」（非「香片」），规格「薰衣草」；均按图原样
- 型号、基本条码全空
- 辅助单位两行均 '1包'；库存=辅数量数值（14000/14000包、18000/18000包）
- 预设售价 ******（脱敏显示）→ 不写库
- 括号全部半角；本批无括号
"""

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "040501", "香片", "茉莉",   None, "包", "1包", 14000, "14000包"),
    (2, "040502", "香袋", "薰衣草", None, "包", "1包", 18000, "18000包"),
]

print("=" * 76)
print("行 编号     品名   规格    型号   基本 辅助单位  库存   辅数量")
print("=" * 76)
for r in ROWS:
    print("%-2d %-9s %-6s %-7s %-6s %-4s %-9s %-6s %s" %
          (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8]))
print("=" * 76)
codes = [r[1] for r in ROWS]
print("ROWS:", len(ROWS), "UNIQUE CODES:", len(set(codes)))
print("CODE SET:", sorted(codes))
print("FW BRACKET:", all("（" not in x and "）" not in x for r in ROWS for x in (r[2], r[3])))
print("ALL MODEL NULL:", all(r[4] is None for r in ROWS))
# 数量自检：库存数值 == 辅数量中的数值部分
import re
qty_ok = all(int(r[7]) == int(re.match(r"\d+", r[8]).group()) for r in ROWS)
print("QTY SELF-CHECK (stock == auxqty number):", qty_ok)
