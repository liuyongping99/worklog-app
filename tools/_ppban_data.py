# -*- coding: utf-8 -*-
"""PP板(cat=73) 增量插入共享数据源：截图行 1..30 共 30 条。

Source: clipboard-2026-11-16T02-59-06-810Z-ab20fac5.png (1317x614)
识读：tools/_grid_ppban_probe.py（水平线 33,52,71,...,603 = 30 行 x 19px，
      表头 y=0..33；垂直线 161/162/165,206/207,288,449,606,723,818,919,
      1020,1143,1244,1305 —— 相比 PE板 整体左移 6px）
      + tools/_grid_ppban.py（A_left / B_qty / C_units 四组无重叠拼接 + 每格 24x
        + E_price_all_10x 售价全行 + Z_full_2x / tree_12x / Z_bottom / Z_row31）
      + tools/_font_match_ppban.py（品名括号全/半角：宋体 size=12 渲染比对）
      + tools/_zoom2_ppban.py（型号字符串候选比对 + 关键单格 30x）
      + tools/_classify_ppban_cells.py（30 行 name/model 墨迹簇机器化分类）
      + Z_bottom_12x / Z_row31_left_30x：第 30 行下方无第 31 行数据 -> 有效 30 行。
      + tree_12x：高亮节点「塑料类 → PP板」（上邻 PE板，下邻 PVC胶片/胶骨）。

⚠️ 本次是「加入」= 纯增量插入，不删除任何现有行。
   节点 73 插入前 0 条商品；30 个编号 060201..060230 全库零占用（只读预检实测）。
   库内其它分类亦无同名「PP板」商品。

节点：id=73 / code=0602 / parent=7(塑料类) / parent=1(商品) / level=3，无子节点。
      分类 code 0602 与商品编号 0602xx 前缀一致。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit（完整字符串，不拆 conversion_rate）,
  库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

按图原样的关键点（不擅自修正 / 不减字 / 不统一写法）：
  - ⚠️ 编号乱序按图保留：行 24=060224、25=060226、26=060225、27=060227、
      28=060229、29=060228、30=060230（E_price_all_10x + W25/W26_code_30x 确认）。
      排序后仍是 060201..060230 连续 30 个，无缺号无重复。
  - ⚠️ 品名括号两种写法并存，机器化墨迹簇 + 宋体 size=12 渲染逐坐标吻合：
      'PP板(片装)' 半角括号 0x28/0x29（行 1-16、21-23，共 19 行）；
      'PP板（冲板）' 全角括号 0xff08/0xff09（行 24-30，共 7 行）；
      'PP板' 无括号（行 17-20，共 4 行）。
      全角候选 clusters 与实测 ROW24 完全一致：
      [(0,4),(6,10),(12,22),(30,32),(36,38),(40,46),(48,58),(62,64)]。
  - ⚠️ 型号共用字符串 '0.914米*1.2米'（行 1-16、21-23，共 19 行）：
      0.914 后是汉字「米」，再半角星号 * (0x2a)，再 1.2米；
      宋体 size=12 渲染 err=9（次优候选 0.914米×1.2米 err=36、
      0.914*1.2米 err=147）-> 定死，不是乘号也不是省略「米」。
  - 行 17 型号 '0.6'；行 18 型号 '1'（W18_model_30x 确认，不是 1.0，
      而规格是 '1.0'）—— 规格与型号不一致，按图不统一。
  - 行 19/20 型号 '0.8白色' / '1.0白色'（与规格相同）。
  - 行 21/22 规格 '0.8A级' / '0.6A级'；行 23 规格 '0.6环保片装'
      （W23_spec_30x 确认，不是「0.6保片装」）。
  - 行 24-30 型号整列空白 -> NULL（_classify 机器确认墨迹宽度 0）。
  - 基本单位三种：'张'（行 1-16、21-23）、'kg'（行 17-20、26-30）、
      '件'（行 24-25，W24_base_30x 确认是「件」不是「张」）。
  - 辅助单位四种：'1张'、'1支=50kg'（行 17-20，W17_aux_30x 确认 kg 小写）、
      '1件'（行 24-25）、'1kg'（行 26-30）。
  - 行 6 库存 21.091 / 辅助数量 '21.091张'（W06_stock / W06_auxqty_30x 确认）。
  - 行 18 辅助数量 '1支'（不带 kg）；行 17 '5kg'、行 19 '6.5kg'、行 20 '31.85kg'。
  - 基本条码 30 行全空白 -> NULL；预设售价 30 行全 '****' -> NULL。
  - 库存/辅助数量双 NULL 共 12 行：7、9、21..30。

算术防错（18/18 可校验行通过）：
  辅助单位 '1张' -> 库存 = 辅助数量去掉「张」后的数值（1:1）：
    228/123/165/701/53/21.091/8/223/18/13/192/46/10/4 —— 14 行。
  辅助单位 '1支=50kg' -> 库存 = 支数×50 + 散kg：
    5=5kg, 50=1支, 6.5=6.5kg, 31.85=31.85kg —— 4 行。
"""

