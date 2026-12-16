"""全局 API 身份闸门(app.py::_require_operator_for_api_mutations)的边界测试。

用临时探针路由而非真实业务端点:避免依赖具体业务数据,也避免把端点自身
的 401 检查误当成钩子的功劳。

⚠️ **2026-12-14 契约变更**:闸门作用域从「只管 POST/PATCH/PUT/DELETE」扩到
「/api/v1/ 下**所有方法**(含 GET)」。原因是 GET 之前完全放行,局域网内任何人
无需登录就能拖走 export.csv(9.3 MB 全量 OCR 原文 + AI 原始返回 + 核查人)、
products(成本价)、ocr-detail(完整提示词)。
现在 GET 未登录一律 401,只有 app.py 白名单里显式登记的移动端端点例外
(见 tests/test_api_read_auth_gate.py)。
"""
import pytest
from flask import jsonify

from app import create_app


@pytest.fixture
def gated_client():
    """带探针路由的 test_client —— 每个测试独立 app,session 互不污染。"""
    app = create_app()

    @app.route('/api/v1/__gate_probe', methods=['GET', 'POST', 'PATCH', 'PUT', 'DELETE'])
    def _gate_probe_v1():
        return jsonify({'ok': True})

    @app.route('/api/v2/__gate_probe', methods=['POST'])
    def _gate_probe_v2():
        return jsonify({'ok': True})

    return app.test_client()


@pytest.mark.parametrize('method', ['POST', 'PATCH', 'PUT', 'DELETE'])
def test_v1_mutation_without_operator_returns_401(gated_client, method):
    """四种变更方法未登录都必须被拦下,返回统一 JSON 401。"""
    r = gated_client.open('/api/v1/__gate_probe', method=method)
    assert r.status_code == 401, method
    body = r.get_json()
    assert body['success'] is False
    assert '未登录' in body['error']


def test_v1_get_without_operator_returns_401(gated_client):
    """**GET 也要身份**(2026-12-14 起)—— 只读不等于公开。

    整改前 GET 完全放行,实测未登录可直接下载 9.3 MB 审计导出。
    """
    r = gated_client.get('/api/v1/__gate_probe')
    assert r.status_code == 401
    body = r.get_json()
    assert body['success'] is False
    assert '未登录' in body['error']


def test_v1_head_without_operator_returns_401(gated_client):
    """HEAD 与 GET 同口径。"""
    assert gated_client.open('/api/v1/__gate_probe', method='HEAD').status_code == 401


def test_v1_get_with_operator_passes(gated_client):
    """session 里有 operator_id 时 GET 正常放行。"""
    with gated_client.session_transaction() as sess:
        sess['operator_id'] = 1
    assert gated_client.get('/api/v1/__gate_probe').status_code == 200


@pytest.mark.parametrize('method', ['POST', 'PATCH', 'PUT', 'DELETE'])
def test_v1_mutation_with_operator_passes(gated_client, method):
    """session 里有 operator_id 即放行。"""
    with gated_client.session_transaction() as sess:
        sess['operator_id'] = 1
    assert gated_client.open('/api/v1/__gate_probe', method=method).status_code == 200


def test_non_v1_api_mutation_not_blocked(gated_client):
    """作用域只到 /api/v1/,其他前缀的写操作不归本钩子管。"""
    assert gated_client.post('/api/v2/__gate_probe').status_code == 200


def test_options_preflight_not_blocked(gated_client):
    """CORS 预检不属于变更方法,应放行。"""
    assert gated_client.open('/api/v1/__gate_probe', method='OPTIONS').status_code == 200
