"""OCR 引擎共享基座（2026-12-10 拆分第 5 步）。

放这里的原因：`BaseOCREngine` / `_EnvApiKey` / 错误详情提取 / 跨引擎共享提示词片段
被多个引擎模块共用；若留在门面，会形成 `engines/* → 门面 → engines/*` 循环导入。

⚠️ 引擎内部**不要**直接 import `_suppress_glare` / `_detect_bg_color_from_np` 这类预处理
符号：它们必须经门面 `blueprints.ocr_engine` 解析（`from blueprints import ocr_engine
as _facade` 后 `_facade._suppress_glare`），否则
`patch('blueprints.ocr_engine._suppress_glare')` 会对着一个没人用的名字打桩 → 测试静默失效。
契约由 `tests/test_ocr_engine_facade_contract.py` 锁定。
"""
import os
import logging
from abc import ABC, abstractmethod

# 与门面同一个 logger 对象（同名 getLogger 返回单例），日志出处不变
logger = logging.getLogger('ocr.engine')


# ── 跨引擎共享的提示词规则片段（2026-12-10 抽取）───────────────────────────
# 为什么只抽这几段：MoonshotEngine 读**图片**、DeepSeekEngine 读**OCR 文字**，两种输入
# 模式的开场白与字段说明必然不同（"图片里的" vs "OCR 文字"），不该合并；但**领域规则**
# （单位归一 / 汇总行识别 / 码基计量）是业务口径，必须一字不差 —— 否则同一张单换个引擎
# 就可能得出不同结果。所以只把逐字相同的部分提成常量，两条路径都引用，改一处即生效。
# 校验方式：`scratchtools/_prompt_fingerprint.py` 比对重组前后各引擎提示词的 md5。
# MiniMaxEngine 已直接复用 `DeepSeekEngine.STRUCT_PROMPT`（不重写），无需再抽。
PROMPT_HR = '════════════════════════════════════════\n'

# 单位归一：仅含两条真正逐字相同的行。第三行（桶/件/箱/张/kg）两引擎已分叉
# （Moonshot 多一个"块"），属**刻意保留的差异**，留在各自提示词里，不在此处硬合并。
PROMPT_RULE_UNIT_ALIAS = (
    '  "支"/"PCS"/"pc"/"个"/"只" → "支"\n'
    '  "码"/"y"/"Y"/"YDS" → "y"\n'
)

# 汇总行识别：标题行 + 判定说明 + 特征1（两引擎逐字相同）。
# 特征2/4/5 两引擎词条不同（DeepSeek 是加强版，多"件数/箱数/包数"一条），故不并入。
PROMPT_RULE_SKIP_SUMMARY_ROWS = (
    PROMPT_HR
    + '【关键规则 — 汇总行识别与跳过】\n'
    + PROMPT_HR
    + '以下特征的行是汇总/合计行，必须跳过，不能作为商品行，也不能把它的数字填入任何商品的 remark：\n'
    + '  特征1: 包含"合计"/"总计"/"小计"/"共"/"总共"/"总数量"/"总金额"/"sum"/"total"等关键词\n'
)


def _build_yard_rule(yard_names):
    """码基产品字段对齐规则块 —— 图片识别与文本识别两条路径共用。

    原先在 ``recognize_text``（文本）与 ``recognize``（图片）里各写一份 11 行副本，
    文案必须逐字一致：quantity 放码数、unit 填 y、"45支"进 remark。
    空清单返回空串（调用方据此判断是否注入）。
    """
    if not yard_names:
        return ''
    return (
        '\n' + PROMPT_HR
        + '【关键规则 — 码基产品字段对齐(必须遵守)】\n'
        + PROMPT_HR
        + '以下产品按码(y)计量,字段必须这样填:\n'
        + '  quantity = 码数(若文本里同时出现码数和支数,码数进 quantity)\n'
        + '  unit = "y"\n'
        + '  remark = 支数(形如"45支")\n'
        + '即:若文本同时出现"45支"和码数(如 1642.5),码数进 quantity、unit 填 y、"45支"进 remark。\n'
        + '码基产品清单: ' + '、'.join(yard_names) + '\n\n'
    )

class _EnvApiKey:
    """API Key 描述符 —— **每次访问时才读环境变量**。

    ⚠️ 为什么不能在类体里写 `API_KEY = os.environ.get('XXX_API_KEY', '')`:
      那是在**模块导入时**求值一次,之后 os.environ 再变也不生效。
      而本项目的 .env 是 app.py 里 `load_dotenv()` 加载的 —— 只要有任何模块
      先于 app.py 导入 blueprints.ocr_engine(典型:tests/conftest.py 在收集期
      `from blueprints.ocr_engine import _engine_cache`),拿到的就是
      **永久的空串**,表现为「引擎没配 key / API 连接报 Bearer 空 token」,
      实际是导入顺序问题,极难查。

      改成描述符后,`self.API_KEY` 与 `Engine.API_KEY` 都读当前 env,
      与导入顺序彻底解耦。

    mock 兼容性:`mock.patch.object(DeepSeekEngine, 'API_KEY', 'sk-test')`
    取原值时走 `target.__dict__[name]` → 拿到的就是本描述符对象 →
    退出时原样还原,不会把真 key 写死成类属性。
    """

    def __init__(self, env_name: str):
        self._env_name = env_name

    def __get__(self, obj, objtype=None):
        return os.environ.get(self._env_name, '')

    # 故意不实现 __set__ —— 保持"非数据描述符"语义:
    # 实例级赋值(mock_engine.API_KEY = 'sk-fake')仍可生效(遮蔽描述符),
    # 不会因只读而抛 AttributeError。

class DeepSeekResponseTruncated(RuntimeError):
    """DeepSeek 响应被截断(max_tokens 用尽)或 JSON 解析失败。

    2026-09-17 新增:让上层(ocr_pipeline.classify / shipping.ai_match)能
    区分「DeepSeek 真正格式错」与「max_tokens 不够 → fallback 本地 fuzzy」,
    而不是统一 fallback 成本地或抛通用 APIError。
    """

def _api_error_detail(e):
    """从 OpenAI SDK 的 APIStatusError 提取服务端 body.message。

    不抛异常,失败返回空串。便于把"模型不存在/余额不足/参数非法"等
    具体原因透传到前端 error 字段,避免只看 400/401/422 还要查日志。

    兼容两种 body 结构:
      - OpenAI / Moonshot: {"error": {"message": "..."}}
      - DeepSeek:          {"message": "...", "type": "...", "code": "..."}
    """
    try:
        body = getattr(e, 'body', None) or {}
        if not isinstance(body, dict):
            return ''
        # 优先找嵌套结构 (OpenAI / Moonshot 风格)
        err = body.get('error')
        if isinstance(err, dict):
            msg = err.get('message')
            if isinstance(msg, str) and msg:
                return f' - {msg}'
        # 兜底:找顶层 message (DeepSeek 风格)
        msg = body.get('message')
        if isinstance(msg, str) and msg:
            return f' - {msg}'
    except Exception:
        pass
    return ''


class BaseOCREngine(ABC):
    """OCR 引擎基类。"""

    @abstractmethod
    def recognize(self, image_bytes, filename=''):
        """返回 {"success": bool, "items": [...], "error": str, "hint": str}"""
        ...
