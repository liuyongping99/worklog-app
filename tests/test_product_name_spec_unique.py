# -*- coding: utf-8 -*-
"""product 表「品名 + 规格」唯一约束(uk_product_name_spec,2026-11-16 新增)。

背景:
  库存系统靠「品名+规格」认货(订单明细表没有 product_code 列,用户拍板不加)。
  同一个 (品名,规格) 指向两个 SKU 时,引擎只能拒绝匹配 → 落「待人工」,库存永远对不上。
  数据库层面直接不让建,比事后发现强。

约束的精确语义(与唯一索引的键完全一致):
  · 键 = (product_name, COALESCE(specification, ''))
  · **空格原样保留** —— 'A1.5米 200g' 与 'A1.5米200g' 允许并存为两个 SKU
  · COALESCE 把 NULL 规格归成 '' → 拦得住「规格为空」的重复
    (SQLite 里 NULL 互不相同,普通 UNIQUE(name, spec) 拦不住)

被测:
  1. 索引状态与「有没有重复键」一致(⭐ 随数据自愈,见 TestIndexShape)
  2. 精确重复 → ProductConflictError(400)
  3. 规格为空的重复 → ProductConflictError(400)
  4. 空格变体 → **允许**并存(不报错)
  5. 编号重复 → ProductConflictError(400)
  6. API 层:重复时返回 400 + 中文提示,不是 500 + sqlite 原文
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db   # noqa: E402


class _TempDb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '文员')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid
        self.cat_id = self._mk_category()

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def _mk_category(self):
        from models import get_db
        conn = get_db()
        conn.execute("INSERT OR IGNORE INTO product_categories "
                     "(category_code, category_name, parent_id, level, sort_order, status) "
                     "VALUES ('T001', '测试类', NULL, 1, 1, 1)")
        conn.commit()
        cid = conn.execute("SELECT id FROM product_categories WHERE category_code='T001'").fetchone()[0]
        conn.close()
        return cid

    def _make(self, code, name, spec=''):
        from models import Product
        return Product.create(product_code=code, product_name=name, category_id=self.cat_id,
                              specification=spec, base_unit='码')


class TestIndexShape(unittest.TestCase):
    """⭐ **索引状态 = f(库里有没有重复键) —— 随数据自愈**(2026-11-21 定,2026-11-23 刷新)。

    旧口径(阶段 1 立):生产库**必须**有 `uk_product_name_spec` 唯一索引。
    2026-11-21 20:06 用户拍板「全库允许重复 (品名,规格)」—— 建档时图上有两行同名同规格
    (海绵 / 10mm中密),按图原样硬导入 → 库里**已经有重复键**。
    此时**不能**建唯一索引:建了会 `IntegrityError` → **init_db 失败**
      ① 生产服务重启即崩(Flask 启动就炸)
      ② 整个 pytest 套件全挂(测试库是生产库的副本 → 同样炸)
    → 改成:**先探有没有重复键 —— 没有才建(新鲜库仍带这道护栏);有就跳过 + 留日志,
      绝不抛异常。**

    ⭐ **2026-11-23 15:47 用户修掉了那组重复 → 重复清零 → 15:50 之后那次服务重载里
    索引已自动建回生产库**(sqlite_master 实测存在)。
    → 现行口径不是「一次性政策」,而是**规则**:`init_db()` 每次启动都按**当前数据**
    重新裁决一遍。下面的第①条断言守的就是这个「状态一致」。

    ⚠️ **应用层的老口径不变**:`Product.create` 遇重复仍抛 `ProductConflictError`。
    ⚠️ **引擎侧兜底不变**:重复键一律作废 → 落「待人工」,绝不静默挑一个。
    """

    _PROD_DB = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'worklog.db')

    def _index_sql(self, db_path):
        import sqlite3
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' "
                "AND name='uk_product_name_spec'").fetchone()
        finally:
            conn.close()

    def _dup_group_count(self, db_path):
        import sqlite3
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute(
                "SELECT COUNT(*) FROM ("
                "  SELECT product_name, COALESCE(specification, '') AS sk"
                "  FROM product GROUP BY product_name, sk HAVING COUNT(*) > 1)"
            ).fetchone()[0]
        finally:
            conn.close()

    def _drop_tmp(self, path):
        for ext in ('', '-wal', '-shm'):
            p = path + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def test_prod_db_index_state_matches_dup_count(self):
        """索引状态必须与「有没有重复键」一致:
        有重复 → **不能**建(建了 init_db 会崩);没重复 → **必须**建(护栏不能丢)。"""
        dups = self._dup_group_count(self._PROD_DB)
        row = self._index_sql(self._PROD_DB)
        if dups:
            self.assertIsNone(
                row, '库里有 %d 组重复(品名,规格),却还建着唯一索引 → init_db 会崩' % dups)
        else:
            self.assertIsNotNone(row, '库里没有重复,却没建唯一索引 → 护栏丢了')
            self.assertIn('COALESCE', row[0].upper())

    def test_fresh_db_still_has_index(self):
        """新鲜库(没有重复)仍要建唯一索引 —— 这道护栏没丢。"""
        tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        tmp.close()
        orig = _db.DB_PATH
        try:
            _db.DB_PATH = tmp.name
            from models import init_db
            init_db()
            row = self._index_sql(tmp.name)
            self.assertIsNotNone(row, '新鲜库没有建 uk_product_name_spec')
            self.assertIn('COALESCE', row[0].upper())
        finally:
            _db.DB_PATH = orig
            self._drop_tmp(tmp.name)

    def test_init_db_with_duplicate_does_not_crash(self):
        """⭐ 阶段 9 的核心修复:库里已有重复键时,再跑 `init_db()` **不许抛异常**。

        旧实现裸建唯一索引 → IntegrityError → init_db 失败
        → Flask 起不来 + 整个 pytest 套件全挂。这条是那条崩溃的**回归防线**。
        """
        tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        tmp.close()
        orig = _db.DB_PATH
        try:
            _db.DB_PATH = tmp.name
            from models import init_db
            init_db()
            import sqlite3
            conn = sqlite3.connect(tmp.name)
            # 模拟「库里有重复键」的形态:先删掉索引,再按图原样硬导入两行同名同规格。
            # (2026-11-23 起这条模拟的是「护栏暂时不在位」的瞬间 —— 用户修完重复后,
            #  下一次启动 init_db() 会自动把索引补建回来。)
            conn.execute("DROP INDEX IF EXISTS uk_product_name_spec")
            conn.execute("INSERT INTO product_categories (category_code, category_name,"
                         " parent_id, level, sort_order, status)"
                         " VALUES ('T900','重复测试类', NULL, 1, 1, 1)")
            cid = conn.execute("SELECT id FROM product_categories WHERE category_code='T900'").fetchone()[0]
            conn.execute("INSERT INTO product (product_code, product_name, category_id,"
                         " specification, base_unit) VALUES ('DUP1','重复品',?,'0.9','码')", (cid,))
            conn.execute("INSERT INTO product (product_code, product_name, category_id,"
                         " specification, base_unit) VALUES ('DUP2','重复品',?,'0.9','码')", (cid,))
            conn.commit()
            conn.close()
            # 再跑一次 init_db —— 旧实现在这一行 IntegrityError 崩掉
            init_db()
            row = self._index_sql(tmp.name)
            self.assertIsNone(row, '有重复键时不该建唯一索引')
        finally:
            _db.DB_PATH = orig
            self._drop_tmp(tmp.name)


class TestUniqueness(_TempDb):
    def test_exact_duplicate_raises(self):
        from models.products import ProductConflictError
        self._make('C001', '测试胶', '0.4黑')
        with self.assertRaises(ProductConflictError) as cm:
            self._make('C002', '测试胶', '0.4黑')
        self.assertIn('已存在', cm.exception.message)

    def test_duplicate_with_empty_spec_raises(self):
        """规格为空也要拦 —— 普通 UNIQUE 拦不住的那类。"""
        from models.products import ProductConflictError
        self._make('C011', '测试蜡光纸', '')
        with self.assertRaises(ProductConflictError):
            self._make('C012', '测试蜡光纸', '')

    def test_space_variant_is_allowed(self):
        """空格原样保留 → 'A1.5米 200g' 与 'A1.5米200g' 允许并存。"""
        pid1 = self._make('C021', '测试无纺布', 'A1.5米 200g')
        pid2 = self._make('C022', '测试无纺布', 'A1.5米200g')
        self.assertNotEqual(pid1, pid2)

    def test_duplicate_product_code_raises(self):
        from models.products import ProductConflictError
        self._make('C031', '测试A', 'x')
        with self.assertRaises(ProductConflictError) as cm:
            self._make('C031', '测试B', 'y')
        self.assertIn('编号', cm.exception.message)

    def test_update_to_conflict_raises(self):
        from models.products import ProductConflictError
        from models import Product
        self._make('C041', '测试同品', '0.6')
        pid2 = self._make('C042', '测试异品', '0.8')
        with self.assertRaises(ProductConflictError):
            Product.update(pid2, {'product_name': '测试同品', 'specification': '0.6'})

    def test_update_self_no_conflict(self):
        """改自己的其它字段不算冲突(要排除自己)。"""
        from models import Product
        pid = self._make('C051', '测试自改', '0.9')
        Product.update(pid, {'specification': '0.9', 'model': '新型号'})
        from models import get_db
        conn = get_db()
        m = conn.execute('SELECT model FROM product WHERE product_id=?', (pid,)).fetchone()[0]
        conn.close()
        self.assertEqual(m, '新型号')


class TestApiError(unittest.TestCase):
    """API 层必须返回 400 + 中文提示,而不是 500 + sqlite 原文。"""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '文员')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid
        from models import get_db
        conn = get_db()
        conn.execute("INSERT OR IGNORE INTO product_categories "
                     "(category_code, category_name, parent_id, level, sort_order, status) "
                     "VALUES ('T002', '测试类2', NULL, 1, 1, 1)")
        conn.commit()
        self.cat_id = conn.execute(
            "SELECT id FROM product_categories WHERE category_code='T002'").fetchone()[0]
        conn.close()

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def _post(self, code, name, spec):
        return self.client.post('/api/v1/products', json={
            'product_code': code, 'product_name': name, 'category_id': self.cat_id,
            'specification': spec, 'base_unit': '码',
        })

    def test_create_duplicate_returns_400_with_message(self):
        r1 = self._post('D001', '接口测试品', '0.4')
        self.assertEqual(r1.status_code, 201, r1.get_data(as_text=True))
        r2 = self._post('D002', '接口测试品', '0.4')
        self.assertEqual(r2.status_code, 400, r2.get_data(as_text=True))
        body = r2.get_json()
        self.assertFalse(body['success'])
        self.assertIn('已存在', body['error'])
        self.assertNotIn('UNIQUE constraint', body['error'])

    def test_create_space_variant_ok(self):
        r1 = self._post('D011', '接口空格品', 'A1.5米 200g')
        self.assertEqual(r1.status_code, 201, r1.get_data(as_text=True))
        r2 = self._post('D012', '接口空格品', 'A1.5米200g')
        self.assertEqual(r2.status_code, 201, r2.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
