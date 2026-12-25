"""回力胶/弹力胶单位 y 或空单位预警测试（2026-12-24，2026-12-25 补空单位）。

口径：
  1. 三页 AI 识别共用 _helpers.check_rubber_unit_y_warning / attach_rubber_unit_y_warning。
  2. 品名含 回力胶 / 弹力胶 / 65度 / 白卷，且单位为 y/码/yard 类（unit_reason='y'）
     或未识别到空单位（unit_reason='empty'，前端会默认填「支」）→ 预警。
  3. 只预警不拦截：照常返回 200 + items + unit_warning，不改明细。
  4. 前端在 OCR 两栏对照确认后弹框，与仓库方向预警顺序弹出、不叠加。
"""
import io
import os
from unittest import mock

import pytest

from blueprints._helpers import (
    attach_rubber_unit_y_warning,
    check_rubber_unit_y_warning,
)
from tests import fake_png_bytes
from tests.test_api_mutation_gate import _test_operator_id

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _item(pn='65度A级白色', sp='1.4*3.0*40码', qty='36', unit='y'):
    return {'product_name': pn, 'specification': sp, 'quantity': qty,
            'unit': unit, 'remark': ''}


# ── 纯函数 ────────────────────────────────────────────────────────

@pytest.mark.parametrize('pn', ['65度A级白色', '白色回力胶', 'RA弹力胶黑色',
                                '卷材65度黑色按支', '无味 65度白卷'])
@pytest.mark.parametrize('unit', ['y', 'Y', ' y ', '码', 'yards'])
def test_rubber_unit_y_detected(pn, unit):
    result = {'success': True, 'items': [_item(pn=pn, unit=unit)]}
    hits = check_rubber_unit_y_warning(result)
    assert hits is not None and len(hits) == 1
    assert hits[0]['product_name'] == pn
    assert hits[0]['unit'] == unit.strip()
    assert hits[0]['unit_reason'] == 'y'
    assert 'unit_warning' not in result  # 判定函数只读,不改写识别结果


@pytest.mark.parametrize('pn', ['65度A级白色', '白色回力胶', 'RA弹力胶黑色', '无味 65度白卷'])
@pytest.mark.parametrize('unit', ['', None, '   '])
def test_rubber_unit_empty_detected(pn, unit):
    """OCR/LLM 未识别到单位时输出空串，前端默认填「支」，同样必须预警。"""
    result = {'success': True, 'items': [_item(pn=pn, unit=unit)]}
    hits = check_rubber_unit_y_warning(result)
    assert hits is not None and len(hits) == 1
    assert hits[0]['unit'] == ''
    assert hits[0]['unit_reason'] == 'empty'
    assert 'unit_warning' not in result


def test_rubber_unit_empty_real_order_1718():
    """2026-12-25 订单 TD-2026-12-21-012 的真实识别结果（OCR 原文未含单位）。"""
    result = {'success': True, 'items': [
        {'product_name': '日本纸777/700', 'specification': '1.0', 'quantity': '45', 'unit': '', 'remark': ''},
        {'product_name': '日本纸616/516', 'specification': '1.0', 'quantity': '1100', 'unit': '张', 'remark': '1件*1100'},
        {'product_name': '65度A级白色', 'specification': '1.4*3.0*40码', 'quantity': '36', 'unit': '', 'remark': ''},
    ]}
    hits = check_rubber_unit_y_warning(result)
    assert hits is not None and len(hits) == 1
    assert hits[0]['product_name'] == '65度A级白色'
    assert hits[0]['unit_reason'] == 'empty'
    attach_rubber_unit_y_warning(result)
    assert result['unit_warning']['rows'][0]['unit_reason'] == 'empty'


@pytest.mark.parametrize('item', [
    _item(pn='65度A级白色', unit='支'),
    _item(pn='日本纸777/700', unit='y'),
    _item(pn='白磅布三文治', unit='码'),
    _item(pn='日本纸777/700', unit=''),
])
def test_rubber_unit_y_not_detected(item):
    assert check_rubber_unit_y_warning({'success': True, 'items': [item]}) is None


