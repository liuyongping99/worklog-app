# -*- coding: utf-8 -*-
"""特殊用途胶批次：更新文档与日志，严格保持各文件原有换行风格。

CLAUDE.md / 日志 = 纯 LF；MEMORY.md = 纯 CRLF；本脚本自身写完后统一转 CRLF。
"""
import io
import os

ROOT = r'D:\WORKLOG-APP'
LOG = os.path.join(ROOT, '.workbuddy', 'memory', '2026-11-16.md')
MEM = os.path.join(ROOT, '.workbuddy', 'memory', 'MEMORY.md')

SECTION = '''## 特殊用途胶(52) 按截图插入 4 条商品（product 1596 → 1600）

- 分类：`id=52 / category_code=0319 / 特殊用途胶`，路径 `商品(1) → 胶粘类(4) → 特殊用途胶(52)`，插入前 0 条、无子分类、`0319` 前缀零占用。与库里 `id=19 / 0109 / 牛皮纸`（15 条）无关联，全程未触碰。
- 截图 1331×490，表头 + 4 行。**表格与牛皮胶截图同模板、整体左移 17px**：竖线重新实测 `154/199/281/442/599/739/834/935/1036/1159/1260/1321`，横线 `15/34/53/72/91/110`（表头 15..34，数据行 1..4）。ASCII 等宽 6px / 汉字 12px；墨迹判据 `R<120 & G<120 & B<175`（蓝色高亮行 2 不误判）。
- 入库清单（按图原样；**编号按行号乱序** `031901 / 031902 / 031904 / 031903`，未擅自排序）：

  | 行 | 编号 | 品名 | 规格 | 型号 | 基本单位 | 辅助单位 | 库存数量 | 辅助数量 |
  |---|---|---|---|---|---|---|---|---|
  | 1 | `031901` | PU胶 | `多正868HK` | NULL | 桶 | `1桶` | `2` | `2桶` |
  | 2 | `031902` | 处理剂 | `一哥7P水` | `3kg` | 桶 | `1桶` | NULL | NULL |
  | 3 | `031904` | 醋酸丁酯 | `20kg` | `塑料桶装` | 桶 | `1桶` | NULL | NULL |
  | 4 | `031903` | 多正488H | `15kg` | `五金贴PU专用胶` | NULL | NULL | NULL | NULL |

  行 1 型号、4 行基本条码墨迹投影全 0 → NULL；行 2/3/4 库存与辅助数量全 0 → 双 NULL（蓝色高亮行 2 无数量）；**行 4 基本单位 / 辅助单位亦全 0 → 双 NULL**（不是沿用上一行）。预设售价 4 行 `****` → NULL；`cost_price` / `conversion_rate` 亦 NULL，`status=1`。新 id `1918..1921`（按行号插入顺序 1918=031901、1919=031902、1920=031904、1921=031903）。
- ★ 识读关键点（硬证据 `tools/_ocr_teshu_grid.py` + 40x/60x 裁剪图 `tools/_crops_20261116_teshu/`）：
  - **编号 4/4 同截图模板 OCR 全对**，确认乱序 `031901 / 031902 / 031904 / 031903`；前缀与分类 code `0319` 二次佐证。
  - **同截图「同一字符互证」比整串 simsun 渲染更强**：编号列 simsun 单字符渲染把 `0→O`、`3→o`、`9→c` 全判错（ASCII 点阵字体差异），但同截图 0/1/2/3/4/9 模板逐格 OCR 24/24 全对；进一步用 dice=1.0000 互证定死 `多正868HK` 的 8/8、`多正488H` 的 8/8、两处 H、`PU胶` 与 `五金贴PU专用胶` 的 P/U、库存 2 与辅助数量 `2桶` 的 2（且与编号列 2 模板 1.0000）。
  - **行 4 型号是 `PU` 不是 `PV`**：整串重建 dice `PU=0.9892` vs `PV=0.9688`，且 P/U 两格与行 1 品名 `PU胶` 的 P/U 各自 dice=1.0000。⚠️ 但整串重建对第二字母会把 `F` 判得比 `P` 还高（0.9663 > 0.9624）—— ASCII 单字母仍必须靠同截图互证，不能只信整串 dice。
  - **行 2 规格 `一哥7P水`（★高争议，待用户确认）**：宽度 12+12+6+6+12=48 与 bbox `445..491` 吻合；第一个 ASCII 点阵 `(8,4)/11 墨点` = `####/...#/..#./..#./.#../.#../.#../.#..`（顶横 + 连续斜撇 + 竖到底，无问号孤立底点、无 J 底部左钩），与同格第二个字符 P 的 `(8,5)/17 墨点` 明显不同 → **不是 `PP`**；整串重建 `一哥7P水` 0.9624 > `一哥?P水` 0.9591 > `一哥JP水` 0.9236 > `一哥PP水` 0.9203。库内 `7P` 是既有环保型号代号（7P/15P/18P/21P）。**按点阵原样写 7，不擅自改成 PP**。
  - **基本单位是 `桶`**（缩略图极易误读成「辆」），辅助单位 `1桶`；行 1 内在算术 `2 桶 × 1桶/桶 = 2桶` == 辅助数量 `2桶` ✓。各串宽度自检（54/48/24/24/18/48/84）与墨迹 bbox 全吻合。
  - **蓝色高亮（行 2）不是唯一有数量的行**：本次反过来——蓝色行 2 无数量，白色行 1 才有 `2 / 2桶`。逐格墨迹投影是唯一判据。
- 安全链（SOP 六步）：只读预检 `_precheck_teshuyongjiao.py`（0319 零占用、基线 1596 / cat52=0、结构断言含乱序编号清单/双 NULL 单位/算术自检/字节）→ WAL 在线备份 `D:\\BAK\\worklog_20261116_182915.db` → 备份内存副本演练（FK=ON 复现 `no such table: main.product_weight_categories`，FK=OFF 预期 1600 / cat52=4 通过）→ `PRAGMA foreign_keys=OFF` + `BEGIN IMMEDIATE` 单事务（节点 `(52,特殊用途胶,0319,4,3)` 断言 + 4 编号不存在 + 基线断言）→ 逐字段读回零差异（含 model NULL、行 4 单位双 NULL、4 个恒 NULL 列、spec/model 全字段字节）→ 独立进程复核。
- 复核 `_verify_teshuyongjiao.py`：`product` diff `ADDED=4 (1918..1921) / REMOVED=0 / CHANGED=0`，`product_categories` 一行未动；`cat52=4`、`0319%` 4 行、编号 **1600/1600 唯一**、`integrity_check=ok`、FK 违规既存 5 条、九张关联表行数全一致、5050 双页探活 200（跳 `/login` 属既知）。
- 下游：三页历史单据按 `PU胶/处理剂/醋酸丁酯/多正/一哥/五金贴` 检索共 31/21/12 行，插入前命中 21/15/9、现在仍是 21/15/9；全库按「品名+规格」分组比对 **改善 0 组 / 变差 0 组**。`product_units` 无相关配置，一行未改。
- 本轮**代码零改动**：只写 `tools/` 下脚本与裁剪目录、文档日志；三页模板 / 蓝图 / JS / schema 一行未动；既存未修三项照旧。
- 新增文件：`tools/_teshuyongjiao_data.py`、`_precheck_teshuyongjiao.py`、`_insert_teshuyongjiao_from_image.py`、`_verify_teshuyongjiao.py`、`_ocr_teshu_grid.py`、`_teshuyongjiao_backup_path.txt`（+ `tools/_crops_20261116_teshu/`）；改动 `CLAUDE.md`（条数快照 1,596 → 1,600）、本日志、`MEMORY.md`。
- **回滚**：停 5050 → 用 `D:\\BAK\\worklog_20261116_182915.db` 覆盖 `worklog.db` → 清 `-wal`/`-shm` → 重启。

'''

