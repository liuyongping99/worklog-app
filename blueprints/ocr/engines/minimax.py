"""MiniMax 云端多模态引擎（2026-12-10 拆分第 5 步，原 2522–2806 原样迁入）。

图片路径 `recognize()` 的 `STRUCT_PROMPT` **直接复用** `DeepSeekEngine.STRUCT_PROMPT`
（同一个对象，不是复制）。理由：两条路径的结构化目标一致，复制一份必然漂移；测试
`tests/test_ocr_prompt_shared_rules.py` 断言二者 `is` 同一对象。

文本路径 `recognize_text()` 改用 `build_ocr_text_prompt()`（2026-12-10）：
OCR 文字喂给 MiniMax 与 DeepSeek 现在共用同一份并集提示词，降级不改口径。
"""
import re
import json

import openai

from blueprints.ocr.engines.base import (
    BaseOCREngine,
    _EnvApiKey,
    _api_error_detail,
    logger,
)
from blueprints.ocr.engines.deepseek import DeepSeekEngine, build_ocr_text_prompt
from blueprints.ocr.product_knowledge import _load_yard_product_names
from blueprints.ocr.text_parse import _filter_summary_items


# ═══════════════════════════════════════════════════════════════════
# MiniMax 云端多模态引擎(2026-09-17,DeepSeek 截断 fallback + 可作主引擎)
# ═══════════════════════════════════════════════════════════════════

