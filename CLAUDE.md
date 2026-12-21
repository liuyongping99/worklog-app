# 丰源工作台项目指南

此文件为 Claude Code (claude.ai/code) 在本仓库中工作时提供指导。

## 文档地图（2026-12-11 重组）

查东西先按这张表定位，别在本文件里翻细节。本文件只留**口径 + 索引 + 守门规则**，详述全在 `docs/`：

| 要查什么 | 去哪 |
| --- | --- |
| 表结构 / 字段 / 索引 / 外键 / 行数 / 跨表口径 | [`docs/guide/database.md`](docs/guide/database.md) |
| 各功能的实现细节（按 § 编号，如 §3 OCR 引擎 / §12 导入校验 / §21 摆放图） | [`docs/guide/关键实现细节.md`](docs/guide/关键实现细节.md) |
| 后端接口的逐端点说明 / 参数 / 设计原则 | [`docs/guide/后端接口.md`](docs/guide/后端接口.md) |
| 长期规划 / 演进路线 / 移动端形态决策 | [`docs/reference/roadmap.md`](docs/reference/roadmap.md) |
| 面向人的功能介绍（能干什么、凭什么可信） | [`docs/reference/功能亮点.md`](docs/reference/功能亮点.md) |
| 人类工程手册（系统怎么搭/模块实现/启动/踩坑） | [`开发说明README.MD`](开发说明README.MD) |
| 任务流 M1 用户手册 | [`docs/reference/任务流M1手册.md`](docs/reference/任务流M1手册.md) |
| 商品档案批量维护 SOP（可复用流程） | [`docs/runbook/商品档案批量维护SOP.md`](docs/runbook/商品档案批量维护SOP.md) |
| 历史快照（体检 / 测试债 / 基线归零 / 库存阶段 / 长案例坑 / 试运行复盘） | [`docs/history/`](docs/history/) |
| 技术设计方案与实施计划（superpowers 产物，**规划稿非现状**） | [`docs/superpowers/plans/`](docs/superpowers/plans/) · [`specs/`](docs/superpowers/specs/) |

命名约定：`guide/` = 日常查阅的活文档，`reference/` = 介绍与规划，`runbook/` = 操作流程，`history/` = 已归档快照（日期写在文件内首行，不进文件名）。

> ⚠️ **`docs/superpowers/` 全是规划阶段产物，不是事实源**：`plans/` 与 `specs/` 里的方案、行数、端点、表结构、时间线都是动工前的设计稿，**与当前代码可能有偏差**。引用它们只能用来理解**设计意图和历史决策背景**；**任何现状事实（行数 / 端点 / 字段 / 口径 / 是否已实现）一律以实际代码与实测数据为准**（实测入口见 [`docs/guide/后端接口.md`](docs/guide/后端接口.md) 的复核命令）。不要把 superpowers 里的数字或"计划要做"当成现状抄进本文件或对外结论。

