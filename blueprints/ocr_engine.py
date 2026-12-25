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
    _sharpen_for_ocr, _sharpen_strong_for_ocr, _to_grayscale, _upscale_for_form_ocr,
    _r_channel_for_redstamp,
    detect_red_stamp_ratio, RED_STAMP_MIN_RATIO,
    PANGU_FAMILY_ECO, PANGU_FAMILY_PLAIN, pangbu_family,
    eco_pangbu_table_family,
    SKEW_MIN_ANGLE, SKEW_MAX_ANGLE, estimate_skew_angle, deskew_image,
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
# 【2026-12-14 更正】7P环保磅布三文治 已从 _FORM_NOLINES_VARIANTS 移除。
# 原注释假设「7P 是无表格线标签, 7P 前缀会优先命中 form_nolines」与实测不符:
# 3 张真实图(img 2198/2203/2337)全是带外框+横线+竖分隔线的横版表格, 分行 OCR
# 实测 0/3 读不出厚度(输出「厚度：1」截断), 整图 3/3 正确。现经子串「环保磅布
# 三文治」命中 _REDSTAMP_VARIANTS → 图像红章确认(有章擦除/无章降级整图)。
# 详见 memory: ocr-eco-pangburger-redstamp-routing-2026-09-02
# 详见 memory: .workbuddy/memory/2026-12-14.md（7P 版式实测）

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

def ocr_preprocess_kind(product_name: Optional[str],
                        exclude_kinds: Optional[tuple] = None) -> Optional[str]:
    """双轨判定:品名属于哪类退化标签,返回对应预处理 kind。

    返回 'form_nolines' / 'glare' / 'redstamp' / None。

    轨 1:子串匹配(覆盖当前数据)——任一变体子串命中即返回其 kind。
    轨 2:品类 code(覆盖未来未知变体)——仅映射 form_nolines。

    exclude_kinds: 降级用(2026-12-14)。白名单命中 redstamp 但图像确认无红章时,
    调用方传 ('redstamp',) 重算 → 得到 glare(环保族无章,塑料膜反光)/
    form_nolines / None,即「无红章走其他路径」。默认 None 保持原行为,老调用方零感知。

    防御:
      - product_name 空/None → None(不抛)
      - 任一轨异常(DB 挂/解析失败)→ 该轨视为未命中,继续下一轨
      - 两轨都未命中 → None
    """
    if not product_name:
        return None

    # 【2026-12-14 / 12-25】磅布三文治按物理标签分流——先于下面的变体子串匹配。
    # 环保族都有表格线 = 2×2 横版表格(品名/规格,厚度藏在规格值里) → 整图 + 红章处理;
    # 普通族(黑/白, pangbu_family) = 4 行无表格线表单(厚度独立行) → 分行 OCR。
    # 【2026-12-25 用户口径】pangbu_family 只含黑/白两类；环保另由
    # eco_pangbu_table_family 判定，两者正交，避免环保表格线标签误入分行路径。
    family = pangbu_family(product_name)
    if family == PANGU_FAMILY_PLAIN:
        return KIND_FORM_NOLINES
    if eco_pangbu_table_family(product_name) == PANGU_FAMILY_ECO:
        if exclude_kinds and KIND_REDSTAMP in exclude_kinds:
            # 图像确认无红章 → 反光抑制的整图(glare)。环保族都有塑料膜包装,
            # 拍照必带反光(2026-12-15 实测定稿):事件 3350「环保三文治」无章,
            # None 整图漏「1.」(输出「4黑色」),glare 读出「1.4黑色」;
            # 34 张无章环保样本 None/glare 均 34/34 命中、零退化。
            # 不能落回 form_nolines:2 行表格被 4 带切碎,规格行(含厚度)必丢。
            return KIND_GLARE
        return KIND_REDSTAMP

    # 已知有表格线标签 — 显式排除所有 kind(2026-08-27)。
    # 用 startswith 精确匹配, 避免公共子串互相误中。
    # 【2026-12-14】集合当前为空:环保磅布三文治 2026-09-02 改走 redstamp,
    # 7P 变体同日按真实图实测移出 form_nolines(它是横版表格, 非无表格线)。
    # 机制保留, 将来发现新的「有表格线却命中白名单」标签可直接加进来。
    for excl in _FORM_NOLINES_EXCLUDES:
        if product_name.startswith(excl):
            return None

    # 轨 1:子串匹配
    for kind, variants in ((KIND_FORM_NOLINES, _FORM_NOLINES_VARIANTS),
                           (KIND_GLARE, _GLARE_VARIANTS),
                           (KIND_REDSTAMP, _REDSTAMP_VARIANTS)):
        if exclude_kinds and kind in exclude_kinds:
            continue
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




