"""OCR 引擎门面（2026-12-10 拆分第 5 步完成）。

对外**唯一入口**：`from blueprints.ocr_engine import get_ocr_engine, PaddleOCREngine, ...`
（inbound / loading / shipping / ocr_pipeline 都只导这里）。

分层现状：
    blueprints/ocr/preprocess.py       图像预处理（拆分第 2 步）
    blueprints/ocr/text_parse.py       字段归一 / 行分组 / paddle 解析（第 3 步）
    blueprints/ocr/product_knowledge.py 产品名 / 单位 / prompt 候选（第 4 步）
    blueprints/ocr/engines/base.py     抽象基类 + ApiKey + 共享提示词片段
    blueprints/ocr/engines/moonshot.py     读图片的云端引擎
    blueprints/ocr/engines/deepseek.py     读 OCR 文字的云端引擎（三个提示词在这）
    blueprints/ocr/engines/minimax.py      多模态引擎（复用 DeepSeek 的 STRUCT_PROMPT）
    blueprints/ocr/engines/paddle_minimax.py 复合引擎
    blueprints/ocr/engines/fallback.py     DeepSeek 截断兜底
    blueprints/ocr_engine.py           本文件：门面 + PaddleOCREngine + 工厂

为什么 `PaddleOCREngine` 和 `get_ocr_engine` **留在门面**（不迁 engines/）：
1. 本机测试大量 `patch('blueprints.ocr_engine.np' / 'Image' / '_suppress_glare' /
   '_resize_if_needed' / '_ensure_model')` —— PaddleOCR 是这些打桩的作用对象，
   挪走就得给 ~40 处调用点加门面间接寻址，收益抵不上风险。
2. `get_ocr_engine()` 按**本模块全局名字**查类，`patch('blueprints.ocr_engine.
   PaddleOCREngine')` 才生效（tests/test_shipping_p2_p0.py 依赖）。工厂挪走即静默失效。

⚠️ 门面 re-export 的名字（`_suppress_glare` 等）**不是**冗余：引擎与预处理链路
运行时经本模块解析这些名字，patch 门面才能传导。契约见
`tests/test_ocr_engine_facade_contract.py`。
"""

import os
import sys
import io
import re
import json
import base64
import logging
from abc import ABC, abstractmethod
from typing import Optional

import numpy as np
import openai  # 提到顶层,避免 except 子句引用 _openai 模块时 UnboundLocalError


from PIL import Image

from blueprints.ocr_log import (image_payload, items_outcome, log_ocr_call,
                                parsed_outcome, prompt_payload, text_outcome)

# Windows DLL fix: torch's shm.dll needs its lib directory on the DLL search path.
# Must be called BEFORE any torch import (which happens transitively via PaddleOCR).
if sys.platform == 'win32':
    _torch_lib = os.path.join(os.path.dirname(sys.executable),
                              'Lib', 'site-packages', 'torch', 'lib')
    if os.path.isdir(_torch_lib):
        os.add_dll_directory(_torch_lib)
    os.add_dll_directory(os.path.dirname(sys.executable))

# ── 图像预处理层已迁至 blueprints/ocr/preprocess.py（2026-12-10 拆分第 2 步）──
# 门面 re-export：引擎内部调用 + 现有 patch('blueprints.ocr_engine._suppress_glare')
# 都经本模块全局名字解析，故必须在此导入。tests/test_ocr_engine_facade_contract.py 锁契约。
from blueprints.ocr.preprocess import (  # noqa: E402
    _COLOR_CHARS, _detect_bg_color_from_np, _FORM_ROWS, _FORM_TEXT_PROJ_COEF,
    KIND_FORM_NOLINES, KIND_GLARE, KIND_REDSTAMP, _FORM_NOLINES_VARIANTS,
    _GLARE_VARIANTS, _REDSTAMP_VARIANTS, _FORM_NOLINES_EXCLUDES,
    _WRINKLE_CATEGORY_CODES, _text_roi, _form_row_bands, _gaussian_blur,
    _suppress_glare, _suppress_red_stamp, _preprocess_for_kind,
    _sharpen_for_ocr, _sharpen_strong_for_ocr, _to_grayscale,
)

# ── 产品知识层已迁至 blueprints/ocr/product_knowledge.py（2026-12-10 拆分第 4 步）──
from blueprints.ocr.product_knowledge import (  # noqa: E402
    _PRODUCT_DICT_PATH, _PRODUCT_NAME_FREQ, _complete_product_value, _product_names_cache, _load_product_names, _yard_product_names_cache, _load_yard_product_names, _UNIT_MAP, _UNIT_KEYS, _QTY_UNIT_RE, _SPEC_INDICATOR_RE, _CN_KEYWORD_RE, _CN_KEYWORD_BASE_RE, _SPOKEN_STOPWORDS, _MAX_PRODUCT_CANDIDATES, _extract_spoken_keywords, _select_relevant_products, _product_total_count, _fuzzy_align_to_products, _compose_user_supplements,
)

# ── 文本解析层已迁至 blueprints/ocr/text_parse.py（2026-12-10 拆分第 3 步）──
from blueprints.ocr.text_parse import (  # noqa: E402
    _KNOWN_FIELD_PREFIXES, _KNOWN_FIELD_PREFIX_SET, _RIGHT_FIRST_TO_PREFIX, _FORM_ROW_PREFIXES, _normalize_field_line, _value_matches_expected_row, _normalize_row_by_position, _classify_line_value, _reorder_by_value, _apply_business_dict, _extract_lines, _group_into_rows, _adaptive_y_threshold, _parse_row, _split_name_spec, parse_paddleocr_result, paddleocr_raw_text, _filter_summary_items, _SUMMARY_KEYWORDS_RE, _SUMMARY_IN_REMARK_RE,
)

# ── 引擎实现层（拆分第 5 步迁出）—— 门面 re-export，保证对外导入路径不变 ──
from blueprints.ocr.engines.base import (  # noqa: E402
    BaseOCREngine, DeepSeekResponseTruncated, PROMPT_HR, PROMPT_RULE_SKIP_SUMMARY_ROWS,
    PROMPT_RULE_UNIT_ALIAS, _api_error_detail, _build_yard_rule, _EnvApiKey,
)
from blueprints.ocr.engines.deepseek import DeepSeekEngine  # noqa: E402
from blueprints.ocr.engines.fallback import _try_minimax_fallback  # noqa: E402
from blueprints.ocr.engines.minimax import MiniMaxEngine  # noqa: E402
from blueprints.ocr.engines.moonshot import MoonshotEngine  # noqa: E402
from blueprints.ocr.engines.paddle_minimax import PaddleOCRMiniMaxEngine  # noqa: E402

logger = logging.getLogger('ocr.engine')

# 提示词版本号 —— 改 COMPARE_PROMPT 时同时 bump,事件日志按此版本切分分析
OCR_MATCH_PROMPT_VERSION = 'compare_rows_v3'

# 2026-08-18 v2.3: 业务字段规则纠错 (Direction 1)
# 字段前缀白名单 + 右列首字反查表:
#   字典:常见磅布类表单的字段名前缀(2-4 字);
#   反查:右列首字 -> 期望前缀 (用于 OCR 截断到首字时插回缺失字);
#   例子:右列以「名」开头 -> 应配前缀「品」->「品名」;
#         右列以「度」开头 -> 应配前缀「厚」->「厚度」;
#         右列以「感」开头 -> 应配前缀「手」->「手感」;
#         右列以「布」开头 -> 应配前缀「底」->「底布」。
# 右列首字 -> 期望单字前缀

