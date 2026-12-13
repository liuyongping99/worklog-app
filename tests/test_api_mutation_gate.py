"""全局 API 写操作身份闸门(app.py::_require_operator_for_api_mutations)的边界测试。

用临时探针路由而非真实业务端点:避免依赖具体业务数据,也避免把端点自身
的 401 检查误当成钩子的功劳。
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


def test_v1_get_without_operator_passes(gated_client):
    """只读 GET 不受影响。"""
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
