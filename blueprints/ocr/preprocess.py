# -*- coding: utf-8 -*-
"""OCR 图像预处理层：退化类型路由 + 反光/红章抑制 + 表单分行 + 灰度/锐化。

从 blueprints/ocr_engine.py 拆出（2026-12-10，拆分第 2 步）。
blueprints/ocr_engine.py 保留为兼容门面并 re-export 本模块的全部符号 ——
引擎内部调用与现有 patch('blueprints.ocr_engine._suppress_glare') 均走门面，
契约测试 tests/test_ocr_engine_facade_contract.py 锁住这一行为。
"""
import logging
import re
from typing import Optional

import numpy as np

logger = logging.getLogger('ocr.engine')

# cv2 / PIL 在函数内部延迟 import，与原文件行为一致。

_COLOR_CHARS = ('黑', '白', '红', '蓝', '黄', '灰', '绿', '紫', '棕')

def _detect_bg_color_from_np(img_np):
    """D5 改进 (2026-08-19): 4 角采样判别塑料布色, 行为与 _helpers.detect_bg_color 对齐。

    原算法按 blue_diff (B-R) 阈值判别浅蓝/深蓝塑料, 但 blue_diff 对深蓝塑料
    也 ≥20 (深蓝 R≈40 B≈80, B-R=40), 导致深蓝塑料包裹的黑磅布三文治被误判为
    white, 进而污染 OCR 文本 (v2.6.1 _apply_bg_color_prefix 已移除)。

    新算法 (2026-08-19): 4 角采样 + 取 min, 阈值与 _helpers.detect_bg_color 一致:
        - min < 70  -> 'black'  (任一角为深色塑料即偏黑)
        - min > 100 -> 'white'  (4 角都浅才认白, 避免单角反光误判)
        - 70-100    -> None     (中性灰, 放弃推断)

    Args:
        img_np: numpy RGB 数组 (H, W, 3) uint8。
    Returns:
        'black', 'white' 或 None。
    """
    try:
        if img_np is None or img_np.ndim != 3 or img_np.shape[2] < 3:
            return None
        h, w = img_np.shape[:2]
        if h < 8 or w < 8:
            return None
        # 4 角采样: 边长 1/8 的矩形, 避开中心标签
        size_x = max(8, w // 8)
        size_y = max(8, h // 8)
        corners = [
            (0, 0, size_x, size_y),
            (w - size_x, 0, w, size_y),
            (0, h - size_y, size_x, h),
            (w - size_x, h - size_y, w, h),
        ]
        grays = []
        for x0, y0, x1, y1 in corners:
            tile = img_np[y0:y1, x0:x1]
            R = float(tile[..., 0].mean())
            G = float(tile[..., 1].mean())
            B = float(tile[..., 2].mean())
            grays.append(0.299 * R + 0.587 * G + 0.114 * B)
        # 取最暗角 (任一角深即偏 black)
        dark = min(grays)
        if dark < 70:
            return 'black'
        if dark > 100:
            return 'white'
        return None
    except Exception:
        return None

_FORM_ROWS = 4

_FORM_TEXT_PROJ_COEF = 0.05

KIND_FORM_NOLINES = 'form_nolines'   # 磅布三文治等:无表格线表单 → 分行 OCR

KIND_GLARE = 'glare'                 # 无纺布:透明膜反光 → 反光抑制

KIND_REDSTAMP = 'redstamp'           # 杂胶/纯胶:红章污染 → 红章掩膜+擦除

_FORM_NOLINES_VARIANTS = frozenset({
    '白磅布三文治', '黑磅布三文治', 'B级磅布三文治', 'B级 磅布三文治',
    # 【2026-12-14】磅布三文治两族已由 pangbu_family() 先行分流(见下方常量区),
    # 本集合对这三个名字已是冗余保险(保留以防 family 判定被绕过)。原 'B级 磅布三文治'
    # 带空格写法与真实品名 'B级磅布三文治' 不匹配,只能靠品类码兜底 —— 两种写法都留。
    # '磅布三文治' 已移除:它是其他变体的公共子串,
    # 会误中「环保磅布三文治」(有表格线标签,不走 form_nolines 分行 OCR)
    # 【2026-12-14】'7P环保磅布三文治' 已移除,改走 redstamp(整图)。
    # 原假设「7P 是无表格线标签」与实测不符:3 张真实图(img 2198/2203/2337)
    # 全是带外框+横线+竖分隔线的横版表格。分行 OCR 实测 0/3 读不出厚度
    # (「厚度：1」截断),整图 3/3 正确。移出后经「环保磅布三文治」子串
    # 命中 _REDSTAMP_VARIANTS → 图像红章确认(有章擦除/无章降级整图)。
})

_GLARE_VARIANTS = frozenset({'无纺布'})

_REDSTAMP_VARIANTS = frozenset({
    '杂胶', '纯胶', '环保磅布三文治',
    # 【2026-09-14】LB鱼鳞布系列 + LB特软 短名
    # 背景:订单 1001 明细 2805「LB特软 / 黑色-0.8」三张图 OCR 全部被红章污染:
    #   - 928-黑色 (红章 2020 + 0.8 串扰)
    #   - #08-黑色
    #   - 9750-8707 / 8-黑色 / 古格 (多行串扰,「古格」是红章字)
    # 历史损失:全库 11 条 LB特软 图片中 5 条被红章污染(yellow),剩下 6 条无红章的能干净出 green
    # '鱼鳞布' 覆盖 7P环保LB鱼鳞布/环保LB鱼鳞布/环保HA鱼鳞布/LB鱼鳞布 等全名变体
    # 'LB特软' 覆盖订单里的短名写法(不含「鱼鳞布」字面)
    '鱼鳞布', 'LB特软',
    # 【2026-10-07】环保路华里 + 短名「路华里」
    # 背景:shipping-records 全表 4/10 的环保路华里行级图被红章污染成 yellow,
    # 失败模式集中在厚度数字行(红章盖住「里」→ OCR 输出「环保路华赛」;
    # 厚度 0.6 的小数点被红章吞掉 → OCR 输出「0.V」)。
    # '环保路华里' 覆盖主名 + 7P环保路华里(子串命中)。
    # '路华里' 覆盖未来短名写法,与 LB特软/鱼鳞布 双轨对齐。
    # 注:'露华里'(116 条,事件 5614)虽是同材质高频异写,但实测该图无红章
    # (红占比 0.025% << 0.3%),属"小数点丢失"而非红章污染 → 不进本白名单,
    # 单独走 R 通道 pass(见 ocr_engine None 分支)。
    '环保路华里', '路华里',
    # 【2026-10-07】HA猪皮纹系列(类似环保路华里案例:横版表格标签常带红章)
    # 背景:全表 yellow/red 统计 HA猪皮纹特软 ×19 / 环保HA猪皮纹 ×15 / 7P环保HA猪皮纹 ×8
    # 未进白名单 → None 路径 OCR,失败率高。同构于环保路华里修复路径(走 redstamp+灰度)。
    # 'HA猪皮纹' 覆盖主名 + 7P环保HA猪皮纹(子串命中)
    # 'HA鱼鳞布' 覆盖 7P环保HA鱼鳞布(已在 _REDSTAMP_VARIANTS via '鱼鳞布' 子串;
    # 加 'HA猪皮纹' 是补 HA 猪皮纹非鱼鳞布类)
    # '环保HA猪皮纹' 显式加,确保子串「环保HA」打头也能命中(避免与 form_nolines 撞)
    'HA猪皮纹', '环保HA猪皮纹',
})

_FORM_NOLINES_EXCLUDES = frozenset({
    # '环保磅布三文治' 已移除 (2026-09-02):改走 KIND_REDSTAMP
})

_WRINKLE_CATEGORY_CODES = frozenset({
    '0212', '021201', '021202', '021203',
    # 【2026-12-14】'021003' 已移除:它只服务「7P环保磅布三文治」(product 表 0 品名,
    # 仅历史事件出现),而该变体是横版表格标签,轨 2 会把从白名单移出的 7P 又拉回
    # 分行 OCR(实测 0/3 读不出厚度)。0212=黑/白/B级磅布三文治(无表格线,保留)。
})

# ══════════════════════════════════════════════════════════════════════
# 磅布三文治两族分离（2026-12-14，用户口径）
# ══════════════════════════════════════════════════════════════════════
# 用户原话：「区分好环保磅布三文治和普通的黑磅布三文治，白磅布三文治。
#           普通的，不带环保字样，7P,15P,18P,21P 字样」
#
# 两族是两种物理标签，不只是两个品名，退化路径必须分开：
#   eco  环保族：2×2 横版表格（品名/规格），标签印「环保」+ 7P/15P/18P/21P 前缀。
#        **厚度不是独立字段**，藏在「规格」值里（如「规格：1.0黑色中硬」）。
#        带外框 + 横线 + 竖分隔线 → 必须整图 OCR；分行会按 4 带切碎 2 行表格，
#        实测 0/3 读不出厚度（img 2198/2203/2337）。环保族都有塑料膜包装，
#        拍照必带反光 → 无红章时走反光抑制（glare，见 ocr_engine）。
#        品名也常简写成「环保三文治」「7P环保三文治」（省掉「磅布」二字），
#        故核心词放宽到「三文治」+ 环保标记/前缀判定。
#   plain 普通族（黑/白/B级）：4 行无表格线表单（品名/厚度/手感/底布），
#        厚度是独立行「厚度：1.0mm」→ 分行 OCR 行召回更高。
#
# 原先靠三个变体集合的子串命中表达，无法覆盖「15P/18P/21P 同属环保族」
# （这些前缀只印在标签上，不进商品档案），且 'B级 磅布三文治' 带空格写法
# 与真实品名 'B级磅布三文治' 不匹配，只能由品类码兜底。
PANGU_FAMILY_ECO = 'eco'
PANGU_FAMILY_PLAIN = 'plain'

_PANGU_NAME_CORE = '三文治'
# 环保族前缀：只认整词（7P/15P/18P/21P），数字紧邻时不命中，避免误伤 117P 之类
_PANGU_ECO_PREFIX_RE = re.compile(r'(?<!\d)(?:7P|15P|18P|21P)(?!\d)',
                                  re.IGNORECASE)
# 【2026-12-25 用户口径】pangbu_family 只含黑/白两个大类；
# B级走 _FORM_NOLINES_VARIANTS 子串/品类码兜底，不占 pangbu_family 名额。
_PANGU_PLAIN_MARKERS = ('黑磅布三文治', '白磅布三文治')


def pangbu_family(product_name: Optional[str]) -> Optional[str]:
    """无表格线磅布三文治判定：黑/白两类 → 'plain'，其余 None（不猜）。

    2026-12-25 用户口径：「pangbu_family 应该只包含黑磅布三文治和白磅布三文治
    两个大类，环保磅布三文治都是有表格线的」。因此环保族不再由本函数返回，
    改由 `eco_pangbu_table_family()` 单独判定（有表格线 → 整图路径）；
    B级磅布三文治仍由 `_FORM_NOLINES_VARIANTS` / 品类码兜底走 form_nolines。

    防御：非字符串/None/不含「三文治」→ None，不抛。
    """
    try:
        if not product_name or not isinstance(product_name, str):
            return None
        name = product_name.replace(' ', '').replace('\u3000', '')
        if _PANGU_NAME_CORE not in name:
            return None
        if any(marker in name for marker in _PANGU_PLAIN_MARKERS):
            return PANGU_FAMILY_PLAIN
        return None
    except Exception:
        return None


def eco_pangbu_table_family(product_name: Optional[str]) -> Optional[str]:
    """环保磅布三文治（有表格线横版标签）判定 → 'eco' / None。

    与 pangbu_family 正交：环保族都是带外框+横线+竖分隔线的 2×2 表格，
    厚度藏在「规格」值里，必须整图 OCR（redstamp / 无章降级 glare），
    绝不能落回 form_nolines 分行路径。含「环保」或 7P/15P/18P/21P 前缀
    即命中，简写「环保三文治」「18P磅布三文治」同样覆盖。
    """
    try:
        if not product_name or not isinstance(product_name, str):
            return None
        name = product_name.replace(' ', '').replace('\u3000', '')
        if _PANGU_NAME_CORE not in name:
            return None
        if '环保' in name or _PANGU_ECO_PREFIX_RE.search(name):
            return PANGU_FAMILY_ECO
        return None
    except Exception:
        return None


# ── 自动回正（2026-12-15）：倾斜拍摄的标签在进入分行/整图 OCR 前先回正 ──
# 背景：_form_row_bands / _cluster_items_to_rows 假设文字行水平，倾斜时垂直
# 投影互相重叠，4 带切行会漏行/漂移（实测 5° 时「手感」行丢失）；而 _text_roi
# 本身按外接矩形裁剪，倾斜只会把 ROI 撑大、裁掉至多 ~0.1% 边缘像素，不是主因。
# 方案：水平投影集中度（暗像素按 y 投影的平方和）在文字行水平时最大，逐角度
# 旋转掩膜取峰值 → 回正角；仅在 |倾角| >= SKEW_MIN_ANGLE 时旋转，扩画布并
# 用边缘中位色填充，避免黑角污染 ROI/背景色检测。实测 38 张真实样本中 37 张
# 判为 ±1°（不动），1 张真实倾斜 -5° 回正后残余 0°。
SKEW_MIN_ANGLE = 1.5
SKEW_MAX_ANGLE = 15.0
_SKEW_MAX_W = 420


def _detect_label_region(gray: np.ndarray, margin: int = 10):
    """定位白色标签纸面:返回 ((y0, y1, x0, x1), blob_mask) 或 (None, None)。

    2026-12-16(事件 5337):深色塑料膜背景的照片里,旧 `_text_roi` 用固定暗阈值
    `gray<80` 会把大片深色背景当「文字」→ 返回全图;旧倾角掩膜同样被深色背景
    反转成「亮像素」、被塑料膜高光条带偏(5337 实倾 3.1° 估成 1.5°)。
    本函数改为找「大面积高亮纸面」:Otsu(下限 140)取亮区 → 开运算去细高光条 →
    取最大外轮廓(面积≥3%、外接框填充度≥0.5、且非近乎铺满全图)→ 填充成 blob。
    """
    try:
        import cv2
        h, w = gray.shape[:2]
        if h < 32 or w < 32:
            return None, None
        otsu, _ = cv2.threshold(gray, 0, 255,
                                cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        thr = max(float(otsu), 140.0)
        bright = (gray > thr).astype(np.uint8)
        k = max(9, int(round(min(h, w) * 0.015)) | 1)
        opened = cv2.morphologyEx(
            bright, cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
        cnts, _ = cv2.findContours(opened, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None, None
        img_area = float(h * w)
        best = None
        for c in cnts:
            area = cv2.contourArea(c)
            if area < img_area * 0.03:
                continue
            x, y, bw, bh = cv2.boundingRect(c)
            # 标签纸面近似矩形;填充度过低(不规则反光)或几乎铺满整图则放弃
            if area / float(max(1, bw * bh)) < 0.5:
                continue
            if bw * bh >= img_area * 0.95:
                continue
            if best is None or area > best[0]:
                best = (area, c, x, y, bw, bh)
        if best is None:
            return None, None
        _, contour, x, y, bw, bh = best
        # 用凸包填充纸面:标签局部阴影/反光会让亮掩膜在纸面内出现缺口
        # (事件 10 右侧阴影区被切掉导致「文治」两个字符出 ROI),凸包把缺口补回;
        # 凸包外多圈的深色背景/塑料空隙由 _label_text_mask 的连通域尺寸过滤剔除。
        hull = cv2.convexHull(contour)
        blob = np.zeros(gray.shape, np.uint8)
        cv2.drawContours(blob, [hull], -1, 1, thickness=-1)
        y0 = max(0, y - margin)
        y1 = min(h, y + bh + margin)
        x0 = max(0, x - margin)
        x1 = min(w, x + bw + margin)
        return (y0, y1, x0, x1), blob
    except Exception:
        return None, None


def _label_text_mask(gray: np.ndarray, blob: np.ndarray):
    """在白标签纸面 blob 内提取暗字掩膜(纸面内缩 5px 排除边缘暗袋)。

    Otsu(仅纸面像素参与) + 绝对阈值上限 160,排除高光/阴影,并按连通域
    尺寸过滤掉被 blob 圈进来的大块深色背景空隙;文字占比异常
    (过少或 >50%)或像素不足时返回 None,由调用方回退。
    """
    try:
        import cv2
        paper = cv2.erode(blob, np.ones((5, 5), np.uint8))
        if not paper.any():
            return None
        ys, xs = np.where(blob > 0)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        crop = gray[y0:y1, x0:x1]
        pb = paper[y0:y1, x0:x1] > 0
        vals = crop[pb]
        if not vals.size:
            return None
        med = int(np.median(vals))
        tmp = crop.copy()
        tmp[~pb] = med
        thr, _ = cv2.threshold(tmp, 0, 255,
                               cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # 上限 160:纸面阴影处字墨约 110~130,旧上限 110 会丢掉暗部一侧的字;
        # 下限 med-70:字块占比极小时 Otsu 会贴到字块亮度上(如纯白底+纯黑块
        # 合成图 Otsu=20 会漏掉灰=20 的字),用相对纸面亮度兜底。
        # 高光/背景杂质由下方连通域尺寸过滤兜住。
        thr = max(float(thr), float(med) - 70.0)
        thr = min(float(thr), 160.0)
        m_local = ((crop < thr) & pb).astype(np.uint8)
        # 纸面 blob 可能把反光下的深色塑料空隙圈进来(760/10),按连通域尺寸
        # 过滤:只留字符级小块,剔除跨行大暗块/宽条(高度>20%纸面或宽度>30%)。
        ch, cw = m_local.shape[:2]
        _n, _lab, _st, _ = cv2.connectedComponentsWithStats(m_local, 8)
        keep = np.zeros_like(m_local)
        max_h = max(12, int(round(ch * 0.20)))
        max_w = max(12, int(round(cw * 0.30)))
        min_h = max(4, int(round(ch * 0.015)))
        max_area = max(200, int(ch * cw * 0.01))
        for _i in range(1, _n):
            _x, _y, _w, _h, _a = _st[_i]
            if _a < 8 or _h < min_h or _h > max_h or _w > max_w or _a > max_area:
                continue
            # 局部背景亮度：真文字周围是白纸(环带中位亮度>=150);
            # 凸包误圈的塑料阴影/反光缝隙周围偏暗(<140),剔除。
            _m = max(10, _h // 2)
            _yy0 = max(0, _y - _m)
            _yy1 = min(ch, _y + _h + _m)
            _xx0 = max(0, _x - _m)
            _xx1 = min(cw, _x + _w + _m)
            _ring = crop[_yy0:_yy1, _xx0:_xx1][
                _lab[_yy0:_yy1, _xx0:_xx1] != _i]
            if _ring.size and float(np.median(_ring)) < 150.0:
                continue
            keep[_lab == _i] = 1
        m_local = keep
        frac = float(m_local.mean())
        if frac < 0.002 or frac > 0.5 or int(m_local.sum()) < 50:
            return None
        mask = np.zeros(gray.shape, np.uint8)
        mask[y0:y1, x0:x1] = m_local
        return mask
    except Exception:
        return None


def _build_skew_mask(gray: np.ndarray) -> np.ndarray:
    """倾角投影用文字掩膜(2026-12-16):优先在白色标签纸面内取暗字。

    排除深色背景、塑料膜高光与纸面阴影;找不到纸面时回退旧的
    「暗像素占多数则反相」逻辑(兼容白底黑字/深底浅字合成图)。
    """
    try:
        _roi, blob = _detect_label_region(gray, margin=0)
        if blob is not None:
            tmask = _label_text_mask(gray, blob)
            if tmask is not None:
                return tmask.astype(np.float32)
    except Exception:
        pass
    m = (gray < 80).astype(np.float32)
    if float(m.mean()) > 0.5:
        m = 1.0 - m
    return m


def estimate_skew_angle(gray_np, max_angle: float = SKEW_MAX_ANGLE,
                        step: float = 1.0, max_w: int = _SKEW_MAX_W) -> float:
    """估计文字行倾斜角，返回**回正所需**的旋转角（cv2 约定，逆时针为正）。

    掩膜构建：先在白标签纸面内取暗字（`_build_skew_mask`，2026-12-16），
    避免深色背景/高光把估计带偏；无纸面时回退暗像素掩膜（深底浅字反相）。
    掩膜先阈值后缩放（缩到长边 <= max_w），避免细笔画在缩小后消失。
    逐角度旋转掩膜并算水平投影平方和，先 1° 粗扫再 ±0.75° 内 0.25° 精扫。
    无文字 / 尺寸过小 / 失败返回 0.0（调用方视为不回正）。
    """
    try:
        import cv2
        g = np.asarray(gray_np)
        if g is None:
            return 0.0
        if g.ndim == 3:
            g = cv2.cvtColor(g, cv2.COLOR_RGB2GRAY)
        h, w = g.shape[:2]
        if h < 16 or w < 16:
            return 0.0
        mask = np.asarray(_build_skew_mask(g), dtype=np.float32)
        if w > max_w:
            ratio = max_w / float(w)
            mask = cv2.resize(mask, (max_w, max(1, int(round(h * ratio)))),
                              interpolation=cv2.INTER_AREA)
            # 与旧版「先缩小再阈值」不同:二值掩膜缩小后压暗,按 >0.15 收回细笔画
            mask = (mask > 0.15).astype(np.float32)
        if float(mask.sum()) < 50:
            return 0.0
        mh, mw = mask.shape
        center = (mw / 2.0, mh / 2.0)

        def _score(angle: float) -> float:
            M = cv2.getRotationMatrix2D(center, angle, 1.0)
            rot = cv2.warpAffine(mask, M, (mw, mh),
                                 flags=cv2.INTER_LINEAR, borderValue=0)
            proj = rot.sum(axis=1).astype(np.float64)
            return float((proj * proj).sum())

        best_score, best_angle = -1.0, 0.0
        for a in np.arange(-max_angle, max_angle + 1e-9, step):
            sc = _score(float(a))
            if sc > best_score:
                best_score, best_angle = sc, float(a)
        for a in np.arange(best_angle - 0.75, best_angle + 0.75 + 1e-9, 0.25):
            if abs(a) > max_angle:
                continue
            sc = _score(float(a))
            if sc > best_score:
                best_score, best_angle = sc, float(a)
        return float(best_angle)
    except Exception as e:
        logger.debug('倾斜角估计失败: %s', e)
        return 0.0


def deskew_image(image_rgb, min_angle: float = SKEW_MIN_ANGLE,
                 max_angle: float = SKEW_MAX_ANGLE):
    """自动回正：|倾角| >= min_angle 时旋转（扩画布 + 边缘中位色填充）。

    返回 (image, applied_angle)。未达阈值 / 非 3 通道 / 失败：原样返回输入与 0.0。
    """
    try:
        import cv2
        arr = np.asarray(image_rgb)
        if arr is None or arr.ndim != 3 or arr.shape[2] < 3:
            return image_rgb, 0.0
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        angle = estimate_skew_angle(gray, max_angle=max_angle)
        if abs(angle) < min_angle:
            return image_rgb, 0.0
        h, w = arr.shape[:2]
        border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]],
                                axis=0)
        fill = tuple(int(x) for x in np.median(border, axis=0))
        M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
        cos, sin = abs(M[0, 0]), abs(M[0, 1])
        nw = max(1, int(round(w * cos + h * sin)))
        nh = max(1, int(round(w * sin + h * cos)))
        M[0, 2] += nw / 2.0 - w / 2.0
        M[1, 2] += nh / 2.0 - h / 2.0
        out = cv2.warpAffine(arr, M, (nw, nh), flags=cv2.INTER_CUBIC,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=fill)
        return out, float(angle)
    except Exception as e:
        logger.debug('自动回正失败,沿用原图: %s', e)
        return image_rgb, 0.0


def _text_roi(gray: np.ndarray, margin: int = 10) -> tuple:
    """估计标签文字区域,返回 (y0, y1, x0, x1)。

    2026-12-16(事件 5337):优先用 `_detect_label_region` 定位白色标签纸面,
    再只取纸面内暗字的外接框作为 ROI。深色塑料膜背景时,下面「固定暗阈值
    gray<80」会把整片深色背景当成文字,ROI 退化为全图,`_form_row_bands`
    在全图等分切带,带边界与标签实际 4 行文字错位(实测 5337 标签仅占画面
    ~38%、厚度行被带边界切掉小数)。同时纸面内暗字框不受纸面外高光/反光
    泄漏影响(760 的纸面 blob 会粘到下方高光,按暗字框裁才稳定)。

    回退逻辑(无白纸面,如白底黑字/深底浅字):用固定亮度阈值
    (白底黑字标签的文字一般<80)把暗像素视为文字,再取水平和垂直投影
    超过峰值 5% 的范围作为 ROI。若 ROI 过小(<5%)或过大(>95%)则返回全图,
    避免误裁。异常时亦返回全图。
    """
    try:
        h, w = gray.shape
        _lbl_roi, _blob = _detect_label_region(gray, margin=0)
        if _blob is not None:
            _tmask = _label_text_mask(gray, _blob)
            if _tmask is not None:
                tys, txs = np.where(_tmask > 0)
                if tys.size:
                    ty0 = max(0, int(tys.min()) - margin)
                    ty1 = min(h, int(tys.max()) + 1 + margin)
                    tx0 = max(0, int(txs.min()) - margin)
                    tx1 = min(w, int(txs.max()) + 1 + margin)
                    _ratio = (ty1 - ty0) * (tx1 - tx0) / float(h * w)
                    if 0.02 <= _ratio <= 0.95:
                        return (ty0, ty1, tx0, tx1)
        # 固定阈值:黑字印刷字亮度一般显著低于标签白底,80 是稳健经验值
        text = (gray < 80).astype(np.uint8)
        proj_y = text.sum(axis=1)
        proj_x = text.sum(axis=0)
        thy = max(proj_y.max() * 0.05, 1)
        thx = max(proj_x.max() * 0.05, 1)
        ys = np.where(proj_y > thy)[0]
        xs = np.where(proj_x > thx)[0]
        if len(ys) == 0 or len(xs) == 0:
            return (0, h, 0, w)
        y0 = max(0, int(ys.min()) - margin)
        y1 = min(h, int(ys.max()) + 1 + margin)
        x0 = max(0, int(xs.min()) - margin)
        x1 = min(w, int(xs.max()) + 1 + margin)
        area_ratio = (y1 - y0) * (x1 - x0) / (h * w)
        if area_ratio < 0.05 or area_ratio > 0.95:
            return (0, h, 0, w)
        return (y0, y1, x0, x1)
    except Exception:
        return (0, gray.shape[0], 0, gray.shape[1])

def _form_row_bands(gray: np.ndarray, nrows: int = _FORM_ROWS):
    """2026-08-18 v2: 自适应行带切分 - 据文字行的真实 y 范围 + 间距自适应。

    v1 等分 nrows 段在小字右列紧贴场景下把'0.6mm'切成两段,导致行内字符丢失。
    v2 算法:
      1) 用 proj>0 检测实际文字行 y 范围 (run-length 合并 8px 内的小间断);
      2) 取 run 数 >= nrows → 第 i 个 band 中心 = 第 i 个 run 的中心,
         band 高度 = max(run 的相邻间距, 25) (-- 保证 OCR 不会切到字);
      3) < nrows:回退 v1 等分行为;
      4) > nrows:合并最近的相邻 run 直到 == nrows;
      5) 任意异常:回退 v1 等分。
    """
    try:
        h = gray.shape[0]
        if h == 0:
            return [(0, 0)]
        text = (gray < np.percentile(gray, 55)).astype(np.uint8)
        proj = text.sum(axis=1)
        # proj > 0 标记有文字像素的行
        in_text = proj > 0
        # 合并间距 <= 8px 的相邻 in_text 段为一行 (允许跨字符 whitespace)
        rows = []
        cur_a = None
        prev = -999
        gap_merge = 8
        for y, v in enumerate(in_text):
            if v:
                if cur_a is None:
                    cur_a = y
                if y - prev > gap_merge and prev >= 0:
                    rows.append((cur_a, prev))
                    cur_a = y
                prev = y
        if cur_a is not None:
            rows.append((cur_a, prev))

        if len(rows) < nrows:
            # 探测不到足够多行 -> v1 等分
            ys = np.where(proj > proj.max() * _FORM_TEXT_PROJ_COEF)[0]
            if len(ys) == 0:
                return [(0, h)]
            top = int(ys.min())
            bot = int(ys.max())
            bands = []
            for k in range(nrows):
                a = top + (bot - top) * k // nrows
                b = top + (bot - top) * (k + 1) // nrows
                bands.append((max(0, a - 3), min(h, b + 3)))
            return bands

        # 取前 nrows 个 row 行 (多余 run 合并到最近的)
        if len(rows) > nrows:
            # 合并方法:合并间距最小的相邻两行,直到 == nrows
            rows = list(rows)
            while len(rows) > nrows:
                gaps = [(rows[i + 1][0] - rows[i][1], i)
                        for i in range(len(rows) - 1)]
                gaps.sort()
                mi = gaps[0][1]
                rows = rows[:mi] + [(rows[mi][0], rows[mi + 1][1])] + rows[mi + 2:]

        centers = [(a + b) // 2 for (a, b) in rows]
        # band 高度:相邻 center 间距最小值的 1.4 (覆盖 + padding),下限 25px
        if len(centers) > 1:
            cents_sorted = sorted(centers)
            min_step = min(cents_sorted[i + 1] - cents_sorted[i]
                           for i in range(len(cents_sorted) - 1))
            band_h = max(int(min_step * 1.4), 25)
        else:
            band_h = max(int(h * 0.4), 25)

        bands = []
        for c in centers:
            bands.append((max(0, c - band_h // 2), min(h, c + band_h // 2)))
        return [(max(0, a - 3), min(h, b + 3)) for (a, b) in bands]
    except Exception:
        h = gray.shape[0]
        text = (gray < np.percentile(gray, 55)).astype(np.uint8)
        proj = text.sum(axis=1)
        ys = np.where(proj > proj.max() * _FORM_TEXT_PROJ_COEF)[0]
        if len(ys) == 0:
            return [(0, h)]
        top = int(ys.min())
        bot = int(ys.max())
        bands = []
        for k in range(nrows):
            a = top + (bot - top) * k // nrows
            b = top + (bot - top) * (k + 1) // nrows
            bands.append((max(0, a - 3), min(h, b + 3)))
        return bands

def _gaussian_blur(img: np.ndarray, sigma: float) -> np.ndarray:
    """可分离高斯模糊(numpy 手写,避免引入 cv2/scipy)。

    img: (H, W) 或 (H, W, C) float64。返回同 shape。
    注意:用自实现 same-mode 切片(而非 np.convolve 的 mode='same',
    后者在核长 > 信号长时返回 max 长度,会撑破维度)。
    """
    if sigma <= 0:
        return img
    k = max(1, int(round(sigma * 3)))
    x = np.arange(-k, k + 1, dtype=np.float64)
    kernel = np.exp(-(x ** 2) / (2 * sigma ** 2))
    kernel /= kernel.sum()
    half = k  # kernel 长度 = 2k+1,中心偏移到 half

    def _conv1d(arr):
        # 沿行(水平)卷积,结果取与输入等长的一段
        return np.apply_along_axis(
            lambda row: np.convolve(row, kernel)[half:half + row.shape[0]],
            axis=1, arr=arr)

    def _conv1d_col(arr):
        # 转置后沿行卷积 = 沿原列卷积
        return np.apply_along_axis(
            lambda row: np.convolve(row, kernel)[half:half + row.shape[0]],
            axis=1, arr=arr.T).T

    if img.ndim == 2:
        out = _conv1d(img)
        out = _conv1d_col(out)
        return out
    out = img.copy()
    for c in range(img.shape[2]):
        ch = _conv1d(img[..., c])
        out[..., c] = _conv1d_col(ch)
    return out

def _suppress_glare(rgb: np.ndarray) -> np.ndarray:
    """无纺布透明膜反光:抑制大尺度非均匀光照(MSRCR 简化版)。

    做法:对亮度做多尺度 Retinex( log(I) - log(blur(I)) )得光照无关的反射分量,
    再按亮度比例重拼回彩色。高光区域被拉回,黑字保留。
    任何异常返回原图(设计硬约束:预处理不抛)。
    """
    try:
        arr = rgb.astype(np.float64)
        lum = (0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2])
        lum = np.clip(lum, 1.0, 255.0)
        msr = np.zeros_like(lum)
        for sigma in (15.0, 80.0, 200.0):
            blur = np.clip(_gaussian_blur(lum, sigma), 1.0, 255.0)
            msr += np.log(lum) - np.log(blur)
        msr /= 3.0
        msr -= msr.min()
        if msr.max() > 0:
            msr = msr / msr.max() * 255.0
        lum_old = lum / 255.0
        lum_new = msr / 255.0
        # 原图按亮度比例映射到新亮度(保留色相,仅校正光照)
        scale = np.where(lum_old > 0.05, lum_new / lum_old, 1.0)
        scale = np.clip(scale, 0.2, 5.0)[:, :, None]
        return np.clip(arr * scale, 0, 255).astype(np.uint8)
    except Exception as e:
        logger.warning('反光抑制失败,用原图: %s', e)
        return rgb

def _suppress_red_stamp(rgb: np.ndarray) -> np.ndarray:
    """胶带/纯胶:红章污染 → 把红墨水(含淡红/粉红晕染)染成白底,保住黑字。

    2026-08-21 改进:
    TD-2026-08-21-002 案例:原阈值 S>60/V>100/R-G>30 太严,
    导致红章晕染区域(浅粉墨)未被抹去,“1.0mm” 被 PaddleOCR 误识为 “10mm”。
    现改为双通道:
      - 强红(红章主色):H 在 [0,15] 或 [165,180],S>50,V>80,R-G>15
      - 浅红/粉红(盖章晕染、淡墨):
          H 在 [0,25] 或 [155,180],S>35(排除纯灰),
          R-G>12 且 R>G+8,V>100(避免黑字被擦)
    黑字(R≈G≈B 都低,V<100)天然排除;
    白色/灰底(R≈G≈B,R-G<=12)天然排除。

    任何异常回原图。
    """
    try:
        import cv2
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)  # H:0-179, S:0-255, V:0-255
        H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        arr = rgb.astype(np.int16)
        r, g = arr[..., 0], arr[..., 1]
        # 强红通道:H/S/V/R-G 阈值同步放宽,覆盖暗红/低饱和红
        strong_red = (
            ((H <= 15) | (H >= 165))   # 红色色相范围(原 0-10 / 170-180)
            & (S > 50)                  # 饱和度(原 60)
            & (V > 100)                 # 亮度(原 100,保持以排除红章下暗红/黑字)
            & ((r - g) > 15)            # 红色差(原 30,放宽)
        )
        # 浅红/粉红通道:低饱和+明显红偏,排除米色背景
        faded_red = (
            ((H <= 15) | (H >= 165))   # 红章色相范围(对齐 strong_red,避免吃掉米色 H=20)
            & ((r - g) > 12)            # R-G>12(米色背景 R-G≈10,白底=0)
            & (r > g + 8)              # 双重保证
            & (V > 100)                 # 排除纯黑文字(R≈G≈B 都低)
        )
        red_mask = strong_red | faded_red
        out = rgb.copy()
        out[red_mask] = 255
        return out
    except Exception as e:
        logger.warning('去红处理失败中回原图: %s', e)
        return rgb

# ═══════════════════════════════════════════════════════════════════
# 红章确认(2026-12-14):红章白名单不再「必走红章」,改用图像确认
# ═══════════════════════════════════════════════════════════════════
# 品名白名单(_REDSTAMP_VARIANTS)是多年实测沉淀,但「品名命中 ≠ 图上一定有红章」。
# 无红章的图走 redstamp 三遍取优时原图通常胜出 → 结果与 default 等价,却白付 2 遍
# OCR;更关键的是品名路由无法区分「同名标签有章/无章」。
# 新规则:白名单命中后先做图像确认 —— 有红章 → redstamp;无红章 → 降级走
# form_nolines / glare / default(按品名排除 redstamp 轨重算)。
#
# 阈值从严(0.3%):实测真红章 img3804 占比 0.0083、img8647 0.0433;假红(打光偏色/
# 棕色卷材/胶带反光)可达 0.13~0.35,与真红章在总占比上重叠 → 不能用高阈值
# (会漏降真红章)。只要保证真红章不被误降级即可,因为无红章时降级结果与原路径
# 等价(原图胜出),故「宁多走红章、不可误降真红章」是安全侧。
#
# 【2026-12-15 加「深红核心」判别,治假红误报】总占比单指标把塑膜反光/粉红纸
# 也当红章:事件 3350(环保三文治,无章) 占比 0.315% 刚越 0.3% → 误判有章 →
# 走 redstamp 四遍仍漏厚度。实测标注 16 真章 / 19 无章(目视):真章红墨水
# 含「深红核心」像素(H≤8 或 H≥170 & S>70 & V>90 & R-G>30),即使最淡的
# #5702 也有 0.007%;假红样本核心像素 0(5717/5594 仅 1-2 个噪点 ≤0.0007%)。
# 规则改为双条件:总占比 ≥0.3% 且深红核心占比 ≥0.002%(约 6px@640 缩略图)。
RED_STAMP_MIN_RATIO = 0.003
RED_STAMP_CORE_MIN_RATIO = 0.00002   # 0.002% 深红核心占比下限
RED_STAMP_CHECK_MAX_SIDE = 640


def detect_red_stamp_ratio(rgb: np.ndarray,
                           max_side: int = RED_STAMP_CHECK_MAX_SIDE) -> tuple:
    """红章确认:缩略后算红色像素占比 + 深红核心占比,双条件判有章。

    返回 (ratio, has_stamp)。ratio 仍是 _suppress_red_stamp 同掩膜(强红|浅红)
    的像素占比(保持返回值兼容);has_stamp 需同时满足:
      - ratio >= RED_STAMP_MIN_RATIO (0.3%)
      - core_ratio >= RED_STAMP_CORE_MIN_RATIO (0.002%,深红墨水掩膜
        H≤8|H≥170 & S>70 & V>90 & R-G>30 的像素占比)
    只有 faded 浅红没有深红核心 → 塑膜反光/粉红底纸,不算红章(事件 3350)。
    缩略图 640 长边约 6ms(全图 ~50ms),与全图占比相关系数 1.0000(实测标定)。
    异常时返回 (1.0, True):保守走原 redstamp 路径,绝不改变既有行为。
    """
    try:
        import cv2
        img = rgb
        h, w = img.shape[:2]
        if max(h, w) > max_side:
            s = max_side / float(max(h, w))
            img = cv2.resize(img, (int(w * s), int(h * s)),
                             interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
        H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        arr = img.astype(np.int16)
        r, g = arr[..., 0], arr[..., 1]
        strong = (((H <= 15) | (H >= 165)) & (S > 50)
                  & (V > 100) & ((r - g) > 15))
        faded = (((H <= 15) | (H >= 165)) & ((r - g) > 12)
                 & (r > g + 8) & (V > 100))
        ratio = float((strong | faded).mean())
        core = (((H <= 8) | (H >= 170)) & (S > 70) & (V > 90)
                & ((r - g) > 30))
        core_ratio = float(core.mean())
        has_stamp = (ratio >= RED_STAMP_MIN_RATIO
                     and core_ratio >= RED_STAMP_CORE_MIN_RATIO)
        return ratio, has_stamp
    except Exception as e:
        logger.warning('红章检测失败,按有红章处理: %s', e)
        return 1.0, True


def _preprocess_for_kind(img_np: np.ndarray, kind: Optional[str]) -> np.ndarray:
    """按退化类型返回预处理后的 RGB 图。form_nolines 不在图级预处理(走分行 OCR)。

    异常由各函数内部捕获返回原图。

    ⚠️ 经门面解析 _suppress_glare/_suppress_red_stamp（而不是用本模块的全局）：
    现有测试 patch('blueprints.ocr_engine._suppress_glare') 锁的是门面名字，
    若这里直接调本模块全局，patch 就传导不到引擎的预处理链路 → 测试静默失效。
    运行时才 import 门面（此时门面早已加载完），不会循环 import。
    """
    from blueprints import ocr_engine as _facade
    if kind == KIND_GLARE:
        return _facade._suppress_glare(img_np)
    if kind == KIND_REDSTAMP:
        return _facade._suppress_red_stamp(img_np)
    return img_np

def _upscale_for_form_ocr(rgb: np.ndarray, scale: int = 2) -> np.ndarray:
    """文字区裁剪 + 放大 + 锐化:救回小字厚度小数点点错位(2026-12-15)。

    背景:普通黑/白磅布三文治(无表格线表单)走 form_nolines 分行 OCR。黑底标签
    在 `_text_roi` 的固定阈值(<80)下暗像素铺满整图 → 触发「ROI>95% 返回全图」
    保护 → 实际吃整图。PaddleOCR 内部 resize 到检测尺寸后,小字「0.8」被压成
    「.08」(小数点错位),正则不匹配被丢行(实测事件 4768)。

    做法:先按 `_text_roi` 裁文字区,再 bicubic 放大 scale 倍,最后叠加一层
    轻量锐化。**三段缺一不可**——实测(4768 真图)单独放大 `度.08mm` 仍错、
    单独锐化仍错、放大后再放大也错,只有「放大→锐化」组合读出 `厚度：0.8mm`
    (放大改变 PaddleOCR resize 后相对尺度,锐化补回小数点边缘)。scale=2:
    scale=3 反而失效(尺度敏感,故固定 2)。

    仅用于 form_nolines 厚度行修补链的第一段,异常返回原图(设计硬约束)。
    """
    try:
        import cv2
        gray = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1]
                + 0.114 * rgb[..., 2]).astype(np.uint8)
        y0, y1, x0, x1 = _text_roi(gray, margin=10)
        cropped = rgb[y0:y1, x0:x1]
        up = cv2.resize(cropped, None, fx=scale, fy=scale,
                        interpolation=cv2.INTER_CUBIC)
        return _sharpen_for_ocr(up)
    except Exception as e:
        logger.warning('文字区放大锐化失败,用原图: %s', e)
        return rgb


def _sharpen_for_ocr(rgb: np.ndarray) -> np.ndarray:
    """轻量锐化预处理:为手写体数字增强对比度(2026-09-02)。

    背景:环保杂胶/杂胶/纯胶等橡胶类商品的标签常用「印刷体 + 手写马克笔数字」
    混排(工人手填厚度/颜色),PaddleOCR 对训练集外的手写数字识别率先天弱。
    不同 UnsharpMask 参数对同一手写数字的捕捉不同(实测:r=2 p=200 抓「4」,
    r=4 p=300 抓「1」),本函数提供 2 档预设,供 KIND_REDSTAMP 三遍 OCR 取优。

    异常返回原图 (设计硬约束)。
    """
    try:
        from PIL import Image
        sharp = Image.fromarray(rgb).filter(
            __import__('PIL.ImageFilter', fromlist=['UnsharpMask']).UnsharpMask(
                radius=2, percent=200, threshold=0))
        return np.array(sharp)
    except Exception as e:
        logger.warning('锐化失败,用原图: %s', e)
        return rgb

def _sharpen_strong_for_ocr(rgb: np.ndarray) -> np.ndarray:
    """强锐化变体,与 _sharpen_for_ocr 形成"不同字符"互补(2026-09-02)。

    实测同一张手写「1.4」:轻度(r2p200)抓「4」,中度(r4p300)抓「1」;
    KIND_REDSTAMP 三遍 OCR 合并时按 (line_count, total_chars, prefix_bonus) 评分取优,
    两个锐化版哪个总字符更多哪个胜出(通常能拿到至少 1 个数字)。
    """
    try:
        from PIL import Image
        sharp = Image.fromarray(rgb).filter(
            __import__('PIL.ImageFilter', fromlist=['UnsharpMask']).UnsharpMask(
                radius=4, percent=300, threshold=0))
        return np.array(sharp)
    except Exception as e:
        logger.warning('强锐化失败,用原图: %s', e)
        return rgb

def _to_grayscale(rgb: np.ndarray) -> np.ndarray:
    """RGB → 灰度(去红色通道污染)。

    2026-10-07:红章擦除后仍有「0.舌 → 0.6」类误识(红章字仍以非红色残留)。
    灰度图把 RGB 全部通道按 0.299R+0.587G+0.114B 加权合并,红色像素会被弱化
    (红章在 R 通道强但 G/B 通道弱,灰度后总亮度低于黑字),让 PaddleOCR
    不被红章字染色。实测 order 1001 record 6029「0.舌」→ 「0.6」直接命中。

    异常返回原图(任何 numpy/PIL 错误都不应阻塞 OCR 主流程)。
    """
    try:
        gray = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2])
        return np.stack([gray, gray, gray], axis=-1).astype(rgb.dtype)
    except Exception as e:
        logger.warning('灰度转换失败,用原图: %s', e)
        return rgb


def _r_channel_for_redstamp(rgb: np.ndarray) -> np.ndarray:
    """取纯 R 通道使红章淡出、保住被压住的黑字(2026-12-15,事件 5491/5714/5614)。

    原理:红章墨在 R 通道接近白底(亮),黑字在 R/G/B 三通道都暗(低值)。
    取 R 通道后章墨"消失"而黑字保留,解决 `_suppress_red_stamp`(把红像素
    抹白)会把压在章下的黑字一起抹掉的问题 —— 实测 5491「合格」章的
    「合」字竖笔压在 `0` 左侧被 OCR 读成 `4`(→`40.8`),R 通道读出 `0.8`。

    灰度 `_to_grayscale` 是三通道加权(R 权重仅 0.299),红章仍会留下灰影;
    纯 R 通道对红章抑制更彻底。实测 59 张 redstamp 样本 R 通道零退化、
    多修 4 张;golden set 三条 pending(5491/5714/5614)全部救回。

    返回 3 通道灰度图(R 复制到 G/B)以兼容 PaddleOCR 输入。异常返回原图。
    """
    try:
        r = rgb[..., 0]
        return np.stack([r, r, r], axis=-1).astype(rgb.dtype, copy=False)
    except Exception as e:
        logger.warning('R 通道提取失败,用原图: %s', e)
        return rgb