@pytest.mark.parametrize('result', [
    {'success': False, 'items': [_item()]},
    {'success': True},
    {'success': True, 'items': []},
    {'success': True, 'items': ['bad']},
    None,
])
def test_rubber_unit_y_invalid_result(result):
    assert check_rubber_unit_y_warning(result) is None


def test_attach_only_sets_warning_when_hit():
    hit = {'success': True, 'items': [_item(), _item(pn='日本纸777/700', unit='张')]}
    assert attach_rubber_unit_y_warning(hit) is hit
    assert hit['unit_warning']['type'] == 'rubber_unit_y'
    assert len(hit['unit_warning']['rows']) == 1
    assert len(hit['items']) == 2

    clean = {'success': True, 'items': [_item(unit='支')]}
    attach_rubber_unit_y_warning(clean)
    assert 'unit_warning' not in clean


# ── 三页端点 ──────────────────────────────────────────────────────

PAGES = ('shipping', 'inbound', 'loading')


def _recognized(items=None):
    return {
        'success': True,
        'items': items if items is not None else [_item()],
        'doc_number': 'TD-TEST',
        'customer_name': '测试客户',
        'ocr_text': '65度A级白色 1.4*3.0*40码 36 y',
    }


def _post_image_recognition(client, page, recognized):
    engine = mock.Mock()
    engine.recognize.return_value = recognized
    with client.session_transaction() as sess:
        sess['operator_id'] = _test_operator_id()
    with mock.patch('blueprints.ocr_engine.get_ocr_engine', return_value=engine):
        return client.post(
            '/api/v1/%s-orders/ai-recognize' % page,
            data={'image': (io.BytesIO(fake_png_bytes()), 'label.png'),
                  'engine': 'moonshot'},
            content_type='multipart/form-data',
        )


@pytest.mark.parametrize('page', PAGES)
def test_three_pages_warn_and_keep_items(client, page):
    r = _post_image_recognition(client, page, _recognized())
    assert r.status_code == 200
    body = r.get_json()
    assert body['success'] is True
    assert len(body['items']) == 1
    assert body['unit_warning']['type'] == 'rubber_unit_y'
    assert body['unit_warning']['rows'][0]['product_name'] == '65度A级白色'
    assert body['unit_warning']['rows'][0]['unit'] == 'y'


@pytest.mark.parametrize('page', PAGES)
def test_three_pages_no_warning_for_zhi(client, page):
    r = _post_image_recognition(client, page, _recognized([_item(unit='支')]))
    assert r.status_code == 200
    assert 'unit_warning' not in r.get_json()


def test_inbound_text_branch_also_warns(client):
    engine = mock.Mock()
    engine.recognize_text.return_value = _recognized()
    with client.session_transaction() as sess:
        sess['operator_id'] = _test_operator_id()
    with mock.patch('blueprints.ocr_engine.get_ocr_engine', return_value=engine):
        r = client.post(
            '/api/v1/inbound-orders/ai-recognize',
            data={'text': '65度A级白色 1.4*3.0*40码 36 y', 'engine': 'deepseek'},
        )
    assert r.status_code == 200
    body = r.get_json()
    assert body['success'] is True
    assert body['unit_warning']['rows'][0]['unit'] == 'y'


# ── 前端接线（静态护栏）──────────────────────────────────────────

def test_template_wires_unit_warning_after_ocr_verify():
    with open(os.path.join(ROOT, 'templates', '_smart_add_modal.html'), encoding='utf-8') as f:
        html = f.read()
    assert 'var _smartUnitWarning = null;' in html
    assert '_smartUnitWarning = data.unit_warning || null;' in html
    assert 'function showUnitWarningIfAny()' in html
    assert '单位可能开错' in html
    assert '回力胶 / 弹力胶产品默认单位应为「支」' in html
    assert "r.unit_reason === 'empty'" in html
    assert '图片中未识别到单位，系统暂按「支」显示' in html
    assert '未识别到单位，暂按默认「支」显示，请核对单据' in html
    # 仓库预警存在时先弹仓库、关闭后再弹单位预警；无仓库预警时直接弹单位预警
    assert "if (!w) { showUnitWarningIfAny(); return; }" in html
    assert "confirmDialog(msg, function () { showUnitWarningIfAny(); }," in html
    # 每次识别前清干净
    assert '_smartUnitWarning = null;\n    var els' in html


