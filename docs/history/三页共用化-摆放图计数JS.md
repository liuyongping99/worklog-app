> ⚠️ **历史快照 · 非现状事实源**：本文件所有数字、口径、文件清单均为当时实测，可能已漂移；现状以 [`CLAUDE.md`](../../CLAUDE.md) 与实际代码为准，本文只用于回答「当初为什么」。

# 三页共用化 · 第 1 层：摆放图计数 JS（2026-12-09）

> 2026-12-11 从 `CLAUDE.md` §41 逐字迁出，正文未改。
> 这是**已完成**的三页共用化记录；当前守门规则（`tests/test_placement_count_shared.py`）仍在，见 `CLAUDE.md`「库存业务现行口径」与测试文件。

## §41 三页共用化 · 第 1 层：摆放图计数 JS（2026-12-09）

**背景**：出货 / 入库 / 装柜 三页的「摆放图计数」原先是**两份**实现 ——
`static/js/placement_count.js`（744 行，出货+入库共用，API 前缀走 `window.PLACEMENT_API`）
与 `static/js/loading_placement_count.js`（768 行，装柜专用，API 前缀硬编码）。
两份归一化后相似度 81%，但已**各自演化**，在 4 个地方分叉。

### 41.1 合并前实测到的 4 处分叉

| # | 分叉点 | 出货/入库版 | 装柜版 | 后果 | 本轮处置 |
|---|---|---|---|---|---|
| 1 | API 前缀 | `window.PLACEMENT_API`（可配） | 硬编码 `/api/v1/loading-orders` | 装柜改 API 要动文件本身 | 统一走 `window.PLACEMENT_API`，三页都显式设置 |
| 2 | 散码入口显隐 | `currentHasLoose ? '' : 'none'` ✅ | `hl ? '' : 'none'` ❌ **逻辑反了** | 桶/令/张 类（无散码）装柜**反而显示**散码按钮 | 统一到出货/入库版的正确口径 → 装柜 bug 顺带修掉 |
| 3 | 期望值来源 | 前端 `parseRemark` 重算 | 读服务端 dataset | **前端口径与服务端不同**（见 41.2） | 统一读服务端 dataset → 出货/入库的徽章不再与服务端打架 |
| 4 | 弹框记录名 | 有 `fillRecordName()` | **没有** | 装柜弹框顶部记录名永远是「—」 | 公共模块带 `fillRecordName` → 装柜自动补上 |

### 41.2 分叉 3 背后的真问题：前端口径 ≠ 服务端口径

服务端真源（`_helpers.py`，三页统一调用）：
- `compute_placement_expected_zhi(remark, quantity, unit)` → 「支」= Σ「N支」(**不剥离乘法项**)；
  备注无支数且 unit ∈ {支,令,张,桶} → 用 quantity 兜底
- `parse_loose_yards(remark)` → 「散码」先抠掉「X支*Yy」/「Yy*X支」乘法项再累加

前端原实现（`parseRemark`）：
- 「支」：**整段剥掉乘法项** → 「105支*32y+37y」里的 **105 支也一起丢了**
- 「散码」：口径 ✅ 与后端一致
- **没有**「备注无支 → quantity 兜底」这条规则

→ 同一个备注，前端显示「备注无支」、服务端显示「✓ 支 105 = 备注 105」，**徽章打架**；
桶/令/张 类（备注不写支数）的行，前端永远拿不到期望值。

**本轮处置**：前端期望值**优先读服务端已算好的** dataset
（`.placement-record-block` 上的 `data-expected-zhi` / `data-has-zhi` /
`data-expected-sanma` / `data-has-sanma`，三页模板都渲染）；
该记录还没有 block 时（第一次上传摆放图）才用前端镜像规则兜底，
且镜像规则已改成与服务端一致（含 quantity 兜底 + **原始单位**判定 ——
`data-count-unit` 会把 'y'/'件' 映射成 '支'，而服务端 `is_countable_unit('y')=False`，
用计数单位判定会多兜底一次）。

### 41.3 本轮改动清单

- `static/js/placement_count.js`（744 → **805 行**）—— 改成三页公共模块
  - 新增 `readExpectedFromBlock()` / `computeExpectedZhi()` / `COUNTABLE_UNITS`
  - `parseRemark()` 的「支」口径对齐后端
  - API 前缀去掉「默认打出货端点」的兜底 → **漏配时可见失败(404)，而不是默默打到别的业务**
- `static/js/loading_placement_count.js` —— **已删除**（可恢复删除，mavis-trash）
- `templates/loading-orders.html` —— 改引公共文件 + 设 `window.PLACEMENT_API`
- `templates/shipping-records.html` —— 显式设 `window.PLACEMENT_API`
- `templates/inbound-records.html` —— 注释更新（本来就已设）
- `templates/_placement_count_modal.html` / `templates/_smart_add_modal.html` —— 注释更新
- `tests/test_placement_count_shared.py`（**新建**，23 条）—— 结构契约 + **前端口径 == 后端口径**逐案对照
- `tests/placement_expected_parity.js`（**新建**）—— 抽出前端解析函数与 Python 后端对拍
- `tests/test_placement_match_toggle.py` —— 原「装柜副本必须有同样修复」改成「旧副本必须已删除 + 公共那一份含该修复」

### 41.4 守门

`tests/test_placement_count_shared.py` 23 条：
- 三页引同一份 JS / 不引旧副本 / 旧副本文件已删除
- 三页都显式设 `window.PLACEMENT_API`，值与页面对应
- 公共 JS 里不硬编码任何业务前缀 + `node --check` 过
- 共用弹框 15 个必需 id 齐全 + 三页都 include 它
- 三页都渲染服务端期望值 dataset
- **口径对拍**：10 组 (备注, 数量, 单位) 案，前端 `parseRemark`+`computeExpectedZhi`
  的结果必须与 Python `_helpers.compute_placement_expected_zhi` / `parse_loose_yards` 完全一致
- `COUNTABLE_UNITS` 必须与后端 `_COUNTABLE_UNITS` 集合相同

### 41.5 后续（同一场共用化的第 2、3 层）

| 层 | 内容 | 量 | 风险 |
|---|---|---|---|
| 2 · 后端端点参数化 | 18 组端点对相似度 75–99%（`ocr-detail` 99%：82 行只差 3 处） | ≈599 行 | 中（业务规则有真差异，需逐个核对） |
| 3 · 模板内联 JS | 备注弹框 + 订单头 15 个同名函数 | ≈124 行/页（可省 ≈248 行） | 低 |

⚠️ **不该共用的**（产品口径，不是重复）：装柜不注入自适应提示词、
`is_no_ai_match` 的 400 拦截差异、各页 `mismatchIcon`/`invalidQtyIcon` 口径。