# 2026-08-18 v2.6: 业务词典加载 (D4)
# 从出货记录统计高频品名, 用于 OCR 残缺输出补全
# (例: 2111 OCR 返回 "磅布", 词表最长匹配 "白磅布三文治")。




# ═══════════════════════════════════════════════════════════════════
# 无表格线# 2026-08-18 v2.4: Direction 2 - 行位置 + 值模式 感知的字段名纠错
# 磅布三文治表单固定结构: 品名/厚度/手感/底布 (top→bottom)
# D1 在以下场景失明:
#   (a) 右列首字为数字(如「1.0mm」) -> D1 反查表无数字入口
#   (b) 完全无前缀 -> D1 Case 2 直接跳过
#   (c) 前缀与期期整词相似度低(「口名」 vs 「品名」 仅 1/3 字匹配, ratio<60)
# D2 用 (行位置 + 值模式) 二级信号纠错。












# 表单分行预处理(磅布三文治等 4 行×2 列表单标签)
# 背景:标签无表格线,DB 检测把同行文字合并、或漏检整行 → 漏字。
#       实测 CLAHE/降阈值对"无表格线"几乎无效,正确解法是重建行结构。
# 做法:检测文字上下边界后等分 N 行,逐行 OCR,再与整图 OCR 择优。
# ═══════════════════════════════════════════════════════════════════

# 表单固定行数(磅布三文治:品名/厚度/手感/底布 4 行)
# 判定"有文字行"的投影阈值系数(相对投影最大值)


# ═══════════════════════════════════════════════════════════════════
# 标签退化类型分派(双轨:子串 + 品类 code)
# 不同退化机制需要不同预处理管线,故用 kind 字符串而非布尔开关。
# ═══════════════════════════════════════════════════════════════════

# 退化类型 kind 取值

# 轨 1:子串白名单(品名包含任一即命中对应 kind)
# 命中本白名单的品名走 KIND_FORM_NOLINES → _extract_form_lines 分行 OCR。
# 已知已知盲点(塑膜反光漏厚度行):见 KIND_FORM_NOLINES 分支 glare 兜底注释
# + memory ocr-form-nolines-glare-fallback-2026-09-02。
# 【2026-09-02 修复】环保磅布三文治 加入 redstamp 白名单。
# 背景:订单 TD-2026-09-02-005(911/司机)image 3804 真机实测 — 环保磅布三文治
# 横版表格标签**常带检验合格红章**(肉眼可见红章盖「15P环保磅布三文治」+「0.6黑色」+
# 「中硬」三行的关键字段)。原 routing 把环保磅布三文治从 KIND_FORM_NOLINES 排除后
# 静默回 None,完全不走 redstamp 擦除 → 红章盖字段仍漏字。
# 同类损失历史:67 条中至少 7 条环保磅布三文治(2412/2413/2215/2234/2256 等)
# 因红章干扰 OCR 严重漏字。
# 修复:加到 _REDSTAMP_VARIANTS,走 commit 8412d03 已建的红章擦除 + 双 pass 取优。
# 表格线 + 默认 _ocr 整图路径不冲突(redstamp 走整图,不分行)。
# 注意:7P环保磅布三文治仍在 _FORM_NOLINES_VARIANTS,因轨 1 按声明顺序先匹配
# _FORM_NOLINES(_FORM_NOLINES_EXCLUDES 已不再包含 环保磅布三文治),子串「环保磅布
# 三文治」也能命中 form_nolines,但 7P 前缀会优先命中 _FORM_NOLINES_VARIANTS 第一项。
# 详见 memory: ocr-eco-pangburger-redstamp-routing-2026-09-02

# 【2026-08-27 修复】已知有表格线标签, 显式排除 — 不会被任何轨命中 form_nolines。
# 背景:订单 TD-2026-08-27-006(879/阿桂)三条「环保磅布三文治」OCR 不全。
# 根因 1:白名单里「磅布三文治」是公共子串, 误中「环保磅布三文治」→ 已删。
# 根因 2:删完后「环保磅布三文治」与 7P 变体共享同一品类 code(0212/021003 等),
#         轨 2 仍命中 form_nolines。
# 【2026-09-02 更新】「环保磅布三文治」已从本集合移除,改走 KIND_REDSTAMP 路径
# (见 _REDSTAMP_VARIANTS 注释)。原因:其横版表格标签常带红章,form_nolines 路径
# 不擦除红章会漏字段;redstamp 走整图 _ocr,对表格线无副作用。

# 轨 2:品类 code 白名单(DeepSeekEngine._classify_product 返回值命中即算)
# 目前仅 form_nolines 有稳定 code;glare/redstamp 以子串轨覆盖。

def ocr_preprocess_kind(product_name: Optional[str]) -> Optional[str]:
    """双轨判定:品名属于哪类退化标签,返回对应预处理 kind。

    返回 'form_nolines' / 'glare' / 'redstamp' / None。

    轨 1:子串匹配(覆盖当前数据)——任一变体子串命中即返回其 kind。
    轨 2:品类 code(覆盖未来未知变体)——仅映射 form_nolines。

    防御:
      - product_name 空/None → None(不抛)
      - 任一轨异常(DB 挂/解析失败)→ 该轨视为未命中,继续下一轨
      - 两轨都未命中 → None
    """
    if not product_name:
        return None

    # 已知有表格线标签 — 显式排除所有 kind(2026-08-27)。
    # 用 startswith 精确匹配: 避免「环保磅布三文治」误中「7P环保磅布三文治」
    # (后者是真正无表格线标签, 应继续命中 form_nolines)。
    for excl in _FORM_NOLINES_EXCLUDES:
        if product_name.startswith(excl):
            return None

    # 轨 1:子串匹配
    for kind, variants in ((KIND_FORM_NOLINES, _FORM_NOLINES_VARIANTS),
                           (KIND_GLARE, _GLARE_VARIANTS),
                           (KIND_REDSTAMP, _REDSTAMP_VARIANTS)):
        try:
            for v in variants:
                if v in product_name:
                    return kind
        except Exception:
            # 子串匹配本身不该抛,防御性 catch 避免污染调用方
            pass

    # 轨 2:DeepSeekEngine._classify_product 查品类 code
    try:
        code = DeepSeekEngine._classify_product(product_name)
        if code is not None and code in _WRINKLE_CATEGORY_CODES:
            return KIND_FORM_NOLINES
    except Exception:
        # DB 异常 / 任何解析错误 → 视为未命中,不阻塞主流程
        pass

    return None


def is_wrinkle_label_category(product_name: Optional[str]) -> bool:
    """[已废弃] 兼容别名:等价于 ocr_preprocess_kind(...) == 'form_nolines'。"""
    return ocr_preprocess_kind(product_name) == KIND_FORM_NOLINES






# ═══════════════════════════════════════════════════════════════════
# 退化类型预处理管线(numpy 手写,不引入新依赖)
#   form_nolines → 不在图级预处理(走 _extract_form_lines 分行 OCR)
#   glare        → 无纺布透明膜反光:多尺度 Retinex 抑制大尺度非均匀光照
#   redstamp     → 杂胶/纯胶红章污染:红域擦成白底,保留黑字
# ═══════════════════════════════════════════════════════════════════














# ═══════════════════════════════════════════════════════════════════
# 知识库：从数据库加载产品名（按长度降序，优先匹配长名）
# ═══════════════════════════════════════════════════════════════════









