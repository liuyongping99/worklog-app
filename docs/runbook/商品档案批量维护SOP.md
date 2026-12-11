# 商品档案批量维护 SOP（2026-11-14 沉淀 · 可复用）

> 2026-12-11 从 `CLAUDE.md` 逐字迁出，正文未改。这是**可复用 runbook**，不是历史快照。
> 入口仍在 `CLAUDE.md`「细节去哪找」索引表；`docs/guide/database.md` 的两处引用同步指向本文件。

## 商品档案批量维护 SOP（2026-11-14 沉淀 · 可复用）

> 适用场景：从**外部台账 / 截图 / Excel** 往 `product`（或其它主数据表）批量灌数据、按分类节点批量删商品、或给明细表**增删列**。
> 实战来源：2026-11-14「141 / RA弹力胶」27 条删除 → 29 条按截图回灌 → 入库页商品编号独立成列。脚本见 §F，既有踩坑点见「踩坑点 6 / 11」。

### A. 动手前先把口径分歧摆到台面上（不要猜）

外部源表和库内数据几乎必然不一致，先逐项对照并**让用户拍板**，再写第一行代码：

| 分歧 | 本次实例 | 必须确认 |
|---|---|---|
| 编号规则 | 源表后 5 条 9 位 `0206004xx`，库里统一 8 位 `020604xx`（历史导入做过归一化） | 按源表原样 / 归一化成库内规则 |
| 字段取值 | 截图库存 `02060401`=2409，删前备份库=2092；`预设售价1` 是 `****` 脱敏 | 按源表可见列 / 按备份库完整字段 / 只填核心列 |
| 空值语义 | 源表基本条码列全空、部分库存为空 | 脱敏与空格一律 `NULL`，**不要填 `0` 或 `''`** |
| 数量口径 | 「源表 29 条 vs 库里 27 条」不等于漏删 | 先查多出的行在**删前**库里是否存在（按编号 / 名称+规格 / 其它分类三路查） |

判据：库里是「编号/品名/规格/型号/主单位/辅单位/库存/辅数量」，源表是「商品编号/商品全名/…/基本条码/预设售价1」——**列头不一致就说明不是本系统页面**，别拿系统模板去套。

### B. 六步流程（删、插、改都走这一条）

1. **只读定位**：`PRAGMA table_info` / `sqlite_master` + 分类树递归 CTE，确认节点**唯一性**（同名节点、level、父链、子节点数）、页面查询口径（`Product.get_by_category()` 用 `WHERE category_id = ?`，**不递归**；叶子节点两种口径才相等）。交叉验证至少三路：按 id / 按编码前缀 / 按名称模糊。
2. **影响面预检**：分「DB 层强制约束」与「业务层软关联」两张表说清楚。前者查 `PRAGMA foreign_key_list`（入向 + 出向）、触发器、视图、`PRAGMA foreign_key_check`；后者查哪些表只存 `product_name`+`specification` 文本快照（**不存 product_id**），删主数据不破坏历史单据但会让 `Product.match_code()` / 语音 fuzzy「失明」。统计受影响的历史行数并明示。
3. **备份**：用 `sqlite3.Connection.backup()` 做 **WAL 安全在线快照** → `D:\BAK\worklog_YYYYMMDD_HHMM.db`；逐表比对行数 + `integrity_check=ok`；把回滚方式写进回复（停 5050 → 覆盖 `worklog.db` → 清 `-wal`/`-shm` → 重启）。别用裸 `Copy-Item`（WAL 下可能拿到不一致快照）。
4. **演练**：把备份载入 `:memory:`，先在副本上跑一遍目标 DELETE / INSERT，实测 FK 行为、rowcount、`integrity_check`、有无新增 FK 违规、分类节点是否仍在。**演练通过才碰生产库**。
5. **写入**：一次性维护连接 + 显式 id / 编号清单 + 事务 + `rowcount` 断言 + 双保险 `WHERE`（如 `id IN (...) AND category_id=141`）；**禁止 `LIKE '%xx%'` 模糊删**。任何断言失败立即 `rollback`，脚本非 0 退出。
6. **独立复核**：换一个进程、换一种查询方式读回**逐字段**比对；`integrity_check`；探活 5050；最后明示「遗留影响 / 未修项 / 完成-部分-未完成」三段状态。