class MiniMaxEngine(BaseOCREngine):
    """MiniMax M3 多模态视觉引擎(国内 OpenAI 兼容 API)。

    用途:
    - 主路径:整单 / 入库 / 装柜 ai-recognize 选 MiniMax 作为识别引擎
    - fallback 路径:DeepSeek 截断时自动调 MiniMax 重试 1 次(见 _try_minimax_fallback)

    文档:https://platform.minimax.cn/docs/api-reference/text-chat-openai
    端点:https://api.minimaxi.com/v1(国内 OpenAI 兼容)
    模型:MiniMax-M3(支持 image_url 多模态输入,JPEG/PNG/GIF/WEBP,最大 10MB)

    配置:在 .env 写入 MINIMAX_API_KEY=sk-api-...,与 DEEPSEEK_API_KEY 一致不入 git。
    """

    API_KEY = _EnvApiKey('MINIMAX_API_KEY')
    BASE_URL = 'https://api.minimaxi.com/v1'
    MODEL = 'MiniMax-M3'
    MAX_TOKENS = 24000  # 与 DeepSeekEngine / MoonshotEngine 对齐(2026-09-17 加倍)
    TEMPERATURE = 1  # M3 推荐 1,见官方 quickstart
    TIMEOUT = 120  # 与 DeepSeekEngine 对齐(2026-09-17 加倍)

    # 复用 DeepSeekEngine 的 STRUCT_PROMPT — 提取规则完全相同,只是推理模型不同
    STRUCT_PROMPT = DeepSeekEngine.STRUCT_PROMPT

    def recognize(self, image_bytes, filename=''):
        if not self.API_KEY or self.API_KEY.startswith('sk-your-'):
            return {
                'success': False,
                'error': 'MiniMax API key 未配置',
                'hint': '请在 .env 中设置 MINIMAX_API_KEY 后重启应用'
            }

        # MiniMax 跟 Moonshot 一样支持多模态:image_url + text 一起发。
        # 不走 PaddleOCR(避免重复 OCR),让模型直接看图 + 我们的提示词。
        # PaddleOCR 的 OCR 文本(若 DeepSeek fallback 场景下传入)暂时丢弃 — 多模态
        # 模型直接看图准确率更高。DeepSeek fallback 调用方传进来的 ocr_text 参数
        # 仅作日志/debug 用。
        import base64
        b64 = base64.b64encode(image_bytes).decode('ascii')
        # data URL 前缀按文件扩展名猜,MiniMax 文档说支持 JPEG/PNG/GIF/WEBP
        ext = (filename.rsplit('.', 1)[-1] if '.' in filename else 'png').lower()
        mime = {'jpg': 'jpeg', 'jpeg': 'jpeg', 'png': 'png',
                'gif': 'gif', 'webp': 'webp'}.get(ext, 'png')
        data_url = f'data:image/{mime};base64,{b64}'

        # 注入码基产品清单(同 DeepSeekEngine.recognize)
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
        prompt = self.STRUCT_PROMPT + yard_rule

        try:
            client = openai.OpenAI(api_key=self.API_KEY, base_url=self.BASE_URL)
            response = client.chat.completions.create(
                model=self.MODEL,
                messages=[{
                    'role': 'user',
                    'content': [
                        {'type': 'image_url', 'image_url': {'url': data_url}},
                        {'type': 'text', 'text': prompt},
                    ],
                }],
                max_tokens=self.MAX_TOKENS,
                temperature=self.TEMPERATURE,
                timeout=self.TIMEOUT,
                response_format={'type': 'json_object'},
            )
            finish_reason = response.choices[0].finish_reason
            raw = (response.choices[0].message.content or '').strip()
            if finish_reason == 'length':
                return {
                    'success': False,
                    'error': 'MiniMax 响应被截断(AI 推理超出预算)',
                    'hint': '建议:1) 直接重试;2) 切换到 PaddleOCR 本地引擎'
                }
            if not raw:
                return {
                    'success': False,
                    'error': 'MiniMax 返回内容为空',
                    'hint': '可能原因:prompt 触发。建议重试或切换引擎'
                }
            raw = re.sub(r'^\s*```[a-zA-Z]*\s*\n?', '', raw)
            raw = re.sub(r'\n?\s*```\s*$', '', raw).strip()
            logger.info("MiniMax raw response (first 500 chars): %s", raw[:500])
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
                    'error': 'MiniMax 返回格式异常',
                    'hint': '请重试或切换到其他引擎'
                }
            items, _removed = _filter_summary_items(items)
            return {
                'success': True,
                'items': items,
                'doc_number': doc_number,
                'customer_name': customer_name,
            }
        except openai.APIConnectionError as e:
            return {
                'success': False,
                'error': f'MiniMax 连接失败:{type(e).__name__}',
                'hint': '检查网络 / API key 是否正确'
            }
        except openai.RateLimitError:
            return {
                'success': False,
                'error': 'MiniMax 调用频率过高（429）',
                'hint': '请稍候几秒后重试'
            }
        except openai.APIStatusError as e:
            return {
                'success': False,
                'error': f'MiniMax 服务返回异常（{getattr(e, "status_code", "?")}）',
                'hint': '请根据错误信息检查请求参数,或检查 MiniMax 平台状态'
            }
        except json.JSONDecodeError:
            return {
                'success': False,
                'error': 'MiniMax 返回格式无法解析',
                'hint': '请重试或切换到其他引擎'
            }
        except Exception as e:
            logger.exception('MiniMax 引擎失败: %s', e)
            return {
                'success': False,
                'error': f'MiniMax 引擎失败:{type(e).__name__}',
                'hint': '请重试或切换到其他引擎'
            }

    # ── 文本 → 结构化明细行(2026-10-04 出货页 PaddleOCR+MiniMax 选项)──────
    # 场景:用户选「🤖 PaddleOCR + MiniMax（推荐）」时,前端走
    # /api/v1/<page>-orders/ai-recognize → get_ocr_engine('paddleocr_minimax')
    # → PaddleOCRMiniMaxEngine.recognize(image_bytes) → 本方法把已抽好的 OCR 文字
    # 喂给 MiniMax 做结构化。失败时上层会降级到 DeepSeekEngine.recognize_text
    # (ocr_mode=True),所以本方法只关心成功路径 + 准确的失败错误消息,不引入二级
    # fallback(避免 fallback chain 不可控)。
    #
    # 提示词(2026-12-10):改走 build_ocr_text_prompt()，与 DeepSeek 的 OCR 文本路径
    # 是**同一个字符串**——此前用图片版 STRUCT_PROMPT，比 DeepSeek 那条少候选清单/
    # 用户补充，一降级口径就变。
    def recognize_text(self, text):
        if not self.API_KEY or self.API_KEY.startswith('sk-your-'):
            return {
                'success': False,
                'error': 'MiniMax API key 未配置',
                'hint': '请在 .env 中设置 MINIMAX_API_KEY 后重启应用'
            }
        text = (text or '').strip()
        if not text:
            return {'success': False, 'error': '输入文本为空', 'hint': '请先上传图片或粘贴文本'}
        # 截断极端输入(与 DeepSeek 同款防御 — 跟图片路径同样的根因)
        max_chars = 4000
        truncated = False
        if len(text) > max_chars:
            text = text[:max_chars]
            truncated = True

        try:
            prompt = build_ocr_text_prompt(text)
            client = openai.OpenAI(api_key=self.API_KEY, base_url=self.BASE_URL)
            response = client.chat.completions.create(
                model=self.MODEL,
                messages=[{'role': 'user', 'content': prompt}],
                max_tokens=self.MAX_TOKENS,
                temperature=self.TEMPERATURE,
                timeout=self.TIMEOUT,
                response_format={'type': 'json_object'},
            )
            finish_reason = response.choices[0].finish_reason
            raw = (response.choices[0].message.content or '').strip()
            # 截断直接失败 — PaddleOCRMiniMaxEngine 会自动降级到 DeepSeek 重跑
            if finish_reason == 'length':
                return {
                    'success': False,
                    'error': 'MiniMax 响应被截断(AI 推理超出预算)',
                    'hint': '真因是模型内部推理消耗 token。建议重试;上层会自动降级到 DeepSeek 重跑'
                }
            if not raw:
                return {
                    'success': False,
                    'error': 'MiniMax 返回内容为空',
                    'hint': '可能原因:输入文本触发模型空响应。建议重试'
                }
            raw = re.sub(r'^\s*```[a-zA-Z]*\s*\n?', '', raw)
            raw = re.sub(r'\n?\s*```\s*$', '', raw).strip()
            logger.info("MiniMax recognize_text raw (first 500 chars): %s", raw[:500])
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
                    'error': 'MiniMax 返回格式异常',
                    'hint': '请重试'
                }
            # 复用图片路径的汇总行安全网
            items, _removed = _filter_summary_items(items)
            result = {
                'success': True,
                'items': items,
                'doc_number': doc_number,
                'customer_name': customer_name,
                'ocr_text': text,  # 与 DeepSeekEngine.recognize_text 同名,前端统一处理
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
                'error': 'MiniMax API key 失效(401)',
                'hint': '请检查 .env 中的 MINIMAX_API_KEY 是否正确'
            }
        except openai.APIConnectionError:
            return {
                'success': False,
                'error': '无法连接 MiniMax 服务',
                'hint': '请检查网络连接'
            }
        except openai.RateLimitError:
            return {
                'success': False,
                'error': 'MiniMax 调用频率过高(429)',
                'hint': '请稍候几秒后重试'
            }
        except openai.APIStatusError as e:
            return {
                'success': False,
                'error': f'MiniMax 服务返回异常({e.status_code}){_api_error_detail(e)}',
                'hint': '请根据错误信息检查请求参数,或检查 MiniMax 平台状态'
            }
        except json.JSONDecodeError:
            return {
                'success': False,
                'error': 'MiniMax 返回格式无法解析',
                'hint': '请重试'
            }
        except Exception as e:
            logger.exception('MiniMax recognize_text 失败: %s', e)
            return {
                'success': False,
                'error': f'MiniMax 解析失败:{type(e).__name__}',
                'hint': '请重试'
            }