# ═══════════════════════════════════════════════════════════════════
# PaddleOCR 后处理：文本行 → 结构化 JSON
# ═══════════════════════════════════════════════════════════════════

# 单位映射表（OCR 可能输出各种变体）

# 构建单位关键词正则（按长度降序避免短关键词抢匹）

# 规格特征：含测量值、色号、材质


# ── 自由文本路径:商品表预过滤(2026-09-22 入库页「🤖 智能文本」)────────────
# 把整个 product 表 1145 行塞进 prompt 会拖慢响应 + reasoning 不稳。
# 替代方案:从用户输入里抽 2+ 字中文关键词,LIKE 模糊查 product 表,取
# 命中度最强的前 N 行(默认 15)塞进 prompt 让 LLM 就近匹配。
# 命中数 = 0 时不注入,LLM 自由生成(原行为)。
# 口语虚词:扫中文段时跳过这些字头的(避免「那个」「点的」「面的」污染 LIKE 召回)























# ═══════════════════════════════════════════════════════════════════
# 共享后处理：汇总行二次过滤（安全网）
# ═══════════════════════════════════════════════════════════════════

# 汇总行关键词 — 匹配到任意一个即判定为汇总行

# 汇总行出现在 remark 中的模式（"共150支"被塞进备注）




# ═══════════════════════════════════════════════════════════════════
# 引擎接口
# ═══════════════════════════════════════════════════════════════════

# ═══════════════════════════════════════════════════════════════════
# PaddleOCR 本地引擎
# ═══════════════════════════════════════════════════════════════════

