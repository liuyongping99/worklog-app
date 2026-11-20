# -*- coding: utf-8 -*-
"""衣车油(cat=45) 增量插入共享数据源：截图行 1..3 共 3 条。

Source: clipboard-2026-11-16T05-14-47-364Z-17512b24.png (1336x529)
识读：tools/_grid_yicheyou_probe.py（水平线 8 / 31 / 50 / 69 / 88 = 表头 + 3 行 x 19px；
      垂直线 156/160, 202, 283, 444, 601, 718, 813, 914, 1015, 1138,
      1239, 1300 —— 相比伟明批次整体左移 5px，没照抄旧边界）
      + tools/_grid_yicheyou.py（A_left / B_qty / C_units / E_price 四组无重叠拼接
        + 30 个 30x 单格 + Z_full_2x / tree_12x / Z_bottom_12x）
      + V01/V02/V03_code_30x：编号 **030801 / 030802 / 030803**（前缀 0308）
      + F_rows_qty_20x / F_rows_spec_16x：只含数据行的紧凑二次拼接
      + Z_row4_left_30x：第 3 行下方无第 4 行数据
      + tree_12x：高亮节点「胶粘类 → 衣车油」（上邻伟明、下邻七B水，红旗+蓝底）。

⚠️ 本次是「加入到」= 纯增量插入，不删除任何现有行。
   节点 45 插入前 0 条商品；0308 前缀全库零占用、3 个编号零冲突
   （只读预检实测）。分类 code=0308 与商品编号前缀一致。

节点：id=45 / code=0308 / parent=4(胶粘类) / parent=1(商品) / level=3，无子节点。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit（完整字符串，不拆 conversion_rate）,
  库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

按图原样的关键点（不擅自修正 / 不减字 / 不统一写法）：
  - 三行品名都是「衣车油」（库内此前无任何含「衣车油」的商品）。
  - ⚠️ 规格与型号**三行完全相同**（与伟明批次「规格/型号不同」相反）：
    '6kg'/'6kg'、'170kg'/'170kg'、'20kg'/'20kg'。小写 kg、无空格。
    两列照录，不合并、不改写。
  - 基本单位三行都是「桶」；基本条码三行空白 -> NULL。
  - 辅助单位三行都是 '1桶'（C_units_all_14x 确认）。
  - ⚠️ 库存 / 辅助数量：只有**行 1** 有值 = 14 / '14桶'；
    行 2（蓝色高亮行）与行 3 都是双 NULL。
    ★ 缩略全图看起来 14 在蓝色第 2 行，是视觉错位。三重硬证据定死在第 1 行：
      ① F_rows_qty_20x 紧凑拼接（行号1 旁就是 14/14桶，行号2 蓝底全空）
      ② V01/V02/V03_stock_30x + auxqty_30x 单格（只有 V01 有墨迹）
      ③ 像素投影：库存/辅助数量列深色墨迹只在 y=35..46（行1 区间 31..50），
         蓝色高亮在 y=51..68（行2 区间 50..69），两者不重叠。
  - 预设售价三行全 '****' -> NULL。

算术口径：'1桶' -> 库存 = 辅助数量的桶数（14=14桶），
  与「电油」「白胶」「伟明」批次同口径；1/1 可校验行自洽，2 行双 NULL。
"""

CATEGORY_ID = 45
CATEGORY_NAME = '衣车油'
CATEGORY_CODE = '0308'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '030801', '衣车油', '6kg', '6kg', '桶', '1桶', 14, '14桶'),
    (2, '030802', '衣车油', '170kg', '170kg', '桶', '1桶', None, None),
    (3, '030803', '衣车油', '20kg', '20kg', '桶', '1桶', None, None),
]

BASELINE_TOTAL = 1538          # 插入前 product 总行数
EXPECTED_TOTAL = 1541          # +3
