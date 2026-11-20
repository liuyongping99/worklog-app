# -*- coding: utf-8 -*-
"""伟明(cat=44) 增量插入共享数据源：截图行 1..2 共 2 条。

Source: clipboard-2026-11-16T05-01-07-988Z-d586d8a4.png (1321x498)
识读：tools/_grid_weiming_probe.py（水平线 3 / 36 / 55 / 74 = 表头 + 2 行 x 19px；
      垂直线 161/162/165, 206/207, 288, 449, 606, 723, 818, 919,
      1020, 1143, 1244, 1305 —— 相比白胶批次整体右移 6px，没照抄旧边界）
      + tools/_grid_weiming.py（A_left / B_qty / C_units / E_price 四组无重叠拼接
        + 15 个 30x 单格 + Z_full_2x / tree_12x / Z_bottom_12x）
      + V01/V02_code_30x：编号 **030701 / 030702**（前缀 0307，不是 0305/0306）
      + Z_bottom_12x：第 2 行下方无第 3 行数据
      + tree_12x：高亮节点「胶粘类 → 伟明」（上邻电油、下邻衣车油，红旗+蓝底）。

⚠️ 本次是「加入到」= 纯增量插入，不删除任何现有行。
   节点 44 插入前 0 条商品；0307 前缀全库零占用、2 个编号零冲突
   （只读预检实测）。分类 code=0307 与商品编号前缀一致。

节点：id=44 / code=0307 / parent=4(胶粘类) / parent=1(商品) / level=3，无子节点。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit（完整字符串，不拆 conversion_rate）,
  库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

按图原样的关键点（不擅自修正 / 不减字 / 不统一写法）：
  - 两行品名都是「伟明」（库内此前无任何含「伟明」的商品）。
  - ⚠️ 规格与型号**完全不同**：规格是纯数字 '806' / '477'（V01/V02_spec_30x
    单格确认，无单位、无前后缀）；型号是 '13kg' / '10kg'（小写 kg、无空格，
    V01/V02_model_30x 确认）。不把两列合并、不给规格补 kg。
  - 基本单位两行都是「桶」；基本条码两行空白 -> NULL。
  - 辅助单位两行都是 '1桶'（C_units_all_14x 确认）。
  - 库存 / 辅助数量：行 1 = 17 / '17桶'；行 2 = 19 / '19桶'（两行都有值，
    本批无双 NULL 行）。
  - 预设售价两行全 '****' -> NULL。

算术口径：'1桶' -> 库存 = 辅助数量的桶数（17=17桶、19=19桶），
  与上一批「电油」「白胶」同口径；2/2 可校验行自洽。
"""

CATEGORY_ID = 44
CATEGORY_NAME = '伟明'
CATEGORY_CODE = '0307'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '030701', '伟明', '806', '13kg', '桶', '1桶', 17, '17桶'),
    (2, '030702', '伟明', '477', '10kg', '桶', '1桶', 19, '19桶'),
]

BASELINE_TOTAL = 1536          # 插入前 product 总行数
EXPECTED_TOTAL = 1538          # +2