class PaddleOCREngine(BaseOCREngine):
    """PaddleOCR CPU 本地识别引擎。

    首次调用时惰性加载模型（～200MB），后续调用复用。
    """

    MAX_DIMENSION = 2000  # 长边超过此值会等比缩放（防止内存爆炸）

    def __init__(self):
        self._ocr = None
        self._wrinkle_ocr = None

    def _ensure_model(self):
        # torch must be imported before paddleocr on Windows
        # (albumentations → torch DLL loading needs the path warm)
        # 提升到此处的两个 if 块之前 — 之前 `from paddleocr import PaddleOCR` 只在
        # `if self._ocr is None:` 块内,如果某个调用路径下 _ocr 已存在但 _wrinkle_ocr
        # 是 None(例如外部手动重置 _wrinkle_ocr 触发重加载),第二个块就会
        # NameError: name 'PaddleOCR' is not defined,并被外层 try/except 吞掉,
        # 静默退回到默认阈值。提升后两个分支都能拿到名字。
        import torch  # noqa: F401
        from paddleocr import PaddleOCR
        if self._ocr is None:
            # ── 「_ocr」= 订单截图/扫描件 OCR 默认实例 ──
            # 用途:智能添加里出货单/送货单/装车单的整图 OCR(电脑截图、扫描件,
            # 文字清晰、可能有表格线),走 extract_text(kind=None) 默认分支 + Y 聚类。
            # **不要**给实物商品标签用 — 实物标签模糊,需走下面 _wrinkle_ocr。
            self._ocr = PaddleOCR(
                lang='ch',
                use_angle_cls=True,   # 自动纠正旋转/倒置图片
                show_log=False,       # 抑制 PaddleOCR 调试输出
                det_db_thresh=0.2,    # 默认 0.3
                det_db_box_thresh=0.4,  # 默认 0.6 — 关键:调低才能框出小字厚度
                use_dilation=True,    # 连通断裂笔画,利好细小数字
            )
        # ── 「_wrinkle_ocr」= 实物商品标签 OCR 激进实例 ──
        # 用途:行级图 OCR(磅布三文治、杂胶等实物照片),文字可能反光/红章/模糊/字号极小,
        # 由 extract_text(kind='form_nolines' / 'glare' / 'redstamp') 触发。
        # 阈值比 _ocr 更激进(det_db_thresh=0.15 / det_db_box_thresh=0.30),保留弱检;
        # use_dilation 让文字区域更"胖",便于粘连字符切分(磅布三文治左列单字 vs 右列字段)。
        # **不要**给订单截图用 — 该图清晰印刷体,激进阈值会过度切分。
        # _wrinkle_ocr 加载失败时,extract_text 仍可路由回 _ocr(_ensure_model 用 try/except 保护)。
        if self._wrinkle_ocr is None:
            try:
                self._wrinkle_ocr = PaddleOCR(
                    lang='ch',
                    use_angle_cls=True,
                    show_log=False,
                    # 2026-08-18 v2 reverted: 0.20/0.40 在小字右列召回率回归,先保持 0.15/0.30。
                    det_db_thresh=0.15,
                    det_db_box_thresh=0.30,
                    use_dilation=True,
                )
            except Exception as e:
                logger.warning('褶皱 OCR 实例加载失败,回退到默认 _ocr: %s', e)
                self._wrinkle_ocr = self._ocr

    def _resize_if_needed(self, image_bytes):
        """解码为 RGB numpy 数组传给 PaddleOCR。

        2026-08-09 修复:原先直接把原始 bytes 交给 PaddleOCR.ocr(),
        实测小字「厚度：1.0mm」会被整块丢漏(字节解码路径的预处理对细字不友好)。
        改成解码成 numpy RGB 数组后,同样的检测参数即可稳定框出厚度数字。
        同时:超大图等比缩放到长边 ≤ MAX_DIMENSION(防内存爆炸)。
        """
        try:
            img = Image.open(io.BytesIO(image_bytes)).convert('RGB')
            w, h = img.size
            longest = max(w, h)
            if longest > self.MAX_DIMENSION:
                ratio = self.MAX_DIMENSION / longest
                img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
            return np.array(img)
        except Exception:
            # 解码失败就退回原始 bytes,PaddleOCR 自行解码(至多损失小字召回)
            return image_bytes

    def _extract_form_lines(self, image_np: np.ndarray, ocr, bg_color=None):
        """无表格线表单分行 OCR:逐带识别,再按几何坐标把同一行的左列单字
        与右列字段拼回成完整字段行。

        无表格线表单典型结构:左列竖排单字前缀(品/厚/手/底)+ 右列字段
        (名：磅布三文治 / 度：1.2mm / 感：加硬 / 布：磅布三文治)。逐带 OCR
        时左列常被识别成一整个竖向块(如「品厚」),与右列字段失联。本函数收集
        所有带坐标的 OCR 条目,把左列竖向块拆成单字后,按各自 y 坐标与右列字段
        配对前置,从而拼回「品名：磅布三文治」这类完整字段。最后与整图单次
        OCR 择优(字符更多者胜)。

        image_np: numpy RGB (H,W,3) uint8。
        ocr: PaddleOCR 实例(通常用低阈值的 _wrinkle_ocr)。
        返回 (lines, confs):lines 为自上而下、每行已拼回的字段文本列表,
                            confs 为对应置信度列表。异常时回退整图 OCR。
        """
        try:
            if image_np is None or image_np.size == 0 or image_np.ndim != 3:
                return [], []
            img_h, img_w = image_np.shape[:2]
            gray = (0.299 * image_np[..., 0] + 0.587 * image_np[..., 1]
                    + 0.114 * image_np[..., 2]).astype(np.uint8)

            # 先定位标签文字 ROI,避免整袋/整景大图导致分行切到背景。
            y0, y1, x0, x1 = _text_roi(gray, margin=10)
            # ROI 坐标统一加回到全局坐标,保证后续 _cluster_items_to_rows 可复用。
            # 阈值 0.95:只要 ROI 不是几乎全图,就使用 ROI 进行分行。
            if (y1 - y0) * (x1 - x0) < img_h * img_w * 0.95:
                roi_np = image_np[y0:y1, x0:x1]
                gray_roi = gray[y0:y1, x0:x1]
            else:
                roi_np = image_np
                gray_roi = gray
                x0 = y0 = 0

            # 用两套 band 粒度(4 带 + 6 带)分别 OCR,合并后按 y 聚类成 4 行,
            # 每行选最佳字段+最佳前缀拼回。4 带覆盖整行不易漏字段,6 带更细
            # 不易把文字切在边界上,合并可互补不同图的切分偏好。
            def _run_band_ocr(nrows_band):
                bands = _form_row_bands(gray_roi, nrows_band)
                band_items = []
                for a, b in bands:
                    res = ocr.ocr(roi_np[a:b], cls=True)
                    if not res or not res[0]:
                        continue
                    for item in res[0]:
                        if not item or len(item) < 2:
                            continue
                        box, payload = item[0], item[1]
                        txt = payload[0] if payload else ''
                        conf = payload[1] if len(payload) > 1 else 1.0
                        if not txt or not txt.strip():
                            continue
                        pts = np.asarray(box, dtype=np.float64)
                        xc = float(pts[:, 0].mean()) + x0
                        yc = float(pts[:, 1].mean()) + a + y0   # 转回全局 y
                        h_box = float(pts[:, 1].max() - pts[:, 1].min())
                        w_box = float(pts[:, 0].max() - pts[:, 0].min())
                        band_items.append((txt.strip(), float(conf), xc, yc, h_box, w_box))
                return band_items

            items = _run_band_ocr(_FORM_ROWS) + _run_band_ocr(_FORM_ROWS + 2)
            row_lines, row_confs = self._cluster_items_to_rows(
                items, _FORM_ROWS, gray_roi, roi_np.shape[1], roi_np.shape[0])

            # 对照:在 ROI 上做整图单次 OCR(同一低阈值实例),仅在分行拼回无产出时兜底
            full_res = ocr.ocr(roi_np, cls=True)
            full_lines, full_confs = [], []
            if full_res and full_res[0]:
                for item in full_res[0]:
                    if not item or len(item) < 2:
                        continue
                    payload = item[1]
                    txt = payload[0] if payload else ''
                    conf = payload[1] if len(payload) > 1 else 1.0
                    if txt and txt.strip():
                        full_lines.append(txt.strip())
                        full_confs.append(float(conf))

            # 2026-08-18 v2.3: 对每行应用字段规范化(方向 1)。
            # 这种规范化在 _extract_form_lines 末尾应用,不改 cluster 内部逻辑。
            row_lines = [_normalize_field_line(ln) for ln in row_lines]
            full_lines = [_normalize_field_line(ln) for ln in full_lines]

            # 2026-08-18 v2.4: Direction 2 - 行位置 + 值模式 感知纠错。
            # D1 以右列首字为唯一信号, 对数字开头/无前缀/低相似度场景失明。
            # D2 以「行位置(磅布三文治固定顺序品名/厚度/手感/底布) +
            # 值模式」二级信号纠错。
            row_lines = _normalize_row_by_position(row_lines, nrows=_FORM_ROWS)
            full_lines = _normalize_row_by_position(full_lines, nrows=_FORM_ROWS)

            # 2026-08-18 v2.5: Direction 3 - 值驱动行重排序。
            # 2111 这类图中 OCR 把厚度值错放到品名行 (值串行), D2 按行位置纠错无能为力。
            # D3 不依赖行位置, 而按值模式识别后按字段顺序输出。
            row_lines = _reorder_by_value(row_lines, nrows=_FORM_ROWS)
            full_lines = _reorder_by_value(full_lines, nrows=_FORM_ROWS)

            # 2026-08-18 v2.6: Direction 4 - 业务词典补全 (针对 OCR 残缺输出)。
            # 仅对品名行应用 (其他字段如厚度/手感/底布都是结构化数据, 不补全)。
            row_lines = _apply_business_dict(row_lines)
            full_lines = _apply_business_dict(full_lines)

            # 2026-08-19: 移除 v2.6.1 (基于图片背景色加色字前缀)。
            # 背景色由调用方 (ocr_pipeline.extract_ocr / 移动端上传端点) 单独检测,
            # 并通过 [标签背景: 黑色|白色] 后缀写到 ocr_text 末尾 + image.bg_color 列;
            # 不再污染 OCR 文本里的「品名」「底布」value.

            # 分行拼回是专为无表格线表单设计的修复(解决漏行/行合并),
            # 但切带边界仍可能截断字段。整图 OCR 负责补回这类字段。
            if row_lines and full_lines:
                return self._merge_form_candidates(
                    row_lines, row_confs, full_lines, full_confs)
            if row_lines:
                return row_lines, row_confs
            return full_lines, full_confs
        except Exception as e:
            logger.warning('表单分行 OCR 失败,回退整图: %s', e)
            try:
                full_res = ocr.ocr(image_np, cls=True)
                lines, confs = [], []
                if full_res and full_res[0]:
                    for item in full_res[0]:
                        if not item or len(item) < 2:
                            continue
                        payload = item[1]
                        txt = payload[0] if payload else ''
                        conf = payload[1] if len(payload) > 1 else 1.0
                        if txt and txt.strip():
                            lines.append(txt.strip())
                            confs.append(float(conf))
                return lines, confs
            except Exception:
                return [], []

    @staticmethod
    def _merge_form_candidates(row_lines, row_confs, full_lines, full_confs):
        """逐行合并分行与整图 OCR 结果，优先选择信息更完整的字段。"""
        def score(line, confidence):
            if not (line or '').strip():
                return -1.0
            value = line.strip()
            score = float(confidence or 0.0)
            if any(value.startswith(prefix + '：') or value.startswith(prefix + ':')
                   for prefix in _FORM_ROW_PREFIXES):
                score += 20.0
            if re.search(r'\b\d+(?:\.\d+)?\s*m?m\b', value, re.IGNORECASE):
                score += 8.0
            score += min(len(value), 30) * 0.05
            return score

        merged_lines = []
        merged_confs = []
        length = max(len(row_lines), len(full_lines))
        for index in range(length):
            candidates = []
            if index < len(row_lines):
                candidates.append((row_lines[index],
                                   row_confs[index] if index < len(row_confs) else 0.0))
            if index < len(full_lines):
                candidates.append((full_lines[index],
                                   full_confs[index] if index < len(full_confs) else 0.0))
            if not candidates:
                merged_lines.append('')
                merged_confs.append(1.0)
                continue
            best_line, best_conf = max(candidates, key=lambda item: score(*item))
            merged_lines.append(best_line)
            merged_confs.append(best_conf)
        return merged_lines, merged_confs

    def _cluster_items_to_rows(self, items, nrows, gray, img_w, img_h):
        """无表格线表单拼回:合并去重 + 按 y 聚类成 nrows 行 + 每行选最佳字段+前缀。

        多粒度 band OCR 后同一字段/前缀可能被多次识别,或左列单字被合并成
        竖向块(如「品厚」「厚手底」)。本函数:
          1) 拆分竖向多字块为单字;
          2) 对 y 接近且文本相同/包含的条目去重,保留更长/更置信者;
          3) 按 y 坐标找最大 gap 切分成 nrows 行;
          4) 每行内选字符最多的含冒号条目作为字段,选最短靠左的无冒号条目
             作为前缀,拼回完整字段行。
        无含冒号字段时退化为 _simple_rows。返回 (lines, confs)。
        """
        if not items:
            return [], []

        # 1) 拆分竖向合并块
        expanded = []
        for txt, conf, xc, yc, hb, wb in items:
            n = len(txt)
            if n >= 2 and hb > 1.8 * max(wb, 1.0):
                for i, ch in enumerate(txt):
                    yy = (yc - hb / 2.0) + (i + 0.5) * (hb / n)
                    expanded.append((ch, conf, xc, yy, hb / n, wb))
            else:
                expanded.append((txt, conf, xc, yc, hb, wb))

        # 2) 去重:按 y 接近 + 文本相同/包含
        expanded.sort(key=lambda t: t[3])
        deduped = []
        for it in expanded:
            txt, conf, xc, yc, hb, wb = it
            merged = False
            for i, d in enumerate(deduped):
                dtxt, dconf, dxc, dyc, dhb, dwb = d
                y_overlap = abs(yc - dyc) < max(hb, dhb) * 0.7
                text_same = (txt == dtxt or txt in dtxt or dtxt in txt)
                if y_overlap and text_same:
                    if len(txt) > len(dtxt) or (len(txt) == len(dtxt) and conf > dconf):
                        deduped[i] = it
                    merged = True
                    break
            if not merged:
                deduped.append(it)

        # 3) 按 y 最大 gap 切分 nrows 行
        if len(deduped) < nrows:
            return self._simple_rows(deduped)
        ys = [t[3] for t in deduped]
        gaps = [(ys[i + 1] - ys[i], i) for i in range(len(ys) - 1)]
        gaps.sort(reverse=True)
        split_indices = sorted([idx for _, idx in gaps[:nrows - 1]])
        split_ys = [(ys[idx] + ys[idx + 1]) / 2.0 for idx in split_indices]

        rows = [[] for _ in range(nrows)]
        for it in deduped:
            y = it[3]
            r = 0
            while r < nrows - 1 and y > split_ys[r]:
                r += 1
            rows[r].append(it)

        # 4) 每行选最佳字段 + 最佳前缀
        lines, confs = [], []
        for r in rows:
            if not r:
                continue
            fields = [t for t in r if ('：' in t[0] or ':' in t[0])]
            prefixes = [t for t in r if ('：' not in t[0] and ':' not in t[0])]
            if not fields:
                # 无字段:行内按 x 拼接兜底
                r.sort(key=lambda t: t[2])
                lines.append(''.join(t[0] for t in r))
                confs.append(sum(t[1] for t in r) / len(r))
                continue

            # 字段:字符最多(信息最完整)且置信度高
            fields.sort(key=lambda t: (-len(t[0]), -t[1]))
            field_txt, field_conf = fields[0][0], fields[0][1]

            prefix = ''
            if prefixes:
                # 前缀:短(<=3 字)、靠左、置信度高
                prefixes.sort(key=lambda t: (len(t[0]), t[2], -t[1]))
                pre = prefixes[0][0]
                if len(pre) <= 3:
                    prefix = pre
                    field_conf = (field_conf + prefixes[0][1]) / 2.0
            lines.append(prefix + field_txt)
            confs.append(field_conf)
        return lines, confs

    @staticmethod
    def _simple_rows(items):
        """非两栏退化:按 yc 聚类成行、行内按 x 从左到右拼接。"""
        if not items:
            return [], []
        items_sorted = sorted(items, key=lambda t: t[3])
        # 行距阈值取相邻 yc 差的中位数,避免把多行压成一行
        ys = [t[3] for t in items_sorted]
        gaps = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
        row_gap = max(8.0, float(np.median(gaps)) * 0.6) if gaps else 20.0
        rows = []
        for it in items_sorted:
            txt, conf, xc, yc = it[0], it[1], it[2], it[3]
            if rows and yc <= rows[-1]['max_yc'] + row_gap:
                rows[-1]['items'].append(it)
                rows[-1]['max_yc'] = max(rows[-1]['max_yc'], yc)
            else:
                rows.append({'items': [it], 'max_yc': yc})
        lines, confs = [], []
        for r in rows:
            r['items'].sort(key=lambda t: t[2])
            line = ''.join(t[0] for t in r['items'])
            c = [t[1] for t in r['items']]
            lines.append(line)
            confs.append(sum(c) / len(c))
        return lines, confs

    @staticmethod
    def _collect(result):
        """从 PaddleOCR 的 ocr() 返回值收集合并行文本与置信度。

        返回 (lines, confs):lines 为各非空文本(已 strip),confs 为对应 float。
        """
        lines, confs = [], []
        if result and result[0]:
            for item in result[0]:
                if item and len(item) >= 2:
                    t = item[1][0]
                    if t and t.strip():
                        lines.append(t.strip())
                    try:
                        confs.append(float(item[1][1]))
                    except (TypeError, ValueError):
                        pass
        return lines, confs

    @staticmethod
    def _pick_better_ocr(orig_lines, orig_confs, pre_lines, pre_confs):
        """redstamp 两遍 OCR 取优:按 (行数, 字符总数, 已知字段前缀数) 综合打分。

        背景(2026-08-28):
        _suppress_red_stamp 的 faded_red 通道阈值过宽,误擦标签文字(如「软性」),
        导致擦除图 OCR 在 60% 样本里反而比原图 OCR 漏字更多。但擦除图偶尔能修对
        红章盖住的字(如 1.0 → 1.0),不能完全抛弃。

        综合打分 = (line_count, total_chars, known_prefix_bonus)
        高者胜。同分时原图胜(更保守,避免擦除图随机性引入噪声)。

        Args:
            orig_lines / orig_confs: 原图 OCR 结果。
            pre_lines / pre_confs: 红章擦除后 OCR 结果。

        Returns:
            (winner_lines, winner_confs): 取优后的结果。
        """
        def score(lines):
            if not lines:
                return (-1, -1, -1)
            n_lines = len(lines)
            total_chars = sum(len(l) for l in lines)
            # 已知业务字段前缀加权(品名/规格/颜色/厚度/手感/底布),鼓励提取完整结构
            known_prefixes = ('品名', '规格', '颜色', '厚度', '手感', '底布', '成份', '克重')
            prefix_bonus = sum(1 for l in lines
                              if any(p in l for p in known_prefixes))
            return (n_lines, total_chars, prefix_bonus)

        s_orig = score(orig_lines)
        s_pre = score(pre_lines)
        # 同分时原图胜(更保守)
        if s_pre > s_orig:
            return list(pre_lines), list(pre_confs)
        return list(orig_lines), list(orig_confs)

    @staticmethod
    def _pick_best_of_n(passes):
        """多 pass OCR 取优(2026-09-02):用于 KIND_REDSTAMP 三遍 OCR 合并。

        输入:passes = [(lines1, confs1), (lines2, confs2), (lines3, confs3), ...]
        打分 = (thickness_pattern, line_count, total_chars, prefix_bonus),高者胜。
        同分时索引小的胜(原图 > 红章擦除 > 锐化版,越靠后越激进/噪声越多)。

        背景:环保杂胶 / 杂胶 / 纯胶等橡胶类商品的标签含印刷体+手写体混排。
        PaddleOCR 对手写数字识别弱,不同锐化参数能捕捉不同字符(实测:r2p200 抓
        「4」,r4p300 抓「1」)。整体取优至少能拿到 1 个数字。

        【2026-09-14 改进】加 thickness_pattern_bonus(权重 1000):
          形如「数字.数字」(0.8/1.0/1.2 等厚度规格)的字符在原图常被串扰成
          「928 / #08 / 9750-8707」(红章污染),而擦除图/锐化图能恢复正确的
          0.8/1.0,但字符总数比污染版少 → 旧打分输给原图。
          实测订单 1001/record 2805 三张图: orig(928-黑色)13 字符胜 pre(0.8-黑色)10 字符。
          加 thickness_pattern_bonus 后: pre 命中「0.8」+1000 → pre 稳胜 orig。
        排序键优先级:thickness_pattern > 行数 > 字符数 > 前缀数。

        Args:
            passes: list of (lines, confs) tuples,按"保守→激进"顺序排列。
        Returns:
            (winner_lines, winner_confs): 最高分 pass 的结果。
        """
        # 厚度模式: 数字.数字(如 0.8 / 1.0 / 1.2 / 0.6 等)
        # 用 re.compile 缓存到闭包避免重复编译
        import re as _re_thick
        _thickness_pat = _re_thick.compile(r'\d+\.\d+')

        def score(lines):
            if not lines:
                return (-1, -1, -1, -1)
            n_lines = len(lines)
            total_chars = sum(len(l) for l in lines)
            known_prefixes = ('品名', '规格', '颜色', '厚度', '手感', '底布', '成份', '克重')
            prefix_bonus = sum(1 for l in lines
                              if any(p in l for p in known_prefixes))
            # 厚度模式计数:多行算多次(如「0.8黑色」+「1.0」算 2 次)
            thickness_pattern = sum(
                len(_thickness_pat.findall(l)) for l in lines)
            return (thickness_pattern, n_lines, total_chars, prefix_bonus)

        best_score = (-1, -1, -1, -1)
        best_idx = -1
        for idx, (lines, confs) in enumerate(passes):
            s = score(lines)
            if s > best_score:
                best_score = s
                best_idx = idx
        if best_idx < 0:
            return [], []
        return list(passes[best_idx][0]), list(passes[best_idx][1])

    def _resolve_kind(self, preprocess_kind, apply_wrinkle_enhance):
        """统一 kind 入参:优先 preprocess_kind;旧参数 apply_wrinkle_enhance=True
        等价于 'form_nolines'(向后兼容别名)。"""
        if preprocess_kind:
            return preprocess_kind
        if apply_wrinkle_enhance:
            return KIND_FORM_NOLINES
        return None

    @log_ocr_call('ocr.paddle', evt='extract_text',
                  failed_if=lambda r: not r,          # 失败时吞异常返回空串
                  payload=image_payload, outcome=text_outcome)
    def extract_text(self, image_bytes, preprocess_kind=None,
                     apply_wrinkle_enhance: bool = False):
        """只做 OCR 提取纯文本(换行拼接),供行级/整单匹配复用。

        Args:
            image_bytes: 图片字节流。
            preprocess_kind: 退化类型预处理开关,取值见 KIND_* 常量。
              'form_nolines' → 分行 OCR(逐行识别避免行合并/漏行)
              'glare'        → 反光抑制后 OCR(无纺布)
              'redstamp'     → 红章擦除后 OCR(杂胶/纯胶)
              None/其它      → 默认 _ocr(老路径,完全向后兼容)
            apply_wrinkle_enhance: [已废弃] 兼容别名,True 等价于
              preprocess_kind='form_nolines'。

        行为契约:
          - 默认 None,老调用方零感知。
          - _wrinkle_ocr 加载失败时,_ensure_model 已 try/except 回退到 _ocr。
          - 预处理异常由各 _suppress_* 内部捕获返回原图,不抛。
          - 异常路径与原版一致(吞错返回 '')。
        """
        kind = self._resolve_kind(preprocess_kind, apply_wrinkle_enhance)
        try:
            self._ensure_model()
            resized = self._resize_if_needed(image_bytes)
            if kind == KIND_FORM_NOLINES:
                # 无表格线表单:分行 OCR(逐行识别,避免行合并/漏行),结果再与
                # 整图 OCR 择优(字符更多者胜)。详见 _extract_form_lines。
                # _resize_if_needed 已返回 numpy RGB 数组;解码失败时才回退 bytes。
                if isinstance(resized, (bytes, bytearray)):
                    img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
                else:
                    img_np = resized
                ocr = (self._wrinkle_ocr or self._ocr)
                # 一次性算 bg_color, 传入分行 OCR 内部用于色字补全 (D5)。
                bg_color = _detect_bg_color_from_np(img_np)
                lines, confs = self._extract_form_lines(img_np, ocr, bg_color=bg_color)
                # 【2026-09-02】form_nolines glare 兜底(必须与 extract_text_with_conf
                # 的 KIND_FORM_NOLINES 分支保持严格同构 — /re-ocr 按钮走后者)。
                # ─────────────────────────────────────────────────────────
                # 根因:黑磅布三文治/白磅布三文治/B级磅布三文治/7P环保磅布三文治
                # 常被塑膜包裹,塑膜反光干扰 PaddleOCR band 第 2 行(厚度)。
                # 案例:订单 TD-2026-09-02-002 / image 3788 / f888b1ab...jpg
                #  - 原图 form_nolines → [品名, (空), 手感, 底布] ← 漏「厚度:1.0mm」
                #  - glare 抑制图       → [(空), 厚度, 手感, 底布] ← 偶尔丢品名
                #  - 合并后            → [品名, 厚度:1.0mm, 手感, 底布] ← 完整
                # 同构修复:本路径与 commit 8412d03 (redstamp 双 pass 取优) 同构,
                # 但 redstamp 是整图取优,本路径必须逐行合并才能既保留原图清
                # 晰字段又补回 glare 找回的字段。
                # 详见 memory: ocr-form-nolines-glare-fallback-2026-09-02
                # 调优政策: ocr-failure-tuning-process
                # 同类隐患(67 条历史中 14 条曾因此 yellow/red):
                #   product_name IN ('黑磅布三文治', '白磅布三文治',
                #                     'B级 磅布三文治', '7P环保磅布三文治')
                # 防回归:tests/test_form_nolines_glare_fallback.py (6 项)
                # ─────────────────────────────────────────────────────────
                try:
                    glare_np = _suppress_glare(img_np)
                    if glare_np is not img_np:
                        glare_lines, glare_confs = self._extract_form_lines(
                            glare_np, ocr, bg_color=bg_color)
                        if glare_lines:
                            lines, confs = self._merge_form_candidates(
                                lines, confs, glare_lines, glare_confs)
                except Exception:
                    # 兜底路径异常 → 静默用原图结果,不影响主流程
                    pass
            elif kind in (KIND_GLARE, KIND_REDSTAMP):
                # 反光/红章:图级预处理(擦除退化)后走默认 _ocr。
                if isinstance(resized, (bytes, bytearray)):
                    img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
                else:
                    img_np = resized
                ocr = self._ocr
                if kind == KIND_REDSTAMP:
                    # 【2026-08-28】红章擦除 60% 样本漏字(误擦「软性」等标签文字)。
                    # OCR 两次取优: 原图通常保留更多字段, 擦除图偶尔修对红章盖住的字。
                    # 【2026-09-02】加第 3 遍 OCR = 锐化版,捕捉「环保杂胶/杂胶/纯胶」
                    # 等橡胶类商品常见的「印刷体+手写体」混排 — 工人手填厚度数字时
                    # PaddleOCR 弱,不同锐化参数能抓不同字符(r2p200 → 「4」,r4p300 → 「1」)。
                    # 三遍 OCR 整体取优:按 (line_count, total_chars, prefix_bonus)
                    # 打分,同分时原图胜(更保守)。
                    # 详见 memory: ocr-handwritten-paddleocr-fallback-2026-09-02
                    # 【2026-09-14】打分首键加 thickness_pattern(数字.数字),让擦除图
                    # 修对的 0.8 厚度压过原图 928 错读;附行级修补把 orig 品名行拼回去
                    # (擦除图常把品名前缀 LB 一并擦掉,见 test_redstamp_thickness_pattern_pick
                    # + extract_text_with_conf 同款分支)。
                    orig_lines, orig_confs = self._collect(ocr.ocr(img_np, cls=True))
                    pre = _preprocess_for_kind(img_np, kind)
                    pre_lines, pre_confs = self._collect(ocr.ocr(pre, cls=True))
                    sharp = _sharpen_for_ocr(img_np)
                    sharp_lines, sharp_confs = self._collect(ocr.ocr(sharp, cls=True))
                    # 【2026-10-07】灰度 pass:直接对原图 RGB 转灰度去掉红色
                    # 通道污染,实测 order 1001 record 6029「0.舌」→ 「0.6」
                    # 直接修复。**不要用红章擦除版做灰度**(红章擦除把小数点
                    # 一起擦掉变成 06,见 record 5952 实测)。
                    gray_lines, gray_confs = self._collect(
                        ocr.ocr(_to_grayscale(img_np), cls=True))
                    lines, confs = self._pick_best_of_n([
                        (orig_lines, orig_confs),
                        (pre_lines, pre_confs),
                        (sharp_lines, sharp_confs),
                        (gray_lines, gray_confs),
                    ])
                    # 行级修补:winner 含厚度但首行短于 orig → 从 orig 借首行
                    # 必须与 extract_text_with_conf 的 KIND_REDSTAMP 分支严格同构。
                    # 判定:winner 首行不是 orig 首行的子串(说明品名前缀 LB 等被擦除)。
                    if lines and orig_lines and lines is not orig_lines:
                        import re as _re_fix
                        winner_has_thickness = any(
                            _re_fix.search(r'\d+\.\d+', _l) for _l in lines)
                        orig_first = orig_lines[0]
                        winner_first = lines[0] if lines else ''
                        # winner 首行不是 orig 首行的子串 → 修补(借 orig 首行)
                        if (winner_has_thickness
                                and winner_first
                                and orig_first not in winner_first
                                and orig_first != winner_first):
                            # 把 orig 首行替换 winner 首行,保留 winner 其它行(含厚度)
                            lines = [orig_first] + [
                                _l for _l in lines if _l != winner_first]
                else:
                    pre = _preprocess_for_kind(img_np, kind)
                    lines, _confs = self._collect(ocr.ocr(pre, cls=True))
            else:
                ocr = self._ocr
                lines, _confs = self._collect(ocr.ocr(resized, cls=True))
            if not lines:
                return ''
            text = '\n'.join(lines)
            # 2026-08-09 修复:小字「厚度：1.0mm」常被识别成「度：1.0mm」(缺"厚"),
            # 这里补回"厚"字,让下游 AI 判别的厚度规则能稳定命中。
            import re as _re
            text = _re.sub(r'(?m)^\s*度\s*[:：]\s*(\d+\.?\d*)\s*mm?\s*$',
                           r'厚度：\1mm', text)
            return text
        except Exception as e:
            logger.exception('PaddleOCR extract_text failed: %s', e)
            return ''

    def extract_text_with_conf(self, image_bytes, preprocess_kind=None,
                               apply_wrinkle_enhance: bool = False):
        """与 extract_text 类似,但额外返回平均置信度 (0~1)。

        用途:移动端 Task 6,ocr 置信度低时(模糊图)在 reason 上追加提示,
        引导用户重拍。

        Args:
            image_bytes: 图片字节流。
            preprocess_kind: 退化类型预处理开关(同 extract_text)。
            apply_wrinkle_enhance: [已废弃] 兼容别名。

        Returns:
            (text, avg_conf): text 为拼接后的 OCR 纯文本(与 extract_text 行为一致
            —— 含「厚度」字补回);avg_conf 为所有非空文本行的平均置信度。
            失败或无文字时 avg_conf=1.0(不触发模糊提示)。
        """
        kind = self._resolve_kind(preprocess_kind, apply_wrinkle_enhance)
        try:
            self._ensure_model()
            resized = self._resize_if_needed(image_bytes)
            if kind == KIND_FORM_NOLINES:
                # 同 extract_text:无表格线表单走分行 OCR,并带置信度。
                if isinstance(resized, (bytes, bytearray)):
                    img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
                else:
                    img_np = resized
                ocr = (self._wrinkle_ocr or self._ocr)
                bg_color = _detect_bg_color_from_np(img_np)
                lines, confs = self._extract_form_lines(img_np, ocr, bg_color=bg_color)
                # 【2026-09-02】form_nolines glare 兜底(出货页 ↻重 OCR 按钮路径)。
                # ─────────────────────────────────────────────────────────
                # 必须与 extract_text 的 KIND_FORM_NOLINES 分支严格同构 ——
                # /re-ocr 端点(出货页 ↻重 OCR 按钮)走 extract_text_with_conf,
                # 如果只修 extract_text 会绕过兜底(首次修复就漏了这里,见
                # test 6: test_extract_text_with_conf_also_has_glare_fallback)。
                # ─────────────────────────────────────────────────────────
                # 根因/案例/同类隐患/防回归:见 extract_text 同款注释块
                # 详见 memory: ocr-form-nolines-glare-fallback-2026-09-02
                # ─────────────────────────────────────────────────────────
                try:
                    glare_np = _suppress_glare(img_np)
                    if glare_np is not img_np:
                        glare_lines, glare_confs = self._extract_form_lines(
                            glare_np, ocr, bg_color=bg_color)
                        if glare_lines:
                            lines, confs = self._merge_form_candidates(
                                lines, confs, glare_lines, glare_confs)
                except Exception:
                    pass
            elif kind in (KIND_GLARE, KIND_REDSTAMP):
                if isinstance(resized, (bytes, bytearray)):
                    img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
                else:
                    img_np = resized
                ocr = self._ocr
                if kind == KIND_REDSTAMP:
                    # 【2026-08-28】与 extract_text 一致:红章擦除 60% 漏字,
                    # OCR 两次取优(原图+擦除图)。
                    # 【2026-09-02】三遍 OCR(原图+擦除+锐化),与 extract_text 严格同构,
                    # 见 extract_text 的 KIND_REDSTAMP 注释 + memory
                    # ocr-handwritten-paddleocr-fallback-2026-09-02。
                    orig_lines, orig_confs = self._collect(ocr.ocr(img_np, cls=True))
                    pre = _preprocess_for_kind(img_np, kind)
                    pre_lines, pre_confs = self._collect(ocr.ocr(pre, cls=True))
                    sharp = _sharpen_for_ocr(img_np)
                    sharp_lines, sharp_confs = self._collect(ocr.ocr(sharp, cls=True))
                    # 【2026-10-07】灰度 pass:直接对原图 RGB 转灰度去掉红色
                    # 通道污染,实测 order 1001 record 6029「0.舌」→ 「0.6」
                    # 直接修复。**不要用红章擦除版做灰度**(红章擦除把小数点
                    # 一起擦掉变成 06,见 record 5952 实测)。
                    gray_lines, gray_confs = self._collect(
                        ocr.ocr(_to_grayscale(img_np), cls=True))
                    lines, confs = self._pick_best_of_n([
                        (orig_lines, orig_confs),
                        (pre_lines, pre_confs),
                        (sharp_lines, sharp_confs),
                        (gray_lines, gray_confs),
                    ])
                    # 【2026-09-14】行级修补:擦除/锐化图常把品名前缀(LB 等)一并擦掉,
                    # 而原图保留了完整品名行;打分函数只择一 → winner 含厚度但缺品名。
                    # 修补规则:winner 含 数字.数字 厚度行 + 首行短于 orig 最长行 ≥3 字符
                    # → 用 orig 最长行(通常是品名)替换 winner 首行。
                    # 与 extract_text 的 KIND_REDSTAMP 分支严格同构(见对应注释)。
                    if lines and orig_lines and lines is not orig_lines:
                        import re as _re_fix
                        winner_has_thickness = any(
                            _re_fix.search(r'\d+\.\d+', _l) for _l in lines)
                        orig_first = orig_lines[0]
                        winner_first = lines[0] if lines else ''
                        # winner 首行不是 orig 首行子串 → 修补(借 orig 首行)
                        if (winner_has_thickness
                                and winner_first
                                and orig_first not in winner_first
                                and orig_first != winner_first):
                            lines = [orig_first] + [
                                _l for _l in lines if _l != winner_first]
                            # confs 同步:借用 orig 首行置信度,其余用 winner 原置信度
                            orig_first_conf = (orig_confs[0]
                                               if orig_confs else 0.95)
                            tail_confs = confs[1:] if len(confs) > 1 else []
                            confs = [orig_first_conf] + tail_confs
                            if len(confs) != len(lines):
                                confs = [0.95] * len(lines)
                else:
                    pre = _preprocess_for_kind(img_np, kind)
                    lines, confs = self._collect(ocr.ocr(pre, cls=True))
            else:
                ocr = self._ocr
                lines, confs = self._collect(ocr.ocr(resized, cls=True))
            text = '\n'.join(lines)
            # 2026-08-09 修复:小字「厚度：1.0mm」常被识别成「度：1.0mm」(缺"厚"),
            # 这里补回"厚"字,与 extract_text 行为保持一致。
            import re as _re
            text = _re.sub(r'(?m)^\s*度\s*[:：]\s*(\d+\.?\d*)\s*mm?\s*$',
                           r'厚度：\1mm', text)
            avg_conf = sum(confs) / len(confs) if confs else 1.0
            return text, avg_conf
        except Exception as e:
            logger.exception('PaddleOCR extract_text_with_conf failed: %s', e)
            return '', 1.0

    @log_ocr_call('ocr.paddle', evt='recognize',
                  failed_if=lambda r: not (r or {}).get('success'),
                  payload=image_payload, outcome=items_outcome)
    def recognize(self, image_bytes, filename=''):
        try:
            self._ensure_model()
            resized = self._resize_if_needed(image_bytes)
            result = self._ocr.ocr(resized, cls=True)

            if not result or not result[0]:
                return {'success': True, 'items': [], 'ocr_text': ''}

            items = parse_paddleocr_result(result)
            items, _removed = _filter_summary_items(items)
            # 2026-10-21: 回传 ocr_text 让「同仓库流转」检查覆盖纯本地引擎
            return {
                'success': True,
                'items': items,
                'ocr_text': paddleocr_raw_text(result),
            }

        except ImportError:
            return {
                'success': False,
                'error': 'PaddleOCR 未安装',
                'hint': '请运行: pip install paddleocr'
            }
        except MemoryError:
            return {
                'success': False,
                'error': '图片过大导致内存不足',
                'hint': '请使用较小的图片（建议 < 5MB）或切换到 Moonshot 云端识别'
            }
        except Exception as e:
            logger.exception('PaddleOCR 识别失败: %s', e)
            return {
                'success': False,
                'error': f'本地识别失败：{type(e).__name__}',
                'hint': '请尝试使用 Moonshot 云端识别，或换一张更清晰的图片'
            }


