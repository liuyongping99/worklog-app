# -*- coding: utf-8 -*-
"""铝膜珍珠棉节点截图清单（3 行，全部新增；节点 id=177 / 编码 050103 当前为空）。

列映射：序号|商品编号|商品全名|规格|型号|基本单位|基本条码|辅助单位|库存数量|辅助数量|预设售价1
- 编号前缀 050103（与编码吻合，逐字确认第2位是 0 非 6）
- 行3 规格 '3T铝膜 加密'（含一个半角空格），型号 '3T铝膜'（无"加密"）→ 规格型号不一致，按图原样
- 辅助单位：行1 '1支=110码'、行2 '1支=200码'、行3 '1支=100码'
- 库存/辅数量仅行1 '60'/'60码'，行2/3 全空；基本条码全空
- 预设售价 ******（脱敏显示）→ 不写库
- 括号全部半角；本批无括号
"""

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "05010301", "铝膜珍珠棉", "3T铝膜",      "3T铝膜", "码", "1支=110码", 60,   "60码"),
    (2, "05010302", "铝膜珍珠棉", "2T铝膜",      "2T铝膜", "码", "1支=200码", None, None),
    (3, "05010303", "铝膜珍珠棉", "3T铝膜 加密", "3T铝膜", "码", "1支=100码", None, None),
]

print("=" * 82)
print("行 编号       品名         规格         型号       基本 辅助单位    库存 辅数量")
print("=" * 82)
for r in ROWS:
    print("%-2d %-10s %-13s %-13s %-10s %-4s %-11s %-5s %s" %
          (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8]))
print("=" * 82)
codes = [r[1] for r in ROWS]
print("ROWS:", len(ROWS), "UNIQUE CODES:", len(set(codes)))
print("CODE SET:", sorted(codes))
print("FW BRACKET:", all("（" not in x and "）" not in x for r in ROWS for x in (r[2], r[3], r[4])))
print("ROW3 SPEC SPACE:", " " in ROWS[2][3], "| ROW3 MODEL NO 加密:", "加密" not in ROWS[2][4])
# 基础自检：库存数值 == 辅数量数值部分（仅行1有值）
import re
qty_ok = all(int(r[7]) == int(re.match(r"\d+", r[8]).group())
             for r in ROWS if r[7] is not None and r[8] is not None)
print("QTY SELF-CHECK (stock == auxqty number, where present):", qty_ok)
