# -*- coding: utf-8 -*-
"""文档/日志更新：A级大度灰板(101) 清空后插入 18 条。按各自换行风格写。"""
import io

# ---- 1. 11-18 日志：在 ### 拷贝纸 之前插入本批（最新在前）----
p = r'D:\WORKLOG-APP\.workbuddy\memory\2026-11-18.md'
s = io.open(p, encoding='utf-8', newline='').read()
anchor = '### 拷贝纸(17) 按截图「清空后插入」15 条商品'
assert s.count(anchor) == 1, 'log anchor missing'
block = (
    '### A级大度灰板(101) 按截图「清空后插入」18 条商品\n'
    '- 分类：`A级大度灰板`（`id=101` / `category_code=010104` / `parent_id=11` / level 4 / '
    '路径 商品→纸类→灰板类→A级大度灰板）；**先删原 18 条再插 18 条**（用户明确要求清空）。'
    '`product` 总数不变 1668，节点内 18→18。删前旧 id `50..66 + 1232`（编号 01010401..01010418），'
    '新 id `2005..2022`。\n'
    '- 清单（截图行序）：编号**乱序**——行11=`01010418`、行13=`01010419`，其余 `01010402..01010417` 顺排；'
    '删掉 `01010401`(A级正度 210G（787*840）)，新增 `01010419`(绿精灵 特规 足800（948*1092）)。\n'
    '- 品名：行1-8/14-18 `A级大度`、行9-13 `绿精灵 特规`（HC 后一个半角空格这里无，是「绿精灵 特规」）；'
    '基本单位全 `张`、辅助单位全 `1张`。\n'
    '- **8 行有数量**：01010402=2037、01010404=2250、01010405=3250、01010406=3500、01010407=2291、'
    '01010409=3841、01010413=4050、01010414=6250；其余 10 行 NULL。条码/售价(****)/成本价/换算率全 NULL，`status=1`。\n'
    '- 与库内旧值差异（按截图覆盖）：01010402 `176→2037`、01010405 `3250→3500`、01010406 `1750→2291`、'
    '01010407 `2300→2291`、01010409 `1192→3841`、01010413 `1250→4050`、01010414 `NULL→6250`'
    '（均含对应辅助数量 `N张`）。\n'
    '- 识读硬证据：编号后两位 x=285/291 逐格点阵 OCR 18/18 dice=1.0（定死乱序 018/019）；'
    '型号列 17/17 自洽、库存列 8/8 自洽（x=649/1086 + 6j）；行5 是 `3500` 非 3850、行8 是 `3841` 非 3641 '
    '（逐位点阵 dice=1.0）；规格/型号括号**全角（）**（SCREEN 39px 与 simsun「足800（」39px 完全一致，'
    '半角 36px）；基本单位「张」的弓字旁点阵下像数字 5，非「5张/15张」。\n'
    '- SOP 六步：只读预检（删前 id 清单 + 编号集合双断言）→ WAL 备份 '
    '`D:\\BAK\\worklog_20261118_135241.db`（25,620,480 B）→ 内存副本演练（FK=ON 复现悬空外键报错）→ '
    'FK=OFF 单事务 `DELETE 18 + INSERT 18` → 逐字段读回 **0 差异** → 独立进程全库 diff '
    '`ADDED=18 / REMOVED=18 / CHANGED=0`，`product_categories` 一行未动。编号 1668/1668 唯一、'
    '`integrity_check=ok`、FK 违规仍为既存 5 条、九张关联表行数一致（shipping_images +1 为运行时写入）、'
    '下游三页命中 21/21/6 → 21/21/6（改善 0 组/变差 0 组，本批只改库存不改规格文本）、5050 双页探活 200。\n'
    '- 三页模板/蓝图/JS/schema 一行未动，今日三页功能变化为零。\n\n'
)
assert 'A级大度灰板(101) 按截图' not in s
s = s.replace(anchor, block + anchor, 1)
io.open(p, 'w', encoding='utf-8', newline='').write(s)
print('LOG updated')

# ---- 2. 三页章节补零变化说明 ----
s = io.open(p, encoding='utf-8', newline='').read()
anchor2 = '## 出货/入库/装柜 今日核心功能变化'
assert s.count(anchor2) == 1
if 'A级大度灰板(101) 18 条' not in s:
    add = ('> 13:52 A级大度灰板(101) 18 条为纯 `product` 数据增量（清空后插入），'
           '三页模板 / 蓝图 / JS / schema 一行未动，功能变化为零。\n\n')
    idx = s.index(anchor2) + len(anchor2)
    # 插到标题后空行之后
    nl = s.index('\n', idx) + 1
    s = s[:nl] + '\n' + add + s[nl:].lstrip('\n')
    io.open(p, 'w', encoding='utf-8', newline='').write(s)
    print('LOG three-page section updated')

# ---- 3. MEMORY.md 防错索引追加（纯 CRLF）----
p3 = r'D:\WORKLOG-APP\.workbuddy\memory\MEMORY.md'
m = io.open(p3, encoding='utf-8', newline='').read()
needle = '- **截图识读总纲**'
assert needle in m, 'MEMORY anchor missing'
if '清空后插入' in m and '编号集合位移' in m:
    print('MEMORY already has entry, skip')
else:
    # 在「清空后插入」那条（硬规则 3 内）补一句编号集合位移
    old = '「清空后插入」= 同事务 DELETE+INSERT（显式 id 清单 + category_id 双断言），总数不变；下游按 (品名,规格) 回填命中可能**上升**——新规格才是历史真实值，别判成回归。'
    new = ('「清空后插入」= 同事务 DELETE+INSERT（显式 id 清单 + category_id 双断言），总数不变；下游按 (品名,规格) 回填命中可能**上升**——新规格才是历史真实值，别判成回归。'
           '**编号集合也可能位移**（A级大度灰板 11-18：删 01010401..18、插 01010402..19，去掉一个旧号新增一个新号），'
           '删前必须按「节点内编号集合 == 显式 id 清单」双断言，截图编号常乱序（行11=018/行13=019）用同图模板定死。')
    assert old in m, 'MEMORY old text not found'
    m = m.replace(old, new, 1)
    io.open(p3, 'w', encoding='utf-8', newline='').write(m)
    print('MEMORY updated')

# ---- 4. 换行风格确认 ----
for f in ['CLAUDE.md', r'.workbuddy/memory/MEMORY.md', r'.workbuddy/memory/2026-11-18.md']:
    b = open(r'D:\WORKLOG-APP\\' + f.replace('\\', '/'), 'rb').read()
    crlf = b.count(b'\r\n'); lf = b.count(b'\n') - crlf
    print(f, 'CRLF', crlf, 'LF-only', lf)
