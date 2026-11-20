# -*- coding: utf-8 -*-
"""更新 CLAUDE.md / 11-17 日志 / MEMORY.md：PVC胶片批次归档。保持各自换行风格。"""
import io

# ---- 1. CLAUDE.md (LF) : 1,605 -> 1,632 ----
p = 'CLAUDE.md'
s = open(p, encoding='utf-8', newline='').read()
old = '- `/products` 产品管理（`product` 表，2026-11-17 为 1,605 条）'
new = '- `/products` 产品管理（`product` 表，2026-11-17 为 1,632 条）'
assert s.count(old) == 1, 'CLAUDE.md snapshot needle count != 1'
s = s.replace(old, new)
with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write(s)
print('CLAUDE.md snapshot -> 1,632')

# ---- 2. 11-17 日志 (LF) : 在 ### 补强带 前插入 PVC胶片节 ----
p = '.workbuddy/memory/2026-11-17.md'
s = open(p, encoding='utf-8', newline='').read()
anchor = '### 补强带(53) 按截图插入 5 条商品'
assert s.count(anchor) == 1, 'log anchor count != 1'
block = '''### PVC胶片(74) 按截图插入 27 条商品
- 分类：`PVC胶片`（`id=74` / `category_code=0603` / `parent_id=7` / 路径 商品→塑料类→PVC胶片）；插入前 0 行，插入后 27 行。
- 备份：`D:\\BAK\\worklog_20261117_211122.db`（25,378,816 B）；FK=OFF 单事务 `affected=27`；`product` 1605 → 1632。
- 清单（按截图行序；编号乱序按图原样：行15=060326、行26=060327、行27=060325）：纯数字 `0.3/0.4/0.5/0.6/0.7/0.8/0.9/1.0/1.2/1.5`（行1-10）；A级 `0.6/0.4/0.8/1.0/1.2A级`（行11-15）；透明 `0.2/0.3/0.4/0.5/0.6/0.8/1.0/1.2/1.5/0.3/0.2透明`（行16-26）；哑白 `0.8哑白`（行27）。品名行1-23/27=`PVC胶片`、行24-26=`PET 透明片`；基本单位全「张」、辅助单位全「1张」。
- **只行4 `060304` 有数量**：库存 `12` / 辅助数量 `129张`；其余 26 行库存/辅助数量 NULL。条码/售价(****)/成本价/换算率全 NULL，`status=1`，`product_id` 1927..1953。
- 识读硬证据：
  - 编号同截图点阵模板 0-9 逐格 OCR 27/27 全对（每位 dice=1.0000），前缀 `0603` 与分类码一致。
  - 规格数字 27/27 逐格 dice=1.0000；尾字「白」vs simsun dice=1.0000（非百/自）；「级」dice=1.0000。
  - **行8 型号只有 `1`（规格 1.0）**：x>608 各阈值墨迹全 0，36x 放大确认单个 1 —— 与其余「型号=规格」规律不同，按图原样。
  - **行25 型号 `无膜91.5×122cm`**（PET 透明片那行）：36x 放大逐字确认「无膜」非「无牌」，×为乘号。
  - **行27 规格/型号 `0.8哑白`**：尾字点阵 43 墨点 vs simsun `白` dice=1.0000。
  - 基本单位「张」、辅助单位「1张」点阵 vs simsun dice=1.0000（非辆/件）；蓝色高亮=行1（选中态非数量）。
- 复核：`product` ADDED=27 / REMOVED=0 / CHANGED=0；`product_categories` 一行未动；编号 1632/1632 唯一；`integrity_check=ok`；FK 违规仍为既存 5 条；九张关联表行数全一致；三页历史单据回填改善 0 / 变差 0（本批品名零命中）；5050 双页探活 200。
- 脚本：`tools/_pvcjiao_data.py` / `_precheck_pvcjiao.py` / `_insert_pvcjiao_from_image.py` / `_verify_pvcjiao.py` / `_ocr_pvcjiao_code.py` / `_spec.py` / `_model.py`；裁剪证据 `tools/_crops_20261117_pvcjiao/`。
- 未修项照旧：悬空 FK 导致页面新增/删除商品仍坏（本批走 FK=OFF 一次性连接）、`created_at` UTC/localtime 差异、5 条历史 FK 孤儿。

'''
s = s.replace(anchor, block + anchor)
with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write(s)
print('11-17 log: PVC胶片 section inserted')

# ---- 3. MEMORY.md (CRLF) : 防错索引追加一条 ----
p = '.workbuddy/memory/MEMORY.md'
raw = open(p, 'rb').read().decode('utf-8')
lines = raw.split('\r\n')
needle = '型号末字母与「规格/型号首数字不一致」照样按图原样'
idx = None
for i, l in enumerate(lines):
    if needle in l:
        idx = i
        break
assert idx is not None, 'MEMORY.md needle not found'
newline = ('- **型号可与规格不同、且可能只有一位（2026-11-17 PVC胶片批次）**：'
           '绝大多数行「型号=规格」，但行8 规格 `1.0` 型号只有 `1`（x>608 各阈值墨迹全 0、36x 确认单个 1），'
           '行25 型号 `无膜91.5×122cm`（「无膜」非「无牌」，36x 逐字确认）；不要按规格推定型号。'
           '数字/尾字仍用同截图点阵模板 + simsun 互证（`白` dice=1.0000 非百/自）。'
           '编号乱序（行15/26/27=060326/060327/060325）按集合写入不排序。')
assert not any('型号可与规格不同' in l for l in lines), 'already inserted'
lines.insert(idx + 1, newline)
with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write('\r\n'.join(lines))
print('MEMORY.md: mistake-proof index appended (CRLF preserved)')
