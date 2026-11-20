# -*- coding: utf-8 -*-
"""更新三份文档：新建 11-18 日志、CLAUDE.md 快照日期、MEMORY.md 防错索引。
换行风格：CLAUDE.md / 日志 = LF；MEMORY.md = CRLF。
"""
import io

CLAUDE = r'D:\WORKLOG-APP\CLAUDE.md'
MEMORY = r'D:\WORKLOG-APP\.workbuddy\memory\MEMORY.md'
LOG = r'D:\WORKLOG-APP\.workbuddy\memory\2026-11-18.md'

# ---- 1. CLAUDE.md：条数快照日期 2026-11-17 -> 2026-11-18（条数不变 1668）----
with io.open(CLAUDE, encoding='utf-8', newline='') as f:
    s = f.read()
old = '`product` 表，2026-11-17 为 1,668 条'
new = '`product` 表，2026-11-18 为 1,668 条'
assert s.count(old) == 1, 'CLAUDE.md snapshot anchor count != 1: %d' % s.count(old)
s = s.replace(old, new, 1)
with io.open(CLAUDE, 'w', encoding='utf-8', newline='') as f:
    f.write(s)
print('CLAUDE.md snapshot date updated (1668 unchanged)')

# ---- 2. 新建 11-18 日志 ----
log = '''# 2026-11-18 工作日志

## 商品档案批量维护

### 拷贝纸(17) 按截图「清空后插入」15 条商品
- 分类：`拷贝纸`（`id=17` / `category_code=0107` / `parent_id=2` / 路径 商品→纸类→拷贝纸）；**先删原 15 条再插 15 条**（用户明确要求清空）。`product` 总数不变 1668，节点内 15→15。
- 备份：`D:\\BAK\\worklog_20261118_130937.db`（25,423,872 B）；FK=OFF 单事务 `DELETE 15 + INSERT 15`；旧 `product_id` 253..267 移除、新 1990..2004。
- 清单（截图行序 010701..010715 顺排）：品名 行1-11 `拷贝纸`、行12 `黑色拷贝纸`、行13 `印刷拷贝纸`、行14 `22克印刷棉纸`、行15 `单拷`。规格/型号与库内旧值有 **23 处差异**（按截图原样覆盖）：
  - 行1 规格/型号 `54*64*200`→`54*84*200`，库存 `362`→`3270`
  - 行2/3/5 型号 `98*88*`→`98*68*`；行6 规格 `104*74*380`→`104*74*400`
  - 行4/6/7/8/9 库存分别 `163→609`、`132→1280`、`NULL→840`、`NULL→180`、`NULL→2088`；行2/3 `NULL/146.999→600/307.999`
  - 行12 型号 `104*74*480g*17g`→`104*74*480张*17g`
- 基本单位：行1-12/14-15 `令`、行13 `张`；辅助单位对应 `1令`/`1张`。**8 行有数量**（3270/600/307.999/609/1280/840/180/2088），7 行 NULL。条码/售价(****)/成本价/换算率全 NULL，`status=1`。
- 识读硬证据：
  - 编号同截图点阵模板 15/15 全对（dice=1.0000），010701..010715 顺排。
  - ★**库存行7 是 `840` 不是 940**：首位双圈 8 点阵 19 墨 dice=1.0000（9 是单圈带尾）。★行1 规格 `54*84`（84 的 8 双圈 dice=1.0）、行2/3/5 型号 `98*68`（6 dice=1.0，非 88）。
  - 行3 库存 `307.999`：小数点 1px 单点定位，999 三位各自 dice=1.0000。
  - 基本单位「令/张」simsun 逐字 dice=1.0000；行12 型号 `张` = 弓+长两汉字格点阵。
  - 行15 品名 `单拷` 仅 2 字（墨迹组 2 个）；行13 规格 `68*98cm`、型号 `70*100cm`；行14 型号 `新秀丽`。
- 验证：备份基线/演练均复现悬空外键报错，FK=OFF 后预期 1668/cat17=15 一致；单事务 `deleted=15 / affected=15`；逐字段读回 **0 差异**；独立进程全库 diff：`product` ADDED=15 / REMOVED=15 / CHANGED=0（旧 253..267、新 1990..2004），`product_categories` 一行未动；编号 **1668/1668 唯一**、`integrity_check=ok`、FK 违规仍为既存 5 条、9 张关联表仅运行时数据微增（shipping_records 3589→3590 / shipping_images 8195→8196，非本操作）。
- 下游回填：**改善 5 组 / 变差 0 组**（shipping 44→58、inbound 11→14、loading 1→3 命中）—— `104*74*400`、`54*84*200` 等新规格反而是历史单据里的真实值，旧主数据规格才是错的，印证按截图覆盖正确。`product_units`(拷贝纸 id=26) 一行未动。
- 回滚：停 5050 → 用上述备份覆盖 `worklog.db` → 清 `-wal`/`-shm` → 重启。
- 脚本：`tools/_kaobeizhi_data.py` / `_precheck_kaobeizhi.py` / `_replace_kaobeizhi_from_image.py` / `_verify_kaobeizhi.py` / `_ocr_kaobeizhi{,2,3}.py`；证据图 `tools/_crops_20261118_kaobeizhi/`。

## 出货/入库/装柜 今日核心功能变化

> 13:10 拷贝纸(17) 15 条为纯 `product` 数据替换，三页模板 / 蓝图 / JS / schema 一行未动，功能变化为零。
'''
with io.open(LOG, 'w', encoding='utf-8', newline='') as f:
    f.write(log)
print('LOG created (LF):', LOG)

# ---- 3. MEMORY.md：防错索引追加一条（CRLF）----
with io.open(MEMORY, encoding='utf-8', newline='') as f:
    m = f.read()
needle = '- **规格分隔符 `#` vs `H` 必须点阵定死'
add = ('- **「清空后插入」= 同事务 DELETE+INSERT、product 总数不变（2026-11-18 拷贝纸批次）**：'
       '删除必须走「显式 product_id 清单 + category_id 双断言」，先断言节点内编号集合与目标完全一致'
       '（防误删额外行）；替换后下游按 (品名,规格) 文本回填**命中率可能上升** —— 新规格反而是历史单据真实值，'
       '别因「命中变了」就判为回归。`840 vs 940` / `54*84 vs 54*64` / `98*68 vs 98*88` 一律同截图数字模板逐格 dice=1.0000 定死。\r\n')
assert needle in m, 'MEMORY.md anchor missing'
assert '清空后插入' not in m, 'MEMORY.md already has this entry'
idx = m.index(needle)
# 插到该条所在段落之后（下一 \r\n\r\n 之后）
end = m.index('\r\n', m.index('\r\n', idx) + 2)
m = m[:end + 2] + add + m[end + 2:]
with io.open(MEMORY, 'w', encoding='utf-8', newline='') as f:
    f.write(m)
print('MEMORY.md anti-pitfall entry added (CRLF)')

# ---- 4. 换行风格自检 ----
for p, want in ((CLAUDE, 'LF'), (LOG, 'LF'), (MEMORY, 'CRLF')):
    b = open(p, 'rb').read()
    crlf = b.count(b'\r\n')
    lf = b.count(b'\n') - crlf
    ok = (lf == 0) if want == 'CRLF' else (crlf == 0)
    print('%s %-5s CRLF=%d LF-only=%d %s' % (p, want, crlf, lf, 'OK' if ok else '**MIXED**'))
