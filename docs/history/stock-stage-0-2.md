# 库存管理阶段 0–2 过程记录（2026-11-16 ~ 11-17）

> 2026-12-11 从 `CLAUDE.md`「在建功能 · 库存管理」逐字迁出，正文未改。
> 该节标题虽写「在建」，但阶段 0–9 已全部完成（阶段 6–9 见同目录 `stock-stage-6-9.md`）；
> 当前仍生效的口径留在 `CLAUDE.md`「库存业务现行口径」与各方案文档。

## 在建功能 · 库存管理（2026-11-16 启动）🚧

**目标**：给 `product` 建**按仓库隔离**的库存；入库单**过账**把数量计入对应仓库存；
库存**默认不启用**，盘点或归零后才开始计数（没盘过就没有可信基线）。

**方案文档**（**动手前先读**）：
- `docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md` —— 主方案（数据模型 §三 / 口径 §二 / 决策 §十）
- `docs/superpowers/plans/2026-11-16-库存管理-开发计划.md` —— **现行阶段划分（阶段 0~9）**
- `docs/superpowers/plans/2026-11-21-库存管理-阶段9-出货装柜扣减.md` —— 阶段 9 详细计划（详见 [`stock-stage-6-9.md`](stock-stage-6-9.md) §37）
- `docs/superpowers/plans/2026-11-16-库存管理-分批执行计划.md` —— ⚠️ **已作废**（B0~B7 排期被阶段划分取代）

**已拍板（2026-11-16，用户）**：
1. 订单明细表**不加** `product_code` 列 → 匹配永远靠「品名+规格」→ 引擎「重复键作废」兜底
2. 盘点**两种都要**：PC 批量粘贴 + 手机现场录入（写同一张盘点单）
3. 出货 / 装柜扣减**整体往后放** → V1 库存**只增不减**
4. 盘点 / 归零**任何登录的人都能做**（不新增权限枚举）→ **但必须写 `audit_log`**

**已落地**：
- `tools/_verify_match_precision.py` —— 口径精度复验 + 重复 SKU 检查（**改级联或建完档后必跑**）
- `D:\BAK\opening_snapshot_20261116.csv` —— 期初存档（1536 行）→ **DROP COLUMN 的唯一退路**

**阶段 0 ✅ / 阶段 1 ✅**（2026-11-16）：
- `blueprints/inventory_engine.py` —— 折算 / 匹配引擎（纯函数，259 行，35 条单测）
- `models/_init.py` —— ⭐ `uk_product_name_spec` 唯一索引：`UNIQUE(product_name, COALESCE(specification,''))`
  （挡「精确重复 + 规格留空重复」；**空格不参与**——业务要求空格原样保留，只差空格的两个 SKU 允许并存）
- `models/products.py` —— `ProductConflictError` + `find_by_name_spec()`；`blueprints/products.py` API 返回 **400 + 中文提示**
- `tools/stock_readiness_check.py` —— 过账就绪度体检（**直接 import 引擎** → 体检口径 = 上线口径）
- `scratchtools/_export_opening_snapshot.py` —— 期初存量存档（只读库，默认演练）
- ⭐ `models/inventory.py` —— 库存 7 模型类（648 行）：`Warehouse` / `ProductStock` / `StockLedger` / `StockPosting` / `StockPostingSkip` / `StockCount` / `StockCountItem`
- ⭐ `models/_init.py` 库存段 —— 7 张表 DDL + 索引 + `warehouses` 种子行（'FR' 芙蓉仓）+ 3 张订单表 `warehouse_id` ALTER 迁移
- ⭐ `tools/stock_schema_check.py` —— 库存表结构体检（列定义 / UNIQUE / FK / 索引 / 种子行 / 存量 warehouse_id；`--idempotent` 在副本上验 init_db 幂等）
- ⭐ `tests/test_inventory_models.py` —— 85 条单测

**阶段 1.5 ✅（2026-11-16 19:45）** —— A 档地基补强（表还全空 → 零迁移成本）：
- ⭐ `models/_init.py` —— `stock_ledger` 加 **4 列**（`occurred_at` / `balance_after` / `unit_cost` / `amount`）、`stock_counts` 加 `as_of`、**3 个守卫触发器**、幂等 ALTER 迁移
- ⭐ `models/inventory.py` —— `StockLedger.create()` 接新列 + **`create_if_absent()`（先查后写的幂等入口，返回 `(ledger_id, created)`）**；`StockCount.create()` 建单即写 `as_of`
- ⭐ `tools/verify_stock_balance.py` —— **新增**（A1 对账：缓存可重算 / `balance_after` 链连续 / `occurred_at` 非空）。**演练默认；`--apply` 只重算 `product_stock.quantity` 缓存，绝不改历史流水**
- ⭐ `tools/stock_schema_check.py` —— 补 5 列预期 + 触发器检查 + **触发器体白名单扫描**
- ⭐ `tests/test_inventory_models.py` —— **85 条全绿**
- 备份：`D:\BAK\worklog_20261116_1940_pre_stage1.5_cost_columns.db`（**MATCH**，49 表）