MEM_BULLET = (
    '- **同一字符互证 > 整串渲染（2026-11-16 特殊用途胶批次）**：截图 ASCII 是点阵字体，'
    '`simsun.ttc size=12` 单字符渲染会把 `0→O`、`3→o`、`9→c` 全判错（编号 24 格无一正确），'
    '但**同截图编号列 0/1/2/3/4/9 模板逐格 OCR 24/24 全对**；'
    '再把不同单元格两两算 dice=1.0000 可定死重复字符（8/8、H/H、P/U 与 `PU胶`、库存 2 与 `2桶`）。'
    '整串重建适合判汉字串的两个字母（PU vs PV：0.9892 vs 0.9688），'
    '**但不能判单个 ASCII**（`一哥7F水` dice 竟高于 `一哥7P水`）。'
    '**`桶` 在缩略图极易看成 `辆`**，必须放大定死；'
    '**蓝色高亮行不等于有数量的行**（该批蓝色行 2 无数量、白色行 1 才有 2/2桶）。'
    '末行基本单位/辅助单位墨迹全 0 时写双 NULL，别沿用上一行。'
    '争议字符按点阵原样写并列待确认（`一哥7P水` 的 7 非 P/J/?，未擅自改成 `PP水`）。\r\n'
)


def replace_once(text, old, new, label):
    n = text.count(old)
    if n != 1:
        raise SystemExit('ABORT %s: expected 1 occurrence, got %d' % (label, n))
    return text.replace(old, new, 1)


