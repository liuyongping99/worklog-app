# -*- coding: utf-8 -*-
"""归零 + 启用 / 停用 —— 阶段 7（上游 §3.9 A8 + §4.3）。

三个动作,口径各不相同,**别混**:

  ① **归零** `zero_products()`
     把一批 SKU 的余额直接清成 0,并置为「已启用」。
     → 余额 0 + is_tracking=1 = **真 0**(货确实在,就是 0 支)
     → 写一条 `adjust` 流水(数量 = −原余额),**流水表查得到**(判据 2)
     → **必须填原因**(A7):这批货为什么没了 / 清仓了 / 盘点修正

  ② **停用** `set_tracking(enable=False)`
     只把 is_tracking 置 0 → 对外显示 0,但**内部累计保留**。
     ⚠️ **不写流水** —— 停用没让数量变一丁点,流水是「数量变化」的唯一来源。
        写了流水反而会把「没变」记成「变了」,还会污染 A1 对账的口径。

  ③ **重新启用** `set_tracking(enable=True)` —— ⭐ **A8 唯一入口**
     停用期间流水照记(入库照收),内部累计会继续长。
     直接置 flag 会让「停用期累计」被当成可信数(R13 的坑)。
     所以:
       · 给 actual_quantity(实盘数)→ 写一条 adjust 把余额**校准成实盘数**
         (余额 = 实盘数,**不是**内部累计)← 判据 3 / 5
       · 不给 → 400,提示走**盘点单**或**归零**
     UI 上**不提供**「直接重新启用」按钮(判据 5)。

⭐ **为什么「归零」和「盘点提交」在数学上等价**:
    盘点差额 = 实盘 − 基准余额 − 期间变动,而
    「基准余额 + 期间变动」≡ 当前内部累计(所有流水之和,A1 保证),
    所以 盘点差额 = 实盘 − 当前内部累计 = 归零的调整量。
    → 走哪条路都得到「余额 = 实盘数」,区别在:
      归零 = 快捷调整(无单据) / 盘点 = 单据调整(有单据可复核)。
      这是行业惯例里「快捷调整 vs 单据调整」的分法。

⚠️ **A2 事务边界**:模型层方法一律传 `conn=conn`(传了就不 commit / 不 close),
   整个归零 = **一个** `BEGIN IMMEDIATE` 事务 + **一个**连接。
⚠️ **A1**:余额比较一律用容差 `1e-6`,禁止 `== 0`。
⚠️ **A3**:`stock_ledger` 一律**普通 INSERT**(禁 OR REPLACE / OR IGNORE / ON CONFLICT)。
"""
import sqlite3

from models import ProductStock, StockCount, StockCountItem, StockLedger

# 容差:余额比较一律用它,禁止 `== 0`(上游 §3.9 A1)
TOL = 1e-6


