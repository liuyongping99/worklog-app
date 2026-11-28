# -*- coding: utf-8 -*-
"""CLAUDE.md 定点更新（2026-11-26 全面体检）。唯一命中断言，不匹配则不落盘。

✅ 已于 2026-11-26 执行完毕（20 处定点替换 + §39 追加）。
重跑会因「命中数 != 1」而中止 —— 属预期，脚本本身是幂等安全的。


一次性脚本：跑完留作审计凭证（项目惯例 `_` 前缀留在 tools/ 不删）。
"""
import io, re, sys

ROOT = 'D:/worklog-app'
P = ROOT + '/CLAUDE.md'
CR = chr(13)
LF = chr(10)
CRLF = CR + LF

with io.open(P, 'r', encoding='utf-8', newline='') as f:
    raw = f.read()
raw = raw.replace(CRLF, LF)          # 统一成 LF 再做匹配
orig = raw
errors = []

def rep(tag, old, new):
    global raw
    c = raw.count(old)
    if c != 1:
        errors.append('%-28s 期望命中 1 次，实际 %d 次' % (tag, c))
        return
    raw = raw.replace(old, new)

def rep_re(tag, pat, new):
    global raw
    p = re.compile(pat)
    hits = p.findall(raw)
    if len(hits) != 1:
        errors.append('%-28s 正则期望命中 1 次，实际 %d 次' % (tag, len(hits)))
        return
    raw = p.sub(lambda m: new, raw)

# ---------------------------------------------------------------- 1. 技术栈
rep('R1 前端/Tailwind 失真',
"""- **前端**: 原生 JavaScript + Tailwind CSS（内联在模板 + `static/css/app.css`）""",
"""- **前端**: 原生 JavaScript + **手写语义 CSS**（`static/css/app.css` 929 行 / `mobile.css` 416 / `point-count.css` 104 = 1,449 行）
  - ⚠️ **2026-11-26 更正：作废「Tailwind CSS」的旧说法** —— 实测全库 `tailwind` 字样仅 22 处且**全在文档/注释里**；
    原子类命中数 `shipping-records.html` 2 处 / `stock.html` **0 处**。实际用的是 `.card` / `.card-title` / `.trends-grid`
    这类**自写语义类**。改前端时别去找 Tailwind 配置或 CDN —— 本项目**没有任何 Tailwind**。
  - **零构建步骤**：无 npm / 无 webpack，运行时不需要 `node_modules`（仓库根目录那个 `node_modules/` 是历史残留，不是依赖）。改完刷新即生效。""")

rep('R2 JS 模块行数',
"""- **JS 模块**: `static/js/` 下 13 个文件（4,752 行）；`common.js`（151 行）提供公共工具；`product_row_utils.js`（641 行）**目前仅装柜页引入**""",
"""- **JS 模块**: `static/js/` 下 13 个文件（**4,869 行**，2026-11-26 实测）；`common.js`（267 行）提供公共工具；`product_row_utils.js`（642 行）**目前仅装柜页引入**""")

# ---------------------------------------------------------------- 2. 数据库章节
rep('R3 数据库章节头',
"""## 数据库（47 张业务表，2026-11-21 实测）

> 库内共 **48 张表**（`sqlite_master` 实测，不含 `sqlite_sequence`）= 47 张业务表 + `_cleanup_safety_2026_07_30`（2026-07-30 数据清洗临时表，非业务表，可清理）。""",
"""## 数据库（47 张业务表，2026-11-26 实测）

> 库内共 **48 张表**（`sqlite_master` 实测，不含 `sqlite_sequence`）= 47 张业务表 + `_cleanup_safety_2026_07_30`（2026-07-30 数据清洗临时表，非业务表，可清理）；**64 个索引 / 0 个视图**（与 2026-11-21 快照一致，未变）。""")