> **数据快照 = 2026-11-06**。本文件所有行数 / 文件数 / 数据行数均为该日实测值。
>
> **局部更新 = 2026-11-02**：车辆维护记录改字段 + 挂图片一节（[关键实现细节.md §26](docs/guide/关键实现细节.md)）涉及的条目已重新实测并同步（表数 38、路由 250/252、`models/basic.py` / `blueprints/basic_records.py` / `templates/vehicle-maintenance.html` 行数、测试与工具脚本计数）。**其余条目仍是 2026-10-28 的快照**，与当前代码已有漂移（出货/入库/装柜侧的在改内容未纳入本次对账）。
>
> **局部更新 = 2026-11-08**：消防检查记录挂图片一节（[关键实现细节.md §27](docs/guide/关键实现细节.md)）涉及的条目已重新实测并同步（表数 40、`models/fire_check.py` 197 行 / `FireCheckImage`、`blueprints/basic_records.py` 298 行 + 2 个端点、`templates/fire-checks.html` 612 行、测试 `tests/test_fire_check_images.py` 12 用例）。
>
> **工作目录 = `D:\worklog-app`**（唯一真实目录）。数据库备份统一走 `D:\BAK\`，不再用项目内的 `_safe-snapshot`。
>
> 数字会随开发漂移；判断"文档是否与代码一致"时以实测为准，刷新方式见 [`后端接口.MD`](docs/guide/后端接口.md) 中的复核命令。

## 项目概述

丰源工作台是一个基于 Flask 的工作日志与订单管理系统，已从「事后记账」演进为「任务流实时管控 + 证据链」系统。核心能力：

- **工作日志**：工作经验、错误经验、待办事项、公司通知、车辆维护
- **订单管理**：出货 / 入库 / 装柜三套平行订单（同一套架构三份实现，端点同构、主键隔离）。一条订单的完整生命周期：
  - **a. 订单来源(录入订单) —— 单据 OCR + LLM 结构化导入**：装车单 / 同价调拨单等**纸质或截图单据** → PaddleOCR 抽文本 → DeepSeek / MiniMax 等大模型结构化为 JSON → 落 `*_records` 明细行（品名 / 规格 / 单位 / 数量 / 备注）。明细**主要通过智能添加弹框的 OCR + LLM 路径导入**（4 引擎可选：`moonshot` / `paddleocr+minimax组合` / `paddleocr+deepseek组合` / `paddleocr纯本地`，详见 [关键实现细节.md §3](docs/guide/关键实现细节.md)），手敲为辅助；OCR 原文与 AI 原始返回存 `ocr_match_event.ocr_text` / `ai_raw_response`，AI 比对相似度存 `ai_match_score`，供人工复核。
  - **b. 商品行每行两类图片 —— 行级图 + 摆放图**：每个商品明细行可挂 **行级图**（`source='upload'` / `'ai'` / `'copy_paper_label'`，OCR + AI 比对或纯存档用）和 **摆放图**（`source='placement'`，清点支数用）。两类图**同表不同 source**，可同时存在、互不干扰。`copy_paper_label` 是不跑 OCR 的「免 AI 比对标签图」（详见 §e + [关键实现细节.md §22](docs/guide/关键实现细节.md)），与 upload/ai 共存但走不同端点。行级图见 [关键实现细节.md §6](docs/guide/关键实现细节.md) + 「图片匹配流水线」，摆放图见 [关键实现细节.md §21](docs/guide/关键实现细节.md)。
  - **c. 商品行级图 OCR(核对商品标签) → LLM 与数据库规格比对**：行级图上传后跑 PaddleOCR 取文本（部分商品标签不含颜色信息时还会抽取背景色），再交 DeepSeek / MiniMax 等大模型与该明细行的**数据库规格**（`product_name` / `specification`）做语义比对，产出 `match_status` 与 ✓⚠✗ 徽标；比对**只给结论、不改写品名/规格列**（页面规格永远以数据库为准）。判定源头由 `_helpers.check_remark` / `check_piece_mismatch` 驱动（同一套函数被 §f「导入即校验」复用，**与 YPP 无关**——YPP 是 §d 摆放图的支数换算）。
  - **d. 商品摆放图点数(用于点数) → 与备注拆出的期望比对**：摆放图用于点击计数、清点散码、卸货取负，得出 `effective_zhi`（口径：`manual_count` 优先 → 回落 `n_marks` → `is_unload=1` 取负），再与**备注拆出的期望值**做比对：① 期望支数 `compute_placement_expected_zhi(remark, qty, unit)`（从备注拆 `X支*Yy` / `X支+Yy`；当 unit ∈ 支/令/张/桶 且备注无支数时**用 quantity 兜底**）；② 期望散码 `parse_loose_yards(remark)`（先抠掉乘法项再加散码）。任一不一致即 `placement_match=False`，前端按绿/红/黄徽章提示。
  - **e. 商品行免 AI 比对标签图（手写/不规则标签的免比对逃生口）**：部分商品的标签是**不规则手写信息**（`product_categories` 0105=日本纸 / 0106=快巴纸 / 0107=拷贝纸 / 0108=**腊光纸**——注：DB 源品类标准叫「腊光纸」，但实际 `shipping_records` 4 行都用「**蜡**光纸」，代码关键字含两个字），既跑不了可靠 OCR，AI 比对必然误判 ✗。这类行改用**「免 AI 比对标签图」按钮**上传：图片正常存档（`source='copy_paper_label'`），但**跳过 OCR 抽取、跳过 LLM 比对**，页面上品名规格仍取自数据库（详见 [关键实现细节.md §22](docs/guide/关键实现细节.md)）。
  - **f. 商品明细导入即校验（数量 ↔ 换算规则当场对账）**：明细一落库就按该行匹配到的换算规则做**数量校验**，当场算出期望值与 `quantity` 的偏差，不把问题留到事后：① **按 y（码）卖的商品** → 走 **YPP 规则**（`get_ypp` 取 `product_units.yards_per_piece`／100.0），备注里的 `X支*Yy` / `X支+Yy` 反解出期望码数与 `quantity` 比对；② **纸类按「件」收的商品** → 走**件数换算规则**（`get_piece_conversion` 取 `piece_conversions.units_per_piece`），备注里的 `X件` / `X件+Zs张` 反解出期望张数与 `quantity` 比对；备注用 `*` 显式写了单支/单件码数时以备注为准（`extract_pieces_from_remark` 的 `per_piece_override` 字段）。**不匹配的行立即打错误提示标志**（`mismatch` / `piece_mismatch`），偏差 ≤0.01 视为一致；单件/单支偏差 `info`（粉），多件/多支偏差 `warn`（红）。判定走 `_helpers.annotate_import_validation()`，标志**只在响应体里、不落库**，前端导入后立即显示（详见 §12）。
  - **g. 商品分类提示词**：商品标签上的名称 / 规格与系统里的品名 / 规格常有出入，故另有一套分类提示词系统，把原厂标签映射到本系统的商品名称与规格上；实际映射不上时可随时调提示词，交由 LLM 判别后直接匹配（详见「自适应提示词系统」）。
- **商品资料**：商品单位、商品分类（3 级树）、产品库（1000+ SKU）、件数换算规则
- **任务流**：状态机驱动的送货任务管理（准备中 → 已装货 → 已点数 → 已到达 → 已卸货 → 已完成）+ 退单/退货/作废
- **人员/车辆**：人员档案（6 种角色）、车辆档案、身份选择登录
- **AI/OCR**：五个引擎（Moonshot 云端视觉 / PaddleOCR 本地 / DeepSeek 结构化 / MiniMax 云端多模态 / PaddleOCR+MiniMax 复合）+ 明细行标签 OCR 匹配校验
- **移动端**：`/m/*` 免登录移动端页面（微信浏览器直达，含拍照 OCR + 摆放图点数）
- **工具**：独立点数（会话+拍照+标记+导出 CSV）、语音录入、综合查找

## 技术栈

- **后端**: Python 3.12 + Flask 3.1.3
- **数据库**: SQLite 3.45.3 (文件: `worklog.db`, WAL 模式)
- **前端**: 原生 JavaScript + **手写语义 CSS**（`static/css/app.css` 929 行 / `mobile.css` 416 / `point-count.css` 104 = 1,449 行）
  - ⚠️ **2026-11-26 更正：作废「Tailwind CSS」的旧说法** —— 实测全库 `tailwind` 字样仅 22 处且**全在文档/注释里**；  
    原子类命中数 `shipping-records.html` 2 处 / `stock.html` **0 处**。实际用的是 `.card` / `.card-title` / `.trends-grid`  
    这类**自写语义类**。改前端时别去找 Tailwind 配置或 CDN —— 本项目**没有任何 Tailwind**。
  - **零构建步骤**：无 npm / 无 webpack，运行时不需要 `node_modules`（仓库根目录那个 `node_modules/` 是历史残留，不是依赖）。改完刷新即生效。
- **JS 模块**: `static/js/` 下 13 个文件（**4,927 行**，2026-12-05 实测）；`common.js`（267 行）提供公共工具；`product_row_utils.js`（665 行）**三页共用**（出货 / 入库 / 装柜，2026-12-05 全部接入；此前只有装柜引入，出货 / 入库各自内联复制同名函数）；其余为专项模块（摆放图 / 免 AI 比对标签图 / 语音 / 独立点数 / 移动端）。各模板末尾另有 `<script>` 内联实现页面级交互
- **AI 集成**:
  - Moonshot Kimi k2.6 Vision API — 云端图片直接识别
  - PaddleOCR 2.x（实测 2.10.0；`requirements.txt` 里锁 `<3`，3.x 改了构造参数）— 本地 CPU OCR 文字提取
  - DeepSeek v4 Flash API — OCR 文字结构化 + 明细行标签比对
- **OCR 架构**: ABC 基类 + 工厂模式（`blueprints/ocr_engine.py`），五引擎可切换
  - **2026-09-18 装车单 OCR 行合并修复**:装车单/出货单等紧凑表格(典型行距 8-12px),PaddleOCR 默认 clamp `[10,35]` 会把相邻 2 行合并为 1 行 → DeepSeek 串行错配。`_adaptive_y_threshold` clamp 已收紧到 **`[5, 20]`**(`blueprints/ocr_engine.py:1220` 起)。装车单等有表格线单据**不要**走 `KIND_FORM_NOLINES`(那是给无表格线磅布标签用的,固定 4 行,反而会把多行压成 4 段)。调试经验见 `~/.claude/projects/D--worklog-app/memory/ocr-threshold-tuning.md`。
  - **红章退化算法优化（2026-12-15）**：`redstamp` 由「红章擦除 + 四遍 OCR 取优（原图/擦除/锐化/灰度）+ orig 首行修补」收敛为**纯 R 通道单遍**（`_r_channel_for_redstamp`：红章墨在 R 通道接近白底淡出、章下黑字保留；单遍 ~1.7s vs 旧四遍 ~7.5s，省约 75%）。原因：旧取优首键 `\d+\.\d+` 不查边界把 `10.8`/`6.6` 当有效厚度、字符更长反而胜出（事件 #5778 真值 0.6 被读成 6.6 漏判）；49 张白名单实测 R 单遍 47/49 vs 四遍取优 43/49、0 例「四遍对 R 错」。配套：**红章确认双条件**（红像素占比 ≥0.3% **且**深红核心占比 ≥0.00002，防塑膜反光/粉红底纸误判成章，#3350）；**缺厚度锐化窄兜底** `_redstamp_sharp_fallback`（仅 R 输出无 `数字.数字` 时补跑锐化取优，保住印刷+手写厚度）；**环保族 glare 双遍/兜底**（eco 走「原图+glare」取优；redstamp 缺厚度补跑 glare）；**厚度吞色号粘连兜底** `_thickness_adhesion_glare_fallback`（厚度后粘连 ≥3 位数字如 `0.64014色` → 补跑 glare 并直接采用非粘连结果，#4810）；**None 分支小数点丢失兜底** `_none_decimal_loss_fallback`（无章深色标签 `80` 疑似 `0.8` → 补跑灰度取优，#5614）。详见 `docs/guide/关键实现细节.md` §17。
  - **无表格线（form_nolines）退化算法优化（2026-12-15）**：① 磅布三文治两族分流 `pangbu_family`（eco 环保族→redstamp/glare，plain 普通族→form_nolines；eco 绝不落回 form_nolines）；② **倾斜自动回正**（`estimate_skew_angle`/`deskew_image`，仅 form_nolines 启用，`|角|≥1.5°` 才旋转，11–16ms/张）；③ **厚度行两段修补** `_extract_form_lines`（原实现改名 `_extract_form_lines_raw`）：仅当结果无「厚度+小数」时触发、命中即停——第一段 `_upscale_for_form_ocr` 文字区裁剪 → bicubic 放大 2× → 轻量锐化（三段缺一不可，救黑底小字小数点点错位，#4768），第二段 `_sharpen_for_ocr` 锐化兜底（救褶皱截断 `厚度：1`）；两段都**只回填厚度行**，其余行保留原结果。**2026-12-16 补强（事件 5337）**：深色塑料膜背景会让旧 `_text_roi`（`gray<80` 当文字）与旧倾角掩膜（暗像素占多数→反相成亮像素）同时失真——ROI 退化全图、倾角被高光带偏（5337 实倾 3.1° 只估出 1.5°，反转后带边界切掉 `1.2`）。现 `_detect_label_region` 先定位白标签纸面（高亮连通域+开运算去高光条+凸包填阴影缺口），`_label_text_mask` 在纸面内取暗字（Otsu 限幅 160/下限 med-70 + 连通域尺寸/环带亮度过滤）；`_text_roi` 优先返回纸面内暗字框，`estimate_skew_angle` 用该掩膜先阈值后缩放；`_merge_form_candidates` 把厚度加分收紧为必须有小数（`2m` 不再顶掉 `1.2mm`）并给命中产品词典的品名加分；`_reorder_by_value` 丢弃「名度感布」类竖向列粘连噪声；另加**回正回退** `_form_nolines_undeskew_fallback`（回正后厚度行仍无小数 → 退回未回正原图重跑，命中才替换）。**glare 兜底改窄触发（2026-12-16）**：原 `form_nolines` 无条件对每张图再跑一遍 glare 抑制 + 完整分行（11 次 OCR，多花 ~10–12s/张），实测 14 条样本仅 3 条受益（#10 补全品名、#1144 压品名噪声、#926 补厚度空行）。现抽共享方法 `_form_nolines_glare_fallback`（两出口共用，消除复制粘贴），仅当 `_form_nolines_needs_glare` 判主结果残缺——行数 <4 / 有空行 / 无「厚度+小数」/ 品名缺失或未命中产品词典（`_is_known_product_name` 提到模块级共用）——才补跑 glare 合并；完整样本跳过。14 条回归 14/14 结果与基线一致、8 条跳过 glare（均值 ~17s→~7.5s），golden set 20 条全过。**2026-12-16 收尾**：文本出口把厚度单位单 `m` 补成 `mm`（`_THICK_UNIT_FIX_RE`，#926 glare 输出 `厚度：1.2m` → `1.2mm`，`extract_text` / `extract_text_with_conf` 两出口同构）；清掉 form_nolines 链路 `bg_color` 死参数（D5 色字补全早已删，`_extract_form_lines` / `_extract_form_lines_raw` / `_form_nolines_glare_fallback` 签名不再收 bg_color，`_form_nolines_undeskew_fallback` 返回 `(lines, confs, raw_np)` 三元组，不再白算 `_detect_bg_color_from_np`）。**2026-12-16 再收尾（删重复调用/简化分支）**：① `_extract_form_lines_raw` 的 **6 带改按需补跑**——先跑 4 带（4 次）+ 整图（1 次），合并结果满足 `_form_lines_complete`（4 行齐全/无空行/小数厚度/品名命中词典）就跳过 6 带，残缺才补 6 带并与 4 带重新聚类（14 条实测 7 条跳过，省 6 次 OCR ≈2.4s/张；13 条输出同基线、#1144 由噪声品名改善为干净品名、0 退化）；② `extract_text` / `extract_text_with_conf` 两出口内约 90 行复制粘贴的分支收敛为共享 `_run_ocr_lines(kind, resized, raw_resized, skew, product_name)` + `_finalize_ocr_text(lines)`，`_form_lines_complete` 同时供 6 带 gating 与 glare 窄触发共用。验证：golden set 21 passed（161.07s，较上版 163.46s/166.87s 再降；#4768 10.85s→8.39s）；14 条 form_nolines 实测 1 条改善 0 退化；相关测试 340 passed / 1 xfailed / 120 subtests。防回归 `tests/test_form_nolines_glare_fallback.py`（含 `FormNolinesBandGatingTests` 2 项）/ `tests/test_form_label_roi_deskew.py`（6 项）/ `tests/test_table_line_thickness_prefix.py`（含 `ThicknessUnitMFixTests`）。防回归 `tests/test_form_thickness_row_repair.py` / `tests/test_auto_deskew.py` / `tests/test_pangbu_family_routing.py`。
  - **OCR golden set 门禁（2026-12-15，2026-12-16 扩至 86 条）**：`tests/test_ocr_golden_set.py` + 清单 `tests/ocr_golden_set.json` + 固件 `tests/fixtures/ocr_golden_set/`（86 张，来源 `/ocr-review` 人工结论的「识别错误-纳入」，业务放行永不进）。**只锁结果不锁路径**：断言只看 OCR 输出是否命中期望正则，不断言 kind；86 条 gate 必须全过、0 条 pending 用 `xfail(strict=True)`（修好会 XPASS 提醒升 gate）。**2026-12-16 补齐审核页 77 条待补中的 66 条进 gate**（排除 5 条：#871/#1389 无可用期望、#670/#1070/#1072 看图无解；暂留 pending 6 条：#527/#1161/#1441/#5188/#5301/#5337；11 条记入 `_sync_ocr_golden_set.py::DEFERRED` 保持 fail-closed；原 6 条 pending 已修好升 gate、#5778 回写 `CURATED` 与 decisions）；其中 6 条无纺布原把规格「1.5 米」误派生成厚度 1.5（实为幅宽），期望改为品名克重（9G/100G/200G）。改 OCR 路由/预处理后跑 `python -X utf8 scratchtools/_run_ocr_gate.py`（86 条约 11.5 分钟）；审核新增样本用 `scratchtools/_sync_ocr_golden_set.py` 同步。
    - **2026-12-19 人工核查四分类 + 自动 pending**：三页图片「✓确认通过」按钮改为弹四选一（`static/js/verdict_modal.js`，配置 `window.VERDICT_MODAL_CFG.apiPrefix`），后端 `_order_api_common.api_manual_verify_image` 收 body `verdict` ∈ `ocr_error`/`ai_compare_error`/`business_pass`/`handwritten`（不传=旧行为兼容），写进 `ocr_match_event.verdict` 列（本轮新增 TEXT 列，DDL 在 `models/_init.py` + 字段白名单 `models/orders.py`）。`ocr_error` 额外写 `ocr_review_decisions.json`（decision='识别错误-纳入' + `source='manual_verify_verdict'`），写失败不阻断放行。**同步脚本放宽 fail-closed**：`_sync_ocr_golden_set.py` 对 `source='manual_verify_verdict'` 的新样本（不在 CURATED/DEFERRED）自动进 pending（`expect=[('待补期望', r'(?!)')]` 永不匹配占位，`xfail(strict=True)` 恒 fail），不再报错；其它来源仍 fail-closed 必须先补白名单。人工在审核页补真期望后把该 event 移入 `CURATED` 即升 gate。`ocr-detail` 响应体不含 verdict（契约冻结，见 `tests/test_order_api_contract.py`）。回归 `tests/test_manual_verify_verdict.py`（6 passed）；真机 `scratchtools/_verify_verdict_browser.py`（三页模块加载+弹框四选项+0 pageerror）。
- **模糊匹配**: RapidFuzz（本地 FuzzyWuzzy 替代，用于标签行匹配）
- **依赖**: 7 个硬依赖（Flask / openai / python-dotenv / rapidfuzz / Pillow / numpy / requests）+ 7 个功能开关级依赖（opencv-python / paddleocr / paddlepaddle / torch / httpx 等）；完整清单见 `requirements.txt`，测试依赖见 `requirements-dev.txt`
  - 硬依赖 = 应用代码**顶层 import**，缺了起不来服务；功能开关级 = **函数内懒加载**，缺了只有对应功能报错
  - rapidfuzz 为本地模糊匹配（标签行匹配），Pillow 为标签背景色检测（黑/白磅布三文治），numpy 为图像预处理底层数组，requests 为百度语音 ASR
  - ⚠️ **三个 cv2 包必须同版本**（`opencv-python` / `opencv-contrib-python` / `opencv-python-headless`）：都往 `site-packages/cv2/` 写文件，版本不一致就是混装、`import cv2` 直接报错。已在 `requirements.txt` 里锁死 `==5.0.0.93`
- **五引擎 key 对照表**（`moonshot` / `paddleocr` / `deepseek` / `minimax` / `paddleocr_minimax`）  
  见 [关键实现细节.md §3](docs/guide/关键实现细节.md)「OCR 引擎抽象层」表格（含类名 / 类型 / 适用场景）；  
  **各引擎的 API Key 见「环境变量」表格**，未配置的引擎只影响自己那一档，不影响其他引擎。  
  ⚠️ **别被「五个引擎」误导成要装五个包** —— 5 个引擎**共用 3 个 HTTP API**（都走 `openai` 库）
  ⚠️ **后端 5 个可用 ≠ 前端 5 个可选**：`ai-recognize` API 收 5 个 key，但共享弹窗 `_smart_add_modal.html` 只列 4 个 —— **`minimax` 不进下拉**，仅作 DeepSeek 截断时的内部 fallback；要用纯 `minimax` 得直接调 API。
  - 1 个本地 OCR 库；**硬依赖仍是 7 个**（Flask / openai / python-dotenv / rapidfuzz / Pillow / numpy / requests），  
    PaddleOCR 由 `ocr_engine` 顶层惰性加载，**没装也能起服务**（只是 OCR 引擎不可用）。
- **语音录入三档降级管线**（`POST /api/v1/voice/recognize`，仅出货页有入口，详见 [关键实现细节.md §24](docs/guide/关键实现细节.md)）——  
  顺序：**百度语音 API** → **LLM 纠错/补全** → **本地 RapidFuzz 兜底**。  
  ⚠️ **百度不可用自动降级 LLM**：`.env` 没配 `BAIDU_API_KEY` / `BAIDU_SECRET_KEY` 就跳过第一档，  
  **不会让功能挂掉**。实现拆在 `blueprints/voice_{pipeline,baidu,llm,fuzzy}.py` 四个子模块。  
  ⚠️ **别把百度语音漏出「AI 集成」清单** —— 它不是 OCR 引擎，但同属「AI 集成」，  
  依赖（`BAIDU_API_KEY` / `BAIDU_SECRET_KEY`）也写在下方「环境变量」表里。

## 数据库文档索引（[`database.md`](docs/guide/database.md)）

- **文件**：[`database.md`](docs/guide/database.md) —— 表级详细文档；本文件「## 数据库（50 张表）」节**只留表名速查 + 链接，不再保存行数**（2026-12-11 下沉，行数两边同步的负担一并去掉）。
- **更新日期**：2026-12-11（表/索引数只读实测复核；详细字段口径仍是 12-05 那次刷新）。
- **当前口径**：SQLite / WAL，`user_version=2`；**50 张表**（49 业务 + 1 临时）、**67 个索引**（53 显式 + 14 隐式 autoindex）、**0 个视图**。行数只在 docs/guide/database.md 里维护，口径变更跑对账脚本刷新。
- **何时读**：查字段 / 类型 / 索引 / 外键、跨表约定（图片绝对路径、定点整数 ×10000、流水只追加、文本快照、YPP）时读它；批量维护 SOP 仍在本文件末。
- **刷新流程**：`python scratchtools/_compare_database_md.py`（只读对账）→ `python scratchtools/_refresh_database_md_rows.py --apply`（按实测写回 docs/guide/database.md，幂等）→ 重跑对账确认 0 漂移。⚠️ `scratchtools/_audit_claude_md.py` 只打印事实、不写文档，且会 `create_app()` 触发 `init_db()`（写操作），别当刷新命令用；`_sync_database_md_snapshots.py` 是 2026-12-05 的一次性脚本，数字一变就断言失败，别再用。

## 后端接口文档索引（[`后端接口.MD`](docs/guide/后端接口.md)）

- **文件**：[`后端接口.MD`](docs/guide/后端接口.md) —— 后端接口的**唯一详述源**（接口设计原则 / 主地址速览 / 逐接口说明三层）；本文件开头与「## 后端接口」节仅保留入口引用，详细索引见本节。
- **更新日期**：2026-12-05（按代码实测刷新）。
- **当前口径**：**303 个端点方法 / 301 条 rule**、26 个 Blueprint 实例 / 22 个蓝图文件；页面路由 73 条（含 `/m/*`），REST API 规则 156 条。
- **何时读**：查接口方法 / 参数 / 业务口径 / 注意事项、三页同构与主键隔离约定时读它；新增或改接口先对齐文首「接口设计原则」10 条。
- **刷新流程**：`python scratchtools/_help_page_inventory.py`（AST + 一次性空库的 `url_map`，不碰生产库，推荐）；`python scratchtools/_audit_claude_md.py` 会触发建表，慎用。⚠️ 端点数是会腐烂的快照，改完端点顺手刷一次。


## 开发命令

```bash
# 安装依赖（运行时）
pip install -r requirements.txt

# 安装依赖（含测试；首次还需 playwright install chromium）
pip install -r requirements-dev.txt

# 启动开发服务器
python app.py

# 运行测试
python -m pytest tests/ -v

# 服务器运行在 http://127.0.0.1:5050，已启用 debug 模式
```

## 环境变量（`.env`，模板见 `.env.example`）

| 变量                                   | 用途                                                                                                          | 未配置时                                                 |
| ------------------------------------ | ----------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| `SECRET_KEY`                         | Flask session 签名密钥                                                                                          | 回落 dev 默认值 `worklog-dev-secret-change-me`（**上线必改**）  |
| `MOONSHOT_API_KEY`                   | Moonshot kimi-k2.6 云端视觉                                                                                     | 该引擎不可用                                               |
| `DEEPSEEK_API_KEY`                   | DeepSeek v4-flash 结构化 + `ai-match` 比对                                                                       | 比对整体不可用                                              |
| `MINIMAX_API_KEY`                    | **MiniMax-M3**：`minimax` 引擎 + **默认的 `paddleocr_minimax` 复合引擎**（2026-10-04）。端点 `https://api.minimaxi.com/v1` | `paddleocr_minimax` 本地直接判失败（不发请求）并自动降级 DeepSeek，功能不挂 |
| `BAIDU_API_KEY` / `BAIDU_SECRET_KEY` | 语音录入第一档                                                                                                     | 降级 LLM → 本地 fuzzy                                    |
| `OCR_BACKEND`                        | `ai-recognize` 端点 `engine` 字段为空时的默认引擎（5 选 1）                                                                | 默认 `moonshot`                                        |
| `OCR_LOG_LEVEL`                      | OCR/AI 日志详细度（`DEBUG` 记完整 prompt + 原始返回）                                                                     | 默认 `INFO`（不记完整 prompt / 原始返回）                        |


## 目录结构

```
worklog-app/
├── app.py                  # 应用入口（343 行，工厂模式 + 登录闸门 + 26 个 Blueprint 实例注册 + 启动安全开关）
├── models/                 # 数据模型包（22 个 .py，47 张业务表）
│   ├── __init__.py         # 统一 re-export（44 行）
│   ├── _db.py              # get_db() + DB_PATH（22 行）
│   ├── _init.py            # init_db() 建表 + 迁移（1,092 行）
│   ├── _permissions.py     # 权限系统：Action 枚举（13 个）+ can() 集中校验（100 行）
│   ├── basic.py            # WorkLog / ErrorLog / TodoItem / VehicleMaintenance（134 行）
│   ├── fire_check.py       # FireCheck 消防检查记录 + FireCheckImage 记录图片：日期/部位/检查事项/遗留事项/状态（197 行）★
│   ├── notice.py           # Notice / NoticeImage（144 行）
│   ├── orders.py           # 三套订单 9 模型 + UnifiedSearch + OcrMatchEvent（2,733 行，2026-11-26 从 3,096 行拆出 order_placements / _files）
│   ├── order_placements.py # ⭐摆放图相关模型（PlacementImage / InboundPlacementImage / LoadingPlacementImage + marks）（375 行）★ 2026-11-26 拆出
│   ├── _files.py           # 图片文件白名单安全删除（safe-delete 系列）（55 行）★ 2026-11-26 拆出
│   ├── stock.py            # StockOutItem（40 行）
│   ├── products.py         # ProductUnit / ProductCategory / Product（421 行）
│   ├── piece_conversion.py # PieceConversion 件数换算规则（101 行）
│   ├── point_count.py      # PointCountSession / PointCountImage / PointCountMark + 文件白名单删除（416 行）★
│   ├── tasks_flow.py       # Staff/Task/TaskItem/TaskImage/TaskEvent（492 行）
│   ├── voice_mapping.py    # VoicePhraseMapping 语音短语映射（139 行）★
│   ├── audit.py            # AuditLog（58 行）
│   ├── audit_query.py      # OcrEventAudit：OCR 事件审计只读查询（273 行）
│   ├── category_prompt.py  # CategoryPrompt + classify_record：自适应提示词（647 行）
│   ├── inventory.py        # ⭐ 库存 7 模型：Warehouse / ProductStock / StockLedger / StockPosting / StockPostingSkip / StockCount / StockCountItem（1,395 行；含 ⭐A5 `StockLedger.split_by_as_of()`，2026-11-16 建 / 2026-11-18 扩 / 2026-11-19 `list_by_count` 加分类列 / 2026-11-20 `list_stock_view`/`count_stock_view` 加可选 product_ids 过滤 / 2026-11-21 ⭐`ProductStock.stock_map()` 给产品页取当前仓快照）
│   ├── qty.py              # ⭐库存账本 ×10000 定点整数换算层（QTY_SCALE / to_i / to_q / QtyRow / SQL UDF QT·QTI）★ 2026-11-25
│   └── daily_check.py      # DailyOrderCheck 日终盘点（手填当日单据总量）（95 行）★
├── blueprints/             # 35 个文件（22 个蓝图文件 → 26 个 Blueprint 实例 + 12 个辅助模块 + 包标记）
│   ├── __init__.py         # 包标记（1 行）
│   ├── _helpers.py         # 辅助：图片校验、YPP 匹配、支数换算、备注校验、导入即校验（annotate_import_validation）、compute_placement_expected_zhi、compute_daily_check_status、apply_user_rotation（1,451 行）
│   ├── ocr_engine.py       # 辅助：OCR 引擎抽象层五引擎（4,065 行，全项目最大文件；含 _wrinkle_ocr / KIND_FORM_NOLINES / KIND_GLARE / KIND_REDSTAMP / _to_grayscale）
│   ├── ocr_pipeline.py     # 辅助：行级图 OCR pipeline 共享层（RecordImageProcessor，三订单共用，437 行）
│   ├── ocr_log.py          # 辅助：业务日志上下文（set_log_context / clear_log_context，242 行）
│   ├── inventory_engine.py # 辅助：库存折算/SKU 匹配引擎（纯函数，无 DB 依赖；L0~L5 级联 + 单位折算 + 重复键作废，259 行）★ 2026-11-16 新增
│   ├── stock_posting.py    # 辅助：⭐过账服务层（阶段 3 入库 → 阶段 9 参数化；A2 单事务 + A1/A4 契约，**1,195 行**；`PostingSpec` + `SPECS` 白名单，入库/出货/装柜**共用同一条写路径**）★
│   ├── stock_counting.py   # 辅助：⭐盘点服务层（阶段 5；A5 差额计算 + 建单 / 粘贴 / 导出 / 提交，440 行）★ 2026-11-18 新增
│   ├── stock_zeroing.py    # 辅助：⭐归零 + 启停服务层（阶段 7；zero_products / set_tracking / zero_all_in_count，自管 BEGIN IMMEDIATE 单一事务，372 行）★ 2026-11-20 新增
│   ├── voice_pipeline.py / voice_llm.py / voice_fuzzy.py / voice_baidu.py  # 辅助：语音三档管线（150 / 176 / 135 / 90 行）★
│   ├── auth.py             # 蓝图：登录/登出（67 行）
│   ├── upload.py           # 蓝图：/upload/<path> 静态文件（17 行）
│   ├── basic_records.py    # 蓝图：经验/错误/待办/车辆维护/消防检查 + 改记录/维护记录图片/消防检查图片（298 行）
│   ├── info_pages.py       # 蓝图：首页/价格板/通知/流程/仓库/要点/缺货（87 行）
│   ├── notice.py           # 蓝图：/notice + REST API（220 行）
│   ├── products.py         # 蓝图：商品管理（369 行；⭐`_attach_stock()` 给列表/新建/更新三个响应补 `stock`+`is_tracking` 并 **pop 掉已退役的 stock_quantity/aux_quantity**）
│   ├── shipping.py         # 蓝图：出货页 + YPP 核查 + REST + AI/OCR + 自适应提示词 + placement + copy-paper + _is_no_ai_match_item + ⭐A6 解锁守卫（2,552 行）
│   ├── inbound.py          # 蓝图：入库页 + 行级图片 + placement + align 复制至出货（1,891 行）
│   ├── loading.py          # 蓝图：装柜页 + 行级图片 + placement + img_cols + copy-paper 后端 + ⭐A6 解锁守卫（1,763 行）
│   ├── search.py           # 蓝图：/unified-search 综合查找（82 行）
│   ├── staff.py            # 蓝图：/staff 人员档案（177 行）
│   ├── vehicles.py         # 蓝图：/vehicles 车辆档案（140 行）
│   ├── task_flow.py        # 蓝图：任务流 REST + 状态机（617 行）
│   ├── voice.py            # 蓝图：/api/v1/voice/{recognize,confirm,mappings/*}（217 行）★
│   ├── category_prompts_manage.py # 蓝图：/manage/category-prompts + REST（117 行）★
│   ├── mobile_shipping.py  # 蓝图：/m/* 移动端当天出货（231 行）★
│   ├── point_count.py      # 蓝图：/tools/point-count 独立点数 + REST（408 行，含 bp+bp_api 两个 Blueprint）★
│   ├── stock.py            # 蓝图：/stock 库存查询 + 入库过账端点 + 停用/启用端点（701 行，含 bp+bp_api 两个 Blueprint；`_parse_stock_query(only_tracking=_UNSET, product_ids=None)` 覆盖参数）★
│   ├── stock_count.py      # 蓝图：⭐/stock-count 盘点单页 + 11 个 REST 端点（622 行，含 bp+bp_api 两个 Blueprint；录数端点加可选 client_counted_at → 并发冲突提示）★ 2026-11-18
│   ├── stock_count_mobile.py # 蓝图：⭐/m/stock-count 移动端盘点（348 行；**只读 + 2 个辅助端点，不含任何写路径** —— 写操作复用阶段 5 同一套 API）★ 2026-11-19
│   ├── stock_zero.py       # 蓝图：⭐/stock-zero 归零页 + 3 个 REST 端点（270 行，含 bp+bp_api 两个 Blueprint；归零 / 停用 / 重新启用纠错）★ 2026-11-20
│   └── audit.py            # 蓝图：OCR 事件审计页 + 聚合/钻取/CSV（132 行）★
├── templates/              # 60 个 Jinja2 模板（50 主目录 + 10 mobile/）
│   ├── base.html           # 公共布局 + 导航 + 顶栏头像（实测行数见文件；样式为手写语义 CSS，无 Tailwind）
│   ├── _record_image_script.html # 共享行级图片 JS（1,185 行，31 具名 function + 5 箭头函数 + 3 个 window 导出，三订单共用）
│   ├── _smart_add_modal.html    # 共享智能添加弹框（1,741 行）
│   ├── _image_upload_modal.html # 共享图片上传弹框（432 行）
│   ├── _placement_count_modal.html # 共享摆放图清点弹框（102 行，三订单共用）
│   ├── _stock_posting_modal.html   # 共享过账弹框 + 冲销二次确认（665 行，**入库 / 出货 / 装柜三页共用**；阶段 9 参数化为 `window.STOCK_BIZ` + `_spApi`）★ 2026-11-22
│   ├── _voice_input_modal.html   # 共享语音录入弹框（129 行，仅出货页引入）
│   ├── _ypp_review_include.html   # 共享 YPP 核查逻辑 + 样式（166 行，三页 YPP 页共用）★
│   ├── 三大订单: shipping-records.html（2,696）/ inbound-records.html（2,546）/ loading-orders.html（1,898）
│   ├── 商品管理: product-units.html（273）/ product-categories.html（449）/ products.html（1,088）/ piece-conversions.html（125）
│   ├── 信息页: notice.html（428）/ notice-color.html（477）/ priceboard.html（523）/ workflow.html（71）/ warehouse.html（46）
│   ├── 操作要点: count-tips.html（741） / huandan-guide.html（642） / billing-tips.html（569）
│   ├── ⭐使用手册: help.html（684，30秒上手/功能地图/5条SOP/亮点/FAQ/快捷入口；统计实时查库）★ 2026-11-30
│   ├── 基础记录: experience.html（48）/ errorlog.html（72）/ todolist.html（50）/ vehicle-maintenance.html（174）/ fire-checks.html（612）/ stockout.html（220）
│   ├── 任务流: tasks.html（220）/ tasks-new.html（346）/ task-detail.html（301）/ coding-pool.html（101）
│   ├── 管理: staff.html（309）/ vehicles.html（255）/ unified-search.html（324）/ audit-ocr-events.html（233）/ manage-category-prompts.html（817）
│   ├── 独立点数: point-count.html（157） / point-count-session.html（124）
│   ├── ⭐盘点: stock-count.html（385，盘点单列表 + 新建弹框 4 种范围）/ stock-count-session.html（575，详情 + 失焦即存 + 粘贴 + A5 提交确认 + 「⭕ 一键归零」）★ 2026-11-18 / 2026-11-20
│   ├── 库存: stock.html（497，库存查询页 + 分类树 + 导出 + 勾选列 + 「📋 加入盘点单」/「⭕ 归零所选」+ 行级停用按钮）★
│   ├── ⭐归零: stock-zero.html（506，归零页：勾选 / 全选 / 分类树 / 原因必填 / 受影响 SKU 锁定列表 / 页内粘性二次确认）★ 2026-11-20
│   ├── YPP 核查三页: shipping_ypp_review.html（17）/ inbound_ypp_review.html（16）/ loading_ypp_review.html（16）
│   │   └── 三页均只是壳，逻辑全部在 _ypp_review_include.html ★
│   └── mobile/             # 移动端页面（10 个文件，1,501 行）
│       ├── index.html（136）/ shipping-today.html（43）/ shipping-order.html（229）/ placement-count.html（88）
│       ├── inbound-today.html（43）/ inbound-order.html（129）
│       ├── loading-today.html（43）/ loading-order.html（167）
│       └── ⭐stock-count.html（212，移动端盘点列表 + 建单弹框）/ stock-count-detail.html（411，详情 + 分组 + 大按钮录数 + 拍照预填 + A5 提交确认）★ 2026-11-19
├── static/                 # 静态资源（js 13 个 4,927 行；css 3 个 1,449 行；vendor/opencv.js 9.9 MB 第三方本地化）
│   ├── css/app.css（807） / css/mobile.css（416） / css/point-count.css（104）
│   ├── js/common.js（267，公共工具）
│   ├── js/product_row_utils.js（665，商品行工具：件数换算/校验/mismatch/行内编辑/汇总；**三页共用**，2026-12-05 出货/入库接入）★
│   ├── js/placement_count.js（805，摆放图计数：**三页共用**，2026-12-09 装柜并入）★
│   ├── js/no_ai_label.js（68，免 AI 比对标签图上传，不做 OCR；**出货 + 装柜页引入**）★
│   ├── js/voice_input.js（285）
│   ├── js/point-count.js（313） / point-count-list.js（79）
│   └── js/mobile_*.js（5 个）：mobile_blur（68）/ mobile_detail（416）/ mobile_inbound_detail（385）/ mobile_loading_detail（356）/ mobile_placement（513）
│   ├── mainflow.png / furongflow.png / warehouse.png
│   └── notice/             # 通知图片
├── upload/YYYY-MM/         # 用户上传图片，按月分组（8 个目录 / 10,941 个文件 / ~3 GB）
│                            # ⚠️ 铁律：只增不删。任何脚本/命令都不许删这里面的文件(见「踩坑点 11」)
├── log/                     # 业务日志（log/YYYYMM/ 按天分文件，OCR/AI 落盘）
├── logging_setup.py        # 日志初始化（166 行）：trace_id ContextVar + 线程上下文传播 + 日志格式
├── tests/                  # 测试套件（145 个 .py = 顶层 142 + tests/regression/ 3；另有 14 个 jsdom 渲染脚本 + fixtures/ 5 组图片素材）
├── tools/                  # 主程序引用的工具代码（35 个 .py + 3 个 .js：顶层 26 + recovery/ 9）——被 app/blueprints/models/tests 真实 import 或点名配套的运行时工具（库存对账/结构体检/FK 修复/数量双模/刷新守门等）。一次性代码 + CLAUDE.md 维护工具（审计/对账/快照刷新/建档）一律放 scratchtools/（gitignored），不放此处。
├── docs/
│   ├── 功能亮点.md         # ⭐面向人的功能介绍（8 大亮点 + 实测数据 + 适合谁/不适合谁），2026-11-26
│   └── superpowers/       # 设计文档：specs/（20）+ plans/（19）+ e2e/ + regression/（截图）
├── sql/                    # SQL 脚本（15 个 = 13 .sql + 1 .json + 1 .txt；new.sql 为商品分类标准源 / new_sqlite.sql 为 SQLite 导入脚本，其余为历史导出与转换产物）
├── pyrightconfig.json      # Pyright 类型检查配置（仅覆盖 app.py + models/_db.py + models/__init__.py + models/_init.py）
├── _safe-snapshot/         # 高风险操作前的数据快照目录（当前存 8 份 product 重写 SQL 备份；**DB 快照统一走 D:\BAK\**）
├── start_server.bat        # Windows 启动脚本
├── setup_startup.ps1       # Windows 自启动 PowerShell 脚本
├── setup_firewall.bat      # 防火墙放行脚本（29 行）
├── 开发说明README.MD       # 面向人的工程手册（系统怎么搭/模块实现/启动/踩坑）
├── paddle_engine_dump.py   # PaddleOCR 引擎调试转储（518 行）
├── patch_lines.txt         # 临时补丁片段（5 行）
└── scratchpad.md           # 空占位文件
```

## 后端接口

接口主地址速览与逐接口详细说明见 [`后端接口.MD`](docs/guide/后端接口.md)。

## 数据库（50 张表）

> 库：`worklog.db`（SQLite / WAL，`user_version=2`）。**50 张表** = 49 业务表 + 1 临时表
> `_cleanup_safety_2026_07_30`；**67 索引**（53 显式 + 14 个 UNIQUE 隐式 autoindex）/ 0 视图（2026-12-11 只读实测）。
>
> 📘 **字段 / 索引 / 外键 / 业务口径 / 行数全在 [`database.md`](docs/guide/database.md)**（按域分组）。
> 本文件只留表名索引，**不再保存行数** —— 行数随使用漂移，以 docs/guide/database.md 与只读实测为准。

### 表名速查（按域，共 50）

| 域 | 张数 | 表 |
| --- | --- | --- |
| 订单主链路 | 9 | `shipping_orders` `shipping_records` `shipping_images` `inbound_orders` `inbound_records` `inbound_images` `loading_orders` `loading_order_records` `loading_order_images` |
| 摆放图标记 | 3 | `placement_marks` `inbound_placement_marks` `loading_placement_marks` |
| 独立点数 | 3 | `point_count_sessions` `point_count_images` `point_count_marks` |
| 商品主数据 | 4 | `product` `product_units` `product_categories` `piece_conversions` |
| 库存 | 7 | `warehouses` `product_stock` `stock_ledger` `stock_postings` `stock_posting_skips` `stock_counts` `stock_count_items` |
| 审计与 OCR 事件 | 3 | `audit_log` `ocr_match_event` `category_prompts` |
| 任务流 | 6 | `staff` `vehicles` `tasks` `task_items` `task_images` `task_events` |
| 基础记录与杂项 | 12 | `work_logs` `error_logs` `todo_items` `notices` `notice_images` `vehicle_maintenance` `vehicle_maintenance_images` `fire_checks` `fire_check_images` `stock_out_items` `voice_phrase_mapping` `daily_order_check` |
| 水电巡检 | 2 | `utility_patrols` `utility_patrol_images` |
| 临时表 | 1 | `_cleanup_safety_2026_07_30` |

### 三条跨表口径（细节去 docs/guide/database.md）

- **订单三套同构、主键隔离**：均为「订单 → 记录/明细 → 图片」；图片表统一带 `source`
  （`upload` / `ai` / `placement` / `copy_paper_label`）与摆放图计数列；**计数点在图片表，不在 marks 表**。
- **库存**：定点整数 ×10000；`stock_ledger` 是唯一来源、只追加，`product_stock` 是可重算的投影。
- **明细存文本快照不存 `product_id`**：改主数据必须连带改下游快照表；`ocr_match_event` 不参与半角化。
- **`ocr_match_event` 是三单共用表**（2026-12-16 第 0 批根治）：
  ① 新增 `record_source` 列（`shipping`/`inbound`/`loading`）标明事件属于哪一单；
  ② **去掉 `record_id` 外键** —— 三单明细 id 空间系统性重叠，原外键只指向
     `shipping_records`，导致入库/装柜的事件被 FK 静默拒绝（生产库：入库 65 张行级图
     28 张无事件、装柜 50 张 42 张无事件）；
  ③ 查询侧改用 **`(record_id, order_id)` 联合**定位（实测可唯一定位单），
     **不用 `record_source` 过滤** —— 历史回填有约 6.4% 歧义，过滤会让正常数据「查不到」，
     表现为「从没比对过」。`record_source` 只作审计标注。

> 废表走「迁数据 + 删表 + 删模型 + 删端点」四步（`product_units_new`、`copy_paper_images` 已删）。

## 关键实现细节

> **📄 已拆出**：§1–§11 / §13–§19 / §21–§29 共 27 个子节（564 行）的实现说明已迁到 [`关键实现细节.md`](docs/guide/关键实现细节.md)，
> 按模块组织的稳定参考；下表是索引，正文去新文件看。
>
> **本节保留**：§12（导入即校验）、§20（YPP 核查）—— 被 `tools/audit_claude_md_section_f.py` 断言绑定；
> §30–§38 —— 踩坑记录性质，与「踩坑点」节同域。
>
> | § | 已拆出主题（详见 [`关键实现细节.md`](docs/guide/关键实现细节.md)） |
> |---| - |
| 1 | 登录与权限（T6 新增） |
| 2 | 任务流状态机（任务流 M1） |
| 3 | OCR 引擎抽象层（五引擎） |
| 4 | AI 图片识别（出货） |
| 5 | 加面图标（商品明细重点列） |
| 6 | 图片上传流程（含安全校验） |
| 7 | 订单锁定 |
| 8 | 路由顺序（关键！） |
| 9 | 表单处理 |
| 10 | OCR 行级图 pipeline 共享层（2026-08-19 新增） |
| 11 | 缓存控制 |
| 13 | 备注汇总行（两列统计） |
| 14 | 单位归一化（码 → y） |
| 15 | 整列隐藏（shipping-records.html） |
| 16 | 登录状态与操作员头像 |
| 17 | OCR 标签退化预处理（kind: form_nolines / glare / redstamp；红章 R 通道单遍 / 无表格线两段修补 / 倾斜回正） |
| 18 | 移动端图片旋转（rotate_deg）+ 糊图标记（avg_conf < 0.5） |
| 19 | match-col 服务端不再渲染 → JS 动态补建 |
| 21 | placement 三页对齐基线（2026-09-11 复核） |
| 22 | 免 AI 比对标签图（`source='copy_paper_label'`，2026-09-09 重构 / 2026-10-08 扩到 0108） |
| 23 | 独立点数工具（`point_count`，2026-08-17） |
| 24 | 语音录入三档管线（拆分子模块） |
| 25 | 日终盘点（出货页，2026-10-26 新增） |
| 26 | 车辆维护记录：改记录 + 挂图片（2026-11-02 新增） |
| 27 | 消防检查记录：挂图片（2026-11-08 新增） |
| 28 | 商品明细行显示商品编号（入库 2026-11-13 / 出货 2026-11-14） |
| 29 | 入库过账（阶段 3 · 2026-11-17） |
>

### 12. 辅助单位提示与备注校验（支数换算）

每个明细行显示"辅助单位提示"列，通过 YPP（Yards Per Piece，码/支）将码数换算为支数。三层逻辑（Python 后端 + JS 前端一致）：

1. **unit='支'**：数量本身就是支数，直接显示 `X支`（无需 YPP 配置）
2. **unit='y'/'码' 且有 YPP 配置**：`qty / ypp` 换算出支数，显示 `X支+Y码`
3. **无 YPP 配置**：从备注中提取 `X支` 作为兜底

**YPP 匹配**（两轮）：

- 第一轮：找 `product_name` 匹配且 `spec_keyword` 在规格中出现的行（精确匹配）
- 第二轮：兜底取没有 `spec_keyword` 的默认行

**备注校验**（`check_remark` / `checkMismatch`）：

- 解析备注中的 `X支*Yy`（乘法语义）和 `X支+Yy`（加法语义）
- 期望值 = pieces × yards_per_piece + loose_yards，与 quantity 比较
- 不一致时：单支标粉色(info)，多支标红色(warn)

#### 导入即校验（概述 §f，2026-10-09 已闭环）

明细落库时按该行匹配到的换算规则，把「备注里的支数/件数」与「`quantity`」当场对账，不等事后人工翻单。**两条轨道**：

| 轨道              | 触发条件                                               | 规则来源                                    | 判定函数                                           | 结果字段             |
| --------------- | -------------------------------------------------- | --------------------------------------- | ---------------------------------------------- | ---------------- |
| **YPP（码基）**     | 商品在 `product_units` 配了 `is_usingyardforcounting=1` | `yards_per_piece`（int×100，消费方 `/100.0`） | `check_remark(remark, quantity, ypp)`          | `mismatch`       |
| **件数换算（纸类按件收）** | 命中 `piece_conversions` 规则（日本纸等）                    | `units_per_piece`                       | `check_piece_mismatch(remark, quantity, conv)` | `piece_mismatch` |

共用口径（两函数刻意对齐，改一处必须同步另一处）：

- 期望值 = `pieces × 每支/每件码数(张数) + loose`；`loose` 是备注里扣掉 `*` 段后剩下的裸码/裸张数之和
- 备注用 `*` 显式写了单支/单件值 → 以备注为准（`per_piece_override`），覆盖规则表配置
- 判定阈值 `abs(expected - actual) <= 0.01` → 一致（返回 `''`，无标志）
- 分级：`pieces == 1` → `info`（粉）；多件 → `warn`（红）
- **无规则 / 备注里没有「支」或「件」字 / quantity 非数字 → 一律跳过，不出标志**（宁可不报也不误报）
- 数量本身非法（空 / 含「货-」等非数字）→ 走独立标志 `qty_invalid`，此时 mismatch 为空（算术比对无从谈起）

> ⚠️ **别按 `unit` 分流**：实测确有 `unit='支'` 但数量实为**码数**的行（**出货 16 行 / 入库 26 行**，如 `露华里 quantity=390码 备注'13支'`），对这些行做 YPP 校验才有意义（13支 × 30码 = 390 ✓）。加 `unit` 守卫会漏掉这批。

**已闭环（2026-10-09）**：`_helpers.annotate_import_validation(records)` 在三页 `records/batch` 端点插入后调用，**原地**给每条 record 打标志并随响应体回传；`summarize_import_validation(records)` 汇总成顶层 `validation`。判定函数与列表页渲染**完全同一套**，已用 `tools/verify_import_validation.py` 断言「annotate 的 mismatch 必须 == 直接调 check_remark」零漂移。

**响应体字段**（字段名与列表页 `item` 同名，前端直接消费）：

| 字段                | 值                          | 说明                    |                                                           |
| ----------------- | -------------------------- | --------------------- | --------------------------------------------------------- |
| `mismatch`        | `''` / `'info'` / `'warn'` | YPP 轨道                |                                                           |
| `piece_mismatch`  | `''` / `'info'` / `'warn'` | 件数换算轨道                |                                                           |
| `qty_invalid`     | bool                       | 数量本身非法                |                                                           |
| `unit_hint`       | str                        | 辅助单位提示（如 `3支+4.5码`）   |                                                           |
| `piece_hint`      | str                        | 件数换算提示（如 `1500.0张/件`） |                                                           |
| `mismatch_detail` | dict                       | None                  | `{rule,label,expected,actual,diff,severity}`，供 hover 显示差额 |

顶层另有 `validation = {total, warn, info, qty_invalid, flagged}`。

**不落库（2026-10-09 拍板）**：mismatch 是「备注 + 数量」两个字段的算术关系，不落库也不丢信息；落库反而带来三页 × 迁移 × 备注一改就过期的成本。刷新时列表页现算即可。实测三张明细表均为 11 列、无 mismatch 字段。

**前端消费**（三页统一入口，`templates/_smart_add_modal.html`）：

- `readImportFlags(rec)` —— **优先消费服务端字段**，仅当 `mismatch`/`piece_mismatch`/`qty_invalid` 三者全 `undefined` 时才回退页面本地 JS 重算（防旧端点/异常降级）。这是「导入那一刻」与「刷新后」结论一致的关键。
- `importFlagPrefix()` / `applyImportFlagClass()` / `importFlagTitle()` —— 序号列图标 + 行底色 + hover 提示，三页共用，优先级 `qty_invalid > warn > info`（与后端 Jinja 模板一致）。
- `notifyImportValidation()` + `showImportToast()` —— 导入后弹一次汇总（只报有问题的情况，全对得上时不打扰）。⚠️ **不复用 `showToast`**：`placement_count.js`（三页共用）里的 `showToast` 在 IIFE 内部、不挂 `window`，三页全局取不到，故自建。
- 三页 build 函数改为读 `flags`：`buildShippingRecordRow`（共享模板，出货）/ `buildInboundRecordRow`（`inbound-records.html:1847`）/ `buildLoadingRecordRow`（`loading-orders.html:1314`）；`unit_hint` / `piece_hint` 也优先用服务端值。
- 入库页补了 `invalidQtyIcon()`（原先缺，三页图标语义现已统一：⚠️ 数量异常 / ❌ 数量对不上 / 💡 轻微偏差）。

**验证脚本**（新增 3 个，全部实测通过）：

- `tools/verify_import_validation.py` —— 纯函数级口径验证，用真实 `product_units` / `piece_conversions` 跑 14 条用例 + 6 条 `check_qty_invalid` 断言 + **零漂移不变量**断言。**14/14 通过，零漂移**。
- `tools/verify_import_validation_http.py` —— HTTP 端到端，三页各建临时订单（`order_num='__ZZ_TEMP_f_test__'`）打 batch 验标志，再 `SELECT id` 后按 `id IN (...)` 删（**禁 LIKE 模糊删**），跑完校验零残留。**三页全绿**（每页 13 项断言）。
- `tools/verify_import_validation_js.js` —— 前端逻辑验证，从 `_smart_add_modal.html` 抽出 6 个新函数在 Node `vm` 里实测（无框架依赖）。**29/29 通过**，重点验「**服务端优先**」：本地重算故意返回不同值时，服务端有值则本地调用次数必须为 0。

### 20. 出货 YPP 核查 / focus 跳转

`/shipping-ypp-review` 页（2026-08-22 上线）单页手动扫描，按 warn→info、日期倒序排列结果，点行跳转回 `/shipping-records?focus=<record_id>&focus_date=YYYY-MM-DD` 高亮闪烁目标行（IIFE 轮询 3s，行可能由 `initAllMatchColumns` 异步补建）。日期范围不含目标时弹 toast 提示用户调整。

数据源是 `_helpers.find_ypp_mismatches(records, units_cache)` —— 与概述 §f / §12 的「导入即校验」**同一套判定口径**（内部转调 `check_remark`），区别只是：§f 是**逐行导入当场提示**，这个页是**事后批量扫描 + focus 跳转复查**。改判定逻辑时两处必须同步。

### 30. ✅ 生产库 `product` 表的悬空外键（2026-11-17 发现 → 2026-12-07 对账确认已修）

> **已修（2026-12-07 只读实测）**：当前 `product` DDL 只剩 `FOREIGN KEY (category_id)`，指向已 DROP 的 `product_weight_categories` 的 FK 子句已不在；`weight_category_id INTEGER` 列保留但无 FK。把生产库 `backup()` 到 `:memory:`、`PRAGMA foreign_keys=ON` 下 `INSERT INTO product` **成功**。以下为历史问题记录，供回溯，勿再按「当前是坏的」处理。

**历史问题**：生产库 `product` 表曾带一条外键 `weight_category_id → product_weight_categories(id)`，  
而 `product_weight_categories` **在整个代码库里根本不存在**（2026-10-14 `DROP TABLE`）。  
→ 当时 `PRAGMA foreign_keys=ON` 下 `INSERT INTO product` 报 `no such table: main.product_weight_categories`  
→ 那时「产品管理」页新增商品确实是坏的。

**根因**：存量库结构与当前 DDL 漂移。阶段 1.6 是「全新库缺列」，这次反过来 —— 老库**多**了一条指向空表的 FK。`CREATE TABLE IF NOT EXISTS` 对已存在的表**不会重建**，所以这条 FK 一直躺着。

**修复产物形态**：重建 `product` 表摘掉父表不存在的 FK 子句；索引 / 触发器 / 行数 / AUTOINCREMENT 计数复原，`weight_category_id` 列保留（全代码库零引用，删列是另一件事）。修复脚本 `tools/fix_product_dangling_fk.py`（默认演练）曾备好，但**实际落库时点与操作记录未找到**（历史 memory 最后一次提及是 11-14「未完成」）。

### 31. ⚠️ `init_db()` 的写事务边界（2026-11-17 阶段 3 引入，已修）

**规矩**：往 `models/_init.py` 的 `init_db()` 里加**任何一条 DML**，  
**必须紧跟一个 `conn.commit()`**；否则这条 DML 打开的隐式写事务会一路带到函数最后一行，  
让**整个启动过程**占着 SQLite 写锁 → 并发写库时 `busy_timeout` 等满 30s 后报  
`database is locked`。

**为什么会有这条规矩**（阶段 3 踩出来的）：

- 阶段 3 加了 `INSERT OR IGNORE INTO warehouses (code='FR')` ——  
  这是**稳定库上 `init_db()` 的第一条 DML**（此前只有 `CREATE TABLE IF NOT EXISTS` 全是 no-op，  
  一次性迁移都有 `if 'xxx' not in cols` 守卫，稳态不跑 → **一次写都没做过**）。
- Python `sqlite3` 默认 `isolation_level=''` → DML 自动开事务且**到显式 commit 才结束**。  
  → 那条种子 INSERT 的写事务带着剩下几百行 DDL 一起跑 → **启动全程占着写锁**。
- 原来的 `conn.close()` 写在函数**最后一行**、**不在 try/finally 里** →  
  `init_db()` 中途抛异常时连接连同未提交事务一起泄漏 → **写锁被永久持有**。

**已修**：`init_db()` 拆成**薄壳 + `_init_db_impl(conn)`**（壳里 `try/except/finally`  
保证异常也 rollback + close）；种子 INSERT 后**立刻 commit**；种子 INSERT 包  
`try/except sqlite3.OperationalError`（被占锁时不让整个应用起不来 ——  
`OR IGNORE` + 行本来就存在，失败无害）。

**回归测试**：`tests/test_stock_posting.py` 的  
`test_init_db_closes_connection_when_it_raises` +  
`test_init_db_does_not_hold_write_lock_after_return`。

> 📌 这类「只在全量套件上下文里炸、单跑必过」的失败，第一反应应该是  
> **「谁在抢同一个 `worklog_test.db`」**，而不是「我改的代码坏了」。  
> ✅ **2026-12-09 已根治**：测试库改为**按进程唯一**（`worklog_test_<pid>.db`），
> 并发 session 各用各的库 → 见 [`docs/history/测试基线归零.md`](docs/history/测试基线归零.md) §42.1。
> `tests/test_voice_api.py` 的 autouse fixture 里那句 `except sqlite3.OperationalError: pass`  
> 就是锁竞争的旧痕迹 —— 它把错误吞了，所以竞争一直存在、一直没变成 ERROR，  
> 直到 `init_db()` 也变成受害者才炸出来。

### 32. 入库过账前端（阶段 4 · 2026-11-18）

入库页 `/inbound-records` 订单头：**📥 过账** + **↩ 冲销** 两个按钮 + 三个状态徽章。

**徽章**（服务端渲染，首屏就有；过账/冲销后 JS 局部刷新）：

| 徽章         | 含义             | 出现条件                         |
| ---------- | -------------- | ---------------------------- |
| `✓ 已过账`    | 有入账流水          | `counts.posted > 0` 且**未冲销** |
| `⚠ N 行未入账` | 有跳过行（点「过账」看原因） | `counts.skipped > 0`         |
| `↩ 已冲销`    | 已红字冲销，余额回到过账前  | `is_reversed`                |

> ⚠️ **冲销后不显示「✓ 已过账」** —— 余额已回过账前，再挂着会让人以为货还在账上。

**按钮状态**：

- 「📥 过账」：未锁定 → **disabled**（title「请先锁定订单」）；锁定后按 `can_post` 启用。  
  `toggleInboundLock()` 改完锁定状态会调 `refreshStockBadges()` 刷新可用性，**不用刷新页面**。
- 「↩ 冲销」：`can_reverse` 为真才显示（还有没被冲销的入账流水）。

**过账弹框**（`_stock_posting_modal.html`）：

- 过账前：仓库名（`warehouse.name` + `code`）+ 汇总四格（总行数 / 已入账 / 未入账 / 待过账）
- 过账后**原地转结果视图**（不关窗）：`✅ 结果摘要` + `⚠ 跳过行明细表`（品名/规格/数量/单位/**原因**）
  - `🔒 未启用提示块`（已入账但 `is_tracking=0`，对外显示 0）→ 按钮变「完成」
- ⚠️ 为什么要有结果视图：跳过是**过账动作的结果**，事前无法预判哪行匹配不上 `product`  
  → 直接弹 toast 关窗的话，用户得再点一次过账才看得到「哪行没入账、为什么」

**冲销二次确认**：写明「本单已过账 N 行 / X（折算后）」+「冲销后会写入负数流水，余额回到过账前」  
+「⚠ 原记录永久保留；冲销过的行不能再重新过账」。

**后端增量**（阶段 3 之上）：

- `stock_posting.get_stock_status_bulk(order_ids)` —— 列表页一次连接查完所有单的过账状态  
  （一个日期区间可能几十张单，前端逐单 GET `/stock-status` 会打出同样多个请求）
- `get_stock_status()` 补 `warehouse`（仓库名）+ 每行 `resolvable`（这条跳过行补齐资料后能否再补过账）

**测试**：`tests/test_stock_posting_ui.py`（10 条）+ 浏览器实测（5051 副本实例）

### 33. 盘点单（阶段 5 · 2026-11-18）

盘点是**一项作业**（拿清单去数 → 分几批录 → 最后统一提交），所以做成**单据**  
（`stock_counts` + `stock_count_items`），**不是弹框**。

**三层结构**：

| 层    | 文件                                    | 职责                                                                |
| ---- | ------------------------------------- | ----------------------------------------------------------------- |
| 模型   | `models/inventory.py`                 | `StockCount` / `StockCountItem` + ⭐`StockLedger.split_by_as_of()` |
| 服务   | `blueprints/stock_counting.py`（440 行） | 建单范围解析 / 批量粘贴 / 导出 / **A5 差额计算** / 提交（事务）                         |
| HTTP | `blueprints/stock_count.py`（469 行）    | 页面 `/stock-count` + `/stock-count/<id>` + 11 个 REST 端点            |

⭐ **A5 时点口径（本阶段最核心的一条）**：

```
差额 = 实盘 − 基准余额 − 期间变动
```

「基准余额 + 期间变动」**恒等于**「当前余额」→  
**「先数货后入库」和「先入库后数货」两种顺序，提交后余额都 = 实盘数**；  
区别只在于弹框给用户看的**四个数**（实际 / 基准 / 期间 / 调整）和  
**期间变动逐笔明细**是否讲得清。

⚠️ **切分口径的坑**（`occurred_at` 是日期、`as_of` 是时刻，**不能直接比大小**）：

- `occurred_at > date(as_of)` → 期间变动
- `occurred_at == date(as_of)` 且 `created_at > as_of` → 期间变动（先数货后入库）
- 其余 → 基准内（含「先入库后数货」）
- **冲销流水（负数）也要算进去** —— 不算的话「冲销后余额」和「基准余额」对不上

⭐ **A5 选 5.10 完整实现**，不选 5.11「`open` 期间禁过账」简案 ——  
完成判据 4 / 6 **都要求「盘点期间发生过出入库」这个前提**，  
5.11 简案下这个前提根本不成立 → 判据变成无法验证的空条。

**其他契约**：

- **A1**：`balance_after` = 本笔之后的余额；**A4**：`occurred_at` = **盘点基准日**（`as_of[:10]`，不是今天）
- **A2**：整个提交 = 一个 `BEGIN IMMEDIATE` 事务 + 一个连接
- **A8**：启用**只**走盘点 / 归零 —— 提交时对**已录数**的行置 `is_tracking=1`；**未录的行不参与提交、也不启用**
- **A7**：提交写 `audit_log`（操作人自动注入）；**归零不填原因 → 400**
- **不可撤销**：已提交的单据**不能改 / 不能删 / 不能重复提交**（都 409）—— 它写过 adjust 流水，删掉会让流水失去出处
- `adjust` 流水的 `uniq_key` = `adjust:count:{count_id}:{product_id}`（比上游的 `adjust:{seq}` 更能防重复）

**批量粘贴的两个关键口径**：

1. **从右往左取最后一个 token 当实盘数** —— 否则「白磅布 A1 20」这种「品名 + 规格」写法解析不出来
2. **编号容错**：product_id / 商品编号（**容忍漏前导 0**）/ 品名 + 规格；  
   只给品名命中多行 → **明确报错让人补规格**（不猜）

**页面**：

- `templates/stock-count.html`（355 行）—— 列表（状态徽章）+ 新建弹框（4 种范围：全仓 / 按分类 / 按搜索结果 / 勾选商品）
- `templates/stock-count-session.html`（499 行）—— 详情：明细表 + **失焦即存** + 批量粘贴 + ⭐A5 提交确认弹框

⚠️ **提交确认弹框不用原生 `confirm()`** —— 原生弹框会**卡住渲染进程**  
（嵌入式浏览器里点下去直接超时），且与阶段 4 过账 / 冲销弹框口径不一致。  
改成**页内二次确认**：第一次点 → 红色警告条 + 按钮变「⚠ 确定提交」；第二次点才真提交。

**测试**：`tests/test_stock_count.py`（**20 条** = 8 条完成判据逐条 + 附加 12 条）

- 库存全套 **209 条全绿** + 浏览器实测（5051 副本实例全链路）

**性能实测**（全仓 1696 个 SKU，2026-11-18）：

| 操作                  | 耗时         | 体积              |
| ------------------- | ---------- | --------------- |
| 建单（全仓快照账面数）         | **0.12 秒** | —               |
| 详情页渲染（服务端全量 1696 行） | **0.46 秒** | **1.5 MB HTML** |
| 详情 API（JSON）        | 0.04 秒     | 354 KB          |

> 建单之所以快：`bulk_create_with_snapshot` 已从「逐行 SELECT + 逐行 INSERT」改成  
> **一次 IN 查询 + `executemany` 批量插入**（1600 SKU 的查询次数从 3200 降到 1）。  
> ⚠️ 详情页是**服务端全量渲染**（不做分页）—— 盘点要能一屏看到全部行才好用，  
> 1.5 MB 在 localhost 下可接受；**将来若要分页**，客户端筛选就废了，得改成「服务端筛选 + 分页」。

**阶段 5 踩到的 1 个坑（写测试夹具前必读）**：  
⚠️⚠️ **手写测试数据会污染「别的测试文件」** ——  
`tests/test_stock_posting.py::_assert_a1_consistent()` 扫的是**整张 `stock_ledger` 表**，  
校验 `balance_after` **逐笔链连续**。  
本轮新写的 `tests/test_stock_count.py` 夹具 `_insert_ledger()` 把 `balance_after`  
默认取成「**本行数量**」—— 这只在「该 (仓,SKU) 的**第一行**」成立，  
同一商品的第二行起链就断了（`prev=10` + `qty=5` vs `ba=5`），  
于是**阶段 3 的老测试 `test_criterion9` 挂了**（本轮一行没碰它，排查方向完全被带偏）。  
**修法**：夹具的 `balance_after` 默认改成「该 (仓, SKU) 到本行为止的 `SUM(quantity)` + 本行数量」，  
链永远连续。修完全量回归 `failed` 回到基线 33。  
→ **教训**：新增测试文件后**一定要再跑一遍全量**，核对 `failed` / `errors` 计数是否与基线**逐项一致**；  
数字对不上，先怀疑**自己新加的夹具**，别急着怀疑生产代码。

### 34. ⭐ 测试用**当天日期**建单，别硬编码（2026-11-21 · 阶段 7 收尾回归时踩中）

**现象**：阶段 7 全量回归跑出 **36 failed**（基线 33），多出的 3 条全在  
`tests/test_stock_posting_ui.py`（过账按钮 / 已过账徽章 / 已冲销徽章）——  
**阶段 7 一行没碰入库页**，乍看像被自己改崩了。

**真因**：入库页默认日期窗口是「**今天往前 2 天**」  
（`blueprints/inbound.py`：`end = today; start = end - timedelta(days=2)`），  
而测试把订单日期**写死**成 `'2026-11-18'`：

| 日期                | 默认窗口              | 订单 11-18 在不在 |
| ----------------- | ----------------- | ------------ |
| 2026-11-18（写测试当天） | 11-16 ~ 11-18     | ✅ 在          |
| 2026-11-20        | 11-18 ~ 11-20     | ✅ 在（边界）      |
| **2026-11-21**    | **11-19 ~ 11-21** | ❌ **掉出窗口**   |

订单不渲染 → `_order_block()` 的 `html.split('data-order-id="…", 1)[-1][:6000]`  
**切不到分隔符就返回整页** → 前 6000 字符（`<head>` + CSS）被当成订单区块 →  
断言「里面没有 `stock-post-btn`」→ **3 条一起误报失败**。

⚠️ **这类失败最容易被误判成「生产代码被改崩了」** ——  
报错信息里那 6000 字符的 HTML 看着完全正常，肉眼很难看出是「区块根本没渲染」。

**修法**（已落地）：`_make_order()` 里的日期改成 `date_cls.today().isoformat()`，  
并在文件头写清「日期必须用当天」的来龙去脉。

**教训**：

- **任何走「带日期过滤的列表页」的测试**，造数日期都要用**当天**（或显式传 `?start_date=&end_date=`）。
- **`html.split(sep, 1)[-1][:N]` 这种「取区块」的写法要能区分「没找到」** ——  
  没找到时 `split` 返回**整页**，不会报错，只会静默给出错误区块。  
  更稳的写法是 `html.split(sep, 1)[1][:N]`（越界会 IndexError）或先 `assert sep in html`。

### 35. ⚠️ 原生 `alert()` / `confirm()` 会**卡死渲染进程**（2026-11-21 · 阶段 8 浏览器实测踩中）

**现象**：在嵌入式（Electron）浏览器里点「添加产品」按钮 → **直接超时 275 秒**，  
页面彻底没反应；连 `reload` 都超时，只能靠 `press_key Enter` 把原生弹框关掉才活过来。  
点「删除」按钮同样超时。

**真因**：`templates/products.html` 的  
`openProductModal()` 里有 `alert('请先在左侧选择要归属的分类…')`，  
`deleteProduct()` 里有 `confirm('确定删除该产品吗？')`。  
**原生弹框是同步阻塞的** —— JS 停在那一行不动，整个渲染进程就没法响应任何输入。  
（服务端完全正常：API 一直 200，日志也干净。）

⚠️ 这也解释了项目为什么早就定下「**不要用原生 confirm()**」这条规矩：  
原生弹框不只是"不好看"，它会**卡住渲染进程**，自动化测试直接没法跑。

**修法**（阶段 8 已落地）：

- 7 处 `alert()` → 页内 `showToast()`（页面本来就有这个组件）。
- 1 处 `confirm()` → **粘性武装式页内二次确认**：第一次点删除按钮 → 按钮变红 + 文案变  
  「⚠ 确定」，第二次点才真删；武装态**不靠计时器撤销**（同 `stock.html` 停用 /  
  `stock-zero.html` 归零的口径）。失败时 `_resetDeleteArm()` 复位允许重试。
- 加静态断言防复发：`tests/test_stock_product_retire.py::test_products_page_has_no_native_dialog`  
  （扫 `alert(` / `confirm(` / `prompt(`，注释行除外）。

**教训**：写前端交互时，**任何原生弹框都是定时炸弹** ——  
用户能忍，但**自动化测试会直接卡死**，而且现象是"页面没反应"，  
很容易被误判成后端挂了或模板写崩了。  
→ 统一用页内 toast + 页内二次确认。

### 36. ⚠️ 批量改造器的**校验器**会自己把自己判死（2026-11-21 · 阶段 8 改造 64 个建档脚本时踩中）
**现象**：`tools/_retire_product_qty_fields_stage8.py --apply` 跑完，  
**64 个文件全报 FAIL「改后找不到 INSERT」**。但逐个 `git diff` 看，  
**文件其实全改对了**（14 列 → 12 列、? 数量同步、元组同步）。

**真因**：改造器用同一个 `_find_insert_block()` 做两件事 ——  
① 改造前定位「列清单**含**目标列」的块；② 改完后校验「这个块还对不对」。  
但 ① 的筛选条件是 `{'stock_quantity','aux_quantity'} & set(cols)`，  
**改完之后列里已经没有目标列了** → ② 必然找不到块 → 必然 FAIL。  
**校验器复用了带前置条件的查找器**，于是自己把自己判死。

**修法**：给查找器加参数 `require_targets=True/False`，  
**校验路径传 `False`**（只认「这是个 `INSERT INTO product` 块」，不关心列里有没有目标列）。  
同时收紧表名正则 `INSERT\s+INTO\s+product\b`（原来会误匹配 `product_categories`）。

**教训**：

- **「定位用的筛选条件」不能拿来当「校验用的判据」** —— 校验要问的是  
  「改完之后结构还自洽吗」，不是「改完之后还能按老条件找到吗」。
- 批量改造器**必须先在副本上演练**（本轮：`--verify-only` 逐个文件校验  
  列数 == ? 数 == 元组长度 + `py_compile` + 临时库试插，64/64 通过才算数）。
- 改造器的**自检失败 ≠ 改造失败**：报 FAIL 时先看 diff 再下结论。

### 37. ⚠️⚠️ 内联 `<script>` 里的**字面量 `</script>`** 会腰斩整个脚本块（2026-11-22 · 阶段 9 浏览器实测踩中）

**现象**：出货页点「📤 扣减」→ **弹框打不开、按钮像没绑事件**；  
但页面其余部分完全正常，后端 API 手工调也正常 —— 第一反应是「前端没绑 onclick」。

**真因**：`templates/_stock_posting_modal.html` 的 JS **注释**里写了  
`<script>window.STOCK_BIZ = ...;</script>` 当示例。  
HTML 解析器在 script 元素内**遇到闭合标签就提前截断整个 script 元素** →  
弹框的脚本块被腰成两半 → **SyntaxError** → 弹框的  
`openStockPostModal` / `confirmStockPost` 全部没定义 → **功能静默失效**。  
（**入库页、入库过账弹框也一起中招** —— 一个共享模板污染三个页面。）

**修法**：

- 注释里只写 JS 那一行，**绝不带 HTML 标签**；并加一条警示注释说明原因。
- ⭐ 新增 `tools/check_inline_script_tags.py`：**全站 54 个页面渲染 → 逐个内联块 `node --check`**  
  → 当前 **0 问题**。这是**长期守门**，以后任何人往内联块里贴 HTML 标签都会被体检抓出来。
- `tests/test_stock_outbound.py` 第 10 组加静态断言（全仓模板内联块无字面量 `</script>`）。

**教训**：

- **内联脚本里出现 `</script>` = 静默的功能失效** —— 不报错、不 500，只是那个功能不工作了。  
  这种 bug 极难靠「读代码」发现（注释看起来完全正常），只能靠**渲染后跑语法检查**。
- 共享模板的**一个字符**能同时废掉三个页面 —— 改共享模板后要**逐页实测**，别只测一个。
- 页面里"按钮点了没反应"时，**先查浏览器 Console 有没有 SyntaxError**，别急着查后端。

### 38. ⚠️ 护栏会**随数据自愈** —— 文档口径必须跟着数据走（2026-11-23 · 唯一索引恢复后踩中）

**现象**：用户 2026-11-21 拍板「全库允许重复」→ 我把 `init_db()` 改成  
「**有重复键就跳过建索引**」→ 文档也照着写成「全库允许重复」。  
用户 2026-11-23 把那组重复（海绵 / `10mm中密`）改掉了 →  
**库里重复清零 → 下一次服务重载，`init_db()` 自动把唯一索引建了回来**。  
于是「20:06 的拍板」被**数据推翻了**，而文档还写着旧口径。

**根因**：`init_db()` 是**每次服务启动都跑**的 → 索引状态不是「一次性决定」，  
而是**「当前库里有没有重复键」的函数**。文档把它写成了「一条固定政策」。

**修法**：

- 文档口径改成**规则**而不是**快照**：  
  「0 组重复 → 建索引；≥1 组 → 跳过 + 留日志，绝不抛异常」。
- 每次有人改过 `product` 的品名/规格后，**索引状态要重新核**（`sqlite_master` 一查即可），  
  别拿几小时前的结论当现状。
- ⭐ **`CLAUDE.md` 里凡是「当前库里是什么状态」这类描述，都当成会腐烂的** ——  
  跟「测试用当天日期建单，别硬编码」是同一类问题（踩坑点 34）。

**顺带清掉的隐患**：`scratchtools/_insert_324_from_image.py` 里还留着 20:06 决定的  
`DROP INDEX uk_product_name_spec` —— 那条语句**只删不建**。  
万一有人重跑它，护栏会被删掉且再也长不回来。  
（好消息：它的演练断言依赖旧重复对，重复清零后会在**演练阶段**中止 → 写不进生产库；  
查证方式见 `scratchtools/_check_buildscript_key_collisions.py` —— 81 行全部早已入库，重跑必撞 `uk_product_code`。）

**教训**：

- **「政策」和「状态」要分清**：政策是用户拍的、状态是数据算出来的。  
  代码实现的是**规则**，文档却写成了**政策** → 数据一变就自相矛盾。
- 任何**幂等重建**的机制（建索引 / 建表 / 建视图）都会在下次启动时  
  按**当前数据**重新裁决一遍 —— 评估它时要把「重启」算进去。
- ⭐ **长期守门脚本别起 `_` 开头的名字**：`.gitignore` 里 `_check_*.py` 被归为  
  「用一次就丢的临时脚本」→ 直接吞掉，提交时 `git status` 都看不见。  
  项目惯例是 **`check_*` / `verify_*`** 入库（`check_inline_script_tags.py` /  
  `check_fresh_db_schema.py` / `verify_stock_balance.py` / `stock_schema_check.py`），  
  **`_` 前缀留在本地不提交**。

## 访问控制与启动安全（2026-12-14 安全收口）

> 起因：2026-12-14 的全面体检发现运行态有 4 处严重问题（开着 Werkzeug 交互式
> 调试器且绑局域网 / GET 类 API 全免登录导出 9.3 MB 审计数据 / 开机自启指向
> 另一份落后的工作树 / 语音调试录音落在公开目录）。本节是整改后的**现行口径**。

### A. 三层闸门（`app.py`）

| 层 | 位置 | 管什么 |
|---|---|---|
| 页面闸门 | `_require_login` | 除白名单外的**页面**没 session 就跳 `/login` |
| API 闸门 | `_require_operator_for_api_mutations` | **`/api/v1/` 下所有方法**都要 `operator_id`（含 GET） |
| 文件闸门 | `blueprints/upload.py` 的 `bp.before_request` | `/upload/**` 要 `operator_id` **或**有效**签名 URL**（`sig`+`exp`，按路径签、1 小时 TTL） |

**session cookie 加固（2026-12-19，`app.py` 的 `create_app()`）** ——
此前本项目**从未配置** `SESSION_COOKIE_*`，Flask 3.1.3 默认值是
`httponly=True` / `secure=False` / `samesite=None` / **31 天长效**，
而服务跑在局域网明文 HTTP 上 → 长效凭据裸奔。现已显式配置：

| 配置 | 值 | 为什么 |
|---|---|---|
| `SESSION_COOKIE_HTTPONLY` | `True` | 防 JS 读 cookie（显式写，不依赖默认值） |
| `SESSION_COOKIE_SAMESITE` | `'Lax'` | 跨站 GET 仍带 cookie（登录后跳回原页靠它），跨站 POST **不带** → 顺带削掉一大半 CSRF 面。不用 `Strict`：Strict 会让微信里点链接进来的首个请求不带 cookie |
| `SESSION_COOKIE_SECURE` | **按请求协议自适应** | 见下方「为什么不能硬设 True」 |
| `PERMANENT_SESSION_LIFETIME` | **12 小时** | 原 31 天。12 小时是「**闲置** 12 小时」而非「总共 12 小时」—— 有操作就自动续期（`SESSION_REFRESH_EACH_REQUEST=True`） |

⚠️ **为什么 `SESSION_COOKIE_SECURE` 不能硬设 `True`**：移动端 `/m/*` 走的是微信里点开的
`http://<局域网IP>:5050`（明文，无 TLS），浏览器遇到 Secure cookie 在 `http://` 下
**直接拒发** → 选完身份立刻掉登录。故实现为自定义 `SessionInterface`
（`_SecureAwareSessionInterface`）：**仅当** `request.is_secure` 或请求头带
`X-Forwarded-Proto: https` 时才打 Secure 标记。

💡 **将来上 TLS 的正确姿势**：前面挂反代（nginx/caddy）终结 HTTPS 并转发
`X-Forwarded-Proto: https` → 程序自动开始给 cookie 加 Secure，无需改代码。
⚠️ 反代必须**自己剥掉**客户端传来的 `X-Forwarded-Proto`（否则 http 请求能伪装成 https）。

**API 匿名读白名单**（`_API_PUBLIC_GET_RE` / `_API_PUBLIC_GET_OCR_DETAIL_RE`）——
只有移动端免登录页面真正要用的两个形状：

- `GET /api/v1/{shipping,inbound,loading}-orders/images/<id>/match-status`（轮询 OCR 进度）
- `GET /api/v1/{shipping,inbound,loading}-orders/images/<id>/ocr-detail`（点徽章看详情）

⚠️ `ocr-detail` 匿名可调，但端点内部会把 `prompt_payload` / `ai_raw_response` /
`operator_name` **裁掉**（移动端 UI 只用 `ocr_text` + 状态 + 理由，裁掉不影响显示）。
新增免登录读接口时**必须**在白名单里显式登记并写清理由 —— 默默放行 = 又一次数据裸奔。

### B. 移动端免登录的边界（`/m/*`）

- `/m/*` 页面**仍然免登录**（微信里点链接直接用，是明确的产品决策，别动）。
- ⚠️ 2026-12-16 A 档：`mobile_guest` 这个**全局布尔**已整条撤销（`app.py` 的
  `_mark_mobile_guest` 已删）。它是**假防线**：任何人访问一次 `/m/` 就被打上标记，
  之后就能下载 `upload/` 下**任意**文件（实测 1.15MB 标签照 200 直接取走）——
  「只拿到 URL 的人取不到」这个设计意图**根本没成立**。
- 现在改用**签名 URL**（`blueprints/_upload_sign.py`）：服务端渲染时给每个图片 URL 附
  HMAC 签名 + 过期时间；签名绑定**具体路径** → 拿到 A 图的签名下不了 B 图，
  外传的链接过期即失效。模板里写 `{{ upload_url(img.rel_path) }}`
  （`upload_url` 是 Jinja 全局，`app.py` 里注册）。
- 签名**不代表任何身份** —— 写操作仍然要 `operator_id`。
- `voice-debug/` 子目录**不对外提供**（原始录音 webm + 裸 pcm，含客户口述内容）；
  录音调试的落盘位置已从 `upload/voice-debug/` 迁到 `log/voice-debug/`。

### C. 启动开关（全部走环境变量，见 `.env.example`）

| 变量 | 默认 | 作用 |
|---|---|---|
| `FLASK_DEBUG` | `0` | 1 = 改代码自动重载 + 完整 traceback 到控制台/`log/` |
| `WORKLOG_HOST` | `0.0.0.0` | 监听地址（手机要能连） |
| `WORKLOG_PORT` | `5050` | 监听端口 |
| `WORKLOG_INTERACTIVE_DEBUGGER` | `0` | Werkzeug 交互式控制台（**= 任意代码执行面**） |

⭐ **`use_reloader` 与 `use_debugger` 是两个独立开关**（`app.py` 末尾的 `app.run`）：

- `FLASK_DEBUG=1` → `use_reloader=True`（自动重载照旧）**但 `use_debugger=False`**
  → 浏览器里**不会**渲染含源码的错误页，也没有可执行代码的 `/console`。
- 未捕获异常的完整 traceback 仍然打到**控制台与 `log/YYYYMM/app-*.log`**（不经过 HTTP 响应）。
- `WORKLOG_INTERACTIVE_DEBUGGER=1` 时，程序会**强制只绑 127.0.0.1** —— 它绝不能挂在局域网地址上。

### E. 角色门（`can()`）与作用域身份（2026-12-16 A 档）

> 起因：2026-12-16 复审实机复现 —— `models/_permissions.can()` 此前**只在
> `blueprints/task_flow.py` 被调用**。三单写端点、库存改账、审计导出、商品主数据
> **一处都没接** → 最低权限的「打码」员工实测能改/删他人订单与行级图、能导出
> 20MB 审计 CSV、能提交盘点改动账面数。任务流那 7 个动作有门，订单/库存/审计
> 几十个写口**裸奔**。另外 `GATE_TO_ACTION` 缺「已完成」键 → 推进到最后一步时
> 权限校验整段被跳过（搬运/司机/文员/调度四种角色全部 200）。

**角色口径**（按生产库实际分布：文员 44 / 调度 6 / 仓管 2 / 司机 1 / 打码 1）：

| Action | 允许角色 | 覆盖的端点 |
|---|---|---|
| `EDIT_ORDER` | 文员、调度、仓管 | 改明细 / 改订单头 / 删订单 / 删商品 |
| `DELETE_IMAGE` | 文员、调度、仓管 | 删行级图（= 删证据） |
| `MANUAL_VERIFY` | 文员、调度、仓管 | 人工核查（覆盖 AI 判定 → 绿牌）、单条警告核查 |
| `EXPORT_AUDIT` | 文员、调度 | 审计事件导出（含 AI 提示词与原始返回） |
| `VIEW_COST_PRICE` | 文员、调度、仓管 | 商品主数据（含 `cost_price`） |
| `STOCK_POST` | 文员、调度、仓管 | 过账 / 红冲 / 归零 / 启停 / 提交盘点 |
| `SIGN_OFF` | 本单司机，或文员/仓管代录 | 已卸货 → 已完成 |
| `CAPTURE` | 文员、调度、仓管、司机、搬运 | 现场采集：拍照 / 摆放图 / 打点 / 拷贝纸（只加证据，不改单据） |
| `MANAGE_STAFF` | 调度、文员、仓管 | 人员档案增删改（权限的源头） |

- 统一出口：`blueprints/_perm.py`（`current_operator()` / `has(action)` / `deny_msg(action)`）。
- 权限检查插在端点**最前面** → 未授权时**不泄露**「记录是否存在」（403 而不是 404）。
- 商品列表端点**不拦整个列表**，只把 `cost_price` 摘掉（低权限角色仍要选品）。
- ⚠️ 这是**行为变更**：此前这些写口「登录即全能」。口径如需调整，改
  `models/_permissions.py` 的规则段一处即可（不要在各蓝图里另写判断）。

**作用域身份（Scoped Identity）**：

- `POST /m/stock-count/identity` 此前直接写 `session['operator_id']` → 任何人可
  **铸造**任意身份（包括文员），且免登录页把在册员工的 id+姓名+角色整份渲染进 HTML。
- 现在发的是**盘点专用**身份：`session['op_scope']='stock_count'` + `op_scope_exp`
  （12 小时 TTL），**只能调 `/api/v1/stock/counts/*`**（`app.py` 的 `_scope_denied`
  统一拦，其余 API 403、其余页面送回盘点页）；领身份还要**能盘点**（文员/仓管）
  且有频次限制（同会话 60 秒 3 次、同 IP 10 分钟 20 次），并写审计日志。
- 已经是完整登录态的人再点「选我」→ 保持 `/login` 的换人语义（**不降权**）。
- ⚠️ 「选人即登录」是本产品的既定模型（`/login` 同样不校验密码）—— 本节只收窄
  **免登录页面那个入口**的权限半径；认证本身（密码 / PIN）是另一批的活，需要产品决策。

### F. 三单写端点角色门 + 迁移健壮性 + 人员档案门 + 移动端身份入口（2026-12-16 A 档补漏）

> 📌 本批（0 档 + A 档）的实施与复核记录已归档 → [`docs/history/第4批-绿牌不变量与认证授权.md`](docs/history/第4批-绿牌不变量与认证授权.md)（含独立复核抓到的 5 处、角色口径表、下一批清单）。

> 起因：A 档收尾后的**独立复核**（verifier 子代理）实机复现出三条洞 + 我自查出一条断链：
> ① **三单写端点仍裸奔**：A 档只接了「三单共享实现」的 6 个写端点
>    （`blueprints/_order_api_common.py`），三单蓝图**自己**的写端点一处没接 → 实测
>    「打码」`POST /api/v1/shipping-orders` → 201 建单、`POST .../records` → 201 加明细、
>    `PATCH .../<id>` → 200 改单头、`DELETE .../records/<id>` → 200 删明细。
> ② **迁移静默失败**：`ocr_match_event` 的回填表达式**硬引用** 9 张业务表，而这些表在
>    `init_db` 的**后面**才建 → 老库 / 换机恢复场景报 `no such table: shipping_images`
>    且被 `except` 吞掉 → 表里没有 `record_source` → 之后每次 OCR 事件 INSERT 都失败
>    → **人工核查全线 500**（证据链断）。
> ③ **人员档案提权链**：`POST /staff/add` 无门 → 实测「打码」真建出 `role=调度` 账号
>    → 再登录即拿到高权限。
> ④ **移动端现场作业断链**（自查）：API 闸门要求所有写操作有 `operator_id`，但移动端
>    页面**没有身份入口**（navbar 被 `{% block navbar %}{% endblock %}` 抹掉）→ 现场人员
>    在手机上拍照 / 确认 / 点数只会拿到 401「未登录」→ 现场没法作业。

**① 三单写端点角色门（表驱动）** —— `blueprints/_order_write_gate.py`

- 蓝图级 `before_request`，按「方法 + 路径」查表，命中即要求对应 Action；三单同构 → 一张表覆盖三单。
- 为什么不逐个端点插 `has()`：写端点一百多个，逐个插漏一个就是一个洞（本批已经漏了一轮）。
- 覆盖：建单 / 复制单 / 改单头 / 加删改明细 / 移动明细 / 删单 / 删行级图 / 每日盘点手填 /
  AI 判定（`fuzzy-match`·`re-ocr`·`ai-judge`·`ai-match`·`ai-recognize`）/ 提示词增删 /
  人工核查 / 逐条警告核查 / 摆放图 OpenCV 重检（`detect`）。
- 任务流的**证据照**上传 / 删除也接上了同一套口径（`task_flow.py`：上传 `CAPTURE`、
  删除 `DELETE_IMAGE`）—— 司机要传装车照/签收单，不能按「改单据」口径卡死。
- **当前覆盖数字**（按 Flask url_map 实际枚举，204 个写端点）：
  **114 个有门 / 90 个无门**。剩下的无门端点集中在**基础记录(22) / 通知(12) /
  独立点数(11) / 商品主数据(9) / 盘点单(7) / 语音(5) / 车辆(4) / 缺货(3) /
  提示词管理(2) / 任务硬删(1)** 等模块 → 列入下一批清单，本批未动。
- **现场采集**（`CAPTURE`）单独一类：拍照 / 摆放图 / 打点 / 拷贝纸只**加证据**、不改单据数字
  → 文员·调度·仓管·司机·搬运都放行（别把现场作业卡死），「打码」不行。
- 拷贝纸上传原先挂在 `EDIT_ORDER`（改单据）口径下 → 现场搬运上传会被 403，已改挂 `CAPTURE`。

**② 迁移健壮性** —— `models/_init.py`

- 回填表达式**动态生成**：只引用**实际存在**的表（老库 / 换机恢复时业务表可能还没建）。
- 回填失败 → 兜底「只加列不回填」的 schema-only 重建；再失败 → **中止启动**
  （宁可起不来，也不要带着断掉的证据链运行）。

**③ 人员档案门** —— `MANAGE_STAFF`（调度 / 文员 / 仓管）：人员档案是权限的源头，
低权限账号能建「调度」账号就是提权链。

**④ 移动端身份入口** —— `/m/*` 页面**仍然免登录可看**，但写操作需要身份：

- 未登录时页面顶部给「👤 选我」入口 → `/login?next=<原页>`；
- `/login` 支持 `?next=`（**只允许站内相对路径**，防开放重定向），登录后回到原页面；
- 已登录的人不再显示该条（`current_operator` 有值即隐藏）。

**⑤ API 闸门 fail-closed**（独立复核 F）：`app.py` 里停用复检的 `except: pass`
**注释写着「不直接放行写操作」但代码是 pass → 实际 fail-open**。现在：
身份不可验证（查库异常）→ **写操作直接拒 401**（fail-closed）+ 清不可信 session；
读操作放行（staff 表异常时不该整站瘫）但记错误日志。接了角色门的端点另有
`can()` 兜底（拿不到人也一律 403）。

⚠️ 口径调整记录：人员档案的 `MANAGE_STAFF` 允许**文员**维护名册 —— 文员本就持有
`EXPORT_AUDIT` / `EDIT_ORDER`，放行名册不构成新的提权路径（真正的提权路径是「打码 → 调度」，
已封）。若要收紧到只留调度，改 `models/_permissions.py` 一处即可。

### D. `SECRET_KEY` 缺失 = 启动失败

`app.py` 不再回退到写死在代码里的常量（那在 git 里，任何拿到代码副本的人都能伪造
任意 `operator_id` 的 session cookie）。取不到就 `raise RuntimeError` 拒绝启动。
测试环境由 `tests/conftest.py` 的 `os.environ.setdefault('SECRET_KEY', ...)` 兜底
（CI 没有 `.env`）。

### E. 单工作目录（`D:\worklog-app`）

⚠️ 历史上 `setup_startup.ps1` 指向 `C:\Users\Administrator\worklog-app`（12-13 的
批量拷贝快照，落后 202 个文件、缺 79 个文件，包括整个库存模块），导致**开机自启跑的是旧代码**。
已于 2026-12-14 改指 `D:\worklog-app`；C 盘副本已加 `ARCHIVE-NOTICE.md` 标注只读。
**改代码前先确认路径是 `D:\worklog-app`。**

---

## 匹配判定正确性（2026-12-15 第 2 批正确性收口）

> 起因：2026-12-14 全面体检发现的 3 处高危 —— ①规格只加分不扣分，「品名对、规格错」
> 照样判绿牌（生产库已有 5 条错绿牌）；②DeepSeek 失败**静默**降级到本地兜底，
> 兜底结论仍落绿牌；③摆放图的计数类端点绕过 `is_locked` 且完全不留痕。
> 本节是整改后的**现行口径**。

### A. 绿牌 = 有核对者（判定口径总原则）

| 判定来源 | 结论上限 | 说明 |
|---|---|---|
| DeepSeek 语义比对 | 绿 / 黄 / 红 | 有核对者，AI 语义判定，可出绿牌 |
| 本地 RapidFuzz **降级兜底** | **黄** | AI 配了 key 但本次失败 → 没人核对过 |
| 本地 RapidFuzz（**未配** key） | 绿 / 黄 / 红 | 用户主动不用 AI，本地匹配是唯一判定源 |
| 人工 ✓ 确认 | 前端按绿 ✓ 显示 | `human_verified=1` + yellow/red → `_record_image_script.html` 按绿牌渲染 |

⭐ `ocr_pipeline.classify()` 里 `deepseek_failed=True`（AI 参与但失败）时，
本地兜底结论**最高只到黄牌**，reason 追加 `[AI 比对不可用,已降级本地模糊匹配,未获最终确认]`；
未配 key 的用户不受影响（`deepseek_failed=False`）。

⭐ **2026-12-16 第 0 批：封顶提到模块级，四处同源**。
   上面那条封顶原先**只写在 `classify()` 内部**，而 4 个「手动重跑本地」端点
   （`/fuzzy-match` ×3、`/re-ocr`）直接调 `match_label_to_row()`，**绕过了封顶**
   → 降级黄牌被一键改写成绿牌，且 reason 里的降级留痕被抹掉。
   现在封顶统一在 `blueprints/ocr_pipeline.cap_local_green(status, reason)`，
   `classify()` 与 4 个手动端点共用同一口径（`force_cap=True` 用于「已配 key 但本次调用失败」）。
   手动端点的封顶判定看「DeepSeek **是否配置了** key」—— 配了 key 时本地匹配只是兜底，
   机器判定不得出绿牌；没配 key 的用户行为不变。

⭐ **`deepseek_failed` 必须回传前端**：出货 `/match-status` 与 `/ai-judge`、
入库上传响应都带这个字段 —— 前端 `_record_image_script.html` 的降级提示就靠它
（2026-12-15 之前后端从没返回过，那段提示是死代码）。

⭐ `classify()` 读 DeepSeek 分数的键是 **`match_score`**（引擎契约），不是 `score` ——
旧代码读错键导致 2,224 条 deepseek 比对里 2,149 条 `match_score` 落库为 NULL。

### B. 规格闸门（`blueprints/_helpers.py:match_label_to_row`）

规格存在且未命中（`spec_score < 60`）→ **不得判绿**，reason 追加 `[规格不符,不予判绿]`。

⚠️ **别再用"规格相似度阈值"做更严的判定**（生产库实测过的坑）：
记录规格是**归一代码**（`0.8黑中纯胶`），OCR 是**标签原句**（`规格：0.8黑色中性`）——
语义相等但字面不同。按 `spec_score < 60` 扫全库得 854 条候选，**绝大多数是语义正确的
假阳性**（`0.6中性` vs `0.6mm ... 中性`）。要真正判"规格对不对"得把规格拆成
颜色/手感/克重逐项做语义比对 —— 那是自适应提示词体系的事，不在字符匹配器的能力范围内。

### C. 摆放图：锁的边界 + 留痕（`models/order_placements.py`）

**为什么不是"一刀切加锁"**：生产库实测 **12,420 个计数点里 10,328 个发生在已锁定订单上**
（83%）—— 锁单后的现场点数、录散码、勾卸载是**发货流程的一部分**，
一刀切拦截会直接打断现场作业。所以口径是按动作性质分开：

| 动作 | 锁单后 | 理由 |
|---|---|---|
| 上传 / **删除**摆放图 | **禁止**（403） | 改单据内容；删图 = 删证据（连带清掉计数点）。入库页本来就有这道校验，出货/装柜 2026-12-15 补齐 |
| 点数 / 撤点 / 手动支数 / 散码 / 卸载 | **允许，但必须留痕** | 现场清点与物流动作；能改绿框结论，所以写 `audit_log` |

留痕在**模型层**做（`models/order_placements.py` 的 `_audit()`，三单共用一份实现）：
`placement_manual_count` / `placement_loose_count` / `placement_unload` /
`placement_mark_undo` / `placement_image_delete`。
逐点「加计数点」**不记**（高频，且点在图上肉眼可数；任何能把它改小/改掉的动作都留了痕）。

⚠️ `/re-ocr` 会改写 `match_status`（核查结论），锁单后同样 403 ——
与同页 `/fuzzy-match` 的既有校验对齐（此前只有它有）。

### D. 错绿牌回填（只读工具，默认不改数据）

```
python -X utf8 tools/backfill_local_green_cards.py            # dry-run 出清单
python -X utf8 tools/backfill_local_green_cards.py --apply    # 真改(先备份旧值)
```

只扫 `match_source='local_fuzzy'` 的绿牌（DeepSeek 判的绿牌是语义结论，不该被
字符匹配器复判）。2026-12-15 dry-run 结果：**5 条待降级，正好是已知的 5 条错绿牌**
（image 2785/3156/3832/3887/10448），另外 8 张本地绿牌规格确实匹配、无误伤。

---

## 同构收敛（2026-12-16 第 3 批）

> 起因：全面评价的量化取证 —— 三单（出货/入库/装柜）共 **53 个「路径×方法」同构形状**，
> 其中 33 个三单齐全、合计 **3,752 行**，但 AST 归一化后**逐字相同的只有 0 个**。
> placement 家族一个就是 11 端点 × 3 单 = **33 份副本、约 690 行**：
> 改一条规则要同步改三处 —— 出货/装柜漏掉「锁单不许删摆放图」就是这么来的
> （第 2 批正确性收口才补齐）。本批是**纯结构重构**：零行为变化，行为由快照证明。

### A. 本批只收「真复制」档

AST 归一化后逐路由比对，53 个形状按差异大小分两档：

| 档 | 判定 | 代表 | 本批处理 |
|---|---|---|---|
| 真复制 | 归一化后差异 ≤ 15 行 | placement 家族 11 端点、records/images CRUD 等约 20 个形状 | **本批收敛** |
| 业务已漂移 | 差异 40–190 行 | PATCH orders 187 行 / ai-recognize 159 行 / records/batch 131 行 / ai-judge 103 行 | **单列，不碰** |

业务已漂移的那几个**不在本批** —— 收敛它们会顺手改业务，得单列为「正确性」批次，
由人裁决后再动。

### B. 摆放图家族已收敛（33 个函数 → 1 份实现 + 3 个 Spec）

```
blueprints/_placement_common.py    ← 共享实现：11 个端点 + 2 个共用算法
  ├── detect_cylinder_circles()   ← 原三份 OpenCV HoughCircles 副本
  ├── compute_placement_match()   ← 原三份支数/散码比对副本
  ├── PlacementApiSpec             ← 差异白名单（dataclass，frozen）
  └── register_placement_endpoints(bp, spec)
blueprints/shipping.py             ← 只剩 SHIPPING_PLACEMENT_SPEC
blueprints/inbound.py              ← 只剩 INBOUND_PLACEMENT_SPEC
blueprints/loading.py              ← 只剩 LOADING_PLACEMENT_SPEC
```

- **端点名与路由逐字不变**（`api_v1_<kind>_orders_placement_*`，33/33 齐全）；
  全仓 `url_for` 引用为 0，收敛后不需要改任何调用方。
- 落点范式与 `models/order_placements.py` 的 `PlacementSpec` + `_build_class()` 同构，
  与 `blueprints/_record_page_common.py` 的「只收逐字相同的部分」一致。

### C. 差异白名单（刻意不统一）

共享层**不做任何「顺手统一」**，差异全部显式写进 `PlacementApiSpec`：

| # | 差异点 | 出货 / 装柜 | 入库 |
|---|---|---|---|
| 1 | 错误文案 | 中文（`摆放图不存在`） | 英文（`placement image not found`） |
| 2 | `/mark-scale` 回传 `placement_match` | 回传 | **不回传** |
| 3 | `/loose-count` 计数字段名 | `count` | `loose_count` |
| 4 | `/loose-count` 非法入参 | 400 | 模型层兜底成 0，200 |
| 5 | `/unload` 的 `is_unload` 取值 | 整数 0/1 | 布尔 |
| 6 | base64 粘贴上传 | 支持 | **不支持**（只收 multipart） |

第 1 条尤其不能「顺手统一」—— 前端入库页按这些英文文案提示用户，改了就是改用户可见文案。
第 2 条入库前端只读 `d.scale`，不回传也一直没问题。

### D. 护栏：行为快照（141 个用例）

```
python -m pytest tests/test_order_placement_contract.py tests/test_order_api_contract.py -q
```

`tests/fixtures/order_placement_snapshot.json`（60 个）与
`tests/fixtures/order_api_snapshot.json`（81 个）录的是**收敛前**三单的实际响应
（20 场景 + 27 场景，各 × 3 单，含状态码、错误文案、计数字段名、匹配结论）。
收敛后逐字段比对 —— **不靠人眼，靠数据**。只在**故意**改行为时才重新生成：

```
set UPDATE_SNAPSHOT=1 && python -m pytest tests/test_order_placement_contract.py tests/test_order_api_contract.py -q
```

### B3. 本批完成情况（2026-12-16）

| 项 | 收敛前 | 收敛后 |
|---|---|---|
| 三单蓝图合计行数 | 6,505 | 4,838（−1,667） |
| 新增共享模块 | — | `_placement_common.py` 464 + `_order_api_common.py` 466 = 930 |
| 净行数 | — | **−737** |
| 端点函数体 | 19 形状 × 3 单 = **57 份** | **19 份**共享实现 + 3 个 Spec |
| 行为快照用例 | 0 | **141**（60 + 81） |

未收敛的部分：22 个三单齐全的形状里，本批收了 **19 个**；
剩下 **3 个业务已漂移档**（PATCH orders 187 行 / ai-recognize 159 行 /
records/batch 131 行 / ai-judge 103 行那一组）语义已分叉，
收敛它们会顺手改业务，得单列并由人裁决。

### B2. 订单/明细/行级图家族已收敛（第二轮，8 个形状 × 3 单 = 24 个函数）

    blueprints/_order_api_common.py   ← 共享实现：8 个端点 + as_bool
      ├── OrderApiSpec                 ← 差异白名单（dataclass，frozen）
      ├── as_bool()                    ← 布尔解析（出货/装柜那版「强版」）
      └── register_order_api_endpoints(bp, spec)

收敛的 8 个形状：改明细(PUT) / 删订单 / 删行级图 / 人工核查 / 单条警告核查 /
合并图片区 / OCR-AI 详情 / 拷贝纸标签图 —— 三份合计约 620 行 → 共享约 300 行。

### C2. 第二轮的差异白名单

| # | 差异点 | 出货 | 入库 | 装柜 |
|---|---|---|---|---|
| 1 | 改明细的锁单文案 | 该订单已锁定，无法修改 | 订单已锁定，无法修改 | 订单已锁定，无法修改 |
| 2 | 删订单审计 detail 键名 | customer | supplier | customer |
| 3 | 人工核查的布尔解析 | 强版 `_as_bool` | **弱版**（只做 `bool(val)`） | 强版 `_as_bool` |

### D2. ✅ 五个历史缺陷（收敛时挖出来的，2026-12-16 已全部修掉）

同构收敛把三单并排一读，就看出**三单在同一件事上行为不一致**，
而且不一致的那一方几乎都是错的一方。收敛批次本身不动业务，
但这五条**同一天**（2026-12-16，用户拍板）一并修掉了：

| # | 缺陷 | 修法 |
|---|---|---|
| ① | **装柜「明细下移」一次下移两格** | 删掉重复调用的那一行 `move_down`（`blueprints/loading.py`） |
| ② | **装柜从倒数第二格下移返回 400「无法移动」但记录已被移到末位** | 同 ① —— 根因就是第二次调用 |
| ③ | **装柜明细排序不写审计日志**（出货/入库都写 `move_record`） | 补 `AuditLog.log('move_record', 'loading_order', ...)` |
| ④ | **装柜删明细不清行级图** → 孤儿图（页面不显示、订单又因「仍有图片」删不掉） | 删明细前先 `LoadingOrderImage.delete_by_record(record_id)`；模型层新增该方法（镜像出货版） |
| ⑤ | **入库人工核查：字符串 `'false'` 被当成「确认」**（弱版 `_as_bool` 只做 `bool(val)`） | 删掉入库的弱版 `_as_bool`，统一走共享层强版 `as_bool`（显式识别 `'false'/'0'/'no'/'off'`） |

⭐ **还顺带挖出第 6 个（更严重）**：入库删「摆放图带计数点」的明细 → **500，明细根本删不掉**。
根因：`inbound_placement_marks.image_id REFERENCES inbound_images(id)`，
而 app 连接开了 `PRAGMA foreign_keys = ON`（`models/_db.py`），
`InboundImage.delete_by_record` 没先清计数点 → `IntegrityError`。
出货早就清了 `placement_marks`（`ShippingImage.delete_by_record`），入库/装柜都漏了。
修法：模型层 `delete_by_record` 先删计数点再删图片行（装柜新增同名方法，一并对齐）。
生产库实测：**有 3 条入库明细**处于「摆放图带计数点」状态，删它们必 500。

回归护栏：`tests/test_correctness_batch3.py`（10 条用例，把 5+1 个缺陷全钉住）。

### E. 同构收敛的通用套路（下一批照抄）
1. **先量化取证**：AST 归一化后逐路由比对，按差异大小分档，**只收「真复制」档**；
2. **先录行为快照再动代码**：`tests/fixtures/*.json` + `UPDATE_SNAPSHOT=1` 开关；
3. **差异全部进 Spec 白名单**（frozen dataclass），共享层不做隐式统一；
4. **端点名 / 路由 / 响应字段名一律逐字不变**（改名的成本远高于白名单的成本）；
5. 收敛完跑**全量回归 + 文档守门 + 实机探活**，三样都过才算完成。

---

## 库存业务现行口径（原 §34–§37，阶段 6–9）

> 阶段 6–9 的完整过程（文件清单 / 浏览器实测 / 踩坑 / 回归基线）已逐字下沉到 [`docs/history/库存阶段6-9.md`](docs/history/库存阶段6-9.md)。
> 本节只留**今天仍在约束代码**的口径；下文的 §34–§37 指该文件对应章节。

**写路径唯一**：移动端盘点 / 建单 / 预览 / 提交全走阶段 5 同一套 REST（`/api/v1/stock/counts*`）与同一服务层 `blueprints/stock_counting.py`。「复制一条写路径 = 两套逻辑 = 两套 bug」（§34）。静态扫描断言守着这条。

**免登录 ≠ 无痕**：`/m/*` 免登录，但盘点是改账 → 写操作前必须选操作人，`audit_log.user_id` 自动非空（§34）。

**三动作口径必须分开**（§35）：归零 → 余额变 0 + 写 `adjust` + 强制 `is_tracking=1`；停用 → 余额**不变** + **不写流水** + `1→0`；重新启用 → 校准成实盘数 + 写 `adjust`，**只能走盘点单 / 归零**（直接 `enable=true` 必须带 `actual_quantity`，否则 400）。归零写流水用 `set_quantity(0.0)`，**不用** `add_quantity(−原余额)`（浮点残差）。

**扣减口径**（§37）：出货 / 装柜都在订单**锁定后**手动点「📤 扣减」；两个都扣、**不做单据关联**；历史单不补扣；不做预留（`available = on_hand`）；库存可为负、标红不阻断；未启用商品流水照记但不自动启用；`occurred_at` = 单据 `date`；冲销量 = `-原流水.quantity`（符号无关）。幂等键 `outbound:{record_id}` / `loading:{record_id}`。

**已过账不可解锁**（§37 A6）：`has_live_posting()` → 403，文案「该订单已扣减库存,请先红字冲销后再解锁」必须原样透出到界面，前端不能吞成笼统的「请求失败」。

### 过账后仍可补**订单级图片** / 改**订单头备注**（2026-12-02）

**能力**：单据已过账 / 已扣减库存之后（入库 `inbound` / 出货 `outbound` / 装柜 `loading`
三页同口径），**仍可补订单级照片、改订单头备注**。
此前过账即**整单永久冻结** —— 想补一张图或改一句备注，得先红字冲销；
且冲销后原单正向 `uniq_key` 仍被原流水占用，**无法就地改完重新扣减**
（同明细再过账会被「先查后写」判成已过账而跳过，见 `stock_posting.reverse_order`）——
入账字段要改只能 `/duplicate` 复制成新单重做（12-02 起非入账的订单头备注/订单级图片已放行，见下）。

**判据（前后端同一口径）**：`blueprints/stock_posting.has_live_posting(biz_type, order_pk)`
—— **与 A6 解锁守卫是同一个函数**。它问的是「**还有没被冲销的入账流水**」，
不是「`stock_postings` 里有没有 `status='posted'` 的批次」（重复点过账会留下**空批次**，
拿批次状态当判据会把「一笔都没入账」误判成「已过账」，冲销后仍然解不了锁）。
批量状态接口 `get_stock_status_bulk()` 给每单附带 `has_live_posting`，
模板据此在 group 根节点打 `data-posted="1|0"`。

**放行范围 —— 只有 2 类**：

| 放行           | 端点 / 分支                                                                                            |
| ------------ | -------------------------------------------------------------------------------------------------- |
| 订单头备注 / 单据编号 | `PATCH /api/v1/<biz>-orders/<id>` 的**单字段** `order_note` 分支（`doc_number` 单字段分支同放行）               |
| 订单级图片        | `POST /api/v1/<biz>-orders/<id>/images`（**订单级**，不是行级图）                                          |

**仍冻结（一项都没放）**：改商品明细任何字段（**含明细 `remark`**）/ 行级图 / 免 AI 比对标签图 /
摆放图 / 删图 / `manual-verify`·`fuzzy-match`·`re-ocr`·`ai-judge`·`ocr-detail` 等 verify 类 /
客户 / 供应商 / **日期** / 整单 `ai-match` / 删订单 / 解锁（A6 守卫照旧 **403**）。

⚠️ **日期为什么必须冻**：`occurred_at` 取自**订单头 `date`**（A4 口径）——
改了日期，流水就与单据脱节，对账与盘点基准全乱。

**为什么能放行（这是判据的根据，不是设计偏好）**：

过账写路径只读明细的 `product_name` / `specification` / `quantity` / `unit`
+ 订单头的 `date`（另读订单头的 `is_locked` / `warehouse_id` 作闸门；
订单头本身是 `SELECT *`，但 `order_note` / `doc_number` 在 `stock_posting.py` 里
**一次都没出现过**）；明细 `remark` 虽被 `SELECT` 到，但**从不参与任何计算**；
图片**完全不进过账路径**（过账既不读图片表、也不写图片表）。
→ 所以「补订单图 / 改订单头备注」之后，`stock_ledger` / `product_stock` / `stock_postings`
**一个字节都不变**，流水条数也不变。
回归护栏：`tests/test_stock_posted_edit.py` 的 `_stock_snapshot()` 在**三条放行路径**
（`order_note` / `doc_number` / 订单级图）的用例里**各做一次操作前后快照比对**，
覆盖 `stock_ledger`（行数 + `SUM(quantity)`）/ `stock_postings` / `stock_posting_skips` /
`product_stock`（按 `(product_id, warehouse_id)`）四张表。

**锁定语义的变化：从「整单冻结」细化为「账务冻结」**：

| 状态                | 可做的事              |
| ----------------- | ----------------- |
| 未锁定               | 全放行               |
| 已锁定 + 未过账         | 全冻结               |
| 已锁定 + **已过账**     | **只放行上面那 2 类**    |

⚠️ **三页 PATCH 的「备注 + 客户/供应商（+日期）」复合分支保持 403** ——
后端**不依赖前端自觉**：绕过前端直接 `PATCH` 多字段，改日期 / 客户照样被拦。
前端备注弹框在过账态（`data-posted="1"`）**只发 `{order_note}`**，
并把日期 / 客户输入框置 `disabled`。

**前端**（三页模板同构）：

- group 根节点加 `data-posted="1|0"`（出货 / 入库按 `data-order-id`，装柜按 `data-order-pk`）
- 📝 备注 / 📷 图片 两颗按钮同时挂 `lock-hide posted-allow`
- ⭐ **`.posted-allow` 的 CSS 规则必须排在 `.lock-hide` 之后** —— 两条都带 `!important`
  且特异性相同，靠**书写顺序**决胜；写反了过账单上这两颗按钮会一起消失。
- 🧠 智能添加 / 🤖 AI 匹配 / 🗑️ 删除订单 / 明细行操作列仍只有 `lock-hide` → 过账时不可见。
- ⭐ **过账 / 冲销后必须回写 `data-posted`**（2026-12-07 补）：`data-posted` 是**服务端渲染**的，
  只写一次 → 过账后不刷新页面 📝/📷 一直藏着；冲销后更糟，一直亮着（点下去被后端 403 挡）。
  共享弹框 `_stock_posting_modal.html` 的 `refreshStockBadges()` 现在会
  `dg.setAttribute('data-posted', d.has_live_posting ? '1' : '0')`，
  判据取**单笔** `get_stock_status()` 新增的 `has_live_posting` 字段
  —— ⚠️ **不许拿 `can_reverse` 顶替**（两条语义将来可能分叉）。
  守卫：`tests/stock_posted_refresh_check.js`（抠线上函数体在 jsdom 里跑，
  覆盖「过账→1 / 冲销→0 / 判据不是 can_reverse / `d.success=false` 不动」四态）
  + `tests/test_stock_posted_refresh.py` 包装；
  后端侧 `tests/test_stock_posted_edit.py::test_single_status_exposes_has_live_posting`
  钉住单笔接口三态取值与 `has_live_posting()` / 批量版同值。

**唯一索引随数据自愈**（§37）：重复组数 0 → `init_db()` 建 `uk_product_name_spec`；≥1 → 跳过 + 留日志、不抛异常。历史建档脚本是**审计凭证不是可重放脚本**（`_insert_324_from_image.py` 里那段 `DROP INDEX` 只删不建）。

### 浏览器实测结果（5051 副本实例 · 2026-12-09）★ 23/23 全绿

隔离口径：**worktree 内独立空库 `_bt5051.db`（`init_db()` 重建）+ 5051 端口**
—— 生产库 `worklog.db` 与生产 `upload/` **全程未被读写**；
图片落到 worktree 自己的 `upload/`，不碰生产上传目录。

| # | 实测项                                     | 结果                                                                                |
| - | -------------------------------------- | --------------------------------------------------------------------------------- |
| 1 | 登录（选人即登录）                              | ✅ 跳到首页                                                                       |
| 2 | 出货页 · 已过账单 `data-posted="1"`             | ✅ 实际=1，`data-locked=1`                                                        |
| 3 | 过账态 · 📝备注按钮可见                         | ✅                                                                     |
| 4 | 过账态 · 📷订单图按钮可见                        | ✅                                                                     |
| 5 | 过账态 · 明细行 🖼️ **仍不可见**（冻结）             | ✅ `count=2 visible=False`                                                       |
| 6 | 备注弹框 · 出货日期输入框**置灰**                   | ✅ `disabled=True`                                                                |
| 7 | 备注弹框 · 客户名称输入框**置灰**                   | ✅ `disabled=True`                                                                |
| 8 | 备注保存成功（库里 `order_note` 已更新）              | ✅ 实际值 =「浏览器实测：过账后补的订单备注」                                                |
| 9 | 改备注 · 流水条数不变                             | ✅ 2 → 2                                                                         |
| 10 | 改备注 · 流水 `SUM(quantity)` 不变                | ✅ −300.0 → −300.0                                                               |
| 11 | 改备注 · `product_stock` 不变                    | ✅                                                                            |
| 12 | 改备注 · `stock_postings` 不变                   | ✅                                                                            |
| 13 | 订单级图片上传成功                                | ✅ `shipping_images` 0 → 1                                                      |
| 14 | 补订单图 · 流水不变 / `product_stock` 不变             | ✅                                                                            |
| 15 | 冲销后 · `data-posted` **回落为 `"0"`**            | ✅ 实际=0（`refreshStockBadges()` 回写生效）                                            |
| 16 | 冲销后 · 📝备注按钮隐藏                           | ✅                                                                            |
| 17 | 冲销后 · 📷订单图按钮隐藏                          | ✅                                                                            |
| 18 | 对照 · 入库单（锁定未过账）`data-posted="0"`          | ✅ 实际=0                                                                      |
| 19 | 对照 · 锁定未过账 📝备注按钮**不可见**               | ✅                                                                            |
| 20 | 对照 · 锁定未过账 📷订单图按钮**不可见**               | ✅                                                                            |

> ⚠️ **第 15~17 项是 2026-12-07 那个修复的实测证据**：
> 修复前 `data-posted` 只在服务端渲染时写一次 → 过账后不刷新页面 📝/📷 一直藏着，
> 冲销后一直亮着（点下去被后端 403 挡）。现在冲销后立刻回落为 `"0"`、按钮同步隐藏。

**截图核对**：4 张关键截图已逐张肉眼确认（不只是 DOM 断言）——
① 过账态 📝/📷 可见、🖼️ 不可见；② 备注弹框日期/客户**灰底**、光标落在备注框；
③ 冲销后徽章变「↩ 已冲销」且 📝/📷 已消失；④ 入库页锁定未过账单**没有** 📝/📷。

⚠️ **实测中踩到的 2 个坑（写进代码注释，别改）**：

1. ⚠️ **手搓的 hex PNG 过不了 `validate_image_content()`** —— 我第一次用
   「1x1 透明 PNG 的 hex 串」当测试素材，后端**如实返回 400**
   （Pillow 解码失败 → `broken data stream`）。**这不是后端 bug，是素材不合法** ——
   后端拦住了坏图，行为正确。→ 测试素材**一律用 Pillow 现生成**。
2. ⚠️ **`stock_ledger` 的「流水只追加」守卫触发器会拒绝 `DELETE`** ——
   实测脚本想「清表重来」直接被 DB 挡下（`stock_ledger 只追加,禁止删除`）。
   **这是设计在起作用**（生产账本不可篡改），实测脚本必须尊重 →
   reset 只能「删库文件 → `init_db()` 重建」，不能 DELETE。

**OCR 只预填不过账**（§34）：拍标签 → PaddleOCR 抽候选数字 → 人点一下填入；规格数字不是数量（「A1.5米 200g」里的 1.5 是幅宽、200 是克重）。

## 出货页面功能流程

### 页面结构

- 新建订单表单（日期 + 客户）→ 日期范围筛选 → 订单分组列表
- 每订单：订单头部（日期/客户/锁定）→ 明细表格 → 图片区
- 每明细行：品名/规格/数量/单位/备注/辅助提示/AI 比对列/操作列

### 图片匹配流水线（`blueprints/ocr_pipeline.RecordImageProcessor` 共享层封装）

```
上传图片（订单级 / 行级 / 摆放图）
  → 移动端可选 rotate_deg（90/180/270） Pillow 落盘后再走 OCR
  → PaddleOCR 提取文字 (~2-4s，ocr_preprocess_kind 按品名走 form_nolines/glare/redstamp 三档)
  → 背景色检测 [标签背景: 黑/白]
  → DeepSeek compare_single_record() 优先（出货 / 入库 自动注入自适应提示词；装柜显式 with_supplement=False）
  → 成功 → match_status(green/yellow/red) + match_score + reason + match_source(deepseek)
  → 失败 → fallback 本地 RapidFuzz → match_source(local_fuzzy)
  → 移动端糊图标记: avg_conf < 0.5 时 _append_blur_reason_if_low_conf() 在 reason 末尾追加 "[图像可能模糊，建议重拍]"
  → 写入 shipping_images.match_status + match_score + reason + match_source
  → 写入 ocr_match_event (record_ocr 事件, audit trail)
  → 若 DeepSeek → 额外写入 ai_match 事件(含 prompt_payload + raw_response)
```

**复用与隔离**：三套订单（出货/入库/装柜）共用 `ocr_pipeline.RecordImageProcessor`，显式注入 `image_model`（ShippingImage / LoadingOrderImage / InboundImage）。装柜端点显式传 `with_supplement=False` 保留旧行为（不注入自适应提示词）。`re-ocr` 端点强制 `use_cached=False`，`fuzzy-match` 端点优先用缓存的 `record_ocr` 事件避免重跑 PaddleOCR。

### 徽章系统

- **match_status**: green(✓/⊛) / yellow(⚠/◇) / red(✗/◆)
- **match_source**: local_fuzzy(✓/⚠/✗) vs deepseek(⊛/◇/◆)
- **human_verified** + yellow/red → 👤（绿，#10b981）
- **行级徽章**: 取该 record 所有图片最差一档
- **bg_color**: ⬛ 黑底 / ⬜ 白底（自动检测标签背景色）

### 每图按钮（img-meta 2 行布局，2026-08-19 起 Row 2 新增 re-ocr）

- **Row 1**: match-badge + manual-confirm(✓确认通过)/manual-undo(👤已确认) + bg-color-tag + gen-prompt(💡生成提示词)
- **Row 2**: fuzzy-match(本地 RapidFuzz，优先缓存) + re-ocr(重跑 PaddleOCR，强制 use_cached=False) + ai-judge(DeepSeek) + ocr-detail(详情弹窗)
- **异步反馈**: re-ocr / fuzzy-match / ai-judge 按钮带 `showBtnLoading()` spinner，调用完成后恢复

### OCR 详情弹窗（3 段）

1. **OCR 原文**（PaddleOCR 抽取）— `ocr_match_event.record_ocr`
2. **提示词**（完整 prompt）— `ocr_match_event.ai_match`
3. **推理结果**（原始 JSON + 人工裁决）— `ocr_match_event.ai_match` + `human_verify`

### 自适应提示词系统

- `CategoryPrompt.compose_for_record()` 拼装 layer2(大类) + layer3(规格)  
  |  |  |  
  | --- | --- |
- 保存到 `category_prompts` 表（scope='category'|'spec'）
- 生成弹窗显示已有提示词（第一条默认加载 + 高亮）
- 支持编辑、删除（软删）

### 共享 JS 模板

`_record_image_script.html`（1,185 行，31 个具名 `function` + 5 个箭头函数变量）：

- 通过 `{% set api_prefix %}` 参数化 URL
- 三套订单共用：shipping / loading / inbound
- 关键函数：`initAllMatchColumns`（服务端不渲染 match-col，由 JS 动态补建）/ `applyAllRecordImageOverlays` / `bindEditDeleteButtons` / `bindManualConfirmButtons` / `bindFuzzyMatchButtons` / `bindAiJudgeButtons` / `bindReOcrButtons` / `bindOcrDetailButtons` / `bindGenPromptButtons`
- 出货页底部会显式调用上述 `bindReOcrButtons()`，确保「重 OCR」按钮在刷新后也能响应

### JS 模块（`static/js/` 全部 13 个文件 / 4,752 行）

- `static/js/common.js`（151 行）—— 公共工具（`escHtml` / `confirmDialog` / `showBtnLoading` 等）
- `static/js/product_row_utils.js`（665 行）—— 商品行工具：件数换算、单位/数量校验、辅助单位提示、备注→数量自动填充、mismatch icon、行内编辑、上移/下移、汇总行（支持 `row-after-table` 与 `tbody-tr` 两种布局）。✅ **2026-12-05 三页全部接入**（出货 / 入库 / 装柜），此前只有装柜引入、出货/入库各自内联复制同名函数的「改公共文件不同步两页」技术债已消除。
  - ⚠️ **图标函数仍各页本地保留**：`mismatchIcon` / `invalidQtyIcon` / `applyInvalidQtyClass` 各页口径不同（出货=❌/💡 + ❌，入库=❌/💡 + ⚠️，装柜=⚠️/ℹ️ + ⚠️）——那是各页既有的**可见口径**，不属重构范围，未统一。守门测试 `tests/test_product_row_utils_shared.py` 会锁住这一点。
  - ⚠️ **汇总行布局**：出货 / 入库 = `row-after-table`（表格之后的 `div.summary-row`），装柜 = `tbody-tr`（tbody 内的 `tr.summary-row`）。入库页本地函数名叫 `recalcInboundSummary`（对外名不变）。
  - 行为契约由 `tests/render_product_row_summary.js`（jsdom）+ `tests/test_product_row_utils_shared.py` 锁住。
- `static/js/placement_count.js`（805 行）—— **三页共用**摆放图：上传/展示/点击计数/撤销/卸货/手动支数/散码。2026-12-09 起装柜并入（`loading_placement_count.js` 已删除），详见 §41
- `static/js/no_ai_label.js`（68 行）—— 免 AI 比对标签图上传（**不做 OCR/AI**；2026-10-09 由 `copy_paper.js` 改名而来，出货 + 装柜两页引入）
- `static/js/voice_input.js`（285 行）—— 语音录入弹框逻辑
- `static/js/point-count.js`（313 行） / `point-count-list.js`（79 行）—— 独立点数
- `static/js/mobile_*.js`（5 个 / 1,703 行）—— 移动端 blur(33) / detail(416) / inbound_detail(385) / loading_detail(356) / placement(513)

### 关键 API 模式

- **整单比对**: `/api/v1/shipping-orders/<id>/ai-match`（注入自适应提示词）
- **整单 AI 识别**: `/api/v1/shipping-orders/ai-recognize`（API 层 5 选 1：`moonshot` / `paddleocr` / `deepseek` / `minimax` / `paddleocr_minimax`；前端弹窗只列 4 项，`minimax` 不暴露）
- **行级上传**: `/api/v1/shipping-orders/records/<id>/images`（自动 OCR + 匹配；移动端可传 `rotate_deg`）
- **图片操作**: manual-verify / fuzzy-match / **re-ocr**（2026-08-19 新增）/ ai-judge / ocr-detail / generate-prompt-suggestion
- **YPP 核查**: `/api/v1/shipping-orders/ypp-review/scan`（全表扫描，不受日期过滤；扫描结果点行可携带 `?focus=<record_id>&focus_date=YYYY-MM-DD` 跳转回出货页高亮）
- **异步状态轮询**: `/api/v1/shipping-orders/images/<id>/match-status`（前端轮询后台比对状态）

### 行级功能

- **record-image-btn(🖼️)**: 行级上传图片，`has-image` class
- **match-col**: 行级 AI 比对徽章（取最差）—— **服务端不再渲染**，由 `initAllMatchColumns()` JS 动态补建
- 编辑/删除/移动/批量添加明细行
- 辅助单位提示（支数换算）+ 备注校验
- 加面图标（杂胶 + 加面 → 重点列网状图标）
- **摆放图（点数）**: 11 个端点（placement-images 上传 / detect 自动检测散落点 / mark-scale / loose-count / manual-count / unload 卸货 / marks 点击计数 / marks/last 撤销）；前端 `static/js/placement_count.js` 统一处理；与备注「X支*Yy / X支+Yy」自动比对并出徽章
- **placement 按钮 / ✓点数徽章的显示条件（2026-09-30 起统一按计量单位，不再按商品分类）**：`unit in ('桶','张','令')` 或 `'支' in unit_hint / piece_hint`。`令` 是拷贝纸的计量单位（`piece_hint` 形如「N张/件」不含「支」，只能按单位特判）。三页已对齐：出货 `shipping-records.html`、入库 `inbound-records.html`、装柜 `loading-orders.html`；行上 `data-count-unit` 也直接取 `item.unit`（不再由 `is_copy_paper` 切换）
- **免 AI 比对标签图双按钮**（`static/js/no_ai_label.js`）：出货 / 入库 / 装柜三页都有（PC + 移动端），2026-12-14 入库页补齐最后一页（端点 + 双按钮 + mobile handler + 独立渲染块）

### 数据流 — 创建订单

1. 用户填日期 + 客户 → `POST /api/v1/shipping-orders`
2. 订单 + 明细行插入 `shipping_orders` + `shipping_records`
3. 页面刷新显示订单组
4. 行级上传图片 → OCR 匹配 → badge 更新

### 数据流 — 图片匹配

1. 上传行级图片（移动端可选 `rotate_deg` Pillow 旋转） → PaddleOCR 提取文字
2. DeepSeek 优先 → fallback 本地 RapidFuzz
3. 写入 match_status/score/reason/source
4. 若 `avg_conf < 0.5` → reason 追加 "[图像可能模糊，建议重拍]"（移动端糊图修复）
5. 前端局部刷新徽章 + 行级徽章
6. 黄/红牌 → 人工确认按钮 → 确认后变 👤 绿色
7. 确认后显示 💡 生成提示词 → 可保存自适应提示词
8. 任何时候可点「重 OCR」调 `/re-ocr` 重跑 PaddleOCR（强制 `use_cached=False`），自动跟随一次本地 fuzzy 重比对

### 移动端配套（`/m/*`，2026-08-09 起免登录）

- `/m/shipping-today` 当天分组列表 + 整体图缩略图（按 `source_tag=备货照/装车照/归仓照` 分组显示 HH:MM 时间）
- `/m/shipping-today/order/<oid>` 订单详情：每行「📷 拍照」按钮 + 颜色提示 + 摆放图状态
- `/m/shipping-today/order/<oid>/placement/<record_id>` 移动端点数页：复用 PC 摆放图后端
- 移动端图片上传端点 `rotate_deg` 参数把横屏拍歪的图转正再走 OCR（避免 90° 标签误识）
- 入库 / 装柜的 `/m/*` 入口在 `inbound.py` / `loading.py` 内部

## 模板设计约定

- 所有模板继承 `base.html`
- 顶栏登录后显示 `current_operator`（头像+姓名首字+下拉：切换登录/退出）；未登录不显示
- 导航分组（6 个下拉 + 7 个单链）：
  - **运营信息**（下拉）— 公司通知、通知彩色版、业务流程、仓库布局、**OCR 事件审计**（📊）
  - **当前缺货** — 单页
  - **商品管理**（下拉）— 商品单位、商品类型、产品管理、件数换算、**分类提示词**（📚）
  - **📦 库存** — 单页（阶段 2~4；页内有「📋 去盘点」入口）
  - **📋 盘点** — 单页（阶段 5；`/stock-count`，盘点单列表 + 详情）
  - **码数报价** — 单页
  - **操作要点**（下拉）— 开单要点、换单要点、点数要点、**独立点数**（📷 工具型会话）
  - **快速录入**（下拉）— 工作经验、错误经验、待办事项、车辆维护记录、消防检查记录、水电巡查记录
  - **任务流**（下拉）— 任务列表、新建任务、打码抢单池、人员档案、车辆档案
  - **订单操作** — 装柜订单 / 出货记录 / 入库记录 / 综合查找（4 个单链）
  - **⚖️ YPP 核查**（下拉）— 出货 / 入库 / 装柜三页 YPP 规则冲突核查
- 样式为**手写语义 CSS**（本项目无 Tailwind，详见本文「技术栈」段 2026-11-26 更正）；共享样式 `static/css/app.css`（2026-12-07 实测 929 行）
- 移动端样式独立在 `static/css/mobile.css`（2026-12-07 实测 438 行）
- 共享 JS 工具函数在 `static/js/common.js`
- 每个模板底部用 `<script>` 内联实现交互 + `<script src="...">` 引入专项 JS
- 共享 include 关系（2026-10-28 实测 grep）：
  | 组件                                                                          | 出货 | 入库 | 装柜               |
  | --------------------------------------------------------------------------- | -- | -- | ---------------- |
  | `_record_image_script.html`                                                 | ✅  | ✅  | ✅                |
  | `_placement_count_modal.html`                                               | ✅  | ✅  | ✅                |
  | `_voice_input_modal.html`                                                   | ✅  | —  | —                |
  | `static/js/placement_count.js`                                              | ✅  | ✅  | ✅（2026-12-09 统一）   |
  | `static/js/no_ai_label.js`                                                  | ✅  | —  | ✅                |
  | `static/js/product_row_utils.js`                                            | ✅  | ✅  | ✅                |
  | ✅ 2026-12-05 三页全部接入共享商品行工具（此前出货/入库内联复制同名函数）。**图标函数仍各页本地保留**（各页可见口径不同，未统一）。 |    |    |                  |
- 移动端页面在 `templates/mobile/` 子目录，由 `mobile_shipping.py` / `inbound.py` / `loading.py` 服务

## Windows 环境注意事项

1. **CRLF 换行符**: 代码库使用 Windows CRLF 换行符。注意 SQL 查询中的多行字符串替换。
2. **PowerShell 解析**: 避免在 PowerShell 中使用带有特殊字符（`&`、`)`）的内联 Python。始终先将 Python 脚本写入文件，再执行。
3. **文件路径**: 数据库 `file_path` 列存的是**绝对 Windows 路径**（如 `D:\WORKLOG-APP\upload\2026-05\file.jpg`），不是相对路径。渲染层通过 `get_relative_path()` 转换为 URL 风格供模板使用；但删除/读文件等文件系统操作直接用原值，因此换盘符必须跑迁移脚本（见"踩坑点 9"）。
4. **PowerShell 字符串**: 在 PowerShell 中执行内联 Python 时避免使用双引号字符串包裹含双引号的 SQL/JSON，会被解释器吃掉。优先用脚本文件。
5. **Python 编码**: 在 PowerShell 中执行 Python 脚本时需指定 UTF-8 编码：`python -X utf8 script.py` 或 `$env:PYTHONUTF8=1`。CMD 下执行默认为 GBK，含中文的 Python 脚本会报 `UnicodeDecodeError: 'gbk' codec can't decode ...`。
6. **torch DLL 路径**：`ocr_engine.py` 模块顶层已做 `os.add_dll_directory()` 处理 PaddleOCR → torch → shm.dll 的 Windows DLL 搜索路径问题。

## 添加新功能

### 添加订单类功能（类似出货/入库/装柜）

1. 在 `models/_init.py` 的 `init_db()` 中添加建表语句
2. 在 `models/` 下对应业务子模块中创建模型类(静态方法)：`create` / `get_all` / `get_by_id` / `update` / `delete`,并在 `models/__init__.py` re-export
3. **在 `blueprints/` 下新建蓝图**（参照 `shipping.py` / `inbound.py` / `loading.py`）：
   - 命名建议：`blueprints/{feature}.py`
   - 在蓝图文件里注册所有路由：`bp = Blueprint('feature', __name__)`
   - **HTML 接口**: `GET /feature-name`（列表） · `POST /feature-name/add`（创建） · `POST /feature-name/add-item`（添加明细） · `POST /feature-name/delete/<id>` · `POST /feature-name/lock/<id>` · `POST /feature-name/upload-image/<id>`
   - **REST API**: `POST /api/v1/...` · `PATCH/DELETE /api/v1/.../<id>` · `POST /api/v1/.../<id>/records` · `POST /api/v1/.../<id>/images`
4. 在 `app.py` 的 `create_app()` 里 `from blueprints.{feature} import bp as feature_bp` + `app.register_blueprint(feature_bp)`
5. 创建继承 `base.html` 的模板
6. 在 `templates/base.html` 导航栏添加链接

### 添加管理类功能（类似人员/车辆/件数换算）

参考 `/staff` / `/vehicles` / `/piece-conversions` 的实现：

- 模板用手写语义 CSS 的表单（无 Tailwind，可复用现有 `.form-*` / `btn` 类）
- 提交用 POST + flash + redirect（传统风格）
- 软删 + 启用切换
- 在 `models/` 下新建模型，在 `blueprints/` 下新建蓝图

## 重要文件参考

### 应用入口

- `app.py` — **343 行**（2026-12-14 实测；`create_app()` 工厂 + 缓存控制 + **登录闸门（三层，含 `/api/v1/` 全方法鉴权）** + 26 个 Blueprint 实例注册 + 操作员上下文 + 日志初始化 + log context 清理 + **启动安全开关** `FLASK_DEBUG` / `WORKLOG_HOST` / `WORKLOG_PORT` / `WORKLOG_INTERACTIVE_DEBUGGER`）

### 蓝图（22 个蓝图 .py 文件 → 26 个 Blueprint 实例，按行数排序；⚠️ 行数 2026-11-26 已重刷，路由数仍是 2026-11-20 快照）

| 文件                                      | 行数    | 关键内容                                                                                                                                                                                                                              |
| --------------------------------------- | ----- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `blueprints/ocr_engine.py`              | 3,686 | 五引擎（Moonshot/PaddleOCR/DeepSeek/MiniMax/PaddleOCR+MiniMax）+ 后处理安全网 + COMPARE_PROMPT + \_wrinkle_ocr + KIND_FORM_NOLINES/KIND_GLARE/KIND_REDSTAMP 三档预处理 + `_to_grayscale`                                                          |
| `blueprints/shipping.py`                | 2,250 | 出货 REST + AI 识别 + OCR 匹配 + 行级图片 + 加面 + 自适应提示词 + placement + copy-paper + `_is_no_ai_match_item` + `/re-ocr` + `/shipping-ypp-review` + YPP scan + 日终盘点 daily-check                                                                |
| `blueprints/inbound.py`                 | 1,774 | 入库 REST + 行级图片 + placement（11 端点）+ 移动端 /m/* + 日本纸件数换算 + align 复制至出货 + ⭐A6 解锁守卫                                                                                                                                                    |
| `blueprints/loading.py`                 | 1,551 | 装柜 REST + 行级图片 + placement + copy-paper（复用 shipping `_is_no_ai_match_item` 硬拦截）+ img_cols + 移动端 /m/*                                                                                                                              |
| `blueprints/_helpers.py`                | 1,269 | 共享：图片上传校验、YPP 匹配、支数换算、备注校验、导入即校验（annotate_import_validation / summarize_import_validation）、compute_placement_expected_zhi、compute_daily_check_status、apply_user_rotation                                                          |
| `blueprints/task_flow.py`               | 516   | 任务流 REST + 状态机 + 证据闸门 + 建单/推进/退单/退货                                                                                                                                                                                               |
| `blueprints/stock_posting.py`           | 1,036 | ⭐**过账服务层**（阶段 3 入库 → 阶段 9 参数化）：`PostingSpec` + `SPECS` 白名单 + `post_order` / `reverse_order` / `get_stock_status` / `has_live_posting`；**入库/出货/装柜共用一条写路径**（`sign` 唯一差异点）；A2 单事务 BEGIN IMMEDIATE + A1/A4 写入契约 + 三道幂等防线 ★ 2026-11-22 |
| `blueprints/stock_count.py`             | 622   | ⭐**盘点蓝图**（阶段 5，bp + bp_api 两个 Blueprint）：页面 `/stock-count` + `/stock-count/<id>` + 11 个 REST 端点（建单/详情/改/删/录数/删行/粘贴/导出/预览/提交）；录数端点加可选 `client_counted_at` → 并发冲突提示 ★ 2026-11-18 新增 / 2026-11-19 扩展                                 |
| `blueprints/stock_count_mobile.py`      | 348   | ⭐**移动端盘点蓝图**（阶段 6）：页面 `/m/stock-count` + `/m/stock-count/<id>` + `/identity` + `/ocr-prefill`；**不含任何写路径**（写操作复用阶段 5 同一套 API）★ 2026-11-19 新增                                                                                       |
| `blueprints/stock_counting.py`          | 440   | ⭐**盘点服务层**（阶段 5）：`resolve_scope` / `create_count` / `bulk_input` / `export_csv` / `preview_submit` / `submit_count`；⭐A5 差额 = 实盘 − 基准余额 − 期间变动 ★ 2026-11-18 新增                                                                     |
| `blueprints/stock_zero.py`              | 270   | ⭐**归零蓝图**（阶段 7，bp + bp_api 两个 Blueprint）：页面 `/stock-zero` + 3 个 REST 端点（批量归零 / 停用启用 / 单内全表归零）；**业务全在服务层** ★ 2026-11-20 新增                                                                                                         |
| `blueprints/stock_zeroing.py`           | 372   | ⭐**归零 + 启停服务层**（阶段 7）：`zero_products` / `set_tracking` / `zero_all_in_count` / `parse_ids`；自管 `BEGIN IMMEDIATE` 单一事务，幂等键 `adjust:zero:{batch}:{pid}` ★ 2026-11-20 新增                                                              |
| `blueprints/stock.py`                   | 701   | 库存查询页 + 只读 API + ⭐入库过账/冲销/状态 3 个写端点（阶段 2+3）+ ⭐停用/启用端点（阶段 7）+ ⭐**出货/装柜扣减 + 冲销 + 状态 6 个写端点**（阶段 9）+ `_parse_stock_query` 覆盖参数 ★                                                                                                     |
| `blueprints/ocr_pipeline.py`            | 389   | 行级图 OCR pipeline 共享层：RecordImageProcessor（三套订单共用）+ 糊图标记 + 模块级 \_OCR_LOCK/\_ASYNC_JOBS ★                                                                                                                                           |
| `blueprints/point_count.py`             | 353   | 独立点数（bp + bp_api 两个 Blueprint）★                                                                                                                                                                                                   |
| `blueprints/inventory_engine.py`        | 259   | 库存折算/SKU 匹配引擎（纯函数，无 Flask/无 DB）：`resolve_product` L0~L5 级联 + `convert_to_base_unit` 三级优先级折算 + 重复键作废 ★ 2026-11-16 新增                                                                                                               |
| `blueprints/basic_records.py`           | 298   | 基础记录 + 车辆维护记录改字段/图片上传删除 + 消防检查图片上传删除（2026-11-08 新增）★                                                                                                                                                                              |
| `blueprints/products.py`                | 293   | 商品管理                                                                                                                                                                                                                              |
| `blueprints/ocr_log.py`                 | 242   | 业务日志上下文 set_log_context / clear_log_context（订单/记录/操作员）                                                                                                                                                                            |
| `blueprints/mobile_shipping.py`         | 231   | 移动端 /m/* 出货（today/order/placement）+ copy-paper 富化 ★                                                                                                                                                                               |
| `blueprints/notice.py`                  | 220   | 通知 CRUD                                                                                                                                                                                                                           |
| `blueprints/voice.py`                   | 217   | 语音录入端点（实现已拆到 voice\_*.py 四个辅助模块）★                                                                                                                                                                                                 |
| `blueprints/staff.py`                   | 177   | 人员档案 CRUD                                                                                                                                                                                                                         |
| `blueprints/voice_llm.py`               | 176   | 语音辅助：LLM 纠错/补全 ★                                                                                                                                                                                                                  |
| `blueprints/voice_pipeline.py`          | 150   | 语音辅助：三档降级编排 ★                                                                                                                                                                                                                     |
| `blueprints/vehicles.py`                | 140   | 车辆档案                                                                                                                                                                                                                              |
| `blueprints/voice_fuzzy.py`             | 135   | 语音辅助：本地 RapidFuzz 兜底 ★                                                                                                                                                                                                            |
| `blueprints/audit.py`                   | 132   | OCR 事件审计：聚合/钻取/CSV 导出 ★                                                                                                                                                                                                           |
| `blueprints/basic_records.py`           | 298   | 基础记录 + 车辆维护记录改字段/图片上传删除 + 消防检查图片上传删除（2026-11-08 新增）★                                                                                                                                                                              |
| `blueprints/category_prompts_manage.py` | 117   | 分类提示词管理页 + REST ★                                                                                                                                                                                                                 |
| `blueprints/voice_baidu.py`             | 90    | 语音辅助：百度语音 API ★                                                                                                                                                                                                                   |
| `blueprints/info_pages.py`              | 87    | 信息展示页                                                                                                                                                                                                                             |
| `blueprints/search.py`                  | 82    | 综合查找                                                                                                                                                                                                                              |
| `blueprints/auth.py`                    | 67    | 登录/登出                                                                                                                                                                                                                             |
| `blueprints/upload.py`                  | 17    | 静态文件服务                                                                                                                                                                                                                            |
| `blueprints/__init__.py`                | 1     | 包标记                                                                                                                                                                                                                               |

### 数据库层（**22 个模块**，2026-11-26 实测 —— 新增 `models/qty.py` 定点整数换算层 + `order_placements.py` / `_files.py`）

| 文件                           | 行数    | 模型数 | 关键类                                                                                                                                                                                                                                                   |
| ---------------------------- | ----- | --- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `models/orders.py`           | 2,733 | 14  | ShippingOrder / ShippingRecord / InboundOrder / InboundRecord / InboundImage / ShippingImage / PlacementImage / LoadingPlacementImage / InboundPlacementImage / OcrMatchEvent / LoadingOrder / LoadingOrderRecord / LoadingOrderImage / UnifiedSearch |
| `models/_init.py`            | 1,067 | —   | 38 张业务表 DDL（41 段 `CREATE TABLE` 含已废弃留档）+ 48 段 try/except ALTER 增量迁移                                                                                                                                                                                   |
| `models/category_prompt.py`  | 647   | 1   | CategoryPrompt + compose_for_record + classify_record：自适应提示词★                                                                                                                                                                                         |
| `models/tasks_flow.py`       | 492   | 11  | Staff/StaffDB/Task/TaskItem/TaskImage/TaskEvent 等                                                                                                                                                                                                     |
| `models/point_count.py`      | 416   | 2   | PointCountSession / PointCountImage / PointCountMark + `_safe_remove_file` 白名单删除★                                                                                                                                                                     |
| `models/products.py`         | 421   | 3   | ProductUnit / ProductCategory / Product                                                                                                                                                                                                               |
| `models/audit_query.py`      | 273   | 1   | OcrEventAudit：OCR 事件只读查询（prompt_stats/record_pairs/export_rows）★                                                                                                                                                                                      |
| `models/notice.py`           | 144   | 2   | Notice / NoticeImage                                                                                                                                                                                                                                  |
| `models/voice_mapping.py`    | 139   | 1   | VoicePhraseMapping 语音短语自学习★                                                                                                                                                                                                                           |
| `models/daily_check.py`      | 95    | 1   | DailyOrderCheck 日终盘点（手填当日单据总量）★                                                                                                                                                                                                                       |
| `models/basic.py`            | 277   | 5   | WorkLog / ErrorLog / TodoItem / VehicleMaintenance（+update）/ VehicleMaintenanceImage（车辆维护图片）★                                                                                                                                                         |
| `models/piece_conversion.py` | 101   | 1   | PieceConversion                                                                                                                                                                                                                                       |
| `models/_permissions.py`     | 100   | —   | Action 枚举 + can() 函数                                                                                                                                                                                                                                  |
| `models/audit.py`            | 58    | 1   | AuditLog                                                                                                                                                                                                                                              |
| `models/__init__.py`         | 44    | —   | re-export                                                                                                                                                                                                                                             |
| `models/inventory.py`        | 1,350 | 7   | Warehouse / ProductStock / StockLedger / StockPosting / StockPostingSkip / StockCount / StockCountItem（⭐A5 `split_by_as_of()`；2026-11-20 `list_stock_view`/`count_stock_view` 加可选 product_ids 过滤）★                                                    |
| `models/stock.py`            | 40    | 1   | StockOutItem                                                                                                                                                                                                                                          |
| `models/fire_check.py`       | 197   | 2   | FireCheck 消防检查记录（状态按遗留事项自动推导）+ FireCheckImage 记录图片 ★                                                                                                                                                                                                  |
| `models/_db.py`              | 22    | —   | get_db() + DB_PATH                                                                                                                                                                                                                                    |

### 模板（**60 个文件 = 50 主目录 + 10 mobile/**，共 **26,470 行**，按行数排序，2026-11-26 实测）

| 文件                             | 行数    | 说明                                                                                                     |
| ------------------------------ | ----- | ------------------------------------------------------------------------------------------------------ |
| `shipping-records.html`        | 2,696 | 出货记录（行级图片 + 摆放图清点弹框 + YPP focus 跳转 + 标签图双按钮 + 日终盘点 + `is_no_ai_match` 守卫 + ⭐**📤 扣减 / ↩ 冲销 徽章区** 阶段 9） |
| `inbound-records.html`         | 2,456 | 入库记录（行级图片 + **摆放图清点弹框** + 移动端入口）                                                                       |
| `loading-orders.html`          | 1,898 | 装柜订单（行级图片 + 摆放图清点弹框 + 移动端入口 + **免 AI 比对标签图按钮** + ⭐**📤 扣减 / ↩ 冲销 徽章区** 阶段 9）                           |
| `_smart_add_modal.html`        | 1,741 | 共享智能添加弹框（AI 图片识别，默认引擎 `paddleocr_minimax` + 文本批量）                                                      |
| `_record_image_script.html`    | 1,185 | 共享行级图片 JS（三订单 include 复用，31 具名 function + 5 箭头函数）★                                                     |
| `manage-category-prompts.html` | 817   | 分类提示词管理页                                                                                               |
| `count-tips.html`              | 741   | 点数要点                                                                                                   |
| `huandan-guide.html`           | 642   | 换单要点                                                                                                   |
| `billing-tips.html`            | 569   | 开单要点                                                                                                   |
| `_stock_posting_modal.html`    | 665   | 共享过账弹框 + 冲销二次确认（**入库 / 出货 / 装柜三页共用**，阶段 9 参数化为 `window.STOCK_BIZ`）★ 2026-11-22                         |
| `stock-zero.html`              | 506   | ⭐**归零页**（阶段 7）：勾选 / 全选 / 分类树 / 原因必填 / 受影响 SKU 锁定列表 / 页内粘性二次确认 ★ 2026-11-20                             |
| `stock.html`                   | 497   | 库存查询页（分类树 + 导出 + 勾选列 + 「📋 加入盘点单」/「⭕ 归零所选」+ 行级停用）★ 2026-11-20                                          |
| `stock-count-session.html`     | 575   | ⭐盘点详情（明细 + 失焦即存 + 批量粘贴 + **A5 提交确认弹框** + 「⭕ 一键归零」）★ 2026-11-18 阶段 5 / 2026-11-20 阶段 7                  |
| `stock-count-detail.html`      | 411   | ⭐**移动端盘点详情**（按分类分组 + 搜索 + 大按钮录数 + 拍照预填 + A5 提交确认）★ 2026-11-19 阶段 6                                     |
| `priceboard.html`              | 523   | 码数报价                                                                                                   |
| `products.html`                | 1,088 | 产品管理（9 列；库存列走 API `stock` + 未启用置灰）                                                                     |
| `notice-color.html`            | 477   | 通知彩色版                                                                                                  |
| `product-categories.html`      | 449   | 商品类型                                                                                                   |
| `base.html`                    | 454   | 公共布局 + 导航（6 下拉 + 6 单链 + 顶栏头像 + 「📦 库存 ▾」子菜单）                                                           |
| `stock-count.html`             | 385   | ⭐盘点单列表 + 新建弹框（4 种范围）★ 2026-11-18 阶段 5                                                                  |
| `_image_upload_modal.html`     | 432   | 共享图片上传弹框（旋转 90° 落盘）                                                                                    |
| `notice.html`                  | 428   | 通知管理                                                                                                   |
| `tasks-new.html`               | 346   | 新建任务（OCR）                                                                                              |
| `staff.html`                   | 309   | 人员档案                                                                                                   |
| `task-detail.html`             | 301   | 任务详情                                                                                                   |
| `vehicles.html`                | 255   | 车辆档案                                                                                                   |
| `unified-search.html`          | 324   | 综合查找                                                                                                   |
| `audit-ocr-events.html`        | 233   | OCR 事件审计页                                                                                              |
| `product-units.html`           | 273   | 商品单位                                                                                                   |
| `stockout.html`                | 220   | 当前缺货                                                                                                   |
| `tasks.html`                   | 220   | 任务列表                                                                                                   |
| `vehicle-maintenance.html`     | 639   | 车辆维护（✏️ 改记录 + 记录下方挂多张图片 + 添加图片弹框可粘贴，2026-11-02 新增）★                                                    |
| `_ypp_review_include.html`     | 166   | 共享 YPP 核查逻辑 + 样式（三页共用）★                                                                                |
| `point-count.html`             | 157   | 独立点数会话列表 ★                                                                                             |
| `_voice_input_modal.html`      | 129   | 共享语音录入弹框（仅出货页引入）                                                                                       |
| `piece-conversions.html`       | 125   | 件数换算                                                                                                   |
| `point-count-session.html`     | 124   | 独立点数会话详情 ★                                                                                             |
| `index.html`                   | 118   | 首页                                                                                                     |
| `_placement_count_modal.html`  | 102   | 共享摆放图清点弹框（三订单共用）★                                                                                      |
| `coding-pool.html`             | 101   | 打码抢单池                                                                                                  |
| `errorlog.html`                | 72    | 错误经验                                                                                                   |
| `workflow.html`                | 71    | 业务流程                                                                                                   |
| `login.html`                   | 70    | 登录选身份                                                                                                  |
| `todolist.html`                | 50    | 待办事项                                                                                                   |
| `experience.html`              | 48    | 工作经验                                                                                                   |
| `warehouse.html`               | 46    | 仓库布局                                                                                                   |
| `shipping_ypp_review.html`     | 17    | 出货 YPP 核查页（壳，逻辑全在 include）★                                                                            |
| `inbound_ypp_review.html`      | 16    | 入库 YPP 核查页（壳）★                                                                                         |
| `loading_ypp_review.html`      | 16    | 装柜 YPP 核查页（壳）★                                                                                         |

- `templates/mobile/`（10 个文件，1,501 行）：`stock-count-detail.html`(411) / `shipping-order.html`(228) / `stock-count.html`(212) / `loading-order.html`(167) / `index.html`(136) / `inbound-order.html`(129) / `placement-count.html`(88) / `shipping-today.html`(43) / `inbound-today.html`(43) / `loading-today.html`(43)


## 待办 / 待清理

- [x] ~~统一 `product` / `product_category` 命名~~ — 已完成
- [x] ~~图片上传后局部刷新~~ — 已完成
- [x] ~~`app.py` 按业务拆分蓝图（19 蓝图注册）~~ — 已完成
- [x] ~~单位归一化 `码 → y`~~ — 已完成
- [x] ~~辅助单位提示升级~~ — 已完成
- [x] ~~备注汇总行拆分~~ — 已完成
- [x] ~~商品分类树按 category_code 排序~~ — 已完成
- [x] ~~任务流 M1~~ — 基本完工（2026-07-22），17 task 完成 16，仅抢单池占位
- [x] ~~行级图片 OCR pipeline 共享层（`ocr_pipeline.RecordImageProcessor`，出货/入库/装柜共用）~~ — 已完成（2026-08-19）
- [x] ~~移动端当天出货 / 入库 / 装柜（`/m/*`，免登录）~~ — 已完成（2026-08-09）
- [x] ~~语音录入（百度语音 + LLM + 本地 fuzzy 三档）~~ — 已完成（2026-08-06）
- [x] ~~摆放图点数（手动支数 / 散码 / 卸货）~~ — 已完成（2026-08-15）
- [x] ~~独立点数工具（会话 + 拍照 + 标记 + 导出 CSV）~~ — 已完成（2026-08-17）
- [x] ~~出货 YPP 规则冲突核查页（`/shipping-ypp-review`）~~ — 已完成（2026-08-22）
- [x] ~~OCR 糊图标记（`avg_conf < 0.5` → reason 追加"建议重拍"）~~ — 已完成（2026-08-10）
- [x] ~~CLAUDE.md / 开发说明README.MD 数据对账（订单 758/199/22、audit 7023、ocr 1083、placement 2104、staff 7、product_units 77）~~ — 已完成（2026-08-23）
- [x] ~~placement 期望值兜底（`unit='支'` + 备注无支数 → 用 quantity 核对）~~ — 已完成（2026-09-03，`_helpers.compute_placement_expected_zhi`）
- [x] ~~拷贝纸/日本纸 行级双按钮 + 标签图落 `shipping_images(source='copy_paper_label')`~~ — 已完成（2026-09-09，`copy_paper_images` 专表废弃）
- [x] ~~placement 三页对齐（入库补 12 端点 + 清点弹框移植；三页统一带 `/unload`）~~ — 已完成（2026-09-09）
- [x] ~~CLAUDE.md 全量对账（路由 240/238、表 38、行数、文件行数）~~ — 已完成（2026-09-11）
- [x] ~~CLAUDE.md 二次全量对账（路由 243/244、蓝图 19、表 36 业务 / 43 索引、模板 51、JS 4,721 行、行数全表、DB 行数）~~ — 已完成（2026-09-29）
- [x] ~~CLAUDE.md 三次全量对账（路由 246/244、JS 4,720、tests 110、tools 25、ocr_engine 3,991、新增五引擎与 `_is_no_ai_match_item` 章节）~~ — 已完成（2026-10-08）
- [x] ~~CLAUDE.md 四次全量对账（路由 249/247、模板 20,647、JS 4,752、tests 115、tools 35、sql 15、upload 10,941、
      订单 1,144/331/25、标记 5,971、`no_ai_label.js` 改名、装柜标签图入口已落地）~~ — 已完成（2026-10-28）
- [x] ~~**消防检查记录（新功能，2026-11-06）**~~ — 已完成：导航「⌨️ 快速录入」下新增「🚨 消防检查记录」（`/fire-checks`）；
      新表 `fire_checks`（39 张业务表）+ `models/fire_check.py`；要素 = 日期 / 部位 / 检查事项 / 遗留事项 / 状态 / 备注；
      **状态由「遗留事项是否为空」自动推导**（有遗留=open 待整改，无遗留=closed 已闭环），修改时可手选覆盖，
      从根上避免「填了遗留事项却标成已闭环」的自相矛盾记录。回归测试 `tests/test_fire_check.py`（9 用例全绿）
- [x] ~~**消防检查记录挂图片（2026-11-08）**~~ — 已完成：`/fire-checks` 每条记录下方加「图片子行」（缩略图网格 + 添加图片磁贴 + 删除按钮）；
      点缩略图走全局 `showImgPreview` 放大（带旋转），点 `×` 删图；新表 `fire_check_images`（40 张业务表）+ `models/fire_check.py` 的 `FireCheckImage`；
      端点 `POST /api/v1/fire-checks/<id>/images` / `DELETE /api/v1/fire-checks/images/<image_id>`；删记录级联删图。
      回归测试 `tests/test_fire_check_images.py`（12 用例全绿）+ 浏览器实测（上传 → 放大 → 删图 → 级联清理，零残留）
- [x] ~~**腊光纸（0108）行没有行级图片入口**~~ — 已完成（2026-10-08）：`_is_copy_paper_item` 并入 `_is_no_ai_match_item`（0105-0108 单一谓词），PC 标签 🖼️ 按钮按 `is_no_ai_match` 渲染、移动端隐藏拍照识别改出「📷 标签」+ 徽章「标签图」
- [x] ~~**`_is_no_ai_match_item` 与 `_is_copy_paper_item` 重复查库**~~ — 已完成（2026-10-08）：两个谓词合并为 `_is_no_ai_match_item` 单一入口（0105-0108），`_is_copy_paper_item` 已彻底移除（代码/文档 0 引用），`classify_record` 调用次数从每行 2 次降到 1 次
- [x] ~~**明细导入接口不返回 mismatch 标志（概述 §f 的"导入即校验"闭环）**~~ — 已完成（2026-10-09）：`_helpers.annotate_import_validation()` + `summarize_import_validation()` 新增，三页 `records/batch` 端点在插入后调用并回传 `mismatch`/`piece_mismatch`/`qty_invalid`/`unit_hint`/`piece_hint`/`mismatch_detail` + 顶层 `validation`；前端三页 build 函数改走 `readImportFlags()`（**服务端优先**）+ `notifyImportValidation()` 弹汇总。**拍板不落库**（mismatch 由备注+数量完全决定，刷新现算）。验证：`tools/verify_import_validation.py`（14 用例 + 零漂移）+ `_http.py`（三页端到端全绿，临时数据零残留）+ `_js.js`（前端 29/29）
- [x] ~~**upload 目录纳入每日备份**~~ — 已于 2026-12-06 整体下线，改为上传时实时双写 `E:\BAK\upload`（15 个入口全覆盖，见备份约定节）。原 `tools/backup_upload_dir.py` + `E:\BAK_upload` + `FengYuan_Upload_Daily_Backup` 均已删除/注销，不要再引用
- [x] ~~**`E:\BAK_upload` 快照链问题（增量不完整 / `--verify` 误报 / `prune` 硬删）**~~ — 2026-12-06 全天线整体下线，问题随之消失：`tools/backup_upload_dir.py` 与测试删除、6 份历史快照移入回收站（删除前 3 份大目录经核实 100% 被实时副本覆盖）、`FengYuan_Upload_Daily_Backup` 注销。改用 `backup_to_ebak()` 实时双写到 `E:\BAK\upload`，无快照链、无 `--verify` 误报、无 `prune`。凭证：`D:\BAK\ebak_upload_*_20261206*.json`
- [x] ~~**`D:\worklog-app` 根目录散落 3 个库文件**~~ — 2026-12-07 对账：`os.path.exists` 实测 3 个文件（`worklog.db.bak_20260926_112321` / `worklog.db.bak_20260926_141116` / `worklog_20261028_2330.db`）**均已不在根目录**，判定已移走，红灯关闭
- [x] ~~⚠️ **生产库 `product` 表的悬空外键 —— 「产品管理」新增商品当前是坏的**~~ — **2026-12-07 对账：已修，红灯关闭**。实测证据（只读，未动生产库）：① 当前 `product` DDL 只剩 `FOREIGN KEY (category_id) REFERENCES product_categories(id)`，**指向已 DROP 的 `product_weight_categories` 的 FK 子句已不在**；`weight_category_id INTEGER` 列保留但无 FK（符合旧修复脚本「只摘 FK、列保留」的产物形态）。② 用 `sqlite3.backup()` 把生产库载入 `:memory:`、`PRAGMA foreign_keys=ON` 下 `INSERT INTO product (product_code, product_name, category_id) VALUES (...)` **成功**（旧状态下必报 `no such table: main.product_weight_categories`）。③ 表仍有 50 张 / `integrity_check=ok`。**修复时点与操作记录未在日志中找到**（历史 memory 最后一次提及是 2026-11-14「未完成」）—— 谁在何时落库不明，但当前库状态已是修好的，不要再按「待拍板」处理。下方 §30 与「踩坑点」的旧描述同步标注失效。
- [x] ~~**pytest 全量基线水位**~~ — ✅ **2026-12-09 全量实测：0 failed / 1391 passed / 2 skipped / 1 xfailed / 95 subtests（943.11 s = 15 分 43 秒）** —— 红灯归零。旧值全部作废：`33 failed / 1286 passed / 3 skipped / 8 errors`（2026-12-03，commit `88a0edb`）、`33/1227/4/8`（11-23）、`37/858/4/8`（11-06）。治法**不是一把梭，是按根因分组逐组清**：① CLAHE / 预处理类断言过期 → 按 git 四条标准改断言 ② `inspect.getsource` 源码形态断言 → 改运行时行为断言 ③ 过期断言（移动端 DOM 结构变更等）→ 改写 ④ 真缺陷（`models.DB_PATH` 陈旧再导出、移动端标签按钮 class）→ 修生产代码 ⑤ **根因不在代码、在环境**：并发 pytest 抢同一个 `worklog_test.db` → 测试库按进程唯一化根治（[`docs/history/测试基线归零.md`](docs/history/测试基线归零.md) §42.1）

- [ ] **DB 里"引用但文件已丢"的断链图要治本**（2026-12-07 对账刷新：实测 **2,691 张**，DB 引用图片路径 11,011 条；10-28 旧值 3,142 已过期，期间下降主要是 `E:\BAK\upload` 实时双写补齐了一部分副本，但**断链本身未自愈**）。按月份归因需重跑体检脚本。九月那批**不是 10-28 事故造成的**，说明历史上也丢过 —— 需查清是"删明细只删文件不删行"还是别的路径导致，并补上自动清理/自愈逻辑
- [x] ~~**引擎白名单 4 处重复**~~ — ✅ **2026-12-10 收敛**：`_VALID_ENGINES` + `VALID_ENGINES_HINT` 为唯一真源，shipping / inbound / loading 三端点改 `from blueprints.ocr_engine import _VALID_ENGINES, VALID_ENGINES_HINT`，删各自硬编码 5 元组与 hint 字面量。加引擎只改 `ocr_engine.py` 一处。（inbound 文本分支的 3 引擎特定约束语义不同，非重复，保留）
- [x] ~~**`PaddleOCRMiniMaxEngine` 靠私有方法 + 第二份 PaddleOCR 模型**~~ — 已完成（2026-12-14，commit `cd5208c`）：`DeepSeekEngine.__init__` 改走 `get_ocr_engine('paddleocr')` 单例，实测 `deepseek._ocr_engine is get_ocr_engine('paddleocr')`；L2 627 + 本地全量 1507 + CI 三层全绿。
- [x] ~~**整单 `ai-match` 全单被过滤时返回误导性 400**~~ — 已完成（2026-12-14）：`shipping.py` 过滤后早退，全单豁免/空单返回 200 + `skipped: True` + 明确 summary（空单另有文案，不误报「标签图品类」）；前端 `shipping-records.html` 用 info toast；残留 400 文案改为「行级图片未能提取出文字」专指 OCR 空。回归测试 `tests/test_ai_match_endpoint.py` +2 条（全单豁免/空单均断言未取引擎）。
- [x] ~~**恢复 5 位真实人员**~~ — 已完成（2026-11-07）：从 `D:\BAK\worklog_20260718_1432_M1_complete_final.db` 恢复 阿海(2471/司机/男/1998-02-18) / 阿祥(2472/调度/男/1988-10-06) / 刘会(2473/文员/女/2000-05-10) / 阿荒(2474/打码/男/1997-04-05) / 调试员(2475/调度)。**沿用备份里的原始 id**（2471-2475 当前无人引用，插入不动 `sqlite_sequence`=6269，保留原始 created_at）；阿海原 `vehicle_id=405` 指向的车在 7 月就已删除 → **置 NULL**，避免悬空外键。恢复前已备份 `D:\BAK\worklog_20261107_0828_before_restore_staff.db`。登录页 `/login` 已能选到这 5 人，`/staff` 档案页正常显示
- [ ] **`staff` 表 49 行测试残留待清理**（id 6220-6268：`test`×2 / `verify` / `verify2` / `smoke-tester`×42 / `portal-tester`×2 / `veh-tester`，全部 `is_active=1`）→ 建议精确 id 软删（`is_active=0`）或物理删，**先备份 `D:\BAK\`**。注意：`veh-tester`(6220) 是当前浏览器会话的操作员，删前先换登录身份
- [ ] **入库 placement 已投入使用但覆盖面仍小**（2026-12-07 对账刷新：`inbound_images(source='placement')` **28 张图**（旧值 17）/ `inbound_placement_marks` **65 行**（旧值 15）→ 有增长但相对 `inbound_images` 总 1,161 张仍低）→ 建议真机再走一遍上传+点数验收
- [x] ~~**装柜拷贝纸/腊光纸前端无入口**~~ — 已完成（2026-10-15）：`loading_orders()` + `mobile_loading_order()` 调 `_enrich_no_ai_label_for_item` 富化 `is_no_ai_match` / `has_label_image` / `label_images`（预注入 `record_imgs_cache` 绕开 helper 内部 fallback 到 `ShippingImage` 的坑）；`templates/loading-orders.html` 操作列加普通 �️ 守卫 `not is_no_ai_match` + 新增 🖼️ 标签按钮（图区追加 `source='copy_paper_label'` 二级循环渲染）；`templates/mobile/loading-order.html` 加 `is_no_ai_match` 分支（徽章「标签图」/ 隐藏拍照识别 / 新增「📷 标签」按钮 + 缩略图 + fetch 脚本）；引入 `static/js/no_ai_label.js`，并修 `_image_upload_modal.html` `_copyPaperUploadSource` → `_noAiLabelUploadSource` 变量名错位(2026-10-09 rename 漏改,导致出货页此前也是半通)
- [x] ~~`copy_paper` → `no_ai_label` rename 残留扫尾~~ — ✅ 2026-12-14 完成：出货/装柜三处已修（红框选择器 / 统一按钮尺寸 / 水印改品名·规格）；入库页接入时同步按新口径写（`.no-ai-label-btn`、水印 📋 品名 + 规格），未复现残留。另修移动端 CSS 历史残留：模板早已用 `.m-no-ai-label-thumb` / `.m-no-ai-label-tag` / `.m-no-ai-label-area`，而 `mobile.css` 只认旧名 `.m-copy-paper-*`，导致出货/装柜移动端标签缩略图长期无样式；本次补新类名（旧名保留兼容）
- [x] ~~入库页对齐出货/装柜免 AI 比对标签图~~ — 已完成（2026-12-14）：`inbound.py` 新增 `POST /api/v1/inbound-orders/records/<rid>/copy-paper-images`（multipart + JSON base64，锁单 403）+ 普通 `/images` 端点硬拦截 + list/mobile 视图 `_enrich_no_ai_label_for_item` 富化（预注入 `InboundImage` 缓存绕开 helper fallback 到 `ShippingImage` 的坑）；`inbound-records.html` 操作列标签按钮 + 主图区排除 `copy_paper_label` 后独立渲染块（水印品名·规格）+ 引入 `no_ai_label.js`；`mobile/inbound-order.html` 加标签按钮/缩略图/handler。回归测试 `tests/test_inbound_no_ai_label.py` 7 条
- [x] ~~**`product_row_utils.js` 只被装柜页引用**（出货/入库内联复制了同名函数）~~ — 已完成（2026-12-05）：出货 / 入库 / 装柜三页全部引入 `static/js/product_row_utils.js`，本地同名函数改成薄包装委托（`ProductRowUtils.findPieceConversion` / `checkPieceMismatch` / `refreshRemarkSummary` 等）；顺带修掉共享模块里 4 个既有缺陷（汇总行「明细支数」双「支」、`getUnitHint` 漏「支+码」的加号、汇总行文案与三页服务端渲染不一致、`autoFillQtyFromRemark` 认不出 `input[data-field=...]`）；行为契约由 `tests/render_product_row_summary.js` + `tests/test_product_row_utils_shared.py` 锁住。⚠️ 图标函数（`mismatchIcon` / `invalidQtyIcon`）仍各页本地保留 —— 各页可见口径不同，属产品决定，不在重构范围
- [x] ~~**车辆维护记录只能增删、不能改；也没有图片**~~ — 已完成（2026-11-02）：新增 `vehicle_maintenance_images` 表 + 2 个图片端点（上传多张 / 删图）+ `POST /vehicle-maintenance/edit/<id>` 改记录；页面每条记录下方加「图片子行」（缩略图网格 + 计数 + 「📷 添加图片」磁贴），点磁贴开「添加图片」弹框（**支持 Ctrl+V 直接粘贴截图** + 多选文件 + 待上传队列）；删记录级联删图。详见 [关键实现细节.md §26](docs/guide/关键实现细节.md)
- [x] ~~推送本地 commits 到 GitHub~~ — 2026-12-07 对账：`git status -sb` = `## main...origin/main`（无 ahead/behind），本地 `main` / `origin/main` / GitHub `refs/heads/main` 三方一致；12-06 已 push 至 `5b6b72a`。当前通道 `git push origin main` 正常（curl 的 TLS 失败≠GitHub 被墙，见 [[GitHub 需要梯子]]）
- [x] ~~D 盘数据库备份~~ — 常态执行，脚本 `D:\BAK\_backup_now.py` + `D:\BAK\_verify_backup.py`（最近一份 `worklog_20260927_1927.db`，校验 MATCH）
- [ ] task_flow.py 中 `coding-claim`/`coding-done`/`coding-release` 三个端点 501 占位 → M2 实现
- [ ] OCR Label Profile Registry（`config/ocr_profiles.json`，4 个 profile）—— 当前在 feature 分支，待合并
- [ ] 入库 align 复制至出货：核对入库对齐逻辑能否让出货也用上（2026-08-13 在 inbound.py 加，未在 shipping.py 同步）
- [x] ~~入库/装柜**缺 `/re-ocr` 端点**（出货页独占）~~ — ✅ **2026-12-21 补齐**：`blueprints/inbound.py` / `loading.py` 各加 `POST /api/v1/{inbound-orders,loading-orders}/images/<id>/re-ocr`，与 shipping 同构（`use_cached=False` + match + `cap_local_green` + append-only `record_ocr` 事件 `record_source` 对应页别 + 锁单 403）。根因：三页前端共享 `bindReOcrButtons()` 早已在调 `/re-ocr`，此前两页缺端点→点按钮必 404。回归 `tests/test_reocr_inbound_loading.py`（16 passed）；写门禁通配规则 `_K/images/\d+/(fuzzy-match|re-ocr|ai-judge)` 自动覆盖新端点。
- [x] ~~入库页缺 copy-paper 上传端点~~ — 已完成（2026-12-14，同批）：见上一行
- [ ] **商品编号已接 PC 三页（入库 11-13 / 出货 11-14 / 装柜 11-24）+ 移动端入库（2026-12-14）**；**移动端出货 / 装柜仍未接**。PC 渲染走独立 `<td class="product-code-cell">`（别内嵌进 `.spec-cell`，会污染其 `textContent`）；目标页若用 `buildShippingRecordRow` 插行，按表头 `th.product-code-col` 补 td，同时同步所有 `tds[n]` 索引；移动端入库用 `backfill_product_codes(groups, Product.get_code_lookup())` + `.m-product-code` 徽章
- [x] ~~重复代码：`placement_count.js` 与 `loading_placement_count.js` 两份摆放图计数实现~~ —— ✅ **2026-12-09 已合并为一份公共模块**（见 §41）：装柜副本删除，三页统一引 `static/js/placement_count.js`，API 前缀走 `window.PLACEMENT_API`

**2026-11-26 全面体检新增（详见 [`docs/history/全面体检.md`](docs/history/全面体检.md)）**：

- [ ] 🔴 **【安全】局域网暴露 + 无密码 + `/m/*` 可任意设身份** —— `setup_firewall.bat` 放行 5050 给 Private 网络，
      而登录是「选人即登录」无密码，`POST /m/stock-count/identity` 让任何人能写 `session.operator_id` → **账本可被未授权改写**，
      且 `audit_log` 记的是**被冒用的人名**。三个选项按成本排序：① 撤防火墙规则只本机用（1 分钟）② 给 `/m/*` 加共享口令（半天）
      ③ 启用 `staff.login_name` / `staff.password_hash`（**列已存在**，1~2 天）→ 建议 ② 先止血、③ 择期做
- [x] ~~**【备份】`upload` 每日快照是「增量」不是「完整」**~~ — 2026-12-06 下线整条快照线解决：改为上传时实时双写 `E:\BAK\upload`（15 入口全覆盖），不再有快照链 / `--verify` / `prune`。详见备份约定节
- [ ] 🟢 **【CI】无 CI —— 但 pytest 红灯已归零** —— ⭐ **2026-12-09 全量实测 0 failed / 1391 passed /
      2 skipped / 1 xfailed**（旧基线 `33 failed / 8 errors` 已作废，见上方「pytest 全量基线水位」条）。
      **建议加一个 GitHub Actions workflow**：只跑 `python -m pytest tests/ -q` + 断言 `failed == 0`，
      把「红灯归零」钉成闸门；下次有人再写错断言，第一时间就红
- [x] ~~**【拆分】`blueprints/ocr_engine.py` 已 4,095 行**~~ — ✅ **2026-12-10 拆分第 1 期完成**：`ocr_engine.py` 4,095 → **2,944 行**（仅剩引擎层 + 工厂 + 常量），三层横切职责迁到 `blueprints/ocr/`：[`preprocess.py`](blueprints/ocr/preprocess.py) 427 行（图像预处理）、[`product_knowledge.py`](blueprints/ocr/product_knowledge.py) 338 行（产品名/单位/prompt 候选）、[`text_parse.py`](blueprints/ocr/text_parse.py) 527 行（字段归一化/行分组/paddleocr 解析）。门面 re-export 保持兼容，6 个 patch 私有函数的测试与 `from ... import` 引用全部不破。契约测试 `tests/test_ocr_engine_facade_contract.py`（3 条）锁住「patch 门面 → 传导到引擎链路」。⚠️ 拆分踩坑：`_apply_business_dict` 依赖的 `_complete_product_value` 等在 product_knowledge 层，忘记 import 会被 try/except 吞成「回退整图 OCR」→ 只有真实模型回归测试 `test_form_nolines_2026_08_16` 能抓到（已修，见 commit `ba2cf43`）。**引擎层 5 个类（约 2,400 行）留待第 2 期**，它们之间有真依赖（DeepSeek→PaddleOCR、MiniMax→DeepSeek、composite 组合三者），不能按算法一刀切。
- [x] **【拆分第 5 步 / 第 2 期】引擎层已外迁（2026-12-10）**：`ocr_engine.py` **2,958 → 1,181 行**，引擎类迁到 [`blueprints/ocr/engines/`](blueprints/ocr/engines/)：`base.py` 140（`BaseOCREngine` + `_EnvApiKey` + 错误详情 + 共享提示词片段）、`moonshot.py` 274、`deepseek.py` 1057（三个提示词都在此）、`minimax.py` 310、`paddle_minimax.py` 97、`fallback.py` 55。**切片按行号原样搬运**，提示词 md5 逐条不变（`scratchtools/_prompt_fingerprint.py` 前后 diff `IDENTICAL`）。
  - **两样东西刻意留在门面**，不是没拆干净：① `PaddleOCREngine`（802 行）—— 本机 `patch('blueprints.ocr_engine.np' / 'Image' / '_resize_if_needed' / '_ensure_model' / '_suppress_*')` 约 40 处调用点以它为作用对象，外迁要给每处加门面间接寻址，风险 > 收益；② `get_ocr_engine()` —— 它按**本模块全局名字**查类，`patch('blueprints.ocr_engine.PaddleOCREngine')` 才生效（`tests/test_shipping_p2_p0.py` 依赖），工厂一挪 patch 就静默失效。
  - **循环导入靠"函数体内延迟导入"破解**：`DeepSeekEngine.__init__` 取 `PaddleOCREngine`、`fallback` 取 `MiniMaxEngine`（后者又依赖 `DeepSeekEngine.STRUCT_PROMPT`）。**engines/ 顶层禁止 import 门面**，已由 `tests/test_ocr_engines_layout_contract.py`（7 条，进 L2）AST 扫描锁死。
  - 判据仍是「拆分前后行为零变化」：提示词指纹 8/8 相同 + L2 579 条全绿 + 真实 API 比对回归通过。
- **2026-12-10 提示词共享常量**：`ocr_engine.py` 顶部新增 `PROMPT_HR` / `PROMPT_RULE_UNIT_ALIAS` /
  `PROMPT_RULE_SKIP_SUMMARY_ROWS` / `_build_yard_rule()`。原则是**只抽两条提示词里逐字相同的业务规则**
  （Moonshot 读图片、DeepSeek 读 OCR 文字，开场白与字段说明本就不同，不能合并）；**已分叉的部分刻意保留**
  —— 汇总行"特征2/4/5"DeepSeek 是加强版（多"件数/箱数/包数"一条），单位表 Moonshot 多一个"块"。
  `MiniMaxEngine.STRUCT_PROMPT` 是**复用 DeepSeek 的对象**，不是第二份副本。校验方式：重构前后用
  `scratchtools/_prompt_fingerprint.py` 打 8 个提示词属性的 md5，**逐个相同**才算没改文案；
  契约测试 `tests/test_ocr_prompt_shared_rules.py`（7 条，已进 L2 清单）锁住单一来源 + 反内联。
      **连带技术债**：引擎白名单 `ocr_engine._VALID_ENGINES` 是唯一真源，但 shipping / inbound / loading 三个
      `ai-recognize` 端点**各自硬编码了一份 5 元组** → **加新引擎要改 4 处**。建议拆成 `ocr/engines/*` + `ocr/preprocess/*`，
      白名单只在 `__init__` 导出一份
- [x] ~~🟡 **【前端一致性】`product_row_utils.js` 只被装柜页引用**~~ — ✅ 2026-12-05 三页全部接入（见上方同名条目）。
      剩余部分：页面 JS 仍全内联在模板里（`shipping-records.html` 2,643 行 / `inbound-records.html` 2,420 / `loading-orders.html` 1,956，2026-12-05 实测）
      → 建议抽出 `static/js/shipping_page.js` 之类，顺带让 `tools/check_inline_script_tags.py` 覆盖到
- [x] ~~🟡 **【CDN】移动端三页从 jsdelivr CDN 拉 `opencv.js`**~~ —— ✅ **2026-11-26 已断链**：
      `opencv.js` 落地 `static/vendor/opencv.js`（9.9 MB，wasm 内嵌单文件），移动端三页改走 `url_for('static', ...)`；
      ⚠️ **顺带修掉一个真 bug**：原 CDN 的 `@techstark/opencv-js@4.10.0` **该版本不存在** →
      移动端糊图检测一直静默失效（`typeof cv === 'undefined'` 放行兜底），现已真正生效。
      ⚠️ `static/vendor/` 当前**未被 git 跟踪**（`?? static/vendor/`）→ 提交时记得 `git add`（9.9 MB 单文件，注意仓库体积）
- [x] ~~🟡 **【文档】`/stock-ledger`（📜 库存流水页）从未写进 CLAUDE.md**~~ — 2026-12-07 对账：已写进，本文件 2494 行有独立段落（端点 `blueprints/stock.py:340` / 模板 166 行 / 测试 `test_stock_ledger_page.py`），且 304 行简表已收录 `stock_ledger` 表。红灯关闭
      （`templates/stock-ledger.html` 166 行 / `blueprints/stock.py:340` / `tests/test_stock_ledger_page.py`），
      却在「路由结构」「重要文件参考」「目录结构」三处都缺席 → 已于 2026-11-26 补入 [`docs/history/全面体检.md`](docs/history/全面体检.md)，**下次新增页面记得三处同改**
- [x] ~~🟢 **【卫生】仓库根目录有历史残留**~~ —— 2026-11-26 已归位：**24 项**移到 `D:\BAK\worklog_cleanup_20261126_1924\`（含 2 份旧 `.bak`、2 份 db 备份 + shm/wal、日志、4 张装柜截图、2 张 dialog 截图、2 个诊断目录、`output/`），归档后 sha256 清单见该目录 `ARCHIVED_SHA256.txt`；`.gitignore` 补 `output/` / `tools/_diag_*/` / `tools/_dialog_confirm_*.html` / `docs/superpowers/regression/dialog_confirm_*.png`。
      ⚠️ `NUL` **物理移不走**（Windows 保留设备名，safe-delete 也拒；实测真实 2088 字节只在 `\\?\` 扩展路径可见），由既有 `/NUL` 规则覆盖；`_inline_check.db` 被 `tools/check_inline_script_tags.py:33` 引用属活文件、未动；`patch_lines.txt` / `scratchpad.md` 早已在忽略规则内；`node_modules/` 是项目零构建的既有目录、未动。（⚠️ **`upload/` 里的任何文件一律不许动**，见踩坑点 11）
- [ ] 🟡 **【库存覆盖】灰度上线进度（2026-12-07 对账刷新）：582 / 2,119 个 SKU**（`product_stock` **612 行**，其中 `is_tracking=1` **582** / `is_tracking=0` 30；11-26 旧值 90/1,914、102 行已过期）——
      尚未进入体系的 1,812 个 SKU 在库存页一律显示「未启用」。**要扩大覆盖只能走「盘点」或「归零」**
      （不能直接改 `is_tracking`，否则余额没有可信基线）。盘点单支持 4 种范围，勾选后可批量建单。
      ⚠️ 这个数字会随使用漂移，判断前先查 `product_stock` / `stock_count_items` 的实测值。
- [x] ~~🟢 **【文档口径】CLAUDE.md 的「技术栈」段曾写着「Tailwind CSS」，实测本项目根本没在用**~~ — 2026-11-26 更正技术栈段；**2026-12-07 对账补扫**清掉正文残留 3 处（目录树 `base.html` 注释 / 功能地图样式说明 / 新增管理功能表单说明），现全文 Tailwind 字样只在「更正说明 / 踩坑记录」里作为反例出现。红灯关闭
      教训见下方「踩坑点 12」
- [x] ~~蓝图数量命名口径统一~~ — 已完成（2026-09-29）：全文统一为「18 个蓝图文件 / 19 个 Blueprint 实例 / 27 个 .py」

## 长期规划

**核心方向**：把出货/入库/装柜从「事后记账系统」升级为「送货流程的实时管控 + 证据链」。

📄 **全文已下沉** → [`docs/reference/roadmap.md`](docs/reference/roadmap.md)：阶段 1–4 完成情况、移动端形态（微信浏览器 vs WebView 套壳）的决策与触发条件、给建议时的三条原则、以及「长期规划（暂缓）：进销存延伸能力」（2026-12-12 拍板：客户轻档案 / 独立金额层+送货单 / 全局检索+快捷带出三项暂缓，重点在仓库进出库，重启需实际痛点触发）。

**当下路线（一句话）**：微信浏览器优先，WebView 套壳等微信卡脖子（蓝牙/离线/推送）再上，届时网页一行不改、只外包一层壳；多人化只做铺垫（身份/日志/权限枚举），**不上**重型多用户架构。

---


## 库存管理 · 阶段 0–2 过程记录（已归档）

📄 全文下沉 → [`docs/history/库存阶段0-2.md`](docs/history/库存阶段0-2.md)（约 160 行，逐字迁移）。含阶段 0 / 1 / 1.5 / 1.6 / 2 的文件清单、DDL 决策、备份路径与「写代码前必读」的坑。

**方案文档（动手前先读）**：
- `docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md` —— 主方案（§3.9 v3.1 是 A 档唯一口径）
- `docs/superpowers/plans/2026-11-16-库存管理-开发计划.md` —— 阶段 0~9 划分
- ⚠️ `docs/superpowers/plans/2026-11-16-库存管理-分批执行计划.md` —— **已作废**（B0~B7 被阶段划分取代）

## 项目背景

- **当前用户**：单人使用；同时承担外贸装柜/仓库管理业务 + 维护本工具（用户自述，2026-06-08）
- **业务目标**：确保各环节装货正确、点数正确
- **当前阶段**：任务流 M1 基本完工（2026-07-22）；阶段 2.6「placement 三页对齐 + 拷贝纸重构」已完成（2026-09-09）；项目根目录已迁至 `D:\WORKLOG-APP`（2026-09-11），已从「事后记账」升级为「任务流实时管控 + 证据链」
- **演进路线**：商品库 ✅ → AI 验数 ✅ → OCR/移动端/语音/独立点数 ✅ → 任务流 M1 ✅ → placement 三页对齐 + 拷贝纸 ✅ → 打码抢单池 M2 → 司机端/移动端深化 → 多人化 + 权限
- **影响**：给建议时要兼顾这两点——单人能放宽的（无认证、外网风险）也要为多人用做铺垫（数据隔离、操作日志、权限），但**不要立刻上**重型的多用户架构（避免过度设计）。**端起来优先**于完美设计。
- 详细规划见 [`docs/reference/roadmap.md`](docs/reference/roadmap.md) 章节

---

## 踩坑点

### 1. Windows 上不要用 `aux.py` / `con.py` / `prn.py` 等保留设备名做模块名

**问题**：拆分 `models/` 包时把缺货登记类放到 `aux.py`，结果 `from models.aux import ...` 永远报 `ModuleNotFoundError`。

**原因**：`AUX`/`CON`/`PRN`/`NUL`/`COM1`/`LPT1` 是 Windows 保留设备名，文件系统层面就拒绝。`os.scandir` 和 PowerShell `Get-ChildItem` 能"看到"文件存在，但 `os.path.exists()` / Python import 系统走 `GetFileAttributes` API，**永远返回 False**。

**解决**：改名 `aux.py` → `stock.py`（业务上 StockOutItem 就是缺货登记）。

**教训**：跨平台项目要避 Windows 保留设备名，或在跨平台模块名单里加 lint 检查。

### 2. Moonshot kimi-k2.6 模型锁死 `temperature=1`

**问题**：把 AI 识别的 `temperature` 从 1 改成 0.2 想让输出更稳定，Moonshot 端返回 400（`invalid temperature: only 1 is allowed for this model`）。

**解决**：保持 `temperature=1`；用 prompt 工程 + max_tokens 调高（4000）来控制输出。

**教训**：Moonshot 的 Kimi 视觉模型跟 OpenAI 不同，温度参数受限；改模型参数前先看官方文档或小流量测试。

**维护提示（2026-07-25）**：Moonshot/DeepSeek/MiniMax 偶尔下线旧模型，出现 400 + "model not found" 时先到对应平台 docs 查当前可用模型清单再改 MODEL 常量。当前活跃模型速查表在 `ocr_engine._ACTIVE_MODELS`（`deepseek-v4-flash` / `kimi-k2.6` / `MiniMax-M3`），改模型常量时同步更新该表。

### 3. 拆分大文件时迁移脚本的"header 模板"容易漏常量

**问题**：把 `models.py` 拆成 `models/` 包时，迁移脚本用 `HEADER_TEMPLATES` 给每个子文件加 import 头，但漏了 `_db.py` 里的 `DB_PATH = os.path.join(...)` 这行常量定义。

**解决**：import 报错后手动补 DB_PATH 到 `_db.py`；回归测试立刻发现。

**教训**：迁移脚本要"完整搬运"——别只搬运类，常量、装饰器、模块级语句都要照搬，或者改用 AST 解析后再生成。

### 4. PowerShell `Remove-Item` 不进回收站，权限层会拦

**问题**：用 `Remove-Item -Force` 删临时文件被权限规则自动拒绝。

**解决**：用 `mavis-trash <path>` 替代，文件进回收站可恢复。

**教训**：Windows 下做"删文件"操作时优先用 `mavis-trash`，避免触发权限告警。

### 5. Flask `from app import app` 必须在应用根目录执行

**问题**：`python /path/to/_check.py` 在别的 cwd 下找不到 `app.py`，报错 `ModuleNotFoundError: No module named 'app'`。

**解决**：所有测试/验证脚本都用 `python -m unittest discover tests` 形式，或在脚本里 `sys.path.insert(0, os.path.dirname(__file__))` 把工作目录加进去。

**教训**：跨目录调用 Flask app 时用相对路径和 `os.path.dirname(__file__)` 定位项目根。

### 6. db 破坏性操作前必须做带时间戳的完整备份（2026-06-09 事故）

**问题**：本项目只有一个 db 文件 `worklog.db`，外加 `.bak`。曾因事故用 `Copy-Item .bak → .db` 覆盖了用户 3 天业务数据（订单/明细/图片/重做的商品分类树），**无法恢复**——SQLite 事务日志（`-journal` / `-wal`）只在事务进行中存在，commit 后立即被合并/删除。

**解决（硬规则）**：

1. 任何涉及 db 的破坏性操作（删行、覆盖、回滚、批量更新）**之前**，必须 `python D:\BAK\_backup_now.py` 完整备份一份到 `D:\BAK\worklog_YYYYMMDD_HHmm.db`（项目内 `_safe-snapshot` 从 2026-09-19 起不再放 db 快照）
2. 清理/批量 SQL **必须**先用 `SELECT id FROM ... WHERE 条件` 看返回，再把 id 列表喂给 `DELETE FROM ... WHERE id IN (...)`，禁止用 `LIKE '%xx%'` 模糊匹配删数据
3. 删文件统一用 `mavis-trash`，不要用 `Remove-Item -Force`（不进回收站，永久删除）

   **教训**：单人小项目没有 DBA 兜底，**任何"覆盖 db"的动作都是高风险操作**——`.bak` 只是 06-06 的快照，跟当前真实状态差 3 天。约定俗成的"覆盖回去"思路在这种场景下就是"丢 3 天数据"。

### 7. 新增：Windows PowerShell 下 Python 脚本中文编码问题

**问题**：在 PowerShell 中执行含中文注释/字符串的 Python 脚本时，默认 GBK 编码报 `UnicodeDecodeError`。

**解决**：CMD 下用 `python -X utf8 script.py`，PowerShell 下设 `$env:PYTHONUTF8=1` 后执行。

**教训**：PowerShell 默认 OEM 代码页与 Python 默认 UTF-8 不一致；跨环境执行带上 `-X utf8`。

### 8. 新增：`import openai` 在 except 子句内会导致 `UnboundLocalError`

**问题**：在 `try` 块中调用 `import openai`，再用 `except openai.XxxError` 捕获——如果 openai 包未安装，Python 会先报 `UnboundLocalError`（因为 `except openai.XxxError` 中的 `openai` 已经被 `try` 块里的 `import openai` 遮蔽，但 `import` 失败所以 `openai` 未绑定）。

**解决**：把 `import openai` 提到模块顶层（`ocr_engine.py` 第 17 行），跟其他顶层 import 一起。

**教训**：`except SomeLibrary.SomeError` 依赖 `SomeLibrary` 已被导入；不要把 `import SomeLibrary` 放在可能抛异常的作用域里。

### 9. 图片表 `file_path` 存的是**绝对路径**，迁移/换盘符必须批量改写（2026-09-11）

**问题**：`*_images.file_path` 列存的是绝对路径（如 `D:\WORKLOG-APP\upload\2026-05\xxx.png`），不是相对路径。全库 4,858 行（shipping 3,950 / inbound 688 / loading 219 / point_count 1）。

**两层行为不同，容易误判**：

- **渲染层不受影响** — `models/orders.py` 的 `get_relative_path()` 用 `split('upload\\')` 把前缀整段切掉，模板一律用 `img.relative_path` 拼 `/upload/<path>`，由 `blueprints/upload.py` 以 `BASE_DIR/upload` 为根 `send_from_directory` → **换盘符图片照常显示**，所以只看页面会以为没事。
- **文件系统层强依赖绝对路径正确** — 这才是真坑：
  - `models/orders.py` 的 `_safe_delete_image_file()` / `models/point_count.py` 的 `_safe_remove_file()`：白名单要求 `realpath(file_path)` 以 `<BASE_DIR>/upload` 开头，否则**静默 return False 拒绝删除**（DB 行删了、磁盘文件成孤儿，且不报错）
  - `blueprints/inbound.py` 的 AI 比对会用 `open(img['file_path'],'rb')` 直读绝对路径

**解决**：`tools/migrate_paths.py`（先 dry-run，再 `--apply`；自动备份到 `D:\BAK`）→ 全库扫描命中旧前缀的列 + `REPLACE(CAST(col AS TEXT), 旧, 新)`，同时处理反斜杠/正斜杠/无尾斜杠三种变体。**不要手改**。

**校验**：`tools/verify_paths_after_move.py` 逐表查「白名单越界 / 物理文件缺失」；`scratchtools/evidence_file_path.py` / `scratchtools/evidence_whitelist.py` 出对照证据（历史证据，已归档）。

**教训**：迁移后必须**同时**验「页面能显示」+「删除能生效」，只验前者会漏。

### 10. 表废弃要走"迁数据 + 删表 + 删模型 + 删端点"四步，别只改渲染位置（2026-09-09）

**问题**：免 AI 比对标签图最初建了专表 `copy_paper_images` + `CopyPaperImage` 模型 + 4 个专用端点。后续需求只是"把这批图从 `copy-paper-area` 挪到普通图区"，初版计划以为改渲染位置即可。

**实际落地**：更彻底——专表直接删除，免 AI 比对标签图迁入 `shipping_images(source='copy_paper_label')`，删除走通用 `DELETE /images/<id>`，4 个专用端点裁到 1 个上传端点。

**教训**：废弃一张表时，`models/_init.py` 要留注释说明「已废弃 + 迁往何处」（本项目 `_init.py:1023` 就是这么做的），否则下一个读代码的人会重新加回来。历史上 `product_units_new` 也是同类残留（现已清理）。

### 11. 临时目录里不要给生产目录建 junction（2026-10-28 · 误删 upload\2026-10 整个目录）

> ⛔ **铁律（用户 2026-10-28 明确要求，已写入记忆）**：
> **绝对不要删除 `D:\worklog-app\upload\` 及其任何子目录下的任何内容。**
> upload 是**只增不删**的 —— 删除图片只能走应用内的删除功能（它会同时删 DB 行）。
> 任何脚本、命令、清理操作都不许碰这个目录里的文件。递归删除前先 `dir /AL` 查重解析点（junction）。

**事故**：为对比测试提交，把 git worktree 建在 `D:\tmp\basecheck`，随后执行
`cmd /c mklink /J D:\tmp\basecheck\upload D:\worklog-app\upload` —— **把临时 worktree 的 `upload` 指向了生产图片目录**。
之后 `git worktree remove --force` 递归删除 worktree 时**穿过了 junction**，把真实的 `D:\worklog-app\upload\2026-10`
整个目录删掉：**3,801 个文件，其中 1,655 个仍在 DB 被引用**（页面全成裂图）。

**为什么难恢复**（四条元数据途径全断，这是最贵的部分）：

| 途径 | 结果 |
|---|---|
| `$MFT` 记录（文件名 + 簇链） | ❌ 记录被后续写入整体复用（11:16 那次把 upload 全量复制到 `D:\BAK` 时复用了刚释放的 MFT 记录） |
| USN 日志（删除事件 + FRN） | ❌ 卡在日志轮转点之前 |
| Windows 卷影副本 | ❌ D: 完全没有卷影副本 |
| 空闲空间簇雕刻 | ⚠️ 只能捞回**无主**图片（无文件名），需靠 DB 里残留的 OCR 原文反查 |

**能用的救命稻草**：`ocr_match_event.ocr_text` 里存着每张图的 **OCR 原文**（2026-10-28 事故体检时 3,142 张断链图中有 777 张带原文；12-07 实测断链已降至 2,691 张，带原文比例未重测），
这才让「雕刻出的残图 → OCR → 文本比对 → 反查原文件名」成为可能。

**教训**：

1. **别给生产目录建 junction**（尤其是在会被递归删除的临时目录里）。要共享数据，用**复制**或**符号链接到只读副本**。
2. **Windows 上 `git worktree remove --force` 会跟随目录联接删到目标**（同理 `rm -rf`、`shutil.rmtree` 对 junction 也危险）。
3. **元数据（账本）没了就只剩雕刻** —— 所以**备份要覆盖图片，不只是 `.db`**（见下方备份约定新增的 upload 目录条款）。
4. **数据库里"引用但文件已丢"的行要定期体检**：现在走**实时备份副本对账** —— 比对 `upload\` 与 `E:\BAK\upload\` 的同名文件集合（原 `tools/backup_upload_dir.py --verify` 已于 2026-12-06 下线）。
   实测本次体检发现 **2026-09 还有 1,480 张断链图**（早于本次事故，说明历史上也丢过）。

### 12–14. 长案例坑（已归档）

📄 全文 → [`docs/history/坑位归档-12至14.md`](docs/history/坑位归档-12至14.md)（逐字迁移）。三条仍生效的教训：

- **12（不存在的框架名）**：文档里的每个技术名词都要能落到具体文件；「行数 / 表数 / 端点数」也是会腐烂的状态，见「关键实现细节」§38 护栏随数据自愈；关键机制都要配守门脚本。
- **13（守门脚本正则腐烂）**：断言守「内容在不在」，不守「排版一没一」；精确空格数 / 写死整行 = 埋雷；贪心量词会吃尾随空格。
- **14（弹框单通道 + focus_date）**：页内提示只留一个全局函数 `pageToast`；测试 URL 参数先确认后端真支持；测试查库用 `models._db.DB_PATH` 别用相对路径；跑全量前先看有没有别的 pytest session（坑位记录的还是 `worklog_test.db` 单库，现已修成按进程唯一，见「CI 三层闸门」节）。

### 15. 清单漂移会让整层闸门空转（2026-12-16）

**症状**：L2 连续 9 次 push 全红，日志只有一句 `ERROR: not found: ...` + `no tests ran in 1.87s` + 退出码 4。

**真相**：不是"有测试失败"，是**一条都没跑**。pytest 遇到不存在的 nodeid 会 abort 整场收集，
不是跳过那一条。清单（`tests/ci_manifest.txt`）与代码漂移一条 → 600+ 条全部作废。

**根因**：commit `345fdcc` 改了用例名（`test_7p_eco_pangburger_keeps_form_nolines` →
`test_7p_eco_pangburger_routes_to_redstamp`），清单没同步。

**教训**：
1. **闸门红了先看"跑出几条"**，`no tests ran` 是空转不是失败，两者修法完全不同。
2. **手维护的清单文件必须有"自检"**：靠人记得同步 = 迟早漂移。
   本项目已加 `tools/check_ci_manifest.py`（AST 静态校验 + 改名候选提示）+ `tests/test_ci_manifest_integrity.py`（进 L2 清单）。
3. **pytest 类名必须以 `Test` 开头**（默认只收集 `Test*`）；非 `Test*` 的类即使在清单里点名也是 `not found`。
   —— 写自检用例时最容易犯的一个错，恰好就是本条要防的那类错。

### 16. 双 CR 行尾污染会让 L1 必红（2026-12-18）

**症状**：L1 静态闸门「diff 卫生」步报 `static/css/mobile.css:450: trailing whitespace`，
但那几行**肉眼看不出有多余空格**。

**真相**：那个文件的行尾是 **双 CR（`\r\r\n`）** —— `git diff --check` 把 CR 判成行尾空白，
所以**凡改该文件的提交都必红**。2026-12-16 12:57 → 12-16 18:12 连续 7 次 L1 红灯，
12-16 18:37 与 12-18 的提交因为没碰它才转绿（这是"间歇性红灯"的假象来源）。

**成因**：2026-12-16 的 commit `1cbba00`（A 档认证授权，加 `.m-op-hint` 那段）把整个文件
重写成了双 CR。工作区在 Windows 上本来就是 CRLF（`core.autocrlf=true`），
**任何对已有 CRLF 内容做朴素 `replace('\n','\r\n')` 的脚本都会写出双 CR**。
（`tools/` `scratchtools/` 里的同类写法已逐一排查，都先归一再转换，本身安全；
出问题的是一次性命令。）

**修法与防线（2026-12-18 落地）**：
1. **归一**：`static/css/mobile.css` 手工重写为 LF（内容逐字不变）→ 全仓唯一一处脏 blob 清零。
2. **声明策略**：加 `.gitattributes` 的 `* text=auto` → blob 一律 LF，工作区在本机仍是 CRLF。
3. **CI 宽容**：diff 卫生步改用 `git -c core.whitespace=cr-at-eol diff --check`（CRLF 不误报，双 CR 仍报）。
4. **独立守门**：`tools/check_line_endings.py` —— blob 有 CR / 工作区有双 CR 就红，挂在 L1 第 5 步。

**教训**：
- **Windows 上"把行尾统一成 LF"不是一次性的**。工作区永远是 CRLF，任何脚本都可能把它写成双 CR；
  真正的护栏是"blob 里不许有 CR"这条可自动检查的规则。
- **"间歇性红灯"要先查是不是"文件级污染"**：某文件被改就红、不改就绿 → 十有八九是行尾/编码问题，
  不是代码逻辑问题。

## 数据库备份约定（2026-06-10 起）

> **备份方案简要说明（2026-12-06 现状）**：只有两条线，无第三套机制。
>
> | 对象 | 方式 | 落点 | 执行 | 当前状态 |
> |---|---|---|---|---|
> | **数据库** `worklog.db` | `sqlite3.Connection.backup()` 在线快照（WAL 安全）+ 逐表行数 / `integrity_check` 校验 | `D:\BAK\worklog_YYYYMMDD_HHMM.db` | Windows 计划任务 `FengYuan_DB_Daily_Backup`，每天 23:30 | ✅ Ready；最近 12-05 23:30 `LastTaskResult=0` |
> | **图片** `upload\` | 上传时 `_helpers.backup_to_ebak()` 同步复制（best-effort：失败只告警不阻塞；同名幂等），15 个入口全覆盖 | `E:\BAK\upload\<YYYY-MM>\<同名>` | 应用代码实时写入，**无**计划任务 | ✅ 生效中；`E:\BAK_upload` 快照线已下线，路径不存在 |
>
> **手工层**：任何 DB 破坏性操作前另跑 `python D:\BAK\_backup_now.py` 留一份带时间戳快照（见「踩坑点 6」）。两条线独立：DB 只进 `D:\BAK`，图片只进 `E:\BAK\upload`；恢复期间禁止往 `D:` 写入任何东西。

**专用备份目录**：`D:\BAK\`

**命名规则**：`worklog_YYYYMMDD_HHmm.db`（24 小时制，本地时间）

**典型命令**（推荐走脚本，自带一致性校验）：

```powershell
python D:\BAK\_backup_now.py
python D:\BAK\_verify_backup.py D:\worklog-app\worklog.db D:\BAK\worklog_<新时间戳>.db
```

等价的纯 PowerShell 写法：

```powershell
Copy-Item "D:\worklog-app\worklog.db" "D:\BAK\worklog_$(Get-Date -Format 'yyyyMMdd_HHmm').db" -Force
```

> **工作目录 = `D:\worklog-app`**（唯一真实目录）。`C:\Users\Administrator\worklog-app` 是 2026-09-11 迁移前的旧副本，**2026-09-16 起不再维护、不再改动**。
>
> 备份脚本已就位：`D:\BAK\_backup_now.py`（一键备份，固定 `src=D:\worklog-app\worklog.db`）+ `D:\BAK\_verify_backup.py`（一致性校验）+ `D:\BAK\_list_tables.py`（表清单）+ `D:\BAK\_daily_backup.py`（每日自动备份 wrapper）。

### upload 图片目录备份（2026-12-06 起：纯实时双写，无定时快照）

**为什么必须备份**：此前备份约定**只覆盖 `.db`**，`upload/` 下 3 GB 图片从来没备份过 —— 一次误删就彻底没了，
而恢复时 MFT 记录已被复用、USN 日志已轮转、无卷影副本，四条元数据途径全断（详见「踩坑点 11」）。

**现行方案**：上传时由 `blueprints/_helpers.py:backup_to_ebak()` 同步复制一份到 `E:\BAK\upload\<YYYY-MM>\<同名>`，
best-effort（E 盘不可写只记 warning，不阻塞上传），同名已存在则跳过（幂等）。
**15 个调用点**：`basic_records.py` 3 / `inbound.py` 4 / `loading.py` 4 / `shipping.py` 4 / `point_count.py` 1（2026-12-06 补齐）。
回归测试 `tests/test_point_count_ebak.py`。

**已下线（2026-12-06，不要再引用）**：`tools/backup_upload_dir.py` 与 `tests/test_backup_upload_dir.py` 已删除；
`E:\BAK_upload` 6 份历史快照已移入回收站；Windows 计划任务 `FengYuan_Upload_Daily_Backup` 已注销。
删除前凭证在 `D:\BAK\ebak_upload_*_20261206*.json`。**`E:\BAK_upload` 路径现在不存在。**

**约定**：

- 目标盘用 **`E:`**（`D:` 是源盘，同盘备份挡不住磁盘故障）；镜像目录 `E:\BAK\upload\<YYYY-MM>\`，与源 `upload\` 同构
- 无保留期、无清理任务：文件随上传实时追加；删除源图不会自动删备份（保留历史副本）
- ⚠️ **恢复期间禁止往 `D:` 写入任何东西**（日志、备份、编译产物都算）—— 写入会覆盖空闲簇里的待恢复数据


### 每日自动备份（2026-10-28 上线）

**Windows 计划任务**：`FengYuan_DB_Daily_Backup`

| 项 | 值 |
|---|---|
| 触发 | 每天 23:30（`CalendarTrigger` + `DaysInterval=1`） |
| 执行 | `C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe "D:\BAK\_daily_backup.py"` |
| 运行身份 | `SYSTEM`（`ServiceAccount` + `RunLevel=Highest`）→ 无人登录也能跑，无需存密码 |
| 错过后补跑 | `StartWhenAvailable = True` → 关机错过时点，开机后自动补 |
| 其它 | `AllowStartIfOnBatteries` / `DontStopIfGoingOnBatteries` / `MultipleInstances=IgnoreNew` / 超时 30 分钟 |

**`_daily_backup.py` 做什么**：用 `sqlite3` 在线备份 API（`Connection.backup()`，WAL 模式下对运行中的库安全）复制到 `D:\BAK\worklog_YYYYMMDD_HHMM.db` → 对**全部**表逐表比对源库/备份库行数 + `integrity_check` → 结果追加写入 `D:\BAK\logs\backup_YYYY-MM-DD.log` → 清理 30 天前的旧日志（**不动 .db 备份**）。退出码 0 = MATCH。

**查执行结果**：
```powershell
Get-ScheduledTaskInfo -TaskName FengYuan_DB_Daily_Backup   # LastTaskResult=0 即成功
Get-Content "D:\BAK\logs\backup_$(Get-Date -Format 'yyyy-MM-dd').log" -Tail 20
```

> ⚠️ 计划任务产出的 .db 文件属主是 `NT AUTHORITY\SYSTEM`（手工跑的是 `BUILTIN\Administrators`），两者都能正常读/删，不用改。

**触发时机**：

- 补录完一批订单/通知/分类后（用户明确要求时）
- 任何 db 破坏性操作前（见"踩坑点 6"）
- 每次大改 schema / 跑迁移脚本前
- 上述计划任务已覆盖日常场景，手动备份用于"刚做完大批量修改后立刻留档"

**保留策略**：D 盘容量充足，**不主动清理**——保留历史快照作为时间机器；用户主动说"清理旧的"才动手（必须用 `mavis-trash`，不许 `Remove-Item -Force`）。项目目录下的临时备份保留至少 1 份作近期参考即可，不需要全量同步到 D 盘。
>
> 2026-12-07 实测刷新：`D:\BAK` 下 `worklog_*.db` 共 **124 份**（标准命名 `worklog_YYYYMMDD_HHMM.db` 46 份 + 带后缀的历史/专项快照 78 份）；旧值「87 份约 440 MB」已过期。当前逐日备份约 23 MB/份，D 盘余量充足，**暂不需要清理**。

---

## 商品档案批量维护 SOP（runbook）

📄 全文（A~G 七节）→ [`docs/runbook/商品档案批量维护SOP.md`](docs/runbook/商品档案批量维护SOP.md)，原 `CLAUDE.md` 段落于 2026-12-11 逐字迁出。适用：外部台账/截图/Excel 灌 `product`、按分类批量删、明细表增删列。

**动手前必读的四条硬约束**（原文 C / D / E 节）：
1. **WAL 在线备份 → 内存副本演练 → 显式清单 + 断言事务 → 独立进程复核**，四步缺一不可；口径分歧先让用户拍板。
2. **括号一律半角 `()`、空格原样保留**（11-18 拍板）；改主数据文本前先在内存副本演练下游三页文本快照的命中 delta。
3. **禁 `LIKE '%xx%'` 模糊删**；删前按「节点内编号集合 == 显式 id 清单」双断言（编号集合可能位移、截图编号常乱序）。
4. 新行 `created_at` 走 DDL 的 UTC `DEFAULT CURRENT_TIMESTAMP`，与 `models/_init.py` 的 localtime 不一致——**别擅自修正**。

## §39 2026-11-26 全面体检（历史快照）

📄 全文下沉 → [`docs/history/全面体检.md`](docs/history/全面体检.md)（196 行，逐字迁移）。

**仍生效的架构铁律**（正文 §39.4）：写路径单一（入库/出货/装柜共用 `post_order`，只差 `sign`）；
账务三道幂等 + 流水只追加 + 禁 `OR REPLACE`；`models/qty.py` 是定点整数唯一换算源头，
类型/`user_version` 不一致 fail-closed；导入即校验标志不落库、服务端优先。
⚠️ 正文里的「无 CI」「ocr_engine.py 4,065 行」是 11-26 快照，**已过时**（CI 见下方「CI 三层闸门」）。

## §40 2026-12-06 测试债清理（历史）

📄 全文下沉 → [`docs/history/测试债清理.md`](docs/history/测试债清理.md)（190 行）。判定「断言过期」的四条标准与 5 类失败根因分类见正文 §40.1–§40.8。
当前基线以本文件下方「CI 三层闸门」节为准（L3 实跑条数、L2 清单条数、已知抖动与复核命令都在那里）。[`docs/history/测试基线归零.md`](docs/history/测试基线归零.md) §42.3 是 2026-12-09 当时的历史基线，只作溯源，不作现状源。

## §41 三页共用化 · 摆放图计数 JS（历史）

📄 全文下沉 → [`docs/history/三页共用化-摆放图计数JS.md`](docs/history/三页共用化-摆放图计数JS.md)（约 77 行，逐字迁移）。

**仍生效的口径**：三页引同一份 `static/js/placement_count.js`（805 行），都显式设 `window.PLACEMENT_API`（漏配即 404）；期望值优先读服务端 dataset，前端镜像规则含 quantity 兜底 + 原始单位判定；`tests/test_placement_count_shared.py` 23 条守门（含前后端口径逐案对拍）。
⚠️ 不该共用的：装柜不注入自适应提示词、`is_no_ai_match` 的 400 拦截差异、各页 `mismatchIcon` / `invalidQtyIcon` 口径。

## §42 测试基线归零 + 并发抢库根治（历史，2026-12-09）

📄 §42.1–§42.4 全文下沉 → [`docs/history/测试基线归零.md`](docs/history/测试基线归零.md)（120 行）。

**两条仍生效的规矩**：
① 跑全量结果要独占看；「像空库」的失败先查测试库按进程唯一（`worklog_test_<pid>.db`），
   「扫描/静态断言」先查扫描范围，最后才谈代码；
② 沙箱里「清临时文件」形状的 16F+1E 先归**环境类**（`PYTHONPATH` 注入的 safe-delete 守卫），别当回归。

## CI 三层闸门（原 §42.5，2026-12-10 落地）

| 层 | 文件 | 跑在哪 | 内容 | 耗时 |
|---|---|---|---|---|
| **L1 静态** | `.github/workflows/l1-static.yml` | GitHub 托管 | `compileall` + `git diff --check`（**CRLF 容忍**）+ 文档守门 26 项 + **L2 清单存在性** + **行尾卫生** + `pip install --dry-run --no-deps`（共 6 步） | ~40 s |
| **L2 逻辑回归** | `.github/workflows/l2-logic.yml` | GitHub 托管 | `pytest @tests/ci_manifest.txt`（**629 条**，只装 8 个轻依赖，无 cv2/torch/playwright/jsdom）；**开跑前先过清单存在性预检** | ~2–3 min |
| **L3 全量** | `.github/workflows/l3-full.yml` | **本机 self-hosted** | `pytest tests/`（**1498 条**收集；2026-12-12 实跑 **1492 passed / 2 skipped / 1 xfailed**，用生产库/模型/API key） | ~13–16 min |

**L3 已知抖动（目前唯一条）**：`tests/regression/test_compare_prompt_order575.py` 真实调 DeepSeek，
而 `COMPARE_PROMPT` **未传 `temperature`**（走 API 默认 1.0）→ record 1508 偶发被判 yellow
（模型自述"厚度 2.60 与录入 1.0 明显不符 … 需人工核对"）。2026-12-10 在 L3 上真失败过 1 次，本地连跑 3 次全绿。
已加**采样容忍** `MAX_SAMPLES=3`：首次符合就不额外调（常态零成本），不符再采 2 次，任一次全符合即通过并打印前几次漂移；
**判定集（EXPECTED/ALLOWED）一个字没放宽**，3 次全不符仍判回归。别用"加进 ALLOWED"来消这个红 —— 那会把厚度守卫废掉。

**L2 清单怎么来**：`scratchtools/_screen_ci_tests.py` 筛（空库 + 静态排除重依赖文件 + 两轮稳定性复核）
→ 再用 `git archive` 纯净副本 + 最小依赖 venv **实跑兜底**（静态扫描扫不出"测试文件不 import、
但被调用的生产代码懒加载 cv2/torch"的漏网，只能实跑抓）。**增删用例必须重跑筛选**。

**⚠️ 清单漂移会让整层闸门空转（2026-12-16 加固）**：pytest 遇到清单里**不存在的 nodeid** 会
**abort 整场收集**（`ERROR: not found` → `no tests ran` → 退出码 4），不是"跳过这一条"。
所以清单里只要有**一条**失效 nodeid，600+ 条用例**一条都不会跑**，而闸门只显示"红"——
看起来像"有东西坏了"，实际是"什么都没检查"。

真实踩中：2026-12-15 10:45 的 commit `345fdcc` 把 `test_eco_pangburger_redstamp_routing.py`
里的用例改名（更正「7P 环保磅布三文治走 redstamp」），清单没同步 → **连续 9 次 push
（12-15 10:45 → 12-16 18:38）L2 全是这种空转**，每次只报一句 `not found`，看不出真相。

两道防线（2026-12-16 同时上）：
1. **`tools/check_ci_manifest.py`** —— 纯标准库、AST 静态解析（不导入也不执行被测代码），
   逐条核「文件在不在 / 类在不在 / 方法在不在」，方法被改名时用 difflib 给出**候选名**，
   首行带 UTF-8 BOM 也单独报（同样会让 pytest abort）。
   挂在 **L1 静态闸门**（4/5 步，30 秒内就能发现）与 **L2 开跑前的预检步**两处。
2. **`tests/test_ci_manifest_integrity.py`** —— 同一份校验逻辑包成 pytest 用例、
   登记进 L2 清单，于是"清单漂移"本身也进了闸门；L3 / 本地跑全量同样兜得住。

⚠️ 这类"静默失效"最怕的是**没人看红灯的含义**：闸门红了只说明"结论不可信"，
不说明"结论是什么"。判断 L2 结论前先确认**跑出来的条数**（`no tests ran` = 空转，不是失败）。

**⚠️ 静态扫描的范围必须是「git 跟踪文件」，不是「目录里的文件」（2026-12-19 修）**：

`tests/test_stock_product_retire.py` 的退役列扫描原先用 `os.listdir` 列举
`tools/` + `scratchtools/`。问题在于 **`scratchtools/` 被 `.gitignore:201` 整体忽略**
（历史上有 34 个文件是 force-add 进库的），而 **L3 是 self-hosted 跑本机工作树、
不 checkout** —— 于是**任何人在 `scratchtools/` 放一个一次性脚本就会让 CI 变红**，
且与代码质量完全无关。

真实踩中：2026-12-19 上午的 `tools/_insert_afh_idempotent.py`（含退役列
`stock_quantity`/`aux_quantity`）→ L2 实跑 **628 passed / 1 failed**，红在
`test_no_sql_writes_retired_fields`；若不修，下次 push 的 L3 同样红。

修法（`_git_tracked_files()`）：扫描范围改为 `git ls-files tools/ scratchtools/`，
**CI 与本机范围从此完全一致**；git 不可用时退回目录列举（宽扫而非不扫）。
另加 `test_scan_scope_only_covers_git_tracked_files` 固化该约定。
阈值不破：入库的 `INSERT INTO product` 计数仍是 **17**（≥12）。

**教训**：**L3 跑本机工作树 → 任何依赖「目录内容」的检查都会被本地环境污染**。
静态扫描类断言一律以 **git 跟踪文件**为范围。

**⚠️ `get_db()` 开的连接**必须 `close()`（2026-12-19 修）：

`models/tasks_flow.py` 的 `StaffDB.get_by_id()` 等函数原先 `conn = get_db()`
之后**从不 close()**。它俩是 **API 闸门的每次请求**都要走的身份复检路径
（`app.py` 的 `_require_operator_for_api_mutations` + `blueprints/_perm.py`
的 `current_operator()`，commit `1cbba00` 起）→ **每个 API 请求漏一个
sqlite 连接**。WAL 模式下临时库的 `-shm` 文件被占住 → 测试 teardown 的
`os.unlink()` 偶发 `WinError 32`。

现象：L3 跑出 `ERROR at teardown of test_replace_old_after_new_green`
（`PermissionError: [WinError 32] 另一个程序正在使用此文件`），
`tests/test_mobile_shipping_replace.py::client` fixture 的 `os.unlink(path)` 失败。

**排查这条花了 3 轮弯路，结论记下来**：

| 曾经的错误猜测 | 为什么不成立 |
|---|---|
| 「是本次改动引入的」 | 对照实验：父提交 `d68a67e` 在同条件下**同样报错** |
| 「是 `.env` 里的某个变量」 | 逐变量隔离：**无 `.env` 也报错**（第一轮对照时 `.env` 缺失让 `app.py` 拒绝启动，掩盖了现象） |
| 「是 `session_interface` 改动」 | 逐块还原 `app.py` 的每处改动：**全都报错** |

**真因**：`StaffDB.get_by_id()` 不关连接。修法：给 `StaffDB` 全部 5 个方法
（`create` / `get_by_id` / `get_active` / `get_all` / `update`）补 `try/finally: conn.close()`。

⚠️ **检测这种泄漏不能靠「数活着的连接对象」**：CPython 的引用计数会在函数
返回时立刻回收局部变量里的 `Connection`，实测「泄漏版」与「修复版」的
连接对象数**都是 0**、文件锁也都测不出差别 → 那样写的防复发测试**抓不到回归**
（我第一版就写错了，还原泄漏后测试仍 GREEN）。可靠判据是**直接断言
`close()` 被调用**（mock 计数，见 `tests/test_staff_crud.py::
test_staffdb_methods_close_their_connections`，还原泄漏即 RED）。

**教训**：**凡是自己 `get_db()` 开的连接，都要 `close()`** ——
`get_db()` 返回的是**裸连接**（不是 Flask 的 `g` 上下文连接），
不会自动回收。`models/` 与 `blueprints/` 里还有约 40 处同类函数待查
（`TaskDB` / `VehicleDB` / `TaskItemDB` 等，多数在低频路径）。

**行尾策略（2026-12-18 立，见踩坑点 16）**：本机是 Windows（`core.autocrlf=true`，
工作区 CRLF），而 `git diff --check` 把 blob 里的 CR 判成行尾空白 → L1 红灯。
三条配套：

| 手段 | 作用 |
|---|---|
| `.gitattributes` 的 `* text=auto` | **blob 一律 LF**，工作区仍按 `core.autocrlf` 落地（Windows 本机还是 CRLF，编辑器习惯不变） |
| `git -c core.whitespace=cr-at-eol diff --check` | L1 的 diff 卫生步：行尾的 CR 是行终止符的一部分，不算行尾空白。**不会掩盖双 CR**（`\r\r\n` 仍会被报出来） |
| `tools/check_line_endings.py` | 独立守门：**blob 里出现任何 CR** / **工作区出现双 CR** → 红灯。前者抓"归一漏了或绕过 filter 写 blob"，后者抓"脚本把已有 CRLF 又 replace 了一遍" |

⚠️ `text=auto` 只保证**新写入**的内容被归一；已入库的 CRLF blob 要 `git add --renormalize`
或手工重写才会干净（2026-12-18 已手工归一 `static/css/mobile.css` 全仓唯一一处）。
**新增/改写文本文件后请跑一遍 `python tools/check_line_endings.py`。**

**触发条件（三层不一样，别记成"都只是 push"）**：

| 层 | push `main` | `pull_request` | 手动 | 排除 |
|---|---|---|---|---|
| L1 / L2 | ✅ | ✅ | ✅ | — |
| L3 | ✅ | **❌ 永不接** | ✅ | `**.md` / `docs/**` 改动跳过 |

- **L3 绝不接 `pull_request`**：公开仓库的 self-hosted runner 一旦接 PR，任何 fork 提个 PR 就能在这台机器上执行任意代码。这条是安全底线，不是遗漏。
- 推到**非 main 分支不触发任何一层**（三个文件都是 `branches: [main]`），只能靠开 PR 或手动 `workflow_dispatch`。
- **三个 workflow 都带 `concurrency: group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true`**（2026-12-10 16:30 加）：连续 push 时旧的排队/在跑跑自动取消，状态是 `cancelled`（**不是红灯**）。理由：self-hosted 只有一台，不取消就是 15 分钟/次叠加，且旧 commit 的结论覆盖不了新代码。

**`pytest.ini`（2026-12-10 加）**：只有一行 `testpaths = tests`。作用：**仓库根裸跑 `pytest`** 时不会把 `scratchtools/`
里的一次性脚本当测试收集（`test_copy_paper_upload.py` 在 import 阶段就真上传 + `sys.exit(1)`，没这个文件裸跑直接
`INTERNALERROR> SystemExit: 1`，表现为 "no tests collected"）。**显式传参时 `testpaths` 不生效**（`pytest tests/`、
`pytest @tests/ci_manifest.txt` 行为不变，所以 L2/L3 不受影响）。

**L3 runner 运维（本机）**：
- 装在校 `C:\actions-runner`（v2.338.2）。注册：`config.cmd --unattended --url <repo> --token <token> --name gz-worklog-runner`。
- **标签必须保持默认** `self-hosted,Windows,X64`，别加 `--labels` / `--no-default-labels`，否则 `runs-on` 匹配不上。
- **当前实际常驻方式（2026-12-10 16:24 定，A 方案）**：计划任务 `WorklogL3Runner`，登录自启（AtLogOn Administrator，
  Interactive + Highest，`-ExecutionTimeLimit 0`），动作 = `cmd /c start "L3 Runner" /min powershell -NoLogo -NoExit -Command "Set-Location C:\actions-runner; .\run.cmd"`。
  进程树归 Task Scheduler 服务 → 不随终端/沙箱会话退出；**直接在沙箱里 `Start-Process` 开窗口是无效的**（同一 Job Object，会话结束连带回收）。
  验证：`Get-ScheduledTask WorklogL3Runner` 看 State、`gh api /repos/liuyongping99/worklog-app/actions/runners` 看 `status=online`。
  停：`Stop-ScheduledTask WorklogL3Runner` + 关掉那个最小化窗口。
- **换进程必见 `Runner connect error: Error: Conflict`**：旧 listener 被 kill 后 GitHub 侧会话要 ~73 s 才释放，期间新进程一直重试，等 1–2 分钟自愈（实测 08:24:42 报错 → 08:25:55 `Session created / Listening for Jobs`）。**别急着重开第二个**。
- **杀旧 runner 必须连带父 cmd**：`run.cmd` 内有 `:launch_helper` 重启循环（errorlevel=1 就 `goto` 重来），只杀 `Runner.Listener.exe` 会被立刻拉起 → 用 `taskkill /F /T /PID <run.cmd 的 cmd 父进程>`。
- 另一种常驻：`--runasservice` 装 Windows 服务（**必须带 `--windowslogonaccount "Administrator"`**，
  默认 NetworkService 读不到 `C:\Users\Administrator\...\Python312`、`.env`、模型缓存 → 全量会大面积 skip）。
- 结果文件持久化在 `C:\actions-runner\_l3_logs\latest.txt`（UTF-16LE）。`_work/_temp` 里的副本**每次 job 结束会被清理**。

⚠️ **L3 两个必踩的坑（都已踩过并修好，改 workflow 前先读）**：
1. **`shell:` 不能写 `pwsh`** —— 本机只有 PS 5.1（`C:\Windows\System32\WindowsPowerShell\v1.0\`），
   写 `pwsh` 会 `FileNotFoundException: pwsh: command not found`，第一步直接炸。用 `shell: powershell`。
2. **run: 脚本必须纯 ASCII** —— PS 5.1 把 runner 生成的无 BOM UTF-8 脚本按 ANSI 解码，中文必乱码。
   另：PS 5.1 的 `*>` 重定向写 **UTF-16LE 带 BOM**，`Get-Content` **不要**加 `-Encoding utf8`（会把 UTF-16 当 UTF-8 读，
   `^(FAILED|ERROR)` 正则失配 → 失败行写不进 annotation，只剩一句 "exit code 1"）。
3. **必须 scrub 沙箱环境**（见 [`docs/history/测试基线归零.md`](docs/history/测试基线归零.md) §42.4）：`Remove-Item Env:PYTHONPATH / NODE_OPTIONS / CODEBUDDY_SAFE_DELETE_BULK_GUARD`。
   runner 要是从被沙箱污染的 shell 启动的，会把守卫一路传进 pytest，凭空造出 16F+1E。