def test_three_pages_share_smart_add_modal():
    for page in ('shipping-records.html', 'inbound-records.html', 'loading-orders.html'):
        with open(os.path.join(ROOT, 'templates', page), encoding='utf-8') as f:
            assert '_smart_add_modal.html' in f.read(), page


def test_frontend_never_silently_replaces_y_with_zhi():
    """识别结果为 码/Y/yard(s) 时，前端下拉/提交数组不得静默回退成「支」。"""
    import subprocess
    import re
    with open(os.path.join(ROOT, 'templates', '_smart_add_modal.html'), encoding='utf-8') as f:
        html = f.read()
    assert 'function _normalizeAiUnit(u)' in html
    assert "if (unitChoices.indexOf(unitVal) === -1) unitChoices.push(unitVal);" in html
    assert "un = _normalizeAiUnit(row.querySelector('[data-field=\"unit\"]').value);" in html
    with open(os.path.join(ROOT, 'static', 'js', 'ai_batch_add.js'), encoding='utf-8') as f:
        assert '_normalizeAiUnit' in f.read()
    # 直接执行模板里抽出的 _normalizeAiUnit，核对映射与后端白名单同源
    fn = re.search(r'function _normalizeAiUnit\(u\) \{.*?\n\}', html, re.S)
    assert fn is not None
    script = (fn.group(0) + '\n'
              + 'var cases = [["y","y"],["码","y"],["Y","y"],[" yards ","y"],["支","支"],["","支"],["kg","kg"]];\n'
              + 'cases.forEach(function(c){ var got = _normalizeAiUnit(c[0]); '
              + 'if (got !== c[1]) throw new Error(c[0] + " -> " + got + " != " + c[1]); });\n'
              + 'console.log("NORMALIZE_OK");')
    out = subprocess.check_output(['node', '-e', script], text=True, encoding='utf-8')
    assert 'NORMALIZE_OK' in out


def test_struct_prompt_keeps_second_ma_as_unit():
    """TD-2026-12-21-012 有两个「码」字：规格里的 40码 与单位列的 码。"""
    from blueprints.ocr.engines.deepseek import DeepSeekEngine
    from blueprints.ocr.engines.minimax import MiniMaxEngine
    prompt = DeepSeekEngine.STRUCT_PROMPT
    assert '规格内「N码」与单位列「码」同时出现时不得合并' in prompt
    assert '65度A级白色 1.4*3.0*40码 码 36' in prompt
    assert 'unit="y"' in prompt
    assert MiniMaxEngine.STRUCT_PROMPT is prompt  # 两引擎共用同一份提示词


def test_paddle_minimax_logs_ocr_raw_text(caplog):
    """整单识别在 ocr 日志里落 PaddleOCR 原文，便于定位漏字环节。"""
    from blueprints.ocr.engines.paddle_minimax import PaddleOCRMiniMaxEngine
    engine = PaddleOCRMiniMaxEngine()
    ocr_text = '65度A级白色 1.4*3.0*40码 码 36'
    with mock.patch.object(engine._deepseek, '_ocr_image', return_value=ocr_text), \
         mock.patch.object(engine._minimax, 'recognize_text',
                           return_value={'success': True, 'items': [], 'doc_number': ''}):
        with caplog.at_level('INFO', logger='ocr.engine'):
            engine.recognize(b'fake-image-bytes')
    assert any('PaddleOCR 原文' in r.message and '40码 码 36' in r.message
               for r in caplog.records)


def test_ai_recognize_debug_image_saved(client, tmp_path):
    """整单识别原图留档到独立目录，便于复现 PaddleOCR 单字漏检。"""
    import glob
    with mock.patch('blueprints._helpers.UPLOAD_ROOT', str(tmp_path)):
        r = _post_image_recognition(client, 'shipping', _recognized([_item(unit='y')]))
    assert r.status_code == 200
    saved = glob.glob(str(tmp_path / 'ai-recognize-debug' / '*' / 'shipping_*.png'))
    assert saved, '整单识别原图应落档'
    with open(saved[0], 'rb') as f:
        assert f.read() == fake_png_bytes()