rep('R4 行数漂移提示',
"""> ⚠️ **表行数是活库快照，会随使用漂移** —— 以 `python tools/_audit_claude_md.py` 的实测为准（2026-11-21 刷新）。""",
"""> ⚠️ **表行数是活库快照，会随使用漂移** —— 以 `python tools/_audit_claude_md.py` 的实测为准（**2026-11-26 已刷新**；逐表数字见文末「§39 2026-11-26 全面体检」）。""")

rep('R5 vehicle_maintenance 行数',
"""| `vehicle_maintenance`       | 车辆维护        | 8      |""",
"""| `vehicle_maintenance`       | 车辆维护        | 9      |""")

rep('R6 出货订单行数',
"""- 1,306 个订单 / 3,637 条记录 / 8,435 张图片""",
"""- 1,338 个订单 / 3,741 条记录 / 8,746 张图片""")

rep('R7 入库订单行数',
"""- 383 个订单 / 1,203 条记录 / 1,105 张图片""",
"""- 392 个订单 / 1,226 条记录 / 1,124 张图片""")

rep('R8 库存表行数',
"""| `product_stock`       | 当前库存（仓库 × SKU），`UNIQUE(warehouse_id, product_id)` | 0 |
| `stock_ledger`        | **库存流水，一切的唯一来源**，`UNIQUE(uniq_key)` 幂等全靠它<br>⭐ 阶段 1.5 加：`occurred_at`(业务日期) / `balance_after`(余额快照) / `unit_cost` / `amount`(成本预留,可空) | 0 |
| `stock_postings`      | 过账批次（一次点「过账」= 一个批次，status: posted/reversed） | 0 |
| `stock_posting_skips` | 过账跳过明细（待处理清单，5 种 reason_code） | 0    |
| `stock_counts`        | 盘点单（status: open/closed；⭐ 阶段 1.5 加 `as_of` 基准时点；⭐ 阶段 5 已接前端 `/stock-count`；⭐ 阶段 6 已接移动端 `/m/stock-count`） | 0    |
| `stock_count_items`   | 盘点明细，`UNIQUE(count_id, product_id)`；⭐ 阶段 5 用 `book_quantity`(建单快照) + `actual_quantity`(实盘)；⭐ 阶段 6 用 `counted_at` 当**并发冲突令牌**（秒级精度） | 0    |""",
"""| `product_stock`       | 当前库存（仓库 × SKU），`UNIQUE(warehouse_id, product_id)` | 102 |
| `stock_ledger`        | **库存流水，一切的唯一来源**，`UNIQUE(uniq_key)` 幂等全靠它<br>⭐ 阶段 1.5 加：`occurred_at`(业务日期) / `balance_after`(余额快照) / `unit_cost` / `amount`(成本预留,可空) | 135 |
| `stock_postings`      | 过账批次（一次点「过账」= 一个批次，status: posted/reversed） | 14 |
| `stock_posting_skips` | 过账跳过明细（待处理清单，5 种 reason_code） | 0    |
| `stock_counts`        | 盘点单（status: open/closed；⭐ 阶段 1.5 加 `as_of` 基准时点；⭐ 阶段 5 已接前端 `/stock-count`；⭐ 阶段 6 已接移动端 `/m/stock-count`） | 27    |
| `stock_count_items`   | 盘点明细，`UNIQUE(count_id, product_id)`；⭐ 阶段 5 用 `book_quantity`(建单快照) + `actual_quantity`(实盘)；⭐ 阶段 6 用 `counted_at` 当**并发冲突令牌**（秒级精度） | 30    |""")

