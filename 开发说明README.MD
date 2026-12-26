# 丰源工作台 · 开发说明

Flask 单用户本地工作台，围绕「事后记账 → 任务流实时管控 + 证据链」演进，服务仓库管理 + 外贸装柜。

> **本文档定位：给人看的工程手册**——讲系统怎么搭、模块怎么实现、怎么跑起来、踩过哪些坑。
> 与另两份文档分工不同，别混用：
> - [`CLAUDE.md`](CLAUDE.md) = **给 AI 代理读的权威现状与守门规则**（口径 / 索引 / 待办）；
> - [`docs/reference/功能亮点.md`](docs/reference/功能亮点.md) = **面向人的功能介绍**（这东西能干什么、凭什么可信）；
> - 本文 = **工程实现手册**（架构 / 数据契约 / 启动配置 / 踩坑），查最新权威口径以 CLAUDE.md 为准。
>
> **数据快照 = 2026-12-23 实测**（表数 / 行数 / 文件数 / 图片数由 Python + sqlite3 只读实测；路由端点数同批刷新）。数字会随开发漂移，判断一致性以实测为准，刷新方法见文末「附录 C」。

---

## 功能亮点速览

> 完整版见 **[`docs/reference/功能亮点.md`](docs/reference/功能亮点.md)**——面向人讲「这东西到底能干什么」。

| # | 亮点 | 一句话 |
| --- | --- | --- |
| 1 | **拍照就能判定，不是拍照存证** | 行级图验「是不是这个货」/ 摆放图验「数量对不对」/ 换算规则验「支数对不对」，三条通路都给徽章，徽章人能覆盖 |
| 2 | **库存逐个 SKU 上线** | 2,119 个 SKU 中 646 个进了库存账本、617 个已启用；上线只有「盘点」和「归零」两个入口，**没有「改开关就上线」的后门**；「未启用」和「真 0」在界面上是两回事 |
| 3 | **知道 AI 的边界在哪** | 手写标签走「免 AI 比对标签图」、汇总行有安全网、糊图自动提示、判错能人工覆盖 |
| 4 | **流程合规靠系统拦** | 7 态状态机 + 证据闸门 + 13 动作 × 6 角色权限，缺证据不推进 |
| 5 | **脏标签的工程化处理** | 红章 / 反光 / 无表格线三档预处理（红章纯 R 通道分离 / 反光抑制 / 无表格线厚度两段修补）+ golden set 86 条门禁锁回归，真机反复调出来的 |
| 6 | **调提示词靠数据不靠感觉** | 215 条自适应提示词 + 按版本聚合绿黄红，能回答「这次改动提升了多少」 |
| 7 | **降低使用门槛** | 单据截图进明细 / 移动端免登录 / 拍照预填（只预填不过账）/ 日终纸单对账 / 📘 使用手册页（统计实时查库） |
| 8 | **主数据严谨** | 匹配不到就不给编号；改主数据要先在副本上演练下游命中率差值 |

**实测规模（2026-12-23）**：核心应用约 **3.48 万行**（`app.py` + `blueprints/` + `models/` = 509 + 23,495 + 10,756）+ 模板 **27,115 行**（63 个）+ 前端静态 **6,618 行**（js 15 + css 4）+ 测试 **3.86 万行**（186 文件）· **50 张表** · 16,288 个上传文件 · **7 个硬依赖** · **零构建步骤** · CI 三层闸门守门。

---

## 1. 项目概述

给单人 / 小团队自己用的工作台，**不是 SaaS**。从「记一笔出库单」演进到「骑手式实时管控 + 证据链」，现形成四条业务线 + 一条 AI/OCR 流水线 + 一套库存账。

| 业务线 | 核心实体 | 一句话描述 |
| --- | --- | --- |
| 基础记录 | 工作日志 / 错误经验 / 待办 / 车辆维护 / 消防检查 / 水电巡查 / 公司通知 | 经验沉淀 + 团队通知 |
| 订单三套 | 出货单 / 入库单 / 装柜单 | 订单 + 明细 + 行级图片 + AI 比对（同一套架构三份实现，端点同构、主键隔离） |
| 商品资料 | 商品单位 / 分类（3 级树）/ 产品 / 件数换算 / YPP 码基 | 2,119 个 SKU，码/支换算 + 自适应提示词 |
| 库存账 | 仓库 / 余额 / 流水 / 过账 / 盘点 / 归零 | 7 张表，逐 SKU 上线，只追加流水 |
| 任务流 | 任务 / 任务明细 / 证据照 / 事件历史 | 7 状态机：准备中→已装货→已点数→已到达→已卸货→已完成（+拒收/作废） |
| 独立点数 | 会话 / 图片 / 标记点 | 临时开会话拍照点数，不挂订单 |
| AI/OCR 流水线 | 标签匹配 + 证据链 | 五引擎（Moonshot / PaddleOCR / DeepSeek / MiniMax / PaddleOCR+MiniMax）+ 三档退化预处理 |

**用户视角关键事实**：

- 单人经营，既是业务运营者又是工具维护者；Windows 11 + PowerShell 5.1
- 自维护系统：代码、数据库、文档同仓演进，不做多租户/权限严格化
- 关键约束：先备份 + 精确 id 匹配 + 重要变更走备份，杜绝 2026-06-09 那种 db 误覆盖

### 一条明细行的完整链路（理解全系统的主线）

订单明细主要通过智能添加弹框的 OCR + LLM 路径导入，手敲为辅助。一条行从录入到核对经历：

- **a. 单据 OCR + LLM 结构化导入**：装车单 / 同价调拨单等纸质或截图单据 → PaddleOCR 抽文本 → DeepSeek / MiniMax 结构化为 JSON → 落 `*_records` 明细行（品名 / 规格 / 单位 / 数量 / 备注）。OCR 原文与 AI 原始返回存 `ocr_match_event.ocr_text` / `ai_raw_response`。
- **b. 行级图 + 摆放图**：每个明细行可挂**行级图**（`source='upload'` / `'ai'` / `'copy_paper_label'`，核对标签）和**摆放图**（`source='placement'`，清点支数）。两类图**同表不同 source**，可同时存在、互不干扰。
- **c. 行级图 OCR → LLM 与数据库规格比对**：PaddleOCR 取文本（缺色产品还抽背景色）→ 交大模型与该行数据库规格语义比对 → 产出 `match_status` + ✓⚠✗ 徽标。**比对只给结论、不改写品名/规格列**。
- **d. 摆放图点数 → 与备注期望比对**：点击计数 / 手动支数 / 卸货取负 → `effective_zhi`，与从备注拆出的期望值比对（① 期望支数 `compute_placement_expected_zhi`；② 期望散码 `parse_loose_yards`）。任一不一致 → `placement_match=False`，前端绿/红/黄徽章。
- **e. 免 AI 比对标签图**：手写不规则标签（拷贝纸 / 日本纸 / 快巴纸 / 腊光纸，品类 0105–0108）改用此通道上传，正常存档但**跳过 OCR 与 AI 比对**，避免必然误判 ✗。
- **f. 导入即校验**：明细落库时按换算规则当场对账（YPP 码基 / 件数换算），不匹配立即打标志，**不落库**（列表页现算）。
- **g. 分类提示词**：把原厂标签名称/规格映射到本系统品名规格，映射不上时调提示词交由 LLM 判别。

---

## 2. 技术栈

| 组件 | 技术 | 备注 |
| --- | --- | --- |
| 后端 | Python 3.12 + Flask 3.1.3 | 工厂模式 + 27 个 Blueprint 实例 |
| 数据库 | SQLite 3.45.3 (WAL) | 文件 `worklog.db`，50 张表，`user_version=2` |
| 前端 | 原生 JavaScript + **手写语义 CSS** | `static/css/app.css` 929 / `mobile.css` 438 / `point-count.css` 104 行；**⚠️ 本项目没有 Tailwind**（旧说法已作废，实测无 Tailwind 配置/CDN） |
| JS 模块 | `static/js/` 12 文件 / 4,220 行 | `common.js`(267) 公共工具；`product_row_utils.js`(665) 三页共用 |
| AI 视觉(云) | Moonshot Kimi k2.6 | 图片直接识别，`temperature` 锁死 1 |
| AI 结构化(云) | DeepSeek v4 Flash / MiniMax-M3 | OpenAI 兼容协议，基址可配 |
| OCR(本地 CPU) | PaddleOCR 2.10.0 | 双实例：`_ocr`（默认阈值）+ `_wrinkle_ocr`（低阈值，专攻褶皱） |
| 模糊匹配 | RapidFuzz 3.x | 标签行匹配 + 语音短语匹配 |
| 图片预处理 | Pillow 10.x | 旋转、背景色检测、文件魔数校验 |
| 语音转码 | ffmpeg（外部依赖） | webm → pcm_s16le 16k 单声道 |

**零构建步骤**：无 npm / 无 webpack，**运行时**不需要 `node_modules`。改完刷新即生效。