def _det(text, x0, y0, x1, y1, conf=1.0):
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1]], [text, conf]]


def _td_2026_12_21_012_boxes():
    """TD-2026-12-21-012 原始 36 框的精简版：第 1/3 行单位列漏检。"""
    return [[
        _det('行号', 60, 105, 96, 126), _det('商品全名', 171, 103, 287, 128),
        _det('规格', 400, 104, 437, 128), _det('单位', 511, 105, 545, 126),
        _det('数量', 585, 105, 620, 126), _det('备注', 733, 105, 768, 126),
        _det('1', 69, 131, 86, 151), _det('日本纸777/700', 177, 129, 283, 151),
        _det('1. 0', 403, 130, 436, 153), _det('45', 591, 129, 616, 152),
        _det('2', 70, 155, 87, 175), _det('日本纸616/516', 177, 153, 284, 174),
        _det('1. 0', 403, 155, 434, 175), _det('张', 516, 153, 539, 175),
        _det('1100', 582, 154, 623, 176), _det('1件*1100', 646, 150, 719, 176),
        _det('3', 71, 179, 85, 197), _det('65度A级白色', 185, 177, 274, 199),
        _det('1.4+3.0*40码', 368, 177, 471, 199), _det('36', 590, 177, 616, 199),
        _det('1181', 583, 202, 620, 222), _det('制单人：柳永平', 37, 227, 151, 249),
    ]]


def test_unit_column_supplement_recovers_missing_zhang_and_ma():
    """单位列窄条 3x 补检补回第 1 行「张」和第 3 行单位列「码」。"""
    import numpy as np
    from blueprints.ocr_engine import PaddleOCREngine

    engine = PaddleOCREngine()
    main = _td_2026_12_21_012_boxes()
    # 单位列窄条（x≈496..560, y≈128..224）放大 3x 后的三行识别框
    strip = [[
        _det('张', 20, 20, 60, 52),
        _det('张', 20, 92, 60, 124),
        _det('码', 20, 164, 60, 196),
    ]]
    engine._ocr = mock.MagicMock()
    engine._ocr.ocr.return_value = strip
    result = engine.supplement_unit_column(main, np.zeros((297, 933, 3), dtype=np.uint8))
    from blueprints.ocr.engines.deepseek import DeepSeekEngine
    lines, _ = engine._collect(result)
    text = DeepSeekEngine()._format_table_rows(result, lines)
    assert '1 日本纸777/700 1. 0 张 45' in text
    assert '2 日本纸616/516 1. 0 张 1100 1件*1100' in text
    assert '3 65度A级白色 1.4+3.0*40码 码 36' in text
    assert engine._ocr.ocr.call_count == 1


def test_unit_column_supplement_skips_without_table_header():
    """无「单位」/「规格」表头时不触发窄条补检，保持零开销。"""
    import numpy as np
    from blueprints.ocr_engine import PaddleOCREngine

    engine = PaddleOCREngine()
    engine._ocr = mock.MagicMock()
    main = [[_det('品名：黑磅布三文治', 10, 10, 200, 30)]]
    out = engine.supplement_unit_column(main, np.zeros((100, 300, 3), dtype=np.uint8))
    assert out is main
    engine._ocr.ocr.assert_not_called()


def test_unit_column_supplement_rejects_noise():
    """窄条里非单字单位/低置信度噪点不得塞进 OCR 原文。"""
    import numpy as np
    from blueprints.ocr_engine import PaddleOCREngine

    engine = PaddleOCREngine()
    main = _td_2026_12_21_012_boxes()
    strip = [[
        _det('张张', 20, 20, 60, 52),
        _det('码', 20, 92, 60, 124, conf=0.5),
        _det('|', 20, 164, 60, 196),
    ]]
    engine._ocr = mock.MagicMock()
    engine._ocr.ocr.return_value = strip
    out = engine.supplement_unit_column(main, np.zeros((297, 933, 3), dtype=np.uint8))
    assert len(out[0]) == len(main[0])