### C. 三个必须记住的硬约束（本次踩出来的）

- ✅ **`product` 表悬空外键已修（2026-12-07 对账确认；以下含历史背景）**：2026-10-14 `DROP TABLE product_weight_categories` 后，`product.weight_category_id` 上的 `REFERENCES ... ON DELETE SET NULL` 曾留在 DDL 里，导致 `PRAGMA foreign_keys=ON` 下任何 INSERT / DELETE 报 `no such table: main.product_weight_categories`。**当前库已无此 FK 子句**：DDL 只剩 `FOREIGN KEY (category_id)`，列保留但无引用；内存副本 `FK=ON` 下 INSERT 成功（详见 §30）。「新增商品 / 删除商品目前都是坏的」的表述**已失效**。
  - 历史处置（当时）：维护连接 `PRAGMA foreign_keys = OFF`，前置断言「`weight_category_id` 非 NULL 行数=0」+「`voice_phrase_mapping` 引用=0」+ 演练通过；**不改 schema、不改应用连接**。真正修复的落库时点未记录，但结果已生效。
- **外部 sqlite 工具默认 `foreign_keys=OFF`**：绕开应用手工删不会触发 `ON DELETE CASCADE`，以后 `voice_phrase_mapping` 有数据就会留孤儿。要删就走应用连接或手工 `PRAGMA foreign_keys=ON`。
- **时间戳口径**：新行走实际库 DDL 的 `DEFAULT CURRENT_TIMESTAMP`（**UTC**），历史行是本地时间；`models/_init.py` 里写的是 `datetime('now','localtime')`，与实际库不一致。属既存 schema 差异，写入时不要擅自「修正」。

### D. 从截图 / 台账导入的识读防错

- **分块放大**：Pillow 按「行组 × 左右列块」裁成多张 3x LANCZOS 图逐行识读，再拼成**硬编码清单**（可核对、可复跑），不要凭整张图直接生成 SQL。
- ⭐ **括号 / 空格口径（2026-11-18 用户拍板，后续批次一律执行）**：从图片导入 `product_name` / `specification` / `model` 时，**图中所有括号一律写成半角 `()`**——即使图上印的是全角 `（）` 也转换，**不再按像素簇宽度判全/半角**；**图中出现的空格必须原样保留**，不省略、不合并、不新增（只差空格的两个 SKU 允许并存，见前文唯一约束说明）。此规则自 2026-11-18 起**仅约束后续批次**；已入库的 A级大度灰板(101) 等全角括号记录不回溯。
  - **2026-11-18 16:30 补充：下游快照也已半角化，回退已消除**（三页 `product_name`+`specification` 两列，shipping 30 / inbound 12 / loading 2 共 44 行；备份 `D:\BAK\worklog_20261118_162950.db`）。命中率 2847→**2871** / 846→**857** / 74→**76**（+37，超过最初基线 2860/853/74）——因历史快照存在全半角混写，统一后反而新命中。**主数据改文本记得连带文本快照表**（下游明细存的是 `(product_name,specification)` 文本快照、不存 product_id）。未动 `ocr_match_event`（审计事件）/ `product_units`（YPP 规则），二者非快照。
  - **2026-11-18 16:03 补充：存量 `product` 三列已一次性半角化**（74 行，品名 27 / 规格 46 / 型号 52；备份 `D:\BAK\worklog_20261118_160024.db`；`ADDED=0/REMOVED=0/CHANGED=74`、空格零改动、编号 1668 唯一）。**下游三页快照未动、用户接受 -20 条编号回退**（shipping -13 / inbound -7）——因 `Product.match_code` 对规格是精确匹配、不归一化括号。若日后要消除回退，另拍板「连带下游快照半角化」（演练测得 +15 改善）。**教训：改主数据规格/品名文本前，先在内存副本演练下游命中率 delta，别只改主数据就收工。**