**阶段 1.5 踩到的 3 个坑（写代码前必读）**：
1. ⚠️⚠️ **ALTER 加列必须排在 CREATE INDEX 之前** ——
   存量表没有 `occurred_at` 时，`CREATE INDEX ... ON stock_ledger(occurred_at)` 直接报
   `no such column` → **整个 `init_db()` 崩掉 → Flask 起不来**（服务直接挂）。
   顺序必须是：CREATE TABLE → **ALTER 补列** → CREATE INDEX → CREATE TRIGGER。
2. ⚠️ **`INSERT OR REPLACE` 绕得过 DELETE 触发器**（`recursive_triggers=0` 时）→ 第 3 条触发器不能省，幂等必须「先查后写」
3. ⚠️ **触发器体白名单扫描要剥掉字符串字面量** —— 否则报错文案里的字会被当成写关键字误判
4. ⚠️ **ALTER 加的列只能追加到表末尾** → 存量库列顺序与文档 CREATE 语句不一致（**无害**，SQLite 无「指定位置插列」语法；新建库逐字一致；体检脚本不校验列顺序）

**成本字段现状（2026-11-16 用户拍板）**：
- ⭐ **成本两列已落 DDL**：`stock_ledger.unit_cost` / `amount`（均可空、**V1 不写**）
  → 理由：流水有禁改触发器，**历史成本单价永远无法回填** → 现在不加列，V2 只能从零起算、期初成本缺失
- `unit_cost` 口径：**每个 `product.base_unit` 的成本**（不是原始单位的价）
- **成本核算方法（移动加权 / FIFO）V2 再定**（V1 不预设）→ 要知道：FIFO 需连带做批次表，移动加权不需
- ⚠️ `product.cost_price` 是**参考成本价**（现有字段，0 行有值），与将来的**实际加权成本**是两回事

**阶段 1.6 ✅（2026-11-16 20:25 ~ 2026-11-17 08:45）** —— FK 一致性（B 方案，用户拍板）+ 修 3 个「全新库缺列」真 bug：
- ⭐ `models/_init.py` —— 4 张库存表 DDL 改成 `{tbl}` 模板 + 各加 FK；
  新增 `_fk_pairs()` / `_rebuild_table_for_fk()`（SQLite 加不了约束 → 只能 DROP + CREATE 重建表）
- ⭐ `models/_init.py` —— `TRG_LEDGER` 触发器元组化（重建表要按原样建回，DROP 会连带删触发器和索引）
- ⭐ `models/_init.py` —— 重建顺序 **stock_postings → stock_ledger → stock_posting_skips → stock_counts**（被引用方先建）
- ⭐ `tools/stock_schema_check.py` —— FK 检查从 3 条补到 **8 条**（原来漏了 5 条，体检形同虚设）
- ⭐ `tools/check_fresh_db_schema.py` —— **新增**：全新库 vs 生产库逐表逐列对比（专治「全新库缺列」这一类 bug）
- ⭐ `tests/test_stage16_fk_rebuild.py` —— **新增 6 条**（全新库建库 / 幂等 / 重建保数据 / 补列回归）
- 备份：`D:\BAK\worklog_20261116_2025_pre_stage1.6_fk_consistency.db`（**MATCH**，49 表）
  ＋ 后置 `D:\BAK\worklog_20261117_0841_post_stage1.6_fk_consistency_and_freshdb_column_fixes.db`（**MATCH**，49 表）
- ⭐ `tools/check_rowcount_stable.py` —— **新增**：改库前后逐表行数比对（证明「这次改动没动数据」）

**阶段 1.6 踩到的坑（写代码前必读）**：
1. ⚠️⚠️ **ALTER 补列语句必须排在目标表的 `CREATE TABLE` 之后** ——
   排在前面的后果：存量库没事（表早建好了），**全新库静默失败**（表还不存在）→ 全新库缺列、生产库正常 →
   只在「换机重建 / 新人 clone 下来」时才炸，**现场极难复现**。
   本阶段实测踩中 3 处：`shipping_images` 缺 `manual_count`/`is_unload`、
   `loading_order_images` **缺 15 列**（全新库只有 5 列）、`shipping_orders` 缺 `doc_number`。