# 2026-08-09 改造:删掉本地硬编码的 CLASS_FALLBACK_KEYWORDS,
# 改用 models.category_prompt._load_level3_keywords() 从 DB 派生。
# 旧的分类关键字表是历史包袱,与 models 里的 FALLBACK_CATEGORY_KEYWORDS
# 已发生 drift;统一为 DB 派生后,两路分类器自动跟随 product_categories 表。

# ═══════════════════════════════════════════════════════════════════
# 引擎工厂
# ═══════════════════════════════════════════════════════════════════

_engine_cache = {}
_VALID_ENGINES = ('moonshot', 'paddleocr', 'deepseek', 'minimax', 'paddleocr_minimax')
# 非法引擎提示语的唯一真源：三页 ai-recognize 端点共用，加引擎只改这两处。
VALID_ENGINES_HINT = '请使用 ' + '、'.join(f'"{e}"' for e in _VALID_ENGINES[:-1]) + f' 或 "{_VALID_ENGINES[-1]}"'

# 引擎 → 当前活跃模型(防回归参考表)
# 维护原则:DeepSeek/Moonshot/MiniMax 偶尔下线旧模型,出现 400 + "model not found" 时来这里对照,
# 到对应平台 docs 查最新清单后改对应引擎类的 MODEL 常量。
_ACTIVE_MODELS = {
    'moonshot': 'kimi-k2.6',
    'deepseek': 'deepseek-v4-flash',  # v4-pro 备选,价格 10x
    'paddleocr': '(本地模型,无需 token)',
    'minimax': 'MiniMax-M3',
    'paddleocr_minimax': 'MiniMax-M3(+PaddleOCR,DeepSeek fallback)',  # 2026-10-04 出货页新选项
}