- **找数据内在算术关系做断言**：本类商品满足 `库存数量 = 支数 × 每支码数 + 散码`（每支码数从 `aux_unit` 如 `1支=92码` 解析，支数/散码从 `aux_quantity` 如 `26支17码` 解析）。本次 17 行有数值全部通过（26×92+17=2409、49×100=4900）→ 能有效排除行错位 / 串行 / 数字看错。**以后同类导入必须复用这个校验思路**。
- **编号位数、8/9 位混用、规格写法差异**逐条写进清单并对照库；「看起来差不多」不算核对。
- **本次字段映射**（源表 → `product`）：`型号→model`、`基本单位→base_unit`、**`辅助单位→aux_unit`（值是 `1支=92码`，不是条码列！）**、`库存数量→stock_quantity`、`辅助数量→aux_quantity`；`barcode`/`cost_price`/`conversion_rate`/`preset_price` 留 NULL，`category_id=141`、`status=1`。
- 写入后按 `(product_name, specification)` 反查三页历史单据的编号回填命中率（本次出货 82/93、入库 78/108、装柜 5/5），把「文本快照规格写法不一致」量化出来，别笼统说「不受影响」。

### E. 明细表增删列的连带检查清单

1. 表头 / 服务端渲染行 / JS `buildXxxRow` **三处**同步；列宽百分比合计保持不溢出。
2. **全库 grep `tds[` / `cells[` / `nth-child(` / `children[`**：新增一列会让所有列索引整体 +1（本次行内编辑可编辑列从 `tds[3]` 起，保存后还要回写只读编号列 `tds[2]`）。顺带检查 `colspan` 警告行、搜索取值、行内编辑取值。
3. **共享模板按表头自适应，别写死列数**：`_smart_add_modal.html::buildShippingRecordRow` 三页共用，按目标表 `th.product-code-col` 决定补不补 td → 入库/出货 10 列、装柜 9 列（零回归）。页面差异（如未匹配占位）走 `window.productCodeMissingHtml` 钩子，由目标页定义、共享模板 `typeof` 检测后回退默认值，**别把页面专属文案硬编码进共享模板**。
4. **`_record_image_script.html::_ensureMatchColumn` 的逗号选择器按 DOM 顺序返回首个匹配**，列序变化后会把 AI 比对列插错位置 → 改成「先 `th.spec-cell`、再 fallback `nth-child`」。
5. **锁定旧实现的测试必须同步重写**（本次 `tests/test_inbound_product_code.py` 原来断言 `data-product-code` + CSS `::after`），并补 jsdom 结构验证（各页 td 数、AI 比对列位置）。
6. **改 `CLAUDE.md` 用「末尾追加 + 唯一命中」**，不要跨段落替换；改完跑 `tools/audit_claude_md_section_f.py` + grep 全量核对（见「踩坑点」与项目记忆里的 2026-10-09 事故）。

### F. 可复用脚本（都在 `tools/`，下次直接照抄骨架）

| 脚本 | 骨架 |
|---|---|
| `_delete_cat141_products.py` | 显式 id 列表 → WAL 在线备份 → FK=OFF → 断言链（前置 / rowcount / 行数 / integrity）→ 事务 → 独立复核说明 |
| `_insert_cat141_from_image.py` | 硬编码清单 → **算术自检** → 唯一编号 + 零冲突断言 → 备份 → FK=OFF 单事务插入 → **逐字段读回比对** |
| `_patch_inbound_code_column.py` | CRLF 模板多段替换，**每条替换断言命中次数 = 1**，避免静默漏改 |
| `_verify_inbound_code_column.js` | jsdom 加载模板，验证表头 / JS 建行 / 共享弹窗三页 td 数与 AI 比对列位置 |

