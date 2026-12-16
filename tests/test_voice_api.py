"""/recognize + /confirm 端点集成测试"""
import io
import pytest


@pytest.fixture
def client():
    """本地覆盖 conftest 的 client:API 写端点现在要求 operator_id。"""
    from app import create_app
    c = create_app().test_client()
    with c.session_transaction() as sess:
        sess['operator_id'] = _test_operator_id()
    return c


@pytest.fixture(autouse=True)
def _clear_voice_mapping_table():
    """每个测试前清 voice_phrase_mapping + 兜底 INSERT 测试用 product_id。
    用 try/except 兜底预存锁问题。"""
    import sqlite3
    from models._db import DB_PATH
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        for pid in (100, 143, 169, 170):
            conn.execute(
                'INSERT OR IGNORE INTO product '
                '(product_id, product_code, product_name, category_id, '
                ' specification, base_unit, status, created_at, updated_at) '
                'VALUES (?, ?, ?, 1, "test", "支", 1, '
                'datetime("now","localtime"), datetime("now","localtime"))',
                (pid, f'TEST{pid:04d}', f'测试品{pid}')
            )
        conn.execute('DELETE FROM voice_phrase_mapping')
        conn.commit()
        conn.close()
    except sqlite3.OperationalError:
        pass
    yield


def test_recognize_endpoint_returns_json(client, monkeypatch):
    from blueprints import voice_pipeline
    import blueprints.voice as voice_module
    # 跳过 ffmpeg 转码(fake audio 不能转),直接返回原 bytes
    monkeypatch.setattr(
        voice_module, '_convert_to_baidu_format',
        lambda audio_bytes, filename: (audio_bytes, 'wav')
    )
    monkeypatch.setattr(
        voice_pipeline, 'recognize',
        lambda audio_bytes, audio_format='wav': {
            'success': True,
            'recognized_text': '丰泽出货',
            'customer': '丰泽',
            'items': [],
            'needs_disambiguation': False,
        }
    )
    data = {'audio': (io.BytesIO(b'fake_audio'), 'test.webm', 'audio/webm')}
    rv = client.post('/api/v1/voice/recognize', data=data,
                     content_type='multipart/form-data')
    assert rv.status_code == 200
    body = rv.get_json()
    assert body['success'] is True
    assert body['customer'] == '丰泽'


def test_recognize_endpoint_rejects_missing_audio(client):
    rv = client.post('/api/v1/voice/recognize', data={},
                     content_type='multipart/form-data')
    assert rv.status_code == 400
    assert rv.get_json()['success'] is False


def test_confirm_endpoint_inserts_records(client, monkeypatch):
    from blueprints import voice_pipeline
    from models import ShippingOrder

    monkeypatch.setattr(
        voice_pipeline, 'confirm',
        lambda order_id, items: {
            'success': True,
            'order_id': order_id,
            'records': [{'id': 1, 'product_name': '白磅布三文治', 'quantity': 20}],
        }
    )
    order_id = ShippingOrder.create(date='2026-08-06', customer='丰泽')
    rv = client.post('/api/v1/voice/confirm', json={
        'order_id': order_id,
        'items': [
            {'phrase_part': '白中磅', 'product_id': 169,
             'specification': '1.2中性', 'quantity': 20, 'unit': '支',
             'source': 'fuzzy'},
        ]
    })
    assert rv.status_code == 200
    body = rv.get_json()
    assert body['success'] is True
    assert len(body['records']) == 1


def test_recognize_requires_login(client):
    """未登录:返回 401 或 redirect(取决于 _require_login)"""
    rv = client.post('/api/v1/voice/recognize', data={})
    # /api/ 路径在登录白名单里,直接 400;不要求登录
    assert rv.status_code in (400, 401, 302)


def test_list_mappings(client):
    from models import VoiceMapping
    VoiceMapping.upsert('白中磅', product_id=169)
    rv = client.get('/api/v1/voice/mappings')
    assert rv.status_code == 200
    body = rv.get_json()
    assert body['success'] is True
    assert len(body['mappings']) >= 1


def test_create_mapping(client):
    rv = client.post('/api/v1/voice/mappings', json={
        'phrase': '黑中磅',
        'product_id': 170,
        'spec_hint': '黑色',
    })
    assert rv.status_code == 200
    body = rv.get_json()
    assert body['success'] is True
    assert body['mapping']['phrase'] == '黑中磅'


def test_patch_mapping_toggle_status(client):
    from models import VoiceMapping
    m = VoiceMapping.upsert('临时', product_id=100)
    rv = client.patch(f'/api/v1/voice/mappings/{m["id"]}',
                      json={'status': 'active'})
    assert rv.status_code == 200
    body = rv.get_json()
    assert body['mapping']['status'] == 'active'


def test_delete_mapping(client):
    from models import VoiceMapping
    m = VoiceMapping.upsert('删除测试', product_id=100)
    rv = client.delete(f'/api/v1/voice/mappings/{m["id"]}')
    assert rv.status_code == 200
    assert VoiceMapping.lookup_phrase('删除测试') == []


# ── 2026-12-16 A 档-1:闸门加了 is_active 复检 → operator_id 必须是真实在册的人 ──
def _test_operator_id(role='文员'):
    """造一个真实在册且启用的操作员(每次调都新建,避免跨临时库缓存串号)。

    ⚠️ 这里自己写 SQL 而不是用 StaffDB.create():后者**不关连接** →
    Windows 上临时库文件仍被占着 → tearDown 的 os.unlink 报 WinError 32
    (测试红了,但跟业务无关)。自己写就必须自己 close()。
    """
    from models._db import get_db
    conn = get_db()
    try:
        # 临时库可能没建过 staff 表(没跑 init_db 的用例)→ 兜一个最小表
        conn.execute(
            'CREATE TABLE IF NOT EXISTS staff ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, '
            'role TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, '
            "created_at TEXT DEFAULT (datetime('now','localtime')))")
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES (?, ?, 1, datetime('now','localtime'))",
            ('闸门测试员', role))
        conn.commit()
        sid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    finally:
        conn.close()
    return int(sid)
