"""DeepSeek 结构化引擎（2026-12-10 拆分第 5 步，原 ocr_engine.py 1468–2477 原样迁入）。

PaddleOCR 抽文字 → DeepSeek 结构化。`STRUCT_PROMPT` / `TEXT_STRUCT_PROMPT` /
`COMPARE_PROMPT` 三个提示词都在本模块，MiniMaxEngine 直接复用 `STRUCT_PROMPT`
（不重写一份），改提示词只需改这里。

⚠️ `PaddleOCREngine` 与门面互相引用，故在 `__init__` 里**延迟导入**门面，
不要提到模块顶层（会形成 deepseek → 门面 → deepseek 的循环导入）。
"""
import re
import json

import openai

from blueprints.ocr.engines.base import (
    BaseOCREngine,
    DeepSeekResponseTruncated,
    PROMPT_HR,
    PROMPT_RULE_SKIP_SUMMARY_ROWS,
    PROMPT_RULE_UNIT_ALIAS,
    _EnvApiKey,
    _api_error_detail,
    _build_yard_rule,
    logger,
)
from blueprints.ocr.engines.fallback import _try_minimax_fallback
from blueprints.ocr_log import (
    image_payload,
    items_outcome,
    log_ocr_call,
    parsed_outcome,
    prompt_payload,
)
from blueprints.ocr.product_knowledge import (
    _compose_user_supplements,
    _load_yard_product_names,
    _product_total_count,
    _select_relevant_products,
)
from blueprints.ocr.text_parse import (
    _extract_lines,
    _filter_summary_items,
    _group_into_rows,
)


# ═══════════════════════════════════════════════════════════════════
# DeepSeek 结构化引擎（PaddleOCR 提取文字 + DeepSeek 转 JSON）
# ═══════════════════════════════════════════════════════════════════

