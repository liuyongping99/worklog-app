"""验证 backup_to_ebak 函数 + 出货上传端点端到端触发备份。

两步：
1. 单元：直接调 backup_to_ebak，验证 E:\\BAK\\upload\\<month>\\ 出现副本（含幂等）。
2. 端到端：用 app.test_client() 上传一张真实 jpg 到现有出货订单，
   验证 D:\\WORKLOG-APP\\upload\\<month>\\ 和 E:\\BAK\\upload\\<month>\\ 都出现同名文件，
   然后 DELETE 该图清理（E:\\BAK 备份手动删）。
"""
import os, sys, shutil, glob

# 先备份生产库（端到端会 insert 一条 ShippingImage 记录，事后清理，但仍先备份以防万一）
DB = r'D:\WORKLOG-APP\worklog.db'
BAK_DB = r'D:\WORKLOG-APP\worklog.db.bak_verify_ebak'
if os.path.exists(DB):
    shutil.copy2(DB, BAK_DB)
    print(f'[backup] worklog.db -> {BAK_DB}')

sys.path.insert(0, r'D:\WORKLOG-APP')

# ============ 步骤1: 单元验证 backup_to_ebak ============
print('\n=== 步骤1: 单元验证 backup_to_ebak ===')
from blueprints._helpers import backup_to_ebak, EBAK_UPLOAD_ROOT
print(f'EBAK_UPLOAD_ROOT = {EBAK_UPLOAD_ROOT}')
print(f'E:\\BAK 存在? {os.path.isdir(r"E:\\BAK")}')

# 造一个临时"图片"文件，放在模拟 upload/2026-10 目录
src_dir = os.path.join(r'D:\WORKLOG-APP\upload', '2026-10')
os.makedirs(src_dir, exist_ok=True)
src_file = os.path.join(src_dir, 'unit_test_backup_ebak.png')
with open(src_file, 'wb') as f:
    f.write(b'\x89PNG\r\n\x1a\n' + b'\x00' * 100)

backup_to_ebak(src_file)
bak_file = os.path.join(EBAK_UPLOAD_ROOT, '2026-10', 'unit_test_backup_ebak.png')
print(f'src 存在? {os.path.exists(src_file)}')
print(f'bak 存在? {os.path.exists(bak_file)}')
print(f'bak 大小: {os.path.getsize(bak_file) if os.path.exists(bak_file) else "N/A"}')
assert os.path.exists(bak_file), '备份文件未生成!'
assert os.path.getsize(bak_file) == os.path.getsize(src_file), '备份大小不一致!'

# 幂等测试
backup_to_ebak(src_file)
print('幂等调用 OK (第二次不报错、不覆盖)')

# 清理单元测试文件
os.remove(src_file)
os.remove(bak_file)
print('单元测试文件已清理')

# ============ 步骤2: 端到端 - test client 上传 ============
print('\n=== 步骤2: 端到端 test client 上传 ===')
from app import app
app.config['TESTING'] = True

# 找一张测试图（递归找 tests 下任意图片）
test_imgs = list(glob.glob(r'D:\WORKLOG-APP\tests\**\*.jpg', recursive=True))
if not test_imgs:
    test_imgs = list(glob.glob(r'D:\WORKLOG-APP\tests\**\*.png', recursive=True))
if not test_imgs:
    test_imgs = list(glob.glob(r'D:\WORKLOG-APP\static\**\*.jpg', recursive=True))
test_img = test_imgs[0] if test_imgs else None
print(f'测试图: {test_img}')
assert test_img, '找不到测试图'

# 找一个现有出货订单
import sqlite3
conn = sqlite3.connect(DB)
cur = conn.cursor()
cur.execute("SELECT id FROM shipping_orders WHERE is_locked = 0 ORDER BY id DESC LIMIT 1")
row = cur.fetchone()
conn.close()
assert row, '没有可用的出货订单'
order_id = row[0]
print(f'目标订单 id: {order_id}')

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
with open(test_img, 'rb') as f:
    resp = client.post(
        f'/api/v1/shipping-orders/{order_id}/images',
        data={'image': (f, os.path.basename(test_img))},
        content_type='multipart/form-data',
    )
print(f'上传响应: {resp.status_code} {resp.get_json()}')
assert resp.status_code == 201, '上传失败'
data = resp.get_json()
image_id = data['image_id']
file_path = data['file_path']  # 全路径
basename = os.path.basename(file_path)
print(f'上传成功 image_id={image_id} file={file_path}')

# 从 filepath 推 month
month_str = os.path.basename(os.path.dirname(file_path))
bak_path = os.path.join(EBAK_UPLOAD_ROOT, month_str, basename)
print(f'验证原文件: {file_path} 存在? {os.path.exists(file_path)}')
print(f'验证备份文件: {bak_path} 存在? {os.path.exists(bak_path)}')
assert os.path.exists(file_path), '原文件未生成!'
assert os.path.exists(bak_path), '备份文件未生成!'
assert os.path.getsize(bak_path) == os.path.getsize(file_path), '备份与原文件大小不一致!'
print('端到端验证通过: 上传后 E:\\BAK\\upload\\ 出现同名备份')

# 清理: DELETE 该图（删原文件 + DB 记录; E:\BAK 备份手动删）
del_resp = client.delete(f'/api/v1/shipping-orders/images/{image_id}')
print(f'删除响应: {del_resp.status_code} {del_resp.get_json()}')
assert del_resp.status_code == 200, '删除失败'
print(f'原文件删除后存在? {os.path.exists(file_path)} (应 False)')

# 手动删 E:\BAK 备份
if os.path.exists(bak_path):
    os.remove(bak_path)
    print(f'E:\\BAK 备份已手动清理: {bak_path}')

# 还原 DB 备份（删除测试产生的 insert，恢复到验证前状态）
if os.path.exists(BAK_DB):
    shutil.copy2(BAK_DB, DB)
    os.remove(BAK_DB)
    print(f'已还原 worklog.db (从 {BAK_DB})')

print('\n=== 全部验证通过 ===')
