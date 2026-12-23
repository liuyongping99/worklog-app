"""出货单仓库方向预警测试（2026-12-22）。

口径：
  1. 同仓流转（芙蓉→芙蓉 / 田心→田心）仍是硬拦截，行为不变。
  2. 田心仓 → 芙蓉仓 是反向流转：只预警，不阻断，明细照常返回。
  3. 正常方向 芙蓉仓 → 田心仓 不产生任何提示。
  4. 前端在 OCR 两栏对照确认后弹框，且点“知道了”后仍可继续添加。
"""
import io
import os
from unittest import mock

import pytest

from blueprints._helpers import check_reversed_warehouse, check_same_warehouse
from tests import fake_png_bytes
from tests.test_api_mutation_gate import _test_operator_id

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── 纯函数 ────────────────────────────────────────────────────────

def test_reverse_detected_from_llm_fields():
    r = check_reversed_warehouse({
        'from_warehouse': '田心仓',
        'to_warehouse': '芙蓉仓',
    }, '出货订单')
    assert r is not None
    err, hint, fw, tw = r
    assert fw == '田心仓' and tw == '芙蓉仓'
    assert '方向不对' in err
    assert '芙蓉仓 → 田心仓' in hint


def test_reverse_detected_from_ocr_text_with_punctuation():
    # OCR 正则不收词内空格（会截断成单字），这里只验尾部标点归一化。
    r = check_reversed_warehouse({
        'ocr_text': '发货仓库：田心仓。\n收货仓库：芙蓉仓，'
    })
    assert r is not None
    assert r[2] == '田心仓' and r[3] == '芙蓉仓'


def test_reverse_detected_from_llm_fields_with_spaces():
    # LLM 直接吐字段时走 normalize_warehouse，词内空格/全角空格会吃掉。
    assert check_reversed_warehouse({
        'from_warehouse': '田 心 仓',
        'to_warehouse': '芙　蓉　仓',
    }) is not None


@pytest.mark.parametrize('result', [
    {'from_warehouse': '芙蓉仓', 'to_warehouse': '田心仓'},  # 正常方向
    {'from_warehouse': '芙蓉仓', 'to_warehouse': '芙蓉仓'},  # 同仓
    {'from_warehouse': '田心仓'},                              # 缺一侧
    {'to_warehouse': '芙蓉仓'},
    {'items': []},
])
def test_reverse_not_detected_for_other_cases(result):
    assert check_reversed_warehouse(result) is None


def test_same_warehouse_hard_block_still_works():
    assert check_same_warehouse({'from_warehouse': '田心仓',
                                 'to_warehouse': '田心仓'}) is not None
    assert check_same_warehouse({'from_warehouse': '芙蓉仓',
                                 'to_warehouse': '田心仓'}) is None


# ── 端点 ──────────────────────────────────────────────────────────

def _post_recognition(client, recognized):
    engine = mock.Mock()
    engine.recognize.return_value = recognized
    with client.session_transaction() as sess:
        sess['operator_id'] = _test_operator_id()
    with mock.patch('blueprints.ocr_engine.get_ocr_engine', return_value=engine):
        return client.post(
            '/api/v1/shipping-orders/ai-recognize',
            data={
                'image': (io.BytesIO(fake_png_bytes()), 'warehouse.png'),
                'engine': 'moonshot',
            },
            content_type='multipart/form-data',
        )


def _recognized(from_wh, to_wh):
    return {
        'success': True,
        'items': [{'product_name': '测试品', 'specification': '1.0',
                   'quantity': '10', 'unit': '支', 'remark': ''}],
        'doc_number': 'TD-TEST',
        'customer_name': '测试客户',
        'ocr_text': f'发货仓库：{from_wh}\n收货仓库：{to_wh}',
        'from_warehouse': from_wh,
        'to_warehouse': to_wh,
    }


def test_endpoint_reverse_returns_warning_but_keeps_items(client):
    r = _post_recognition(client, _recognized('田心仓', '芙蓉仓'))
    assert r.status_code == 200
    body = r.get_json()
    assert body['success'] is True
    assert len(body['items']) == 1
    warning = body['warehouse_warning']
    assert warning['from_warehouse'] == '田心仓'
    assert warning['to_warehouse'] == '芙蓉仓'
    assert '芙蓉仓 → 田心仓' in warning['hint']


def test_endpoint_forward_has_no_warning(client):
    r = _post_recognition(client, _recognized('芙蓉仓', '田心仓'))
    assert r.status_code == 200
    body = r.get_json()
    assert body['success'] is True
    assert 'warehouse_warning' not in body


def test_endpoint_same_warehouse_still_blocked(client):
    r = _post_recognition(client, _recognized('田心仓', '田心仓'))
    assert r.status_code == 400
    body = r.get_json()
    assert body['success'] is False
    assert body['same_warehouse'] is True


# ── 前端接线（静态护栏）──────────────────────────────────────────

def test_template_renders_warning_after_ocr_verify():
    path = os.path.join(ROOT, 'templates', '_smart_add_modal.html')
    with open(path, encoding='utf-8') as f:
        html = f.read()
    assert '_smartWarehouseWarning = data.warehouse_warning' in html
    assert 'function showWarehouseWarningIfAny()' in html
    assert '仓库方向不对' in html
    assert 'hideCancel: true, danger: true' in html
    # 必须在 OCR 对照确认之后弹，不能压在对照弹框上面
    assert 'showWarehouseWarningIfAny();\n}\nwindow.closeOcrVerify' in html
    # 每次识别前清干净，避免上一单的预警残留到下一单
    assert '_smartWarehouseWarning = null;' in html
