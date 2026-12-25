"""回力胶/弹力胶单位 y 预警测试（2026-12-24）。

口径：
  1. 三页 AI 识别共用 _helpers.check_rubber_unit_y_warning / attach_rubber_unit_y_warning。
  2. 品名含 回力胶 / 弹力胶 / 65度 / 白卷，且单位归一化为 y/码/yard 类 → 预警。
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
    assert 'unit_warning' not in result  # 判定函数只读,不改写识别结果


@pytest.mark.parametrize('item', [
    _item(pn='65度A级白色', unit='支'),
    _item(pn='日本纸777/700', unit='y'),
    _item(pn='白磅布三文治', unit='码'),
    _item(pn='65度A级白色', unit=''),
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
