"""PaddleOCR + MiniMax 复合引擎（2026-12-10 拆分第 5 步，原 2809–2896 原样迁入）。

PaddleOCR 抽文字 → MiniMax 结构化 → 失败降级 DeepSeek。
PaddleOCR 这一层挂掉 / 抽不出文字时，由 MiniMax 多模态直接看图兜底（12-10 补）。
"""
from blueprints.ocr.engines.base import BaseOCREngine, logger
from blueprints.ocr.engines.deepseek import DeepSeekEngine
from blueprints.ocr.engines.minimax import MiniMaxEngine


# ═══════════════════════════════════════════════════════════════════
# PaddleOCR + MiniMax 复合引擎(2026-10-04 出货页新选项,MiniMax 优先 + DeepSeek 兜底)
# ═══════════════════════════════════════════════════════════════════
class PaddleOCRMiniMaxEngine(BaseOCREngine):
    """PaddleOCR 抽文字 → MiniMax 结构化 → 失败时降级 DeepSeek。

    用户场景:出货/入库/装柜「智能添加 → 📷 AI 图片识别」tab 选
    「🤖 PaddleOCR + MiniMax（推荐）」时走本引擎。架构与原
    DeepSeekEngine.recognize() 完全同构 — 唯一差别是把 LLM 主路径换成
    MiniMax,失败时(API 401/429/连接错误/截断/JSON 解析失败)降级到
    DeepSeekEngine.recognize_text 完成结构化。

    关键契约:
      - 返回 dict 含 ocr_text 字段(前端两栏对照弹框 _smart_add_modal.html:124 用)
      - 成功路径 ocr_text = PaddleOCR 抽出的原文
      - 降级路径带 fallback_minimax_failed=True + original_engine='paddleocr_minimax'
      - PaddleOCR 不可用时的看图兜底带 fallback_paddle_failed=True，ocr_text 为空
      - 两边都失败 → 返回 MiniMax 错误 + ocr_text 字段(主路径优先)

    ⚠️ MiniMaxEngine 多模态路径(recognize)是 DeepSeek 截断时的内部 fallback
    (_try_minimax_fallback 调用),与本引擎职责不冲突。
    """

    def __init__(self):
        # 注意:_ocr_image 是 DeepSeekEngine 的实例方法(内部封装了 PaddleOCREngine
        # + _format_table_rows 表格行格式化),所以 OCR 抽取走 self._deepseek._ocr_image。
        # self._deepseek 同时也用作降级路径的 fallback 调用,一物两用不浪费。
        self._minimax = MiniMaxEngine()
        self._deepseek = DeepSeekEngine()

    def recognize(self, image_bytes, filename=''):
        # 1) PaddleOCR 抽文字(经 DeepSeekEngine 包装,带 _format_table_rows 行格式化)
        paddle_error = ''
        ocr_text = ''
        try:
            ocr_text = self._deepseek._ocr_image(image_bytes)
        except Exception as e:
            logger.exception('PaddleOCRMiniMaxEngine: PaddleOCR 抽文字失败: %s', e)
            paddle_error = f'PaddleOCR 失败:{type(e).__name__}'

        # 整单识别落一份 PaddleOCR 原文到 ocr 日志：结构化丢字(如单位列第二个「码」)
        # 时可直接核对是「提字漏读」还是「LLM 合并」，不再只能看 chars= 猜。
        if ocr_text:
            logger.info('PaddleOCRMiniMaxEngine: PaddleOCR 原文(%d chars): %s',
                        len(ocr_text), ocr_text[:1200].replace('\n', ' | '))

        # 1b) PaddleOCR 这一层不可用(抛异常 / 抽不出文字)→ MiniMax 多模态直接看图兜底
        #     2026-12-10 补:此前这一支直接甩失败让用户手切换引擎,明明手边就有多模态
        #     模型却没用。兜底不可用时仍按原样返回,不把 MiniMax 的错误覆盖真因。
        if paddle_error or not ocr_text:
            rescued = self._rescue_with_minimax(image_bytes, filename)
            if rescued is not None:
                return rescued
            if paddle_error:
                return {
                    'success': False,
                    'error': paddle_error,
                    'hint': '请确认 PaddleOCR 已安装,或切换到其他引擎(Moonshot/MiniMax 多模态)',
                    'ocr_text': ''
                }
            # 保持历史行为:抽不出文字且兜底不可用 → 空结果而非报错
            return {
                'success': True,
                'items': [],
                'doc_number': '',
                'customer_name': '',
                'ocr_text': ''
            }

        # 2) MiniMax 结构化(文本路径)
        try:
            result = self._minimax.recognize_text(ocr_text)
        except Exception as e:
            # 即便本方法内部已捕获所有异常,这里再兜一层防御
            logger.exception('PaddleOCRMiniMaxEngine: MiniMax 调用异常,降级 DeepSeek: %s', e)
            result = {'success': False, 'error': f'{type(e).__name__}: {e}', 'hint': ''}

        if result.get('success'):
            # MiniMaxEngine.recognize_text 已自带 ocr_text,这里冗余写一次确保字段存在
            result['ocr_text'] = ocr_text
            return result

        # 3) 降级 DeepSeek(ocr_mode=True → 与 MiniMax 用同一份并集提示词,
        #    保证只换模型、不换拆分口径;2026-12-10)
        logger.warning(
            'PaddleOCRMiniMaxEngine: MiniMax 失败(%s),降级到 DeepSeek 重跑',
            result.get('error', '?')
        )
        try:
            fallback = self._deepseek.recognize_text(ocr_text, ocr_mode=True)
        except Exception as e:
            logger.exception('PaddleOCRMiniMaxEngine: DeepSeek 兜底也失败: %s', e)
            result['ocr_text'] = ocr_text
            return result

        if fallback.get('success'):
            fallback['ocr_text'] = ocr_text
            fallback['fallback_minimax_failed'] = True
            fallback['original_engine'] = 'paddleocr_minimax'
            return fallback

        # 4) 两边都失败 → 返回 MiniMax 错误(主路径)+ ocr_text 字段(供前端展示)
        logger.warning(
            'PaddleOCRMiniMaxEngine: MiniMax 与 DeepSeek 都失败,返回 MiniMax 错误: %s / %s',
            result.get('error', '?'), fallback.get('error', '?')
        )
        result['ocr_text'] = ocr_text
        return result

    # ── PaddleOCR 失败 → MiniMax 看图兜底(2026-12-10)───────────────────
    def _rescue_with_minimax(self, image_bytes, filename=''):
        """PaddleOCR 抛异常或抽不出文字时,让 MiniMax 多模态直接看图重试。

        返回 None 表示兜底不可用(未配 key / MiniMax 也失败 / 抛异常),调用方维持
        原 PaddleOCR 的结果 —— MiniMax 的错误不该覆盖真实的抽字失败原因。
        返回 dict 表示兜底成功(已带 fallback_paddle_failed=True 标记)。

        与 `fallback.py::_try_minimax_fallback` 同构,区别只在触发条件:
        那条是「DeepSeek 图片路径被截断」,这条是「PaddleOCR 这一层挂了」。
        两条都走 MiniMaxEngine.recognize 看图,不传 OCR 文本(此时也没有)。
        """
        if not self._minimax.API_KEY or self._minimax.API_KEY.startswith('sk-your-'):
            logger.info(
                'PaddleOCR 失败,但 MiniMax 未配置(MINIMAX_API_KEY 未设),跳过看图兜底')
            return None
        try:
            logger.info('PaddleOCR 失败,兜底到 MiniMax 多模态直接看图')
            result = self._minimax.recognize(image_bytes, filename)
        except Exception as e:
            logger.exception('PaddleOCRMiniMaxEngine: MiniMax 看图兜底异常: %s', e)
            return None
        if not result.get('success'):
            logger.warning(
                'PaddleOCR 失败后 MiniMax 看图兜底也失败: %s', result.get('error', '?'))
            return None
        result['fallback_paddle_failed'] = True
        result['original_engine'] = 'paddleocr_minimax'
        # 看图路径没有 OCR 原文,前端两栏对照的左侧留空(字段必须存在,模板按它取值)
        result['ocr_text'] = ''
        logger.info(
            'MiniMax 看图兜底成功(items=%s, doc_number=%s)',
            len(result.get('items') or []),
            result.get('doc_number') or '')
        return result
