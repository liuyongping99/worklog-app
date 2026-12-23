# 数据库表与模式说明（`worklog.db`）

> 从 `CLAUDE.md`「## 数据库」节抽离（2026-12-05 抽离，2026-12-23 复核行数）。`CLAUDE.md` 现只留表名速查与链接，本文件是表级详细文档。
>
> **实测口径**（2026-12-23，只读连接）：SQLite / WAL，`user_version=2`；
> **50 张表**（49 张业务表 + 1 张临时表 `_cleanup_safety_2026_07_30`）、**68 个索引**（54 显式 + 14 个 UNIQUE 隐式 autoindex）、**0 个视图**。
> `docs/history/全面体检.md` §39.2 的「48 张表 / 64 索引」是 2026-11-26 历史快照：此后新增了 `utility_patrols` / `utility_patrol_images` 两张表，索引随 UNIQUE 约束增加。
>
> ⚠️ **表行数是活库快照，会随使用漂移** —— 对账/刷新流程（脚本都在 `scratchtools/`，不属主程序引用）：
> 1. `python scratchtools/_compare_database_md.py` —— 只读连接，输出行数 / 表集合 / 字段 / 索引 / source 分布漂移清单
> 2. `python scratchtools/_refresh_database_md_rows.py --apply` —— 按结构定位 + 实测取数写回**本文件**（幂等，可反复跑；先不带 `--apply` 演练看 diff）
> 3. 重跑第 1 步确认 0 漂移，再跑 `python tools/audit_claude_md_section_f.py`
> ⚠️ `scratchtools/_audit_claude_md.py` 只**打印**事实数据、不写文档，且会 `create_app()` 连带触发 `init_db()`（写操作），别当刷新命令用。
> ⚠️ `scratchtools/_sync_database_md_snapshots.py` 是 2026-12-05 的**一次性**脚本（写死旧值 + 命中即断言），数字变了会直接失败 → 刷新请用第 2 步。
> 本文件的行数统一标 2026-12-23 实测值；字段/约束来自 `sqlite_master` + `PRAGMA table_info/index_list/foreign_key_list`。

## 目录