def get_ocr_engine(engine_name=None):
    """获取 OCR 引擎实例（单例缓存）。

    Args:
        engine_name: 'moonshot' | 'paddleocr' | 'deepseek' | 'minimax' | 'paddleocr_minimax'，
                     None 时读 .env 的 OCR_BACKEND。

    Returns:
        BaseOCREngine 实例。
    """
    if engine_name is None:
        engine_name = os.environ.get('OCR_BACKEND', 'moonshot')
    engine_name = engine_name.lower().strip()

    if engine_name not in _VALID_ENGINES:
        raise ValueError(
            f'不支持的 OCR 引擎: {engine_name}，' + VALID_ENGINES_HINT
        )

    if engine_name not in _engine_cache:
        if engine_name == 'moonshot':
            _engine_cache[engine_name] = MoonshotEngine()
        elif engine_name == 'deepseek':
            _engine_cache[engine_name] = DeepSeekEngine()
        elif engine_name == 'minimax':  # 2026-09-17 新增,DeepSeek 截断 fallback
            _engine_cache[engine_name] = MiniMaxEngine()
        elif engine_name == 'paddleocr_minimax':  # 2026-10-04 出货页新选项
            _engine_cache[engine_name] = PaddleOCRMiniMaxEngine()
        else:
            try:
                _engine_cache[engine_name] = PaddleOCREngine()
            except ImportError as e:
                raise RuntimeError(
                    'PaddleOCR 未安装。请运行: pip install paddleocr'
                ) from e
            except Exception as e:
                raise RuntimeError(f'PaddleOCR 初始化失败: {e}') from e

    return _engine_cache[engine_name]