class DeepSeekEngine(BaseOCREngine):
    """PaddleOCR 提取文字 → DeepSeek API 结构化 → JSON。

    兼具离线 OCR 的免费优势和云端 LLM 的语义理解能力，
    文字 token 极便宜（单次约 0.0001 元）。

    维护提示(2026-07-25):DeepSeek 已把 deepseek-chat 废弃,当前仅支持
    deepseek-v4-pro / deepseek-v4-flash。如果未来 v4 也下线,先到
    https://api-docs.deepseek.com 查看 error_codes 和模型清单再改 MODEL。
    """

    API_KEY = _EnvApiKey('DEEPSEEK_API_KEY')
    BASE_URL = 'https://api.deepseek.com/v1'
    MODEL = 'deepseek-v4-flash'  # 当前活跃;v4-flash 比 v4-pro 便宜约 10 倍,纯文本结构化够用
    MAX_TOKENS = 24000  # 【2026-09-17】从 12000 加倍到 24000,跟 MoonshotEngine 对齐。
    # reasoning token 长度对同图随机波动,12K 仍偶发 finish_reason='length',24K 留 2x 余量。
    # 同步 TIMEOUT 60→120(见下)。
    # 【2026-09-02】30s 太短 — 长 prompt(3000+ chars 注入自适应提示词)在高峰时段
    # 偶发响应超过 30s 触发 ReadTimeout。调到 60s 给长 prompt 留 2 倍冗余。
    # 【2026-09-17】MAX_TOKENS 翻倍后,reasoning 用满 24K token 在慢网络下可能跑 90s+,
    # 60s 必超时 ReadTimeout。从 60 翻倍到 120 留 2 倍冗余。
    TIMEOUT = 120

    STRUCT_PROMPT = (
        '你是一个商品信息提取助手。以下是从出货单/送货单/装车单图片中 OCR 识别出的文字，'
        '可能包含表格行列或连续文字。\n\n'
        '请提取所有商品行，返回一个 JSON 对象，包含以下字段：\n'
        '- doc_number: 单据编号 — 仔细找"订单号/单据编号/装车单号/单号/编号/票号/流水号/出库单号/Order No/Doc No/PO#/"等标识,'
        '通常在单据顶部/标题/右上角,无则空字符串\n'
        '- customer_name: 客户名称 — **只提取公司/单位/店铺名称本身**, **不要把字段标签(客户/Customer/收货单位等)算进去**。'
        '常见格式: "客户: 川盛皮纺" → 提取 "川盛皮纺"; "Customer: ABC Co." → 提取 "ABC Co."; "客户单位: XYZ公司" → 提取 "XYZ公司"。'
        '字段标签通常出现在单据抬头/顶部/左上角; 也可能是独立的单位/公司名(没有显式标签,但出现在抬头第一行)。'
        '**注意区分**: 商品行右侧/下方的"备注/购货单位"等不算客户, 抬头第一行/左上角的单位/公司名才是客户。'
        '无则空字符串。\n'
        '- items: 商品列表数组，每条商品包含：\n'
        '  - product_name: 商品名称（必须）\n'
        '  - specification: 规格型号（必须，无则空字符串）\n'
        '  - quantity: 数量（必须，无则填"1"）\n'
        '  - unit: 单位（必须）\n'
        '  - remark: 备注（必须填写！仔细检查该行商品右侧、下方、括号内是否有手写备注、'
        '批次号、仓位号、特殊要求等文字。确实没有才填空字符串）\n\n'
        '【不要遗漏 OCR 证据】\n'
        '  - OCR 文字是唯一输入，必须按版面和语义把所有可识别的商品/字段都保留下来，不能因为某一行缺少完整品名、规格或数量就整行删除。\n'
        '  - 标签的品名、厚度、手感、底布、规格、数量、单位、备注可能被分成多行或只识别出其中几行；要把属于同一标签/同一行的碎片合并后提取。\n'
        '  - 如果不确定一个片段应放入哪个字段，优先保留原文到 remark 或 specification，不得静默丢弃；不要为了凑字段而虚构品名、规格或数量。\n'
        '  - OCR 中存在多个候选结果时要合并互补信息，不要用较短的候选覆盖已经识别出的更长、更完整的候选。\n\n'
        '  - 订单表格按【OCR行】提供；每一行的文字按图片从左到右排列，表格空白单元格仍要保留位置，不能把上一行或下一行的同名列串过来。\n'
        '  - 单位、备注等单元格没有识别到文字时输出空字符串，不能根据上下文猜填；品名/规格/数量也必须按表头和行列位置分别提取。\n\n'
        '════════════════════════════════════════\n'
        '【关键规则 — 表格行严格按「行号」列对齐（防止品名/规格/数量串行）】\n'
        '════════════════════════════════════════\n'
        '订单单据每一行商品有唯一的"行号"（1、2、3…）。OCR 已经把每个文字块的 (x, y) 坐标保留下来，'
        '并按 Y 聚类成行，"OCR第N行：……" 中的 N 就是行号。\n'
        '必须严格按以下对齐规则（违反会导致品名+规格+数量串行，例如把第一行的"纯胶"标错到第二行的"3504"）：\n'
        '  1) **同行的字段才属于同一商品**。商品行结构："行号 + 商品全名 + 规格 + 单位 + 数量 + 备注"。\n'
        '     识别一行时只取同一 OCR 行内的文字，不能跨行拼接。\n'
        '  2) **行号列只读，不是商品字段**。"1"、"2"、"3" 是行号，绝对不能当 quantity 或 specification。\n'
        '  3) **数量与品名不能错配**。OCR 已按 Y 把同一行所有文字放在一起："纯胶 1.2黑软纯胶 码 3504 96支" 是完整一行。\n'
        '     如果 OCR 第 2 行是 "三文治 1.0黑双 码 2001 58支"，那 2001 是三文治的数量，不是纯胶的。\n'
        '  4) **校验兜底**：每条 items[i].quantity 必须与该行 OCR 中的数字字段一致。\n'
        '     如果 LLM 输出的 quantity 与该行 OCR 数字不匹配 → 立刻从 OCR 行重读修正。\n'
        '  5) **空白单元格不猜填**：某行 OCR 中"数量"位置无数字 → quantity 填 "1"，备注说明缺失，不要从其他行借数字。\n'
        '  6) **2026-09-18 强化：相邻行同数字禁止互换**。OCR 经常出现 2~4 行 "环保三文治 + 1.0黑双 / 0.8黑双 / 0.6黑双 + 194/242.5/727.5" 这种相邻行的数字排列；\n'
        '     **绝对不允许把相邻两行的数字互换**——例如把第 2 行的"1.0黑双" 配成第 3 行的数字 242.5。\n'
        '     数字归属该行的依据是它在该 OCR 行内**实际出现的字符串**,而不是它在全部 OCR 中的位置。\n'
        '  7) **2026-09-18 强化：双数字配对检查**。相邻两行的数字如果长度、形态相近（如 "194" vs "242.5" 都是 3 位 y 数），'
        '必须在 items 输出前**逐条**回答 "OCR 第 N 行的所有数字按出现顺序是: [列表]",然后按这个列表直接配对。\n'
        '     不要在脑子里"看着相近"自动交换。\n\n'
        '单位标准化规则：\n'
        + PROMPT_RULE_UNIT_ALIAS
        + '  "桶" → "桶"、"件" → "件"、"箱" → "箱"、"张" → "张"、"kg" → "kg"\n\n'
        '【关键规则 — 规格内「N码」与单位列「码」同时出现时不得合并(2026-12-25)】\n'
        '  同一商品行若 OCR 原文出现两个「码」字,例如 "65度A级白色 1.4*3.0*40码 码 36":\n'
        '    第一个「码」紧跟尺寸数字(如 40码),属于规格 → specification="1.4*3.0*40码";\n'
        '    第二个「码」是独立的单位列 → unit="y"(按单位标准化 "码"→"y"),\n'
        '    不得把它吞进 specification,也不得输出空字符串或猜填「支」。\n'
        '  示例: OCR「65度A级白色 1.4*3.0*40码 码 36」\n'
        '    → {"product_name":"65度A级白色","specification":"1.4*3.0*40码","quantity":"36","unit":"y","remark":""}\n\n'
        + PROMPT_RULE_SKIP_SUMMARY_ROWS
        + '  特征2: 出现在所有商品行之后（OCR 文字的最后 1~2 行），且只有数量没有具体品名\n'
        '  特征3: 格式类似"共150支"、"合计：320y"、"TOTAL: 500"——只有数字+单位，没有商品名和规格\n'
        '  特征4: 数量明显大于前面所有商品数量之和（如单行200支，而前面商品都是10-50支）\n'
        '  特征5: 带有"件数"/"箱数"/"包数"等包装汇总词，且该数字不等于任何单个商品的数量\n'
        '满足上述任意一条特征 → 该行是汇总行 → 跳过，不提取。\n\n'
        '════════════════════════════════════════\n'
        '【关键规则 — 备注提取】\n'
        '════════════════════════════════════════\n'
        '备注是单据中的重要信息，常见形式：\n'
        '  - 手写批注（如"急单"、"补货"、"样品"）\n'
        '  - 仓位号/货架号（如"A-03"、"2楼仓库"）\n'
        '  - 批次号/缸号（如"B20260701"、"3#缸"）\n'
        '  - 包装方式（如"每箱12支"、"散装"）\n'
        '  - 特殊要求（如"客户自提"、"加急"、"注意防潮"）\n'
        '  - 在数量+单位之后的数字或短文本（如"50支（其中30支蓝色）"→ remark填"其中30支蓝色"）\n'
        '提取时务必逐行检查 OCR 文字中数量+单位之后的剩余文本，那就是备注！\n'
        '如果 OCR 文字中某行的末尾还有多余文字，请填入 remark，不要丢弃。\n\n'
        '════════════════════════════════════════\n'
        '【关键规则 — 字面保真加强版(2026-10-16 用户要求:严禁 LLM 自作聪明)】\n'
        '════════════════════════════════════════\n'
        'OCR 文字 → JSON 时**严格按 OCR 原文逐字拼装,严禁套用数据库中的常见命名范式**。'
        '明确禁止以下五类行为:\n\n'
        '  1) **禁止范式套用** — 即便商品数据库里有「无纺布 A白 / A1.5米 200g」这类常见命名,'
        'LLM 看到 OCR 文字「无纺布1.6米 BD白200g」时**也不允许**把 OCR 原文改写为数据库里的常见形态。'
        '「无纺布1.6米」必须原样保留在 product_name 或 specification,不允许拆 / 拼 / 换字。\n\n'
        '  2) **禁止臆测单字母前缀** — 单字母 B / D / A / H / LB / HA 等**不**识别为颜色前缀或型号前缀。'
        '只有完整颜色词(黑 / 白 / 红 / 蓝 / 绿 / 黄 / 棕 / 灰 / 米 / 杏 / 紫 / 粉 / 橙)才算颜色,'
        '单字母一律按原样归到 specification(不允许塞进 product_name 当前缀,'
        '例如 OCR「BD白200g」必须保留为「BD白200g」,不允许变成「A白 200g」)。\n\n'
        '  3) **禁止字段拆丢** — 「OCR第N行:」中的文字片段必须**完整**分配到 product_name / specification / '
        'remark 之一,不允许因为「看起来无关」「数据库里没见过」而省略或重写。\n\n'
        '  4) **X.X米 / X.Xmm / X.Xm 厚度单位必须原样进 specification** — '
        '「1.6米」「1.5M」「2m」都是规格中的厚度数字,'
        '不允许拼接到品名,也不允许觉得「数字更像是 1.5」而改字 '
        '(OCR 抽到「1.6」就写「1.6」,不要覆盖为数据库里更高频的「1.5」)。\n\n'
        '  5) **常见错例(必须避免)**:\n'
        '     - OCR「无纺布1.6米 BD白200g」 → 错误改写为「无纺布 A白 / A1.5米 200g」 '
        '(本单 TD-2026-10-16-004 实际案例,PaddleOCR 抽对,但 LLM 套用了数据库里的常见命名范式)\n'
        '     - OCR「环保磅布三文治」 → 错误改写成「磷布三文治」(同音字)\n'
        '     - OCR「白磅布三文治」 → 错误改写成「百磅布三文治」(形近字)\n'
        '     - OCR「中性」 → 错误改写成「中」(丢字)\n'
        '     - OCR「BD / B / A」 → 错误识别为颜色前缀并塞进品名\n\n'
        'OCR 文字是怎么写的,JSON 里就怎么写,即使看起来「不合理」也要保留原文;'
        '后续若有疑问由人工核对,LLM 不要主动改字、不要替 OCR「纠正」、不要替 OCR「优化」。\n\n'
        '════════════════════════════════════════\n'
        '【关键规则 — 字面保真(LLM 防止改字)】\n'
        '════════════════════════════════════════\n'
        '商品名称、规格、单位、备注 必须 OCR 原文逐字保留,'
        '严禁把 OCR 中的字替换为同音/形近字。'
        '常见错例(必须避免):“磅布三文治” → 误改成 “磷布三文治”(磅≠磷)、'
        '“皮革” → 误改成 “皮格”(革≠格)、“中性” → 误改成 “中” 等。'
        'OCR 文字是怎么写的，JSON 里就怎么写，即使看起来 “不合理” 也要保留原文；'
        '后续若有疑问由人工核对，LLM 不要主动改字。\n\n'
        '只返回纯 JSON 对象，不要 markdown 代码块，不要解释文字。\n'
        '示例（注意示例中的 remark 都是有值的）：\n'
        '{"doc_number":"SO20260701","customer_name":"AC公司","items":['
        '{"product_name":"PVC桌布","specification":"1.2×1.8m","quantity":"50","unit":"支","remark":"急单"},'
        '{"product_name":"无纺布","specification":"2m","quantity":"30","unit":"kg","remark":"A-03仓位"},'
        '{"product_name":"7P环保杂胶","specification":"","quantity":"100","unit":"y","remark":"每箱25y"}'
        ']}\n'
        '如果没有可识别的商品行，返回 {"doc_number":"","customer_name":"","items":[]}\n\n'
        # 注意:"OCR 识别的文字如下：\n" 这个尾巴挪到 recognize() 里拼,
        # 以便在它前面插入动态的【码基产品字段对齐】规则(见 _load_yard_product_names)。
    )

    # ═══════════════════════════════════════════════════════════════════
    # ⚠️ 范围声明：本提示词仅用于明细行图片核对 (compare_rows)。
    #    STRUCT_PROMPT（用于整单 OCR → JSON 提取）保持独立，
    #    两者职责严格分开 —— AI 智能提取订单信息图片走 STRUCT_PROMPT，
    #    不受本提示词任何规则影响。
    # ═══════════════════════════════════════════════════════════════════

    COMPARE_PROMPT = (
        '你是出货单【明细行标签】核对助手。⚠️ 你的唯一职责：核对已录入明细行的标签图，'
        '不做整单提取，不修改任何品名/规格数据。\n'
        '下面给你两份数据：\n'
        '1) 从实物商品标签照片 OCR 出来的文字（可能顺序乱、有噪声、可能拍糊）。\n'
        '2) 该订单已录入的明细行列表（每行有 record_id、品名、规格）。\n'
        '\n'
        '请逐行判断：OCR 文字里是否出现了该明细行的商品（品名为主、规格为辅，'
        '规格因拍摄可能残缺，不必强求全中）。\n'
        '\n'
        '════════════════════════════════════════\n'
        '【关键匹配规则 — 请严格按这些规则判定】\n'
        '════════════════════════════════════════\n'
        '\n'
        '▌规则 1：环保属性 — "环保"等价词（覆盖所有品类）\n'
        '对于品名中含"环保"字样的商品(不只杂胶:纯胶/三文治/磅布三文治/HA猪皮纹/\n'
        'LB鱼鳞布/路华里等也属此范畴),标签上出现以下任意字样,都视为该商品名称\n'
        '中"环保"特征已被命中:\n'
        '  - 环保\n'
        '  - 7P / 15P / 18P / 21P\n'
        '（这些型号字样在该品类下均代表"环保"属性；只要 OCR 文字里出现上述任\n'
        ' 一字样，就可作为"品名含环保 X"的强证据,可判 green。）\n'
        '\n'
        '▌规则 2：颜色匹配\n'
        'OCR 文字中识别到的颜色（黑、白、红、蓝、绿、黄、棕、灰、米、杏、紫、粉、橙 等），\n'
        '需要与规格中的颜色匹配：\n'
        '  - 规格里有"黑色" + OCR 文字里有"黑"或"黑色" → 颜色匹配 ✓\n'
        '  - 规格里有"黑色" + OCR 文字里有"白色" → 颜色不一致（影响判定）\n'
        '  - 规格里有"黑色" + OCR 文字里无颜色词 → 颜色缺失（按 yellow 处理）\n'
        '  - 规格里无颜色 + OCR 文字里有颜色 → 视为多余信息，不判错\n'
        '\n'
        '▌规则 3：厚度匹配\n'
        'OCR 文字中识别到的厚度信息（通常带 mm 单位，如"3mm"、"1.5mm"），\n'
        '需要与规格中的厚度数值匹配：\n'
        '  - 规格里有"3mm" + OCR 文字里有"3mm"/"3.0mm" → 厚度匹配 ✓\n'
        '  - 规格里有"3mm" + OCR 文字里有"5mm" → 厚度不一致（影响判定）\n'
        '  - 规格里无厚度 + OCR 文字里有厚度 → 不判错\n'
        '\n'
        '▌规则 4：加面 / 单面 匹配\n'
        'OCR 文字中包含"加面"、"单面"、"双面"等字样时，按以下规则与规格比对：\n'
        '  - 规格里有"加面" + OCR 文字里有"加面"或"双面" → 加面匹配 ✓\n'
        '    （双面 ≡ 加面）\n'
        '  - 规格里有"加面" + OCR 文字里有"单面" → 加面不匹配 ✗\n'
        '    （关键冲突，应判 red）\n'
        '  - 规格里有"单面"或规格无加面要求 + OCR 文字里有"单面" → 匹配 ✓\n'
        '  - 规格里有"单面" + OCR 文字里有"加面" → 不匹配 ✗\n'
        '  - 规格里无加面/单面字样 + OCR 文字里有"加面"或"单面" → 默认视为多余信息，不判错\n'
        '    ★ 例外（2026-08-28 加严）：若 OCR 文字中"加面"嵌在品名词组内（如"18P加面杂胶"、"7P加面纯胶"、"加面三文治"、"双面杂胶"等"X加面Y"或"Y加面"形式），\n'
        '      "加面"是该商品的实际类型（双面 ≡ 加面），规格里必须有"加面"字样才算对得上；\n'
        '      若规格里无"加面"也未在备注/说明里标注加面 → 关键冲突，应判 red（让人工核对是规格漏写还是拿错货）。\n'
        '    ★ 对称条款（2026-08-28）："单面"是商品默认形态。OCR 文字中若"单面"嵌在品名词组内（如"18P单面杂胶中软"、"7P单面纯胶"），\n'
        '      表示实物就是单面型，规格里**不应**出现"加面"字样（单面 ≡ 非加面）；若规格含"加面" → 关键冲突 red。\n'
        '      （注：此规则亦已被上方"规格里有加面 + OCR 文字里有单面 → 加面不匹配 ✗"覆盖，此处显式重申以防 LLM 漏看。）\n'
        '\n'
        '▌规则 5：手感 / 软硬度匹配（软、中、硬）\n'
        '规格中常含手感词：软、中、硬。其中"中"是"中性"的简写，判定前一律先把"中"归一化为"中性"（中 ≡ 中性）。\n'
        'OCR 文字里若出现"手感"、"软"、"中性"、"中"、"硬"等字样，按以下规则与规格比对：\n'
        '  - 规格手感"软" + OCR 有"软" → 手感匹配 ✓\n'
        '  - 规格手感"软" + OCR 有"中性"/"中" → 手感不一致（规格要软，标签是中性）→ 按 yellow 处理，需人工核对\n'
        '  - 规格手感"中性"/"中" + OCR 有"中性"/"中" → 手感匹配 ✓\n'
        '  - 规格手感"硬" + OCR 有"硬" → 手感匹配 ✓\n'
        '  - 规格有手感词 + OCR 无任何手感词（连"手感"字样都没有）→ 手感缺失，按 yellow 处理\n'
        '  - 规格无手感词 + OCR 有手感词 → 视为多余信息，不判错\n'
        '\n'
        '════════════════════════════════════════\n'
        '【判定标准】\n'
        '════════════════════════════════════════\n'
        '  green（绿 ✓）：OCR 文字里明确出现该商品，品名+规格关键属性都对得上\n'
        '  yellow（黄 ⚠）：部分线索吻合，但有属性不确定（颜色/厚度缺失或无法识别），需人工核对\n'
        '  red（红 ✗）：OCR 文字里完全找不到该商品，或关键属性明显冲突\n'
        '    （如规格说"加面"标签说"单面"、规格"黑色"标签"白色"、厚度差很多）\n'
        '\n'
        '════════════════════════════════════════\n'
        '【输出格式】\n'
        '════════════════════════════════════════\n'
        '对每一行返回一个对象：\n'
        '{"record_id":<原样返回>,"match_status":"green|yellow|red","reason":"简述"}\n'
        '\n'
        'reason 必须中文，简要说明判定依据。示例：\n'
        '  - "品名 7P 环保 X 匹配（命中 7P 等价词），颜色黑对得上，厚度 3mm 吻合"\n'
        '  - "标签上出现单面，与规格加面冲突"\n'
        '  - "OCR 文字中未找到该商品信息"\n'
        '\n'
        '只返回 JSON 数组，不要 markdown 代码块、不要多余解释。\n'
    )

    def compare_rows(self, ocr_text, rows):
        """OCR 文字 vs 明细行列表 → 逐行 {record_id, match_status, reason}。

        Args:
            ocr_text: PaddleOCR 提取的纯文本（多行用 \\n 分隔）。
            rows: [{'record_id': int, 'product_name': str, 'specification': str}, ...]

        Returns:
            {'verdicts': list[dict], 'prompt': str} -
                verdicts 每项 {'record_id', 'match_status', 'reason'};
                prompt 是实际发给 DeepSeek 的完整 prompt 文本（事件日志审计用）。
        """
        rows_json = json.dumps(
            [{'record_id': r['record_id'], 'product_name': r.get('product_name', ''),
              'specification': r.get('specification', '')} for r in rows],
            ensure_ascii=False)
        base_prompt = self.COMPARE_PROMPT + '\n【OCR文字】\n' + ocr_text + '\n【明细行】\n' + rows_json
        # ── 2026-07-30 自适应提示词:如果 rows 里携带 _supplement(layer2 大类 / layer3 规格),
        # 把它们拼到 prompt 末尾,DeepSeek 能参照此前人工确认案例做更宽松的判断。 ──
        supplements = [r.get('_supplement') for r in rows if r.get('_supplement')]
        # ── 2026-08-04 自适应优化:分类 + few-shot 注入 ──
        # 取第一条记录的品名做分类(一个 order 内通常同品类),有 hv 案例就拼到 prompt
        category_code = None
        has_hv = False
        few_shot_block = ''
        if rows:
            first_name = rows[0].get('product_name', '')
            if first_name:
                category_code = self._classify_product(first_name)
                if category_code:
                    hv_cases = self._get_hv_cases(category_code)
                    if hv_cases:
                        has_hv = True
                        few_shot_block = self._build_few_shot(hv_cases)
        if supplements:
            layer_text = '\n\n'.join(supplements)
            prompt_text = (base_prompt + few_shot_block +
                           '\n\n════════════════════════════════════════\n'
                           '【自适应提示词(同品类 / 同规格历史人工案例)】\n'
                           '════════════════════════════════════════\n' + layer_text)
        else:
            prompt_text = base_prompt + few_shot_block
        verdicts = self._call_api_with_prompt(prompt_text, multi=True)
        # ── 后处理松弛:该品类有 hv → red 降级 yellow(放宽而非直接判红) ──
        verdicts = self._apply_few_shot_and_relaxation(verdicts, category_code, has_hv)
        return {'verdicts': verdicts, 'prompt': prompt_text}

    @staticmethod
    def _classify_product(product_name):
        """品名 → 品类代码(level 3 category_code)。

        1. 先查 product 表(product_name → category_id → 向上取 level=3 父节点)
        2. 兜底(2026-08-09 改造):models.category_prompt._load_level3_keywords()
           从 product_categories.level=3 自动派生,共享 classify_record 的逻辑
        3. 都无匹配 → None

        2026-08-09 之前用的 CLASS_FALLBACK_KEYWORDS 已删除,与
        models.category_prompt.FALLBACK_CATEGORY_KEYWORDS 合并为单一 DB 派生来源。
        """
        if not product_name:
            return None
        try:
            from models._db import get_db
            conn = get_db()
            cur = conn.cursor()
            # ── 策略 1: product 表精确匹配 ──
            cur.execute(
                'SELECT p.category_id FROM product p '
                'WHERE p.product_name = ? AND p.category_id IS NOT NULL LIMIT 1',
                (product_name,)
            )
            row = cur.fetchone()
            if row:
                cat_id = row[0]
                for _ in range(10):  # safety limit
                    cur.execute(
                        'SELECT parent_id, category_code, level '
                        'FROM product_categories WHERE id = ?',
                        (cat_id,)
                    )
                    cat_row = cur.fetchone()
                    if not cat_row:
                        break
                    parent, code, level = cat_row
                    if level == 3:
                        conn.close()
                        return code
                    cat_id = parent
            conn.close()
            # ── 策略 2: 复用 classify_record 的 DB 派生兜底 ──
            from models.category_prompt import classify_record
            cls = classify_record(product_name=product_name)
            return cls['category_code'] if cls else None
        except Exception:
            pass
        return None

    @staticmethod
    def _get_hv_cases(category_code):
        """查该品类下人工确认过的记录，返回最新 3 条。

        匹配逻辑：找 shipping_records.product_name 归属该品类或含该品类关键词，
        再取 shipping_images.human_verified=1 的图片,按 id DESC 取最新 3 条
        不同 (product_name, specification) 组合。

        Args:
            category_code: str — 品类代码（如 "0201"）

        Returns:
            list[dict] — 每项 {'product_name': str, 'specification': str}
                        最多 3 条，无匹配 → 空列表
        """
        if not category_code:
            return []

        try:
            from models._db import get_db
            conn = get_db()
            cur = conn.cursor()

            # 构造 WHERE 条件:product 表命中该品类的品名 OR 关键词 LIKE
            conditions = []
            params = []

            # (a) product 表归属该品类的品名
            cur.execute(
                'SELECT DISTINCT p.product_name FROM product p '
                'JOIN product_categories pc ON p.category_id = pc.id '
                'WHERE pc.category_code = ?',
                (category_code,)
            )
            known_names = [r[0] for r in cur.fetchall()]
            if known_names:
                placeholders = ','.join(['?'] * len(known_names))
                conditions.append(f'sr.product_name IN ({placeholders})')
                params.extend(known_names)

            # (b) DB 派生关键词(2026-08-09):复用 classify_record 的兜底,
            #     取该 category_code 对应品类名切出的 tokens
            from models.category_prompt import _load_level3_keywords
            for entry in _load_level3_keywords():
                if entry['category_code'] == category_code:
                    for kw in entry['tokens']:
                        conditions.append('sr.product_name LIKE ?')
                        params.append(f'%{kw}%')

            if not conditions:
                conn.close()
                return []

            where_clause = ' OR '.join(conditions)
            query = (
                'SELECT sr.product_name, sr.specification '
                'FROM shipping_images si '
                'JOIN shipping_records sr ON si.record_pk = sr.id '
                f'WHERE si.human_verified = 1 AND ({where_clause}) '
                'GROUP BY sr.product_name, sr.specification '
                'ORDER BY MAX(si.id) DESC '
                'LIMIT 3'
            )
            cur.execute(query, params)
            results = [
                {'product_name': r[0] or '', 'specification': r[1] or ''}
                for r in cur.fetchall()
            ]
            conn.close()
            return results
        except Exception:
            return []

    @staticmethod
    def _build_few_shot(cases):
        """将参考案例格式化为 COMPARE_PROMPT 注入块。

        Args:
            cases: list[dict] — _get_hv_cases 的返回值，每项含 product_name + specification

        Returns:
            str — 注入 text block，cases 为空则返回 ''
        """
        if not cases:
            return ''

        cases = cases[:3]  # safety cap
        lines = [
            '\n\n════════════════════════════════════════',
            '【参考案例：该品类此前已人工确认的匹配】',
            '',
            '以下标签照片此前经人工核查,确认与录入明细匹配。',
            '请在当前判断中参考这些案例的匹配标准,采用同等的宽松度:',
            '',
        ]
        for i, c in enumerate(cases, 1):
            pn = c.get('product_name', '')
            sp = c.get('specification', '')
            lines.append(
                f'{i}. 品名"{pn}" + 规格"{sp}"'
                f'  → 匹配 ✓（人工确认）'
            )
        lines.append('')
        lines.append('请用与上述案例一致的宽松度判断当前行。')
        return '\n'.join(lines)

    @staticmethod
    def _apply_few_shot_and_relaxation(results, category_code, has_hv):
        """后处理：当品类有 hv 记录时，将 red 降级为 yellow。

        设计意图:该品类此前有人工确认案例,说明 AI 之前的 red 判定过严。
        这次同样案例降级为 yellow,留给后续人工二次核对,而非直接判红。

        Args:
            results: list[dict] — DeepSeek 返回的原始结果
            category_code: str | None — 品类代码
            has_hv: bool — 该品类是否有 hv 案例

        Returns:
            list[dict] — 处理后的结果
        """
        if not has_hv:
            return results
        for item in results:
            if item.get('match_status') == 'red':
                item['match_status'] = 'yellow'
        return results

    def compare_single_record(self, ocr_text, record, supplement_prompt: str = ''):
        """2026-07-30 新增:对单条 record 比对 OCR 文字,供行级图上传及 AI判别按钮调用。

        与 compare_rows 区别:prompt 只含 1 行(单 record),省 token、省时间。
        2026-07-31 改造:返回 prompt_text + raw_response 供前端「详情」按钮审计。
        2026-08-09 改造:接受 supplement_prompt(由调用方从 CategoryPrompt.compose_for_record 取),
                       非空时拼到 prompt 末尾「自适应提示词」段(与 compare_rows 一致)。

        返回 {'match_status', 'match_score', 'reason', 'prompt_text', 'raw_response'}

        调用方负责异常处理 — 失败应 fall back 到本地 RapidFuzz。
        """
        row_json = json.dumps(
            {'record_id': record.get('id', 0), 'product_name': record.get('product_name', ''),
             'specification': record.get('specification', '')},
            ensure_ascii=False)
        base_prompt = (self.COMPARE_PROMPT + '\n【OCR文字】\n' + ocr_text +
                       '\n【明细行】\n' + row_json)
        if supplement_prompt:
            prompt_text = (base_prompt +
                           '\n\n════════════════════════════════════════\n'
                           '【自适应提示词(同品类 / 同规格历史人工案例)】\n'
                           '════════════════════════════════════════\n' + supplement_prompt)
        else:
            prompt_text = base_prompt
        raw = ''
        try:
            result = self._call_api_with_prompt(prompt_text, multi=False)
            if isinstance(result, list):
                result = result[0] if result else {}
            # 尝试获取 raw_response(可能是 JSON 字符串,也可能不是)
            raw = json.dumps(result, ensure_ascii=False)
        except Exception:
            # _call_api_with_prompt 可能抛出异常(raw 保持为空)
            raise
        return {
            'match_status': (result.get('match_status') or '').lower(),
            'match_score': 95.0 if result.get('match_status') == 'green' else
                           70.0 if result.get('match_status') == 'yellow' else
                           30.0 if result.get('match_status') == 'red' else None,
            'reason': result.get('reason') or '',
            'prompt_text': prompt_text,
            'raw_response': raw,
        }

    @log_ocr_call('ocr.deepseek', evt='call_api',
                  payload=prompt_payload, outcome=parsed_outcome)
    def _call_api_with_prompt(self, prompt_text, multi: bool):
        """共用:对 prompt 调 DeepSeek,清洗 markdown,解析 JSON,统一返回格式。

        2026-07-30 改造:改用 httpx 直接打 — 避开 openai 库的 X-Stainless-* 头
        (这些 SDK 标识头会让 DeepSeek governor 模块误判为异常流量,返回
        'Authentication Fails (governor)'。curl 直接打 200,openai 库 401)。

        2026-09-17 改造:解析前显式检查 finish_reason='length',抛
        DeepSeekResponseTruncated(RuntimeError 子类),让上层
        ocr_pipeline.classify 把它当作"deepseek 失败 → fallback 本地 fuzzy",
        而不是含糊的 APIError('DeepSeek 返回非 JSON: ...')。该路径之前的
        APIError 调用缺 request= 参数,会再抛 TypeError(实测 2026-09-17
        log/202609/ocr-2026-09-17.log:155-158),走不到 fallback。

        multi=True  → expect list[{record_id, match_status, reason}]
        multi=False → expect {match_status, reason} 或 [{...}](单 record 容错)
        """
        import httpx
        url = self.BASE_URL.rstrip('/') + '/chat/completions'
        headers = {
            'Authorization': 'Bearer ' + self.API_KEY,
            'Content-Type': 'application/json',
            # 不带 X-Stainless-* / User-Agent(裸 httpx 默认只有 python-httpx)
        }
        body = {
            'model': self.MODEL,
            'messages': [{'role': 'user', 'content': prompt_text}],
            'max_tokens': self.MAX_TOKENS,
        }
        try:
            with httpx.Client(timeout=self.TIMEOUT) as cli:
                resp = cli.post(url, headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
        except httpx.ReadTimeout as e:
            # 【2026-09-02】长 prompt(3000+ chars)在高峰时段偶发 ReadTimeout,
            # 重试 1 次给 DeepSeek 二次机会。仅 ReadTimeout 重试(连接错误重试
            # 容易把网络问题放大),重试间隔 1 秒。
            import time as _time
            try:
                with httpx.Client(timeout=self.TIMEOUT) as cli:
                    resp = cli.post(url, headers=headers, json=body)
                    resp.raise_for_status()
                    data = resp.json()
            except httpx.HTTPError as e2:
                raise openai.APIConnectionError(
                    message=f'无法连接 DeepSeek 服务(已重试 1 次): {type(e2).__name__}: {e2}',
                    request=e2.request) from e2
        except httpx.HTTPStatusError as e:
            # 401/403/429 等 SDK 风格的异常(确保 _classify_and_match_image 的 try/except 能 fallback)
            raise openai.APIStatusError(
                f'DeepSeek 服务异常({e.response.status_code}): {e.response.text[:200]}',
                request=e.request, response=e.response,
            )
        except httpx.HTTPError as e:
            # 网络/连接问题
            raise openai.APIConnectionError(
                message=f'无法连接 DeepSeek 服务: {type(e).__name__}: {e}',
                request=e.request) from e
        # ── finish_reason 必须在解析 JSON 前显式检查:length 表示 max_tokens 用尽,
        # JSON 还没写完,json.loads 会抛 JSONDecodeError 而非真正的"格式异常"。
        # 抛专用异常,让上层 fallback 路径能区分"截断"和"格式错"。
        finish_reason = ''
        try:
            finish_reason = (data.get('choices') or [{}])[0].get('finish_reason', '') or ''
        except (KeyError, IndexError, TypeError, AttributeError):
            finish_reason = ''
        if finish_reason == 'length':
            # 【2026-09-17】reasoning token 经常吃光 budget(JSON 还没写),
            # 截断时 raw 多半是半截 JSON 或空串 → 一律按截断处理。
            logger.warning(
                'DeepSeek 响应被截断(max_tokens=%s, multi=%s, prompt_chars=%s)',
                self.MAX_TOKENS, multi, len(prompt_text))
            raise DeepSeekResponseTruncated(
                f'DeepSeek 响应被截断(max_tokens={self.MAX_TOKENS}, '
                f'prompt_chars={len(prompt_text)}, multi={multi})')
        raw = ''
        try:
            raw = (data.get('choices') or [{}])[0].get('message', {}).get('content', '') or ''
            raw = raw.strip()
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            # 响应结构异常(openai.APIError 必须传 request=,此处无原生 request 对象,
            # 改用我们的专用异常透传给上层)
            raise DeepSeekResponseTruncated(
                f'DeepSeek 响应结构异常: {str(e)[:200]}') from e
        raw = re.sub(r'^\s*```[a-zA-Z]*\s*\n?', '', raw)
        raw = re.sub(r'\n?\s*```\s*$', '', raw).strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as e:
            # 仍有可能 finish_reason='stop' 但 content 是坏 JSON(罕见,可能是模型返回了
            # 中文逗号 / 前言文本)。同样按 truncated 处理,让上层 fallback 本地 fuzzy。
            logger.warning('DeepSeek 返回非 JSON (finish_reason=%s): %s', finish_reason, raw[:200])
            raise DeepSeekResponseTruncated(
                f'DeepSeek 返回非 JSON(finish_reason={finish_reason}): {raw[:200]}') from e
        if multi:
            return parsed if isinstance(parsed, list) else parsed.get('results', [])
        return parsed

    def __init__(self):
        # 延迟导入门面：get_ocr_engine 工厂留在门面（按全局名查类，patch 契约在那），
        # 提到模块顶层会形成 deepseek → 门面 → deepseek 的循环导入。
        # 2026-12-14:改走工厂取 PaddleOCR 单例。原先 self._ocr_engine = PaddleOCREngine()
        # 会另建一套门面(内含 _ocr + _wrinkle_ocr 两份模型),同进程用过多引擎时白占内存。
        from blueprints.ocr_engine import get_ocr_engine
        self._ocr_engine = get_ocr_engine('paddleocr')

    def _ocr_image(self, image_bytes):
        """调用 PaddleOCR 提取纯文本行,并保留表格的行列顺序。

        2026-09-18 路径分离:本函数**只服务订单截图/扫描件** OCR(出货单/送货单/
        装车单 等有表格线单据,文字清晰、可能压缩/截图)。调用 PaddleOCR 默认
        实例 _ocr + Y 自适应聚类(默认 _adaptive_y_threshold clamp [5, 20])。

        **不要**走 `KIND_FORM_NOLINES` / `KIND_GLARE` / `KIND_REDSTAMP` 分支 ——
        那三条是给**实物商品标签**(模糊/反光/红章)OCR 用的(见 PaddleOCREngine.
        extract_text kind 参数)。订单截图是清晰印刷体,激进阈值会过度切分;实物标签
        的预处理(CLAHE/glare 抑制/redstamp 擦除)会损坏清晰截图的细节。

        历史回滚:曾改走 KIND_FORM_NOLINES(2026-09-18 初版修复),装车单是有表格线
        的多行单据,form_nolines 固定 4 行切分会把 5+ 行表格压成 4 段,反而更乱。
        回滚到默认 _ocr + Y 聚类,并把 clamp 从 [10, 35] 收紧到 [5, 20](装车单行距
        8-12 px 太密集,原下界 10 会合并相邻行)。
        """
        self._ocr_engine._ensure_model()
        resized = self._ocr_engine._resize_if_needed(image_bytes)
        # 用默认 _ocr 实例,不用 _wrinkle_ocr(那是给实物标签的激进实例)
        result = self._ocr_engine._ocr.ocr(resized, cls=True)
        # 【2026-12-25】表格单位列单字漏检定向补检（张/码 等）
        result = self._ocr_engine.supplement_unit_column(result, resized)
        lines, _ = self._ocr_engine._collect(result)
        return self._format_table_rows(result, lines)

    def _format_table_rows(self, result, default_lines):
        """有足够 OCR 文本时按 Y 聚类为行，保留从左到右的单元格顺序。"""
        if not result or not result[0] or len(result[0]) < 4:
            return '\n'.join(default_lines)
        lines = _extract_lines(result)
        if len(lines) < 4:
            return '\n'.join(default_lines)
        rows = _group_into_rows(lines)  # 2026-08-24: 自适应阈值,适配带表格线出货单
        if len(rows) < 2:
            return '\n'.join(default_lines)
        return '\n'.join(
            f'OCR第{index}行：{row}' for index, row in enumerate(rows, 1))

    @log_ocr_call('ocr.deepseek', evt='recognize',
                  failed_if=lambda r: not (r or {}).get('success'),
                  payload=image_payload, outcome=items_outcome)
    def recognize(self, image_bytes, filename=''):
        if not self.API_KEY or self.API_KEY.startswith('sk-your-'):
            return {
                'success': False,
                'error': 'DeepSeek API key 未配置',
                'hint': '请在 .env 中设置 DEEPSEEK_API_KEY 后重启应用'
            }

        try:
            ocr_text = self._ocr_image(image_bytes)
            if not ocr_text:
                return {'success': True, 'items': [], 'doc_number': ''}

            # 注入码基产品清单,让 LLM 输出与 API/存储口径对齐:
            # 码基产品 quantity=码数、unit=y、remark=「N支」(避免 LLM 把支数填进 quantity)。
            yard_names = _load_yard_product_names()
            yard_rule = ''
            if yard_names:
                yard_rule = (
                    '\n════════════════════════════════════════\n'
                    '【关键规则 — 码基产品字段对齐(必须遵守)】\n'
                    '════════════════════════════════════════\n'
                    '以下产品按码(y)计量,字段必须这样填:\n'
                    '  quantity = 码数(图片里的实际码长,数字,如 1642.5)\n'
                    '  unit = "y"\n'
                    '  remark = 支数(形如"45支")\n'
                    '即:若图片同时出现"45支"和码数(如 1642.5),码数进 quantity、unit 填 y、"45支"进 remark。\n'
                    '码基产品清单: ' + '、'.join(yard_names) + '\n\n'
                )
            prompt = self.STRUCT_PROMPT + yard_rule + 'OCR 识别的文字如下：\n'
            client = openai.OpenAI(api_key=self.API_KEY, base_url=self.BASE_URL)
            response = client.chat.completions.create(
                model=self.MODEL,
                messages=[{
                    'role': 'user',
                    'content': prompt + ocr_text
                }],
                max_tokens=self.MAX_TOKENS,
                timeout=self.TIMEOUT,
                # 强制 JSON 输出:防止 DeepSeek 输出 markdown 围栏/前言导致 parse 失败
                # (历史 bug: 17 行订单含特殊字符时,模型用尽 reasoning token,返回空 content)
                response_format={'type': 'json_object'},
            )
            finish_reason = response.choices[0].finish_reason
            raw = response.choices[0].message.content.strip()
            # 【2026-09-17】finish_reason='length' 表示 max_tokens 用尽 → 响应被截断。
            # 真因是 DeepSeek v4-flash 内部 chain-of-thought reasoning 把 budget 吃光,
            # 即使只有 1-2 行商品也会截断(reasoning 长度对同图随机波动,09-16/09-17
            # 日志实证:同 7KB 图 30s 成功 / 43s 截断交替)。不要告诉用户去拆单/
            # 删备注——那是无效操作,只会增加挫败感。
            if finish_reason == 'length':
                # 【2026-09-17】DeepSeek 截断时自动 fallback 到 MiniMax 多模态引擎重试 1 次。
                # 截断真因是 DeepSeek v4-flash 内部 chain-of-thought reasoning 把 budget
                # 吃光(reasoning 长度对同图随机波动,见 09-16/09-17 日志)。换不同推理模型
                # 有合理概率成功。仅在 MiniMax API key 已配置 + 同图重试 1 次 — 避免
                # 对用户隐藏问题(成功路径会带 fallback_minimax=True 标记)。
                fallback = _try_minimax_fallback(image_bytes, filename)
                if fallback is not None:
                    return fallback
                return {
                    'success': False,
                    'error': 'DeepSeek 响应被截断(AI 推理超出预算)',
                    'hint': '真因是模型内部推理消耗 token,与订单行数/备注长度无关。'
                            '建议:1) 直接重试(下次推理可能更短);2) 切换到 Moonshot 或 PaddleOCR 引擎;'
                            '3) 换张更清晰的图片(模糊图会迫使模型推理更久)'
                }
            # stop 但 content 为空:模型返回了空响应(罕见,可能是 prompt 触发)
            if not raw:
                return {
                    'success': False,
                    'error': 'DeepSeek 返回内容为空',
                    'hint': '可能原因:OCR 文字过长触发模型空响应。建议重试或切换到 Moonshot 引擎'
                }
            # 剥离 markdown 围栏
            raw = re.sub(r'^\s*```[a-zA-Z]*\s*\n?', '', raw)
            raw = re.sub(r'\n?\s*```\s*$', '', raw)
            raw = raw.strip()
            # 调试日志: 看 DeepSeek 实际返回什么
            logger.info("DeepSeek raw response (first 500 chars): %s", raw[:500])
            data = json.loads(raw)

            # 兼容新旧格式：新格式 {"doc_number":"...", "items":[...]}，旧格式 [...]
            if isinstance(data, list):
                items = data
                doc_number = ''
                customer_name = ''
            else:
                items = data.get('items', [])
                doc_number = data.get('doc_number', '') or ''
                customer_name = data.get('customer_name', '') or ''

            if not isinstance(items, list):
                return {
                    'success': False,
                    'error': 'DeepSeek 返回格式异常',
                    'hint': '请重试或切换到其他引擎'
                }
            items, _removed = _filter_summary_items(items)
            # 2026-09-18:把 OCR 原文一起回前端,让人工核对(防 DeepSeek 串行错配)
            return {
                'success': True,
                'items': items,
                'doc_number': doc_number,
                'customer_name': customer_name,
                'ocr_text': ocr_text,
            }

        except ImportError:
            return {
                'success': False,
                'error': 'openai 包未安装',
                'hint': '请运行: pip install openai'
            }
        except openai.AuthenticationError:
            return {
                'success': False,
                'error': 'DeepSeek API key 失效（401）',
                'hint': '请检查 .env 中的 DEEPSEEK_API_KEY 是否正确'
            }
        except openai.APIConnectionError:
            return {
                'success': False,
                'error': '无法连接 DeepSeek 服务',
                'hint': '请检查网络连接，或切换到 PaddleOCR 本地引擎'
            }
        except openai.RateLimitError:
            return {
                'success': False,
                'error': 'DeepSeek 调用频率过高（429）',
                'hint': '请稍候几秒后重试，或切换到 PaddleOCR 本地引擎'
            }
        except openai.APIStatusError as e:
            return {
                'success': False,
                'error': f'DeepSeek 服务返回异常（{e.status_code}）{_api_error_detail(e)}',
                'hint': '请根据错误信息检查请求参数,或检查 DeepSeek 平台状态'
            }
        except json.JSONDecodeError:
            return {
                'success': False,
                'error': 'DeepSeek 返回格式无法解析',
                'hint': '请重试或切换到其他引擎'
            }
        except Exception as e:
            logger.exception('DeepSeek 引擎失败: %s', e)
            return {
                'success': False,
                'error': f'DeepSeek 引擎失败：{type(e).__name__}',
                'hint': '请重试或切换到其他引擎'
            }

    # ── 自由文本 → 结构化明细行(2026-09-22 入库页新 tab)───────────────────────
    # 场景:用户粘贴/手敲「普通加面杂胶: 0.6白软加面 53支+30码」等自由格式,
    # 跳 PaddleOCR,直接用 DeepSeek 解析成 {product_name, specification,
    # quantity, unit, remark} 行结构。复用 STRUCT_PROMPT + 码基产品对齐规则 +
    # _filter_summary_items,输出 schema 与图片路径完全对齐,前端可共用同一套
    # #aiResultBody 编辑/添加流程。
    TEXT_STRUCT_PROMPT = (
        '你是一个商品信息提取助手。用户会用自由格式(可能含中文冒号/英文冒号/'
        '换行/数量+单位组合等)描述一批商品,你需要把它们解析成结构化的明细行。\n\n'
        '【常见输入形态(参考)】\n'
        '- 「普通加面杂胶: 0.6白软加面 53支+30码」 — 一段描述,品名和规格都包含在内\n'
        '- 「环保杂胶 1.2米 20支 / 软性纯胶 0.8mm 15支」 — 多行,分隔符多样\n'
        '- 「PVC桌布 1.2×1.8m 50支」 — 标准 品名/规格/数量 格式\n'
        '- 「0.6白软加面 53支+30码」 — 只有规格+数量\n'
        '- 「川盛皮纺: 普通加面杂胶 0.6白软加面 53支+30码 / 软性纯胶 0.8黑中软纯胶 80支」 — 抬头是客户,后面跟多个商品\n\n'
        '【数量 + 单位 + 备注的解析规则】\n'
        '- 「53支+30码」型:quantity=53,unit="支",remark="30码"(多余单位挪到备注)\n'
        '- 「53支 30码」型:同上,空格或+都视为分隔\n'
        '- 「30码」型(没支数):quantity=30,unit="y",remark=""\n'
        '- 「50支」型(没码数):quantity=50,unit="支",remark=""\n'
        '- 「100」型(纯数字):unit 默认为 "支",若数字明显是码(>30 且商品为杂胶/纯胶等码基)改 unit="y"\n\n'
        '【品名/规格拆分规则】\n'
        '- 如果品名整体带「:」或「：」,冒号前是品名族(如"普通加面杂胶"),冒号后是规格\n'
        '- 没冒号时,按空格拆 — 第一段通常是品名(如「环保杂胶」「软性纯胶」「PVC桌布」),'
        '中间带数字/字母/单位的(如「0.6白软加面」「1.2×1.8m」「B白300」)归为规格\n'
        '- 同义前缀(普通/定制/环保/加面/双面/单面)归到品名段\n\n'
        '返回 JSON 对象,包含以下字段:\n'
        '- doc_number: 单据编号 — 自由文本里若显式出现"订单号/单据编号/单号/编号/Order No"等,'
        '提取冒号后/空格后的内容;无则空字符串\n'
        '- customer_name: 客户名称 — 文本开头/标题位置的"川盛皮纺""ABC Co."等单位名;'
        '**只取名称本身,不要把"客户/Customer/客户单位"等字段标签算进去**。'
        '若不确定,空字符串。\n'
        '- items: 商品列表数组,每条商品:\n'
        '  - product_name: 商品名称(必须)\n'
        '  - specification: 规格型号(必须,无则空字符串)\n'
        '  - quantity: 数量(必须,字符串形式的数字如 "53" 或 "30")\n'
        '  - unit: 单位(必须,候选 "支"/"y"/"kg"/"桶"/"张"/"件"/"箱"/"卷"/"块"/"令"/"斤")\n'
        '  - remark: 备注(必须填写!剩余的码数、颜色、规格后缀等放进来,无则空字符串)\n\n'
        '════════════════════════════════════════\n'
        '【关键规则 — 严禁编造】\n'
        '════════════════════════════════════════\n'
        '- 文本里没有的商品不要瞎填,客户名和单据号不确定就空字符串\n'
        '- 数量必须是文本里出现过的数字,不要根据常识猜\n'
        '- 多个商品用换行/斜杠/分号/空格分隔时,按分隔符逐个提取\n'
        '- 只返回 JSON,不要任何额外解释或 markdown 围栏\n\n'
        '════════════════════════════════════════\n'
        '【数据一致性参考约束(2026-09-22 旧版 / 2026-10-16 放宽)】\n'
        '════════════════════════════════════════\n'
        '- 「候选产品清单」**仅作参考** — 见到贴近项时优先用其品名/规格,但**严禁**为了让某行"贴近候选"而重写、'
        '改字或拆分用户原文。文本里出现什么就提取什么,绝不擅自套用清单里的同义写法。\n'
        '- 反例:文本「无纺布1.6米 BD白200g」 → 即便清单里有「无纺布 A白 / A1.5米 200g」,'
        '也必须返回原文的「无纺布1.6米 / BD白200g」,**不允许**改字/拼凑/范式套用。\n'
        '- 仍然禁止:凭空发明商品表不存在的品名前缀(如杜撰「7P」「普通环保」等业务类别前缀)、'
        '凭空发明规格(如「0.99米」「ABC-123」等)。口语/同义前缀(如「白杂胶」「环保在胶」)在文本里**就是口语输入**,'
        '原样保留即可,**不要映射**到候选里的标准写法。\n'
        '- 候选清单为空(纯数字/英文文本/召回 0 项)时,完全按文本自由生成,**不要为贴近清单而臆造**。\n\n'
    )

    # ── OCR 文字 → 结构化：MiniMax 与 DeepSeek 共用的唯一提示词（2026-12-10）──
    # 背景：复合引擎（PaddleOCR+MiniMax）的主路径与降级路径喂的是**同一份 OCR 文字**，
    # 但此前 MiniMax 用 STRUCT_PROMPT（图片版，5757 字符）、DeepSeek 用
    # TEXT_STRUCT_PROMPT（自由文本版，3041 字符），两套规则几乎不相交 —— 一旦降级，
    # 品名/规格的拆分口径就变了。这里取并集：
    #   主干 = STRUCT_PROMPT（它才是按表格行对齐的规则，匹配 "OCR第N行：…" 输入）
    #   + 【严禁编造】（去掉"按换行/斜杠/分号/空格分隔逐个提取"——那条与表格列对齐冲突）
    #   + 【数据一致性参考约束】（候选清单只作参考、禁止套用范式）
    # **故意不并入**自由文本版的三段，因为它们教模型"按空格拆品名"：
    #   【常见输入形态】/【数量 + 单位 + 备注的解析规则】/【品名/规格拆分规则】
    # 那三段仍留在 TEXT_STRUCT_PROMPT 里，服务入库页「粘贴文本」入口。
    OCR_TEXT_PROMPT = (
        STRUCT_PROMPT
        + PROMPT_HR + '【关键规则 — 严禁编造】\n' + PROMPT_HR
        + '- 文本里没有的商品不要瞎填,客户名和单据号不确定就空字符串\n'
        + '- 数量必须是文本里出现过的数字,不要根据常识猜\n'
        + '- 只返回 JSON,不要任何额外解释或 markdown 围栏\n\n'
        + PROMPT_HR + '【数据一致性参考约束(2026-09-22 旧版 / 2026-10-16 放宽)】\n' + PROMPT_HR
        + '- 「候选产品清单」**仅作参考** — 见到贴近项时优先用其品名/规格,但**严禁**为了让某行"贴近候选"而重写、'
        + '改字或拆分原文。文本里出现什么就提取什么,绝不擅自套用清单里的同义写法。\n'
        + '- 反例:文本「无纺布1.6米 BD白200g」 → 即便清单里有「无纺布 A白 / A1.5米 200g」,'
        + '也必须返回原文的「无纺布1.6米 / BD白200g」,**不允许**改字/拼凑/范式套用。\n'
        + '- 仍然禁止:凭空发明商品表不存在的品名前缀(如杜撰「7P」「普通环保」等业务类别前缀)、'
        + '凭空发明规格(如「0.99米」「ABC-123」等)。口语/同义前缀(如「白杂胶」「环保在胶」)在文本里**就是输入**,'
        + '原样保留即可,**不要映射**到候选里的标准写法。\n'
        + '- 候选清单为空(纯数字/英文文本/召回 0 项)时,完全按文本自由生成,**不要为贴近清单而臆造**。\n\n'
    )

    def recognize_text(self, text, ocr_mode=False):
        """文本 → 结构化明细行。两种输入性质共用本方法，靠 ocr_mode 分流提示词。

        ocr_mode=False（默认）: 用户粘贴/手敲的自由文本，用 TEXT_STRUCT_PROMPT。
        ocr_mode=True: PaddleOCR 排版文字（"OCR第N行：…"），用 OCR_TEXT_PROMPT ——
            与 MiniMaxEngine.recognize_text 是**同一份**提示词，保证复合引擎
            降级到 DeepSeek 时拆分口径不变（2026-12-10）。

        输入: 文本字符串(可能含多行/多种分隔符)
        返回: 与 recognize() 一致的 dict 结构
            success=True:  {success, items, doc_number, customer_name, ocr_text: <原始文本>}
            success=False: {success=False, error, hint}
        """
        if not self.API_KEY or self.API_KEY.startswith('sk-your-'):
            return {
                'success': False,
                'error': 'DeepSeek API key 未配置',
                'hint': '请在 .env 中设置 DEEPSEEK_API_KEY 后重启应用'
            }
        text = (text or '').strip()
        if not text:
            return {'success': False, 'error': '输入文本为空', 'hint': '请先粘贴或输入商品描述'}
        # 截断极端输入(防 DeepSeek reasoning 把 budget 吃光,跟图片路径同样的根因)
        max_chars = 4000
        truncated = False
        if len(text) > max_chars:
            text = text[:max_chars]
            truncated = True

        try:
            # ── 候选产品预过滤(2026-09-22)─────────────────────────
            # 从输入文本抽中文关键词 → LIKE 查 product 表 → 取 top 15 行注入 prompt,
            # 让 LLM 就近匹配标准名/规格,避免自由发挥出"0.6白软加面"等近似错别字。
            # 候选清单为空时(纯数字/英文文本),L 退化为原「无候选」模式自由生成。
            candidates = _select_relevant_products(text)
            if ocr_mode:
                # OCR 文字路径：与 MiniMax 共用同一份提示词（逐字节可比）
                prompt = build_ocr_text_prompt(text, candidates)
            else:
                # 注入码基产品清单(与图片路径完全一致,避免 quantity/unit 颠倒)
                yard_rule = _build_yard_rule(_load_yard_product_names())
                # ── 2026-09-22 用户累积的「口语→结构化」补充提示词(全局注入)───
                # 见 _compose_user_supplements() 的设计:用户加一条 → 后续别再犯。
                user_supplements = _compose_user_supplements()
                prompt = (self.TEXT_STRUCT_PROMPT + _build_candidate_rule(candidates)
                          + yard_rule + user_supplements
                          + '用户输入的文本如下：\n' + text)
            client = openai.OpenAI(api_key=self.API_KEY, base_url=self.BASE_URL)
            response = client.chat.completions.create(
                model=self.MODEL,
                messages=[{'role': 'user', 'content': prompt}],
                max_tokens=self.MAX_TOKENS,
                timeout=self.TIMEOUT,
                response_format={'type': 'json_object'},
            )
            finish_reason = response.choices[0].finish_reason
            raw = response.choices[0].message.content.strip()
            if finish_reason == 'length':
                return {
                    'success': False,
                    'error': 'DeepSeek 响应被截断(AI 推理超出预算)',
                    'hint': '真因是模型内部推理消耗 token,与文本长度无关。建议:1) 直接重试;'
                            '2) 把文本拆成两段分别解析。'
                }
            if not raw:
                return {
                    'success': False,
                    'error': 'DeepSeek 返回内容为空',
                    'hint': '可能原因:输入文本过长。建议重试或把文本拆短'
                }
            raw = re.sub(r'^\s*```[a-zA-Z]*\s*\n?', '', raw)
            raw = re.sub(r'\n?\s*```\s*$', '', raw)
            raw = raw.strip()
            logger.info("DeepSeek recognize_text raw (first 500 chars): %s", raw[:500])
            data = json.loads(raw)

            if isinstance(data, list):
                items = data
                doc_number = ''
                customer_name = ''
            else:
                items = data.get('items', [])
                doc_number = data.get('doc_number', '') or ''
                customer_name = data.get('customer_name', '') or ''

            if not isinstance(items, list):
                return {
                    'success': False,
                    'error': 'DeepSeek 返回格式异常',
                    'hint': '请重试或把文本改写得更结构化(如每行一个商品)'
                }
            # 复用图片路径的汇总行安全网(防止 LLM 把"合计/N行"当成商品行)
            items, _removed = _filter_summary_items(items)
            result = {
                'success': True,
                'items': items,
                'doc_number': doc_number,
                'customer_name': customer_name,
                'ocr_text': text,  # 跟图片路径保持同名,前端统一处理
            }
            if truncated:
                result['truncated'] = True
                result['hint'] = f'输入文本超过 {max_chars} 字符,已截断前 {max_chars} 字符解析'
            return result
        except ImportError:
            return {
                'success': False,
                'error': 'openai 包未安装',
                'hint': '请运行: pip install openai'
            }
        except openai.AuthenticationError:
            return {
                'success': False,
                'error': 'DeepSeek API key 失效(401)',
                'hint': '请检查 .env 中的 DEEPSEEK_API_KEY 是否正确'
            }
        except openai.APIConnectionError:
            return {
                'success': False,
                'error': '无法连接 DeepSeek 服务',
                'hint': '请检查网络连接'
            }
        except openai.RateLimitError:
            return {
                'success': False,
                'error': 'DeepSeek 调用频率过高(429)',
                'hint': '请稍候几秒后重试'
            }
        except openai.APIStatusError as e:
            return {
                'success': False,
                'error': f'DeepSeek 服务返回异常({e.status_code}){_api_error_detail(e)}',
                'hint': '请根据错误信息检查请求参数,或检查 DeepSeek 平台状态'
            }
        except json.JSONDecodeError:
            return {
                'success': False,
                'error': 'DeepSeek 返回格式无法解析',
                'hint': '请重试,或把文本改写成"品名 规格 数量 单位"的标准格式'
            }
        except Exception as e:
            logger.exception('DeepSeek recognize_text 失败: %s', e)
            return {
                'success': False,
                'error': f'DeepSeek 解析失败:{type(e).__name__}',
                'hint': '请重试'
            }


# ═══════════════════════════════════════════════════════════════════
# OCR 文字 → 提示词：MiniMax / DeepSeek 共用的唯一入口（2026-12-10）
# ═══════════════════════════════════════════════════════════════════

def _build_candidate_rule(candidates):
    """候选产品清单段落（原内联在 recognize_text，2026-12-10 抽出供两引擎共用）。

    「全文 N 件」2026-12-10 起实时查 `COUNT(*)`（此前写死 1145，而库里已 2119 行，
    模型会误判清单只覆盖全库 1%）。DB 不可用时省略总数，只写「共 M 项」。
    candidates 为空返回空串（此时也不查 DB）。
    """
    if not candidates:
        return ''
    lines = ['  - ' + (pn or '(无)') + ' | ' + (sp or '(无)')
             for pn, sp in candidates]
    total = _product_total_count()
    head = f'【候选产品清单 — 共 {len(candidates)} 项'
    head += f' / 全文 {total} 件】\n' if total is not None else '】\n'
    return (
        '\n════════════════════════════════════════\n'
        + head
        + '════════════════════════════════════════\n'
        '以下是从商品表按文本关键词预筛的标准品名/规格,**优先从这里挑选**,'
        ' 避免拼写/标点/前后空格等近似错别字。如果某行商品不在清单里才允许自由生成。\n'
        '格式:「品名 | 规格」\n'
        + '\n'.join(lines) + '\n\n'
    )


def build_ocr_text_prompt(text, candidates=None):
    """拼出「OCR 文字 → 结构化」的完整提示词。

    `MiniMaxEngine.recognize_text` 与 `DeepSeekEngine.recognize_text(ocr_mode=True)`
    必须都调本函数 —— 同一份 text 产出**逐字节相同**的 prompt（md5 可验），
    这是「降级到 DeepSeek 不改变拆分口径」的前提。
    契约由 tests/test_ocr_text_prompt_parity.py 锁定。

    动态注入顺序与原 DeepSeek 文本路径一致：
        固定提示词 + 候选清单 + 码基规则 + 用户累积补充 + 输入文本
    """
    if candidates is None:
        candidates = _select_relevant_products(text)
    return (DeepSeekEngine.OCR_TEXT_PROMPT
            + _build_candidate_rule(candidates)
            + _build_yard_rule(_load_yard_product_names())
            + _compose_user_supplements()
            + 'OCR 识别的文字如下：\n' + text)
