"""Moonshot 云端引擎（2026-12-10 拆分第 5 步，原 ocr_engine.py 420–663 原样迁入）。

读**图片**的多模态路径。与 DeepSeekEngine 的差别只在输入形态（图片 vs OCR 文字），
领域规则（单位归一 / 汇总行 / 码基）引用 base 里的共享常量 —— 改规则请改常量，
不要在这里另抄一份。
"""
import os
import re
import json
import base64

from blueprints.ocr.engines.base import (
    BaseOCREngine,
    PROMPT_RULE_SKIP_SUMMARY_ROWS,
    PROMPT_RULE_UNIT_ALIAS,
    _EnvApiKey,
    _api_error_detail,
    logger,
)
from blueprints.ocr_log import image_payload, items_outcome, log_ocr_call
from blueprints.ocr.product_knowledge import _load_yard_product_names
from blueprints.ocr.text_parse import _filter_summary_items


# ═══════════════════════════════════════════════════════════════════
# Moonshot 云端引擎（从 shipping.py 抽取）
# ═══════════════════════════════════════════════════════════════════

class MoonshotEngine(BaseOCREngine):
    """Moonshot Kimi k2.6 Vision API 引擎。

    维护提示(2026-07-25):Moonshot 也会下线旧模型,如果未来出现 400 "model not found",
    先到 https://platform.moonshot.cn/docs 查看当前可用模型清单再改这里。
    """

    API_KEY = _EnvApiKey('MOONSHOT_API_KEY')
    BASE_URL = 'https://api.moonshot.cn/v1'
    MODEL = 'kimi-k2.6'  # Moonshot 当前视觉模型;下线时改这里
    MAX_TOKENS = 24000  # 【2026-09-17】从 12000 加倍到 24000:实测 reasoning 长度对同图
    # 随机波动,12000 仍偶发 finish_reason='length'(09-17 11:03 单次 2 行跑了 69s
    # 才成功,reasoning 几乎榨干)。加倍给 24K token reasoning 余量。
    # 同步 TIMEOUT 60→120(见下)。
    TEMPERATURE = 1  # Kimi k2.6 锁死 temperature 必须为 1
    TIMEOUT = 120  # 【2026-09-17】reasoning 用满 24K token 在慢网络下可能跑 90s+,
    # 60s 必超时 ReadTimeout。从 60 翻倍到 120 留 2 倍冗余。

    PROMPT = (
        '你是一个商品信息提取助手。请仔细看这张图片，识别其中的商品列表。\n'
        '图片中可能包含出货单、送货单、报价单、库存表、装车单等。\n'
        '请提取所有商品行，返回一个 JSON 对象，包含以下字段：\n'
        '- doc_number: 单据编号 — 仔细找图片里的"订单号/单据编号/装车单号/单号/编号/票号/流水号/出库单号/Order No/Doc No/PO#/"等标识,'
        '通常在单据顶部/标题/右上角,无则空字符串\n'
        '- customer_name: 客户名称 — 客户字段经常出现在单据抬头/顶部,前面常带"客户/Customer/收货单位/购货单位/客户名称/收货人/收件人/客户单位/收货方/购货方/抬头"等标签,'
        '也可能是一个独立的单位/公司名(没有显式标签,但出现在抬头第一行/左上角)。'
        '**务必把单据抬头的单位/公司名提取出来** — 即使没有明确标签, 只要在标题/抬头/左上角出现的公司名就算。'
        '**注意区分**: 商品行右侧/下方的"备注/购货单位"等不算客户, 抬头第一行/左上角的单位/公司名才是客户。'
        '提取后去掉"客户:"等标签前缀,只保留公司名本身。无则空字符串。\n'
        '- from_warehouse: 发货仓库 — 找"发货仓库/出货仓库/调出仓库/from warehouse"等标签后面的值,'
        '如"芙蓉仓"。同价调拨单这类单据抬头必带。无则空字符串\n'
        '- to_warehouse: 收货仓库 — 找"收货仓库/目的仓库/调入仓库/to warehouse"等标签后面的值,'
        '如"田心仓"。无则空字符串\n'
        '- items: 商品列表数组，每条商品包含：\n'
        '  - product_name: 商品名称（必须）\n'
        '  - specification: 规格型号（必须，无则空字符串）\n'
        '  - quantity: 数量（必须）\n'
        '  - unit: 单位（必须）\n'
        '  - remark: 备注（必须填写！仔细看图片中该商品行右侧、下方、括号内是否有手写备注、'
        '批次号、仓位号、特殊要求等。确实没有才填空字符串）\n'
        '\n'
        '单位标准化：\n'
        + PROMPT_RULE_UNIT_ALIAS
        + '  "桶" → "桶"、"件" → "件"、"箱" → "箱"、"张" → "张"、"kg" → "kg"、"块" → "块"\n'
        '\n'
        + PROMPT_RULE_SKIP_SUMMARY_ROWS
        + '  特征2: 出现在表格末尾（所有商品行之后），且只有数量没有具体品名\n'
        '  特征3: 格式类似"共150支"、"合计：320y"、"TOTAL: 500"——只有数字+单位，没有商品名和规格\n'
        '  特征4: 数量明显大于前面所有商品数量之和（异常大）\n'
        '满足上述任意一条 → 汇总行 → 跳过不提取。\n'
        '\n'
        '════════════════════════════════════════\n'
        '【关键规则 — 备注提取】\n'
        '════════════════════════════════════════\n'
        '备注是重要信息，请逐行仔细检查：\n'
        '  - 手写批注（如"急单"、"补货"、"样品"）\n'
        '  - 仓位号/货架号（如"A-03"、"2楼仓库"）\n'
        '  - 批次号/缸号（如"B20260701"、"3#缸"）\n'
        '  - 包装方式（如"每箱12支"、"散装"）\n'
        '  - 数量+单位之后的括号内容（如"50支（其中30支蓝色）"→ remark填"其中30支蓝色"）\n'
        '如果一个商品行在数量+单位之后还有其他文字，那就是备注，请务必提取。\n'
        '\n'
        '如果某行只有部分信息，quantity默认"1"\n'
        '只返回纯 JSON 对象，不要其他解释文字，不要 markdown 代码块。\n'
        '示例（注意 remark 都有值）：\n'
        '{"doc_number":"SO20260701","customer_name":"AC公司",'
        '"from_warehouse":"芙蓉仓","to_warehouse":"田心仓","items":['
        '{"product_name":"PVC桌布","specification":"1.2×1.8m","quantity":"50","unit":"支","remark":"急单"},'
        '{"product_name":"无纺布","specification":"2m","quantity":"30","unit":"kg","remark":"A-03仓位"},'
        '{"product_name":"7P环保杂胶","specification":"","quantity":"100","unit":"y","remark":"每箱25y"}'
        ']}\n'
        '如果图片中没有任何可识别的商品行，返回 '
        '{"doc_number":"","customer_name":"","from_warehouse":"","to_warehouse":"","items":[]}'
    )

    def _image_to_data_url(self, image_bytes, filename):
        """将图片字节转为 data:image/...;base64,... URL。"""
        ext = os.path.splitext(filename)[1].lower() if filename else '.jpg'
        mime_map = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                    '.gif': 'image/gif', '.webp': 'image/webp'}
        mime = mime_map.get(ext, 'image/jpeg')
        b64 = base64.b64encode(image_bytes).decode('utf-8')
        return f'data:{mime};base64,{b64}'

    @staticmethod
    def _clean_response(raw_text):
        """剥离 markdown 围栏，返回纯 JSON 文本。"""
        raw_text = re.sub(r'^\s*```[a-zA-Z]*\s*\n?', '', raw_text)
        raw_text = re.sub(r'\n?\s*```\s*$', '', raw_text)
        return raw_text.strip()

    @log_ocr_call('ocr.moonshot', evt='recognize',
                  failed_if=lambda r: not (r or {}).get('success'),
                  payload=image_payload, outcome=items_outcome)
    def recognize(self, image_bytes, filename=''):
        if not self.API_KEY or self.API_KEY.startswith('sk-your-'):
            return {
                'success': False,
                'error': 'AI 识别功能未配置',
                'hint': '请在 .env 中设置 MOONSHOT_API_KEY'
                       '（申请地址 https://platform.moonshot.cn）后重启应用'
            }

        try:
            import openai
        except ImportError:
            return {
                'success': False,
                'error': 'openai 包未安装',
                'hint': '请运行: pip install openai'
            }

        data_url = self._image_to_data_url(image_bytes, filename)

        try:
            # 注入码基产品清单,让 LLM 输出与 API/存储口径对齐(同 DeepSeek 引擎):
            # 码基产品 quantity=码数、unit=y、remark=「N支」。
            yard_names = _load_yard_product_names()
            yard_rule = ''
            if yard_names:
                yard_rule = (
                    '\n\n════════════════════════════════════════\n'
                    '【关键规则 — 码基产品字段对齐(必须遵守)】\n'
                    '════════════════════════════════════════\n'
                    '以下产品按码(y)计量,字段必须这样填:\n'
                    '  quantity = 码数(图片里的实际码长,数字,如 1642.5)\n'
                    '  unit = "y"\n'
                    '  remark = 支数(形如"45支")\n'
                    '即:若图片同时出现"45支"和码数(如 1642.5),码数进 quantity、unit 填 y、"45支"进 remark。\n'
                    '码基产品清单: ' + '、'.join(yard_names)
                )
            client = openai.OpenAI(api_key=self.API_KEY, base_url=self.BASE_URL)
            response = client.chat.completions.create(
                model=self.MODEL,
                messages=[{
                    'role': 'user',
                    'content': [
                        {'type': 'image_url', 'image_url': {'url': data_url}},
                        {'type': 'text', 'text': self.PROMPT + yard_rule}
                    ]
                }],
                max_tokens=self.MAX_TOKENS,
                temperature=self.TEMPERATURE,
                timeout=self.TIMEOUT,
                # 【2026-09-15】对齐 DeepSeek:强制 JSON 直出
                # 不加这个,Kimi k2.6 内部 reasoning 消耗 max_tokens 把 budget 烧光,
                # 即使只有 3 行商品也会 finish_reason='length' 截断(JSON 还没写完)
                # 见 DeepSeekEngine 注释(2026-09-02 历史 bug)。
                response_format={'type': 'json_object'},
            )
            raw_text = response.choices[0].message.content.strip()
            raw_text = self._clean_response(raw_text)
            finish_reason = response.choices[0].finish_reason
            # 【2026-09-17】finish_reason='length' 表示 max_tokens 用尽 → 响应被截断。
            # 真因是 Kimi k2.6 内部 chain-of-thought reasoning 把 budget 吃光,
            # 即使只有 1-2 行商品也会截断(reasoning 长度对同图随机波动)。
            # 不要告诉用户去拆单/删备注——那是无效操作,只会增加挫败感。
            if finish_reason == 'length':
                return {
                    'success': False,
                    'error': 'Moonshot 响应被截断(AI 推理超出预算)',
                    'hint': '真因是模型内部推理消耗 token,与订单行数/备注长度无关。'
                            '建议:1) 直接重试(下次推理可能更短);2) 切换到 PaddleOCR 或 DeepSeek 引擎;'
                            '3) 换张更清晰的图片(模糊图会迫使模型推理更久)'
                }
            data = json.loads(raw_text)

            # 兼容新旧格式：新格式 {"doc_number":"...", "items":[...]}，旧格式 [...]
            # from_warehouse / to_warehouse 是 2026-10-21 加的:发货/收货仓库,
            # 供 _helpers.check_same_warehouse 做「同仓库流转」拦截。旧响应无此
            # 字段时走空串,不影响既有 item 解析。
            if isinstance(data, list):
                items = data
                doc_number = ''
                customer_name = ''
                from_warehouse = ''
                to_warehouse = ''
            elif isinstance(data, dict):
                items = data.get('items', [])
                doc_number = data.get('doc_number', '') or ''
                customer_name = data.get('customer_name', '') or ''
                from_warehouse = data.get('from_warehouse', '') or ''
                to_warehouse = data.get('to_warehouse', '') or ''
            else:
                items = None
                doc_number = ''
                customer_name = ''
                from_warehouse = ''
                to_warehouse = ''

            if not isinstance(items, list):
                return {
                    'success': False,
                    'error': 'AI 返回的数据格式无法解析',
                    'hint': '图片可能不够清晰，建议手动输入或换张图片重试'
                }
            items, _removed = _filter_summary_items(items)
            return {
                'success': True,
                'items': items,
                'doc_number': doc_number,
                'customer_name': customer_name,
                'from_warehouse': from_warehouse,
                'to_warehouse': to_warehouse,
            }

        except openai.AuthenticationError:
            return {
                'success': False,
                'error': 'AI 识别 API key 失效（401）',
                'hint': '请到 Moonshot 控制台（https://platform.moonshot.cn）重新生成 API key，'
                        '更新 .env 里的 MOONSHOT_API_KEY 后重启应用'
            }
        except openai.RateLimitError:
            return {
                'success': False,
                'error': 'AI 调用频率过高（429）',
                'hint': '请稍候几秒后重试'
            }
        except openai.APIConnectionError:
            return {
                'success': False,
                'error': '无法连接 Moonshot 服务',
                'hint': '请检查网络连接，或稍后重试'
            }
        except openai.APIStatusError as e:
            return {
                'success': False,
                'error': f'AI 服务返回异常（{e.status_code}）{_api_error_detail(e)}',
                'hint': '请根据错误信息检查请求参数,或检查 Moonshot 平台状态'
            }
        except json.JSONDecodeError:
            return {
                'success': False,
                'error': 'AI 返回的数据格式无法解析',
                'hint': '图片可能不规范，建议手动输入或换张图片'
            }
        except Exception as e:
            logger.exception('Moonshot 识别未预期错误: %s', e)
            return {
                'success': False,
                'error': f'识别失败：{type(e).__name__}',
                'hint': '请稍后重试；如反复出现请联系管理员查看应用日志'
            }