2. ⚠️⚠️ **SQLite 的 `ALTER TABLE` 加不了外键约束** → 只能 DROP + CREATE 重建表，而重建要过 4 道坎：
   ① `PRAGMA foreign_keys` **在事务内是 no-op**（必须先 commit 再关）
   ② DROP 一个还被别的表引用的父表 → 必须 `PRAGMA legacy_alter_table=ON`，否则 RENAME 时重解析 schema 遇悬空 FK 直接报错
   ③ **DROP TABLE 会连带删掉该表的索引和触发器** → 重建后必须按原样建回（且要在 RENAME 之后建）
   ④ 数据搬运**必须按列名**（不能用 `SELECT *`）—— 新旧列顺序可能不同（ALTER 追加的列在末尾）
3. ⚠️ **改表结构后，观察方的连接必须重开** —— 重建表是**另一个连接**做的，旧连接还持着旧 schema 的读快照，
   `PRAGMA foreign_key_list` 会读到**重建前**的信息（看起来像「重建没生效」）。**这是 schema 缓存，不是重建逻辑的锅。**
4. ⚠️ **DDL 模板用 `.replace('{tbl}', ...)` 不用 `.format()`** —— DDL 注释里有 `{record_id}` 等花括号，format 会炸
5. ⚠️ **FK 只当兜底，不当唯一防线** —— 阶段 3 的过账 API **仍要做应用层校验**
   （`Warehouse.get_by_id()` 查不到 → 400 + 中文提示），否则 `IntegrityError` 变成用户看不懂的 500
6. ⚠️ **FK 一上就暴露出旧测试的脏写法** —— `posting_id` 指向不存在的批次现在直接被 DB 挡下（原来能写进去）

**阶段 2 ✅（2026-11-17 10:00）** —— 库存查询（**只读**，不写任何库存数据）：
- ⭐ `blueprints/stock.py` —— **新增**（`bp` 页面 + `bp_api` API 双蓝图，`bp_api` 前缀 `/api/v1`）：
  `GET /stock` · `GET /api/v1/warehouses` · `GET /api/v1/stock` · `GET /api/v1/stock/<pid>` ·
  `GET /api/v1/stock/ledger` · `GET /api/v1/stock/export.csv`
- ⭐ `templates/stock.html` —— **新增**：仓库静态标签「🏭 芙蓉仓」+ 分类树（左栏）+ 搜索 + 状态列 + 内部累计（可折叠）+ 导出 + 行展开看流水
- ⭐ `models/inventory.py` —— `list_stock_view` / `count_stock_view` / `stats_by_warehouse` / `sum_by_warehouse` / `list_ledger` / `count_ledger`
- ⭐ `models/products.py` —— `ProductCategory.descendant_ids()`（分类子树）；`ProductCategory.create()` 改成**返回新建 id**
- `templates/base.html` —— 导航加「📦 库存」（在「商品管理」和「码数报价」之间）
- `tests/test_stock_readonly.py` —— **28 条**

**阶段 2 踩到的 3 个坑（写代码前必读）**：
1. ⚠️⚠️ **库存页主查询必须以 `product` 为驱动表** —— `product_stock` 现在 **0 行**（只在盘点/归零后才有行）。
   从 `product_stock` 出发 `INNER JOIN product` → **库存页上线当天一片空白**。
   而完成判据要求「未启用的商品要显示出来（0 + 灰色未启用标签）」→
   必须 `FROM product p LEFT JOIN product_stock ps ON ps.product_id = p.product_id AND ps.warehouse_id = ?`，
   `ps` 字段用 `COALESCE(..., 0)` 兜底。
2. ⚠️ **「内部累计」不能逐行查** —— `sum_by_product()` 是单 SKU 一次查询，1600 行 = 1600 次（N+1）→
   新增 `sum_by_warehouse()` 按仓一次 `GROUP BY product_id` 聚合。
3. ⚠️ **「CSV 与页面逐行一致」要靠结构保证，不是人工核对** —— 页面和导出**共用**同一个
   `_parse_stock_query()` + `_fetch_stock_rows()`，导出只是不加分页。筛选口径一处定义，不会分叉。
   ⚠️ 唯一差别是 **CSV 注入防护前缀**（品名 `=+-@` 开头会多一个 `'`）—— 传输层保护，不是数据变化。

**阶段 7 ✅（2026-11-20）** —— 归零 + 启用/停用（详见 [`stock-stage-6-9.md`](stock-stage-6-9.md) §35）：
- ⭐ `blueprints/stock_zeroing.py`（372 行）—— 归零/启停**服务层**（自管 `BEGIN IMMEDIATE` 单一事务）
- ⭐ `blueprints/stock_zero.py`（270 行）—— `/stock-zero` 归零页 + 3 个 REST 端点（bp + bp_api）
- ⭐ `templates/stock-zero.html`（506 行）+ `stock.html` 勾选列 + `stock-count-session.html`「⭕ 一键归零」
- ⭐ `tests/test_stock_zero.py`（**38 条**全绿）
- ⭐ 三动作口径分离：**归零**（改余额 + 写 `adjust` + 强制启用）/ **停用**（只改 flag，**不写流水**）/ **重新启用**（只走盘点或归零）
- 备份：`D:\BAK\worklog_20261120_1532_pre_stage7.db`（**MATCH**）