> ⚠️ **2026-12-26 更正**：此前文档写「根目录那个 `node_modules/` 是历史残留」—— **不对，它是依赖**。
> `tests/` 下 18 个 jsdom 契约脚本（前端契约的唯一防回归手段）要用它。现在依赖已**显式声明并锁死**：
> `package.json` + `package-lock.json`（jsdom `29.1.1` 精确版本，每条带 `resolved` + `integrity`），
> 装法 `npm ci`，需要 Node ≥ 20.19。**只有测试期需要，运行时不需要** —— 「零构建步骤」不变，
> 变的是「依赖从隐式变显式」。细节见 CLAUDE.md「node 依赖（仅测试期）」。

**依赖分档**：7 个硬依赖（Flask / openai / python-dotenv / rapidfuzz / Pillow / numpy / requests，顶层 import 缺了起不来）+ 7 个功能开关级依赖（opencv-python / paddleocr / paddlepaddle / torch / httpx 等，函数内懒加载，缺了只对应功能报错）。完整清单见 `requirements.txt`。

> ⚠️ **三个 cv2 包必须同版本**（opencv-python / opencv-contrib-python / opencv-python-headless）：都往 `site-packages/cv2/` 写文件，版本不一致 `import cv2` 直接报错。已在 `requirements.txt` 锁死同版本。

**OCR 架构（2026-12-10 已分层）**：ABC 基类 + 工厂模式。门面 `blueprints/ocr_engine.py`（1,181 行，保留 `PaddleOCREngine` + `get_ocr_engine()` + 常量），引擎类迁到 `blueprints/ocr/engines/`（`base.py` / `moonshot.py` / `deepseek.py` / `minimax.py` / `paddle_minimax.py` / `fallback.py`），横切职责在 `blueprints/ocr/{preprocess,product_knowledge,text_parse}.py`。5 个引擎共用 3 个 HTTP API（都走 `openai` 库），**别误以为要装 5 个包**。

**语音录入三档降级**（`POST /api/v1/voice/recognize`）：百度语音 API → LLM 纠错/补全 → 本地 RapidFuzz 兜底。`.env` 没配百度 key 就跳过第一档，功能不挂。实现拆在 `blueprints/voice_{pipeline,baidu,llm,fuzzy}.py`。⚠️ 百度语音不是 OCR 引擎，但同属 AI 集成。

---

## 3. 目录结构

```
worklog-app/
├── app.py                  # 应用入口（509 行，工厂 + 登录闸门 + 27 Blueprint 注册 + session cookie 加固 + 启动安全开关）
├── logging_setup.py        # 日志初始化（166 行，ContextVar + 线程上下文传播）
├── models/                 # 数据模型包（24 个 .py，56 个顶层类，49 张业务表）
│   ├── _init.py            # init_db() 建表 + 迁移（1,760 行）
│   ├── _db.py / __init__.py # get_db() + DB_PATH（29 行）/ re-export（79 行）
│   ├── _paths.py           # 仓库根目录唯一定义处（72 行）★
│   ├── _files.py           # 图片文件白名单安全删除（56 行，实体实现唯一）★
│   ├── _permissions.py     # Action 枚举 + can() 集中校验（149 行）
│   ├── orders.py           # 三大订单 10 模型 + OcrMatchEvent + UnifiedSearch（2,733 行）
│   ├── order_placements.py # 摆放图统一 Spec（三页同构收敛后，442 行）
│   ├── inventory.py        # ⭐库存 7 模型（1,422 行；A5 split_by_as_of / stock_map）
│   ├── qty.py              # ⭐库存 ×10000 定点整数换算层（QTY_SCALE / SQL UDF QT·QTI，177 行）
│   ├── category_prompt.py  # 自适应提示词（647 行）
│   └── basic.py / fire_check.py / utility_patrol.py / notice.py / products.py /
│       piece_conversion.py / point_count.py / tasks_flow.py / voice_mapping.py /
│       audit.py / audit_query.py / daily_check.py / stock.py   # 其余业务模型
├── blueprints/             # 52 个 .py（23 个蓝图文件 → 27 Blueprint 实例 + 18 辅助模块 + 10 个 ocr/ 子包）
│   ├── ocr_engine.py       # OCR 门面（1,575 行）+ ocr/ 子包（engines/ 6 引擎 + 3 横切模块，3,829 行）
│   ├── ocr_pipeline.py     # 行级图 OCR 共享层 RecordImageProcessor（511 行，三订单共用）
│   ├── ocr_review.py       # ⭐/ocr-review 样本审核页 + 决策 API（314 行）★ 2026-12-14
│   ├── _helpers.py         # 共享：图片校验 / YPP / 支数换算 / 导入即校验（1,603 行）
│   ├── _order_api_common.py# ⭐三单共享 REST 实现（603 行，8 个端点形状收敛为一份）★ 2026-12-16
│   ├── _order_write_gate.py# ⭐三单写端点角色门（101 行，表驱动）★ 2026-12-16
│   ├── _perm.py            # ⭐角色判定 helper（62 行）★
│   ├── _placement_common.py# ⭐摆放图家族统一实现（464 行）★
│   ├── _record_page_common.py # 页面级公共计算（103 行）★
│   ├── _upload_sign.py     # ⭐上传图片 URL 签名（89 行）★
│   ├── stock_posting.py    # ⭐过账服务层（1,359 行；PostingSpec + SPECS 白名单，三页共用写路径）
│   ├── stock_counting.py / stock_zeroing.py / inventory_engine.py  # 盘点 / 归零 / 折算引擎
│   ├── voice_*.py          # 语音三档管线（pipeline / baidu / llm / fuzzy）
│   ├── shipping.py(2,101) / inbound.py(1,642) / loading.py(1,319)  # 三大订单页
│   └── stock*.py / task_flow.py / point_count.py / audit.py / ...  # 其余蓝图
├── templates/              # 63 个 Jinja2 模板（53 主 + 10 mobile/，27,115 行）
│   ├── shipping-records.html(2,228) / inbound-records.html(2,016) / loading-orders.html(1,763)
│   ├── _record_image_script.html(1,181)  # ⭐三页共用行级图 JS（32 具名函数）
│   ├── _smart_add_modal.html(1,793)      # 共享智能添加弹框（OCR + 文本）
│   ├── _stock_posting_modal.html(871)    # 共享过账弹框（三页共用，window.STOCK_BIZ 参数化）
│   ├── _placement_count_modal.html(102) / _ypp_review_include.html(166) / _image_upload_modal.html(432)
│   ├── help.html(688)  # 📘 使用手册页（功能地图 + 5 条 SOP + FAQ，统计实时查库）
│   ├── ocr-review.html(300)  # ⭐OCR 样本审核页 ★ 2026-12-14
│   └── mobile/         # 10 个移动端页面（1,544 行）
├── static/                 # js 15 文件 4,777 行；css 4 文件 1,841 行；vendor/opencv.js 本地化（9.9 MB）
├── upload/YYYY-MM/         # 用户上传图片，按月分组（9 个目录 / 16,288 个文件）
│                           # ⚠️ 铁律：只增不删。任何脚本/命令都不许删这里的文件（见踩坑点）
├── log/YYYYMM/             # 业务日志（OCR/AI 落盘，按天分文件）
├── tests/                  # 186 个测试文件 / 39,042 行（+ 18 个 jsdom 契约脚本 + fixtures 132 个素材；L2 清单 629 条）
├── tools/                  # 主程序引用的工具代码（41 顶层 + recovery/ 10；被 app/blueprints/models/tests 真实 import）
├── scratchtools/           # 一次性代码 + 文档维护工具（gitignored）：建档脚本 / 对账 / 快照刷新
├── docs/
│   ├── guide/              # 活文档：database.md / 关键实现细节.md / 后端接口.md
│   ├── reference/          # 介绍与规划：功能亮点.md / roadmap.md / 任务流M1手册.md
│   ├── runbook/            # 操作流程：商品档案批量维护SOP.md
│   ├── history/            # 归档快照（日期写文件内首行）
│   └── superpowers/        # 技术设计方案与实施计划（specs/ + plans/，★ 规划稿非现状）
├── sql/                    # SQL 脚本（new.sql 商品分类标准源 / new_sqlite.sql 导入脚本 + 历史产物）
├── package.json / package-lock.json  # 仅测试期的 node 依赖声明（jsdom，锁死版本）；运行时不需要
├── CLAUDE.md               # AI 协作指南（权威现状）
├── 开发说明README.MD       # 本文档（人类工程手册）
├── start_server.bat / setup_startup.ps1 / setup_firewall.bat  # Windows 运维脚本
└── .github/workflows/      # l1-static.yml / l2-logic.yml / l3-full.yml 三层 CI 闸门
```

**脚本分流铁律**：`tools/` = 主程序引用的工具代码；`scratchtools/` = 一次性代码 + 文档维护工具（已 gitignore）。判定口径唯一硬标尺：**是否被主程序引用**，不引用即归 scratchtools。

---

## 4. 后端接口与数据库地图

### 4.1 路由规模