rep('R9 库存已投产',
"""⭐ **阶段 3 过账落地后，这 7 张表在生产库仍是 0 行** —— 过账 API 已就绪但**前端按钮在阶段 4**，
目前还没有任何真实单据被过账。`product_stock` / `stock_ledger` 等从空表起步，库存靠「盘点」起算
（期初数不导入；`product.stock_quantity` 是建档时抄的目录图数字，不是实时库存）。""",
"""⭐ **2026-11-26 更新：库存已从「空表」转为「真实投产」** —— 阶段 4 前端按钮上线后已有实际单据过账：
`stock_ledger` **135** 行 / `product_stock` **102** 行 / `stock_postings` **14** 行 / `stock_counts` **27** 张盘点单
（`stock_count_items` 30 行）/ `stock_posting_skips` 仍 **0** 行（说明没有遗留的「没入账」待处理行）。
⚠️ **两条口径不变**：① 期初数仍**不导入**（`product.stock_quantity` 是建档时抄的目录图数字，不是实时库存）；
② `is_tracking=0` 的商品**对外显示仍是 0**，与「内部累计」是两回事。""")

rep('R10 daily_order_check 行数',
"""| `daily_order_check` | 用户手填的「当日单据总量」（日终盘点对账用）             | 3    |""",
"""| `daily_order_check` | 用户手填的「当日单据总量」（日终盘点对账用）             | 33   |""")

# ---------------------------------------------------------------- 3. 重要文件参考
rep('R11 app.py 行数',
"""- `app.py` — 220 行（`create_app()` 工厂""",
"""- `app.py` — **249 行**（2026-11-26 实测；`create_app()` 工厂""")

rep_re('R12 主 app.py 章节', r"### 主 `app\.py` — 应用入口（220 行，2026-11-20 盘点）",
       "### 主 `app.py` — 应用入口（**249 行**，2026-11-26 实测）")


rep('R13 蓝图表头',
"""### 蓝图（22 个蓝图 .py 文件 → 26 个 Blueprint 实例，按行数排序，2026-11-20 实测）""",
"""### 蓝图（22 个蓝图 .py 文件 → 26 个 Blueprint 实例，按行数排序；⚠️ 行数 2026-11-26 已重刷，路由数仍是 2026-11-20 快照）""")

rep('R14 模型层表头',
"""### 数据库层（19 个模块，2026-11-20 实测）""",
"""### 数据库层（**20 个模块**，2026-11-26 实测 —— 新增 `models/qty.py` 定点整数换算层）""")

rep('R15 模板表头',
"""### 模板（59 个文件 = 49 主目录 + 10 mobile/，共 25,070 行，按行数排序，2026-11-20 实测）""",
"""### 模板（**61 个文件 = 51 主目录 + 10 mobile/**，共 **26,470 行**，按行数排序，2026-11-26 实测）""")

# ---------------------------------------------------------------- 4. 目录结构里的计数
rep('R16 目录结构 models re-export',
"""│   ├── __init__.py         # 统一 re-export（46 行）""",
"""│   ├── __init__.py         # 统一 re-export（44 行）""")

rep('R17 目录结构 stock_posting 行数',
"""A2 单事务 + A1/A4 契约，1,036 行；`PostingSpec` + `SPECS` 白名单""",
"""A2 单事务 + A1/A4 契约，**1,195 行**；`PostingSpec` + `SPECS` 白名单""")

rep('R18 目录结构加 qty.py',
"""│   └── daily_check.py      # DailyOrderCheck 日终盘点（手填当日单据总量）（95 行）★""",
"""│   ├── qty.py              # ⭐库存账本 ×10000 定点整数换算层（QTY_SCALE / to_i / to_q / QtyRow / SQL UDF QT·QTI）★ 2026-11-25
│   └── daily_check.py      # DailyOrderCheck 日终盘点（手填当日单据总量）（95 行）★""")