| 域 | 表 |
| --- | --- |
| [1. 订单主链路](#1-订单主链路三套平行订单) | `shipping_orders` / `shipping_records` / `shipping_images`、`inbound_*`、`loading_order_*`（9 张） |
| [2. 摆放图标记](#2-摆放图标记表) | `placement_marks` / `inbound_placement_marks` / `loading_placement_marks`（3 张） |
| [3. 独立点数](#3-独立点数表) | `point_count_sessions` / `point_count_images` / `point_count_marks`（3 张） |
| [4. 商品主数据](#4-商品主数据) | `product` / `product_units` / `product_categories`（产品分类表） / `piece_conversions`（4 张） |
| [5. 库存](#5-库存多仓--入库过账) | `warehouses` / `product_stock` / `stock_ledger` / `stock_postings` / `stock_posting_skips` / `stock_counts` / `stock_count_items`（7 张） |
| [6. 审计与 OCR 事件](#6-审计--ocr-事件) | `audit_log` / `ocr_match_event` / `category_prompts` / `label_bg_color_rules`（4 张） |
| [7. 任务流](#7-任务流表) | `staff` / `vehicles` / `tasks` / `task_items` / `task_images` / `task_events`（6 张） |
| [8. 基础记录与杂项](#8-基础记录与杂项) | 12 张 |
| [9. 水电巡检](#9-水电巡检2026-12-新增) | `utility_patrols` / `utility_patrol_images`（2 张） |
| [10. 临时表](#10-临时表) | `_cleanup_safety_2026_07_30`（1 张） |
| [11. 跨表口径与模式约定](#11-跨表口径与模式约定) | 图片路径 / 定点整数 / 流水只追加 / 文本快照 / YPP 等 |

---

## 1. 订单主链路（三套平行订单）

三套订单结构同构、主键隔离，全部遵循 **订单 → 记录/明细 → 图片** 三层：

| 业务 | 订单头 | 明细 | 图片 |
| --- | --- | --- | --- |
| 出货 | `shipping_orders` | `shipping_records` | `shipping_images` |
| 入库 | `inbound_orders` | `inbound_records` | `inbound_images` |
| 装柜 | `loading_orders` | `loading_order_records` | `loading_order_images` |

2026-12-23 实测：出货 1,541 订单 / 4,354 记录 / 10,780 图片；入库 440 / 1,390 / 1,235；装柜 28 / 138 / 322。

### 通用模式

**订单头**：`id` / `date` / `customer`（入库为 `supplier`）/ `order_num` / `is_locked` / `order_note` / `user_id` / `doc_number` / `img_cols` / `warehouse_id`（入库订单无 `img_cols`，有 `warehouse_id`；三套都有 `warehouse_id`，默认 1 = 芙蓉仓）。

**明细**：`order_pk` → 订单头 `id`；`product_name` / `specification` / `quantity`（**TEXT 类型**，原样保留手写数量）/ `unit` / `remark` / `sort_order` / `verified` / `verified_warnings`（JSON 文本，默认 `'{}'`；红牌是显示态不落库，与这里的 rule_id 体系无关）。
⚠️ 明细存的是 **`(product_name, specification)` 文本快照**，不是 `product_id` —— 改主数据文本不会自动回流，命中率可能变化。

**图片**：`order_pk` → 订单头；`record_pk` 可空 → 明细行；`file_path` 存**绝对路径**（见 [§11.1](#111-图片路径绝对路径)）；`source` 字段统一（见下）；摆放图列直接挂在图片表上。

图片表通用列（三套各 20 列，顺序略有差异）：

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INTEGER PK | |
| `order_pk` | INTEGER NN | → 订单头 `id` |
| `file_path` | TEXT NN | 绝对路径（`upload/...`） |
| `original_name` | TEXT | 原名，默认 `''` |
| `created_at` | TEXT NN | |
| `source` | TEXT NN | `upload` / `ai` / `placement` / `copy_paper_label`，默认 `upload` |
| `record_pk` | INTEGER | 行级图归属明细行 |
| `sort_order` | INTEGER NN | 默认 0 |
| `match_status` / `match_score` / `reason` | TEXT / REAL / TEXT | AI 比对结果 |
| `human_verified` | INTEGER | 人工确认 |
| `match_source` | TEXT | |
| `bg_color` | TEXT | 标签背景色（Pillow 4×4 网格 + 25% 最暗色块） |
| `source_tag` | TEXT | 白名单：备货照 / 装车照 / 归仓照 |
| `circles` | TEXT | 摆放图圈选 JSON |
| `mark_scale` | REAL | 缩放比，默认 1 |
| `loose_count` | INTEGER | 散码，默认 0 |
| `manual_count` | INTEGER | 直接录入的支数 |
| `is_unload` | INTEGER | 卸货标记，默认 0 |

**`source` 实测分布（2026-12-23）**：

| 业务 | upload | placement | ai | copy_paper_label |
| --- | --- | --- | --- | --- |
| 出货 | 5,851 | 3,658 | 1,171 | 100 |
| 入库 | 883 | 28 | 324 | 未接入 |
| 装柜 | 272 | 39 | 11 | 0 |

> 装柜 `copy_paper_label` 仍为 0（2026-10-15 PC + 移动端 UI 已就绪，待真机首次上传后回填非零值）。
> 复核 SQL：`SELECT source, COUNT(*) FROM <images> GROUP BY source`。

### `shipping_orders` — 出货订单头

**行数**：1,541　**模型**：`ShippingOrder`（`models/orders.py`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INTEGER PK | |
| `date` | TEXT NN | 业务日期 |
| `customer` | TEXT NN | 客户 |
| `order_num` | INTEGER NN | 同日同客户内序号，默认 1 |
| `created_at` | TEXT NN | |
| `is_locked` | INTEGER NN | 锁单，默认 0 |
| `img_cols` | INTEGER NN | 图片列数，默认 1 |
| `order_note` / `user_id` / `doc_number` | TEXT / INTEGER / TEXT | 备注、创建人、单号 |
| `warehouse_id` | INTEGER NN | 默认 1 |

**约束**：`UNIQUE(date, customer, order_num)`；隐式 autoindex。
**关联**：1:N → `shipping_records`（`order_pk`）、`shipping_images`（`order_pk`）。

### `shipping_records` — 出货明细

**行数**：4,354　**模型**：`ShippingRecord`
字段：`id` / `order_pk` / `product_name` / `specification` / `quantity`(TEXT) / `unit`(默认 `支`) / `remark` / `created_at` / `sort_order` / `verified` / `verified_warnings`(JSON)。
**索引**：`idx_shipping_records_order_pk`（**非 UNIQUE**，仅加速按单查询）；FK `order_pk → shipping_orders.id`。
**注意**：`remark` 是 YPP 支数/散码与单位提示的源头（`check_remark` / `calc_hint` / `get_ypp` 在 `blueprints/_helpers.py`）。

### `shipping_images` — 出货图片

**行数**：10,780　**模型**：`ShippingImage`
字段：通用图片表 20 列（见上）。
**约束**：FK `order_pk → shipping_orders.id`；索引 `idx_shipping_images_order_pk` / `idx_shipping_images_record_pk`。
**注意**：`source_tag` 白名单三页一致；`copy_paper_label` 是免 AI 比对标签图唯一入口（不做 OCR）。

### `inbound_orders` — 入库订单头

**行数**：440　**模型**：`InboundOrder`
字段：`id` / `date` / `supplier` / `order_num` / `created_at` / `is_locked` / `order_note` / `user_id` / `doc_number` / `img_cols` / `warehouse_id`。
⚠️ 入库订单**没有** `customer`，只有 `supplier`；`date` / `supplier` / `is_locked` 是基本字段。

### `inbound_records` — 入库明细

**行数**：1,390　**模型**：`InboundRecord`
字段同 `shipping_records`（`order_pk` / `product_name` / `specification` / `quantity` / `unit` / `remark` / `sort_order` / `verified` / `verified_warnings`）。
**约束**：FK `order_pk → inbound_orders.id`。

### `inbound_images` — 入库图片

**行数**：1,235　**模型**：`InboundImage`
字段：通用图片表 20 列。
**约束**：FK `order_pk → inbound_orders.id`。
**注意**：入库页尚未接入 `copy_paper_label`（缺端点 + 前端守卫 + 移动端标签按钮）；`placement` 已投入使用。

### `loading_orders` — 装柜订单头

**行数**：28　**模型**：`LoadingOrder`
字段：`id` / `date` / `customer` / `order_num` / `created_at` / `is_locked` / `order_note` / `user_id` / `doc_number` / `img_cols` / `warehouse_id`。
**约束**：`UNIQUE(date, customer, order_num)`；隐式 autoindex。

### `loading_order_records` — 装柜明细

**行数**：138　**模型**：`LoadingOrderRecord`
字段同其他两套明细。
**约束**：FK `order_pk → loading_orders.id`。

### `loading_order_images` — 装柜图片

**行数**：322　**模型**：`LoadingOrderImage`
字段：通用图片表 20 列。
**约束**：FK `order_pk → loading_orders.id`。
**注意**：装卸图 `manual_count` 直接录支数（1–80 支），`is_unload=1` 表示卸货图。

---

## 2. 摆放图标记表

三表结构一致：`id / image_id / seq / x_ratio / y_ratio / mark_r / created_at`，坐标为 **0–1 比例值**（不存像素绝对坐标）。

| 表 | 归属 | 行数 | `image_id` 指向 | 图来源 |
| --- | --- | --- | --- | --- |
| `placement_marks` | 出货摆放图点击标记 | 13,342 | `shipping_images.id` | `shipping_images(source='placement')` |
| `inbound_placement_marks` | 入库摆放图点击标记 | 65 | `inbound_images.id` | `inbound_images(source='placement')` |
| `loading_placement_marks` | 装柜摆放图点击标记 | 0 | `loading_order_images.id` | `loading_order_images(source='placement')` |

> 装柜 0 行标记**不是 bug**：摆放图全部走 `manual_count` 直接录支数，没有点击标记。
>
> 计数点在**图片表**（`is_unload` / `manual_count` / `loose_count` / `mark_scale` / `circles`），不在 marks 表；测 placement 端点必须传 `record_pk` / `order_pk`。

---

## 3. 独立点数表

不挂订单的独立点数会话（2026-08-17 新增）。

### `point_count_sessions` — 点数会话

**行数**：1　**模型**：`PointCountSession`
字段：`id` / `user_id` NN / `title` NN / `expected_count`（可空）/ `unit`（默认 `支`）/ `remark` / `status`（默认 `open`）/ `total_count` NN / `created_at` / `closed_at`。

### `point_count_images` — 会话图片

**行数**：1　**模型**：`PointCountImage`
字段：`id` / `session_id` NN → `point_count_sessions.id` / `file_path` NN / `original_name` / `mark_scale` NN 默认 1 / `loose_count` NN 默认 0 / `sort_order` / `created_at`。

### `point_count_marks` — 图片点击标记

**行数**：14　**模型**：`PointCountMark`
字段：`id` / `image_id` NN → `point_count_images.id` / `seq` NN / `x_ratio` / `y_ratio` / `created_at`。
删除走 `models/point_count.py::_safe_remove_file()` 白名单（见 [§11.1](#111-图片路径绝对路径)）。

---

## 4. 商品主数据

### `product` — 产品档案

**行数**：2,125　**模型**：`Product`（`models/products.py`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `product_id` | INTEGER PK | |
| `product_code` | VARCHAR(50) NN | 唯一编码 |
| `product_name` | VARCHAR(200) NN | 品名 |
| `category_id` | INTEGER NN | → `product_categories.id` |
| `specification` | VARCHAR(100) | 规格 |
| `model` | VARCHAR(100) | 型号 |
| `barcode` | VARCHAR(50) | |
| `cost_price` | INTEGER | |
| `base_unit` / `aux_unit` | VARCHAR(50) | 基本单位 / 辅助单位（`aux_unit` 值形如 `1支=92码`，**不是条码列**） |
| `conversion_rate` / `aux_quantity` | VARCHAR(100) | 换算率 / 辅助数量 |
| `stock_quantity` | INTEGER | **建档时抄的目录图数字**，不是实时库存 |
| `preset_price` | DECIMAL(18,4) | |
| `status` | TINYINT | 默认 1 |
| `created_at` / `updated_at` | DATETIME | 默认 `CURRENT_TIMESTAMP`（UTC，与 `models/_init.py` 的 localtime 不一致，别改） |
| `weight_category_id` | INTEGER | 历史遗留列，全代码库零引用 |

**索引**：`uk_product_code` / `uk_product_name_spec` / `idx_product_category` / `idx_product_wc`；外键 `category_id → product_categories.id`。

⚠️ **悬空外键已消失**：`CLAUDE.md` 踩坑点 30（现 [`关键实现细节.md` §40](关键实现细节.md)）记录过 `weight_category_id → product_weight_categories(id)` 悬空导致 `INSERT INTO product` 报错。2026-12-05 核对生产库 DDL：**该 FK 子句已不存在**，仅保留同名普通列。批量维护仍建议 `PRAGMA foreign_keys=OFF` 单连接（四步 SOP 见 `CLAUDE.md`），但「新增商品必坏」的前提在当前库上已不成立。

**文本快照口径**：三页明细存 `(product_name, specification)` 文本，不存 `product_id`。主数据 2026-11-18 已把品名/规格/型号全角括号一次性转半角，下游三页快照随后同步（44 行），命中率 2871/857/76。**改主数据文本前先在内存副本演练下游命中率 delta。**

### `product_units` — 商品单位 / YPP 规则

**行数**：84　**模型**：`ProductUnit`
字段：`id` / `product_name` NN / `spec_keyword` / `yards_per_piece` NN 默认 0 / `is_usingyardforcounting` NN 默认 0 / `is_usingweightforcounting` NN 默认 0 / `allowed_units` NN 默认 `''`。
**约束**：`(product_name, spec_keyword)` 隐式 UNIQUE。

⭐ **`yards_per_piece` 存 ×100**：36.5 码/支 → `3650`，消费方 `/100.0`。判定码基**只能**看 `is_usingyardforcounting=1` 且备注含「支」，**不能按 `unit` 字段分流**（`unit='支'` 实为码数的行真实存在）。B 级潜水胶只 1.5(黑色) 配 YPP=5500/码基，其他规格走默认。

### `product_categories` — 产品分类表（`category_id` 指向这里）

**行数**：207　**模型**：`ProductCategory`（`models/products.py`）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INTEGER PK | 自增主键；`product.category_id` 指向它 |
| `category_code` | TEXT NN | 层级编码，子节点编码 = 父编码 + 2 位十进制（`0` → `01` → `0101` → `010101`） |
| `category_name` | TEXT NN | 分类名 |
| `parent_id` | INTEGER | 自引用 → `product_categories.id`；根节点为 NULL |
| `level` | INTEGER NN | 默认 1，1–4（见下） |
| `sort_order` | INTEGER | 默认 0 |
| `status` | INTEGER | 默认 1；**实测 206 行全为 1** |
| `created_at` / `updated_at` | TEXT | 默认 `datetime('now','localtime')` |

**约束**：
- `uk_pc_code` / `uk_code` — 两个 UNIQUE 索引都建在 `category_code` 上（**重复冗余**，非两个不同字段）
- `idx_pc_level` / `idx_level` — 都建在 `level` 上（重复）
- `idx_pc_parent` / `idx_parent` — 都建在 `parent_id` 上（重复）
- FK `parent_id → product_categories.id`（自引用）；三级索引对是历史重复创建，别误以为有额外语义

**实测层级（2026-12-23）**：

| level | 行数 | 编码长度 | 含义 | 示例 |
| --- | --- | --- | --- | --- |
| 1 | 1 | 1 | 虚拟根节点 | `0` 商品 |
| 2 | 9 | 2 | 大类 | `01` 纸类 / `02` 辅料类 / `03` 胶粘类 / `04` 防潮类 / `05` 棉类 / `06` 塑料类 / `07` 特材类 / `08` 其它类 |
| 3 | 87 | 4 | 品类 | `0105` 日本纸 / `0106` 快巴纸 / `0107` 拷贝纸 / `0108` 腊光纸 |
| 4 | 109 | 6 | 具体品 | `010101` 华实正度 / `010104` A级大度灰板 |

> **口径澄清**：常说的「3 级树」指大类→品类→具体品（level 2/3/4），**不含 level 1 的虚拟根节点**；`level` 字段实际取 1–4。文档其他地方写「3 级树」是业务口径，不是字段取值上限。

**树完整性（只读实测）**：206 行无重码、无父缺失、**所有子节点编码都以父编码为前缀**；根 `0` 的 `parent_id IS NULL`。`product.category_id` 落点：level 2 有 20 个商品、level 3 有 841 个、level 4 有 1,258 个 —— 商品主要挂在最细层。

**业务用途**：
- `product.category_id` 外键指向本表；批量维护时的 `category_id` 双断言见 [`docs/runbook/商品档案批量维护SOP.md`](../runbook/商品档案批量维护SOP.md)
- **品类码 `0105`–`0108` 用于免 AI 比对判定**：`NO_AI_MATCH_CATEGORY_CODES = ('0105','0106','0107','0108')`。注意标准名「**腊**光纸」与 `shipping_records` 里实际写的「**蜡**光纸」是同一个品类，代码关键词含两个字，别当错别字删
- 分类树曾按 `category_code` 排序整理（见 `CLAUDE.md` 已办项）；新增节点必须保证编码前缀 = 父编码，否则前缀判定失效

### `piece_conversions` — 件数换算规则

**行数**：16　**模型**：`PieceConversion`
字段：`id` / `product_name` NN / `spec_keyword` / `model` / `units_per_piece` NN / `target_unit` NN / `is_active` 默认 1 / `created_at` / `updated_at`（后两者默认 `datetime('now','localtime')`）。
**约束**：`(product_name, spec_keyword, model)` 隐式 UNIQUE。件→张/只/令。

---

## 5. 库存（多仓 + 入库过账）

库存 A 档唯一口径 = `docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md` §3.9 (v3.1)。

### `warehouses` — 仓库

**行数**：1　**模型**：`Warehouse`
字段：`id` / `code` NN / `name` NN / `is_default` NN / `sort_order` NN / `status` NN / `created_at` / `updated_at`。当前只有 `FR` 芙蓉仓，架构已支持多仓；`init_db()` 种子 `INSERT OR IGNORE (code='FR')` 后必须立刻 `commit()`（见踩坑点 31，现 [`关键实现细节.md` §41](关键实现细节.md)）。

### `product_stock` — 当前库存（仓库 × SKU）

**行数**：802　**模型**：`ProductStock`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INTEGER PK | |
| `warehouse_id` | INTEGER NN | → `warehouses.id` |
| `product_id` | INTEGER NN | → `product.product_id` |
| `quantity` | INTEGER NN | **物理值 = 人类数量 × 10000**（定点模式） |
| `is_tracking` | INTEGER NN | 灰度启用标志，默认 0 |
| `tracking_started_at` | TEXT | |
| `updated_at` | TEXT | `datetime('now','localtime')` |

**约束**：`UNIQUE(warehouse_id, product_id)`（隐式 autoindex）+ `idx_product_stock_wh` / `idx_product_stock_product`。

⭐ **逐 SKU 上线**：2,125 个 SKU 中仅 802 个有 `product_stock` 行。上线**没有「改 flag」后门**——合法入口只有「盘点」（余额=实盘数）与「归零」（余额真 0）；`is_tracking=0` 对外显示 0 + 灰角标，与「真 0」是两回事。停用不写流水、内部累计保留；重新启用必须重走盘点/归零。

### `stock_ledger` — 库存流水（一切的唯一来源）

**行数**：1,608　**模型**：`StockLedger`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INTEGER PK | |
| `warehouse_id` / `product_id` | INTEGER NN | 仓 + SKU |
| `biz_type` | TEXT NN | `opening` / `inbound` / `adjust` / `outbound` / `loading` |
| `uniq_key` | TEXT NN | 幂等键，如 `inbound:{record_id}` / `adjust:{seq}` / `{biz}:{record_id}:rev`；**UNIQUE** |
| `order_pk` / `record_id` | INTEGER NN | 源头单据，默认 0 |
| `quantity` | INTEGER NN | 基本单位数量，红字为负（×10000 物理值） |
| `unit` | TEXT NN | 折算后基本单位 |
| `raw_quantity` / `raw_unit` / `factor` | INTEGER / TEXT / INTEGER | 原始数量 / 单位 / 换算系数 |
| `is_reversal` | INTEGER NN | 红冲标记，默认 0 |
| `posting_id` / `operator_id` | INTEGER | 过账批次 / 操作人（改账注入） |
| `memo` | TEXT NN | |
| `occurred_at` | TEXT NN | ⭐A4 **业务日期**（取订单 `date`），期间汇总/盘点切分一律用它，不是记账时刻 |
| `balance_after` | INTEGER | ⭐A1 本笔记账后该(仓,SKU)余额快照；定点模式整数精确累加、容差 0（REAL 模式为 1e-6） |
| `unit_cost` / `amount` | REAL | 成本预留（**V1 不写**）；V2 缺口清单不展开（11-16 拍板） |
| `created_at` | TEXT | 记账时刻（系统时间，不用于期间汇总） |

**约束**：`UNIQUE(uniq_key)`；索引 `idx_stock_ledger_product` / `idx_stock_ledger_posting` / `idx_stock_ledger_occurred` / `idx_stock_ledger_created`；FK `warehouse_id → warehouses.id`、`posting_id → stock_postings.id`。

**三个守卫触发器**（只 `SELECT` + `RAISE(ABORT)`，**禁止承载业务计算**，体检脚本扫 `sqlite_master.sql` 自动判）：

- `trg_stock_ledger_no_update`（BEFORE UPDATE）
- `trg_stock_ledger_no_delete`（BEFORE DELETE）
- `trg_stock_ledger_no_reuse`（BEFORE INSERT，`WHEN EXISTS(uniq_key=NEW.uniq_key)`）

⚠️ 第三条不能省：`recursive_triggers=0` 时 `INSERT OR REPLACE` **不触发** DELETE 触发器，能无声把流水 10 改成 999。代价是幂等必须「先查后写」（`StockLedger.create_if_absent()`）；**禁用 `INSERT OR REPLACE` / `OR IGNORE`**。流水只追加，唯一例外是定点迁移时重建（已写 `audit_log`）。

### `stock_postings` — 过账批次

**行数**：262　**模型**：`StockPosting`
字段：`id` / `biz_type` NN 默认 `inbound` / `order_pk` NN / `warehouse_id` NN / `posted_at` NN / `operator_id` / `operator_name` / `status` NN 默认 `posted`（`posted` / `reversed`）/ `reversed_at` / `posted_count` NN / `posted_qty` NN（×10000 物理值）/ `skipped_count` NN / `note`。
**约束**：`idx_stock_postings_order`；FK `warehouse_id → warehouses.id`。一次点「过账」= 一个批次。

### `stock_posting_skips` — 过账跳过明细

**行数**：1　**模型**：`StockPostingSkip`
字段：`id` / `posting_id` NN → `stock_postings.id` / `order_pk` / `record_id` / `product_name` / `specification` / `raw_quantity` / `raw_unit` / `reason_code` NN / `reason_text` NN / `resolved` NN / `created_at`。
**5 种 `reason_code`**：`no_product` / `no_conversion` / `bad_base_unit` / `bad_qty` / `not_tracking`。
前 4 种修好数据后可补过账（已入账行幂等跳过）；`not_tracking` **不能补**（盘点实际库存已含这批货，补了重复计算）。

### `stock_counts` — 盘点单

**行数**：143　**模型**：`StockCount`
字段：`id` / `warehouse_id` NN 默认 1 / `title` NN / `remark` / `status` NN 默认 `open`（`open` / `closed`）/ `total_items` / `counted_items` / `diff_items` / `created_by` / `created_at` NN / `as_of` NN ⭐基准时点 / `closed_at`。
**约束**：FK `warehouse_id → warehouses.id`。前端 `/stock-count`、移动端 `/m/stock-count` 均已接。

### `stock_count_items` — 盘点明细

**行数**：444　**模型**：`StockCountItem`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INTEGER PK | |
| `count_id` | INTEGER NN | → `stock_counts.id` |
| `product_id` | INTEGER NN | |
| `book_quantity` | INTEGER NN | 建单快照（×10000 物理值） |
| `actual_quantity` | INTEGER | 实盘数 |
| `counted_at` | TEXT | ⭐并发冲突令牌（**秒级精度**） |

**约束**：`UNIQUE(count_id, product_id)`（隐式 autoindex）+ `idx_stock_count_items_count`。

### 定点整数模式（跨库存表）

`user_version=2`：`stock_count_items(book_quantity, actual_quantity)` / `product_stock(quantity)` / `stock_ledger(quantity, raw_quantity, factor, balance_after)` / `stock_postings(posted_qty)` 共 4 表 8 列由 REAL 改为 **INTEGER（物理值 = 人类数量 × 10000）**。

- **唯一换算源头**：`models/qty.py`（`QTY_SCALE=10000`、`to_i/to_q`、`QtyRow`、SQL UDF `QT()`/`QTI()`），`models/_db.py` 是唯一连接入口负责注册。
- **双模 + fail-closed**：`user_version<2` 且列为 REAL 时恒等（兼容旧库）；版本与列类型不一致直接 `RuntimeError` 拒绝启动，绝不静默挑路径。
- **`models/_init.py` 的 8 列 DDL 保持 REAL，不要改**：`CREATE TABLE IF NOT EXISTS` 只影响全新库，全新库若建成 INTEGER 而 `user_version=0` 会被 fail-closed 拒绝启动。
- 对账 `tools/verify_stock_balance.py` 在物理整数上比较/累加（容差 0），报告用 `to_human()`；REAL 库行为不变。

### 红字冲销

`POST /api/v1/inbound-orders/<id>/reverse` 写一条 `quantity` 取负、`is_reversal=1`、`uniq_key` 加 `:rev` 的流水；原流水永不删改；批次 `status='reversed'`。冲销过的行不能再正向过账（正向 `uniq_key` 仍被原流水占着）。

---

## 6. 审计 & OCR 事件

### `audit_log` — 操作审计日志

**行数**：26,586　**模型**：`AuditLog`
字段：`id` PK / `action` NN / `entity_type` / `entity_id` / `user_id` / `detail` / `created_at` NN。
**索引**：`idx_audit_log_entity` / `idx_audit_log_created_at`。
**用途**：所有改账操作留痕（含定点迁移那次 `stock_ledger` 重建）。移动端 `/m/*` 可任意设 `session.operator_id` 时，这里记的是被冒用的人名（安全高风险区）。

### `ocr_match_event` — OCR 标签匹配事件

**行数**：6,260　**模型**：`OcrMatchEvent`

| 字段 | 说明 |
| --- | --- |
| `id` / `record_id` NN → `shipping_records.id` / `image_id` / `order_id` NN | 归属 |
| `record_source` NN 默认 `'shipping'` | **页别隔离键**：`shipping` / `inbound` / `loading` —— 三单共用一张事件表，靠这一列区分；写入端点三页同构，事件必须带对页别 |
| `event_type` | `record_ocr` / `ai_match` / `human_verify` |
| `ocr_text` | PaddleOCR 原文 |
| `ocr_engine` / `ai_engine` | 引擎标识 |
| `product_name` / `specification` | 匹配时的文本快照 |
| `prompt_payload` | 完整比对 prompt |
| `ai_match_status` / `ai_match_score` / `ai_match_reason` / `ai_raw_response` | DeepSeek 判定与原始返回 |
| `prompt_version` | 按提示词版本聚合 |
| `human_status` / `human_reason` / `human_verified_by` | 人工裁决 |
| `verdict` | ⭐**人工判定五分类**（2026-12-19 建 / 2026-12-23 增第五类）：`ocr_error` / `ai_compare_error` / `business_pass` / `handwritten` / `no_color_on_label`。三页「✓ 确认通过」弹框写入；`ocr_error` 额外写 `scratchtools/ocr_review_decisions.json` → 自动进 golden set pending |

**索引**：`idx_ocr_match_order` / `idx_ocr_match_record`。
⚠️ **审计事件不参与半角化**（不同于三页明细快照与 `product` 主数据），保留原始文本。

### `category_prompts` — 自适应提示词

**行数**：216　**模型**：`CategoryPrompt`（`models/category_prompt.py`）
字段：`id` / `scope` NN（`category` / `spec`）/ `category_code` / `spec_pattern` / `product_name_keyword` / `prompt_text` NN / `source_event_id` → `ocr_match_event.id` / `source_ocr_text` / `source_ai_status` / `source_human_status` / `status` NN 默认 `active` / `created_at` NN。
**索引**：`idx_cat_prompts_category` / `idx_cat_prompts_spec`。
`compose_for_record()` / `classify_record()` 注入 AI 比对 prompt。

### `label_bg_color_rules` — 缺色标签背景色→审核确认颜色映射（2026-12-23）

**行数**：0（新表，审核通过后自动累积）　**模型**：`LabelBgColorRule`（`models/label_bg_color.py`）
字段：`id` / `product_name_keyword` NN（品名包含匹配关键词）/ `bg_color` NN（`black` / `white`）/ `approved_color` NN（审核确认颜色，如「白色」）/ `source` NN 默认 `manual`（`manual` / `manual_verify`）/ `source_event_id` → `ocr_match_event.id` / `status` NN 默认 `active`（`active` / `archived`）/ `created_at` NN / `updated_at` NN。
**约束**：`UNIQUE(product_name_keyword, bg_color)`；索引 `idx_label_bg_color_match(bg_color, status)`。
**口径**：`detect_bg_color()` 仍只检测黑/白；`extract_ocr()` 拼 `[标签背景: 黑色/白色]`；人工审核通过时 `_order_api_common.api_manual_verify_image()` 从明细规格抽颜色词自动 upsert；`ocr_pipeline.classify()` 按最长品名关键词命中后在 `supplement_prompt` 末尾追加「【已审核确认颜色】…以「X」为准」，不改 `COMPARE_PROMPT` 主文本。维护页 `/manage/label-bg-color-rules`。

---

## 7. 任务流表

⚠️ **M1 半成品**：`tasks` / `task_items` / `task_images` / `task_events` 四表**全 0 行**；状态机与 13 动作权限枚举写好了，但没第二个人用过；`coding-claim` / `coding-done` / `coding-release` 三个端点仍 501 占位。

### `staff` — 人员档案

**行数**：54　**模型**：`Staff` / `StaffDB`（`models/tasks_flow.py`）
字段：`id` / `name` NN / `gender` / `birth_date` / `role` NN / `staff_code` / `phone` / `is_active` NN 默认 1 / `vehicle_id` → `vehicles.id` / `login_name` / `password_hash` / `created_at` / `updated_at`。
**注意**：54 行 = 5 真实员工（id 2471–2475）+ 49 测试残留（test/verify/smoke-tester 等，id 6220+）。`login_name` / `password_hash` **列已存在但未启用**（选人即登录，无密码）。隐式 autoindex 来自 `staff_code` 或 `name` 的 UNIQUE。

### `vehicles` — 车辆档案

**行数**：1　**模型**：未单独列出（`models/tasks_flow.py`）
字段：`id` / `plate_no` NN / `tonnage` / `length` / `width` / `height` / `inspection_date` / `status` NN 默认 `启用` / `note` / `created_at` / `updated_at`。

### `tasks` — 任务

**行数**：0　**模型**：`Task`
28 列，关键字段：`id` / `task_no` NN / `source_order_no` / `task_type` 默认 `送货` / `related_task_id`（自引用）/ `source_type` / `customer` / `dest_address` / `dest_lat` / `dest_lng` / `dest_poi_name` / `status` NN 默认 `准备中` / `coding_status` NN 默认 `无需打码` / `driver_id` / `vehicle_id` / `creator_id` NN / `operator_id` / `coder_id` / `coding_claimed_at` / `coding_done_at` / `est_weight_kg` / `est_distance_km` / `depart_at` / `arrive_at` / `remark` / `is_cancelled` NN / `created_at` / `updated_at`。
**7 态主线**：准备中 → 已装货 → 已点数 → 已到达 → 已卸货 → 已完成（异常：已拒收、已作废）。
**约束**：两个隐式 autoindex（UNIQUE）；6 个 FK → `staff`（driver/operator/coder/creator）/ `vehicles` / `tasks`（related）。

### `task_items` — 任务明细

**行数**：0
字段：`id` / `task_id` NN → `tasks.id` / `product_name` NN / `specification` / `quantity` NN REAL / `unit` / `remark` / `sort_order` / `line_type` NN 默认 `normal`（退货任务用负数量）。

### `task_images` — 任务证据照

**行数**：0
字段：`id` / `task_id` NN → `tasks.id` / `stage` NN（stage 白名单）/ `image_path` NN / `sort_order` / `created_at`。

### `task_events` — 任务事件历史

**行数**：0
字段：`id` / `task_id` NN → `tasks.id` / `event_type` NN（advance/assign/return_create 等）/ `from_status` / `to_status` / `operator_id` → `staff.id` / `note` / `created_at`。

---

## 8. 基础记录与杂项

| 表 | 行数 | 字段与说明 |
| --- | --- | --- |
| `work_logs` | 25 | `id` / `title` NN / `content` NN / `created_at` NN — 工作经验 |
| `error_logs` | 9 | `id` / `title` NN / `error_type` 默认 `''` / `solution` 默认 `''` / `created_at` NN — 错误经验 |
| `todo_items` | 3 | `id` / `content` NN / `done` 默认 0 / `created_at` NN — 待办事项 |
| `notices` | 26 | `id` / `category` NN / `content` NN / `created_at` NN / `sort_order` / `img_cols` NN 默认 5 — 公司通知 |
| `notice_images` | 5 | `id` / `notice_pk` NN / `file_name` NN / `original_name` / `created_at` NN — 通知图片 |
| `vehicle_maintenance` | 10 | `id` / `date` NN / `vehicle_plate` NN / `type` NN / `description` NN / `cost` / `remark` / `created_at` NN — 车辆维护 |
| `vehicle_maintenance_images` | 5 | `id` / `record_pk` NN / `file_name` NN / `month_dir` NN / `original_name` / `created_at` NN；`idx_vehicle_maint_images_record_pk` |
| `fire_checks` | 2 | `id` / `date` NN / `location` / `check_items` NN / `outstanding_items` / `status` NN 默认 `open`（按遗留事项自动推导）/ `remark` / `user_id` / `created_at` / `updated_at`；`idx_fire_checks_date` |
| `fire_check_images` | 5 | `id` / `record_pk` NN / `file_name` NN / `month_dir` NN / `original_name` / `created_at`；`idx_fire_check_images_record_pk` |
| `stock_out_items` | 3 | `id` / `name` NN / `color` NN / `created_at` NN — 缺货登记 |
| `voice_phrase_mapping` | 0 | `id` / `phrase` NN / `product_id` NN → `product.product_id` / `spec_hint` / `source` NN 默认 `user_confirmed` / `use_count` NN / `status` NN 默认 `pending` / `created_at` / `last_used_at`；索引 `idx_voice_phrase` / `idx_voice_status` + 隐式。**三档管线写完了，自学习没跑起来（0 行）** |
| `daily_order_check` | 58 | `id` / `scope` NN 默认 `shipping`（`shipping`/`inbound`/`loading`）/ `date` NN / `manual_total` NN / `remark` NN / `user_id` / `created_at` / `updated_at`；**`UNIQUE(scope, date)`** → 一天一条，重复填是 upsert 不是追加；`idx_daily_order_check_scope_date` |

---

## 9. 水电巡检（2026-12 新增）

### `utility_patrols` — 水电巡检记录

**行数**：2
字段：`id` / `date` NN / `location` / `water_reading` REAL / `electric_reading` REAL / `fault_info` / `status` NN 默认 `normal` / `remark` / `user_id` / `created_at` / `updated_at`。
**索引**：`idx_utility_patrols_date` / `idx_utility_patrols_status`。

### `utility_patrol_images` — 巡检图片

**行数**：4
字段：`id` / `record_pk` NN → `utility_patrols.id` / `file_name` NN / `month_dir` NN / `original_name` / `created_at`。
**索引**：`idx_utility_patrol_images_record_pk`。结构与 `fire_check_images` / `vehicle_maintenance_images` 同构（挂 `record_pk` + `month_dir`）。

---

## 10. 临时表

### `_cleanup_safety_2026_07_30`

**行数**：10　**非业务表，可清理**
字段：`id` / `record_id` / `image_id` / `order_id` / `event_type` / `ocr_text` / `ocr_engine` / `product_name` / `specification` / `prompt_payload` / `ai_match_status` / `ai_match_score` / `ai_match_reason` / `ai_raw_response` / `ai_engine` / `prompt_version` / `human_status` / `human_reason` / `human_verified_by` / `created_at`。
2026-07-30 数据清洗时的 `ocr_match_event` 备份快照。

> 早期存在的 `product_units_new`（迁移残留）与 `copy_paper_images`（2026-09-09 废弃）均已删除。
> 废表要走「迁数据 + 删表 + 删模型 + 删端点」四步，`models/_init.py` 留注释说明「已废弃 + 迁往何处」，否则下一个读代码的人会重新加回来。

---

## 11. 跨表口径与模式约定

### 11.1 图片路径：绝对路径

`*_images.file_path` 存**绝对路径**（如 `D:\WORKLOG-APP\upload\2026-05\xxx.png`），不是相对路径。

- **渲染层不受影响**：`models/orders.py::get_relative_path()` 用 `split('upload\\')` 切掉前缀 → 模板用 `img.relative_path` 拼 `/upload/<path>` → `blueprints/upload.py` 以 `BASE_DIR/upload` 为根 `send_from_directory`。只看页面会以为没事。
- **文件系统层强依赖正确路径**：`models/orders.py::_safe_delete_image_file()` / `models/point_count.py::_safe_remove_file()` 白名单要求 `realpath(file_path)` 以 `<BASE_DIR>/upload` 开头，否则**静默 return False 拒绝删除**（DB 行删了、磁盘文件成孤儿、不报错）；`blueprints/inbound.py` 的 AI 比对直接 `open(file_path, 'rb')`。
- **迁移**：`tools/migrate_paths.py`（先 dry-run 再 `--apply`，自动备份）扫描命中旧前缀的列并 `REPLACE(CAST(col AS TEXT), 旧, 新)`，处理反斜杠/正斜杠/无尾斜杠三种变体。**不要手改**。
- **校验**：`tools/verify_paths_after_move.py` 查「白名单越界 / 物理文件缺失」；必须**同时**验「页面能显示」+「删除能生效」。

### 11.2 时间与 DDL 漂移

- `models/_init.py` 的 `created_at` 多用 `datetime('now','localtime')`；新行若走 DDL 默认 `CURRENT_TIMESTAMP` 则是 UTC — **两者不一致，别改**。
- 存量库结构与当前 DDL 会漂移：`CREATE TABLE IF NOT EXISTS` 对已存在的表不会重建；一次性 ALTER 都有 `if 'xxx' not in cols` 守卫，稳态不跑。
- 往 `init_db()` 加任何 DML 必须紧跟 `conn.commit()`，否则隐式写事务带到函数末尾 → 启动全程占 SQLite 写锁（踩坑点 31）。

### 11.3 其他硬口径

| 主题 | 口径 |
| --- | --- |
| YPP | `product_units.yards_per_piece` 存 ×100，消费方 `/100.0`；只按 `is_usingyardforcounting=1` + 备注含「支」判定，不按 `unit` 分流 |
| 免 AI 比对 | `source='copy_paper_label'`，唯一入口是「🖼️ 标签图」按钮；不做 OCR / 不进 AI 比对；`NO_AI_MATCH_CATEGORY_CODES = ('0105','0106','0107','0108')`，关键词含「蜡光」（真实数据是「蜡光纸」，别当错别字删） |
| 摆放图计数 | 计数点在图片表（`is_unload` / `manual_count` / `loose_count` / `mark_scale` / `circles`），不在 marks 表；测端点必传 `record_pk` / `order_pk` |
| 括号半角 | 括号一律写半角 `()`（图上印全角也转），空格按图原样保留，不省略不合并不新增 |
| 15P/21P | 永不单独建档，只作 OCR「环保」等价词；`COMPARE_PROMPT` 等价词绝不能删 |
| mismatch | 不落库，列表页现算；服务端优先，前端只在三个字段全 `undefined` 时本地重算 |
| 备份 | DB 破坏性操作前先备份到 `D:\BAK\worklog_YYYYMMDD_HHmm.db`；批量删先 `SELECT id` 再 `DELETE ... WHERE id IN (...)`，禁 `LIKE '%xx%'` 模糊删 |

### 11.4 维护 SOP 索引

商品档案批量维护四步（缺一不可）：**WAL 备份 → 备份内存副本演练 → 显式清单 + 断言事务 → 独立进程复核**。
「清空后插入」= 同事务 `DELETE` + `INSERT`（显式 id 清单 + `category_id` 双断言），总数不变；编号集合也可能位移，删前必须按「节点内编号集合 == 显式 id 清单」双断言。详细 SOP 见 [`docs/runbook/商品档案批量维护SOP.md`](../runbook/商品档案批量维护SOP.md)。
