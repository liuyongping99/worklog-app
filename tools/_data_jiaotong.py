# -*- coding: utf-8 -*-
"""胶通节点截图清单（15 行，全部新增；节点 id=76 / 编码 0605 当前为空）。

用户口语称「胶桶」，库内节点为「胶通」(id=76, code=0605)，
截图编号 0605xx 与编码 0605 吻合、左侧树高亮项位置一致 → 归入该节点。

列映射：序号|商品编号|商品全名|规格|型号|基本单位|基本条码|辅助单位|库存数量|辅助数量|预设售价1
- 编号乱序：第 1 行 060516（末位 6），其余 060502..060515；集合缺 060501、多 060516，按图原样
- 规格 == 型号（逐行相同）；末两行 '10'/'11' 无小数点，其余一位小数 '2.0'..'9.0'
- 基本单位 kg、基本条码空、辅助单位 1kg、库存数量/辅助数量全空、预设售价 ******（脱敏不写）
- 括号全部半角；本批无括号
"""

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "060516", "胶通", "2.0", "2.0", "kg", "1kg", None, None),
    (2, "060502", "胶通", "2.5", "2.5", "kg", "1kg", None, None),
    (3, "060503", "胶通", "3.0", "3.0", "kg", "1kg", None, None),
    (4, "060504", "胶通", "3.5", "3.5", "kg", "1kg", None, None),
    (5, "060505", "胶通", "4.0", "4.0", "kg", "1kg", None, None),
    (6, "060506", "胶通", "4.5", "4.5", "kg", "1kg", None, None),
    (7, "060507", "胶通", "5.0", "5.0", "kg", "1kg", None, None),
    (8, "060508", "胶通", "5.5", "5.5", "kg", "1kg", None, None),
    (9, "060509", "胶通", "6.0", "6.0", "kg", "1kg", None, None),
    (10, "060510", "胶通", "6.5", "6.5", "kg", "1kg", None, None),
    (11, "060511", "胶通", "7.0", "7.0", "kg", "1kg", None, None),
    (12, "060512", "胶通", "8.0", "8.0", "kg", "1kg", None, None),
    (13, "060513", "胶通", "9.0", "9.0", "kg", "1kg", None, None),
    (14, "060514", "胶通", "10", "10", "kg", "1kg", None, None),
    (15, "060515", "胶通", "11", "11", "kg", "1kg", None, None),
]

print("=" * 84)
print("行 编号     品名  规格  型号  基本 辅助 库存 辅数量")
print("=" * 84)
for r in ROWS:
    print("%-2d %-9s %-5s %-5s %-5s %-4s %-4s %-5s %s" %
          (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8]))
print("=" * 84)
codes = [r[1] for r in ROWS]
print("ROWS:", len(ROWS), "UNIQUE CODES:", len(set(codes)))
print("CODE SET:", sorted(codes))
print("FW BRACKET:", all("（" not in x and "）" not in x for r in ROWS for x in (r[2], r[3], r[4])))
print("SPEC==MODEL:", all(r[3] == r[4] for r in ROWS))
print("ALL QTY NULL:", all(r[7] is None and r[8] is None for r in ROWS))
# 编号乱序自检：缺 060501、多 060516
expect_seq = {"0605%02d" % i for i in range(1, 16)}
print("CODE DELTA vs 060501..060515: missing=", sorted(expect_seq - set(codes)),
      "extra=", sorted(set(codes) - expect_seq))