# ---------------------------------------------------------------- 5. 待办清单新增
rep('R19 待办新增',
"""- [ ] 重复代码：`placement_count.js`(744) 与 `loading_placement_count.js`(768) 早期称约 90% 重复，但后者已反超 → 需重新评估哪些差异是有意为之，再决定是否参数化成单文件""",
"""- [ ] 重复代码：`placement_count.js`(744) 与 `loading_placement_count.js`(768) 早期称约 90% 重复，但后者已反超 → 需重新评估哪些差异是有意为之，再决定是否参数化成单文件

**2026-11-26 全面体检新增（详见文末「§39 2026-11-26 全面体检」）**：

- [ ] 🔴 **【安全】局域网暴露 + 无密码 + `/m/*` 可任意设身份** —— `setup_firewall.bat` 放行 5050 给 Private 网络，
      而登录是「选人即登录」无密码，`POST /m/stock-count/identity` 让任何人能写 `session.operator_id` → **账本可被未授权改写**，
      且 `audit_log` 记的是**被冒用的人名**。三个选项按成本排序：① 撤防火墙规则只本机用（1 分钟）② 给 `/m/*` 加共享口令（半天）
      ③ 启用 `staff.login_name` / `staff.password_hash`（**列已存在**，1~2 天）→ 建议 ② 先止血、③ 择期做
- [ ] 🔴 **【备份】`upload` 每日快照是「增量」不是「完整」** —— `tools/backup_upload_dir.py:169-191` 拿**前一天**快照当基准，
      未变文件 `continue` 不写进新快照 → 任意**单日目录**不能独立恢复（须连续两天合并才≈完整）；
      `--verify` 只比「源→当天」会**误报几千个缺失**；`prune()` 硬删最老快照时其中独有文件不可恢复。
      旧文案「每日一份完整快照」与实现不符。**建议改硬链接完整快照**：同卷 NTFS 硬链接，每天目录含全部文件名、
      物理只占当天增量（估 2.91 + 6×0.55 ≈ **6.2 GB**，比现状 8.61 GB 更省），删旧快照不丢独有文件（**需另补链式合并恢复工具**）
- [ ] 🔴 **【CI】无 CI + 33 条 pytest 长期红灯** —— 全量基线 33 failed / 1227 passed / 4 skipped / 8 errors
      （2026-11-23 记录；失败项全是 OCR/CLAHE/移动端渲染类既有欠账）。每次改造都靠「人工比对 failed 数」防回归，
      阶段 8/9 各花了一整轮。**建议加一个 GitHub Actions workflow**：只跑 `python -m pytest tests/ -q` + 断言 `failed ≤ 33`，
      把基线钉成闸门；再把 33 条修掉或标 `xfail` 写清原因 → 红灯归零才有信息量
- [ ] 🟡 **【拆分】`blueprints/ocr_engine.py` 已 4,065 行** —— 五引擎 + 三档预处理 + 后处理安全网 + mock 兼容全在一个模块。
      **连带技术债**：引擎白名单 `ocr_engine._VALID_ENGINES` 是唯一真源，但 shipping / inbound / loading 三个
      `ai-recognize` 端点**各自硬编码了一份 5 元组** → **加新引擎要改 4 处**。建议拆成 `ocr/engines/*` + `ocr/preprocess/*`，
      白名单只在 `__init__` 导出一份
- [ ] 🟡 **【前端一致性】`product_row_utils.js` 只被装柜页引用**（见上方同名条目）+ 页面 JS 全内联在模板里
      （`shipping-records.html` 2,813 行）→ 只能靠 jsdom 抽出来测，且**改公共文件不同步那两页**。
      建议抽出 `static/js/shipping_page.js` 之类，顺带让 `tools/check_inline_script_tags.py` 覆盖到
- [ ] 🟡 **【CDN】移动端三页从 jsdelivr CDN 拉 `opencv.js`**（`templates/mobile/{shipping,loading,inbound}-order.html`，
      用于 `mobile_blur.js` 的 Laplacian 糊图检测）→ 弱网/仓库场景会失效（已做 `typeof cv === 'undefined'` 放行兜底），
      且等于把可执行代码的供应链面交给第三方。建议把 `opencv.js` 落到 `static/vendor/` 彻底断链
- [ ] 🟡 **【文档】`/stock-ledger`（📜 库存流水页）从未写进 CLAUDE.md** —— 模板 + 端点 + 测试都已存在
      （`templates/stock-ledger.html` 166 行 / `blueprints/stock.py:340` / `tests/test_stock_ledger_page.py`），
      却在「路由结构」「重要文件参考」「目录结构」三处都缺席 → 已于 2026-11-26 补入 §39，**下次新增页面记得三处同改**
- [ ] 🟢 **【卫生】仓库根目录有历史残留**：`NUL`（0 字节，Windows 保留设备名，任何涉及它的命令都会出怪问题）、
      `models/__init__.py.bak`、`worklog.db.bak_20260926_{112321,141116}`（2 份旧备份散在根目录，恢复时容易拿错）、
      `debug.log` / `err.log` / `patch_lines.txt` / `_inline_check.db` / `loading-orders-*.png` 截图 /
      `output/` / `node_modules/`（本项目零构建步骤，这个不是依赖）/ `scratchpad.md`
      → 建议全部清走或加进 `.gitignore`（⚠️ **`upload/` 里的任何文件一律不许动**，见踩坑点 11）
- [ ] 🟢 **【文档口径】CLAUDE.md 的「技术栈」段曾写着「Tailwind CSS」，实测本项目根本没在用** —— 已于 2026-11-26 更正。
      教训见下方「踩坑点 12」""")