- **27 个 Blueprint 实例**（23 个蓝图 .py 文件 → 部分文件注册 2 个，如 `stock.py` / `point_count.py` / `stock_count.py` / `stock_zero.py` 各含 `bp` + `bp_api`）
- **310 个端点方法 / 308 条 rule**（2026-12-23 快照，`create_app().url_map` 口径，扣 Flask 自动补的 HEAD/OPTIONS）；蓝图装饰器 AST 口径 250 个端点函数
- 页面路由 74 条（含 `/m/*`），`/api/` 规则 105 条（装饰器口径）

逐端点详细说明见 [`docs/guide/后端接口.md`](docs/guide/后端接口.md)（唯一详述源，含接口设计原则 10 条）。**三页同构、主键隔离**是硬约定：出货 / 入库 / 装柜端点结构完全同构，但图片表与标记表各自独立。

### 4.2 数据库（50 张表）

| 域 | 表数 | 代表表 |
| --- | --- | --- |
| 基础记录 | 7 | work_logs / error_logs / todo_items / vehicle_maintenance / fire_checks / utility_patrols / notices |
| 三大订单 | 12 | shipping_orders / shipping_records / shipping_images / inbound_* / loading_order_* |
| 摆放图 | 3 | placement_images / inbound_placement_images / loading_placement_images（+ 各自 marks 表） |
| 商品资料 | 4 | products / product_units / product_categories / piece_conversions |
| 任务流 | 4 | tasks / task_items / task_images / task_events |
| 库存账 | 7 | warehouses / product_stock / stock_ledger / stock_postings / stock_posting_skips / stock_counts / stock_count_items |
| 审计 + OCR | 4 | audit_log / ocr_match_event / ocr_event_audit / category_prompts |
| 独立点数 / 日终 / 语音 | 5 | point_count_* / daily_order_check / voice_phrase_mapping |

**实测行数（2026-12-23）**：`product` 2,125 · `shipping_records` 4,354 · `inbound_records` 1,390 · `loading_order_records` 138 · `shipping_images` 10,780（其中 copy_paper_label 100 / placement 3,658）· `audit_log` 26,586 · `ocr_match_event` 6,260 · `category_prompts` 216 · `stock_ledger` 1,608 · `product_stock` 802（769 已启用）· `stock_postings` 262 · `stock_counts` 143 · `piece_conversions` 16 · `staff` 54 · `voice_phrase_mapping` 0（仍靠 RapidFuzz 兜底）。

**三条跨表口径**（细节去 [`docs/guide/database.md`](docs/guide/database.md)）：

1. **图片 `file_path` 存绝对路径**——渲染靠 `get_relative_path()`，删除走 `realpath` 白名单；换盘符必须批量改 DB 并同时验显示 + 删除。
2. **定点整数 ×10000**——库存 4 表 8 列由 REAL 改 INTEGER，唯一换算源头 `models/qty.py`；`user_version=2` 与列类型不一致时 **fail-closed 拒绝启动**。
3. **文本快照 + YPP**——下游明细存文本不存 product_id，改主数据要连带改下游；YPP = `product_units.yards_per_piece`（int×100）÷100.0。

---

## 5. 核心功能与实现

> 面向人的完整介绍见 [`docs/reference/功能亮点.md`](docs/reference/功能亮点.md)；逐节实现细节见 [`docs/guide/关键实现细节.md`](docs/guide/关键实现细节.md)。

### 5.1 三大订单（出货/入库/装柜）

**核心共性**：订单 → 明细 → 行级图（标签）→ AI 比对 → 人工覆盖 →（可选）摆放图。每张行级图跑一遍 OCR + 大模型比对，落 `match_status` + score，前端按 green/yellow/red 渲染徽章。

| 维度 | 出货 | 入库 | 装柜 |
|------|------|------|------|
| 页面路径 | `/shipping-records` | `/inbound-records` | `/loading-orders` |
| 移动端 | `/m/shipping-today` | `/m/inbound-today` | `/m/loading-today` |
| 模板行数 | 2,228 | 2,016 | 1,763 |
| Blueprint 行数 | 2,101 | 1,642 | 1,319 |
| 订单字段 | date/customer/order_num | date/supplier | date/customer/order_num |
| 自适应提示词 | ✅ 注入 | ✅ 注入 | ❌ 不注入（`with_supplement=False`） |
| YPP 核查页 | ✅ | ✅ | ✅ |
| 摆放图（实测张数） | 3,188 | 28 | 39 |
| 免 AI 比对标签图 | ✅ | ❌（待接入） | ✅ |
| `/re-ocr`（重跑 OCR） | ✅ 独占 | ❌ | ❌ |
| align 复制至出货 | — | ✅ | — |
| 库存过账 | ✅ 阶段 9 | ✅ 阶段 3 | ✅ 阶段 9 |

三页共用 `_placement_count_modal.html` + `static/js/placement_count.js`（805 行，API 前缀走 `window.PLACEMENT_API`）；图片表与标记表三页各自独立。

**统一 OCR pipeline**（`blueprints/ocr_pipeline.py`，`RecordImageProcessor`，三订单共用）：

```
[行级图上传]
    ↓ extract_ocr()
    ├── (use_cached=True) 从 ocr_match_event 查 record_ocr 缓存
    └── (未命中) PaddleOCR 抽字 + detect_bg_color（黑/白磅布三文治）
    ↓ classify()
    ├── DeepSeek.compare_single_record（优先，带自适应提示词）
    └── 失败/未配置 → RapidFuzz 本地降级
    ↓ persist_match()
    ├── 写 image.match_status / score / reason
    ├── 写 OcrMatchEvent('record_ocr' + 'ai_match')
    └── avg_conf < 0.5 时 append "[图像可能模糊，建议重拍]"
```

三套订单通过注入不同的 `image_model` 共用同一处理器；`ocr_engine_getter` 用 lambda 包裹，让测试 `mock.patch('blueprints.shipping.get_ocr_engine')` 能穿透到 pipeline。

**订单级图特殊字段**：`source_tag`（备货照/装车照/归仓照，移动端用）+ `rotate_deg`（90/180/270，拍照方向修正）。**汇总行安全网** `_filter_summary_items()` 用 5 种检测过滤 LLM 未跳过的汇总行，所有引擎统一后处理。

### 5.2 图片核对三通路（核心）

订单页核心能力是**三条各自独立的核对通路**，而非「拍照存证」：

| 通路 | 回答的问题 | 判据 | 出货实测用量 |
|------|-----------|------|------------|
| **行级图** | 这张标签**是不是这个货**？ | OCR → 大模型按「品类/颜色/厚度/加面」语义比对 → ✓⚠✗ | 9,733 张图；match_status green 1,848 / yellow 249 / red 138（大量图未跑 AI） |
| **摆放图** | **数量**对不对？ | 点击计数 / 手动支数 → 与备注反解期望值比对 | 3,188 张图 · 12,069 个标记 |
| **换算校验** | **支数/件数**换算对不对？ | 41 条 YPP 码基 + 16 条件数换算规则，反解备注对账 `quantity` | 备注写法 `X支*Yy` / `X支+Yy` |

**摆放图 11 个端点**（三页同构，`<page>` ∈ `shipping` / `inbound` / `loading`）：

| 端点 | 方法 | 用途 |
|------|------|------|
| `/api/v1/<page>-orders/records/<id>/placement-images` | POST / GET | 上传 / 列出 |
| `/api/v1/<page>-orders/placement-images/<id>` | GET / DELETE | 单图详情 / 删除 |
| `.../detect` · `.../mark-scale` · `.../loose-count` | POST | 自动检测 / 标记缩放 / 散码录入 |
| `.../manual-count` · `.../unload` · `.../marks` | POST | 手动支数 / 卸货取负 / 追加标记 |
| `.../marks/last` | DELETE | 撤销最后标记 |

**点数口径**：

```
支合计   = Σ(manual_count if not None else n_marks)   # 手动支数优先
散码合计 = Σ(loose_count)
卸货取负 = is_unload=1 → 整体取负
期望值   = compute_placement_expected_zhi(remark, qty, unit)
```

`unit ∈ 支/令/张/桶` 且备注无支数时，**用 quantity 兜底**。

### 5.3 免 AI 比对标签图（`source='copy_paper_label'`）

拷贝纸 / 日本纸 / 快巴纸 / 腊光纸（品类 0105–0108，注：DB 品类标准叫「腊光纸」，实际 shipping_records 4 行都用「蜡光纸」，代码关键字含两字）标签是**手写不规则信息**，跑 OCR 必然误判 ✗。改走此通道上传：

| | 普通行级图 | 免 AI 比对标签图 |
|---|---|---|
| `source` | `upload` / `ai` | `copy_paper_label` |
| 跑 OCR | 是 | **否** |
| 跑 AI 比对 | 是 → 徽章 | **否** |
| 上传后耗时 | PaddleOCR + DeepSeek | 无，仅落盘 |