**阶段 9 ✅（2026-11-22）** —— 出货 / 装柜扣减库存（详见 [`stock-stage-6-9.md`](stock-stage-6-9.md) §37）：
- ⭐ `blueprints/stock_posting.py` —— ⭐**参数化**：抽 `PostingSpec`（`biz_type` / `order_table` / `record_table` / `label` / `sign`）
  + `SPECS` **白名单注册表** → 入库 / 出货 / 装柜**共用同一条写路径**；入库入口降级为薄包装，**行为零变化**
- ⭐ `blueprints/stock.py` —— 6 个新端点（出货 3 + 装柜 3）
- ⭐ `blueprints/shipping.py` / `loading.py` —— **A6 解锁守卫**（此前只有入库有）+ 页面注入 `group['stock_post']`
- ⭐ `templates/_stock_posting_modal.html` —— **参数化**（`window.STOCK_BIZ`）：三页共用一份弹框 + D1 余额对冲表
- ⭐ `templates/stock.html` / `stock-zero.html` —— 负数标红（`.qty.neg`）
- ⭐ `tests/test_stock_outbound.py` —— **24 条 / 十组**全绿
- ⭐ `tools/check_inline_script_tags.py` —— **新增**：全站 54 页内联 JS 语法体检（长期守门）
- ⚠️ **零表结构变更**（不做预留/占用 → `available = on_hand` 仍成立）
- ⚠️ **已知遗留 2 项**（需用户拍板）：两页剩余约 20+ 处原生 `alert()/confirm()`；装柜↔出货 58% 重叠会双扣

**阶段 2 顺带定的 2 个口径**：
- **统计格跟随当前筛选**（分类 / 搜索 / 仅看已启用）—— 主流进销存通用做法：
  用户筛了「灰板类」，统计格就该说这批有多少，不能还报全仓的数。旁边给「全仓共 N 个」对照行。
- **分类筛选含子树** —— 选父分类要含所有后代（`ProductCategory.descendant_ids`），
  否则用户点「白坯布」看不到三级子类，会以为货丢了。
- **`/api/*` 不在登录闸门白名单里** → 库存 API **自己判 session**，没登录返回 401 + JSON（不是 500，也不是放行）。
- **`ProductCategory.create()` 原来返回 None** → 改成返回新建的 id（现有调用方忽略返回值，不受影响）。

**阶段 1 的 5 个坑（写代码前必读）**：
1. ⚠️ **SQL 片段必须 `' '.join(sql)`，不能 `''.join(sql)`** —— `list_by_warehouse` 一开始写成 `''`，
   `ORDER BY ... ASC` + `LIMIT ?` 粘成 `ASCLIMIT` → 所有库存列表 500
2. **`stock_ledger.uniq_key` 全局唯一，不按仓分组** —— 一条明细一生只过账一次，换仓也不能再过（防双重计入）
3. **`product_stock` FK → `product` 且 FK 开着** → **有库存行的商品不允许直接删**（阶段 4 做友好报错）
4. **`stock_count_items` FK → `stock_counts` 无 ON DELETE** → 删盘点单必须先删明细
5. **`models/stock.py` 已被「缺货登记 StockOutItem」占用** → 库存模型必须叫 `models/inventory.py`

**关键口径**（2026-11-16 13:30 实测，**库是活的，数字会漂**）：
入库明细 1162 行 / 365 张单 → 可过账 **1045 (89.9%)**，待人工 115，折算失败 1，数量非法 1。
匹配分布：L1 精确 962 · L2 去空格 80 · L4b 规格前缀唯一解 5。

**踩过的坑（写代码前必读）**：
1. **没有「同名任一行」兜底** —— 那 130 行是猜的（候选 SKU 1~96 个），错配比不匹配隐蔽
2. **折算规则按 `product` 表的品名查**，不能按入库单写的品名查（带空格 / 带 7P 前缀会落空）
3. `yards_per_piece = 0` 视为「无规则」（当 0 系数入账会把库存清零）
4. **同名同规格多 SKU → 该键作废**，不许取第一条（15P/21P 建档后必然出现）。
   历史上出现过 3 组（规格串行 2 组 + 规格漏填 1 组），2026-11-16 已由用户清理 → 当前 0 组；
   引擎这条规则是「不加 product_code」决策的**最后一道防线，别删**（数据库索引管不到「只差空格」的变体）
5. 期初数**只存档不采用**（它是目录图抄下来的「期初数」，不是实时库存）；库存靠盘点起算

---
