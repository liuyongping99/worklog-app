"""订单：出货 / 入库 / 装柜（单据、明细、图片、审计与统一搜索）"""
import re
from datetime import datetime
from ._db import get_db
from ._files import _safe_remove_file
from ._paths import to_relative_path
from .order_placements import (
    PlacementImage, LoadingPlacementImage, InboundPlacementImage,
)


# ── 删明细时连带清 OCR/AI 事件(2026-12-16 第 0 批)────────────────────────
def _delete_ocr_events(cursor, record_id, order_id, record_source: str):
    """删一条明细时,把它在 ocr_match_event 里的事件一并清掉。

    背景:`ocr_match_event` 是**三单共用**表,旧 DDL 上的
    `record_id REFERENCES shipping_records(id) ON DELETE CASCADE` 是**错外键**
    (只指向出货一张表)→ ① 入库/装柜的事件被 FK 静默拒收;
    ② 删明细时按 record_id 误删**别的单**同 id 记录的事件。
    2026-12-16 去掉了这个外键,级联删除随之没了 → 这里显式补回来。

    ⚠️ 精确到 **(record_id, order_id, record_source)** 三元组:
       三单明细 id 空间系统性重叠,只按 record_id 删会误伤别人的审计事件。
    """
    if order_id is None:
        return
    cursor.execute(
        'DELETE FROM ocr_match_event '
        'WHERE record_id = ? AND order_id = ? AND record_source = ?',
        (record_id, order_id, record_source))


# ── 明细「单条警告已核查」共享读写 ─────────────────────────────────────────
# 三套订单明细(shipping_records / inbound_records / loading_order_records)都有
# verified_warnings(JSON, NOT NULL DEFAULT '{}') 列,语义完全一致:
#   {rule_id: true} 表示该条校验警告被用户单独点掉,不再出现在主警告列表。
# 与整行 verified 字段并存:verified=1 = 整行所有警告都折叠。
# table 只由本模块内部传入固定字面量表名,不接受外部输入(避免 f-string 拼 SQL 的注入面)。
_VERIFY_WARNING_TABLES = ('shipping_records', 'inbound_records', 'loading_order_records')


def _verified_warnings_get(table: str, record_id: int) -> dict:
    """读某条明细的 verified_warnings(JSON),反序列化为 dict,失败返回空 dict。"""
    import json
    assert table in _VERIFY_WARNING_TABLES, f'非法表名: {table}'
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(f'SELECT verified_warnings FROM {table} WHERE id = ?', (record_id,))
    row = cursor.fetchone()
    conn.close()
    if not row or not row['verified_warnings']:
        return {}
    try:
        return json.loads(row['verified_warnings'])
    except (TypeError, ValueError):
        return {}


def _verified_warnings_set(table: str, record_id: int, rule_id: str, verified: bool) -> dict:
    """单条规则的核查切换:把 rule_id 设为 verified/未 verified,返回更新后的完整 dict。"""
    import json
    assert table in _VERIFY_WARNING_TABLES, f'非法表名: {table}'
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(f'SELECT verified_warnings FROM {table} WHERE id = ?', (record_id,))
        row = cursor.fetchone()
        if not row:
            return {}
        current = {}
        if row['verified_warnings']:
            try:
                current = json.loads(row['verified_warnings'])
            except (TypeError, ValueError):
                current = {}
        if verified:
            current[rule_id] = True
        else:
            current.pop(rule_id, None)
        cursor.execute(
            f'UPDATE {table} SET verified_warnings = ? WHERE id = ?',
            (json.dumps(current, ensure_ascii=False, sort_keys=True), record_id)
        )
        conn.commit()
        return current
    finally:
        conn.close()


def _unverify_clears_warnings(data: dict, fields: list, values: list):
    """update() 里的联动:verified 被切到 0/False 时,同时把 verified_warnings 清空。

    语义:"全部已核查"是顶层开关,取消它 → 用户应看到一份干净的警告列表,
    而不是残留着上次单条核查过的折叠项。
    """
    if data.get('verified') == 0 or data.get('verified') is False:
        fields.append('verified_warnings = ?')
        values.append('{}')



