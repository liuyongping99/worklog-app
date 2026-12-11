# 丰源工作台 · 长期规划（2026-06-08 拍板）

> **来源**：本文件正文于 2026-12-10 从 `CLAUDE.md` 同名章节**原样迁出**，逐字未改；
> 唯一改动是三个小标题由 `###` 提为 `##`（原在 H2 下，迁到 H1 文件后需提一级）。
> 索引入口见 `CLAUDE.md`「长期规划」节。

**核心方向**：把出货/入库/装柜从「事后记账系统」升级为「送货流程的实时管控 + 证据链」。

## 当前进度

**阶段 1：商品库完善** ✅ 基本完成

- `product` 表从 0 行 → 1,287 行
- `product_units` 从 67 → 81 条
- `product_categories` 从 186 → 205 条
- `piece_conversions` 件数换算规则 16 条

**阶段 2：AI 验数 + 校对** ✅ 已完成

- OCR 引擎（Moonshot/PaddleOCR/DeepSeek，后扩到五引擎）+ 汇总行安全网
- 出货明细行标签 OCR 匹配（PaddleOCR + DeepSeek COMPARE_PROMPT）
- AI 比对 reason + human_verified 人工确认
- 辅助单位提示 + 备注 mismatch 红/粉行

**阶段 2.5：OCR + 移动端 + 语音录入 + 独立点数（2026-08 上线）** ✅ 已完成

- 行级图片 OCR pipeline 共享层（`ocr_pipeline.RecordImageProcessor`）：出货/入库/装柜三套共用
- 移动端当天出货/入库/装柜（`/m/*`，免登录）—— 微信里点链接即用
- 语音录入（百度语音 / LLM / 本地 fuzzy 三档），出货页直接弹框录入
- 出货 YPP 规则冲突核查页（`/shipping-ypp-review`），全表扫描 + focus 跳转高亮
- 独立点数工具（`/tools/point-count/`，会话+拍照+标记+导出 CSV）
- OCR 糊图标记 / 重 OCR / 行级图片 rotate_deg / 整体图 source_tag
- OCR 标签退化预处理（kind: form_nolines / glare / redstamp 三档）
- 分类提示词管理页 + OCR 事件审计页（`/audit/ocr-events`）

**阶段 2.7：OCR 引擎扩容 + 非 OCR 类目隔离（2026-09/10）** ✅ 已完成

- `minimax` 引擎（2026-09-17）：DeepSeek 截断自动 fallback
- `paddleocr_minimax` 复合引擎（2026-10-04）：PaddleOCR 抽字 → MiniMax 结构化 → 失败降级 DeepSeek；前端 `_smart_add_modal.html` 默认选项
- redstamp 预处理四遍 OCR（原图 / 擦除 / 锐化 / **灰度**，2026-10-07）+ `_REDSTAMP_VARIANTS` 扩容至 9 条 + `tools/_audit_redstamp_coverage.py` 覆盖率审计
- `_is_no_ai_match_item`（2026-10-04 新增 / 2026-10-08 合并 `_is_copy_paper_item`）：拷贝纸 / 日本纸 / 快巴纸 / 腊光纸（0105–0108）跳过行级 AI 比对，后端硬拦截 + 整单 ai-match 过滤 + PC/移动端按钮守卫；标签图成为这批品类的唯一图片入口
- placement 按钮 / ✓点数徽章显示条件由商品分类改为计量单位（桶/张/令/支 hint），三页对齐（2026-09-30）

**阶段 2.6：placement 三页对齐 + 拷贝纸重构（2026-09 上线）** ✅ 已完成

- placement 期望值兜底 `compute_placement_expected_zhi`（`unit='支'` + 备注无支数 → 用 quantity 核对）
- 入库补全 12 个 placement 端点 + 移植交互式清点弹框 → **三页点数能力齐平**
- 三页统一 `/unload`（卸货取负），早期"仅装柜有"的说法作废
- 拷贝纸/日本纸 行级双按钮；标签图迁入 `shipping_images(source='copy_paper_label')`，专表 `copy_paper_images` 废弃
- 移动端 `shipping-order` 同步 copy-paper 富化；入库/装柜移动端详情页 `mobile_inbound_detail.js` / `mobile_loading_detail.js`
- 环境迁移：项目根目录 `C:\Users\Administrator\worklog-app` → `D:\WORKLOG-APP`，4858 行图片绝对路径已改写（见"踩坑点 9"）

**阶段 3：任务流 M1** ✅ 基本完成

- 7 态状态机 + 证据闸门 + 权限系统
- 人员档案（6 种角色）+ 车辆档案
- 登录闸门（选身份，无密码）
- 打码抢单池占位（M2 接）

**阶段 4：多人化 + 权限** 🚧 M1 已做准备

- 身份选择登录（无密码）→ 登录闸门 → 权限枚举
- 架构已预留密码升级路径（`login_name` / `password_hash` 字段已存在但未启用）
- **移动端形态已落地（2026-08-09 起 `mobile_shipping.py` + 入库/装柜内部 `/m/*` 路由上线）**：当前走「微信浏览器」路径；WebView 套壳为长期规划
  - **近期（先落地）**：同一套 Flask 网页 + 现有响应式（`viewport` + `@media`），微信里直接开 URL 即用。零资质、零上架、发链接即用。
    - 拍照上传 OCR：原生 `<input type=file accept="image/*" capture="camera">` 即可在微信调起相机；如需「从微信聊天选图」再上 JSSDK `wx.chooseImage`（需公众号 AppID/AppSecret + 配 JS 安全域名 + 后端签名）。
    - 注意：iOS 微信原生 file 拍照会存入系统相册；JSSDK 拍照留在微信沙盒不污染个人相册。Android 行为随微信/X5 版本波动，以真机实测为准。
  - **长期（择机）**：WebView 套壳——安卓 Capacitor 打包 APK / Mac Tauri 打包 .dmg，壳内 WebView 指向本服务器 URL（方案 A：网页资源远端加载，壳几乎不更新，业务变动全在服务器改）。
    - 目的：拥有自己的 App 图标 + 调用更多原生能力（蓝牙打印、离线、推送等）；**不是为了"省上架"**——省上架是「直接分发」的副产品，套壳本身不豁免商店审核。
    - 发布：安卓直接发 APK 绕过 Play 审核；Mac 发 .dmg 需 Developer ID 签名 + 公证（跳过 App Store 人工审核，但公证不可省，否则弹「无法验证开发者」）。
    - 触发条件：当微信限制卡脖子（蓝牙/离线/推送/深度相册）时再实施；届时网页代码一行不改，仅外面包一层壳。
  - **关键判断**：微信浏览器 = 借微信的 WebView 壳（受微信约束）；套壳 = 自己的 App（不受微信限）。两者复用同一套网页，套壳时无需重写业务代码。

## 已落地的"司机端预备工作"

- [x] 任务流状态机（7 态推进 + 证据链拍照）
- [x] 权限模型（6 角色 × 13 动作）
- [x] 登录闸门 + session 身份
- [x] 司机退单 / 任务作废 / 整单退回
- [x] 人员/车辆档案管理
- [x] 三套订单辅助单位提示 + mismatch

## 给建议时的原则

- 单人能放宽的（无认证、外网风险）也要为多人用做铺垫，但**不要立刻上**重型的多用户架构
- 业务便利性（效率/防错）和工程性（架构/复用/可扩展）两手都兼顾
- 端起来（落地可用）优先于完美设计——快速出能跑的小工具，远胜长期空想
