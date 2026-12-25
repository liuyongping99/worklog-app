"""三页端到端验证：上传图片后 E:\\BAK\\upload\\<月>\\ 出现备份 + shipping 文件名无双点。

每页测端点1 单图上传(file 分支)：
- shipping: POST /api/v1/shipping-orders/<id>/images  (修复双点 bug 后文件名应无 ..)
- loading:  POST /api/v1/loading-orders/<id>/images
- inbound:  POST /api/v1/inbound-orders/<id>/images

每页验证: 原文件 + E:\\BAK 备份同名同大小; 然后 DELETE 清理; 最后还原 DB。
"""
import os, sys, shutil, glob, sqlite3

DB = r'D:\WORKLOG-APP\worklog.db'
BAK_DB = r'D:\WORKLOG-APP\worklog.db.bak_verify_three'
shutil.copy2(DB, BAK_DB)
print(f'[backup] worklog.db -> {BAK_DB}')

sys.path.insert(0, r'D:\WORKLOG-APP')
from blueprints._helpers import EBAK_UPLOAD_ROOT, BASE_DIR
print(f'BASE_DIR={BASE_DIR}  EBAK_ROOT={EBAK_UPLOAD_ROOT}')

# 找一张测试图
test_img = (glob.glob(r'D:\WORKLOG-APP\tests\**\*.jpg', recursive=True) or
            glob.glob(r'D:\WORKLOG-APP\tests\**\*.png', recursive=True))[0]
print(f'测试图: {test_img}')

# 找三页各一个未锁订单
conn = sqlite3.connect(DB); cur = conn.cursor()
def first_unlocked(table):
    cur.execute(f"SELECT id FROM {table} WHERE is_locked = 0 ORDER BY id DESC LIMIT 1")
    r = cur.fetchone(); return r[0] if r else None
sid = first_unlocked('shipping_orders')
lid = first_unlocked('loading_orders')
iid = first_unlocked('inbound_orders')
conn.close()
print(f'订单: shipping={sid} loading={lid} inbound={iid}')
assert sid and lid and iid, '缺少可用订单'

from app import app
app.config['TESTING'] = True
client = app.test_client()

# API 写端点要求登录态（app.py::_require_operator_for_api_mutations）。
# 用 test_client 走 session_transaction 注入 operator_id，无需密码。
# ⚠️ 必须挑**真实存在且有改单权限**的 staff（models/_permissions.py:
#    Action.EDIT_ORDER → 角色限「文员/调度/仓管」）。写死 id=1 会因库里
#    没有这个人而查不到 operator → can() 恒 False → 403。
_op = sqlite3.connect(DB).execute(
    "SELECT id FROM staff WHERE is_active=1 "
    "AND role IN ('文员','调度','仓管') ORDER BY id LIMIT 1").fetchone()
if not _op:
    raise SystemExit('没有 is_active=1 且可改单的 staff（需 文员/调度/仓管）')
with client.session_transaction() as sess:
    sess['operator_id'] = _op[0]
# relative_path -> 绝对 filepath
def to_abs(rel):
    return os.path.join(BASE_DIR, 'upload', rel.replace('/', os.sep))

results = []
def test_page(name, endpoint, order_id, delete_prefix):
    print(f'\n=== {name}: 上传到订单 {order_id} ===')
    with open(test_img, 'rb') as f:
        resp = client.post(endpoint, data={'image': (f, os.path.basename(test_img))},
                           content_type='multipart/form-data')
    data = resp.get_json()
    print(f'  响应: {resp.status_code} image_id={data.get("image_id")} image={data.get("image")}')
    assert resp.status_code == 201, f'{name} 上传失败'
    rel = data['image']  # relative_path "2026-10/xxx.jpg"
    image_id = data['image_id']
    filepath = to_abs(rel)
    basename = os.path.basename(filepath)
    bak_path = os.path.join(EBAK_UPLOAD_ROOT, os.path.dirname(rel).replace('/', os.sep), basename)

    print(f'  原文件: {filepath} 存在? {os.path.exists(filepath)}')
    print(f'  备份文件: {bak_path} 存在? {os.path.exists(bak_path)}')
    assert os.path.exists(filepath), f'{name} 原文件未生成'
    assert os.path.exists(bak_path), f'{name} 备份未生成'
    assert os.path.getsize(bak_path) == os.path.getsize(filepath), f'{name} 备份大小不一致'

    # 双点检查
    has_dots = '..' in basename
    print(f'  文件名: {basename}  含双点? {has_dots}')
    results.append((name, basename, has_dots, True))

    # 清理: DELETE
    dresp = client.delete(f'{delete_prefix}{image_id}')
    print(f'  删除: {dresp.status_code} {dresp.get_json()}')
    # 手动删 E:\BAK 备份
    if os.path.exists(bak_path):
        os.remove(bak_path)
    print(f'  清理完成')

test_page('出货 shipping', f'/api/v1/shipping-orders/{sid}/images', sid, '/api/v1/shipping-orders/images/')
test_page('装柜 loading', f'/api/v1/loading-orders/{lid}/images', lid, '/api/v1/loading-orders/images/')
test_page('入库 inbound', f'/api/v1/inbound-orders/{iid}/images', iid, '/api/v1/inbound-orders/images/')

# 还原 DB
shutil.copy2(BAK_DB, DB)
os.remove(BAK_DB)
print(f'\n已还原 worklog.db')

print('\n=== 汇总 ===')
print(f'{"页面":<10}{"文件名":<45}{"双点":<6}{"备份":<6}')
for name, bn, dots, bak in results:
    print(f'{name:<10}{bn:<45}{"是" if dots else "否":<6}{"OK" if bak else "无":<6}')

# 双点断言：三页都不应有双点
bad = [r for r in results if r[2]]
if bad:
    print(f'\n⚠️ 双点文件名仍存在: {bad}')
    sys.exit(1)
print('\n三页备份机制 + 双点 bug 修复 全部验证通过')