页面显示的仍是数据库品名/规格——识别结果不回写。判定走单一谓词 `_is_no_ai_match_item()`（关键词 + 品类码 0105–0108），五层消费：后端硬拦截（普通 `/images` 端点对该品类直接 400）/ 整单 `ai-match` 过滤 / PC 标签按钮守卫 / 移动端改渲染「📷 标签」/ 字段富化。⚠️ **入库页尚未接入**（缺端点 + 前端守卫 + 移动端按钮）。

### 5.4 库存账本（阶段 1→9，2026-11-16 起）

**7 张库存表**：warehouses / product_stock / stock_ledger / stock_postings / stock_posting_skips / stock_counts / stock_count_items。页面：`/stock` / `/stock-ledger` / `/stock-count` / `/stock-zero`。

**⛔ 写路径单一实现**——`blueprints/stock_posting.py` 抽了 `PostingSpec` + `SPECS` 白名单，**入库 / 出货 / 装柜共用同一条 `post_order`**，唯一差异是 `sign`（+1 加库存 / −1 减库存）：

| 业务 | 过账 | 冲销 | 状态 |
|------|------|------|------|
| 入库 | `POST /api/v1/inbound-orders/<id>/post` | `.../reverse` | `.../stock-status` |
| 出货 | `POST /api/v1/shipping-orders/<id>/post` | `.../reverse` | `.../stock-status` |
| 装柜 | `POST /api/v1/loading-orders/<id>/post` | `.../reverse` | `.../stock-status` |

**账务契约（A 档唯一口径，详见库存方案 §3.9 v3.1）**：

- **只追加**——`stock_ledger` 3 个守卫触发器禁 UPDATE/DELETE/复用 `uniq_key`；红字冲销写 `is_reversal=1` 的负数流水，**原流水永不删改**。触发器只做 `RAISE(ABORT)` 守卫，**禁承载业务计算**。
- **幂等三防线**——行级 `uniq_key`（`inbound:{record_id}` / `outbound:{record_id}` / `loading:{record_id}`）+ `BEGIN IMMEDIATE` 写锁 + UNIQUE 兜底；**禁用 `OR REPLACE` / `OR IGNORE`**（`recursive_triggers=0` 时不触发 DELETE 触发器，能无声把流水 10 改成 999）。
- **`balance_after`** 逐笔链连续（容差 `1e-6`，余额可重算）；**`occurred_at`** = 订单头 `date`（业务日期），不是记账时刻。
- **单一连接 `BEGIN IMMEDIATE`**；改账注入 `operator_id`；已过账不可解锁（A6 守卫 403）。
- **定点整数 ×10000**——`models/qty.py` 唯一换算源，`user_version` 不匹配 fail-closed。

> **成本 V1 只数量账**，表中 `unit_cost` / `amount` 列已预留但不写。

### 5.5 逐个 SKU 上线 · 盘点 · 归零 · 启停（阶段 5→7）

**A8「重新启用」只有一个入口**——UI 无「直接启用」按钮：

```
未启用 → [去盘点启用] → 盘点单 → 录实盘数 → 提交 → is_tracking=1
已启用 → [停用]
```

| 动作 | 余额 | 写流水 | `is_tracking` | 入口 |
|------|------|--------|----------------|------|
| 盘点 | = 实盘数 | ✅ `adjust` | 0 → 1 | 盘点单提交 |
| 归零 | → 0 | ✅ `adjust` | 强制 1 | `/stock-zero` / 盘点单「一键归零」 |
| 停用 | **不变** | ❌ **不写** | 1 → 0 | 库存页行级按钮 |
| 重新启用 | 校准成实盘数 | ✅ `adjust` | 0 → 1 | **只能走盘点 / 归零** |

- ⚠️ **停用不写流水**——数量没变，流水是「数量变化」唯一来源。
- ⚠️ **过账不改变启用状态**——`is_tracking=0` 的商品流水照记、内部累计照加，对外仍显示 0。
- ⚠️ **「未启用」与「真 0」是两回事**——未启用恒显示 0 + 灰色角标。

**当前覆盖（2026-12-11）**：2,119 个 SKU 中 646 个进了库存表、617 个已启用，其余显示「未启用」。要扩大覆盖**只能走盘点或归零**（不能直接改 `is_tracking`，否则余额无可信基线）。

**盘点单**（阶段 5）是一张单据不是弹框：建单 4 种范围 → 失焦即存 → 批量粘贴回填 → **A5 提交确认** → 提交。⭐ **A5 时点口径**：`差额 = 实盘 − 基准余额 − 期间变动`，「基准余额 + 期间变动」恒等于当前余额 → 先数货后入库 / 先入库后数货，提交后余额都 = 实盘数。**提交不可撤销**（已提交单据改/删/重提都 409）。

**移动端盘点**（阶段 6，`/m/stock-count`）只负责「把同一套 API 用起来」：大按钮 + 失焦即存 + 按分类分组 + 拍照预填。⭐ **不新增任何写路径**（静态断言守着）；**拍照预填只填候选、绝不过账**。

### 5.6 导入即校验（数量 ↔ 换算规则当场对账）

| 轨道 | 触发条件 | 规则来源 | 结果字段 |
|------|---------|---------|---------|
| **YPP（码基）** | 商品配了 `is_usingyardforcounting=1` | `product_units.yards_per_piece` | `mismatch` |
| **件数换算（按件收）** | 命中 `piece_conversions` | `piece_conversions.units_per_piece` | `piece_mismatch` |

- 期望值 = `pieces × 每支/每件值 + loose`；备注用 `*` 显式写了单支/单件值 → **以备注为准**
- 偏差 ≤ 0.01 视为一致；单支/单件偏差 `info`（粉），多支/多件偏差 `warn`（红）
- **不落库**——mismatch 完全由「备注 + 数量」决定，落库反而要处理三页 × 迁移 × 备注一改就过期；列表页现算
- 响应体字段名与列表页 `item` 同名，前端**优先消费服务端值**，仅三个标志全 `undefined` 才本地重算
- ⚠️ **别按 `unit` 分流**——实测确有 `unit='支'` 但数量实为码数的行，按 unit 守卫会漏掉

### 5.7 日终盘点（纸面单据对账）

纸质出货单单号 `TD-YYYY-MM-DD-NNN` **本身不连续**（单号有跳号），光看系统编号判断不出少录几单。解决：日终手填**纸面单据总数**，与系统实际录入单数当场对账。

| 条件 | status | label |
|------|--------|-------|
| 没填 | `unfilled` | 未盘点 |
| 系统单数 == 手填 | `ok` | ✓ 对上 |
| 系统单数 < 手填 | `short` | ⚠️ 还差 N 单没录 |
| 系统单数 > 手填 | `extra` | ⚠️ 比手填多 N 单 |

副提示 `flags`：`empty_records`（录了单没填明细）+ `unlocked`。**不做单号断档检测**（噪音太大）。REST：`GET` / `POST` / `DELETE /api/v1/shipping-orders/daily-check`。表 `daily_order_check` 有 `scope` 列，后续接另外两页零改表。

### 5.8 任务流（M1，7 状态机）

**主线**（`task_flow.ALLOWED_TRANSITIONS`）：准备中 → 已装货 → 已点数 → 已到达 → 已卸货 → 已完成（异常支：已拒收 / 已作废）。

**推进闸门**（`EVIDENCE_GATES`，按 `to_status` 取 Action）：

| 跳转 | 必填证据照 | 额外 |
|------|-----------|------|
| 准备中→已装货 | — | 已指派司机 + coding_status ∈ {无需打码, 打码完成} |
| 已装货→已点数 | 装车照 | `can(op, Action.LOAD, t)` |
| 已点数→已到达 | 点数标签照/整体照 | `can(op, Action.COUNT, t)` |
| 已到达→已卸货 | 卸货照 | `can(op, Action.ARRIVE, t)` |
| 已卸货→已完成 | 签收单 | `can(op, Action.UNLOAD, t)` |

**异常处理**：司机退单（已装货→准备中，需退单照 + 解绑司机车辆）/ 任务作废（仅准备中）/ 整单退回（上传退货照 → 自动生成负数量退货任务）。**权限矩阵**：`can()` 集中校验，13 种 Action × 6 角色。

⚠️ **这是半成品**——`tasks` / `task_items` / `task_images` / `task_events` 4 张表全 0 行，状态机与权限都写好了但没第二个人用过；打码三操作 `coding-claim`/`coding-done`/`coding-release` 仍 501 占位（M2）。

### 5.9 OCR 引擎抽象层（五引擎 + 三档预处理）

| 引擎 key | 类 | 类型 | 适用场景 |
|----------|-----|------|----------|
| `moonshot` | `MoonshotEngine` (kimi-k2.6) | 云端视觉 | 手写单据、复杂排版，图片直接识别 |
| `paddleocr` | `PaddleOCREngine` | 本地 CPU | 免费离线 OCR，打印单据效果好 |
| `deepseek` | `DeepSeekEngine` (v4-flash) | 云端结构化 | PaddleOCR 文字 → LLM → JSON |
| `minimax` | `MiniMaxEngine` (M3) | 云端多模态 | DeepSeek 截断时自动 fallback（API 可调，前端不暴露） |
| `paddleocr_minimax` | `PaddleOCRMiniMaxEngine` | 复合（**前端默认**） | PaddleOCR 抽字 → MiniMax 结构化，失败降级 DeepSeek |