CATEGORY_ID = 73
CATEGORY_NAME = 'PP板'
CATEGORY_CODE = '0602'

SHARED_MODEL = '0.914米*1.2米'
NAME_PIAN = 'PP板(片装)'        # 半角括号
NAME_CHONG = 'PP板（冲板）'     # 全角括号
NAME_PLAIN = 'PP板'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '060201', NAME_PIAN,  '0.4黑色',      SHARED_MODEL,  '张',  '1张',       228,     '228张'),
    (2,  '060202', NAME_PIAN,  '0.6黑色',      SHARED_MODEL,  '张',  '1张',       123,     '123张'),
    (3,  '060203', NAME_PIAN,  '0.8黑色',      SHARED_MODEL,  '张',  '1张',       165,     '165张'),
    (4,  '060204', NAME_PIAN,  '1.0黑色',      SHARED_MODEL,  '张',  '1张',       701,     '701张'),
    (5,  '060205', NAME_PIAN,  '1.2黑色',      SHARED_MODEL,  '张',  '1张',       53,      '53张'),
    (6,  '060206', NAME_PIAN,  '1.5黑色',      SHARED_MODEL,  '张',  '1张',       21.091,  '21.091张'),
    (7,  '060207', NAME_PIAN,  '1.6黑色',      SHARED_MODEL,  '张',  '1张',       None,    None),
    (8,  '060208', NAME_PIAN,  '2.0黑色',      SHARED_MODEL,  '张',  '1张',       8,       '8张'),
    (9,  '060209', NAME_PIAN,  '3.0黑色',      SHARED_MODEL,  '张',  '1张',       None,    None),
    (10, '060210', NAME_PIAN,  '0.4白色',      SHARED_MODEL,  '张',  '1张',       223,     '223张'),
    (11, '060211', NAME_PIAN,  '0.6白色',      SHARED_MODEL,  '张',  '1张',       18,      '18张'),
    (12, '060212', NAME_PIAN,  '0.8白色',      SHARED_MODEL,  '张',  '1张',       13,      '13张'),
    (13, '060213', NAME_PIAN,  '1.0白色',      SHARED_MODEL,  '张',  '1张',       192,     '192张'),
    (14, '060214', NAME_PIAN,  '1.2白色',      SHARED_MODEL,  '张',  '1张',       46,      '46张'),
    (15, '060215', NAME_PIAN,  '1.5白色',      SHARED_MODEL,  '张',  '1张',       10,      '10张'),
    (16, '060216', NAME_PIAN,  '2.0白色',      SHARED_MODEL,  '张',  '1张',       4,       '4张'),
    (17, '060217', NAME_PLAIN, '0.6',          '0.6',         'kg', '1支=50kg',  5,       '5kg'),
    (18, '060218', NAME_PLAIN, '1.0',          '1',           'kg', '1支=50kg',  50,      '1支'),
    (19, '060219', NAME_PLAIN, '0.8白色',      '0.8白色',     'kg', '1支=50kg',  6.5,     '6.5kg'),
    (20, '060220', NAME_PLAIN, '1.0白色',      '1.0白色',     'kg', '1支=50kg',  31.85,   '31.85kg'),
    (21, '060221', NAME_PIAN,  '0.8A级',       SHARED_MODEL,  '张',  '1张',       None,    None),
    (22, '060222', NAME_PIAN,  '0.6A级',       SHARED_MODEL,  '张',  '1张',       None,    None),
    (23, '060223', NAME_PIAN,  '0.6环保片装',  SHARED_MODEL,  '张',  '1张',       None,    None),
    (24, '060224', NAME_CHONG, '1.0白色',      None,          '件',  '1件',       None,    None),
    (25, '060226', NAME_CHONG, '0.8白色',      None,          '件',  '1件',       None,    None),
    (26, '060225', NAME_CHONG, '0.6黑色',      None,          'kg',  '1kg',       None,    None),
    (27, '060227', NAME_CHONG, '0.8黑色',      None,          'kg',  '1kg',       None,    None),
    (28, '060229', NAME_CHONG, '1.0黑色',      None,          'kg',  '1kg',       None,    None),
    (29, '060228', NAME_CHONG, '1.2黑色',      None,          'kg',  '1kg',       None,    None),
    (30, '060230', NAME_CHONG, '2.0黑色',      None,          'kg',  '1kg',       None,    None),
]

BASELINE_TOTAL = 1504          # 插入前 product 总行数
EXPECTED_TOTAL = 1534          # +30
