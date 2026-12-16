# -*- coding: utf-8 -*-
"""第 3 批「同构收敛」时挖出的 5 个历史缺陷 —— 修完后的回归测试。

起因:第 3 批把出货/入库/装柜三单收敛成共享实现时,把三份并排一读,
发现三单在同一件事上**行为不一致**,而且不一致的那一方几乎都是错的一方:

  ① 装柜「明细下移」把 move_down 调了**两次** → 一次下移两格;
     从倒数第二格下移时第二次调用失败 → 返回 400「无法移动」,
     但记录其实已经被移到了最后一位。
  ② 装柜删明细**不**连带清行级图(出货/入库都清)→ 行级图变孤儿:
     页面不再显示它们,订单又因「仍有图片」删不掉。
  ③ 装柜明细排序**不写审计日志**(出货/入库都写 move_record)→ 挪了谁没留痕。
  ④ 入库人工核查用「弱版」_as_bool(只做 bool(val))→ 字符串 'false'/'0'
     被当成 True —— 取消核查反而变成确认核查。
  ⑤ 入库删「摆放图带计数点」的明细 → 外键冲突 → **500,明细根本删不掉**
     (inbound_placement_marks.image_id REFERENCES inbound_images(id),
      而 app 连接开了 PRAGMA foreign_keys=ON;出货早就清了 placement_marks)

本文件把 5 条都钉成回归用例 —— 修完就别再退回去。
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402


class _Base(unittest.TestCase):
    """临时库 + 登录态的测试基座。"""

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

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def sql(self, query, params=()):
        conn = sqlite3.connect(_db.DB_PATH)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def audit_actions(self, entity_id=None):
        if entity_id is None:
            rows = self.sql('SELECT action FROM audit_log')
        else:
            rows = self.sql('SELECT action FROM audit_log WHERE entity_id = ?',
                            (entity_id,))
        return [r[0] for r in rows]


# ══════════════════════════════════════════════════════════════
# ①②③ 装柜：明细排序 / 删明细
# ══════════════════════════════════════════════════════════════

class LoadingRecordOpsTests(_Base):

    def _make_order_with_records(self, n=4):
        from models import LoadingOrder, LoadingOrderRecord
        oid = LoadingOrder.create('2026-12-16', 'ACME')
        rids = [LoadingOrderRecord.create(
            date='2026-12-16', customer='ACME', product_name='P%d' % i,
            specification='黑色', quantity='10', unit='y', remark='', order_pk=oid)
            for i in range(1, n + 1)]
        return oid, rids

    def _sort_of(self, rid):
        """某条明细当前的 sort_order。"""
        return self.sql('SELECT sort_order FROM loading_order_records WHERE id = ?',
                        (rid,))[0][0]

    def test_move_down_moves_exactly_one_position(self):
        """① 装柜「下移」一次只能下移一格(原来调了两次 move_down)。"""
        _, rids = self._make_order_with_records(4)
        self.assertEqual([self._sort_of(r) for r in rids], [1, 2, 3, 4])

        r = self.client.patch('/api/v1/loading-orders/records/%d/move' % rids[0],
                              json={'direction': 'down'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), {'success': True})

        after = [self._sort_of(r) for r in rids]
        # 第 1 条应与第 2 条交换位置 → [2,1,3,4];原来会变成 [3,1,2,4](下移两格)
        self.assertEqual(after, [2, 1, 3, 4],
                         '装柜下移只应下移一格,实际 sort_order=%s' % after)

    def test_move_down_from_second_last_succeeds(self):
        """① 从倒数第二格下移:原来返回 400「无法移动」但记录已被移到末位。"""
        _, rids = self._make_order_with_records(3)
        r = self.client.patch('/api/v1/loading-orders/records/%d/move' % rids[1],
                              json={'direction': 'down'})
        self.assertEqual(r.status_code, 200,
                         '从倒数第二格下移到末位应当成功,不该报「无法移动」')
        self.assertEqual(r.get_json(), {'success': True})
        after = [self._sort_of(x) for x in rids]
        self.assertEqual(after, [1, 3, 2])

    def test_move_writes_audit_log(self):
        """③ 装柜明细排序必须写审计日志(出货/入库都写)。"""
        _, rids = self._make_order_with_records(3)
        self.client.patch('/api/v1/loading-orders/records/%d/move' % rids[0],
                          json={'direction': 'down'})
        self.assertIn('move_record', self.audit_actions(),
                      '装柜明细排序必须留痕 move_record(出货/入库都有)')

    def test_delete_record_removes_row_images(self):
        """② 装柜删明细必须连带清掉该明细的行级图(否则变孤儿图)。"""
        from models import LoadingOrderImage
        oid, rids = self._make_order_with_records(2)
        iid = LoadingOrderImage.create(oid, 'upload/2026-12/_d.jpg', 'd.jpg',
                                       source='upload', record_pk=rids[0])
        self.assertEqual(len(LoadingOrderImage.get_by_record(rids[0])), 1)

        r = self.client.delete('/api/v1/loading-orders/records/%d' % rids[0])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(LoadingOrderImage.get_by_record(rids[0])), 0,
                         '删明细后该明细的行级图必须被清掉(否则变孤儿图)')

    def test_delete_record_removes_placement_marks(self):
        """② 装柜删明细时,摆放图的计数点也必须一起清(否则外键冲突 500)。"""
        from models import LoadingOrderImage
        oid, rids = self._make_order_with_records(2)
        pid = LoadingOrderImage.create(oid, 'upload/2026-12/_p.jpg', 'p.jpg',
                                       source='placement', record_pk=rids[0])
        self.client.post('/api/v1/loading-orders/placement-images/%d/marks' % pid,
                         json={'x_ratio': 0.2, 'y_ratio': 0.3})
        self.assertEqual(self.sql(
            'SELECT COUNT(*) FROM loading_placement_marks WHERE image_id = ?',
            (pid,))[0][0], 1)

        r = self.client.delete('/api/v1/loading-orders/records/%d' % rids[0])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.sql(
            'SELECT COUNT(*) FROM loading_placement_marks WHERE image_id = ?',
            (pid,))[0][0], 0, '计数点必须一起清掉')


# ══════════════════════════════════════════════════════════════
# ④ 入库人工核查:字符串 'false'
# ══════════════════════════════════════════════════════════════

class ManualVerifyFalseStringTests(_Base):

    def _image(self, kind):
        if kind == 'inbound':
            from models import InboundOrder, InboundRecord, InboundImage
            oid = InboundOrder.create('2026-12-16', '供应商X')
            rid = InboundRecord.create(oid, '硬加面', '黑色', '10', 'y', '5支')
            iid = InboundImage.create(oid, 'upload/2026-12/_i.jpg', 'i.jpg',
                                      source='upload', record_pk=rid)
            return '/api/v1/inbound-orders', iid
        from models import ShippingOrder, ShippingRecord, ShippingImage
        oid = ShippingOrder.create('2026-12-16', 'ACME')
        rid = ShippingRecord.create('2026-12-16', 'ACME', '硬加面', '黑色', '10',
                                     'y', '5支', oid)
        iid = ShippingImage.create(oid, 'upload/2026-12/_s.jpg', 's.jpg',
                                   source='upload', record_pk=rid)
        return '/api/v1/shipping-orders', iid

    def test_inbound_manual_verify_string_false_is_false(self):
        """④ 入库:送字符串 'false'(想取消核查)不能被判成「确认核查」。"""
        pre, iid = self._image('inbound')
        r = self.client.post('%s/images/%d/manual-verify' % (pre, iid),
                             json={'verified': 'false'})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertFalse(body.get('human_verified'),
                         "字符串 'false' 必须判为 False(取消核查),实际=%r"
                         % body.get('human_verified'))

    def test_shipping_manual_verify_string_false_is_false(self):
        """④ 出货(对照组):同样判 False —— 防止有人把强版改回去。"""
        pre, iid = self._image('shipping')
        r = self.client.post('%s/images/%d/manual-verify' % (pre, iid),
                             json={'verified': 'false'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json().get('human_verified'))

    def test_real_boolean_still_works(self):
        """④ 回归保护:真布尔 True/False 的行为不变。"""
        pre, iid = self._image('inbound')
        r = self.client.post('%s/images/%d/manual-verify' % (pre, iid),
                             json={'verified': True})
        self.assertTrue(r.get_json().get('human_verified'))
        r = self.client.post('%s/images/%d/manual-verify' % (pre, iid),
                             json={'verified': False})
        self.assertFalse(r.get_json().get('human_verified'))


# ══════════════════════════════════════════════════════════════
# ⑤ 入库删「摆放图带计数点」的明细 → 500
# ══════════════════════════════════════════════════════════════

class DeleteRecordWithPlacementMarksTests(_Base):

    def test_inbound_delete_record_with_marks_succeeds(self):
        """⑤ 入库:摆放图带计数点时删明细必须成功(原来外键冲突 500)。"""
        from models import InboundOrder, InboundRecord, InboundImage
        oid = InboundOrder.create('2026-12-16', '供应商X')
        rid = InboundRecord.create(oid, '硬加面', '黑色', '10', 'y', '5支')
        iid = InboundImage.create(oid, 'upload/2026-12/_p.jpg', 'p.jpg',
                                  source='placement', record_pk=rid)
        self.client.post('/api/v1/inbound-orders/placement-images/%d/marks' % iid,
                         json={'x_ratio': 0.2, 'y_ratio': 0.3})
        self.assertEqual(self.sql(
            'SELECT COUNT(*) FROM inbound_placement_marks WHERE image_id = ?',
            (iid,))[0][0], 1)

        r = self.client.delete('/api/v1/inbound-orders/records/%d' % rid)
        self.assertEqual(r.status_code, 200,
                         '删带计数点的明细不能 500(外键冲突)')
        self.assertEqual(self.sql('SELECT COUNT(*) FROM inbound_records WHERE id = ?',
                                   (rid,))[0][0], 0)
        self.assertEqual(self.sql(
            'SELECT COUNT(*) FROM inbound_placement_marks WHERE image_id = ?',
            (iid,))[0][0], 0, '计数点必须随图片一起清掉')

    def test_shipping_delete_record_with_marks_still_works(self):
        """⑤ 出货(对照组):出货早就清了 placement_marks,行为保持不变。"""
        from models import ShippingOrder, ShippingRecord, ShippingImage
        oid = ShippingOrder.create('2026-12-16', 'ACME')
        rid = ShippingRecord.create('2026-12-16', 'ACME', '硬加面', '黑色', '10',
                                     'y', '5支', oid)
        iid = ShippingImage.create(oid, 'upload/2026-12/_p.jpg', 'p.jpg',
                                   source='placement', record_pk=rid)
        self.client.post('/api/v1/shipping-orders/placement-images/%d/marks' % iid,
                         json={'x_ratio': 0.2, 'y_ratio': 0.3})
        r = self.client.delete('/api/v1/shipping-orders/records/%d' % rid)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.sql(
            'SELECT COUNT(*) FROM placement_marks WHERE image_id = ?',
            (iid,))[0][0], 0)


if __name__ == '__main__':
    unittest.main()