**兜底链**：Paddle 失败 → MiniMax 看图兜底；Paddle 成功 → MiniMax 文本 → DeepSeek 文本；DeepSeek 截断 → MiniMax 看图。OCR 文本喂给 MiniMax / DeepSeek 的提示词是**同一份并集**（md5 `458694ae88946701e26e5c9247a58346`），单一来源不复制。

**三档退化预处理**（`ocr_preprocess_kind(product_name)` 判定；2026-12-15 优化，详见 `docs/guide/关键实现细节.md` §17）：

| kind | 触发品名 | 处理 |
|------|---------|------|
| `KIND_FORM_NOLINES` | 磅布三文治（plain 普通族） | 固定 4 行分段 + 逐行 OCR（低阈值 `_wrinkle_ocr`）+ 倾斜自动回正 + **厚度行两段修补**（文字 ROI 裁剪 → 放大 2× → 锐化 / 锐化兜底，命中即停、只回填厚度行） |
| `KIND_GLARE` | 无纺布 / 环保族（无红章） | 透明膜反光抑制（多尺度 Retinex）；环保族走「原图 + glare」两遍取优 |
| `KIND_REDSTAMP` | 杂胶/纯胶/鱼鳞布/HA猪皮纹/环保磅布三文治 | **纯 R 通道单遍**（红章墨在 R 通道淡出、章下黑字保留；不再是四遍取优）；缺厚度 → 锐化兜底 / 环保族 glare 兜底 / 厚度吞色号粘连 glare 兜底 |

**2026-12-15 红章与无表格线优化要点**：
- **红章（redstamp）**：四遍 OCR 取优（原图/擦除/锐化/灰度）+ orig 首行修补 → **纯 R 通道单遍**（`_r_channel_for_redstamp`，单遍 ~1.7s vs 旧 ~7.5s）。旧取优首键 `\d+\.\d+` 不查边界把 `10.8`/`6.6` 当有效厚度、字符更长反而胜出（#5778 真值 0.6 被读成 6.6）；49 张白名单实测 R 单遍 47/49 vs 四遍取优 43/49、0 例「四遍对 R 错」。红章确认加**深红核心双条件**（占比 ≥0.3% 且深红核心 ≥0.00002，防反光/粉红底纸误判，#3350）；缺厚度锐化窄兜底 `_redstamp_sharp_fallback`（只手写厚度场景）。
- **无表格线（form_nolines）**：磅布两族分流（eco 环保族→redstamp/glare，plain 普通族→form_nolines）；仅此分支启用**倾斜自动回正**（`|角|≥1.5°` 才转，11–16ms/张）；**厚度行两段修补** `_extract_form_lines`——第一段 `_upscale_for_form_ocr`（裁剪 → bicubic 放大 2× → 轻量锐化，三段缺一不可，#4768）、第二段 `_sharpen_for_ocr` 锐化兜底（褶皱截断 `厚度：1`），只回填厚度行。
- **窄触发兜底**：环保族 glare 双遍/缺厚度补 glare（#3350）、厚度吞色号粘连补 glare（#4810，`0.64014色`→`0.6-014色`）、None 分支小数点丢失补灰度（#5614，`80`→`0.8`）——正常样本零额外开销。
- **2026-12-16 补强（#5337）**：深色背景照片先定位**白标签纸面/纸面内暗字 ROI**（旧 `gray<80` 会把深色塑料膜当文字导致 ROI 全图），倾角估计改用纸面内文字掩膜（避免高光把 3.1° 估成 1.5°）；合并评分厚度必须有小数（`2m` 不再顶掉 `1.2mm`）且品名命中产品词典加分；回正后仍缺小数厚度时退回未回正原图重跑窄兜底。
- **2026-12-16 glare 兜底窄触发**：`form_nolines` 原先每张图都无条件补跑 glare 分行（11 次 OCR，多花 ~10–12s/张），14 条样本实测仅 3 条受益。现仅当主结果残缺（行数 <4 / 有空行 / 无小数厚度 / 品名缺失或未命中产品词典）才补跑 glare，完整样本跳过；两出口共用 `_form_nolines_glare_fallback`。14 条回归结果与基线 14/14 一致、8 条跳过 glare（~17s→~7.5s）。收尾：文本出口把厚度单位单个 `m` 补成 `mm`（`厚度：1.2m` → `1.2mm`）；清掉 form_nolines 链路 `bg_color` 死参数。
- **2026-12-16 删重复 OCR 调用 / 简化分支**：`_extract_form_lines_raw` 的 6 带改为按需补跑（4 带 + 整图合并已完整就跳过，省 6 次 OCR ≈2.4s/张；14 条 7 条跳过、13 同基线、#1144 品名改善、0 退化）；两出口 ~90 行重复分支收敛为共享 `_run_ocr_lines` + `_finalize_ocr_text`。golden set 21 passed（161.07s，#4768 10.85s→8.39s）；相关测试 340 passed / 1 xfailed / 120 subtests。
- **回归门禁**：golden set 86 条全 `gate`（`tests/ocr_golden_set.json`，只锁结果不锁路径；2026-12-16 由 20 条扩至 86 条），改 OCR 路由/预处理后跑 `python -X utf8 scratchtools/_run_ocr_gate.py`。

⚠️ **紧凑表格单据不要走 `KIND_FORM_NOLINES`**——那是给无表格线磅布标签用的；装车单行距 8–12px，`_adaptive_y_threshold` clamp 已收紧到 `[5, 20]`。

### 5.10 自适应提示词 + OCR 事件审计

每条提示词 = `scope(category|spec) × category_code(精确) + prompt_text(规则描述)`。AI 比对前由 `CategoryPrompt.compose_for_record()` 拼进 prompt。实测 **215 条提示词**。管理端 `/manage/category-prompts` 支持列表 + 编辑 + 批量导入；yellow/red 时一键生成「建议补充提示词」草稿（模板化，不调 LLM）。

**OCR 事件审计** `/audit/ocr-events` + 3 个 API（aggregate / records / export.csv）。实测 `ocr_match_event` 5,534 条（record_ocr 2,597 / ai_match 2,463 / human_verify 474），prompt 版本 compare_rows_v1 10 / v2 552 / v3 1,901 → **能回答「这次改提示词到底提升了多少」**，不靠感觉调参。CSV 导出带 `=+-@` 公式注入防护。

### 5.11 移动端（`/m/*`，免登录）

| 端点 | 用途 |
|------|------|
| `GET /m/` | 移动端入口（聚合今日出货/入库/装柜） |
| `GET /m/{shipping,inbound,loading}-today` | 当天分组列表（带 ⚠待确认/✕不符/✓通过 聚合） |
| `GET /m/{...}-today/order/<oid>` | 订单详情（拍照按钮 + 摆放图状态 + 颜色提示） |
| `GET /m/stock-count` · `/<id>` | 移动端盘点（阶段 6） |

`/m/*` 全在 `app.py._AUTH_PUBLIC_PREFIXES` 白名单里，**免登录**便于微信里点链接直接用——意味着端点本身不能假设有 session。移动端拍照带 `rotate_deg` 修正横竖屏；整体图按 `source_tag` 分组显示；糊图检测用本地 `static/vendor/opencv.js`（已断 CDN）。

### 5.12 语音录入 / 独立点数

**语音管线**（仅出货页入口）：浏览器录音 webm → ffmpeg 转 pcm → 百度 ASR（30 天 token 缓存）→ DeepSeek 切句 → 候选匹配（① `voice_phrase_mapping` 用户确认过的优先 → ② RapidFuzz 在 product 表 fuzzy → ③ DeepSeek 兜底给 Top 30）→ 用户确认 → 写映射 + 批量插明细。子模块拆在 `voice_{baidu,fuzzy,llm,pipeline}.py`。

**独立点数**（`/tools/point-count/`）：`point_count_*` 3 张表，完全独立于订单——开会话 → 连续拍照 → 标记支/散码 → 导出 CSV，不挂订单。

### 5.13 基础记录 / 人员车辆 + 登录

**基础记录**：`/experience` / `/errorlog` / `/todolist` / `/vehicle-maintenance`（可改记录 + 每条挂多图）/ `/fire-checks`（状态按「遗留事项是否为空」自动推导）/ `/utility-patrols`（度数留空=NULL 不填 0，状态按故障信息自动推导）。

**登录闸门**：`_require_login` 保护除 `/static` `/api/` `/m/` `/upload/` 外所有页面。session 模型 = `session['operator_id']`（int, Staff.id），**无密码，选人即登录**。多人化时只加密码层，gate 不变（`staff.login_name` / `password_hash` 列已存在未启用）。`inject_current_operator` 主动 `session.pop` 失效 operator。