# ---- 1. 日志：在「今日核心功能变化」节之前插入新节 ---------------------------
raw = open(LOG, 'rb').read().decode('utf-8')
assert '\r\n' not in raw, 'ABORT: daily log is not pure LF'
marker = '## 出货/入库/装柜 今日核心功能变化\n'
raw = replace_once(raw, marker, SECTION + marker, 'log-marker')
raw = replace_once(raw, '牛皮胶 3 条，均为纯增量插入',
                   '牛皮胶 3 条、特殊用途胶 4 条，均为纯增量插入', 'log-batch-list')
raw = replace_once(raw, '文具胶、美纹纸与牛皮胶因三页历史单据无同名行，回填变化亦为零',
                   '文具胶、美纹纸、牛皮胶与特殊用途胶因三页历史单据无同名（品名+规格）行，回填变化亦为零',
                   'log-downstream')
open(LOG, 'wb').write(raw.encode('utf-8'))
print('LOG updated | bytes =', os.path.getsize(LOG))

# ---- 2. MEMORY.md：在「## 用户偏好」之前追加一条防错索引 ---------------------
mraw = open(MEM, 'rb').read().decode('utf-8')
assert '\r\n' in mraw and mraw.replace('\r\n', '').find('\n') == -1, 'ABORT: MEMORY.md not pure CRLF'
mraw = replace_once(mraw, '\r\n## 用户偏好\r\n',
                    '\r\n' + MEM_BULLET + '\r\n## 用户偏好\r\n', 'mem-marker')
open(MEM, 'wb').write(mraw.encode('utf-8'))
print('MEMORY.md updated | bytes =', os.path.getsize(MEM))

# ---- 3. 本批新脚本统一 CRLF（项目约定） ------------------------------------
NEW_SCRIPTS = [
    '_teshuyongjiao_data.py', '_precheck_teshuyongjiao.py',
    '_insert_teshuyongjiao_from_image.py', '_verify_teshuyongjiao.py',
    '_ocr_teshu_grid.py', '_update_docs_teshuyongjiao.py',
]
for name in NEW_SCRIPTS:
    p = os.path.join(ROOT, 'tools', name)
    b = open(p, 'rb').read().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
    open(p, 'wb').write(b)
    print('  CRLF normalized:', name, len(b), 'bytes')

# ---- 4. 换行风格自检 -------------------------------------------------------
for p in [os.path.join(ROOT, 'CLAUDE.md'), LOG, MEM]:
    b = open(p, 'rb').read()
    crlf = b.count(b'\r\n')
    lf = b.count(b'\n') - crlf
    print('STYLE', os.path.basename(p), 'CRLF=%d LF-only=%d' % (crlf, lf))
print('DOCS DONE')
