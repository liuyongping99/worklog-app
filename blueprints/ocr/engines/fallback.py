"""DeepSeek 截断 → MiniMax 多模态兜底（2026-12-10 拆分第 5 步，原 2479–2519）。

单独成模块是为了断开环：DeepSeekEngine 需要它，而它需要 MiniMaxEngine，
MiniMaxEngine 又需要 `DeepSeekEngine.STRUCT_PROMPT`。故 MiniMaxEngine 在函数体内**延迟导入**。
"""
import os

from blueprints.ocr.engines.base import logger


# ═══════════════════════════════════════════════════════════════════
# DeepSeek 截断 fallback 到 MiniMax 多模态(2026-09-17)
# ═══════════════════════════════════════════════════════════════════

def _try_minimax_fallback(image_bytes, filename):
    """DeepSeek 截断时调 MiniMax 多模态重试 1 次。

    返回 None 表示 fallback 不可用(无 key / MiniMax 也失败 / MiniMax 抛异常),
    调用方继续走 DeepSeek 原报错 — MiniMax 是静默 fallback,其错误不该泄漏给用户。
    返回 dict 表示 MiniMax 成功结果(已带 fallback_minimax=True 标记)。

    仅当 MINIMAX_API_KEY 已配置时才启用 — 跟现有 DEEPSEEK_API_KEY 一致走 .env。

    多模态路径:不传 PaddleOCR 文本,让 MiniMax-M3 直接看图。DeepSeek 已用
    PaddleOCR 抽过一轮文本,但多模态模型看原图通常更准(09-17 决策)。
    """
    # 延迟导入：MiniMaxEngine 反过来依赖 DeepSeekEngine.STRUCT_PROMPT，
    # 顶层 import 会形成环。
    from blueprints.ocr.engines.minimax import MiniMaxEngine

    minimax_key = os.environ.get('MINIMAX_API_KEY', '').strip()
    if not minimax_key or minimax_key.startswith('sk-your-'):
        logger.info(
            'DeepSeek 截断,但 MiniMax 未配置(MINIMAX_API_KEY 未设),跳过 fallback')
        return None
    try:
        logger.info('DeepSeek 截断,fallback 到 MiniMax 多模态(图片 + OCR 文本)')
        result = MiniMaxEngine().recognize(image_bytes, filename)
        if not result.get('success'):
            # MiniMax 也失败 → 不让 MiniMax 错误覆盖 DeepSeek 错误,返回 None
            # 让上层继续走 DeepSeek 的"AI 推理超出预算"提示
            logger.warning('MiniMax fallback 失败: %s', result.get('error', '?'))
            return None
        # 成功路径:加审计标记
        result['fallback_minimax'] = True
        result['original_engine'] = 'deepseek'
        logger.info(
            'MiniMax fallback 成功(items=%s, doc_number=%s)',
            len(result.get('items') or []),
            result.get('doc_number') or '')
        return result
    except Exception as e:
        # fallback 自身炸了不能影响主流程,只 log
        logger.exception('MiniMax fallback 异常: %s', e)
        return None