**角色门（2026-12-16 A 档 · 行为变更）**：`can()` 此前**只在 task_flow 被调用** → 三单写端点 / 库存改账 / 审计导出 / 商品主数据全都裸奔（实机：打码角色能改删他人订单与行级图、能导出 20MB 审计 CSV）。现在统一走 `blueprints/_perm.py`：改单 / 删图 / 人工核查 → 文员·调度·仓管；审计导出 → 文员·调度；成本价与库存改账 → 文员·调度·仓管；签收完成 → 本单司机或文员/仓管。权限检查插在端点**最前面**（未授权时**不泄露**「记录是否存在」）。口径集中在 `models/_permissions.py` 一处，改那里即可全局生效。

**A 档补漏（2026-12-16 · 独立复核后）**：A 档只接了「三单共享实现」的 6 个写端点，三单蓝图自己的写端点仍裸奔（实测「打码」能建单/加明细/改单头/删明细）→ 现在`blueprints/_order_write_gate.py` 用**蓝图级表驱动闸门**按「方法+路径」统一拦：建单/改单头/加删改明细/AI判定/人工核查 → `EDIT_ORDER`/`MANUAL_VERIFY`（文员·调度·仓管）；**现场采集**（拍照/摆放图/打点/拷贝纸）单独一类 `CAPTURE`（文员·调度·仓管·司机·搬运）——只加证据、不改单据，别把现场作业卡死。摆放图 OpenCV 重检(`detect`)与任务证据照上传/删除也接了同一套口径；人员档案另接 `MANAGE_STAFF`（调度·文员·仓管）——此前「打码」能 `POST /staff/add` 造出 `role=调度` 账号（提权链）。另修：`ocr_match_event` 迁移的回填**动态生成**（只引用实际存在的表）+ 失败中止启动（此前老库恢复会静默缺 `record_source` → 人工核查全线 500）；移动端 `/m/*` 未登录时给「👤 选我」入口（`/login?next=`，登录后回原页）——此前移动端没有身份入口，而写操作要求 `operator_id` → 现场拍照/确认/点数全是 401。另修 `app.py` 停用复检的 `except: pass`（注释写 fail-closed、代码实际 fail-open）→现在身份不可验证时**写操作直接拒 401**。

**免登录的边界（2026-12-16 A 档）**：
- `/upload/**` 原来认 `session['mobile_guest']`（访问一次 `/m/` 就打上的**全局布尔**）→ 任何人访问一次 `/m/` 就能下载 `upload/` 下**任意**文件（实测 1.15MB 标签照 200 直接取走，「只拿到 URL 的人取不到」根本没成立）。已改成**签名 URL**（`blueprints/_upload_sign.py`：按路径签 + 1 小时 TTL，模板写 `{{ upload_url(path) }}`）。
- `POST /m/stock-count/identity` 原来直接写 `session['operator_id']` → 任何人可**铸造**任意身份（含文员）。现在发**盘点专用**作用域身份（`op_scope='stock_count'` + 12h TTL：只能调 `/api/v1/stock/counts/*`，其余 API 403、其余页面送回盘点页），领身份还要**能盘点**（文员/仓管）且有频次限制。
- ⚠️ 「选人即登录」是既定模型（`/login` 同样不校验密码）—— 本次只收窄**免登录页面那个入口**的权限半径；认证本身（密码 / PIN）需要产品决策，是下一批的活。

**人员档案**：6 种角色（司机/调度/搬运/打码/仓管/文员）+ 软删 + 启用。⚠️ 当前 `staff` 54 行中多为测试残留（见待办）。

---

## 6. 共享子页面（7 个共享 include）

| 文件 | 行数 | 引入位置 | 用途 |
|------|------|----------|------|
| `_image_upload_modal.html` | 432 | 三大订单页 | 订单级 + record 级图片上传（粘贴/选文件/旋转 90°） |
| `_smart_add_modal.html` | 1,793 | 三大订单页 | 智能添加明细：📷 AI 图片识别（四引擎可选，默认 PaddleOCR+MiniMax）+ 📝 文本输入 |
| `_record_image_script.html` | 1,181 | 三大订单页 | 行级图所有交互：徽章列动态插入、异步 OCR+AI、人工确认、re-ocr/fuzzy/ai-judge/ocr-detail |
| `_placement_count_modal.html` | 102 | 三大订单页 | 摆放图交互式清点弹框（三页共用） |
| `_stock_posting_modal.html` | 871 | 三大订单页 | 过账弹框 + 冲销二次确认（参数化 `window.STOCK_BIZ`） |
| `_voice_input_modal.html` | 129 | 出货页 | 语音录入弹框 |
| `_ypp_review_include.html` | 166 | 三页 YPP 核查页 | 共享 YPP 核查逻辑 + 样式（三页 YPP 页都只是壳） |

**前端模块**（`static/js/` 15 文件 / 4,777 行）：`common.js`(267) 公共工具 + 页内确认框；`product_row_utils.js`(731) 三页共用；
`placement_count.js`(807) 摆放图三页共用；`no_ai_label.js`(68) 免 AI 标签图（三页）；`voice_input.js`(285)；
`record_note_modal.js`(271) 备注弹框三页共用 ★；`ai_batch_add.js`(123) AI 批量添加 ★；`verdict_modal.js`(92) 人工判定五分类弹框 ★；
`point-count.js`(313) + `point-count-list.js`(79)；5 个 `mobile_*.js`。

⚠️ 图标函数（`mismatchIcon` / `invalidQtyIcon`）仍各页本地保留——各页可见口径不同，属产品决定，未统一。

---

## 7. 启动与配置

```bash
# 安装依赖
pip install -r requirements.txt
pip install -r requirements-dev.txt        # 含测试；首次还需 playwright install chromium
npm ci                                      # 仅测试期：jsdom 前端契约脚本（Node ≥ 20.19）

# 启动开发服务器（debug 模式，host 0.0.0.0，本机 + 局域网）
python app.py
# 本机 http://127.0.0.1:5050   局域网 http://192.168.1.149:5050（需先放行防火墙）

# 运行测试
python -m pytest tests/ -v

# 只跑 jsdom 前端契约（不经 pytest）
npm run test:jsdom
```

> ⚠️ `npm ci` 是**严格按 lock 装**（版本不飘），别用 `npm install`（会把 `package-lock.json` 改写）。
> 不装 node 依赖也能启动服务 —— 前端零构建步骤，运行时不需要 node。
> 但不装就跑不了 `tests/` 下 18 个 jsdom 契约脚本（前端契约的唯一防回归手段）。

### 7.1 环境变量（`.env`，模板见 `.env.example`）

| 变量 | 必填 | 默认 | 用途 |
|------|------|------|------|
| `SECRET_KEY` | 否 | `worklog-dev-secret-change-me` | Flask session 签名（**上线必改**） |
| `OCR_BACKEND` | 否 | `moonshot` | 整单 AI 识别默认引擎（5 选 1） |
| `OCR_LOG_LEVEL` | 否 | `INFO` | `DEBUG` 记完整 prompt + 原始返回 |
| `MOONSHOT_API_KEY` | 是(出货) | — | Moonshot Kimi k2.6 |
| `DEEPSEEK_API_KEY` | 是(行级图/语音) | — | DeepSeek v4 Flash |
| `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` | 否 | `https://api.deepseek.com` / `deepseek-chat` | OpenAI 兼容基址 / 模型名 |
| `MINIMAX_API_KEY` | 复合引擎需要 | — | MiniMax-M3，未配时 `paddleocr_minimax` 自动降级 DeepSeek |
| `BAIDU_API_KEY` / `BAIDU_SECRET_KEY` | 是(语音) | — | 百度短语音识别，缺则降级 LLM → fuzzy |
| `FFMPEG_PATH` | 否 | `ffmpeg` | 语音 webm → pcm 转码 |
| `VOICE_DEBUG_SAVE` | 否 | `0` | `1` 时保留原始录音到 `upload/voice-debug/` |

### 7.2 数据库与上传

- 路径：`worklog.db`（项目根），WAL 模式；初始化 `app.py.create_app()` → `init_db()`，在 `init_logging()` 之后
- 上传：`upload/YYYY-MM/` 按月分目录（`_helpers.get_upload_dir()` 集中管理）；通知图片走 `static/notice/`
- 大小限制：`MAX_CONTENT_LENGTH = 20MB`（单次请求含图片），413 友好返回

### 7.3 备份（两条线，2026-12-06 拍板，别再引用已下线方案）