def _is_known_product_name(value):
    """品名 value 是否命中已知品名词典(去色字后完全相等或后缀匹配)。

    2026-12-16 从 `_merge_form_candidates` 内部闭包提到模块级:
    既给合并评分加分用,也给 `_form_nolines_needs_glare` 判「品名是否残缺」用。
    """
    try:
        _v = (value or '').strip()
        if len(_v) < 2:
            return False
        _colors = ('黑', '白', '红', '蓝', '黄', '灰', '绿', '紫', '棕')
        for _c in _colors:
            if _v.startswith(_c) and len(_v) > 2:
                _v = _v[1:]
                break
        for _name, _freq in (
                _PRODUCT_NAME_FREQ
                or [(_n, 0) for _n in _load_product_names()]):
            _n = _name
            for _c in _colors:
                if _n.startswith(_c) and len(_n) > 2:
                    _n = _n[1:]
                    break
            if _n == _v or _n.endswith(_v):
                return True
    except Exception:
        pass
    return False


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

    # 厚度行形态:必须带小数(磅布三文治厚度全为 0.x/1.x),用于判断是否残缺
    _THICK_ROW_RE = re.compile(r'厚度\s*[:：]?\s*(\d+\.\d+)')
    # 【2026-12-16】glare/修补 pass 偶尔把厚度单位读成单个 m(#926 输出
    # 「厚度：1.2m」),下游按 mm 口径使用。只认「厚度 + 小数 + 单个 m」,
    # 已带 mm 的行(下一个字符是 m)不匹配,避免误改。
    _THICK_UNIT_FIX_RE = re.compile(
        r'(?m)^(\s*厚度\s*[:：]\s*\d+\.\d+)\s*m(?!m)(?=\s*$)')

    def _extract_form_lines(self, image_np: np.ndarray, ocr,
                            repair: bool = True):
        """分行 OCR 门面:先走原实现,再按需修补「厚度行残缺」。

        2026-12-14(褶皱/涂抹标签):普通黑/白磅布三文治的「厚度：1.0mm」常被
        读成「厚度：1」甚至整行丢失(实测 img 2499 原图 4 行里厚度行空,而
        `_sharpen_for_ocr` pass 能稳定读出「1.0mm」)。故**仅当**结果里没有任何
        「厚度 + 小数」形态时,追加一次锐化 pass,并且**只回填厚度那一行**——
        其余行保留原结果,避免锐化把「品名：磅布三文治」读成「品名：品磅布三文治」
        污染品名(实测该 pass 会多出一个「品」)。

        repair=False 供「反光兜底 pass」使用,避免递归叠加第二遍锐化。
        """
        lines, confs = self._extract_form_lines_raw(image_np, ocr)
        if not repair or not lines:
            return lines, confs
        if any(self._THICK_ROW_RE.search(_l or '') for _l in lines):
            return lines, confs
        if image_np is None or getattr(image_np, 'ndim', 0) != 3:
            return lines, confs

        # 【2026-12-15】两段修补:放大2x(前) → 锐化(后)。
        # 放大2x 针对小字小数点错位(度.08mm→0.8mm,事件4768),实测对缺厚度样本
        # 命中率高于锐化(锐化是为褶皱截断「厚度：1」设计的,救不回小数点错位);
        # 故前置,命中即停,锐化保留作第二兜底(褶皱图仍靠它)。40张样本零退化。
        for pass_name, prepare in (
                ('放大2x', _upscale_for_form_ocr),
                ('锐化', _sharpen_for_ocr)):
            try:
                alt = prepare(image_np)
                a_lines, a_confs = self._extract_form_lines_raw(alt, ocr)
            except Exception as e:
                logger.debug('厚度行修补:%s pass 失败,继续下一段: %s', pass_name, e)
                continue
            picked = next(((i, _l) for i, _l in enumerate(a_lines or [])
                           if self._THICK_ROW_RE.search(_l or '')), None)
            if not picked:
                continue
            a_idx, a_line = picked
            a_conf = a_confs[a_idx] if a_idx < len(a_confs) else 0.0
            # 回填位置优先级:①已有「厚度/度」行(含截断成整数的)→ ②空行占位
            # ③都没有才插入第 2 行。先替换空行是为了不留空占位(否则两者并存成 5 行)。
            target = next((i for i, _l in enumerate(lines)
                           if (_l or '').startswith('厚度') or (_l or '').startswith('度')),
                          None)
            if target is None:
                target = next((i for i, _l in enumerate(lines)
                               if not (_l or '').strip()), None)
            if target is not None:
                logger.info('厚度行修补: 第 %d 行 %r → %r(%s pass)',
                            target + 1, lines[target], a_line, pass_name)
                lines[target] = a_line
                confs[target] = a_conf
                return lines, confs
            pos = min(1, len(lines))
            logger.info('厚度行修补: 原结果无厚度行,插入 %r(%s pass)', a_line, pass_name)
            lines.insert(pos, a_line)
            confs.insert(min(pos, len(confs)), a_conf)
            return lines, confs
        return lines, confs

    def _extract_form_lines_raw(self, image_np: np.ndarray, ocr):
        """无表格线表单分行 OCR:逐带识别,再按几何坐标把同一行的左列单字
        与右列字段拼回成完整字段行。

        无表格线表单典型结构:左列竖排单字前缀(品/厚/手/底)+ 右列字段
        (名：磅布三文治 / 度：1.2mm / 感：加硬 / 布：磅布三文治)。逐带 OCR
        时左列常被识别成一整个竖向块(如「品厚」),与右列字段失联。本函数收集
        所有带坐标的 OCR 条目,把左列竖向块拆成单字后,按各自 y 坐标与右列字段
        配对前置,从而拼回「品名：磅布三文治」这类完整字段。最后与整图单次
        OCR 择优(字符更多者胜);4 带+整图已完整时不再补跑 6 带。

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

            # 两套 band 粒度(4 带 / 6 带)分别 OCR,按 y 聚类成 4 行并拼回字段。
            # 4 带覆盖整行不易漏字段,6 带更细不易把文字切在边界上;6 带改为
            # 按需补跑(4 带+整图已完整则跳过,详见下方 gating 注释)。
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

            def _norm_form(lines):
                """按固定顺序对分行/整图候选做四步规范化（两种来源同构）。"""
                lines = [_normalize_field_line(ln) for ln in lines]
                lines = _normalize_row_by_position(lines, nrows=_FORM_ROWS)
                lines = _reorder_by_value(lines, nrows=_FORM_ROWS)
                return _apply_business_dict(lines)

            def _rows_from_items(band_items):
                rl, rc = self._cluster_items_to_rows(
                    band_items, _FORM_ROWS, gray_roi,
                    roi_np.shape[1], roi_np.shape[0])
                return _norm_form(rl), rc

            def _merge_with_full(row_lines, row_confs, full_lines, full_confs):
                if row_lines and full_lines:
                    return self._merge_form_candidates(
                        row_lines, row_confs, full_lines, full_confs)
                if row_lines:
                    return row_lines, row_confs
                return full_lines, full_confs

            # 【2026-12-16】4 带 + 整图先跑；合并结果已完整就直接跳过 6 带。
            # 6 带只对残缺图有增益（14 条实测仅缺品名样本 #199/#1144 受益），
            # 完整样本跳过可省 6 次 OCR（约 2.4s/张）。判据与 glare 窄触发共用。
            items4 = _run_band_ocr(_FORM_ROWS)
            row_lines, row_confs = _rows_from_items(items4)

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
            full_lines = _norm_form(full_lines)

            lines, confs = _merge_with_full(
                row_lines, row_confs, full_lines, full_confs)
            if not self._form_lines_complete(lines):
                # 4 带 + 整图仍残缺（缺行/空行/无小数厚度/品名未命中词典），
                # 再补 6 带更细粒度候选，与 4 带合并后重新聚类取优。
                row_lines, row_confs = _rows_from_items(
                    items4 + _run_band_ocr(_FORM_ROWS + 2))
                lines, confs = _merge_with_full(
                    row_lines, row_confs, full_lines, full_confs)
            return lines, confs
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
            # 2026-12-16: 品名候选命中业务词典 +6,压过带噪声的长串(如
            # `品名：崂州二文石磅布三文治` / `…防佛三文治`),优先干净的
            # `品名：磅布三文治`。
            for _sep in ('：', ':'):
                if _sep in value:
                    _pre, _, _val = value.partition(_sep)
                    if _pre.strip() == '品名' and _is_known_product_name(_val):
                        score += 6.0
                    break
            # 2026-12-16: 厚度加分要求小数(1.2mm/0.8mm),旧式
            # `\d+(?:\.\d+)?\s*m?m` 会把 `2m` 当厚度加 8 分,在 5337 中把
            # 正确的 `1.2mm` 顶掉(glare 畸形值胜出)。整数+单位不加分。
            if re.search(r'\d+\.\d+\s*m{1,2}\b', value, re.IGNORECASE):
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

    # 单字合法单位（单位列窄条补检只接受这些字符，避免表格线/噪点被当单位塞进原文）
    _UNIT_COLUMN_CHARS = frozenset(
        '张码支件块桶箱个米条卷包本台双副把袋只片套粒克斤yY'
    )

    def supplement_unit_column(self, result, resized):
        """整单单据「单位列」单字漏检定向补检（2026-12-25）。

        背景：TD-2026-12-21-012 截图（单位列依次为 张/张/码）中，PaddleOCR
        默认实例对第 1 行「张」和第 3 行单位「码」完全未产出检测框，而同一列
        第 2 行「张」conf=1.000。放大整图只补回第 1 行「张」，第 3 行「码」
        仍漏；把「单位」列窄条裁出放大 3x 再识别，可稳定读出 张/张/码（全 1.000）。

        触发条件非常保守，避免影响其它单据：
          - resized 为 numpy 图像；
          - 原结果同时含「单位」和「规格」表头；
          - 至少有一行在单位列 x 范围内没有检测框。

        只把补出的单字按 y 坐标合成回 result，供 _format_table_rows 的行聚类
        自然排序；不改动全局检测阈值，也不改写原有任何检测框。
        """
        if not isinstance(resized, np.ndarray) or not result or not result[0]:
            return result
        boxes = result[0]
        header_unit = None
        header_spec = None
        for item in boxes:
            if not item or len(item) < 2:
                continue
            text = str(item[1][0] or '').strip()
            if text == '单位':
                header_unit = item
            elif text == '规格':
                header_spec = item
        if header_unit is None or header_spec is None:
            return result

        def _bbox(item):
            return item[0]

        def _span(item):
            b = _bbox(item)
            return (min(p[0] for p in b), max(p[0] for p in b),
                    min(p[1] for p in b), max(p[1] for p in b))

        ux0, ux1, uy0, uy1 = _span(header_unit)
        pad = 15
        cx0 = max(0, int(ux0 - pad))
        cx1 = min(resized.shape[1], int(ux1 + pad))
        y_top = int(uy1 + 2)

        # 数据行：表头下方、汇总/签字行上方，按 y 中心自适应聚类
        excluded_words = ('制单人', '发货人', '收货人', '提货人')
        data_items = []
        for item in boxes:
            if not item or len(item) < 2:
                continue
            _, _, y0, y1 = _span(item)
            if y1 <= y_top:
                continue
            text = str(item[1][0] or '')
            if any(w in text for w in excluded_words):
                continue
            data_items.append((item, (y0 + y1) / 2.0))
        if not data_items:
            return result

        y_bottom = min(resized.shape[0], int(max(_span(it)[3] for it, _ in data_items) + 2))
        if y_bottom - y_top < 10 or cx1 - cx0 < 10:
            return result

        thr = _adaptive_y_threshold([y for _, y in data_items])
        rows = []
        for item, yc in sorted(data_items, key=lambda t: t[1]):
            if rows and abs(yc - rows[-1]['y']) < thr:
                rows[-1]['items'].append(item)
                rows[-1]['ys'].append(yc)
            else:
                rows.append({'items': [item], 'ys': [yc], 'y': yc})
        for row in rows:
            row['y'] = sum(row['ys']) / len(row['ys'])
            row['has_unit'] = any(
                _span(it)[0] >= cx0 - 4 and _span(it)[1] <= cx1 + 4
                for it in row['items']
            )
        missing = [r for r in rows if not r['has_unit']]
        if not missing:
            return result

        strip = resized[y_top:y_bottom, cx0:cx1]
        scale = 3
        big = np.array(Image.fromarray(strip).resize(
            (strip.shape[1] * scale, strip.shape[0] * scale), Image.LANCZOS))
        try:
            strip_res = self._ocr.ocr(big, cls=True)
        except Exception as e:
            logger.warning('PaddleOCR 单位列补检失败: %s', e)
            return result
        if not strip_res or not strip_res[0]:
            return result

        added = []
        for item in strip_res[0]:
            if not item or len(item) < 2:
                continue
            text = str(item[1][0] or '').strip()
            try:
                conf = float(item[1][1])
            except (TypeError, ValueError):
                conf = 0.0
            if len(text) != 1 or text not in self._UNIT_COLUMN_CHARS or conf < 0.85:
                continue
            b = item[0]
            cy = y_top + (min(p[1] for p in b) + max(p[1] for p in b)) / (2.0 * scale)
            target = min(missing, key=lambda r: abs(r['y'] - cy), default=None)
            if target is None or abs(target['y'] - cy) > max(10.0, thr * 0.8):
                continue
            if target['has_unit']:
                continue
            target['has_unit'] = True
            hw = (ux1 - ux0) / 2.0
            hh = (uy1 - uy0) / 2.0
            mx = (ux0 + ux1) / 2.0
            my = target['y']
            added.append([[[mx - hw, my - hh], [mx + hw, my - hh],
                           [mx + hw, my + hh], [mx - hw, my + hh]], [text, conf]])
        if added:
            logger.info('PaddleOCR 单位列窄条补检: 补回 %s',
                        '、'.join(f'{a[1][0]}(y={a[0][0][1]:.0f})' for a in added))
            return [list(boxes) + added]
        return result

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

    # 【2026-12-14】横版表格标签:表格竖线紧贴厚度数字左侧,被 OCR 读成「1」前缀
    # (0.6→10.6 / 0.8→10.8 / 1.0→11.0)。全样本 61 条异常前缀中磅布三文治仅 10 条,
    # 纯胶/环保杂胶/环保三文治等横版表格品类同样中招(51 条)——同一根因,不按品名分流。
    # 现有 _pick_best_of_n 厚度首键用 \d+\.\d+,「10.6」照样命中且字符更多,反而胜过
    # 正确的「0.6」pass → 必须在文本出口纠正,而不是改打分(改打分会破坏 0.8 vs 928
    # 的既有择优)。
    # 防误伤:无纺布标签有真实「10.6 kg」(重量)、「10.6/m」(克重),故不用品类白名单,
    # 改用「剥后紧跟中文(颜色/手感)或 mm」强上下文约束——真实重量后接 kg/换行,不匹配。
    # 合法厚度域 0.6/0.8/1.0/1.2/1.4/1.5 之外的 1X.Y 一律不动。
    _TABLE_LINE_THICKNESS = ('0.6', '0.8', '1.0', '1.2', '1.4', '1.5')
    _TABLE_LINE_LEADING_ONE_RE = None  # 惰性编译缓存

    @classmethod
    def _normalize_table_line_thickness(cls, text):
        """剥离横版表格标签厚度数字前被误读成「1」的表格竖线前缀。

        例:'规格：\\n10.6白色' → '规格：\\n0.6白色'。只在 1X.Y 的 X.Y 属于
        合法厚度域、且后面紧跟中文(颜色/手感)或 mm 时剥离;真实重量「10.6 kg」
        因后接 kg/换行不命中,不受影响。
        """
        if not text:
            return text
        if cls._TABLE_LINE_LEADING_ONE_RE is None:
            import re as _re_pb
            alt = '|'.join(_re_pb.escape(v) for v in cls._TABLE_LINE_THICKNESS)
            cls._TABLE_LINE_LEADING_ONE_RE = _re_pb.compile(
                r'(?<![\d.])1(' + alt + r')(?=[\u4e00-\u9fff]|mm)')
        return cls._TABLE_LINE_LEADING_ONE_RE.sub(r'\1', text)

    def _redstamp_sharp_fallback(self, lines, confs, img_np, ocr):
        """redstamp R 通道单遍缺厚度 → 补跑锐化版取优（2026-12-15）。

        单遍收敛后实测发现纯 R 通道会丢掉「印刷体+手写厚度」样本的手写数字
        （fixture 50e06c26：原图『小色』、锐化『小4色』、R 通道『色』完全无数字）。
        锐化版是历史三遍里对手写数字唯一有效的 pass。故窄触发兜底：
        仅当 R 通道输出没有任何「数字.数字」厚度时，补跑一遍锐化取优
        （锐化有厚度模式，或当前完全无数字而锐化有数字时才替换）。
        正常 R 通道已有厚度 → 零额外开销。两出口必须同构调用。
        """
        try:
            import re as _re_sf
            if lines and any(_re_sf.search(r'\d+\.\d+', _l or '') for _l in lines):
                return lines, confs
            sharp_lines, sharp_confs = self._collect(
                ocr.ocr(_sharpen_for_ocr(img_np), cls=True))
            if not sharp_lines:
                return lines, confs
            sharp_has_thickness = any(
                _re_sf.search(r'\d+\.\d+', _l or '') for _l in sharp_lines)
            cur_has_digit = any(_re_sf.search(r'\d', _l or '') for _l in (lines or []))
            sharp_has_digit = any(
                _re_sf.search(r'\d', _l or '') for _l in sharp_lines)
            if sharp_has_thickness or (sharp_has_digit and not cur_has_digit):
                return self._pick_best_of_n([
                    (lines, confs),
                    (sharp_lines, sharp_confs),
                ])
        except Exception as e:
            logger.debug('redstamp 锐化兜底失败,沿用原结果: %s', e)
        return lines, confs

    def _eco_glare_fallback(self, lines, confs, img_np, ocr, product_name=None):
        """环保族反光兜底（2026-12-15）：redstamp 取优后仍读不出「数字.数字」时，
        补跑一遍 glare（反光抑制）整图 OCR 与原结果取优。

        背景：环保族都有塑料膜包装、拍照必带反光。红章确认按红色像素占比
        （0.3%）判定，塑膜偏色/反光偶尔越线误报为「有章」（事件 3350
        ratio=0.0032）→ 走 redstamp 四遍仍漏厚度（「1.4→4黑色」）；glare
        抑制高光后读出 1.4。只在缺厚度数字时触发，正常带章样本零额外开销。
        两出口（extract_text / extract_text_with_conf）必须同构调用。
        """
        try:
            import re as _re_gl
            if not product_name or eco_pangbu_table_family(product_name) != PANGU_FAMILY_ECO:
                return lines, confs
            if lines and any(_re_gl.search(r'\d+\.\d+', _l) for _l in lines):
                return lines, confs
            gl_lines, gl_confs = self._collect(
                ocr.ocr(_preprocess_for_kind(img_np, KIND_GLARE), cls=True))
            if gl_lines:
                return self._pick_best_of_n([(lines, confs),
                                             (gl_lines, gl_confs)])
        except Exception as e:
            logger.debug('环保族反光兜底失败,沿用原结果: %s', e)
        return lines, confs

    # 【2026-12-15】厚度吞色号粘连:横版表格标签「0.6-014#杏色」被红章擦除
    # 吞掉连字符 → 「0.64014色」。宽松取优正则 \d+\.\d+ 把它当合法厚度,
    # 但 golden set 严格边界 (?<![\d.])0\.6(?![\d.]) 判失败(事件 4810)。
    # 检测「合法厚度域数字.数字 后紧跟 >=3 位数字(色号)」,命中则补跑一遍
    # glare 取优——实测 glare 能读出正确的「0.6-014色」(连字符保留)。
    # 边界:合法厚度后带连字符(0.6-014)、真实重量(10.6kg)、正常厚度(1.5mm)
    # 一律不命中;只认厚度域 0.6/0.8/1.0/1.2/1.4/1.5 后直接粘 >=3 位数字。
    _THICK_ADHESION_RE = None  # 惰性编译缓存

    @classmethod
    def _has_thickness_adhesion(cls, lines):
        """lines 里是否存在「厚度吞色号粘连」(0.64014 / 0.8014 / 1.0014)。"""
        if cls._THICK_ADHESION_RE is None:
            import re as _re_adh
            cls._THICK_ADHESION_RE = _re_adh.compile(
                r'(?<![\d.])(?:0\.6|0\.8|1\.0|1\.2|1\.4|1\.5)\d{3,}(?![\d.])')
        return any(cls._THICK_ADHESION_RE.search(_l or '') for _l in (lines or []))

    def _thickness_adhesion_glare_fallback(self, lines, confs, img_np, ocr):
        """厚度吞色号粘连 → 补跑 glare 取优(2026-12-15,事件 4810)。

        与 `_eco_glare_fallback` 独立:那个按「环保族 + 缺厚度」触发,本方法按
        「输出存在厚度粘连」触发、不限品名族——HA猪皮纹等非磅布族也会中招。
        仅 redstamp 分支调用,正常样本(无粘连)零额外开销。异常沿用原结果。

        返回 (lines, confs);不触发/失败时原样返回。
        两出口 extract_text / extract_text_with_conf 必须同构调用。
        """
        if not self._has_thickness_adhesion(lines):
            return lines, confs
        try:
            gl_lines, gl_confs = self._collect(
                ocr.ocr(_preprocess_for_kind(img_np, KIND_GLARE), cls=True))
            if gl_lines and not self._has_thickness_adhesion(gl_lines):
                # glare 读出了非粘连形态(如 0.6-014色)直接采用——不能用
                # _pick_best_of_n:它与粘连版打分相同(thickness/行数/字符数
                # 都相等,如 0.64014色 vs 0.6-014色),同分原图会胜出(实测 4810)。
                # glare 的单图可靠性已验证(重复5次一致 + 逐字核对印刷真值)。
                return gl_lines, gl_confs
        except Exception as e:
            logger.debug('厚度粘连 glare 兜底失败,沿用原结果: %s', e)
        return lines, confs

    # 【2026-12-15】None 分支小数点丢失兜底(事件 5614 露华里):
    # 无红章/无表格线的深色标签,厚度「0.8」被读成「80」(小数点吞掉)。
    # 灰度通道(R/G/B 加权)能压掉深色底的通道污染、还原小数点,实测单图
    # `路华里|80` → `路华里|0.8黑色`。但 None 是默认路径(全量样本),不能
    # 无差别加 pass(批量 36 张 R 通道 0 修好/1 退化;灰度 0 修好/0 退化)。
    # 窄触发:仅当原输出【无任何 数字.数字】且存在【疑似被吞小数点的 2 位整数
    # token(如 80/12/14)】时,补跑一遍灰度;灰度读到合法厚度才替换。
    _DECIMAL_LOSS_INT_RE = None  # 惰性编译缓存

    @classmethod
    def _has_suspected_decimal_loss(cls, lines):
        """lines 无 数字.数字 厚度、但有 2 位整数 token(疑似吞小数点)。"""
        import re as _re_dl
        if cls._DECIMAL_LOSS_INT_RE is None:
            cls._DECIMAL_LOSS_INT_RE = _re_dl.compile(
                r'(?<![\d.])(\d{2})(?![\d.])')
        text = '\n'.join(_l or '' for _l in (lines or []))
        if _re_dl.search(r'\d+\.\d+', text):
            return False
        return any(cls._DECIMAL_LOSS_INT_RE.search(_l or '') for _l in (lines or []))

    def _none_decimal_loss_fallback(self, lines, confs, img_np, ocr):
        """None 分支小数点丢失 → 补跑灰度取优(2026-12-15,事件 5614)。

        仅 None 分支调用,窄触发(见上),正常样本零额外开销。异常沿用原结果。
        两出口 extract_text / extract_text_with_conf 必须同构调用。
        """
        if not self._has_suspected_decimal_loss(lines):
            return lines, confs
        try:
            gray_lines, gray_confs = self._collect(
                ocr.ocr(_to_grayscale(img_np), cls=True))
            import re as _re_dl
            has_dec = any(_re_dl.search(r'\d+\.\d+', _l or '') for _l in (gray_lines or []))
            if has_dec:
                return gray_lines, gray_confs
        except Exception as e:
            logger.debug('None 小数点丢失兜底失败,沿用原结果: %s', e)
        return lines, confs

    def _eco_glare_dual_pass(self, img_np, ocr, product_name):
        """环保族反光「原图 + glare 两遍取优」（2026-12-15 B 方案）。

        环保族塑料膜反光有轻有重：3350 是轻反光（塑膜折痕），glare 的 Retinex
        会把 87% 像素重映射、暗字提亮（实测暗像素 23%→1.8%），属过处理；但
        恰是这遍把压在「1.」上的高光抹平才读出 1.4。反之强反光无纺布图原图
        读不出、glare 读得出。与其按反光强度分两套（新的误判源），不如两遍
        都跑、交给 _pick_best_of_n 取优——厚度 pattern 权重最高，谁读出
        「数字.数字」谁胜；同分原图胜（保守）。

        仅环保表格线族（eco_pangbu_table_family == eco）且 kind=glare 时触发；无纺布白名单
        等非环保族 glare 保持原单遍，零行为变化。异常时回退单遍/原图结果。

        返回 (lines, confs)；非环保族或双遍全失败返回 None（调用方走原单遍）。
        两出口 extract_text / extract_text_with_conf 必须同构调用。
        """
        if not product_name or eco_pangbu_table_family(product_name) != PANGU_FAMILY_ECO:
            return None
        orig_lines, orig_confs = [], []
        try:
            orig_lines, orig_confs = self._collect(ocr.ocr(img_np, cls=True))
            gl = _preprocess_for_kind(img_np, KIND_GLARE)
            gl_lines, gl_confs = self._collect(ocr.ocr(gl, cls=True))
            return self._pick_best_of_n([
                (orig_lines, orig_confs),
                (gl_lines, gl_confs),
            ])
        except Exception as e:
            logger.debug('环保族双遍反光识别失败,回退单遍: %s', e)
            return (orig_lines, orig_confs) if orig_lines else None

    def _resolve_kind(self, preprocess_kind, apply_wrinkle_enhance):
        """统一 kind 入参:优先 preprocess_kind;旧参数 apply_wrinkle_enhance=True
        等价于 'form_nolines'(向后兼容别名)。"""
        if preprocess_kind:
            return preprocess_kind
        if apply_wrinkle_enhance:
            return KIND_FORM_NOLINES
        return None

    def _deskew_resized(self, resized, kind=None):
        """自动回正（2026-12-15）：仅无表格线表单(form_nolines)倾斜 ≥ SKEW_MIN_ANGLE 时旋转回正。

        resized: _resize_if_needed 的返回值（np RGB 数组，解码失败时为 bytes）。
        kind: 预处理分支;仅 KIND_FORM_NOLINES 执行回正,其他分支(glare/redstamp/
        None)直接原样返回 —— 实测基准中红章/反光/普通走整图 OCR 本身耐受倾斜,
        回正对它们无收益反而二次插值引入过转(反光 -8° 退化 1 例)。
        返回 (图像, 应用角度)；未达阈值 / 失败时原样返回输入（bytes 分支不变）。
        必须与 extract_text / extract_text_with_conf 同构调用。
        """
        try:
            if kind != KIND_FORM_NOLINES:
                return resized, 0.0
            # 解码失败才会是 bytes（_resize_if_needed 异常分支）；此时不额外
            # 解码，原样返回，保持既有 bytes 兜底路径与测试 mock 不变。
            if isinstance(resized, (bytes, bytearray)):
                return resized, 0.0
            fixed, angle = deskew_image(resized)
            if angle:
                logger.info('自动回正: 旋转 %.1f°（倾斜拍摄回正）', angle)
                return fixed, angle
        except Exception as e:
            logger.debug('自动回正失败,沿用原图: %s', e)
        return resized, 0.0

    def _form_nolines_undeskew_fallback(self, lines, confs, raw_resized,
                                        skew, ocr):
        """【2026-12-16】回正后厚度行仍无小数 → 退回未回正原图重跑(窄兜底)。

        背景(事件 5337):回正后若结果没有任何「厚度：小数」形态,可能是回正
        角度/带边界变化反而把小数弄丢;退回未回正原图再跑一次,只有原图结果
        命中小数厚度才替换,避免无谓回退。
        返回 (lines, confs, raw_np):raw_np 为 None 表示未替换,调用方继续用
        回正图做后续 glare 合并;替换时须同步换图。
        """
        try:
            if not skew:
                return lines, confs, None
            if any(self._THICK_ROW_RE.search(_l or '') for _l in (lines or [])):
                return lines, confs, None
            if isinstance(raw_resized, (bytes, bytearray)):
                raw_np = np.array(
                    Image.open(io.BytesIO(raw_resized)).convert('RGB'))
            elif isinstance(raw_resized, np.ndarray):
                raw_np = raw_resized
            else:
                return lines, confs, None
            raw_lines, raw_confs = self._extract_form_lines(raw_np, ocr)
            if any(self._THICK_ROW_RE.search(_l or '')
                   for _l in (raw_lines or [])):
                logger.info('回正后厚度行缺小数,回退未回正原图命中: %r -> %r',
                            lines, raw_lines)
                return raw_lines, raw_confs, raw_np
        except Exception as e:
            logger.debug('回正回退原图失败: %s', e)
        return lines, confs, None

    @staticmethod
    def _form_lines_complete(lines):
        """form_nolines 结果是否「四行齐全」（窄触发判据，2026-12-16）。

        必需满足：① 行数 ≥4 且无空行；② 有「厚度 + 小数」形态；③ 品名行
        存在且值命中业务品名词典。供两处共用：_form_nolines_needs_glare
        （不完整才补跑 glare）与 _extract_form_lines_raw（完整则跳过 6 带）。
        """
        try:
            lines = list(lines or [])
            if len(lines) < 4 or any(not (l or '').strip() for l in lines):
                return False
            if not any(PaddleOCREngine._THICK_ROW_RE.search(l or '')
                       for l in lines):
                return False
            name_val = None
            for l in lines:
                v = (l or '').strip()
                for sep in ('：', ':'):
                    if sep in v:
                        pre, _, val = v.partition(sep)
                        if pre.strip() == '品名':
                            name_val = val.strip()
                        break
                if name_val is not None:
                    break
            if not name_val or not _is_known_product_name(name_val):
                return False
            return True
        except Exception:
            return False

    @staticmethod
    def _form_nolines_needs_glare(lines):
        """form_nolines 主结果是否残缺到值得补跑 glare 兜底（窄触发, 2026-12-16）。

        实测 14 条 form_nolines 样本:glare 只改变 3 条结果（#10 补全品名、
        #1144 压掉品名噪声、#926 补回厚度空行）,其余 11 条零收益却每张多花
        约 10~12s（一次完整分行 = 11 次 OCR 调用）。故仅在主结果不完整
        （见 `_form_lines_complete` 三条判据）时才跑 glare；4 行齐全 + 小数厚度
        + 词典内品名 → 视为完整,跳过 glare。
        """
        return not PaddleOCREngine._form_lines_complete(lines)

    def _form_nolines_glare_fallback(self, lines, confs, img_np, ocr):
        """form_nolines glare 兜底（窄触发, 2026-12-16 收敛）。

        根因(2026-09-02):黑/白/B级磅布三文治常被塑膜包裹,反光干扰 band
        第 2 行(厚度)识别;glare 抑制图能补回漏字段,需逐行合并(整图取优会
        丢掉原图清晰的品名)。案例 TD-2026-09-02-002 / image 3788。
        现在仅在主结果残缺（`_form_nolines_needs_glare`）时补跑 glare,
        完整样本零额外开销。extract_text 与 extract_text_with_conf 共用本
        方法（原先两出口各自复制同一段逻辑）。
        防回归:tests/test_form_nolines_glare_fallback.py
        """
        try:
            if not self._form_nolines_needs_glare(lines):
                return lines, confs
            glare_np = _suppress_glare(img_np)
            if glare_np is not img_np:
                glare_lines, glare_confs = self._extract_form_lines(
                    glare_np, ocr, repair=False)
                if glare_lines:
                    lines, confs = self._merge_form_candidates(
                        lines, confs, glare_lines, glare_confs)
        except Exception:
            # 兜底路径异常 → 静默用原图结果,不影响主流程
            pass
        return lines, confs

    def _form_nolines_full_image_fallback(self, lines, confs, img_np, ocr):
        """form_nolines 全空 → 退回默认整图 OCR（2026-12-25）。

        根因（订单 TD-2026-12-25-007 / image 11903、11909）：
        明细品名「黑/白磅布三文治」按 pangbu_family 分流走 form_nolines
        （4 带分行 + 按 4 行聚类），但实物标签可能是 2×2 横版表格
        （「18P磅布三文治中硬 / 1.0黑色」），4 带切碎后聚类全空，输出 '\\n\\n\\n'。
        glare 兜底仍走同一套分行聚类，救不回来；默认整图 OCR 不经过聚类，
        可完整读出品名与规格。仅在主结果全空时触发，正常样本零额外开销。
        """
        if any((l or '').strip() for l in (lines or [])):
            return lines, confs
        try:
            full_lines, full_confs = self._collect(ocr.ocr(img_np, cls=True))
            if any((l or '').strip() for l in (full_lines or [])):
                logger.info('form_nolines 结果全空,整图兜底命中: %r', full_lines)
                return full_lines, full_confs
        except Exception:
            logger.debug('form_nolines 整图兜底失败,沿用空结果', exc_info=True)
        return lines, confs

    def _confirm_redstamp_kind(self, kind, resized, product_name):
        """红章白名单命中后的图像确认(2026-12-14)。

        kind == 'redstamp'(品名白名单命中)时:
          - 图像检测到红章 → 保持 redstamp;
          - 图像无红章      → 按品名「排除 redstamp 轨」重算,得到
                            form_nolines / glare / None(无红章走其他路径;
                            环保族无章 → glare,塑料膜反光抑制)。
        非 redstamp 的 kind 原样返回(不检测,零额外开销)。

        resized: _resize_if_needed 的返回值(np RGB 数组,失败时为 bytes)。
        检测异常/解码失败 → 保持 redstamp(保守,不改变既有行为)。
        """
        if kind != KIND_REDSTAMP:
            return kind
        try:
            if isinstance(resized, (bytes, bytearray)):
                img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
            else:
                img_np = resized
            _ratio, has_stamp = detect_red_stamp_ratio(img_np)
        except Exception:
            return kind            # 检测/解码异常 → 沿用 redstamp
        if has_stamp:
            return kind
        fallback = (ocr_preprocess_kind(product_name,
                                        exclude_kinds=(KIND_REDSTAMP,))
                    if product_name else None)
        logger.info('红章白名单品名 %r 图像未见红章(占比阈值 %.3f),降级 kind=%r',
                    product_name, RED_STAMP_MIN_RATIO, fallback)
        return fallback

    def _run_ocr_lines(self, kind, resized, raw_resized, skew, product_name):
        """两出口共用：按最终 kind 执行对应 OCR 链，返回 (lines, confs)。

        extract_text 与 extract_text_with_conf 原先各自复制一整段分支逻辑；
        收敛到这里后两出口只剩「调本方法 + 文本收尾」（同构由结构保证）。
        """
        if kind == KIND_FORM_NOLINES:
            # 无表格线表单:分行 OCR(逐行识别,避免行合并/漏行),结果再与
            # 整图 OCR 择优(字符更多者胜)。详见 _extract_form_lines。
            if isinstance(resized, (bytes, bytearray)):
                img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
            else:
                img_np = resized
            ocr = (self._wrinkle_ocr or self._ocr)
            lines, confs = self._extract_form_lines(img_np, ocr)
            # 【2026-12-16】回正后仍无小数厚度 → 退回未回正原图窄兜底
            lines, confs, _raw_np = self._form_nolines_undeskew_fallback(
                lines, confs, raw_resized, skew, ocr)
            if _raw_np is not None:
                img_np = _raw_np
            # 【2026-09-02】form_nolines glare 兜底（2026-12-16 窄触发+抽共享方法）
            lines, confs = self._form_nolines_glare_fallback(lines, confs, img_np, ocr)
            # 【2026-12-25】全空结果 → 默认整图 OCR 兜底（2×2 横版表格误入分行路径）
            return self._form_nolines_full_image_fallback(lines, confs, img_np, ocr)

        if kind in (KIND_GLARE, KIND_REDSTAMP):
            # 反光/红章:图级预处理(擦除退化)后走默认 _ocr。
            if isinstance(resized, (bytes, bytearray)):
                img_np = np.array(Image.open(io.BytesIO(resized)).convert('RGB'))
            else:
                img_np = resized
            ocr = self._ocr
            if kind == KIND_REDSTAMP:
                # 【2026-12-15】redstamp 收敛为「纯 R 通道单遍」:四遍取优
                # 实测反不如 R 通道单遍（省 ~75% 耗时），详见
                # tests/test_redstamp_two_pass.py / test_rchannel_redstamp_restore.py。
                lines, confs = self._collect(
                    ocr.ocr(_r_channel_for_redstamp(img_np), cls=True))
                # 缺厚度时锐化兜底(保手写数字能力,窄触发)
                lines, confs = self._redstamp_sharp_fallback(
                    lines, confs, img_np, ocr)
                # 环保族塑料膜反光兜底（缺厚度小数才补跑 glare）
                lines, confs = self._eco_glare_fallback(
                    lines, confs, img_np, ocr, product_name)
                # 厚度吞色号粘连兜底（0.64014 → glare 补回 0.6-014）
                return self._thickness_adhesion_glare_fallback(
                    lines, confs, img_np, ocr)
            # KIND_GLARE:环保族走「原图+glare 双遍取优」,非环保族单遍
            dual = self._eco_glare_dual_pass(img_np, ocr, product_name)
            if dual is not None:
                return dual
            pre = _preprocess_for_kind(img_np, kind)
            return self._collect(ocr.ocr(pre, cls=True))

        ocr = self._ocr
        lines, confs = self._collect(ocr.ocr(resized, cls=True))
        # 【2026-12-15】None 分支小数点丢失兜底
        if isinstance(resized, np.ndarray):
            lines, confs = self._none_decimal_loss_fallback(
                lines, confs, resized, ocr)
        return lines, confs

    def _finalize_ocr_text(self, lines):
        """两出口共用文本收尾：拼行 + 厚度补「厚」+ 表格线前缀纠正 + 单 m 补 mm。"""
        text = '\n'.join(lines or [])
        # 2026-08-09 修复:小字「厚度：1.0mm」常被识别成「度：1.0mm」(缺"厚"),
        # 补回"厚"字,让下游 AI 判别的厚度规则能稳定命中。
        import re as _re
        text = _re.sub(r'(?m)^\s*度\s*[:：]\s*(\d+\.?\d*)\s*mm?\s*$',
                       r'厚度：\1mm', text)
        # 【2026-12-14】表格竖线误读成「1」前缀(0.6→10.6),源头纠正
        text = self._normalize_table_line_thickness(text)
        # 【2026-12-16】厚度单位单个 m → mm(#926 glare 输出「厚度：1.2m」)
        return self._THICK_UNIT_FIX_RE.sub(r'\1mm', text)

    @log_ocr_call('ocr.paddle', evt='extract_text',
                  failed_if=lambda r: not r,          # 失败时吞异常返回空串
                  payload=image_payload, outcome=text_outcome)
    def extract_text(self, image_bytes, preprocess_kind=None,
                     apply_wrinkle_enhance: bool = False,
                     product_name=None):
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
            product_name: 品名(可选,2026-12-14)。仅当 preprocess_kind=='redstamp'
              时用于「图像确认无红章 → 按品名降级」;不传则白名单命中后图片无红章
              降级为 default。非 redstamp 路径忽略此参数。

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
            # 【2026-12-16】保留未回正原图,供回正后仍缺厚度小数时窄兜底回退
            raw_resized = resized
            # 【2026-12-15】倾斜拍摄自动回正（未达阈值原样返回）
            resized, _skew = self._deskew_resized(resized, kind)
            # 【2026-12-14】红章白名单命中 → 图像确认,无红章降级走其他路径
            kind = self._confirm_redstamp_kind(kind, resized, product_name)
            lines, _confs = self._run_ocr_lines(
                kind, resized, raw_resized, _skew, product_name)
            if not lines:
                return ''
            return self._finalize_ocr_text(lines)
        except Exception as e:
            logger.exception('PaddleOCR extract_text failed: %s', e)
            return ''

    def extract_text_with_conf(self, image_bytes, preprocess_kind=None,
                               apply_wrinkle_enhance: bool = False,
                               product_name=None):
        """与 extract_text 类似,但额外返回平均置信度 (0~1)。

        用途:移动端 Task 6,ocr 置信度低时(模糊图)在 reason 上追加提示,
        引导用户重拍。

        Args:
            image_bytes: 图片字节流。
            preprocess_kind: 退化类型预处理开关(同 extract_text)。
            apply_wrinkle_enhance: [已废弃] 兼容别名。
            product_name: 品名(可选,2026-12-14,同 extract_text)。

        Returns:
            (text, avg_conf): text 为拼接后的 OCR 纯文本(与 extract_text 行为一致
            —— 含「厚度」字补回);avg_conf 为所有非空文本行的平均置信度。
            失败或无文字时 avg_conf=1.0(不触发模糊提示)。
        """
        kind = self._resolve_kind(preprocess_kind, apply_wrinkle_enhance)
        try:
            self._ensure_model()
            resized = self._resize_if_needed(image_bytes)
            # 【2026-12-16】保留未回正原图,供回正后仍缺厚度小数时窄兜底回退
            raw_resized = resized
            # 【2026-12-15】倾斜拍摄自动回正
            resized, _skew = self._deskew_resized(resized, kind)
            # 【2026-12-14】红章白名单命中 → 图像确认降级
            kind = self._confirm_redstamp_kind(kind, resized, product_name)
            lines, confs = self._run_ocr_lines(
                kind, resized, raw_resized, _skew, product_name)
            text = self._finalize_ocr_text(lines)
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
