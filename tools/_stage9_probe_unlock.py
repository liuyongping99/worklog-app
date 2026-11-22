"""阶段 9 实测辅助:直接打出货/装柜的锁定与解锁 PATCH,打印真实响应。

用途:
    浏览器实测发现「点解锁按钮没发出请求」,需要把后端行为和前端行为分开看。
    这个脚本用 test_client 打同一套端点,打印状态码与响应体,
    用来确认 ① A6 守卫返回什么 ② 锁定接口返回的 `locked` 字段是什么。

用法: python tools/_stage9_probe_unlock.py
(只打 _stage9_live.db 副本)
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ['WORKLOG_DB'] = str(ROOT / '_stage9_live.db')
sys.path.insert(0, str(ROOT))


def main():
    from app import create_app
    app = create_app()
    c = app.test_client()
    with c.session_transaction() as sess:
        sess['operator_id'] = 2473

    oid = 1476
    print('=== 当前状态 ===')
    r = c.get(f'/api/v1/shipping-orders/{oid}/stock-status')
    d = r.get_json()
    print('stock-status:', r.status_code, {
        'has_posting': d.get('has_posting'),
        'can_reverse': d.get('can_reverse'),
        'counts': d.get('counts'),
        'order': d.get('order'),
    })

    print('\n=== 解锁(应被 A6 守卫拦) ===')
    r = c.patch(f'/api/v1/shipping-orders/{oid}', json={'is_locked': False})
    print(r.status_code, r.get_json())

    print('\n=== 再解锁一次(确认守卫稳定) ===')
    r = c.patch(f'/api/v1/shipping-orders/{oid}', json={'is_locked': False})
    print(r.status_code, r.get_json())

    print('\n=== 锁定(已锁定时幂等) ===')
    r = c.patch(f'/api/v1/shipping-orders/{oid}', json={'is_locked': True})
    print(r.status_code, r.get_json())

    print('\n=== 装柜侧:先扣减再解锁 ===')
    import sqlite3
    conn = sqlite3.connect(str(ROOT / '_stage9_live.db'))
    conn.row_factory = sqlite3.Row
    lo = conn.execute("SELECT id FROM loading_orders WHERE is_locked = 0 ORDER BY id LIMIT 1").fetchone()
    print('装柜未锁单:', dict(lo) if lo else None)
    if lo:
        lid = lo['id']
        r = c.patch(f'/api/v1/loading-orders/{lid}', json={'is_locked': True})
        print('  锁定:', r.status_code, r.get_json())
        r = c.post(f'/api/v1/loading-orders/{lid}/post')
        print('  扣减:', r.status_code, str(r.get_json())[:300])
        r = c.patch(f'/api/v1/loading-orders/{lid}', json={'is_locked': False})
        print('  解锁(应 403):', r.status_code, r.get_json())
    conn.close()


if __name__ == '__main__':
    main()
