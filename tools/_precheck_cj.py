import os, sqlite3, shutil, datetime

db = r'D:\WORKLOG-APP\worklog.db'
bak_dir = r'D:\BAK'
os.makedirs(bak_dir, exist_ok=True)
stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
bak = os.path.join(bak_dir, f'worklog_{stamp}.db')
shutil.copy2(db, bak)
print('BACKUP', bak, os.path.getsize(bak))

con = sqlite3.connect(db)
con.row_factory = sqlite3.Row
con.execute('PRAGMA foreign_keys=ON')
print('product count', con.execute('SELECT COUNT(*) FROM product').fetchone()[0])
for row in con.execute("SELECT id, category_code, category_name FROM product_categories WHERE category_name LIKE '%称斤高弹%' OR category_name LIKE '%高弹海绵%'"):
    print('CATEGORY', tuple(row))

codes = ['05020402','05020401','05020404','05020407','05020403','05020405','05020406','05020408']
for code in codes:
    rows = con.execute('SELECT product_id, product_code, category_id, product_name, specification, model FROM product WHERE product_code=?', (code,)).fetchall()
    print(code, 'exists' if rows else 'new', [tuple(r) for r in rows])
con.close()