| 对象 | 方式 | 位置 |
|------|------|------|
| **数据库** | 每日 23:30 在线备份 + 手工快照 | `D:\BAK\worklog_YYYYMMDD_HHmm.db` |
| **上传图片** | 上传时 `_helpers.backup_to_ebak()` **实时双写**（15 入口全覆盖） | `E:\BAK\upload\<YYYY-MM>\` |

⚠️ 原 `E:\BAK_upload` 快照线、`tools/backup_upload_dir.py`、`FengYuan_Upload_Daily_Backup` **已全部删除/注销，不要再引用**。新增上传端点必须调 `backup_to_ebak()`，否则图片无备份。双写 best-effort，E 盘不可写只记 warning，需靠对账 `upload\` vs `E:\BAK\upload\` 发现缺口。

### 7.4 Windows 脚本

`start_server.bat` 双击启动 · `setup_startup.ps1` 开机自启 · `setup_firewall.bat` 防火墙放行。

---

## 8. CI 三层闸门（2026-12-10 落地）

| 层 | 文件 | 跑在哪 | 内容 | 耗时 |
|---|---|---|---|---|
| **L1 静态** | `.github/workflows/l1-static.yml` | GitHub 托管 | `compileall` + `git diff --check` + 文档守门 26 项 + `pip install --dry-run` + **node 依赖声明守门 + lock 可安装性证明（npm ci）** | ~90 s |
| **L2 逻辑回归** | `.github/workflows/l2-logic.yml` | GitHub 托管 | `pytest @tests/ci_manifest.txt`（579 条，只装 8 个轻依赖） | ~60 s |
| **L3 全量** | `.github/workflows/l3-full.yml` | **本机 self-hosted** | `pytest tests/`（1,419 条收集，实跑 1,417 passed / 2 skipped / 1 xfailed，用生产库 + API key）；**含 18 个 jsdom 前端契约脚本**（shard 2 自动发现执行） | ~13–16 min |

**触发条件（三层不一样）**：L1/L2 = push `main` + PR + 手动；L3 = push `main` + 手动，**永不接 `pull_request`**（防 fork PR 在 self-hosted 执行任意代码），`**.md` / `docs/**` 改动跳过。推到非 main 分支不触发任何层。三个 workflow 都带 `concurrency`（同 ref 新 push 自动取消旧的，状态 `cancelled` 不是红灯）。

**`pytest.ini`**（2026-12-10 加）只有一行 `testpaths = tests`：裸跑 `pytest` 时不把 `scratchtools/` 的一次性脚本当测试收集（`test_copy_paper_upload.py` import 阶段会真上传 + `sys.exit(1)`）。显式传参时 `testpaths` 不生效，L2/L3 不受影响。

**node 依赖（仅测试期，2026-12-26 新增）**：`package.json` + `package-lock.json` 声明并锁死 `jsdom@29.1.1`（`integrity` 校验），装法 `npm ci`（**别用 `npm install`**，会把 lock 改写）。`tests/` 下 18 个 jsdom 契约脚本靠它 —— 那是前端契约的唯一防回归手段。**运行时完全不需要 node**。守门：`tools/check_node_deps.py`（L1 静态闸门）+ `tests/test_jsdom_contracts.py`（L3 shard 2，自动发现执行）。详见 CLAUDE.md「node 依赖（仅测试期）」。

**L3 已知抖动**：`test_compare_prompt_order575.py` 真实调 DeepSeek，`COMPARE_PROMPT` 未传 `temperature`（走 API 默认 1.0）→ record 1508 偶发被判 yellow。已加**采样容忍** `MAX_SAMPLES=3`，但**判定集（EXPECTED/ALLOWED）一个字没放宽**——别用「加进 ALLOWED」消红，那会把厚度守卫废掉。

**L2 清单怎么来**：`scratchtools/_screen_ci_tests.py` 筛（空库 + 静态排除重依赖 + 两轮稳定性复核）→ 再用 `git archive` 纯净副本 + 最小依赖 venv 实跑兜底。**增删用例必须重跑筛选**。

**L3 runner 运维**：装在校 `C:\actions-runner`（v2.338.2），标签保持默认 `self-hosted,Windows,X64`。当前常驻方式 = 计划任务 `WorklogL3Runner`（登录自启，Interactive + Highest）；直接在沙箱里 `Start-Process` 开窗口无效（同一 Job Object，会话结束回收）。

---

## 9. 踩坑点 & 经验教训

按事故类型分组；完整长案例归档在 [`docs/history/`](docs/history/)。

### 9.1 异步与并发

- 后台 OCR 线程不自动传 `contextvars`——必须 `copy_context().run(...)` 带 trace_id 进线程，否则日志全 `-`。
- 绑定方法不能直接传给 `ctx.run`（args 全传给 callable，再传 self 会参数过多），必须包一层 lambda。
- PaddleOCR + DeepSeek 不严格线程安全：`_OCR_LOCK` 串行化「抽字→比对」，写库在锁外缩短临界区。
- **并发 pytest 抢同一个测试库** → 2026-12-09 根治：测试库按进程唯一化。这是「33 failed」红灯的真正根因，不是代码问题。

### 9.2 状态机与权限

- `can(op, action, t)` 集中校验，13 种 Action 一处改全局生效，别在视图里再写 `if role == '司机'`。
- **GATE_TO_ACTION 按 `to_status` 取**——按 `from_status` 取会让文员无法推进「已装货→已点数」。
- 建单事务：`create + item + event` 全 `commit=False`，端点统一 commit，失败 rollback，不留孤儿 task。

### 9.3 数据与序列化

- 空字符串撞 UNIQUE：`_clean()` 统一把 `''` 转 `None`。
- `bool('false')` 是 True：`_as_bool()` 显式识别字符串假值（`false`/`0`/`no`/`off`/`''`）。
- CSV 公式注入：`_sanitize_csv_cell()` 对 `=+-@\t\r\n` 开头强制加 `'`。
- 中文数字正则用负向后顾 `(?<![\d.])`，避免把 "34.5y" 误识别成散码 5。
- **DB 破坏性操作前必须带时间戳完整备份**；批量删先 `SELECT id` 再 `DELETE ... WHERE id IN (...)`，禁 `LIKE '%xx%'` 模糊删（曾误丢 3 天数据）。
- **表名/DDL 与文档要对齐**：`product.weight_category_id` 悬空 FK 已于 11-21 修复（列保留但无 FK，全表 0 值，已退役），别再按「待拍板」处理。

### 9.4 PaddleOCR / 图像预处理

- Windows DLL：`torch` 的 `shm.dll` 需 `os.add_dll_directory(torch/lib)`，且必须在 `import torch` 之前。
- 旋转先于 validate：`apply_user_rotation()` 必须在 `validate_image_content()` 之前。
- OCR 缓存读：`fuzzy-match` / `ai-judge` 优先从 `ocr_match_event` 取 `record_ocr`，命中不重跑。
- 糊图标记：`avg_conf < 0.5` 追加「建议重拍」，幂等（marker 已存在不重复）。
- 背景色检测：4×4 网格 + 25% 最暗色块，解决磅布三文治等标签缺色产品分类。
- OpenCV 圆柱检测**仅作尺寸提示，不限制点击命中区**（避免误伤正常交互）。

### 9.5 登录 / Session / ContextVar

- 登录闸门要先于 context_processor 清理 session——只在 `inject_current_operator` 清会导致页面渲染但 operator=None。
- 每请求结束清业务上下文 + trace_id（`_reset_log_context` after_request 兜底）。
- `/m/*` 免登录白名单，端点不能假设有 session。
- **`mobile_guest` 是假防线**：全局布尔 → 访问一次 `/m/` 就能下载 `upload/` 下任意文件。
  凡是「给匿名用户开一点权限」的设计，都要想清楚**权限半径**（按路径签、按资源绑、按 TTL）。

### 9.6 模板与前端

- Jinja2 复杂结构用 `record.get('product_name', '')` 防御 KeyError。
- 出货页初始化必须调 `bindReOcrButtons()`，刷新后重新绑定事件。
- 三页共用 `_record_image_script.html`，改一处全跟随，但要保证注入的 `image_model` 接口一致。
- **明细表增删列**要三处同步：表头 / 服务端行 / JS；然后 grep `tds[n]` / `nth-child` 偏移。
- 内联 `<script>` 里的字面量 `</script>` 会腰斩脚本块；原生 `alert()`/`confirm()` 会卡死渲染进程（嵌入式浏览器）。

### 9.7 通用 Windows 提示

- 仓库代码统一 CRLF，跨工具避免 `sed -i` 改行尾。
- GBK 终端避免在 stdout 写非 ASCII（中文 flash 走 `flash()`）。
- 模块名避开 `aux.py` / `con.py` / `prn.py` / `nul.py`（Windows 保留设备名）。
- PowerShell 跑中文 Python 脚本加 `-X utf8`；中文脚本先落文件再执行。
- `Remove-Item` 不进回收站会被权限层拦——删文件用 `mavis-trash`。

---

## 10. 已知待办 / 改进方向

> 仅列当前最重要、有明确技术债方向的，不是完整 backlog。完整版见 [`CLAUDE.md`](CLAUDE.md)「待办 / 待清理」。

1. **🔴 局域网暴露 + 无密码 + `/m/*` 可任意设身份**：`setup_firewall.bat` 放行 5050，`POST /m/stock-count/identity` 让任何能连局域网的人改 `session.operator_id` → 账本可被未授权改写，且 `audit_log` 记的是被冒用的人名。三选一：① 撤防火墙只本机用 ② 给 `/m/*` 加共享口令 ③ 启用 `staff.login_name`/`password_hash`（列已存在）。
2. **🔴 DB 里「引用但文件已丢」的断链图**：实测 2,691 张（DB 引用图片路径 11,011 条）。需查清是「删明细只删文件不删行」还是别的路径，补自动清理/自愈逻辑。⚠️ `upload/` 里的文件**一律不许动**。
3. **🟡 任务流 M2**：`coding-claim`/`coding-done`/`coding-release` 仍 501 占位，且 4 张任务表全 0 行——要么做完，要么明确标「实验性」。
4. **🟡 装柜自适应提示词未启用**：`loading_processor` 强制 `with_supplement=False`，看 YPP 准确率再决定。
5. **🟡 入库页对齐免 AI 比对标签图**：缺 `copy-paper-images` 端点 + 前端守卫 + 移动端标签按钮（出货/装柜已有）。
6. **🟡 前端一致性**：`product_row_utils.js` / `placement_count.js` 已三页统一；但页面 JS 仍全内联在模板里（shipping 2,647 / inbound 2,421 / loading 1,963 行），建议抽 `static/js/*_page.js`。
7. **🟡 `PaddleOCRMiniMaxEngine` 第二份 PaddleOCR 模型**：`DeepSeekEngine.__init__` 新建实例而非取单例，同进程 `paddleocr` + `paddleocr_minimax` 会加载两份模型。
8. **🟡 整单 `ai-match` 全单被过滤时返回误导性 400**：语义应是「本单全部明细都跳过 AI 比对」，建议加早退分支。
9. **🟡 `staff` 表 54 行多为测试残留**：建议精确 id 软删或物理删（先备份 `D:\BAK\`）；注意当前登录身份别是待删账号。
10. **🟢 商品编号未全接**：入库（11-13）+ 出货（11-14）已接，**装柜页与移动端入库详情仍未接**。复用 `Product.get_code_lookup()` / `match_code()`，渲染走独立 `<td class="product-code-cell">`。
11. **🟢 OCR Label Profile Registry**（`config/ocr_profiles.json`，4 profile）在 feature 分支待合并。
12. **🟢 入库 align 复制至出货**：核对能否让出货也用上；入库/装柜缺 `/re-ocr`（出货独占）。

---

## 11. 文档约定

根目录只留两份入口：**[`CLAUDE.md`](CLAUDE.md)**（AI 协作指南，权威现状）与 **[`开发说明README.MD`](开发说明README.MD)**（本文，人类工程手册）。其余文档按职责收进 `docs/`（2026-12-11 重组）：

| 目录 | 放什么 | 代表文件 |
| --- | --- | --- |
| `docs/guide/` | 日常查阅的活文档 | `database.md`（表结构/行数）、`关键实现细节.md`（按 § 编号）、`后端接口.md`（逐端点） |
| `docs/reference/` | 介绍与规划 | `功能亮点.md`、`roadmap.md`、`任务流M1手册.md` |
| `docs/runbook/` | 可复用操作流程 | `商品档案批量维护SOP.md` |
| `docs/history/` | 已归档快照 | 全面体检 / 测试债清理 / 测试基线归零 / 库存阶段 / 坑位归档 / 试运行复盘 |
| `docs/superpowers/` | 技术设计方案与实施计划 | `plans/`、`specs/` |

命名约定：历史快照日期写在文件内首行、不进文件名；扩展名统一小写 `.md`（本文件 `开发说明README.MD` 按用户指定保留大写后缀）。完整文档地图见 CLAUDE.md 开头。

- `tools/` = 主程序引用的工具代码；`scratchtools/` = 一次性代码 + 文档维护工具（gitignored）
- **图片 fixture 固化在 `tests/fixtures/<用途>/`**，不放 `upload/`（那里会被批量归档重写，快照断言会漂）
- `sql/new.sql` 商品分类 MySQL 源，`new_sqlite.sql` SQLite 导入脚本

---

## 附录 A：核心常量速查

```python
# OCR
OCR_MATCH_PROMPT_VERSION = 'compare_rows_v2'   # 实际数据已有 v3
KIND_FORM_NOLINES = 'form_nolines'   # 磅布三文治（plain 普通族）
KIND_GLARE = 'glare'                 # 无纺布 / 环保族（无红章）
KIND_REDSTAMP = 'redstamp'           # 杂胶/纯胶 / 环保磅布三文治
SKEW_MIN_ANGLE = 1.5                 # form_nolines 自动回正最小倾斜角（°）
RED_STAMP_MIN_RATIO / RED_STAMP_CORE_MIN_RATIO  # 红章双条件阈值（占比 ≥0.3% 且深红核心 ≥0.00002）
PROMPT_HR / PROMPT_RULE_UNIT_ALIAS / PROMPT_RULE_SKIP_SUMMARY_ROWS  # 提示词共享规则（单一来源）

# 库存
QTY_SCALE = 10000                    # 定点整数换算
PostingSpec / SPECS                  # 过账白名单（入库/出货/装柜共用）

# 任务流
ALLOWED_TRANSITIONS = {准备中→[已装货], 已装货→[已点数], ...}
EVIDENCE_GATES = {(已装货,已点数):(装车照,), (已卸货,已完成):(签收单,), ...}
ALLOWED_STAGES = {识别原图, 装车照, 点数标签照, 点数整体照, 卸货照, 签收单, 打码照, 退单照, 退货照}

# 权限
Action = Enum(CREATE_TASK, EDIT_TASK, ASSIGN, CODING_CLAIM, CODING_DONE,
              CODING_RELEASE, LOAD, ARRIVE, UNLOAD, COUNT,
              DRIVER_RELEASE, TASK_CANCEL, RETURN_CREATE)
ROLE_OPTIONS = [司机, 调度, 搬运, 打码, 仓管, 文员]

# OCR 引擎白名单（唯一真源 = ocr_engine._VALID_ENGINES，三端点已改为 import）
_VALID_ENGINES = {moonshot, paddleocr, deepseek, minimax, paddleocr_minimax}
```

## 附录 B：模型类速查（56 个顶层类 / 24 个 .py）

| 文件 | 类 | 用途 |
|------|------|------|
| `audit.py` / `audit_query.py` | AuditLog / OcrEventAudit | 操作审计 / OCR 事件只读查询 |
| `basic.py` | WorkLog / ErrorLog / TodoItem / VehicleMaintenance(+Image) | 基础记录 |
| `fire_check.py` | FireCheck / FireCheckImage | 消防检查（状态按遗留事项推导） |
| `category_prompt.py` | CategoryPrompt + compose_for_record() | 自适应提示词 |
| `notice.py` | Notice / NoticeImage | 通知 |
| `orders.py` + `order_placements.py` + `_files.py` | 三订单 14 模型 + 三页 PlacementImage + 白名单删除 | 订单 / 摆放图 |
| `piece_conversion.py` | PieceConversion | 件数换算 |
| `point_count.py` | PointCountSession / Image / Mark + 白名单删除 | 独立点数 |
| `products.py` | ProductUnit / ProductCategory / Product | 商品 |
| `stock.py` | StockOutItem | 缺货 |
| `inventory.py` + `qty.py` | 库存 7 模型 + ×10000 换算层 | 库存账本 |
| `tasks_flow.py` | Staff / Task / TaskItem / TaskImage / TaskEvent + DB 类 | 任务流 |
| `voice_mapping.py` | VoicePhraseMapping | 口语映射 |
| `daily_check.py` | DailyOrderCheck | 日终盘点 |
| `_permissions.py` | Action | 权限枚举 |

## 附录 C：数据刷新方法（可复跑）

本文档标注「实测」的数字，刷新方式：

```bash
# 表数 / 关键表行数 / 规则数 / match_status 分布（只读，不碰生产库写操作）
python -X utf8 - <<'PY'
import sqlite3
con = sqlite3.connect('file:worklog.db?mode=ro', uri=True)
print('表数', con.execute("select count(*) from sqlite_master where type='table' and name not like 'sqlite_%'").fetchone()[0])
for t in ('product','shipping_records','stock_ledger','product_stock'):
    print(t, con.execute(f'select count(*) from {t}').fetchone()[0])
PY

# 数据库文档对账（只读）→ 幂等刷新行数
python -X utf8 scratchtools/_compare_database_md.py
python -X utf8 scratchtools/_refresh_database_md_rows.py --apply

# 端点数盘点（AST + 一次性空库，不碰生产库）
python -X utf8 scratchtools/_help_page_inventory.py

# L1 文档守门自检（CI 会跑）
python -X utf8 tools/audit_claude_md_section_f.py
```

> ⚠️ `scratchtools/_audit_claude_md.py` 会 `create_app()` 触发 `init_db()`（**写操作**），别当刷新命令用。
> ⚠️ `scratchtools/_refresh_database_md_rows.py` 的行数刷新是**按结构正则匹配**（2026-12-23 改），
> 不再写死旧值断言 —— 数字漂了不会「断言失败」，只会把新值写回去。
> 本文档以 **2026-12-23** 实测为准；数字随开发漂移，判断一致性以实测为准。
