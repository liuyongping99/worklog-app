import io

p = r'D:\WORKLOG-APP\.workbuddy\memory\MEMORY.md'
text = """# 丰源工作台 — 项目记忆

> 详细技术事实沉在 `CLAUDE.md` 与 `.workbuddy/memory/YYYY-MM-DD.md` 逐日日志；本文件只留跨会话硬约定，批次级证据不要堆进来。

## 坐标

根 `D:\\WORKLOG-APP`（由 C:\\Users\\Administrator\\worklog-app 迁入）；Flask 跑 http://127.0.0.1:5050；单库 `worklog.db`(WAL)。Python 3.12 = `C:\\Users\\Administrator\\AppData\\Local\\Programs\\Python\\Python312\\python.exe`。换盘符走 `tools/migrate_paths.py`（dry-run→`--apply`）+ `verify_paths_after_move.py`；文档对账 `tools/_audit_claude_md.py`。

## 硬规则

1. DB 破坏性操作前先备份到 `D:\\BAK\\worklog_YYYYMMDD_HHmm.db`；批量删先 `SELECT id` 再 `DELETE ... WHERE id IN (...)`，禁 `LIKE '%xx%'` 模糊删（曾误丢 3 天数据）。删文件用 `mavis-trash`，不用 `Remove-Item -Force`。
2. 代码 CRLF；PowerShell 跑 Python 带 `-X utf8`；中文脚本先落文件再执行；模块名避开 `aux`/`con`/`prn`/`nul`；Moonshot kimi-k2.6 锁 `temperature=1`。
3. 批量维护 `product` 四步：**WAL 备份 → 备份内存副本演练 → 显式清单+断言事务 → 独立进程复核**，缺一不可；口径分歧先让用户拍板。SOP 见 `CLAUDE.md` 末「商品档案批量维护 SOP」，骨架 `tools/_insert_*_from_image.py`。「清空后插入」= 同事务 DELETE+INSERT（显式 id 清单 + category_id 双断言），总数不变；下游按 (品名,规格) 回填命中可能**上升**——新规格才是历史真实值，别判成回归。
4. 库存 A 档唯一口径 = `docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md` §3.9(v3.1)。要点：`balance_after`+余额可重算（容差 `1e-6`）、单一连接 `BEGIN IMMEDIATE`、流水只追加（禁用 `INSERT OR REPLACE`，REPLACE 无声绕过触发器）、`occurred_at` 取订单 date、盘点 `as_of`、已过账不可解锁、改账注入 `operator_id`、重启用走盘点/归零；**触发器只做守卫 `RAISE(ABORT)`，禁承载业务计算**。阶段 1.5 已落地；A2 `conn=None` 属阶段 3 未做。成本 V1 只数量账，`unit_cost`/`amount` 已预留不写，**V2 缺口清单不展开/不列待办**（11-16 拍板）。

## 易忘的坑

- `*_images.file_path` 存绝对路径：渲染靠 `get_relative_path()`，删除走 `realpath` 白名单 → 路径不对会**静默拒绝删除**；换盘符必须改 DB 并同时验显示+删除。
- YPP：`product_units.yards_per_piece` 存 ×100（36.5→3650），消费方 `/100.0`；**不能按 `unit` 分流**（`unit='支'` 实为码数的行真实存在），判定只有 `is_usingyardforcounting=1` + 备注有「支」。红牌是显示态不落库，与 `verified_warnings` rule_id 体系无关。
- mismatch **不落库**：列表页现算；`_helpers.annotate_import_validation()` → batch 响应体，前端 `readImportFlags()` 服务端优先。验证三件套 `tools/verify_import_validation.py` / `_http.py` / `_js.js`。
- 改 `CLAUDE.md`：`Edit` 的 `old_string` 覆盖相邻段落时必须一起带上替换文本，否则静默丢失（10-09 事故）；改完跑 `tools/audit_claude_md_section_f.py`。用户说「没看到」= 真不在了，先 grep 核对。
- 外部 AI = 5 引擎（`moonshot`/`paddleocr`/`deepseek`/`minimax`/`paddleocr_minimax`，前端默认复合）+ 1 语音（**百度语音不在 `_VALID_ENGINES`**，但为第一档；降级 百度→DeepSeek→fuzzy）；4 云服务全走 `openai` SDK。
- placement 三页端点同构、主键隔离；计数点在**图片表**（`is_unload`/`manual_count`/`loose_count`/`mark_scale`/`circles`），测端点必传 `record_pk`/`order_pk`。入库页无 `/re-ocr`、无 copy-paper 上传端点。
- `product` 悬空 FK：`weight_category_id` 指向已 DROP 的 `product_weight_categories` → FK=ON 下任何 product INSERT/DELETE 都报错（页面新增/删除商品坏），纯 UPDATE 不报错；维护统一 `PRAGMA foreign_keys=OFF` 一次性连接。未修。`staff` 49 行多为测试残留。外部台账 ID 位数/库存/脱敏与库内不同，对不上先查删前是否存在。
- **截图识读总纲**：分块放大 + 墨迹投影 + 同截图编号列 0-9 点阵模板逐格 `dice=1.0000` 定死；**整串 simsun 渲染对 ASCII 有 ~1px 宽差，只差一位必误判**（`840/940`、`180/152`、`#/H`）；同图字符互证 > 整串渲染（`#` vs `H` dice 仅 0.68）。坑：编号前缀位数单格 30x 定死（`0305`≠`0306`）、`category_code` 佐证；**编号常按行乱序**（`031137`/`060326`/`032002`），整列 OCR 后按**集合**写，不按行号；蓝色高亮只是选中态，**不代表有数量**，数量列逐行墨迹投影 + `stock == int(auxqty[0])` 自检；库存可为小数（`0.25` 点号 1px）、空单元格写 NULL 别沿用上一行；全/半角括号按像素簇宽度定；型号可只有一位/尺寸串/与规格不一致，按图原样不擅自补字；规格可非递增；用算术关系自检并逐字段读回。
- 明细表增删列：表头/服务端行/JS 三处同步 → grep `tds[n]`/`nth-child` 偏移 → 共享弹窗按 `th.product-code-col` 自适应 → 测试重写 + jsdom 验 td 数。新行 `created_at` 走 UTC DDL，与 `models/_init.py` localtime 不一致，别改。

## 用户偏好

- **15P/21P 永不单独建档**（11-16 拍板）：纸质标签系列号，只作 OCR「环保」等价词；`strip_7p` 保留；`COMPARE_PROMPT` 的等价词**绝不能删**。
- 单人业务+工具维护，端起来优先于完美设计；演进：商品库✅→AI验数✅→OCR/移动/语音/点数✅→任务流M1✅→placement三页+拷贝纸✅→打码M2→司机端→多人化权限。
- 移动端短期微信浏览器（`/m/*` 免登录），长期 WebView 壳（微信限制卡脖子时）。
- UI 改动先 mockup 再落地，先在 `/shipping-records`、`/loading-orders` 试；要求可验证证据（git log/mtime/实测），不接受估算；源头与 API/DB 口径一致，下游不靠换算弥补。
- AI 自报完成后常被追问「检查下，是否改好」→ 主动做完整状态复核，明示完成/部分/未完成。
- OpenCV 圆柱检测仅作尺寸提示，不限制点击命中区。
- 每日工作后在 `.workbuddy/memory/YYYY-MM-DD.md` 追加三页「核心功能变化」节。
"""

with io.open(p, 'w', encoding='utf-8', newline='') as f:
    f.write(text.replace('\n', '\r\n'))
b = open(p, 'rb').read()
print('MEMORY.md:', len(b), 'bytes,', len(b.decode('utf-8')), 'chars, CRLF', b.count(b'\r\n'), 'LF-only', b.count(b'\n') - b.count(b'\r\n'))