# ---------------------------------------------------------------- 6. 踩坑点新增
rep('R20 踩坑点 12',
"""## 数据库备份约定（2026-06-10 起）""",
"""### 12. ⚠️ 文档里写一个**项目里并不存在**的框架名，比不写更危险（2026-11-26 · 全面体检时发现）

**现象**：`CLAUDE.md` 的「技术栈」段连着好几个版本都写着「原生 JavaScript + **Tailwind CSS**」。
实测全库 `tailwind` 字样只有 **22 处，且全在文档/注释里**；模板里的原子类命中数是
`shipping-records.html` 2 处 / `stock.html` **0 处** —— 实际用的是 `.card` / `.card-title` / `.trends-grid`
这类**自写语义 CSS**。项目**从来没有** Tailwind 配置、没有 CDN、没有构建步骤。

**为什么危险**：CLAUDE.md 是本项目**唯一**的上下文载体，也是 AI 助手改造代码时的事实前提。
一旦它写下了一个不存在的框架名，助手就会去找「Tailwind 配置在哪」「类名怎么和 Tailwind 对齐」，
轻则绕远路，重则**引入一个项目根本不需要的构建依赖**，把「零构建步骤」这个核心优势毁掉。

**修法**：2026-11-26 已把技术栈段改成「手写语义 CSS」+ 明确写「本项目**没有任何 Tailwind**」。

**教训**：
- **文档里的每个技术名词都要能落到具体文件**。写「用 X」之前先 grep 一遍；写不出文件路径的，就是想当然。
- ⚠️ **同一个道理适用于「行数 / 表数 / 端点数」** —— 这些也是「会腐烂的状态」，不是「政策」。
  参见踩坑点 38（护栏随数据自愈）：**凡是「当前是什么状态」的描述，都要当成快照并定期重刷**。
- 关键机制都得配一个**守门脚本**，否则下次又会腐烂且没人发现：
  `tools/check_inline_script_tags.py`（内联 JS 语法）、`tools/check_product_integrity.py`（商品档案）、
  `tools/_audit_claude_md.py`（路由 / 表行数对账）。

## 数据库备份约定（2026-06-10 起）""")

if errors:
    print('XX 未落盘，命中失败：')
    for e in errors:
        print('   ', e)
    sys.exit(1)

with io.open(P, 'w', encoding='utf-8', newline=CRLF) as f:
    f.write(raw)
print('OK 定点替换全部命中，已落盘')
print('   字节数 %d -> %d' % (len(orig), len(raw)))