class ShippingOrder:
    @staticmethod
    def create(date: str, customer: str) -> int:
        """创建新订单，返回新订单的 id"""
        conn = get_db()
        cursor = conn.cursor()
        # 取下一个 order_num
        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM shipping_orders WHERE date = ? AND customer = ?',
            (date, customer)
        )
        order_num = cursor.fetchone()[0]
        cursor.execute(
            'INSERT INTO shipping_orders (date, customer, order_num, created_at, img_cols) VALUES (?, ?, ?, ?, 5)',
            (date, customer, order_num, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return new_id

    @staticmethod
    def get_all():
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM shipping_orders ORDER BY date DESC, customer ASC, order_num ASC')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def count() -> int:
        """出货单总条数(全部,不限日期)。"""
        conn = get_db()
        cursor = conn.cursor()
        n = cursor.execute('SELECT COUNT(*) FROM shipping_orders').fetchone()[0]
        conn.close()
        return n

    @staticmethod
    def count_by_date(date: str) -> int:
        """指定日期的出货单条数。"""
        conn = get_db()
        cursor = conn.cursor()
        n = cursor.execute('SELECT COUNT(*) FROM shipping_orders WHERE date = ?', (date,)).fetchone()[0]
        conn.close()
        return n

    @staticmethod
    def count_locked_by_date(date: str) -> int:
        """指定日期的已锁单(is_locked=1)条数。

        2026-09-17 新增:出货页 /shipping-records 头部"当天出货单数"旁显示
        当日已锁单总数,便于一眼看出当天已确认多少单。
        """
        conn = get_db()
        cursor = conn.cursor()
        n = cursor.execute(
            'SELECT COUNT(*) FROM shipping_orders WHERE date = ? AND is_locked = 1',
            (date,)).fetchone()[0]
        conn.close()
        return n

    @staticmethod
    def count_by_date_range(start_date: str, end_date: str) -> list:
        """返回 [start_date..end_date] 区间的每日出货单数(含 0 单的日期)。

        2026-09-29 新增:出货页顶部"最近一周/最近6个月"趋势图用。
        返回格式: [{date: 'YYYY-MM-DD', count: N}, ...],长度 = 区间天数。
        区间端点闭区间,按 date 升序排列。0 单日期仍占位,便于前端对齐坐标轴。
        """
        from datetime import date as _date_cls, timedelta as _td
        conn = get_db()
        cursor = conn.cursor()
        rows = cursor.execute(
            'SELECT date, COUNT(*) AS n FROM shipping_orders '
            'WHERE date >= ? AND date <= ? GROUP BY date',
            (start_date, end_date)
        ).fetchall()
        counts_by_date = {r['date']: r['n'] for r in rows}
        conn.close()

        # 补齐区间内所有日期(0 单也占位),保证图表坐标轴完整
        start = _date_cls.fromisoformat(start_date)
        end = _date_cls.fromisoformat(end_date)
        result = []
        cur = start
        while cur <= end:
            d = cur.isoformat()
            result.append({'date': d, 'count': counts_by_date.get(d, 0)})
            cur += _td(days=1)
        return result

    @staticmethod
    def count_by_month_range(start_month: str, end_month: str) -> list:
        """返回 [start_month..end_month] 区间的每月出货单数(含 0 单的月份)。

        2026-09-29 新增:出货页顶部"最近6个月"趋势图用。
        入参/出参 month 格式: 'YYYY-MM'。
        返回: [{month: 'YYYY-MM', count: N}, ...],长度 = 区间月数。
        """
        from datetime import date as _date_cls
        conn = get_db()
        cursor = conn.cursor()
        # SQLite 没有原生 DATE_TRUNC,用 substr 取 YYYY-MM
        rows = cursor.execute(
            "SELECT substr(date, 1, 7) AS ym, COUNT(*) AS n "
            "FROM shipping_orders "
            "WHERE substr(date, 1, 7) >= ? AND substr(date, 1, 7) <= ? "
            "GROUP BY ym ORDER BY ym",
            (start_month, end_month)
        ).fetchall()
        counts_by_month = {r['ym']: r['n'] for r in rows}
        conn.close()

        # 补齐区间所有月份
        sy, sm = map(int, start_month.split('-'))
        ey, em = map(int, end_month.split('-'))
        result = []
        y, m = sy, sm
        while (y, m) <= (ey, em):
            ym = f'{y:04d}-{m:02d}'
            result.append({'month': ym, 'count': counts_by_month.get(ym, 0)})
            m += 1
            if m > 12:
                m = 1
                y += 1
        return result

    @staticmethod
    def daily_stock_stats(start_date: str, end_date: str) -> list:
        """按日期汇总出货单的三项指标(日终盘点用)。

        2026-10-26 新增:出货页「日终盘点」功能。用户手工填当日纸面单据总量,
        和这里的 total 对账;empty_records / unlocked 是"录了但没录完"的副提示。

        - total         : 当日出货单数(= COUNT(shipping_orders WHERE date = D),
                          一张纸质出货单对应一行,可直接和手填的纸面单数比)
        - empty_records : 其中 0 条明细的空壳单数(录了单没录货)
        - unlocked      : 其中未锁定(is_locked=0)的单数(没走完点数流程)

        返回: [{'date':'YYYY-MM-DD','total':N,'empty_records':N,'unlocked':N}, ...]
        按 date 升序。区间内没有出货单的日期不会出现在结果里
        (日期骨架由 count_by_date_range 补齐)。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT o.date AS date, "
            "       COUNT(*) AS total, "
            "       SUM(CASE WHEN COALESCE(r.n, 0) = 0 THEN 1 ELSE 0 END) AS empty_records, "
            "       SUM(CASE WHEN o.is_locked = 0 THEN 1 ELSE 0 END) AS unlocked "
            "FROM shipping_orders o "
            "LEFT JOIN (SELECT order_pk, COUNT(*) n FROM shipping_records "
            "           GROUP BY order_pk) r ON r.order_pk = o.id "
            "WHERE o.date >= ? AND o.date <= ? "
            "GROUP BY o.date ORDER BY o.date ASC",
            (start_date, end_date)
        )
        rows = cursor.fetchall()
        conn.close()
        return [
            {
                'date': row['date'],
                'total': row['total'] or 0,
                'empty_records': row['empty_records'] or 0,
                'unlocked': row['unlocked'] or 0,
            }
            for row in rows
        ]

    @staticmethod
    def get_by_id(order_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM shipping_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def delete(order_id: int):
        """删除订单。有明细或图片时拒绝删除，必须先手动清空。"""
        conn = get_db()
        cursor = conn.cursor()
        # 检查子记录
        n_items = cursor.execute('SELECT COUNT(*) FROM shipping_records WHERE order_pk = ?', (order_id,)).fetchone()[0]
        n_imgs = cursor.execute('SELECT COUNT(*) FROM shipping_images WHERE order_pk = ?', (order_id,)).fetchone()[0]
        if n_items > 0 or n_imgs > 0:
            conn.close()
            return {'success': False, 'error': f'该订单下还有 {n_items} 条明细和 {n_imgs} 张图片，请先删除所有明细和图片后再删除订单'}
        cursor.execute('DELETE FROM shipping_orders WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()
        return {'success': True}

    @staticmethod
    def lock(order_id: int):
        """锁定订单"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE shipping_orders SET is_locked = 1 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def unlock(order_id: int):
        """解锁订单"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE shipping_orders SET is_locked = 0 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def set_img_cols(order_id: int, cols: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE shipping_orders SET img_cols = ? WHERE id = ?', (cols, order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_note(order_id: int, note: str):
        """设置订单级备注（显示在商品信息行上方）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE shipping_orders SET order_note = ? WHERE id = ?', (note or '', order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_doc_number(order_id: int, doc_number: str):
        """设置单据编号"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE shipping_orders SET doc_number = ? WHERE id = ?', (doc_number or '', order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_customer(order_id: int, customer: str):
        """修改出货订单客户名称（同 date+customer+order_num 唯一约束下重排 order_num）"""
        conn = get_db()
        cursor = conn.cursor()
        # 取出当前 date + order_num
        cursor.execute('SELECT date, order_num FROM shipping_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return {'success': False, 'error': '订单不存在'}
        old_date, old_order_num = row['date'], row['order_num']
        # 取新 customer 下当前最大 order_num
        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM shipping_orders WHERE date = ? AND customer = ?',
            (old_date, customer)
        )
        new_order_num = cursor.fetchone()[0]
        try:
            cursor.execute(
                'UPDATE shipping_orders SET customer = ?, order_num = ? WHERE id = ?',
                (customer, new_order_num, order_id)
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.close()
            return {'success': False, 'error': str(e)}
        conn.close()
        return {'success': True, 'customer': customer, 'order_num': new_order_num}

    @staticmethod
    def set_date(order_id: int, new_date: str):
        """修改出货订单日期（同 date+customer+order_num 唯一约束下重排 order_num）

        new_date 格式：'YYYY-MM-DD'
        成功：{'success': True, 'date': new_date, 'order_num': new_num, 'customer': customer}
        失败：{'success': False, 'error': ...}
        """
        conn = get_db()
        cursor = conn.cursor()
        # 取出当前 customer + order_num
        cursor.execute('SELECT date, customer, order_num FROM shipping_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return {'success': False, 'error': '订单不存在'}
        old_date, customer, old_order_num = row['date'], row['customer'], row['order_num']

        # 如果日期没变，直接返回
        if new_date == old_date:
            conn.close()
            return {'success': True, 'date': old_date, 'order_num': old_order_num, 'customer': customer, 'unchanged': True}

        # 取新 date 下当前最大 order_num
        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM shipping_orders WHERE date = ? AND customer = ?',
            (new_date, customer)
        )
        new_order_num = cursor.fetchone()[0]
        try:
            cursor.execute(
                'UPDATE shipping_orders SET date = ?, order_num = ? WHERE id = ?',
                (new_date, new_order_num, order_id)
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.close()
            return {'success': False, 'error': str(e)}
        conn.close()
        return {'success': True, 'date': new_date, 'order_num': new_order_num, 'customer': customer}


class ShippingRecord:
    @staticmethod
    def create(date: str, customer: str, product_name: str = '', specification: str = '', quantity: str = '', unit: str = '支', remark: str = '', order_pk: int = None) -> int:
        """添加商品明细，order_pk 不传时自动创建新订单，返回 record id"""
        if unit == '码':
            unit = 'y'
        conn = get_db()
        cursor = conn.cursor()
        if order_pk is None:
            order_pk = ShippingOrder.create(date, customer)
        # 取当前订单最大 sort_order + 1
        cursor.execute('SELECT COALESCE(MAX(sort_order), 0) + 1 FROM shipping_records WHERE order_pk = ?', (order_pk,))
        next_sort = cursor.fetchone()[0]
        cursor.execute(
            'INSERT INTO shipping_records (order_pk, product_name, specification, quantity, unit, remark, sort_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (order_pk, product_name, specification, quantity, unit, remark, next_sort, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        record_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return record_id

    @staticmethod
    def create_many(order_pk: int, items: list) -> dict:
        """单事务批量插入明细，避免逐条独立提交导致中途失败留半单。

        items: [{'product_name','specification','quantity','unit','remark'}, ...]
        规则：品名或数量为空 的项跳过(计入 skipped)；'码'→'y' 归一化；
             任一 INSERT 抛异常则整批回滚。
        Returns: {'records': [dict...], 'skipped': int}
        """
        conn = get_db()
        cursor = conn.cursor()
        try:
            cursor.execute('SELECT COALESCE(MAX(sort_order), 0) FROM shipping_records WHERE order_pk = ?', (order_pk,))
            next_sort = cursor.fetchone()[0]
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            records = []
            skipped = 0
            for item in items:
                if not isinstance(item, dict):
                    skipped += 1
                    continue
                product_name = (str(item.get('product_name') or '')).strip()
                specification = (str(item.get('specification') or '')).strip()
                quantity = (str(item.get('quantity') if item.get('quantity') is not None else '')).strip()
                unit = (str(item.get('unit') or '支')).strip()
                if unit == '码':
                    unit = 'y'
                remark = (str(item.get('remark') or '')).strip()
                if not product_name or not quantity:
                    skipped += 1
                    continue
                next_sort += 1
                cursor.execute(
                    'INSERT INTO shipping_records (order_pk, product_name, specification, quantity, unit, remark, sort_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    (order_pk, product_name, specification, quantity, unit, remark, next_sort, now)
                )
                records.append({
                    'id': cursor.lastrowid, 'product_name': product_name,
                    'specification': specification, 'quantity': quantity,
                    'unit': unit, 'remark': remark,
                })
            conn.commit()
            return {'records': records, 'skipped': skipped}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def get_all():
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT r.*, o.date, o.customer, o.order_num
            FROM shipping_records r
            JOIN shipping_orders o ON r.order_pk = o.id
            ORDER BY o.created_at DESC, o.customer ASC, o.order_num ASC, r.sort_order, r.id
        ''')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_groups(start_date=None, end_date=None):
        """返回所有订单（含空订单）及其明细，可按日期范围过滤"""
        conn = get_db()
        cursor = conn.cursor()
        if start_date and end_date:
            cursor.execute('SELECT * FROM shipping_orders WHERE date >= ? AND date <= ? ORDER BY created_at DESC', (start_date, end_date))
        else:
            cursor.execute('SELECT * FROM shipping_orders ORDER BY date DESC, customer ASC, order_num ASC')
        orders = [dict(row) for row in cursor.fetchall()]

        # 所有明细
        cursor.execute('SELECT * FROM shipping_records ORDER BY order_pk, sort_order, id')
        items = [dict(row) for row in cursor.fetchall()]

        # 按 order_pk 分组
        items_by_order = {}
        for item in items:
            pk = item['order_pk']
            if pk not in items_by_order:
                items_by_order[pk] = []
            items_by_order[pk].append(item)

        conn.close()

        # 组装结果
        for order in orders:
            order['records'] = items_by_order.get(order['id'], [])
        return orders

    @staticmethod
    def get_by_id(record_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM shipping_records WHERE id = ?", (record_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def update(record_id: int, data: dict):
        """更新单条明细。只更新 data 里传入的字段,缺省字段保持原值。

        联动规则:当 verified 从 1 切到 0(取消"全部已核查")时,自动清空 verified_warnings JSON。
        否则用户看到的是「干净的警告列表」,符合"全部已核查是顶层开关"的语义。
        """
        conn = get_db()
        cursor = conn.cursor()
        fields = []
        values = []
        for key in ['product_name', 'specification', 'quantity', 'unit', 'remark', 'verified']:
            if key in data:
                fields.append(f'{key} = ?')
                values.append(data[key])
        if not fields:
            conn.close()
            return
        # 取消核查联动清空 per-rule 状态
        _unverify_clears_warnings(data, fields, values)
        values.append(record_id)
        cursor.execute(f'UPDATE shipping_records SET {", ".join(fields)} WHERE id = ?', values)
        conn.commit()
        conn.close()

    @staticmethod
    def get_verified_warnings(record_id: int) -> dict:
        """读某条明细的 verified_warnings(JSON),反序列化为 dict,失败返回空 dict。"""
        return _verified_warnings_get('shipping_records', record_id)

    @staticmethod
    def set_verified_warning(record_id: int, rule_id: str, verified: bool) -> dict:
        """单条规则的核查切换:把 rule_id 设为 verified/未 verified,返回更新后的完整 dict。

        设计:与全局 verified 字段并存 —— verified=1 仍代表"整行已核查,所有警告都折叠";
        verified_warnings 让用户可以单独点掉/恢复某条警告(目前用到 b_white_300g)。
        整体流程:addRowWarning 把 verified_warnings 传进去 → 警告渲染时根据它决定是否显示;
        用户点 ✓ 核查 / ✗ 取消核查 → POST 此端点 → 局部刷新警告行。
        """
        return _verified_warnings_set('shipping_records', record_id, rule_id, verified)

    @staticmethod
    def delete(record_id: int):
        """删除单条明细(连带清掉它的 OCR/AI 事件)"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk FROM shipping_records WHERE id = ?',
                       (record_id,))
        row = cursor.fetchone()
        if row:
            _delete_ocr_events(cursor, record_id, row['order_pk'], 'shipping')
        cursor.execute('DELETE FROM shipping_records WHERE id = ?', (record_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def delete_by_order(order_id: int):
        """删除指定订单的所有明细（保留订单外壳）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT id FROM shipping_records WHERE order_pk = ?', (order_id,))
        for _row in cursor.fetchall():
            _delete_ocr_events(cursor, _row['id'], order_id, 'shipping')
        cursor.execute('DELETE FROM shipping_records WHERE order_pk = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def move_up(record_id: int):
        """上移一条明细(交换相邻 sort_order)。三 UPDATE 必须原子,否则中途崩溃
        会留下 sort_order=-1 的孤儿值,渲染顺序错乱。"""
        conn = get_db()
        cursor = conn.cursor()
        try:
            cursor.execute('BEGIN IMMEDIATE')
            cursor.execute('SELECT order_pk, sort_order FROM shipping_records WHERE id = ?', (record_id,))
            cur = cursor.fetchone()
            if not cur:
                conn.rollback(); conn.close()
                return False
            order_pk, cur_sort = cur['order_pk'], cur['sort_order']
            cursor.execute(
                'SELECT id, sort_order FROM shipping_records WHERE order_pk = ? AND sort_order < ? ORDER BY sort_order DESC LIMIT 1',
                (order_pk, cur_sort)
            )
            prev = cursor.fetchone()
            if not prev:
                conn.rollback(); conn.close()
                return False
            cursor.execute('UPDATE shipping_records SET sort_order = -1 WHERE id = ?', (record_id,))
            cursor.execute('UPDATE shipping_records SET sort_order = ? WHERE id = ?', (cur_sort, prev['id']))
            cursor.execute('UPDATE shipping_records SET sort_order = ? WHERE id = ?', (prev['sort_order'], record_id))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def move_down(record_id: int):
        """下移一条明细(交换相邻 sort_order)。三 UPDATE 必须原子,理由同 move_up。"""
        conn = get_db()
        cursor = conn.cursor()
        try:
            cursor.execute('BEGIN IMMEDIATE')
            cursor.execute('SELECT order_pk, sort_order FROM shipping_records WHERE id = ?', (record_id,))
            cur = cursor.fetchone()
            if not cur:
                conn.rollback(); conn.close()
                return False
            order_pk, cur_sort = cur['order_pk'], cur['sort_order']
            cursor.execute(
                'SELECT id, sort_order FROM shipping_records WHERE order_pk = ? AND sort_order > ? ORDER BY sort_order ASC LIMIT 1',
                (order_pk, cur_sort)
            )
            nxt = cursor.fetchone()
            if not nxt:
                conn.rollback(); conn.close()
                return False
            cursor.execute('UPDATE shipping_records SET sort_order = -1 WHERE id = ?', (record_id,))
            cursor.execute('UPDATE shipping_records SET sort_order = ? WHERE id = ?', (cur_sort, nxt['id']))
            cursor.execute('UPDATE shipping_records SET sort_order = ? WHERE id = ?', (nxt['sort_order'], record_id))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


class InboundOrder:
    @staticmethod
    def create(date: str, supplier: str):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT MAX(order_num) FROM inbound_orders WHERE date = ? AND supplier = ?', (date, supplier))
        max_num = cursor.fetchone()[0] or 0
        order_num = max_num + 1
        created_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute(
            'INSERT INTO inbound_orders (date, supplier, order_num, created_at) VALUES (?, ?, ?, ?)',
            (date, supplier, order_num, created_at)
        )
        conn.commit()
        order_id = cursor.lastrowid
        conn.close()
        return order_id

    @staticmethod
    def count_by_date(date: str) -> int:
        """指定日期的入库单条数(用于「今天入库N单」展示)。"""
        conn = get_db()
        cursor = conn.cursor()
        n = cursor.execute('SELECT COUNT(*) FROM inbound_orders WHERE date = ?', (date,)).fetchone()[0]
        conn.close()
        return n

    @staticmethod
    def count_locked_by_date(date: str) -> int:
        """指定日期的已锁单(is_locked=1)条数。

        2026-10-19 新增:入库页 /inbound-records 头部"当天入库单数"旁显示
        当日已锁单总数,便于一眼看出当天已确认多少单。
        对齐出货页 ShippingOrder.count_locked_by_date,SQL 仅改表名。
        """
        conn = get_db()
        cursor = conn.cursor()
        n = cursor.execute(
            'SELECT COUNT(*) FROM inbound_orders WHERE date = ? AND is_locked = 1',
            (date,)).fetchone()[0]
        conn.close()
        return n

    @staticmethod
    def count_by_date_range(start_date: str, end_date: str) -> list:
        """返回 [start_date..end_date] 区间的每日入库单数(含 0 单的日期)。

        2026-10-19 新增:入库页顶部"最近一周/最近6个月"趋势图用(对齐出货页
        ShippingOrder.count_by_date_range,SQL 仅改表名)。
        返回格式: [{date: 'YYYY-MM-DD', count: N}, ...],长度 = 区间天数。
        区间端点闭区间,按 date 升序排列。0 单日期仍占位,便于前端对齐坐标轴。
        """
        from datetime import date as _date_cls, timedelta as _td
        conn = get_db()
        cursor = conn.cursor()
        rows = cursor.execute(
            'SELECT date, COUNT(*) AS n FROM inbound_orders '
            'WHERE date >= ? AND date <= ? GROUP BY date',
            (start_date, end_date)
        ).fetchall()
        counts_by_date = {r['date']: r['n'] for r in rows}
        conn.close()

        # 补齐区间内所有日期(0 单也占位),保证图表坐标轴完整
        start = _date_cls.fromisoformat(start_date)
        end = _date_cls.fromisoformat(end_date)
        result = []
        cur = start
        while cur <= end:
            d = cur.isoformat()
            result.append({'date': d, 'count': counts_by_date.get(d, 0)})
            cur += _td(days=1)
        return result

    @staticmethod
    def count_by_month_range(start_month: str, end_month: str) -> list:
        """返回 [start_month..end_month] 区间的每月入库单数(含 0 单的月份)。

        2026-10-19 新增:入库页顶部"最近6个月"趋势图用(对齐出货页
        ShippingOrder.count_by_month_range,SQL 仅改表名)。
        入参/出参 month 格式: 'YYYY-MM'。
        返回: [{month: 'YYYY-MM', count: N}, ...],长度 = 区间月数。
        """
        conn = get_db()
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT substr(date, 1, 7) AS ym, COUNT(*) AS n "
            "FROM inbound_orders "
            "WHERE substr(date, 1, 7) >= ? AND substr(date, 1, 7) <= ? "
            "GROUP BY ym ORDER BY ym",
            (start_month, end_month)
        ).fetchall()
        counts_by_month = {r['ym']: r['n'] for r in rows}
        conn.close()

        # 补齐区间所有月份
        sy, sm = map(int, start_month.split('-'))
        ey, em = map(int, end_month.split('-'))
        result = []
        y, m = sy, sm
        while (y, m) <= (ey, em):
            ym = f'{y:04d}-{m:02d}'
            result.append({'month': ym, 'count': counts_by_month.get(ym, 0)})
            m += 1
            if m > 12:
                m = 1
                y += 1
        return result

    @staticmethod
    def get_all(start_date=None, end_date=None):
        conn = get_db()
        cursor = conn.cursor()
        if start_date and end_date:
            cursor.execute('SELECT * FROM inbound_orders WHERE date >= ? AND date <= ? ORDER BY created_at DESC', (start_date, end_date))
        else:
            cursor.execute('SELECT * FROM inbound_orders ORDER BY created_at DESC')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_by_id(order_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM inbound_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def delete(order_id: int):
        """删除订单。有明细或图片时拒绝删除，必须先手动清空。"""
        conn = get_db()
        cursor = conn.cursor()
        # 检查子记录
        n_items = cursor.execute('SELECT COUNT(*) FROM inbound_records WHERE order_pk = ?', (order_id,)).fetchone()[0]
        n_imgs = cursor.execute('SELECT COUNT(*) FROM inbound_images WHERE order_pk = ?', (order_id,)).fetchone()[0]
        if n_items > 0 or n_imgs > 0:
            conn.close()
            return {'success': False, 'error': f'该订单下还有 {n_items} 条明细和 {n_imgs} 张图片，请先删除所有明细和图片后再删除订单'}
        cursor.execute('DELETE FROM inbound_orders WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()
        return {'success': True}



    @staticmethod
    def lock(order_id: int):
        """锁定订单"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE inbound_orders SET is_locked = 1 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def unlock(order_id: int):
        """解锁订单"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE inbound_orders SET is_locked = 0 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def set_img_cols(order_id: int, cols: int):
        """设置入库订单图片列数(每订单独立记忆,与出货/装柜对齐)"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE inbound_orders SET img_cols = ? WHERE id = ?', (cols, order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_note(order_id: int, note: str):
        """设置入库订单级备注（显示在商品信息行上方）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE inbound_orders SET order_note = ? WHERE id = ?', (note or '', order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_doc_number(order_id: int, doc_number: str):
        """设置单据编号"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE inbound_orders SET doc_number = ? WHERE id = ?', (doc_number or '', order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_supplier(order_id: int, supplier: str):
        """修改入库订单供应商名称（重排 order_num）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT date, order_num FROM inbound_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return {'success': False, 'error': '订单不存在'}
        old_date, _ = row['date'], row['order_num']
        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM inbound_orders WHERE date = ? AND supplier = ?',
            (old_date, supplier)
        )
        new_order_num = cursor.fetchone()[0]
        try:
            cursor.execute(
                'UPDATE inbound_orders SET supplier = ?, order_num = ? WHERE id = ?',
                (supplier, new_order_num, order_id)
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.close()
            return {'success': False, 'error': str(e)}
        conn.close()
        return {'success': True, 'supplier': supplier, 'order_num': new_order_num}

class InboundRecord:
    @staticmethod
    def create(order_pk: int, product_name: str, specification: str, quantity: str, unit: str = '支', remark: str = ''):
        if unit == '码':
            unit = 'y'
        conn = get_db()
        cursor = conn.cursor()
        # 取当前订单最大 sort_order + 1
        cursor.execute('SELECT COALESCE(MAX(sort_order), 0) + 1 FROM inbound_records WHERE order_pk = ?', (order_pk,))
        next_sort = cursor.fetchone()[0]
        cursor.execute(
            'INSERT INTO inbound_records (order_pk, product_name, specification, quantity, unit, remark, sort_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (order_pk, product_name, specification, quantity, unit, remark, next_sort, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        conn.commit()
        record_id = cursor.lastrowid
        conn.close()
        return record_id

    @staticmethod
    def get_groups(start_date=None, end_date=None):
        conn = get_db()
        cursor = conn.cursor()
        if start_date and end_date:
            cursor.execute('SELECT * FROM inbound_orders WHERE date >= ? AND date <= ? ORDER BY created_at DESC', (start_date, end_date))
        else:
            cursor.execute('SELECT * FROM inbound_orders ORDER BY created_at DESC')
        orders = [dict(row) for row in cursor.fetchall()]
        
        cursor.execute('SELECT * FROM inbound_records ORDER BY order_pk, sort_order, id')
        items = [dict(row) for row in cursor.fetchall()]
        
        # 获取图片
        cursor.execute('SELECT * FROM inbound_images ORDER BY id ASC')
        images = [dict(row) for row in cursor.fetchall()]
        # 为每个图片添加 relative_path
        for img in images:
            img['relative_path'] = InboundImage.get_relative_path(img['file_path'])
        
        items_by_order = {}
        for item in items:
            pk = item['order_pk']
            if pk not in items_by_order:
                items_by_order[pk] = []
            items_by_order[pk].append(item)
        
        images_by_order = {}
        for image in images:
            pk = image['order_pk']
            if pk not in images_by_order:
                images_by_order[pk] = []
            images_by_order[pk].append(image)
        
        conn.close()
        
        for order in orders:
            order['records'] = items_by_order.get(order['id'], [])
            order['images'] = images_by_order.get(order['id'], [])
        return orders

    @staticmethod
    def get_by_id(record_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM inbound_records WHERE id = ?', (record_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def update(record_id: int, data: dict):
        """更新单条明细。只更新 data 里传入的字段,缺省字段保持原值。

        联动规则:verified 切到 0(取消"全部已核查")时,自动清空 verified_warnings JSON。
        """
        conn = get_db()
        cursor = conn.cursor()
        fields = []
        values = []
        for key in ['product_name', 'specification', 'quantity', 'unit', 'remark', 'verified']:
            if key in data:
                fields.append(f'{key} = ?')
                values.append(data[key])
        if not fields:
            conn.close()
            return
        _unverify_clears_warnings(data, fields, values)
        values.append(record_id)
        cursor.execute(f'UPDATE inbound_records SET {", ".join(fields)} WHERE id = ?', values)
        conn.commit()
        conn.close()

    @staticmethod
    def get_verified_warnings(record_id: int) -> dict:
        """读某条明细的 verified_warnings(JSON) → dict。"""
        return _verified_warnings_get('inbound_records', record_id)

    @staticmethod
    def set_verified_warning(record_id: int, rule_id: str, verified: bool) -> dict:
        """单条规则核查切换,返回更新后的完整 dict。语义同出货。"""
        return _verified_warnings_set('inbound_records', record_id, rule_id, verified)

    @staticmethod
    def delete(record_id: int):
        """删入库明细(连带清掉它的 OCR/AI 事件)"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk FROM inbound_records WHERE id = ?',
                       (record_id,))
        row = cursor.fetchone()
        if row:
            _delete_ocr_events(cursor, record_id, row['order_pk'], 'inbound')
        cursor.execute('DELETE FROM inbound_records WHERE id = ?', (record_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def move_up(record_id: int):
        """上移：与同订单内上一条记录交换 sort_order"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk, sort_order FROM inbound_records WHERE id = ?', (record_id,))
        cur = cursor.fetchone()
        if not cur:
            conn.close()
            return False
        order_pk, cur_sort = cur['order_pk'], cur['sort_order']
        # 找上一条：同订单中 sort_order < 当前 的最大一条
        cursor.execute(
            'SELECT id, sort_order FROM inbound_records WHERE order_pk = ? AND sort_order < ? ORDER BY sort_order DESC LIMIT 1',
            (order_pk, cur_sort)
        )
        prev = cursor.fetchone()
        if not prev:
            conn.close()
            return False
        # 交换
        cursor.execute('UPDATE inbound_records SET sort_order = -1 WHERE id = ?', (record_id,))
        cursor.execute('UPDATE inbound_records SET sort_order = ? WHERE id = ?', (cur_sort, prev['id']))
        cursor.execute('UPDATE inbound_records SET sort_order = ? WHERE id = ?', (prev['sort_order'], record_id))
        conn.commit()
        conn.close()
        return True

    @staticmethod
    def move_down(record_id: int):
        """下移：与同订单内下一条记录交换 sort_order"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk, sort_order FROM inbound_records WHERE id = ?', (record_id,))
        cur = cursor.fetchone()
        if not cur:
            conn.close()
            return False
        order_pk, cur_sort = cur['order_pk'], cur['sort_order']
        # 找下一条：同订单中 sort_order > 当前 的最小一条
        cursor.execute(
            'SELECT id, sort_order FROM inbound_records WHERE order_pk = ? AND sort_order > ? ORDER BY sort_order ASC LIMIT 1',
            (order_pk, cur_sort)
        )
        nxt = cursor.fetchone()
        if not nxt:
            conn.close()
            return False
        # 交换
        cursor.execute('UPDATE inbound_records SET sort_order = -1 WHERE id = ?', (record_id,))
        cursor.execute('UPDATE inbound_records SET sort_order = ? WHERE id = ?', (cur_sort, nxt['id']))
        cursor.execute('UPDATE inbound_records SET sort_order = ? WHERE id = ?', (nxt['sort_order'], record_id))
        conn.commit()
        conn.close()
        return True


class InboundImage:
    @staticmethod
    def create(order_pk: int, file_path: str, original_name: str = '', source: str = 'upload', record_pk: int = None, sort_order: int = None, source_tag: str = None):
        """插入图片。
        - record_pk: None=订单级共享图, 非空=某条明细的专属图
        - sort_order: None 时由本方法在事务内计算 max+1(同事务累加); 显式传入则按用户值
        - source_tag: 整体图分类标签 ('备货照'|'装车照'|'归仓照'|None)
        """
        conn = get_db()
        cursor = conn.cursor()
        if sort_order is None:
            cursor.execute(
                'SELECT COALESCE(MAX(sort_order), -1) + 1 AS next FROM inbound_images WHERE order_pk = ?',
                (order_pk,)
            )
            sort_order = cursor.fetchone()['next']
        cursor.execute(
            'INSERT INTO inbound_images (order_pk, file_path, original_name, source, record_pk, sort_order, source_tag, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (order_pk, file_path, original_name, source, record_pk, sort_order, source_tag,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        conn.commit()
        image_id = cursor.lastrowid
        conn.close()
        return image_id

    @staticmethod
    def get_by_order(order_pk: int):
        """查订单所有图(含订单级 + 记录级),按 sort_order + id 排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM inbound_images WHERE order_pk = ? ORDER BY sort_order ASC, id ASC',
            (order_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = InboundImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_by_record(record_pk: int):
        """查某条明细专属图片(订单级共享图不算),按 sort_order + id 排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM inbound_images WHERE record_pk = ? ORDER BY sort_order ASC, id ASC',
            (record_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = InboundImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_combined_for_record(order_pk: int, record_pk: int):
        """合并视图:某 record 专属图 + 订单共享图,按 sort_order + id 统一排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            '''SELECT * FROM inbound_images WHERE order_pk = ? AND record_pk IS NULL
               UNION ALL
               SELECT * FROM inbound_images WHERE order_pk = ? AND record_pk = ?
               ORDER BY sort_order ASC, id ASC''',
            (order_pk, order_pk, record_pk)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = InboundImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_all_by_orders(order_ids=None):
        """获取图片,按 order_pk 分组返回字典。

        Args:
            order_ids: 可选的订单 ID 列表(过滤范围),None 表示取全部图片。
                       页面通常只显示某个日期范围的订单,传入该范围的 order_id 列表
                       避免无谓加载历史图片元数据。
        返回的每张图都含 source_tag key(默认 None),与出货/装柜对齐。
        """
        conn = get_db()
        cursor = conn.cursor()
        if order_ids:
            if not order_ids:  # 空列表 → 直接返回空
                conn.close()
                return {}
            placeholders = ','.join('?' * len(order_ids))
            cursor.execute(
                f'SELECT * FROM inbound_images WHERE order_pk IN ({placeholders}) ORDER BY id ASC',
                list(order_ids)
            )
        else:
            cursor.execute('SELECT * FROM inbound_images ORDER BY id ASC')
        rows = cursor.fetchall()
        conn.close()
        result = {}
        for row in rows:
            item = dict(row)
            # 缺列补 None(老库迁移后 source_tag 默认 NULL,SELECT * 已含;但防御性兜底)
            item.setdefault('source_tag', None)
            item['relative_path'] = InboundImage.get_relative_path(item['file_path'])
            order_pk = item['order_pk']
            if order_pk not in result:
                result[order_pk] = []
            result[order_pk].append(item)
        return result

    @staticmethod
    def get_relative_path(file_path: str) -> str:
        """返回相对于 upload 目录的路径（用于 URL）。

        收敛到 models/_paths.to_relative_path（全项目唯一切换点）。
        DB 仍存绝对路径（见 CLAUDE.md §9），这里只做「绝对路径 → URL 相对路径」。
        """
        return to_relative_path(file_path)

    @staticmethod
    def get_by_id(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM inbound_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def set_match(image_id: int, status: str, score: float, reason: str = '',
               source: str = None):
        """写入标签匹配结果（match_status/match_score/reason）。

        Args:
            image_id: 图片 id
            status:   'green' | 'yellow' | 'red' | '' (空 = 清空,不打徽章)
            score:    0~100 置信度
            reason:   AI 中文判定依据(给前端 hover 提示用)
            source:   'local_fuzzy' (默认,本地 RapidFuzz) 或 'deepseek' (云端)
                      写入 inbound_images.match_source,前端据此用不同图标
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE inbound_images SET match_status = ?, match_score = ?, '
            'reason = ?, match_source = ? WHERE id = ?',
            (status, score, reason or None,
             source or 'local_fuzzy',  # 默认 local_fuzzy
             image_id)
        )
        conn.commit()
        conn.close()

    @staticmethod
    def set_human_verified(image_id: int, verified: bool = True):
        """人工覆盖 AI 比对结果(目前仅用于红牌的"确认通过")。

        写入后前端应把红牌徽章视为已确认(可隐藏确认按钮,或展示"已确认"标记)。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE inbound_images SET human_verified = ? WHERE id = ?',
            (1 if verified else 0, image_id)
        )
        conn.commit()
        conn.close()

    @staticmethod
    def set_bg_color(image_id: int, bg: str):
        """写入自动识别的图片背景色('black'|'white'),供前端展示"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE inbound_images SET bg_color = ? WHERE id = ?', (bg, image_id))
        conn.commit()
        conn.close()

    @staticmethod
    def delete(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        # 先获取文件路径
        cursor.execute('SELECT file_path FROM inbound_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        if row:
            file_path = row['file_path']
            # 删除数据库记录
            cursor.execute('DELETE FROM inbound_images WHERE id = ?', (image_id,))
            conn.commit()
            conn.close()
            # 删除文件（走回收站 + 路径白名单）
            _safe_remove_file(file_path)
            return True
        conn.close()
        return False

    @staticmethod
    def delete_by_order(order_pk: int):
        """删除指定入库单的所有图片"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT file_path FROM inbound_images WHERE order_pk = ?', (order_pk,))
        rows = cursor.fetchall()
        file_paths = [row['file_path'] for row in rows]
        cursor.execute('DELETE FROM inbound_images WHERE order_pk = ?', (order_pk,))
        conn.commit()
        conn.close()
        # 删除文件（走回收站 + 路径白名单）
        for file_path in file_paths:
            _safe_remove_file(file_path)

    @staticmethod
    def delete_by_record(record_pk: int):
        """删除某条明细的所有专属图片（DB 行 + 物理文件）。

        删除单条明细时必须调用，否则 record 删掉后其行级图片变成孤儿：
        页面按现存 record 循环取图不再显示它们，而订单又因"仍有图片"删不掉。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT id, file_path FROM inbound_images WHERE record_pk = ?', (record_pk,))
        rows = cursor.fetchall()
        ids = [r['id'] for r in rows]
        file_paths = [r['file_path'] for r in rows]
        # 连带清理摆放图计数点(若有) —— 不清会撞外键:
        #   inbound_placement_marks.image_id REFERENCES inbound_images(id),
        #   而 app 连接开了 PRAGMA foreign_keys=ON → 摆放图带计数点时删明细
        #   直接 IntegrityError → 500,明细根本删不掉。
        #   (出货 ShippingImage.delete_by_record 早就清了 placement_marks,这里对齐)
        if ids:
            qmarks = ','.join('?' * len(ids))
            cursor.execute(
                f'DELETE FROM inbound_placement_marks WHERE image_id IN ({qmarks})', ids)
        cursor.execute('DELETE FROM inbound_images WHERE record_pk = ?', (record_pk,))
        conn.commit()
        conn.close()
        for file_path in file_paths:
            _safe_remove_file(file_path)
        return file_paths



class ShippingImage:
    @staticmethod
    def create(order_pk: int, file_path: str, original_name: str = '', source: str = 'upload', record_pk: int = None, sort_order: int = None, source_tag: str = None):
        """插入图片。
        - record_pk: None=订单级共享图, 非空=某条明细的专属图
        - sort_order: None 时由本方法在事务内计算 max+1(同事务累加); 显式传入则按用户值
        - source_tag: 整体图分类标签 ('备货照'|'装车照'|'归仓照'|None)
        """
        conn = get_db()
        cursor = conn.cursor()
        if sort_order is None:
            cursor.execute(
                'SELECT COALESCE(MAX(sort_order), -1) + 1 AS next FROM shipping_images WHERE order_pk = ?',
                (order_pk,)
            )
            sort_order = cursor.fetchone()['next']
        cursor.execute(
            'INSERT INTO shipping_images (order_pk, file_path, original_name, source, record_pk, sort_order, source_tag, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (order_pk, file_path, original_name, source, record_pk, sort_order, source_tag,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        conn.commit()
        image_id = cursor.lastrowid
        conn.close()
        return image_id

    @staticmethod
    def get_by_order(order_pk: int):
        """查订单所有图(含订单级 + 记录级),按 sort_order + id 排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM shipping_images WHERE order_pk = ? ORDER BY sort_order ASC, id ASC',
            (order_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = ShippingImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_by_record(record_pk: int):
        """查某条明细专属图片(订单级共享图不算),按 sort_order + id 排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM shipping_images WHERE record_pk = ? ORDER BY sort_order ASC, id ASC',
            (record_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = ShippingImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_combined_for_record(order_pk: int, record_pk: int):
        """合并视图:某 record 专属图 + 订单共享图,按 sort_order + id 统一排"""
        conn = get_db()
        cursor = conn.cursor()
        # UNION ALL 让两表自然合并,再排序
        cursor.execute(
            '''SELECT * FROM shipping_images WHERE order_pk = ? AND record_pk IS NULL
               UNION ALL
               SELECT * FROM shipping_images WHERE order_pk = ? AND record_pk = ?
               ORDER BY sort_order ASC, id ASC''',
            (order_pk, order_pk, record_pk)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = ShippingImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_relative_path(file_path: str) -> str:
        """返回相对于 upload 目录的路径（用于 URL）。

        收敛到 models/_paths.to_relative_path（全项目唯一切换点）。
        DB 仍存绝对路径（见 CLAUDE.md §9），这里只做「绝对路径 → URL 相对路径」。
        """
        return to_relative_path(file_path)

    @staticmethod
    def get_by_id(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM shipping_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def set_match(image_id: int, status: str, score: float, reason: str = '',
               source: str = None):
        """写入标签匹配结果（match_status/match_score/reason）。

        Args:
            image_id: 图片 id
            status:   'green' | 'yellow' | 'red' | '' (空 = 清空,不打徽章)
            score:    0~100 置信度
            reason:   AI 中文判定依据(给前端 hover 提示用)
            source:   'local_fuzzy' (默认,本地 RapidFuzz) 或 'deepseek' (云端)
                      写入 shipping_images.match_source,前端据此用不同图标
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE shipping_images SET match_status = ?, match_score = ?, '
            'reason = ?, match_source = ? WHERE id = ?',
            (status, score, reason or None,
             source or 'local_fuzzy',  # 默认 local_fuzzy
             image_id)
        )
        conn.commit()
        conn.close()

    @staticmethod
    def set_human_verified(image_id: int, verified: bool = True):
        """人工覆盖 AI 比对结果(目前仅用于红牌的"确认通过")。

        写入后前端应把红牌徽章视为已确认(可隐藏确认按钮,或展示"已确认"标记)。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE shipping_images SET human_verified = ? WHERE id = ?',
            (1 if verified else 0, image_id)
        )
        conn.commit()
        conn.close()

    @staticmethod
    def set_bg_color(image_id: int, bg: str):
        """写入自动识别的图片背景色('black'|'white'),供前端展示"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE shipping_images SET bg_color = ? WHERE id = ?', (bg, image_id))
        conn.commit()
        conn.close()

    @staticmethod
    def delete(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT file_path FROM shipping_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        if row:
            file_path = row['file_path']
            cursor.execute('DELETE FROM shipping_images WHERE id = ?', (image_id,))
            conn.commit()
            conn.close()
            # 删除文件（走回收站 + 路径白名单）
            _safe_remove_file(file_path)
            return True
        conn.close()
        return False

    @staticmethod
    def delete_by_order(order_pk: int):
        """删除指定出货单的所有图片（DB 行 + 物理文件）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT file_path FROM shipping_images WHERE order_pk = ?', (order_pk,))
        rows = cursor.fetchall()
        file_paths = [row['file_path'] for row in rows]
        cursor.execute('DELETE FROM shipping_images WHERE order_pk = ?', (order_pk,))
        conn.commit()
        conn.close()
        for file_path in file_paths:
            _safe_remove_file(file_path)

    @staticmethod
    def delete_by_record(record_pk: int):
        """删除某条明细的所有专属图片（DB 行 + 物理文件）。

        删除单条明细时必须调用，否则 record 删掉后其行级图片变成孤儿：
        页面按现存 record 循环取图不再显示它们，而订单又因"仍有图片"删不掉。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT id, file_path FROM shipping_images WHERE record_pk = ?', (record_pk,))
        rows = cursor.fetchall()
        ids = [r['id'] for r in rows]
        file_paths = [r['file_path'] for r in rows]
        # 连带清理摆放图计数点(若有)
        if ids:
            qmarks = ','.join('?' * len(ids))
            cursor.execute(f'DELETE FROM placement_marks WHERE image_id IN ({qmarks})', ids)
        cursor.execute('DELETE FROM shipping_images WHERE record_pk = ?', (record_pk,))
        conn.commit()
        conn.close()
        for file_path in file_paths:
            _safe_remove_file(file_path)
        return file_paths

    @staticmethod
    def delete_record_images_by_order(order_pk: int):
        """删除某订单下所有【行级】图片（record_pk 非空），保留订单级共享图。

        清空整单明细（delete_by_order 记录）时调用：明细都没了，其行级图片
        应一并清理，但订单外壳仍在，故订单级共享图（record_pk IS NULL）保留。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT id, file_path FROM shipping_images WHERE order_pk = ? AND record_pk IS NOT NULL',
            (order_pk,)
        )
        rows = cursor.fetchall()
        ids = [r['id'] for r in rows]
        file_paths = [r['file_path'] for r in rows]
        # 连带清理摆放图计数点(若有)
        if ids:
            qmarks = ','.join('?' * len(ids))
            cursor.execute(f'DELETE FROM placement_marks WHERE image_id IN ({qmarks})', ids)
        cursor.execute(
            'DELETE FROM shipping_images WHERE order_pk = ? AND record_pk IS NOT NULL',
            (order_pk,)
        )
        conn.commit()
        conn.close()
        for file_path in file_paths:
            _safe_remove_file(file_path)
        return file_paths



class OcrMatchEvent:
    """出货 OCR/AI/人工核查三类事件的 append-only 日志。

    三类事件:
      - 'record_ocr':  行级图片上传后,本地 OCR + fuzzy 匹配结果
      - 'ai_match':    整单 ai-match 后,DeepSeek 比对结果(每个 record 一条)
      - 'human_verify':人工核查 manual-verify 时,该图的 AI 裁决 vs 人裁决
    """
    # 允许写入字段白名单(防 SQL 注入,只接受已知列)
    _ALLOWED_FIELDS = {
        'ocr_text', 'ocr_engine', 'product_name', 'specification',
        'prompt_payload', 'ai_match_status', 'ai_match_score',
        'ai_match_reason', 'ai_raw_response', 'ai_engine',
        'prompt_version', 'human_status', 'human_reason',
        'human_verified_by', 'created_at', 'record_source', 'verdict',
    }

    @staticmethod
    def create(event_type: str, record_id: int, order_id: int, image_id: int = None,
               record_source: str = 'shipping', **fields) -> int:
        """写一条事件。失败时 logger.error,不抛回。**返回 None = 写失败**。

        ⚠️ 2026-12-16 第 0 批:record_source 标明这条事件属于哪一单
           ('shipping' / 'inbound' / 'loading')。三单共用本表且明细 id 空间
           重叠,不标来源就分不清一条 record_id 属于哪一单 —— 查询侧必须按
           source 过滤,否则会拿到**别的单**的 AI 判定。

        ⚠️ 返回值语义:成功 = 事件 id(整数);失败 = None(内部吞异常,只记日志)。
           「留痕失败」要能被调用方发现,必须判返回值,不能只靠 try/except。
        """
        import logging
        from datetime import datetime as _dt
        from . import _db as _db_mod
        conn = None
        try:
            conn = _db_mod.get_db()
            cursor = conn.cursor()
            data = {
                'event_type': event_type,
                'record_id': record_id,
                'record_source': record_source or 'shipping',
                'order_id': order_id,
                'image_id': image_id,
            }
            for k, v in fields.items():
                if k in OcrMatchEvent._ALLOWED_FIELDS:
                    data[k] = v
            # created_at 默认 = 现在
            data.setdefault('created_at', _dt.now().strftime('%Y-%m-%d %H:%M:%S'))
            cols = list(data.keys())
            placeholders = ','.join('?' for _ in cols)
            sql = f'INSERT INTO ocr_match_event ({",".join(cols)}) VALUES ({placeholders})'
            cursor.execute(sql, [data[k] for k in cols])
            eid = cursor.lastrowid
            conn.commit()
            conn.close()
            return eid
        except Exception:
            logging.getLogger(__name__).exception(
                'OcrMatchEvent.create 失败 (event=%s record=%s):', event_type, record_id,
            )
            try:
                if conn:
                    conn.close()
            except Exception:
                pass
            return None

    @staticmethod
    def get_by_record(record_id: int, event_type: str = None,
                      record_source: str = None) -> list:
        """查某明细行的所有事件(老→新)。event_type 过滤可选。

        ⚠️ 2026-12-16 第 0 批:record_source 参数用于**按来源单过滤**。
           三单明细 id 空间重叠(入库 1125/1333 与出货同 id), 不传 source
           就可能拿到**别的单**的事件。调用方应尽量传。
        """
        conn = get_db()
        cursor = conn.cursor()
        where = ['record_id = ?']
        params = [record_id]
        if event_type:
            where.append('event_type = ?')
            params.append(event_type)
        if record_source:
            where.append('record_source = ?')
            params.append(record_source)
        cursor.execute(
            'SELECT * FROM ocr_match_event WHERE ' + ' AND '.join(where)
            + ' ORDER BY created_at ASC, id ASC',
            params,
        )
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    @staticmethod
    def get_by_image(image_id: int, event_type: str = None) -> list:
        """查某图片的所有事件(老→新;同 record_ocr / human_verify 用)。

        ai_match 事件按 record 写,image_id=NULL,所以不在此查询范围。
        """
        conn = get_db()
        cursor = conn.cursor()
        if event_type:
            cursor.execute(
                'SELECT * FROM ocr_match_event WHERE image_id = ? AND event_type = ? '
                'ORDER BY created_at ASC, id ASC',
                (image_id, event_type),
            )
        else:
            cursor.execute(
                'SELECT * FROM ocr_match_event WHERE image_id = ? ORDER BY created_at ASC, id ASC',
                (image_id,),
            )
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    @staticmethod
    def get_latest_by_record(record_id: int, event_type: str,
                             record_source: str = None,
                             order_id: int = None) -> dict | None:
        """取某 record 最新一条某类型事件(按 created_at DESC, id DESC 兜底)。

        主要给 ai_match 用(image_id=NULL,不能按图查)。

        ⚠️ 2026-12-16 第 0 批:必须传 record_source —— 三单明细 id 空间重叠,
           不传就会取到**别的单**同 id 记录的 AI 判定(实测: 入库记录 671
           查出来的是出货记录 671 的 AI 事件)。
        """
        conn = get_db()
        cursor = conn.cursor()
        where = ['record_id = ?', 'event_type = ?']
        params = [record_id, event_type]
        if order_id is not None:
            where.append('order_id = ?')
            params.append(order_id)
        if record_source:
            where.append('record_source = ?')
            params.append(record_source)
        cursor.execute(
            'SELECT * FROM ocr_match_event WHERE ' + ' AND '.join(where)
            + ' ORDER BY created_at DESC, id DESC LIMIT 1',
            params,
        )
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def get_latest_by_image(image_id: int, event_type: str) -> dict | None:
        """取某图片最新一条某类型事件。record_ocr / human_verify 用。"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM ocr_match_event WHERE image_id = ? AND event_type = ? '
            'ORDER BY created_at DESC, id DESC LIMIT 1',
            (image_id, event_type),
        )
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def get_by_order(order_id: int, event_type: str = None) -> list:
        """查某订单所有事件(老→新;先 record_id 内排序、再合并)。"""
        conn = get_db()
        cursor = conn.cursor()
        if event_type:
            cursor.execute(
                'SELECT * FROM ocr_match_event WHERE order_id = ? AND event_type = ? ORDER BY record_id ASC, created_at ASC, id ASC',
                (order_id, event_type),
            )
        else:
            cursor.execute(
                'SELECT * FROM ocr_match_event WHERE order_id = ? ORDER BY record_id ASC, created_at ASC, id ASC',
                (order_id,),
            )
        rows = cursor.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    @staticmethod
    def get_ai_human_delta(record_id: int) -> list:
        """取同 record 的所有事件;分析 AI vs 人裁决一致率时用。"""
        return OcrMatchEvent.get_by_record(record_id)


class LoadingOrder:
    """装柜订单主表"""
    @staticmethod
    def create(date: str, customer: str = '') -> int:
        """创建新订单，返回新订单的 id"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM loading_orders WHERE date = ? AND customer = ?',
            (date, customer)
        )
        order_num = cursor.fetchone()[0]
        cursor.execute(
            'INSERT INTO loading_orders (date, customer, order_num, created_at) VALUES (?, ?, ?, ?)',
            (date, customer, order_num, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return new_id

    @staticmethod
    def get_all():
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM loading_orders ORDER BY date DESC, customer ASC, order_num ASC')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_by_id(order_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM loading_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def delete(order_id: int):
        """删除订单。有明细或图片时拒绝删除，必须先手动清空。"""
        conn = get_db()
        cursor = conn.cursor()
        # 检查子记录
        n_items = cursor.execute('SELECT COUNT(*) FROM loading_order_records WHERE order_pk = ?', (order_id,)).fetchone()[0]
        n_imgs = cursor.execute('SELECT COUNT(*) FROM loading_order_images WHERE order_pk = ?', (order_id,)).fetchone()[0]
        if n_items > 0 or n_imgs > 0:
            conn.close()
            return {'success': False, 'error': f'该订单下还有 {n_items} 条明细和 {n_imgs} 张图片，请先删除所有明细和图片后再删除订单'}
        cursor.execute('DELETE FROM loading_orders WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()
        return {'success': True}

    @staticmethod
    def lock(order_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_orders SET is_locked = 1 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def unlock(order_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_orders SET is_locked = 0 WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def set_note(order_id: int, note: str):
        """设置装柜订单级备注（显示在商品信息行上方）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_orders SET order_note = ? WHERE id = ?', (note or '', order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_doc_number(order_id: int, doc_number: str):
        """设置单据编号"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_orders SET doc_number = ? WHERE id = ?', (doc_number or '', order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_img_cols(order_id: int, cols: int):
        """设置装柜订单图片列数（每订单独立记忆，与 shipping_orders 对齐）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_orders SET img_cols = ? WHERE id = ?', (cols, order_id))
        conn.commit()
        conn.close()

    @staticmethod
    def set_customer(order_id: int, customer: str):
        """修改装柜订单客户名称（重排 order_num）"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT date, order_num FROM loading_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return {'success': False, 'error': '订单不存在'}
        old_date, _ = row['date'], row['order_num']
        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM loading_orders WHERE date = ? AND customer = ?',
            (old_date, customer)
        )
        new_order_num = cursor.fetchone()[0]
        try:
            cursor.execute(
                'UPDATE loading_orders SET customer = ?, order_num = ? WHERE id = ?',
                (customer, new_order_num, order_id)
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.close()
            return {'success': False, 'error': str(e)}
        conn.close()
        return {'success': True, 'customer': customer, 'order_num': new_order_num}

    @staticmethod
    def set_date(order_id: int, new_date: str):
        """修改装柜订单日期（换组重排 order_num，同组不变）

        2026-12-17: 备注弹框补日期框后新增，口径对齐 ShippingOrder.set_date。
        成功：{'success': True, 'date': new_date, 'order_num': new_num, 'customer': customer}
        失败：{'success': False, 'error': ...}
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT date, customer, order_num FROM loading_orders WHERE id = ?', (order_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return {'success': False, 'error': '订单不存在'}
        old_date, customer, old_order_num = row['date'], row['customer'], row['order_num']

        # 同组（日期未变）直接返回：改备注时别把本单单号顶到组尾
        if new_date == old_date:
            conn.close()
            return {'success': True, 'date': old_date, 'order_num': old_order_num,
                    'customer': customer, 'unchanged': True}

        cursor.execute(
            'SELECT COALESCE(MAX(order_num), 0) + 1 FROM loading_orders WHERE date = ? AND customer = ?',
            (new_date, customer)
        )
        new_order_num = cursor.fetchone()[0]
        try:
            cursor.execute(
                'UPDATE loading_orders SET date = ?, order_num = ? WHERE id = ?',
                (new_date, new_order_num, order_id)
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            conn.close()
            return {'success': False, 'error': str(e)}
        conn.close()
        return {'success': True, 'date': new_date, 'order_num': new_order_num, 'customer': customer}

    @staticmethod
    def toggle_lock(order_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_orders SET is_locked = NOT is_locked WHERE id = ?', (order_id,))
        conn.commit()
        conn.close()


class LoadingOrderRecord:
    """装柜订单商品明细"""
    @staticmethod
    def create(date: str, customer: str = '', product_name: str = '', specification: str = '', quantity: str = '', unit: str = '支', remark: str = '', order_pk: int = None):
        """添加商品明细，order_pk 不传时自动创建新订单"""
        if unit == '码':
            unit = 'y'
        conn = get_db()
        cursor = conn.cursor()
        if order_pk is None:
            order_pk = LoadingOrder.create(date, customer)
        cursor.execute('SELECT COALESCE(MAX(sort_order), 0) + 1 FROM loading_order_records WHERE order_pk = ?', (order_pk,))
        next_sort = cursor.fetchone()[0]
        cursor.execute(
            'INSERT INTO loading_order_records (order_pk, product_name, specification, quantity, unit, remark, sort_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (order_pk, product_name, specification, quantity, unit, remark, next_sort, datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        conn.commit()
        record_id = cursor.lastrowid
        conn.close()
        return record_id

    @staticmethod
    def get_all():
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT r.*, o.date, o.customer, o.order_num, o.is_locked
            FROM loading_order_records r
            JOIN loading_orders o ON r.order_pk = o.id
            ORDER BY o.date DESC, o.customer ASC, o.order_num ASC, r.sort_order, r.id
        ''')
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_by_order(order_pk: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM loading_order_records WHERE order_pk = ? ORDER BY sort_order, id', (order_pk,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    @staticmethod
    def get_by_id(record_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM loading_order_records WHERE id = ?', (record_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def update(record_id: int, data: dict):
        """更新单条明细。只更新 data 里传入的字段,缺省字段保持原值。

        联动规则:verified 切到 0(取消"全部已核查")时,自动清空 verified_warnings JSON。
        """
        conn = get_db()
        cursor = conn.cursor()
        fields = []
        values = []
        for key in ['product_name', 'specification', 'quantity', 'unit', 'remark', 'verified']:
            if key in data:
                fields.append(f'{key} = ?')
                values.append(data[key])
        if not fields:
            conn.close()
            return
        _unverify_clears_warnings(data, fields, values)
        values.append(record_id)
        cursor.execute(f'UPDATE loading_order_records SET {", ".join(fields)} WHERE id = ?', values)
        conn.commit()
        conn.close()

    @staticmethod
    def get_verified_warnings(record_id: int) -> dict:
        """读某条明细的 verified_warnings(JSON) → dict。"""
        return _verified_warnings_get('loading_order_records', record_id)

    @staticmethod
    def set_verified_warning(record_id: int, rule_id: str, verified: bool) -> dict:
        """单条规则核查切换,返回更新后的完整 dict。语义同出货。"""
        return _verified_warnings_set('loading_order_records', record_id, rule_id, verified)

    @staticmethod
    def delete(record_id: int):
        """删装柜明细(连带清掉它的 OCR/AI 事件)"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk FROM loading_order_records WHERE id = ?',
                       (record_id,))
        row = cursor.fetchone()
        if row:
            _delete_ocr_events(cursor, record_id, row['order_pk'], 'loading')
        cursor.execute('DELETE FROM loading_order_records WHERE id = ?', (record_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def move_up(record_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk, sort_order FROM loading_order_records WHERE id = ?', (record_id,))
        cur = cursor.fetchone()
        if not cur:
            conn.close()
            return False
        order_pk, cur_sort = cur['order_pk'], cur['sort_order']
        cursor.execute(
            'SELECT id, sort_order FROM loading_order_records WHERE order_pk = ? AND sort_order < ? ORDER BY sort_order DESC LIMIT 1',
            (order_pk, cur_sort)
        )
        prev = cursor.fetchone()
        if not prev:
            conn.close()
            return False
        cursor.execute('UPDATE loading_order_records SET sort_order = -1 WHERE id = ?', (record_id,))
        cursor.execute('UPDATE loading_order_records SET sort_order = ? WHERE id = ?', (cur_sort, prev['id']))
        cursor.execute('UPDATE loading_order_records SET sort_order = ? WHERE id = ?', (prev['sort_order'], record_id))
        conn.commit()
        conn.close()
        return True

    @staticmethod
    def move_down(record_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT order_pk, sort_order FROM loading_order_records WHERE id = ?', (record_id,))
        cur = cursor.fetchone()
        if not cur:
            conn.close()
            return False
        order_pk, cur_sort = cur['order_pk'], cur['sort_order']
        cursor.execute(
            'SELECT id, sort_order FROM loading_order_records WHERE order_pk = ? AND sort_order > ? ORDER BY sort_order ASC LIMIT 1',
            (order_pk, cur_sort)
        )
        nxt = cursor.fetchone()
        if not nxt:
            conn.close()
            return False
        cursor.execute('UPDATE loading_order_records SET sort_order = -1 WHERE id = ?', (record_id,))
        cursor.execute('UPDATE loading_order_records SET sort_order = ? WHERE id = ?', (cur_sort, nxt['id']))
        cursor.execute('UPDATE loading_order_records SET sort_order = ? WHERE id = ?', (nxt['sort_order'], record_id))
        conn.commit()
        conn.close()
        return True

    @staticmethod
    def get_grouped(start_date=None, end_date=None):
        """按订单分组返回数据（包括空订单）"""
        conn = get_db()
        cursor = conn.cursor()
        # 先查询所有订单（日期范围内），再左连接明细
        if start_date and end_date:
            cursor.execute('''
                SELECT o.id as order_pk, o.date, o.customer, o.order_num, o.is_locked, o.order_note, o.doc_number,
                       o.img_cols as img_cols,
                       r.id as r_id, r.product_name, r.specification, r.quantity, r.unit, r.remark, r.created_at as r_created_at,
                       r.verified as r_verified
                FROM loading_orders o
                LEFT JOIN loading_order_records r ON o.id = r.order_pk
                WHERE o.date >= ? AND o.date <= ?
                ORDER BY o.created_at DESC, r.sort_order, r.id
            ''', (start_date, end_date))
        else:
            cursor.execute('''
                SELECT o.id as order_pk, o.date, o.customer, o.order_num, o.is_locked, o.order_note, o.doc_number,
                       o.img_cols as img_cols,
                       r.id as r_id, r.product_name, r.specification, r.quantity, r.unit, r.remark, r.created_at as r_created_at,
                       r.verified as r_verified
                FROM loading_orders o
                LEFT JOIN loading_order_records r ON o.id = r.order_pk
                ORDER BY o.created_at DESC, r.sort_order, r.id
            ''')
        rows = cursor.fetchall()
        conn.close()

        groups = {}
        for row in rows:
            row_dict = dict(row)
            key = (row_dict['date'], row_dict['customer'], row_dict['order_num'])
            if key not in groups:
                groups[key] = {
                    'order_pk': row_dict['order_pk'],
                    'date': row_dict['date'],
                    'customer': row_dict['customer'],
                    'order_num': row_dict['order_num'],
                    'is_locked': row_dict['is_locked'],
                    'order_note': row_dict.get('order_note', ''),
                    'doc_number': row_dict.get('doc_number', ''),
                    'img_cols': row_dict.get('img_cols') or 3,
                    'records': []
                }
            # 只添加有明细的记录
            if row_dict['r_id'] is not None:
                groups[key]['records'].append({
                    'id': row_dict['r_id'],
                    'product_name': row_dict['product_name'],
                    'specification': row_dict['specification'],
                    'quantity': row_dict['quantity'],
                    'unit': row_dict['unit'],
                    'remark': row_dict['remark'],
                    'created_at': row_dict['r_created_at'],
                    # 2026-10-25: 整行"已核查"标记 —— 出货/入库走 get_groups 的 SELECT *,
                    # 装柜这里手写列名,之前漏了 verified,导致模板的「✓ 已核查」徽章永远不显示。
                    'verified': row_dict.get('r_verified') or 0
                })
        
        # 按创建时间倒序返回
        return sorted(groups.values(), key=lambda x: x['order_pk'], reverse=True)


class LoadingOrderImage:
    """装柜订单图片"""
    @staticmethod
    def create(order_pk: int, file_path: str, original_name: str = '', source: str = 'upload', record_pk: int = None, sort_order: int = None):
        """插入图片。
        - record_pk: None=订单级共享图, 非空=某条明细的专属图
        - sort_order: None 时由本方法在事务内计算 max+1; 显式传入则按用户值
        """
        conn = get_db()
        cursor = conn.cursor()
        if sort_order is None:
            cursor.execute(
                'SELECT COALESCE(MAX(sort_order), -1) + 1 AS next FROM loading_order_images WHERE order_pk = ?',
                (order_pk,)
            )
            sort_order = cursor.fetchone()['next']
        cursor.execute(
            'INSERT INTO loading_order_images (order_pk, file_path, original_name, source, record_pk, sort_order, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (order_pk, file_path, original_name, source, record_pk, sort_order,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        )
        conn.commit()
        image_id = cursor.lastrowid
        conn.close()
        return image_id

    @staticmethod
    def get_by_order(order_pk: int):
        """查订单所有图(含订单级 + 记录级),按 sort_order + id 排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM loading_order_images WHERE order_pk = ? ORDER BY sort_order ASC, id ASC',
            (order_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = LoadingOrderImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_by_record(record_pk: int):
        """查某条明细专属图片(订单级共享图不算),按 sort_order + id 排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM loading_order_images WHERE record_pk = ? ORDER BY sort_order ASC, id ASC',
            (record_pk,)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = LoadingOrderImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_combined_for_record(order_pk: int, record_pk: int):
        """合并视图:某 record 专属图 + 订单共享图,按 sort_order + id 统一排"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            '''SELECT * FROM loading_order_images WHERE order_pk = ? AND record_pk IS NULL
               UNION ALL
               SELECT * FROM loading_order_images WHERE order_pk = ? AND record_pk = ?
               ORDER BY sort_order ASC, id ASC''',
            (order_pk, order_pk, record_pk)
        )
        rows = cursor.fetchall()
        conn.close()
        result = []
        for row in rows:
            item = dict(row)
            item['relative_path'] = LoadingOrderImage.get_relative_path(item['file_path'])
            result.append(item)
        return result

    @staticmethod
    def get_relative_path(file_path: str) -> str:
        """返回相对于 upload 目录的路径（用于 URL）。

        收敛到 models/_paths.to_relative_path（全项目唯一切换点）。
        DB 仍存绝对路径（见 CLAUDE.md §9），这里只做「绝对路径 → URL 相对路径」。
        """
        return to_relative_path(file_path)

    @staticmethod
    def get_by_id(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM loading_order_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    @staticmethod
    def delete(image_id: int):
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT file_path FROM loading_order_images WHERE id = ?', (image_id,))
        row = cursor.fetchone()
        if row:
            file_path = row['file_path']
            cursor.execute('DELETE FROM loading_order_images WHERE id = ?', (image_id,))
            conn.commit()
            conn.close()
            # 删除文件（走回收站 + 路径白名单）
            _safe_remove_file(file_path)
            return True
        conn.close()
        return False

    @staticmethod
    def delete_by_record(record_pk: int):
        """删除某条明细的所有专属图片（DB 行 + 物理文件）。

        删除单条明细时必须调用，否则 record 删掉后其行级图片变成孤儿：
        页面按现存 record 循环取图不再显示它们，而订单又因"仍有图片"删不掉。
        （2026-12-16 补：装柜的删明细端点漏了这一步。）

        连带清理 loading_placement_marks —— 不清会撞外键:
          loading_placement_marks.image_id REFERENCES loading_order_images(id),
          而 app 连接开了 PRAGMA foreign_keys=ON → 摆放图带计数点时删明细会 500。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'SELECT id, file_path FROM loading_order_images WHERE record_pk = ?', (record_pk,))
        rows = cursor.fetchall()
        ids = [r['id'] for r in rows]
        file_paths = [r['file_path'] for r in rows]
        if ids:
            qmarks = ','.join('?' * len(ids))
            cursor.execute(
                f'DELETE FROM loading_placement_marks WHERE image_id IN ({qmarks})', ids)
        cursor.execute('DELETE FROM loading_order_images WHERE record_pk = ?', (record_pk,))
        conn.commit()
        conn.close()
        for file_path in file_paths:
            _safe_remove_file(file_path)
        return file_paths

    @staticmethod
    def get_all_by_orders(order_ids=None):
        """获取图片,按 order_pk 分组返回字典。

        Args:
            order_ids: 可选的订单 ID 列表(过滤范围),None 表示取全部图片。
                       页面通常只显示某个日期范围的订单,传入该范围的 order_id 列表
                       避免无谓加载历史图片元数据。
        """
        conn = get_db()
        cursor = conn.cursor()
        if order_ids:
            if not order_ids:  # 空列表 → 直接返回空
                conn.close()
                return {}
            placeholders = ','.join('?' * len(order_ids))
            cursor.execute(
                f'SELECT * FROM loading_order_images WHERE order_pk IN ({placeholders}) ORDER BY id ASC',
                list(order_ids)
            )
        else:
            cursor.execute('SELECT * FROM loading_order_images ORDER BY id ASC')
        rows = cursor.fetchall()
        conn.close()
        result = {}
        for row in rows:
            item = dict(row)
            item['relative_path'] = LoadingOrderImage.get_relative_path(item['file_path'])
            order_pk = item['order_pk']
            if order_pk not in result:
                result[order_pk] = []
            result[order_pk].append(item)
        return result

    @staticmethod
    def set_match(image_id: int, status: str, score: float, reason: str = '',
               source: str = None):
        """写入标签匹配结果（match_status/match_score/reason）。

        Args:
            image_id: 图片 id
            status:   'green' | 'yellow' | 'red' | '' (空 = 清空,不打徽章)
            score:    0~100 置信度
            reason:   AI 中文判定依据(给前端 hover 提示用)
            source:   'local_fuzzy' (默认,本地 RapidFuzz) 或 'deepseek' (云端)
                      写入 loading_order_images.match_source,前端据此用不同图标
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE loading_order_images SET match_status = ?, match_score = ?, '
            'reason = ?, match_source = ? WHERE id = ?',
            (status, score, reason or None,
             source or 'local_fuzzy',  # 默认 local_fuzzy
             image_id)
        )
        conn.commit()
        conn.close()

    @staticmethod
    def set_human_verified(image_id: int, verified: bool = True):
        """人工覆盖 AI 比对结果(目前仅用于红牌的"确认通过")。

        写入后前端应把红牌徽章视为已确认(可隐藏确认按钮,或展示"已确认"标记)。
        """
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            'UPDATE loading_order_images SET human_verified = ? WHERE id = ?',
            (1 if verified else 0, image_id)
        )
        conn.commit()
        conn.close()

    @staticmethod
    def set_bg_color(image_id: int, bg: str):
        """写入自动识别的图片背景色('black'|'white'),供前端展示"""
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute('UPDATE loading_order_images SET bg_color = ? WHERE id = ?', (bg, image_id))
        conn.commit()
        conn.close()


class UnifiedSearch:
    """综合查找：跨出货/入库/装柜三个订单类型的明细搜索。"""

    @staticmethod
    def _build_where(table_alias, start_date, end_date, customer, product_name, specification):
        """为单个订单类型构建 WHERE 子句和参数列表。"""
        conditions = []
        params = []
        if start_date:
            conditions.append(f"{table_alias}.date >= ?")
            params.append(start_date)
        if end_date:
            conditions.append(f"{table_alias}.date <= ?")
            params.append(end_date)
        if customer:
            # 入库表用 supplier，出货/装柜用 customer
            col = 'supplier' if table_alias == 'io' else 'customer'
            conditions.append(f"{table_alias}.{col} LIKE ?")
            params.append(f"%{customer}%")
        if product_name:
            conditions.append("r.product_name LIKE ?")
            params.append(f"%{product_name}%")
        if specification:
            # 同时模糊匹配明细表 specification 和 product 表 model（型号）字段
            conditions.append("(r.specification LIKE ? OR p.model LIKE ?)")
            params.append(f"%{specification}%")
            params.append(f"%{specification}%")
        where_sql = "WHERE " + " AND ".join(conditions) if conditions else ""
        return where_sql, params

    # 明细类型 → 库存流水 biz_type（uniq_key 前缀，见 stock_posting.py BIZ_*）
    _BIZ_BY_TYPE = {'shipping': 'outbound', 'inbound': 'inbound', 'loading': 'loading'}

    @staticmethod
    def _annotate_posting_status(conn, results):
        """给每条明细标注过账状态（纯只读，复用库存账流水判据）。

        判据与 stock_posting / 列表页徽章同口径：
          uniq_key = '{biz}:{record_id}' → 正向流水存在即已过账；
          同键 ':rev' 流水存在 → 已冲销（即使正向流水仍在）。
        批量一次查完，避免逐行 N+1。不写库、不改任何业务字段。
        """
        # adjust（盘点/清零）流水本身就是已入账凭证，不走订单过账判据
        targets = [r for r in results if r['type'] != 'adjust']
        if not targets:
            return
        keys = set()
        for r in targets:
            biz = UnifiedSearch._BIZ_BY_TYPE.get(r['type'])
            if biz:
                keys.add(f"{biz}:{r['record_id']}")
        if not keys:
            return
        marks = ','.join('?' for _ in keys)
        rows = conn.execute(
            f"SELECT uniq_key, is_reversal, created_at FROM stock_ledger "
            f"WHERE uniq_key IN ({marks}) OR uniq_key IN "
            f"({','.join('?' for _ in keys)})",
            list(keys) + [k + ':rev' for k in keys],
        ).fetchall()
        fwd, rev = set(), {}
        for row in rows:
            k = row['uniq_key']
            if row['is_reversal']:
                rev[k[:-4]] = row['created_at']
            else:
                fwd.add(k)
        for r in targets:
            biz = UnifiedSearch._BIZ_BY_TYPE.get(r['type'])
            key = f"{biz}:{r['record_id']}" if biz else None
            if key in rev:
                r['posting_status'] = 'reversed'
                r['reversed_at'] = rev[key]
            elif key in fwd:
                r['posting_status'] = 'posted'
                r['reversed_at'] = None
            else:
                r['posting_status'] = 'none'
                r['reversed_at'] = None

    # 严格整串匹配「1支=N码」——与 stock.py::_aux_unit_yards_per_piece 同口径，脏格式不猜
    _AUX_UNIT_PIECE_RE = re.compile(r'^\s*1\s*支\s*=\s*(\d+(?:\.\d+)?)\s*码\s*$')

    @staticmethod
    def _aux_unit_yards_per_piece(aux_unit):
        m = UnifiedSearch._AUX_UNIT_PIECE_RE.match(aux_unit or '')
        if not m:
            return 0.0
        value = float(m.group(1))
        return value if value > 0 else 0.0

    @staticmethod
    def _annotate_pieces(results):
        """给每条明细补 pieces_hint（换算支数），口径与库存页「换算支数」列一致。

        规则（按明细 unit 分流，明细 quantity 是录入原始值）：
          - unit='支'（按支卖）：数量本身即支数，直接取整数值；不走 YPP
          - unit='y'/'码'（按 y 卖）：数量是码数 ÷ 每支码数 → pieces_equivalent
              每支码数优先 product_units 码基(YPP)，未命中兜底 product.aux_unit「1支=N码」
          - 其它单位 / 无换算依据：pieces_hint 留空（前端显示「—」）

        纯只读：units 一次预加载，不逐行查库。延迟 import 避免 models→blueprints 循环依赖。
        """
        if not results:
            return
        from blueprints._helpers import get_ypp, pieces_equivalent
        from models.products import ProductUnit
        units_cache = ProductUnit.get_all() or []
        for r in results:
            unit = (r.get('unit') or '').strip()
            # 盘点行：数量列显示实盘原始数（raw_quantity），换算支数随之按原始数算；
            # 其余行（三类订单 / 清零 / 其它 adjust）仍按 quantity。
            qty_value = r.get('quantity')
            if (r.get('bill_type') in ('count', 'count-nochange')
                    and r.get('raw_quantity') is not None):
                qty_value = r['raw_quantity']
            hint = ''
            if unit == '支':
                # 按支卖：数量即支数（明细里 unit='支' 的行 0 条配 YPP，不踩库存页那个坑）
                try:
                    qty = float(qty_value)
                    hint = f'{int(qty)}支' if qty == int(qty) else f'{qty}支'
                except (TypeError, ValueError):
                    hint = ''
            elif unit in ('y', '码'):
                ypp = get_ypp(r.get('product_name'), r.get('specification') or '',
                              units_cache=units_cache)
                basis = ypp if ypp > 0 else UnifiedSearch._aux_unit_yards_per_piece(
                    r.get('aux_unit'))
                if basis > 0:
                    hint = pieces_equivalent(qty_value, basis)
            r['pieces_hint'] = hint

    @staticmethod
    def search(scope, start_date=None, end_date=None, customer=None, product_name=None,
               specification=None, only_reversed=False):
        """
        跨表搜索订单明细。

        Args:
            scope: list[str] — 'shipping' / 'inbound' / 'loading' / 'adjust'(盘点/清零流水)
            start_date, end_date: str 'YYYY-MM-DD'
            customer, product_name, specification: str — 支持 % 模糊匹配
                         （customer 仅对三类订单生效；adjust 流水无客户字段）
            only_reversed: bool — 只返回已冲销的明细（adjust 流水恒为 posted，不会被选出）

        Returns:
            list[dict] — 每条记录包含统一字段：type, order_id, date, customer, order_num,
                         is_locked, record_id, product_name, specification, quantity, unit, remark, sort_order
                         + posting_status ('none'/'posted'/'reversed'), reversed_at
                         + pieces_hint（换算支数文本，如 '10支' / '5支+30码' / '59支'；无依据为空）
                         adjust 类型额外带 bill_type / bill_label / bill_link（指向盘点单或库存流水）
                         adjust 盘点行额外带 raw_quantity（实盘原始数）；quantity 仍是差额，
                         pieces_hint 对盘点行按 raw_quantity 换算（与展示的数量列一致）
                         adjust 差额=0 的盘点行从 stock_count_items 只读补出（无流水），
                         bill_type='count-nochange'、posting_status='nochange'、quantity=0、
                         raw_quantity=实盘数；仅已提交(status=closed)且有实盘数的行
        """
        conn = get_db()
        cursor = conn.cursor()
        results = []

        # ── 出货 ──
        if 'shipping' in scope:
            where_sql, params = UnifiedSearch._build_where(
                'so', start_date, end_date, customer, product_name, specification
            )
            cursor.execute(f'''
                SELECT 'shipping' as type, so.id as order_id, so.date, so.customer, so.order_num, so.is_locked,
                       r.id as record_id, r.product_name, r.specification, r.quantity, r.unit, r.remark, r.sort_order,
                       p.category_id, p.base_unit, p.aux_unit
                FROM shipping_records r
                JOIN shipping_orders so ON r.order_pk = so.id
                LEFT JOIN product p ON r.product_name = p.product_name AND r.specification = p.specification
                {where_sql}
                ORDER BY so.date DESC, so.customer ASC, so.order_num ASC, r.sort_order
            ''', params)
            results.extend([dict(row) for row in cursor.fetchall()])

        # ── 入库 ──
        if 'inbound' in scope:
            where_sql, params = UnifiedSearch._build_where(
                'io', start_date, end_date, customer, product_name, specification
            )
            cursor.execute(f'''
                SELECT 'inbound' as type, io.id as order_id, io.date, io.supplier as customer, io.order_num, io.is_locked,
                       r.id as record_id, r.product_name, r.specification, r.quantity, r.unit, r.remark, r.sort_order,
                       p.category_id, p.base_unit, p.aux_unit
                FROM inbound_records r
                JOIN inbound_orders io ON r.order_pk = io.id
                LEFT JOIN product p ON r.product_name = p.product_name AND r.specification = p.specification
                {where_sql}
                ORDER BY io.date DESC, io.supplier ASC, io.order_num ASC, r.sort_order
            ''', params)
            results.extend([dict(row) for row in cursor.fetchall()])

        # ── 装柜 ──
        if 'loading' in scope:
            where_sql, params = UnifiedSearch._build_where(
                'lo', start_date, end_date, customer, product_name, specification
            )
            cursor.execute(f'''
                SELECT 'loading' as type, lo.id as order_id, lo.date, lo.customer, lo.order_num, lo.is_locked,
                       r.id as record_id, r.product_name, r.specification, r.quantity, r.unit, r.remark, r.sort_order,
                       p.category_id, p.base_unit, p.aux_unit
                FROM loading_order_records r
                JOIN loading_orders lo ON r.order_pk = lo.id
                LEFT JOIN product p ON r.product_name = p.product_name AND r.specification = p.specification
                {where_sql}
                ORDER BY lo.date DESC, lo.customer ASC, lo.order_num ASC, r.sort_order
            ''', params)
            results.extend([dict(row) for row in cursor.fetchall()])

        # ── 盘点 / 清零（库存 adjust 流水，按商品规格关联）──
        if 'adjust' in scope:
            # 业务日期取 occurred_at（盘点基准日 / 归零当天），空串回退到建账时间
            adj_date = ("COALESCE(NULLIF(substr(l.occurred_at,1,10),''), "
                        "substr(l.created_at,1,10))")
            adj_conditions = ["l.biz_type = 'adjust'"]
            adj_params = []
            if start_date:
                adj_conditions.append(f"{adj_date} >= ?")
                adj_params.append(start_date)
            if end_date:
                adj_conditions.append(f"{adj_date} <= ?")
                adj_params.append(end_date)
            if product_name:
                adj_conditions.append("p.product_name LIKE ?")
                adj_params.append(f"%{product_name}%")
            if specification:
                # 口径与订单明细一致：规格 + 型号都匹配
                adj_conditions.append("(p.specification LIKE ? OR p.model LIKE ?)")
                adj_params.append(f"%{specification}%")
                adj_params.append(f"%{specification}%")
            # 流水没有客户/供应商字段 → customer 条件对它不适用
            cursor.execute(f'''
                SELECT 'adjust' AS type,
                       l.order_pk AS order_id,
                       {adj_date} AS date,
                       '' AS customer,
                       l.uniq_key AS order_num,
                       0 AS is_locked,
                       l.id AS record_id,
                       p.product_name, p.specification, p.category_id, p.base_unit, p.aux_unit,
                       l.quantity, l.raw_quantity, l.unit, l.memo AS remark,
                       0 AS sort_order,
                       l.uniq_key, l.operator_id, l.occurred_at,
                       'posted' AS posting_status,
                       NULL AS reversed_at
                FROM stock_ledger l
                LEFT JOIN product p ON p.product_id = l.product_id
                WHERE {' AND '.join(adj_conditions)}
                ORDER BY {adj_date} DESC, l.id DESC
            ''', adj_params)
            for row in cursor.fetchall():
                r = dict(row)
                uk = r['uniq_key'] or ''
                parts = uk.split(':')
                sub = parts[1] if len(parts) >= 2 else ''
                if sub == 'count' and len(parts) >= 3:
                    r['bill_type'] = 'count'
                    r['bill_label'] = f'盘点单 #{parts[2]}'
                    r['bill_link'] = f'/stock-count/{parts[2]}'
                elif sub == 'zero':
                    r['bill_type'] = 'zero'
                    r['bill_label'] = '清零批次'
                    r['bill_link'] = '/stock-ledger'
                elif sub == 'enable':
                    r['bill_type'] = 'enable'
                    r['bill_label'] = '启用校准'
                    r['bill_link'] = '/stock-ledger'
                else:
                    r['bill_type'] = 'other'
                    r['bill_label'] = '库存调整'
                    r['bill_link'] = '/stock-ledger'
                results.append(r)

            # ── 盘点差额=0 的行（只读补出）──
            # 盘点提交时只有 |delta|>TOL 才写 adjust 流水（stock_counting.submit_count），
            # 差额为 0 的行没有流水，从流水表查不到。从盘点明细补出这些行以便一起汇总，
            # 只读、不补写任何账本流水；NOT EXISTS 精确排除已写过流水的行（避免重复）。
            nc_date = "substr(sc.as_of,1,10)"
            nc_conditions = [
                "sc.status = 'closed'",
                "i.actual_quantity IS NOT NULL",
                "NOT EXISTS (SELECT 1 FROM stock_ledger l "
                "WHERE l.uniq_key = 'adjust:count:' || sc.id || ':' || i.product_id)",
            ]
            nc_params = []
            if start_date:
                nc_conditions.append(f"{nc_date} >= ?")
                nc_params.append(start_date)
            if end_date:
                nc_conditions.append(f"{nc_date} <= ?")
                nc_params.append(end_date)
            if product_name:
                nc_conditions.append("p.product_name LIKE ?")
                nc_params.append(f"%{product_name}%")
            if specification:
                nc_conditions.append("(p.specification LIKE ? OR p.model LIKE ?)")
                nc_params.append(f"%{specification}%")
                nc_params.append(f"%{specification}%")
            cursor.execute(f'''
                SELECT 'adjust' AS type,
                       sc.id AS order_id,
                       {nc_date} AS date,
                       '' AS customer,
                       'adjust:count:' || sc.id || ':' || i.product_id AS order_num,
                       0 AS is_locked,
                       i.id AS record_id,
                       p.product_name, p.specification, p.category_id, p.base_unit, p.aux_unit,
                       0 AS quantity,
                       i.actual_quantity AS raw_quantity,
                       i.book_quantity AS book_quantity,
                       COALESCE(NULLIF(p.base_unit,''), '码') AS unit,
                       0 AS sort_order,
                       sc.created_by AS operator_id,
                       sc.as_of AS occurred_at,
                       'nochange' AS posting_status,
                       NULL AS reversed_at,
                       'count-nochange' AS bill_type,
                       '盘点单 #' || sc.id AS bill_label,
                       '/stock-count/' || sc.id AS bill_link
                FROM stock_count_items i
                JOIN stock_counts sc ON sc.id = i.count_id
                LEFT JOIN product p ON p.product_id = i.product_id
                WHERE {' AND '.join(nc_conditions)}
                ORDER BY {nc_date} DESC, sc.id DESC, i.id DESC
            ''', nc_params)
            for row in cursor.fetchall():
                r = dict(row)
                # 数量列显示实盘原始数（raw_quantity，QtyRow 已换算），差额恒 0；
                # 备注写明三个数，便于事后看懂——这些行没有流水，状态标 nochange。
                actual = r.get('raw_quantity') or 0
                book = r.pop('book_quantity', None) or 0
                r['remark'] = (f'实盘 {actual:g} / 账面 {book:g} / '
                               f'差额 0（无变化，未生成流水）')
                results.append(r)

        # 标注过账状态（必须在 conn.close() 前，要查流水）
        UnifiedSearch._annotate_posting_status(conn, results)
        conn.close()

        # 换算支数（纯只读，units 一次预加载；在 close 后亦可，独立连接）
        UnifiedSearch._annotate_pieces(results)

        # 「仅看已冲销」筛选（在状态标注之后）
        if only_reversed:
            results = [r for r in results if r.get('posting_status') == 'reversed']

        # 全局排序：日期倒序 → 类型 → 客户 → 订单号 → 明细排序
        results.sort(
            key=lambda x: (x['date'] or '', x['type'],
                           x.get('customer') or '', x.get('order_num') or '',
                           x.get('sort_order') or 0),
            reverse=True
        )
        return results

