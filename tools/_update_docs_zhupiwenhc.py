# -*- coding: utf-8 -*-
"""更新 CLAUDE.md / 11-17 日志 / MEMORY.md（各自换行风格：LF / LF / CRLF）。"""
import io

# ---- 1. CLAUDE.md: 1,632 -> 1,666 (LF) ----
p = 'CLAUDE.md'
s = io.open(p, encoding='utf-8', newline='').read()
old = '2026-11-17 为 1,632 条'
new = '2026-11-17 为 1,668 条'
assert s.count(old) == 1, 'CLAUDE.md snapshot needle count != 1: %d' % s.count(old)
s = s.replace(old, new, 1)
with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write(s)
print('CLAUDE.md snapshot 1,632 -> 1,668 OK')

# ---- 2. 11-17 日志：插入批次（最新在前）+ 三页零变化说明 (LF) ----
p = '.workbuddy/memory/2026-11-17.md'
s = io.open(p, encoding='utf-8', newline='').read()
anchor = '### PVC胶片(74) 按截图插入 27 条商品'
assert s.count(anchor) == 1, 'log anchor count != 1'
batch = (
    '### 猪皮纹HC(83) 按截图插入 36 条商品\n'
    '- 分类：`猪皮纹HC`（`id=83` / `category_code=0702` / `parent_id=8` / 路径 商品→特材类→猪皮纹HC）；插入前 0 行，插入后 36 行。\n'
    '- 备份：`D:\\BAK\\worklog_20261117_212759.db`（25,382,912 B）；FK=OFF 单事务 `affected=36`；`product` 1632 → 1668。\n'
    '- 清单（截图行序 070201..070236 顺排）：品名全 `HC 猪皮纹特软`（HC 后一个半角空格）；规格每 5 行一组 `0.6/0.8/1.0/1.2/1.4`：行1-5 `米白060#`、行6-10 `黑色#`、行11-15 `071#`、行16-20 `070#`、行21-25 `055#`、行26-30 `057#`、行31-35 `杏色014#`、行36 `红棕色059#`。\n'
    '- **16 行有数量**（行1 13/13码、行2 14/14码、行6 21.5/21.5码、行7 5.5/5.5码、行8 2/2码、行9 7/7码、行10 36.5/36.5码、行13 6/6码、行14 21.5/21.5码、行23 35/35码、行28 19/19码、行29 8/8码、行32 24.5/24.5码、行33 12.5/12.5码、行34 18.5/18.5码、行36 73/73码），其余 20 行 NULL。条码/售价(****)/成本价/换算率全 NULL，`status=1`，`product_id` 1954..1989。\n'
    '- 识读硬证据：\n'
    '  - 编号同截图点阵模板 36/36 全对（dice=1.0000）；品名墨迹组 (278-288)=HC + 5 汉字，半角空格定死。\n'
    '  - ★**规格分隔符是 `#`（0x23）不是 `H`**：点阵 `.#.#./#####` 8x5/22 墨，与品名 H 点阵 dice 仅 0.6829 —— 缩略图极易看错。库内 HA 节点同类命名（`米白060#-0.6`/`红棕色059#-0.6`）二次佐证。\n'
    '  - 颜色「米白/黑色/杏色/红棕色」逐字 simsun dice=1.0000；规格码 `055`/`057`（★非 065/067）、`071`/`070`、`014`/`059` 逐格 dice=1.0000；小数点前后两位 36/36 全对。\n'
    '  - 基本单位「码」、辅助单位「1码」点阵 dice=1.0000；库存小数 `21.5/5.5/36.5/24.5/12.5/18.5` 由单点墨迹定位。\n'
    '- 复核：`product` ADDED=36 / REMOVED=0 / CHANGED=0；`product_categories` 一行未动；编号 1668/1668 唯一；`integrity_check=ok`；FK 违规仍为既存 5 条；九张关联表行数全一致；三页历史单据回填改善 0 / 变差 0（本批品名零命中）；5050 双页探活 200。\n'
    '- 脚本：`tools/_zhupiwenhc_data.py` / `_precheck_zhupiwenhc.py` / `_insert_zhupiwenhc_from_image.py` / `_verify_zhupiwenhc.py` / `_ocr_zhupiwenhc{,2,3,4}.py`；裁剪证据 `tools/_crops_20261117_zhupiwenhc/`。\n'
    '- 未修项照旧：悬空 FK 导致页面新增/删除商品仍坏（本批走 FK=OFF 一次性连接）、`created_at` UTC/localtime 差异、5 条历史 FK 孤儿。\n\n'
)
s = s.replace(anchor, batch + anchor, 1)
# 三页章节零变化说明（插到 21:11 PVC 那条之后）
three = '> 21:11 PVC胶片(74) 27 条为纯 `product` 数据增量，三页模板 / 蓝图 / JS / schema 一行未动，功能变化为零。'
assert s.count(three) == 1, 'three-page anchor count != 1'
s = s.replace(three, three + '\n\n> 21:28 猪皮纹HC(83) 36 条同为纯 `product` 数据增量，三页模板 / 蓝图 / JS / schema 一行未动，功能变化为零。', 1)
with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write(s)
print('11-17 日志：批次 + 三页零变化说明 OK')

# ---- 3. MEMORY.md: 防错索引追加一条 (CRLF) ----
p = '.workbuddy/memory/MEMORY.md'
b = io.open(p, encoding='utf-8', newline='').read()
marker = '## 用户偏好'
assert b.count(marker) == 1, 'MEMORY.md marker count != 1'
note = (
    '- **规格分隔符 `#` vs `H` 必须点阵定死（2026-11-17 猪皮纹HC 批次）**：截图缩略图上 `米白060#-0.6`/`黑色#-0.8` 的 `#` 极易看成 `H`，但点阵是 `.#.#./.#.#./#####/...`（8x5/22 墨），与同截图品名 `HC` 的 `H` 点阵 dice 仅 0.6829。**同截图内字符互证**（`#` vs `H`）比整串 simsun 渲染可靠；库内 HA 节点同类命名 `米白060#-0.6`/`红棕色059#-0.6` 可作二次佐证。同理「055/057」用同截图编号列数字模板逐格 dice=1.0000 定死，非 065/067；颜色汉字「米白/黑色/杏色/红棕色」逐字 simsun dice=1.0000。\n'
)
b = b.replace(marker, note + '\n' + marker, 1)
# 规范化为纯 CRLF
b = b.replace('\r\n', '\n').replace('\n', '\r\n')
with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write(b)
print('MEMORY.md 防错索引 OK')

# ---- 4. 换行风格自检 ----
for f in ['CLAUDE.md', '.workbuddy/memory/MEMORY.md', '.workbuddy/memory/2026-11-17.md']:
    raw = open(f, 'rb').read()
    crlf = raw.count(b'\r\n')
    lf = raw.count(b'\n') - crlf
    print(f, '| CRLF', crlf, '| LF-only', lf)
