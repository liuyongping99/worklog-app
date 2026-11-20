# -*- coding: utf-8 -*-
"""白胶(cat=42) 增量插入共享数据源：截图行 1..2 共 2 条。

Source: clipboard-2026-11-16T04-15-21-546Z-b3afff33.png (1311x350)
识读：tools/_grid_baijiao_probe.py（水平线 3 / 36 / 55 / 74 = 表头 + 2 行 x 19px；
      垂直线 155/156/159, 200/201, 282, 443, 600, 717, 812, 913,
      1014, 1137, 1238, 1299）
      + tools/_grid_baijiao.py（A_left / B_qty / C_units / E_price 四组无重叠拼接
        + V01/V02_code_30x 单格 30x + V01_aux_30x + Z_full_2x / tree_12x
        + Z_bottom_12x / Z_row3_left_30x：第 2 行下方无第 3 行数据）
      + tree_12x：高亮节点「胶粘类 → 白胶」（上邻接枝胶、下邻电油，红旗+蓝底）。

⚠️ 用户明确更正：截图商品编号前缀是 **0305**，不是 0306。
   30x 单格特写确认 030501 / 030502；分类 code=0305 与编号前缀一致。
   0306 前缀属于「电油」(cat=43) 上一批插入的 030601/030602，两批互不冲突。

⚠️ 本次是「图中商品明细插入」= 纯增量插入，不删除任何现有行。
   节点 42 插入前 0 条商品；2 个编号 030501/030502 全库零占用（只读预检实测）。

节点：id=42 / code=0305 / parent=4(胶粘类) / parent=1(商品) / level=3，无子节点。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit（完整字符串，不拆 conversion_rate）,
  库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

按图原样的关键点（不擅自修正 / 不减字 / 不统一写法）：
  - 两行品名都是「原胶」（库内此前无任何含「原胶」的商品）。
  - 规格与型号完全相同：行 1 '10kg' / '10kg'，行 2 '200kg' / '200kg'，
    kg 小写、无空格（A_left_all_10x / C_units_all_14x 确认）。
  - 基本单位两行都是「桶」；基本条码两行空白 -> NULL。
  - 辅助单位：行 1 '1桶=10kg'（半角等号 0x3d，小写 kg，无空格，V01_aux_30x 确认）；
    行 2 '1桶'。两者不统一，按图保留。
  - 库存 / 辅助数量：行 1 = 14 / '14桶'；行 2 两格空白 -> 双 NULL。
  - 预设售价两行全 '****' -> NULL。

算术口径说明（与 PE板 批次不同，不做 kg 换算断言）：
  本表「库存数量」以基本单位「桶」计，行 1 辅助数量 '14桶' 与库存 14 一一对应
  （14 = 14 桶，1/1 自洽）；辅助单位里的 '=10kg' 是桶->kg 的单位换算说明，
  不参与本批库存口径。与上一批「电油」(1桶 / 29 / '29桶') 同口径。
  不擅自把 14 改成 140，也不改辅助单位字符串。
"""

CATEGORY_ID = 42
CATEGORY_NAME = '白胶'
CATEGORY_CODE = '0305'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '030501', '原胶', '10kg',  '10kg',  '桶', '1桶=10kg', 14,   '14桶'),
    (2, '030502', '原胶', '200kg', '200kg', '桶', '1桶',      None, None),
]

BASELINE_TOTAL = 1534          # 插入前 product 总行数
EXPECTED_TOTAL = 1536          # +2