**维护脚本通用写法**：二进制读写保 CRLF；`python -X utf8` 执行；含中文的脚本先落文件再跑；一次性脚本命名 `_` 前缀并留在 `tools/` 作审计凭证，不删除。

### G. 库存账本 ×10000 定点整数（2026-11-25 已落库）

- **物理口径**：4 表 8 列由 `REAL` 改为 `INTEGER` —— `stock_count_items(book_quantity, actual_quantity)` / `product_stock(quantity)` / `stock_ledger(quantity, raw_quantity, factor, balance_after)` / `stock_postings(posted_qty)`，物理值 = 人类数量 × 10000；`PRAGMA user_version = 2`（迁移事务内原子置位）。
- **唯一换算源头** `models/qty.py`：`QTY_SCALE=10000`、`to_i/to_q`、`QtyRow`（读取边界按列名 + `int` 值自动 /10000，字符串键 / 数字下标 / `list(row)` 全覆盖）、SQL UDF `QT()`（读聚合）/ `QTI()`（写）。`models/_db.py` 是全项目唯一连接入口，负责注册。
- **双模 + fail-closed**：`user_version<2` 且列为 REAL 时 QT/QTI 恒等，行为与迁移前完全一致；版本与列类型不一致（或混用）直接 `RuntimeError` 拒绝启动，绝不静默挑路径。
- **A1 口径更新**：定点模式 `balance_after` 是**整数精确累加、容差 0**；上文「余额比较一律容差 `1e-6`」只适用于 REAL 模式。`tools/verify_stock_balance.py` 已做双模适配：比较/累加在**物理整数**上做（容差 0），报告用 `to_human()` 显示人类数量，`--apply` 回写物理存储值；REAL 库行为不变，版本与列类型不一致仍 fail-closed。
- **`models/_init.py` 的 8 列 DDL 保持 REAL，不要改 INTEGER**：`CREATE TABLE IF NOT EXISTS` 只影响全新库，全新库若建成 INTEGER 而 `user_version=0` 会被 fail-closed 拒绝启动；`_rebuild_table_for_fk` 幂等（FK 齐全即跳过），实测在定点库上跑 `init_db()` 后 schema / 行数 / 数值 / integrity 全部 UNCHANGED。
- **测试口径不混用**：`tests/conftest.py` 用 `sqlite3.backup()` 复制（含 WAL 页），并把定点测试库反向归一化回 REAL + `user_version=0`，因为历史测试造数直接写人类数量；定点口径由 `tools/_qty_dual_mode_verify.py`（双库逐值对比）、`_qty_write_probe.py`（写入闭环 17/17）、`_qty_migrate_apply.py` SOP2 专门覆盖。需要跑定点测试设 `KEEP_FIXED_TEST_DB=1` 跳过归一化。
- **落库与回滚**：`tools/_qty_migrate_apply.py --apply --service-stopped`（默认 dry-run），四步 SOP 打包：WAL 备份 → 副本三脚本演练 → 显式清单 + 断言事务（逐值 round-trip / balance 重算 / audit_log / 版本号）→ 独立进程复核。备份 `D:\BAK\worklog_20261125_204715.db`；`stock_ledger` 重建是「流水只追加」唯一一次例外，已写 `audit_log`。回滚 = 停服 → 备份覆盖 `worklog.db` → 启动服务。
- **维护脚本双模**（21:10 收尾）：`tools/_qty_compat.py` 是共用单一源头（`qty_mode` / `to_storage` / `to_human` / `guard_legacy_seed`）。`_stage9_live_prep.py` 已按 `to_storage()` 适配；`_tmp_seed_stage7*.py` 是一次性种子脚本，加 `guard_legacy_seed()` **直接拒绝定点库**、不做静默换算；`_gen_stock_state_machine.py` 只在文档字符串里提到表名、无写库语句，无需改。
