# -*- coding: utf-8 -*-
"""补强带批次文档更新：CLAUDE.md 条数快照、当日日志、MEMORY.md 防错索引。

换行风格严格遵守：CLAUDE.md / 日志 = LF；MEMORY.md = CRLF。
"""
import os

ROOT = r'D:\WORKLOG-APP'


def write_lf(path, text):
    with open(path, 'wb') as f:
        f.write(text.replace('\r\n', '\n').replace('\r', '\n').encode('utf-8'))


def write_crlf(path, text):
    with open(path, 'wb') as f:
        f.write(text.replace('\r\n', '\n').replace('\r', '\n').replace('\n', '\r\n').encode('utf-8'))


# ---- 1. CLAUDE.md：1,600 -> 1,605 ----
p = os.path.join(ROOT, 'CLAUDE.md')
s = open(p, encoding='utf-8').read()
old = '- `/products` 产品管理（`product` 表，2026-11-16 为 1,600 条）'
new = '- `/products` 产品管理（`product` 表，2026-11-17 为 1,605 条）'
assert s.count(old) == 1, 'CLAUDE.md 条数快照定位不唯一'
s = s.replace(old, new)
write_lf(p, s)
print('CLAUDE.md updated:', old, '->', new)

# ---- 2. 当日日志（新建 2026-11-17.md，LF）----
log_path = os.path.join(ROOT, '.workbuddy', 'memory', '2026-11-17.md')
log = '''# 2026-11-17 工作日志

## 商品档案批量维护

### 补强带(53) 按截图插入 5 条商品
- 分类：`补强带`（`id=53` / `category_code=0320` / `parent_id=4`）；插入前 0 行，插入后 5 行。
- 备份：`D:\\BAK\\worklog_20261117_141729.db`（25,231,360 B）；FK=OFF 单事务 `affected=5`；`product` 1600 → 1605。
- 清单（按截图行序，编号乱序按图原样）：
  1. `032001` 补强带 / `12mm黑色` / `12mm*7y*180r黑色` / 件 / `1件`
  2. `032003` 补强带 / `15mm黑色` / `12mm*7y*180r黑色` / 件 / `1件`
  3. `032004` 补强带 / `18mm黑色` / `12mm*7y*180r黑色` / 件 / `1件`
  4. `032005` 补强带 / `21mm黑色` / `12mm*7y*180r黑色` / 件 / `1件`
  5. `032002` 补强带 / `24mm黑色` / `24mm*7y*110r黑色` / 件 / `1件`
  库存 / 辅助数量 / 条码 / 售价 / 成本价 / 换算率全 NULL，`status=1`，`product_id` 1922..1926。
- 识读硬证据：
  - 编号同截图点阵模板 OCR 30/30 全对；前缀 `0320` 与分类码一致。
  - **规格行3 是 `18mm`（非 16）**：第 2 位双圈 8 点阵与型号 `180` 的 8 逐像素 `dice=1.0000`，与 `110` 的 1 `dice=0.5000`。
  - **型号 `180r` / `110r`（非 190g / 108g）**：行1-4 型号 14 格逐格互证全 `1.0000`；`180` 的 0、`110` 的 0 与编号列 0 模板 `dice=1.0000`；行5 百位 1 与编号 1 模板 `1.0000`；末位 `r` 无下伸（排除 g/y），5 行同位置全 `1.0000`。
  - 库存/辅助数量 5 行墨迹投影全 0 → 双 NULL；基本条码全 0；售价全 **** 脱敏。
- 复核：`product` ADDED=5 / REMOVED=0 / CHANGED=0；`product_categories` 一行未动；编号 1605/1605 唯一；`integrity_check=ok`；FK 违规仍为既存 5 条；九张关联表行数全一致；三页历史单据回填改善 0 / 变差 0（本批品名零命中）；5050 双页探活 200。
- 脚本：`tools/_buqiangdai_data.py` / `_precheck_buqiangdai.py` / `_insert_buqiangdai_from_image.py` / `_verify_buqiangdai.py` / `_ocr_buqiangdai_grid.py` / `_ocr_buqiangdai_cross.py`；裁剪证据 `tools/_crops_20261117_buqiangdai/`。
- 未修项照旧：悬空 FK 导致页面新增/删除商品仍坏（本批走 FK=OFF 一次性连接）、`created_at` UTC/localtime 差异、5 条历史 FK 孤儿。

### 出货 / 入库 / 装柜三页
- 今日核心功能变化 = 零（三页模板 / 蓝图 / JS / schema 一行未动，本批仅 `product` 数据增量）。

'''
write_lf(log_path, log)
print('log written:', log_path)

# ---- 3. MEMORY.md：追加识读防错索引（CRLF）----
p = os.path.join(ROOT, '.workbuddy', 'memory', 'MEMORY.md')
s = open(p, encoding='utf-8', newline='').read()
anchor = '\n## 用户偏好'
note = '''
- **型号末字母与「规格/型号首数字不一致」照样按图原样（2026-11-17 补强带批次）**：型号 `12mm*7y*180r黑色` 的 `r` 无下伸（排除 g/y），点阵 `(5,5)/11` 墨点，5 行同位置逐格 `dice=1.0000`；**simsun 整串渲染对 ASCII 仍有约 1px 宽差，会把 `180` 误判成 `152`、`110` 误判成 `112`**，一律改回「同截图编号列 0/1/2/3/4/5 点阵模板逐格 OCR + 跨单元格同一字符互证」。规格行3 `18mm` 的 8 与型号 `180` 的 8 逐像素 `dice=1.0000`、`110` 的 1 仅 `0.5000`，据此定死不是 `16mm`。编号按行号乱序 `032001/032003/032004/032005/032002`（行5 是 002），30/30 模板全对，按集合写入不排序。规格 `18/21mm` 与型号首位 `12mm` 不一致是源表原样，不擅自统一。'''
assert s.count(anchor) == 1, 'MEMORY.md 锚点定位不唯一'
s = s.replace(anchor, '\n' + note + anchor)
write_crlf(p, s)
print('MEMORY.md updated (CRLF preserved)')

# ---- 4. 换行风格自检 ----
for f in ('CLAUDE.md', '.workbuddy/memory/2026-11-17.md', '.workbuddy/memory/MEMORY.md'):
    b = open(os.path.join(ROOT, f), 'rb').read()
    crlf = b.count(b'\r\n')
    lf = b.count(b'\n') - crlf
    print('STYLE', f, 'CRLF', crlf, 'LF-only', lf)
