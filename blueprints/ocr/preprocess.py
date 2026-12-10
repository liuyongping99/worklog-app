# -*- coding: utf-8 -*-
"""OCR 图像预处理层：退化类型路由 + 反光/红章抑制 + 表单分行 + 灰度/锐化。

从 blueprints/ocr_engine.py 拆出（2026-12-10，拆分第 2 步）。
blueprints/ocr_engine.py 保留为兼容门面并 re-export 本模块的全部符号 ——
引擎内部调用与现有 patch('blueprints.ocr_engine._suppress_glare') 均走门面，
契约测试 tests/test_ocr_engine_facade_contract.py 锁住这一行为。
"""
import logging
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
    '白磅布三文治', '黑磅布三文治', 'B级 磅布三文治',
    '7P环保磅布三文治',
    # '磅布三文治' 已移除:它是其他变体的公共子串,
    # 会误中「环保磅布三文治」(有表格线标签,不走 form_nolines 分行 OCR)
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
    '0212', '021003', '021201', '021202', '021203',
})

def _text_roi(gray: np.ndarray, margin: int = 10) -> tuple:
    """据文字暗像素投影估计标签文字区域,返回 (y0, y1, x0, x1)。

    对无表格线表单,原图可能包含大面积背景(如整袋货物照片),导致
    `_form_row_bands` 按整张图切分而错过标签。本函数用固定亮度阈值
    (白底黑字标签的文字一般<80)把暗像素视为文字,再取水平和垂直投影
    超过峰值 5% 的范围作为 ROI。若 ROI 过小(<5%)或过大(>95%)则返回全图,
    避免误裁。异常时亦返回全图。
    """
    try:
        h, w = gray.shape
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