class ZeroError(Exception):
    """归零 / 启停的业务异常(带 HTTP 状态码),蓝图直接转 JSON。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now():
    from datetime import datetime
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _tx_conn():
    """开一个「手动管事务」的连接。

    ⚠️ 必须把 `isolation_level` 设成 None:Python 的 sqlite3 默认会隐式管事务,
       跟显式 `BEGIN IMMEDIATE` 打架(典型报错:cannot start a transaction
       within a transaction)。设成 None 后全部由我们显式 BEGIN / COMMIT / ROLLBACK。
    """
    from models._db import get_db
    conn = get_db()
    conn.isolation_level = None
    return conn


def _next_batch_id(conn):
    """本次操作的批次 id —— 同一批的所有 SKU 共用,拼进幂等键。

    ⚠️ 不用 `StockLedger.next_adjust_seq()`(它是 COUNT+1):
       同一批里每个 SKU 都会拿到**同一个** seq → 幂等键互相撞车。
       这里用 `MAX(id)+1`:在 BEGIN IMMEDIATE 事务里没有并发写者,安全。
    """
    row = conn.execute('SELECT COALESCE(MAX(id), 0) + 1 AS n FROM stock_ledger').fetchone()
    return int(row['n'] if row else 1)


def _product_info(conn, pid):
    """取商品基本信息(编号 / 品名 / 规格 / 单位)。不存在 → None。"""
    row = conn.execute(
        'SELECT product_id, product_code, product_name, specification, base_unit '
        'FROM product WHERE product_id = ?', (int(pid),)).fetchone()
    return dict(row) if row else None


def parse_ids(raw):
    """任意形状的 id 列表 → 去重排序后的 int 列表(容错:跳过非数字)。

    ⚠️ **字符串要按分隔符拆** —— 踩过的坑:查询参数 `?ids=123` 传进来是
       **字符串**,直接当列表迭代会逐字符拆成 [1, 2, 3](pid 123 变成 1/2/3)。
       这里统一支持「列表」和「逗号/空格分隔的字符串」两种形态。
    """
    if isinstance(raw, str):
        raw = [x for x in raw.replace(',', ' ').split() if x]
    ids = []
    for pid in (raw or []):
        try:
            ids.append(int(pid))
        except (TypeError, ValueError):
            continue
    return sorted(set(ids))


# ── 归零 ──────────────────────────────────────────────────────────
def zero_products(warehouse_id, product_ids, reason, operator_id=None,
                  operator_name='', occurred_at=None):
    """批量归零 —— 余额直接清成 0 + 置为「已启用」(真 0)。

    ⭐ A1 / A2 / A4 / A7 / A8 全部在这里落地:
      · A1:adjust 流水写 `balance_after` = 0
      · A2:单一 `BEGIN IMMEDIATE` 事务 + 单一连接
      · A4:`occurred_at` = 归零当天(归零是「现在」的动作,不像盘点有基准日)
      · A7:`reason` 强制非空,且原样写进每条流水的 memo
      · A8:归零**就是**启用入口之一(余额 0 = 实盘数 0)

    返回:
        {total, zeroed, skipped, occurred_at, rows: [...]}
        rows 里每一项 = {product_id, product_code, product_name,
                         specification, old_quantity, ledger_id}
    """
    reason = (reason or '').strip()
    if not reason:
        raise ZeroError('归零必须填原因(这批货为什么没了 / 清仓了 / 盘点修正)')

    ids = parse_ids(product_ids)
    if not ids:
        raise ZeroError('没有选中任何商品')

    wid = int(warehouse_id)
    occurred = (occurred_at or _now())[:10]

    conn = _tx_conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        batch = _next_batch_id(conn)

        pending = []
        skipped = 0
        for pid in ids:
            info = _product_info(conn, pid)
            if not info:
                raise ZeroError(f'商品不存在(id={pid})', 404)
            cur = ProductStock.get(wid, pid, conn=conn)
            cur_qty = float(cur['quantity']) if cur else 0.0
            is_tracking = int(cur['is_tracking']) if cur else 0
            # 已经「已启用 + 余额 0」→ 归零是空操作,跳过(**自然幂等**:
            # 同一批点两次,第二次全部命中这里,不会写第二条流水)
            if is_tracking and abs(cur_qty) <= TOL:
                skipped += 1
                continue
            pending.append({'pid': pid, 'info': info, 'cur_qty': cur_qty})

        written = []
        for r in pending:
            pid = r['pid']
            info = r['info']
            delta = -r['cur_qty']
            unit = info.get('base_unit') or '码'
            uniq = f'adjust:zero:{batch}:{pid}'
            memo = (f'归零：{reason} | 原余额 {r["cur_qty"]:g} → 0'
                    f' | 调整 {delta:g}')
            # ── 写流水(先写流水,再动余额;A3:一律普通 INSERT)──
            ledger_id = StockLedger.create(
                wid, 'adjust', uniq, pid, delta, unit,
                order_pk=0, record_id=0,
                raw_quantity=0, raw_unit=unit,
                factor=1, is_reversal=0, posting_id=None,
                operator_id=operator_id, memo=memo,
                occurred_at=occurred, balance_after=0.0,
                conn=conn)
            # ⭐ 直接「设成 0」而不是 add_quantity(delta) ——
            #   浮点累加会留残差(R9 实测 -3.58e-12),set 是精确 0。
            ProductStock.set_quantity(wid, pid, 0.0, conn=conn)
            # ⭐ A8:归零**就是**启用入口之一(余额 0 = 实盘数 0)
            ProductStock.set_tracking(wid, pid, True, conn=conn)
            written.append({
                'product_id': pid,
                'product_code': info.get('product_code') or '',
                'product_name': info.get('product_name') or '',
                'specification': info.get('specification') or '',
                'base_unit': info.get('base_unit') or '',
                'old_quantity': r['cur_qty'],
                'delta': delta,
                'ledger_id': ledger_id,
            })

        conn.execute('COMMIT')
    except Exception:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    return {
        'warehouse_id': wid,
        'total': len(ids),
        'zeroed': len(written),
        'skipped': skipped,
        'occurred_at': occurred,
        'reason': reason,
        'rows': written,
    }


# ── 启用 / 停用(⭐ A8)────────────────────────────────────────────
def set_tracking(warehouse_id, product_id, enable, actual_quantity=None,
                 reason='', operator_id=None, operator_name=''):
    """启用 / 停用库存计算。

    ⭐ **A8 唯一入口** —— 重新启用**只能**走盘点 / 归零。

    · `enable=False`(停用)
        只把 is_tracking 置 0 → 对外显示 0,**内部累计保留**。
        ⚠️ **不写流水**:数量没变,流水是「数量变化」的唯一来源。

    · `enable=True`(重新启用)
        停用期间流水照记,内部累计会继续长。直接置 flag 会让
        「停用期累计」被当成可信数(R13)。所以:
          · 给了 `actual_quantity`(实盘数)→ 写一条 adjust 把余额
            **校准成实盘数**(余额 = 实盘数,**不是**内部累计)← 判据 3 / 5
          · 没给 → 400,提示走**盘点单**或**归零**
        ⚠️ UI 上不提供「直接重新启用」按钮(判据 5)。

    返回 {changed, is_tracking, quantity, internal_total, message, ...}
    """
    wid = int(warehouse_id)
    pid = int(product_id)

    conn = _tx_conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        info = _product_info(conn, pid)
        if not info:
            raise ZeroError(f'商品不存在(id={pid})', 404)
        cur = ProductStock.get(wid, pid, conn=conn)
        cur_qty = float(cur['quantity']) if cur else 0.0
        is_tracking = int(cur['is_tracking']) if cur else 0
        unit = info.get('base_unit') or '码'

        if not enable:
            # ── 停用:只改 flag,内部累计保留,**不写流水** ──
            if not is_tracking:
                conn.execute('COMMIT')
                return {
                    'changed': False,
                    'is_tracking': 0,
                    'quantity': cur_qty,
                    'internal_total': cur_qty,
                    'product_id': pid,
                    'product_code': info.get('product_code') or '',
                    'product_name': info.get('product_name') or '',
                    'specification': info.get('specification') or '',
                    'message': '本来就是停用状态,没改动',
                }
            ProductStock.set_tracking(wid, pid, False, conn=conn)
            conn.execute('COMMIT')
            return {
                'changed': True,
                'is_tracking': 0,
                'quantity': cur_qty,
                'internal_total': cur_qty,
                'product_id': pid,
                'product_code': info.get('product_code') or '',
                'product_name': info.get('product_name') or '',
                'specification': info.get('specification') or '',
                'message': '已停用 —— 对外显示 0,内部累计保留',
            }

        # ── 重新启用(A8)──
        if actual_quantity is None:
            raise ZeroError(
                '重新启用必须走盘点单或归零(余额要按实盘数重算,不能沿用停用期累计)',
                400)
        reason = (reason or '').strip()
        if not reason:
            raise ZeroError('重新启用必须填原因(为什么按这个数重新启用)')
        try:
            actual = float(actual_quantity)
        except (TypeError, ValueError):
            raise ZeroError('实盘数必须是数字')
        if actual < 0:
            raise ZeroError('实盘数不能是负数')

        delta = actual - cur_qty
        changed = True
        ledger_id = None
        if is_tracking and abs(delta) <= TOL:
            # 已启用且余额已经等于实盘数 → 无需改账
            changed = False
        else:
            batch = _next_batch_id(conn)
            uniq = f'adjust:enable:{batch}:{pid}'
            memo = (f'重新启用：{reason} | 原余额 {cur_qty:g} → 实盘 {actual:g}'
                    f' | 调整 {delta:g}')
            ledger_id = StockLedger.create(
                wid, 'adjust', uniq, pid, delta, unit,
                order_pk=0, record_id=0,
                raw_quantity=actual, raw_unit=unit,
                factor=1, is_reversal=0, posting_id=None,
                operator_id=operator_id, memo=memo,
                occurred_at=_now()[:10], balance_after=actual,
                conn=conn)
            ProductStock.set_quantity(wid, pid, actual, conn=conn)
        ProductStock.set_tracking(wid, pid, True, conn=conn)

        conn.execute('COMMIT')
    except Exception:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    return {
        'changed': changed,
        'is_tracking': 1,
        'quantity': actual,
        'internal_total': cur_qty,
        'delta': delta,
        'ledger_id': ledger_id,
        'product_id': pid,
        'product_code': info.get('product_code') or '',
        'product_name': info.get('product_name') or '',
        'specification': info.get('specification') or '',
        'message': ('已重新启用 —— 余额按实盘数重算(不是停用期累计)'
                    if changed else '已启用且余额与实盘数一致,没改动'),
    }


# ── 盘点单内全表归零(7.2)─────────────────────────────────────────
def zero_all_in_count(count_id, operator_id=None):
    """把盘点单内**所有**行的实盘数填 0(**不提交** —— 单据还是 open,可撤销)。

    ⚠️ 这一步**不过账**:填完还要走正常的「提交盘点」才写流水。
       填 0 之后提交(mode=inventory 或 zero 结果一样):
         差额 = 0 − 基准余额 − 期间变动 = −当前内部累计 → 余额归零 ✅

    与 `zero_products` 的分工:
      · `zero_all_in_count` = **填数**(草稿级,可撤销,有单据)
      · `zero_products`      = **过账**(改账级,不可撤销,写流水)
    """
    count = StockCount.get_by_id(count_id)
    if not count:
        raise ZeroError('盘点单不存在', 404)
    if count['status'] != 'open':
        raise ZeroError('盘点单已提交,不能再改', 409)

    items = StockCountItem.list_by_count(count_id)
    pairs = [(int(it['product_id']), 0.0) for it in items]
    if not pairs:
        raise ZeroError('这张盘点单里没有明细行')

    StockCountItem.set_actual_many(count_id, pairs)
    stats = StockCount.refresh_stats(count_id)
    return {
        'count_id': int(count_id),
        'filled': len(pairs),
        'stats': stats,
        'message': f'已把 {len(pairs)} 行的实盘数填成 0 —— 还没过账,提交盘点才生效',
    }
