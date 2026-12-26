# -*- coding: utf-8 -*-
"""入库过账 / 红字冲销 服务层(阶段 3)。

上游口径:
    docs/superpowers/plans/2026-11-15-库存管理-多仓过账.md  §4.2 过账流程 / §3.9 A1~A8
    docs/superpowers/plans/2026-11-16-库存管理-开发计划.md      §阶段 3

为什么单独一个模块:
    过账要跨 **4 张表** 写在**同一个事务**里(stock_postings / stock_ledger /
    product_stock / stock_posting_skips)。HTTP 层(blueprints/stock.py)只该负责
    参数校验 + 返回 JSON,**不该**知道事务怎么开、幂等键怎么拼。
    拆成服务层之后,阶段 5(盘点)/ 阶段 7(归零)可以照抄同一个骨架。

⭐ **A2 事务边界**(上游 §3.9):
    整个过账 = **一个** `BEGIN IMMEDIATE` 事务 + **一个**连接。
    模型层方法一律传 `conn=conn`(传了就不 commit / 不 close)。
    中途任何异常 → `ROLLBACK` → 4 张表全回滚,不留孤儿流水。

⭐ **A3 幂等写入契约**:
    `stock_ledger` 一律**普通 INSERT**。禁用 `INSERT OR REPLACE` / `OR IGNORE` /
    `ON CONFLICT` —— 第 3 条守卫触发器会 RAISE(ABORT)。
    幂等靠「**先查后写**」:写前按 `uniq_key` 查 ledger,查到就跳过。

⭐ **三道幂等防线**(开发计划 3.4):
    ① `uniq_key` 明细行级(`inbound:{record_id}`)—— 正常路径靠它
    ② `BEGIN IMMEDIATE` —— 写锁串行化,两个并发请求不可能同时进临界区
    ③ `UNIQUE(uniq_key)` 兜底 —— 万一撞上,IntegrityError 转成「已过账」跳过

⭐ **A1 / A4 写入契约**:
    · `occurred_at` = **订单头 date**(业务日期),不是系统时间
      → 补录上周的入库单,流水就归到上周;期间汇总也按它切
    · `balance_after` = 本笔记账后该 (仓, SKU) 的余额快照
      → 流水链逐笔可勾稽,`tools/verify_stock_balance.py` 能验

⭐ **过账不改变启用状态**(上游 §4.2):
    `is_tracking=0` 的商品 —— 流水照记、内部累计照加、**对外显示仍是 0**,
    结果里单列 `not_tracking` 清单提示「去盘点 / 归零后生效」。
    ⚠️ 因此 `not_tracking` **不进** `stock_posting_skips`(那是「没入账」的待处理清单),
       它是「已入账但未启用」的提示清单 —— 两者语义完全不同,别混。
"""
import collections
import sqlite3
from dataclasses import dataclass
from datetime import date as _date, timedelta as _timedelta

from models._db import get_db
from models.inventory import (ProductStock, StockLedger, StockPosting,
                               StockPostingSkip)

from blueprints.inventory_engine import (build_product_index, convert_to_base_unit,
                                         get_ypp, norm_unit, parse_aux_rules,
                                         resolve_product,
                                         REASON_BAD_QTY, REASON_NO_CONVERSION,
                                         REASON_NO_PRODUCT)

# 余额容差 —— A1 明令:所有余额比较一律用容差,**禁止 `== 0`**。
# 原因:「支→码」走 36.5/46/92 这类非整系数,逐笔累加与 SUM(ledger) 不严格相等。
TOL = 1e-6

BIZ_INBOUND = 'inbound'
BIZ_OUTBOUND = 'outbound'
BIZ_LOADING = 'loading'

# 2026-11-24 起创建的单据必须过账(按 created_at 判定,不看业务日期 date)。
# 判定放宽为「创建日 >= 生效日」——今天补录的旧日期单同样强制。
POSTING_REQUIRED_FROM = '2026-11-24'


def _is_posting_required(created_at):
    """是否属于强制过账单据。created_at 形如 '2026-11-24 12:39:49'。"""
    if not created_at:
        return False
    return str(created_at).strip().replace('T', ' ')[:10] >= POSTING_REQUIRED_FROM


@dataclass(frozen=True)
class PostingSpec:
    """一种「单据 → 库存」的过账配置(阶段 9)。

    ⭐ **为什么抽这个**:
       入库 / 出货 / 装柜三者的过账逻辑**完全同构** —— 同一套事务边界、
       同一套幂等三道防线、同一套折算引擎、同一套红字冲销。
       真正不同的只有 3 处:
         · `biz_type`     决定幂等键前缀与流水分区
         · 单据表 / 明细表  决定从哪读数据
         · `sign`        +1 = 入库(加库存) / -1 = 出库装柜(减库存)
       抽成配置对象后,三套业务**共用同一份写路径** ——
       改一处三处一起生效,绝不复制第二份实现(复制写路径 = 两套 bug)。

    ⚠️ `order_table` / `record_table` **只从 SPECS 注册表取,绝不接受外部传参** ——
       表名要拼进 SQL 字符串,拼错就是全表扫 + 注入面。
    """
    biz_type: str
    order_table: str
    record_table: str
    label: str
    sign: int          # +1 = 入库(加库存) / -1 = 出库装柜(减库存)


SPEC_INBOUND = PostingSpec(
    biz_type=BIZ_INBOUND, order_table='inbound_orders',
    record_table='inbound_records', label='入库单', sign=+1)
SPEC_OUTBOUND = PostingSpec(
    biz_type=BIZ_OUTBOUND, order_table='shipping_orders',
    record_table='shipping_records', label='出货单', sign=-1)
SPEC_LOADING = PostingSpec(
    biz_type=BIZ_LOADING, order_table='loading_orders',
    record_table='loading_order_records', label='装柜单', sign=-1)

# 白名单注册表 —— get_spec() 只认这里的 key
SPECS = {
    SPEC_INBOUND.biz_type: SPEC_INBOUND,
    SPEC_OUTBOUND.biz_type: SPEC_OUTBOUND,
    SPEC_LOADING.biz_type: SPEC_LOADING,
}


def get_spec(biz_type):
    """按 biz_type 取过账配置。未知类型抛 PostingError(400) —— 不猜、不兜底。"""
    spec = SPECS.get((biz_type or '').strip())
    if spec is None:
        raise PostingError(f'未知的过账类型「{biz_type}」', 400)
    return spec


class PostingError(Exception):
    """带 HTTP 状态码的业务异常(蓝图直接转成 JSON 响应)。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ── 文案(阶段 9 · 按业务类型换动词)────────────────────────────────
def post_message(spec, result):
    """过账结果的一句话摘要。

    ⭐ 入库说「已入账 N 行」,出货/装柜说「已扣减 N 行」。
       `posted_qty` 存的是**绝对值**(本次动了多少量),所以数字不用取负。
    ⚠️ 入库分支的字符串与阶段 3 **逐字一致** —— 入库路径行为零变化。
    """
    verb = '入账' if spec.sign > 0 else '扣减'
    done = '过账' if spec.sign > 0 else '扣减'
    if result.get('already_posted'):
        if result.get('order_reversed'):
            return f'本单已冲销,不能重复{done}'
        return f'本单已{done},没有新增{verb}'
    bits = [f'已{verb} {result["posted_count"]} 行 / {result["posted_qty"]:g}']
    if result.get('skipped_count'):
        bits.append(f'{result["skipped_count"]} 行未{verb}')
    if result.get('not_tracking'):
        bits.append(f'{len(result["not_tracking"])} 个商品未启用库存计算(对外显示 0)')
    return ' · '.join(bits)


def reverse_message(spec, result):
    """冲销结果的一句话摘要。

    ⚠️ `reversed_qty` 原样输出(入库是负数,阶段 3 就是这样显示的)——
       改成绝对值就等于改了入库路径的文案,不做。
       出货/装柜的冲销量天然是正数,读起来也顺。
    """
    before = '过账前' if spec.sign > 0 else '扣减前'
    return (f'已冲销 {result["reversed_count"]} 行 / '
            f'{result["reversed_qty"]:g},余额回到{before}')


# ── 内部工具 ──────────────────────────────────────────────────────
def _tx_conn():
    """开一个「手动管事务」的连接。

    ⚠️ 必须把 `isolation_level` 设成 None:
       Python 的 sqlite3 默认是「隐式事务」模式 —— DML 语句会自动开/提交事务,
       这跟我们要的「显式 BEGIN IMMEDIATE」打架
       (典型报错:cannot start a transaction within a transaction)。
       设成 None 后,Python 不再自己管事务,全部由我们显式 BEGIN / COMMIT / ROLLBACK。
    """
    conn = get_db()
    conn.isolation_level = None
    return conn


def _parse_qty(raw):
    """数量文本 → float。非法 / 非正数返回 None(调用方记 bad_qty)。"""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        qty = float(s)
    except (TypeError, ValueError):
        return None
    # NaN / inf 一律当非法(NaN 传进 SQL 会变成 NULL,比拒绝更糟)
    if qty != qty or qty in (float('inf'), float('-inf')):
        return None
    if qty <= 0:
        return None
    return qty


def _load_ref_data(conn):
    """一次把折算要用的三张表读进内存(算法全部复用 inventory_engine,别重写)。"""
    products = conn.execute(
        'SELECT product_id, product_code, product_name, specification, '
        'base_unit, aux_unit FROM product').fetchall()
    index = build_product_index(products)
    unit_map = collections.defaultdict(list)
    for u in conn.execute(
            'SELECT product_name, spec_keyword, yards_per_piece FROM product_units'):
        unit_map[u['product_name']].append(dict(u))
    piece_map = collections.defaultdict(list)
    for x in conn.execute(
            'SELECT product_name, spec_keyword, units_per_piece, target_unit '
            'FROM piece_conversions'):
        piece_map[x['product_name']].append(dict(x))
    return index, unit_map, piece_map


def _yards_per_piece(product, unit_map):
    """「按码卖」商品每支多少码 —— 与 convert_to_base_unit 同一优先级。

    先取规格级 product_units 的每支码数(经 get_ypp),再退 product.aux_unit
    的「1支=XX码」。非码基商品或无有效换算规则返回 None(前端两列显示「—」)。
    """
    if not product or norm_unit(product.get('base_unit')) != '码':
        return None
    ypp = get_ypp(product.get('product_name') or '',
                  product.get('specification') or '', unit_map)
    if ypp and ypp > TOL:
        return ypp
    f = parse_aux_rules(product.get('aux_unit')).get('支')
    if f and f > TOL:
        return f
    return None


def _uniq_key(spec, record_id):
    """明细行级幂等键。粒度 = 明细行,不是整单 —— 整单粒度没法做「部分过账」。

    ⭐ 前缀带 biz_type → 出货单 #42 与装柜单 #42 **不会撞**
      (`outbound:42` vs `loading:42`),两张表的 record_id 各自独立也没关系。
    """
    return f'{spec.biz_type}:{int(record_id)}'


def _skip_row(rec, reason_code, reason_text):
    """构造一条跳过明细(写库 + 返回前端展示用的形状)。"""
    return {
        'record_id': int(rec['id']),
        'product_name': rec.get('product_name') or '',
        'specification': rec.get('specification') or '',
        'raw_quantity': rec.get('quantity'),
        'raw_unit': rec.get('unit') or '',
        'reason_code': reason_code,
        'reason_text': reason_text,
        # 修好数据后能不能补过账 —— not_tracking 不可补(盘点值已含,补了重复计算)
        'resolvable': reason_code in StockPostingSkip.RESOLVABLE,
    }


# ── 过账 ──────────────────────────────────────────────────────────
def post_order(spec, order_id, operator_id=None, operator_name=''):
    """单据过账(入库 / 出货扣减 / 装柜扣减 —— 三者同构)。

    ⭐ **阶段 9 泛化**:原来是写死入库的 `post_inbound_order()`,
       现在按 `spec` 走同一条写路径 —— 入库 sign=+1,出货/装柜 sign=-1。
       **sign 是唯一的差异点**:
         `base_qty = spec.sign * qty * factor`
       其余(事务边界 / 幂等三防线 / 折算 / balance_after / 跳过清单 /
       未启用提示 / 冲销语义)**一行都不改** → 入库行为零变化。

    闸门:
      ① 订单必须已锁定(is_locked=1)—— 锁了才代表核查完成
      ② 订单的 warehouse_id 必须指向真实存在的仓库

    返回 dict;业务失败抛 PostingError。
    """
    order_id = int(order_id)
    conn = _tx_conn()
    try:
        conn.execute('BEGIN IMMEDIATE')

        order_row = conn.execute(
            f'SELECT * FROM {spec.order_table} WHERE id = ?', (order_id,)).fetchone()
        if not order_row:
            raise PostingError(f'{spec.label}不存在', 404)
        order = dict(order_row)

        # 闸门①:先锁定才能过账(两步流程保持不变)。
        # 2026-11-24 起只加「待过账」提示,不合并按钮、不自动锁定。
        if not order.get('is_locked'):
            raise PostingError('请先核查并锁定该订单,再执行过账', 409)

        # 闸门②:仓库必须有效(FK 只当兜底,应用层要给出人话)
        wid = int(order.get('warehouse_id') or 1)
        wh_row = conn.execute('SELECT * FROM warehouses WHERE id = ?', (wid,)).fetchone()
        if not wh_row:
            raise PostingError(f'仓库不存在(id={wid}),无法过账', 400)
        warehouse = dict(wh_row)

        # A4:业务日期取订单头 date —— 补录上周的单,流水就归上周
        occurred_at = (order.get('date') or '').strip()
        if not occurred_at:
            raise PostingError(f'{spec.label}缺少业务日期,无法过账(流水需要 occurred_at)', 400)

        records = [dict(r) for r in conn.execute(
            f'SELECT id, product_name, specification, quantity, unit, remark, sort_order '
            f'FROM {spec.record_table} WHERE order_pk = ? ORDER BY sort_order ASC, id ASC',
            (order_id,)).fetchall()]
        if not records:
            raise PostingError(f'该{spec.label}没有明细行,无法过账', 400)

        index, unit_map, piece_map = _load_ref_data(conn)

        # ── 计划阶段:只读决策,不写任何东西 ───────────────────────
        # 为什么拆两段:「这一行能不能入账」和「入账」是两件事,
        # 拆开后才能在**知道有没有东西可写**之后再决定要不要建批次
        # (纯幂等空转不该留下一个 posted_count=0 的僵尸批次 —— 那会让 A6 解锁守卫误判)。
        plan = []
        for rec in records:
            rid = int(rec['id'])
            uniq_key = _uniq_key(spec, rid)

            # ── 防线①:先查后写(已过账的行直接跳过,不重复入账)────────
            existing = StockLedger.get_by_uniq_key(uniq_key, conn=conn)
            if existing:
                plan.append({'rec': rec, 'kind': 'already', 'existing': existing})
                continue

            # ── 匹配 SKU ──────────────────────────────────────────
            product, how = resolve_product(
                rec.get('product_name'), rec.get('specification'), None, index)
            if product is None:
                plan.append({
                    'rec': rec, 'kind': 'skip',
                    'reason_code': REASON_NO_PRODUCT,
                    'reason_text': f'product 表匹配不到「{rec.get("product_name") or ""}」'
                                   f'/{rec.get("specification") or ""}这个品',
                })
                continue

            # ── 数量校验 ─────────────────────────────────────────
            qty = _parse_qty(rec.get('quantity'))
            if qty is None:
                plan.append({
                    'rec': rec, 'kind': 'skip',
                    'reason_code': REASON_BAD_QTY,
                    'reason_text': f'数量「{rec.get("quantity") or ""}」不是正数',
                })
                continue

            # ── 折算到基本单位(算法复用 inventory_engine)──────────
            ok, factor, reason_code, reason_text = convert_to_base_unit(
                qty, rec.get('unit'), product, unit_map, piece_map)
            if not ok:
                plan.append({'rec': rec, 'kind': 'skip',
                             'reason_code': reason_code, 'reason_text': reason_text})
                continue
            if not factor or factor <= TOL:
                # 0 系数会把库存清零 —— 当「无规则」处理(与引擎「0 视为无规则」口径一致)
                plan.append({
                    'rec': rec, 'kind': 'skip',
                    'reason_code': REASON_NO_CONVERSION,
                    'reason_text': '折算系数为 0,视为无换算规则',
                })
                continue

            plan.append({
                'rec': rec, 'kind': 'post',
                'product': product, 'how': how, 'qty': qty, 'factor': factor,
                # ⭐ sign 是入库 / 出货装柜的唯一差异点:
                #    入库 +1(加库存),出货装柜 -1(减库存)。
                'base_qty': spec.sign * qty * factor,
                'base_unit': norm_unit(product.get('base_unit')),
            })

        to_post = [p for p in plan if p['kind'] == 'post']
        to_skip = [p for p in plan if p['kind'] == 'skip']
        to_already = [p for p in plan if p['kind'] == 'already']

        # ⭐⭐ 2026-12-22 口径变更(用户拍板):「有缺失就不能过账,必须先改正」
        #   三页统一 / 整单拦截 / 历史跳过行一并拦。
        #   旧行为:把失败行写进 stock_posting_skips、其余照常过账(部分过账)。
        #   新行为:计划阶段一旦发现任何一行匹配不到 SKU / 数量非法 / 缺换算规则,
        #   整单拒绝 —— 一行库存都不动、不建批次、也不写 skip 待办。
        #   为什么放在这里:此阶段还是**只读决策**(事务已 BEGIN IMMEDIATE 但尚未写任何表),
        #   抛 PostingError → 统一 except ROLLBACK → 零副作用。放在 mark_resolved 之前
        #   还保证历史 skip 记录不被误标 resolved(那会让「改对了再过账」丢掉待办)。
        #   用户改对源头(单位 / 商品资料)后重新点过账,to_skip 清空即可一次全过账。
        if to_skip:
            details = '；'.join(
                f'第{idx}行「{p["rec"].get("product_name") or ""}'
                f'/{p["rec"].get("specification") or ""}」'
                f'{p["rec"].get("quantity") or ""}{p["rec"].get("unit") or ""}: '
                f'{p["reason_text"]}'
                for idx, p in enumerate(to_skip, 1))
            verb = '入账' if spec.sign > 0 else '扣减'
            raise PostingError(
                f'本单有 {len(to_skip)} 行缺失，必须先改正才能{verb}（本次未动库存）：{details}',
                409)

        already = [{
            'record_id': int(p['rec']['id']),
            'product_name': p['rec'].get('product_name') or '',
            'specification': p['rec'].get('specification') or '',
            'quantity': float(p['existing']['quantity']),
            'unit': p['existing']['unit'],
        } for p in to_already]

        # 本单已被冲销过的行(正向 uniq_key 仍在原流水里占着 → 不能再正向过账)
        reversed_keys = {r['uniq_key'] for r in conn.execute(
            'SELECT uniq_key FROM stock_ledger WHERE biz_type = ? AND order_pk = ? '
            'AND is_reversal = 1', (spec.biz_type, order_id)).fetchall()}
        order_reversed = any(
            f'{_uniq_key(spec, int(p["rec"]["id"]))}:rev' in reversed_keys
            for p in to_already)

        # ── 纯幂等空转:一笔新的都没有 → **不建批次** ──────────────
        # ⚠️ 为什么要特意不建:一个 posted_count=0 的空批次 status='posted',
        #    A6 解锁守卫若拿「批次状态」当判据,就会把「其实没入账」误判成「已过账」
        #    → 冲销之后仍然解不了锁(实测踩到)。批次语义应是「一次真正入账的动作」。
        if not to_post and not to_skip:
            conn.execute('COMMIT')
            return {
                'posting_id': None,
                'warehouse': warehouse,
                'occurred_at': occurred_at,
                'label': spec.label,
                'sign': spec.sign,
                'posted_count': 0,
                'posted_qty': 0.0,
                'posted': [],
                'skipped_count': 0,
                'skipped': [],
                'not_tracking': [],
                'already_posted_count': len(already),
                'already_posted': already,
                'order_reversed': order_reversed,
                'already_posted': bool(already),
            }

        # 本次过账要重新评估所有行 → 上一批的未解决跳过记录先标「已解决」,
        # 仍然失败的行会重新插一条新的未解决记录(避免同一行出现两条待办)。
        record_ids = [int(r['id']) for r in records]
        # ⚠️ 2026-11-28:必须带 biz_type —— 三类订单 id 会撞,
        #    只按 order_pk 回写会把同 id 的其它业务待办误销。
        StockPostingSkip.mark_resolved_by_record(
            spec.biz_type, order_id, record_ids, conn=conn)

        posting_id = StockPosting.create(
            spec.biz_type, order_id, wid,
            operator_id=operator_id, operator_name=operator_name, conn=conn)

        posted, skipped, not_tracking = [], [], []
        posted_qty = 0.0

        # ── 写入阶段 ──────────────────────────────────────────
        for p in to_post:
            rec = p['rec']
            rid = int(rec['id'])
            uniq_key = _uniq_key(spec, rid)
            product = p['product']
            base_qty = p['base_qty']
            base_unit = p['base_unit']
            pid = int(product['product_id'])

            # ── 算 balance_after(本笔之后的余额)──────────────────
            cur = ProductStock.get(wid, pid, conn=conn)
            cur_qty = float(cur['quantity']) if cur else 0.0
            balance_after = cur_qty + base_qty

            # ── 写流水(先写流水,再动余额)────────────────────────
            # 顺序很重要:流水 INSERT 失败(uniq_key 撞车)时,余额还没动,
            # 跳过这一行不会留下「余额加了、流水没写」的脏账。
            try:
                StockLedger.create(
                    wid, spec.biz_type, uniq_key, pid, base_qty, base_unit,
                    order_pk=order_id, record_id=rid,
                    raw_quantity=p['qty'], raw_unit=rec.get('unit') or '',
                    factor=p['factor'],
                    is_reversal=0, posting_id=posting_id, operator_id=operator_id,
                    memo='', occurred_at=occurred_at, balance_after=balance_after,
                    conn=conn)
            except sqlite3.IntegrityError:
                # ── 防线③:UNIQUE 兜底 ──────────────────────────
                # 撞的若是 uniq_key(并发重复提交 / 已被别的批次写过)→ 当「已过账」跳过;
                # 撞的若是别的完整性错误(外键等)→ 不是幂等问题,必须整体回滚。
                if StockLedger.get_by_uniq_key(uniq_key, conn=conn):
                    already.append({
                        'record_id': rid,
                        'product_name': rec.get('product_name') or '',
                        'specification': rec.get('specification') or '',
                        'quantity': base_qty, 'unit': base_unit,
                    })
                    continue
                raise

            # ── 更新内部累计(不改 is_tracking)────────────────────
            row = ProductStock.add_quantity(wid, pid, base_qty, conn=conn)

            posted.append({
                'record_id': rid,
                'product_id': pid,
                'product_name': product.get('product_name') or '',
                'specification': product.get('specification') or '',
                'raw_quantity': p['qty'],
                'raw_unit': rec.get('unit') or '',
                'quantity': base_qty,
                'unit': base_unit,
                'factor': p['factor'],
                # ⭐ 阶段 9 · D1 对冲:把「扣减前 / 扣减后」的余额带给前端,
                #    用户在弹框里点确认之前就能看见这单扣完还剩多少。
                #    balance_before 是**本行落账前**的运行余额
                #    (同一单里同一 SKU 出现多次时,第二行看到的是扣过第一行后的值)。
                'balance_before': cur_qty,
                'balance_after': float(row['quantity']),
                'match_rule': p['how'],
            })
            # posted_qty 存**绝对值**(本次动了多少量),符号由流水 quantity 承载 ——
            # 入库全是正数,行为与阶段 3 完全一致;出货/装柜则读作「扣了多少」。
            posted_qty += abs(base_qty)

            # 未启用:流水照记、内部累计照加,**对外显示仍是 0** → 单列提示清单
            if not row.get('is_tracking'):
                not_tracking.append({
                    'record_id': rid,
                    'product_id': pid,
                    'product_name': product.get('product_name') or '',
                    'specification': product.get('specification') or '',
                    'quantity': base_qty,
                    'unit': base_unit,
                    'internal_total': float(row['quantity']),
                })

        # 写跳过清单(待处理)
        for p in to_skip:
            rec = p['rec']
            StockPostingSkip.create(
                posting_id, order_id, int(rec['id']),
                rec.get('product_name') or '', rec.get('specification') or '',
                rec.get('quantity'), rec.get('unit') or '',
                p['reason_code'], p['reason_text'], conn=conn)

        StockPosting.update_stats(
            posting_id,
            posted_count=len(posted),
            posted_qty=posted_qty,
            skipped_count=len(to_skip),
            note=_posting_note(spec, len(posted), len(to_skip), len(already)),
            conn=conn)

        conn.execute('COMMIT')
    except Exception:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()

    skipped = [_skip_row(p['rec'], p['reason_code'], p['reason_text']) for p in to_skip]
    return {
        'posting_id': posting_id,
        'warehouse': warehouse,
        'occurred_at': occurred_at,
        # ⭐ 阶段 9:把业务标签与符号带给 HTTP 层,让它能生成正确的动词文案
        #    (入库说「已入账」,出货/装柜说「已扣减」)
        'label': spec.label,
        'sign': spec.sign,
        'posted_count': len(posted),
        'posted_qty': posted_qty,
        'posted': posted,
        'skipped_count': len(skipped),
        'skipped': skipped,
        'not_tracking': not_tracking,
        'already_posted_count': len(already),
        'already_posted': already,
        'order_reversed': order_reversed,
        # 「本单已过账」= 这次一笔新的都没入账(重复点击 / 补过账时全是老行)
        'already_posted': len(posted) == 0 and len(already) > 0,
    }


def post_inbound_order(order_id, operator_id=None, operator_name=''):
    """入库单过账(阶段 3 的原入口,保持不变)。

    ⭐ 阶段 9 把它降级成 `post_order(SPEC_INBOUND, ...)` 的薄包装 ——
      **行为与阶段 3 逐字节一致**(sign=+1 → base_qty 与原来一样)。
      保留这个函数名是为了让既有测试与既有调用点**一行都不用改**。
    """
    return post_order(SPEC_INBOUND, order_id, operator_id=operator_id,
                      operator_name=operator_name)


def _posting_note(spec, posted_n, skipped_n, already_n):
    """批次备注 —— 一行话说明这次过账干了啥。

    ⭐ 入库说「入账 N 行」,出货/装柜说「扣减 N 行」——
      这段话会写进 `stock_postings.note`,以后翻批次记录看得懂。
      入库路径的字符串与阶段 3 **完全一致**(verb='入账')。
    """
    verb = '入账' if spec.sign > 0 else '扣减'
    parts = [f'{verb} {posted_n} 行']
    if already_n:
        parts.append(f'跳过已过账 {already_n} 行')
    if skipped_n:
        parts.append(f'待处理 {skipped_n} 行')
    return ' · '.join(parts)


# ── 红字冲销 ──────────────────────────────────────────────────────
def reverse_order(spec, order_id, operator_id=None, operator_name='',
                  only_records=None):
    """红字冲销一次过账(入库 / 出货扣减 / 装柜扣减 —— 三者同构)。

    ⚠️ **红字冲销,不删不改**:原流水一行不动,新写一条 quantity 取负的流水,
       `uniq_key` 加 `:rev` 后缀。原记录永远留着(审计链完整)。
    ⚠️ **冲销过的行不能再正向过账** —— 正向 uniq_key 仍被原流水占着
       (UNIQUE 约束 + 先查后写都会挡住),这是有意设计:改单据请改源头再重新建单。

    ⭐ **符号无关**:冲销量 = `-原流水.quantity`。
       入库原流水是正数 → 冲销是负数(库存退回来);
       出货/装柜原流水是负数 → 冲销是正数(库存也退回来)。
       同一段代码天然正确,**不需要按 sign 分支**。

    ⭐ 2026-12-16 **部分冲销**:默认只冲「当前还没被冲销」的正向流水
       (按 `uniq_key:rev` 是否存在的逐行判据,与 has_live/A6 守卫同口径)。
       - 6 行里 5 行已冲 → 本次只冲剩余 1 行,已冲的 5 行一动不动。
       - 全部冲平后按钮消失、再点 409(没有可冲行)。
       - 批次状态:本单**全部冲平**才标 reversed;仍有未冲行则保持 posted。
     已冲行天然被 `:rev` UNIQUE 键挡住,即使调用方误传也不会重复冲。
     `only_records` 保留给将来「指定行冲销」,当前所有调用方不传。
    """
    order_id = int(order_id)
    conn = _tx_conn()
    try:
        conn.execute('BEGIN IMMEDIATE')

        order_row = conn.execute(
            f'SELECT * FROM {spec.order_table} WHERE id = ?', (order_id,)).fetchone()
        if not order_row:
            raise PostingError(f'{spec.label}不存在', 404)
        order = dict(order_row)
        wid = int(order.get('warehouse_id') or 1)

        originals = [dict(r) for r in conn.execute(
            "SELECT * FROM stock_ledger WHERE biz_type = ? AND order_pk = ? "
            'AND is_reversal = 0 ORDER BY id ASC',
            (spec.biz_type, order_id)).fetchall()]
        if not originals:
            raise PostingError(f'该{spec.label}没有可冲销的过账流水', 409)

        # ⭐ 2026-12-16 部分冲销:只挑「当前还没被冲销」的正向流水。
        #   判据 = 正向 uniq_key 的 :rev 是否已存在(与 has_live/item.is_reversed 同口径)。
        #   已冲行即使被误传进 only_records 也会被这里滤掉 → 天然防重复冲销。
        existing_rev_keys = {r[0] for r in conn.execute(
            "SELECT uniq_key FROM stock_ledger WHERE biz_type = ? AND order_pk = ? "
            'AND is_reversal = 1', (spec.biz_type, order_id)).fetchall()}
        to_reverse = [o for o in originals
                      if f"{o['uniq_key']}:rev" not in existing_rev_keys]
        if only_records is not None:
            wanted = {int(x) for x in only_records}
            to_reverse = [o for o in to_reverse if int(o['record_id']) in wanted]
        if not to_reverse:
            raise PostingError(f'该{spec.label}没有可冲销的流水'
                               '(已全部冲销或所选行均已冲销)', 409)

        occurred_at = (order.get('date') or '').strip()
        reversed_rows = []
        reversed_qty = 0.0
        not_tracking = []

        for orig in to_reverse:
            rev_key = f"{orig['uniq_key']}:rev"
            qty = -float(orig['quantity'])
            pid = int(orig['product_id'])
            cur = ProductStock.get(wid, pid, conn=conn)
            cur_qty = float(cur['quantity']) if cur else 0.0
            balance_after = cur_qty + qty

            try:
                StockLedger.create(
                    wid, spec.biz_type, rev_key, pid, qty, orig['unit'],
                    order_pk=order_id, record_id=int(orig['record_id'] or 0),
                    raw_quantity=-float(orig['raw_quantity'] or 0),
                    raw_unit=orig['raw_unit'] or '',
                    factor=float(orig['factor'] or 1),
                    is_reversal=1, posting_id=orig['posting_id'],
                    operator_id=operator_id,
                    memo=f"红字冲销 {orig['uniq_key']}",
                    occurred_at=occurred_at or orig['occurred_at'] or '',
                    balance_after=balance_after,
                    conn=conn)
            except sqlite3.IntegrityError:
                if StockLedger.get_by_uniq_key(rev_key, conn=conn):
                    continue
                raise

            row = ProductStock.add_quantity(wid, pid, qty, conn=conn)
            reversed_rows.append({
                'record_id': int(orig['record_id'] or 0),
                'product_id': pid,
                'quantity': qty,
                'unit': orig['unit'],
                'balance_after': float(row['quantity']),
            })
            reversed_qty += qty
            if not row.get('is_tracking'):
                not_tracking.append({
                    'product_id': pid,
                    'quantity': qty,
                    'unit': orig['unit'],
                    'internal_total': float(row['quantity']),
                })

        # ⭐ 2026-12-16 批次状态:本单**全部冲平**才标 reversed。
        #   部分冲销(仍有未冲行)时保持 posted —— 否则会出现「徽章已冲销、
        #   却还有可冲行」的矛盾,也与 can_reverse/has_live 口径打架。
        #   判据:本次冲完后,是否每条正向流水都有 :rev(含本次刚写的)。
        now_rev_keys = {r[0] for r in conn.execute(
            "SELECT uniq_key FROM stock_ledger WHERE biz_type = ? AND order_pk = ? "
            'AND is_reversal = 1', (spec.biz_type, order_id)).fetchall()}
        all_flat = all(f"{o['uniq_key']}:rev" in now_rev_keys for o in originals)

        posting_ids = []
        if all_flat:
            # 标**全部** 'posted' 批次,不只是挂了流水的那些 ——
            # 「补过账」会留下多个批次,漏标会让 A6 解锁守卫继续拦着。
            for p in conn.execute(
                    "SELECT id FROM stock_postings WHERE biz_type = ? AND order_pk = ? "
                    "AND status = 'posted' ORDER BY id ASC",
                    (spec.biz_type, order_id)).fetchall():
                posting_ids.append(int(p['id']))
                StockPosting.mark_reversed(int(p['id']), conn=conn)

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
        'label': spec.label,
        'sign': spec.sign,
        'reversed_count': len(reversed_rows),
        'reversed_qty': reversed_qty,
        'reversed': reversed_rows,
        'not_tracking': not_tracking,
        'posting_ids': posting_ids,
        # 2026-12-16:本次是否已把整单冲平(全部正向流水都有 :rev)。
        'all_flat': bool(all_flat),
    }


def reverse_inbound_order(order_id, operator_id=None, operator_name=''):
    """入库单红字冲销(阶段 3 的原入口,保持不变)。

    ⭐ 阶段 9 把它降级成 `reverse_order(SPEC_INBOUND, ...)` 的薄包装 ——
      冲销量 = `-原流水.quantity`,入库原流水是正数 → 冲销是负数,
      与阶段 3 **逐字节一致**。
    """
    return reverse_order(SPEC_INBOUND, order_id, operator_id=operator_id,
                         operator_name=operator_name)


# ── 过账状态查询 ──────────────────────────────────────────────────
def has_live_posting(biz_type, order_pk):
    """该单是否还有「**没被冲销**」的入账流水 —— A6 解锁守卫的判据。

    ⭐ **判据是流水,不是批次状态**(2026-11-17 实测踩坑):
    上游原文写的是「查 stock_postings,存在非冲销的 posted 批次 → 403」,
    但「重复点过账」会留下**空的**批次记录 →
    拿批次状态当判据,会把「其实一笔都没入账」误判成「已过账」,
    结果是**冲销之后仍然解不了锁**。
    流水才是「库存真的记了这笔账」的证据:
    有一行正向流水、且没有对应的 `:rev` 冲销流水 → 才算「还欠一笔」。

    返回 bool。
    """
    conn = _tx_conn()
    try:
        live = conn.execute(
            'SELECT uniq_key FROM stock_ledger WHERE biz_type = ? AND order_pk = ? '
            'AND is_reversal = 0', (biz_type, int(order_pk))).fetchall()
        if not live:
            return False
        revs = {r[0] for r in conn.execute(
            'SELECT uniq_key FROM stock_ledger WHERE biz_type = ? AND order_pk = ? '
            'AND is_reversal = 1', (biz_type, int(order_pk))).fetchall()}
        for r in live:
            if f'{r[0]}:rev' not in revs:
                return True
        return False
    finally:
        conn.close()


def find_cross_doc_hint(spec, order, wanted_pids, index, conn, window_days=7):
    """跨单重叠提示(阶段 9 · 9.6b / D4)—— 纯只读,不建表、不写库、不改单据。

    出货单与装柜单**都是出库**,同一批货可能两边各记一次 → 库存被扣两遍。
    用户拍板「两个都扣、不做单据关联」,所以这里**不拦、不改账**,只把
    「本单这些 SKU 在对方单据里也出现了」摆到弹框上,由用户自己判断。

    判据(三条同时满足才算重叠):
      ① 同仓库            —— 跨仓不比
      ② 日期 ±window_days —— 同批货不会隔太久;过宽会把无关单全捞进来
      ③ 同一个 product_id —— 复用 resolve_product,不靠自由文本硬比

    ⚠️ 只提示,不影响 can_post / 过账结果 —— 这是「提醒」不是「守卫」。
    """
    if spec.biz_type not in (BIZ_OUTBOUND, BIZ_LOADING):
        return {'enabled': False}
    wanted = set(int(p) for p in (wanted_pids or []))
    other = SPECS[BIZ_LOADING if spec.biz_type == BIZ_OUTBOUND else BIZ_OUTBOUND]
    if not wanted:
        return {'enabled': True, 'docs': [], 'sku_count': 0,
                'other_label': other.label, 'window_days': window_days}

    wid = int(order.get('warehouse_id') or 1)
    base_date = (order.get('date') or '').strip()
    try:
        d0 = _date.fromisoformat(base_date)
        lo, hi = (d0 - _timedelta(days=window_days)).isoformat(), \
                 (d0 + _timedelta(days=window_days)).isoformat()
    except (ValueError, TypeError):
        return {'enabled': True, 'docs': [], 'sku_count': 0,
                'other_label': other.label, 'window_days': window_days,
                'note': '订单日期缺失或格式异常,跳过跨单比对'}

    rows = conn.execute(
        f'SELECT o.id AS order_id, o.date, o.customer, o.order_num, '
        f'       r.product_name, r.specification, r.quantity, r.unit '
        f'FROM {other.order_table} o '
        f'JOIN {other.record_table} r ON r.order_pk = o.id '
        f'WHERE o.warehouse_id = ? AND o.date BETWEEN ? AND ? AND o.id != ? '
        f'ORDER BY o.date DESC, o.id DESC, r.sort_order ASC, r.id ASC',
        (wid, lo, hi, int(order.get('id') or 0))).fetchall()

    groups = collections.OrderedDict()
    for r in rows:
        product, _how = resolve_product(
            r['product_name'], r['specification'], None, index)
        if product is None or int(product['product_id']) not in wanted:
            continue
        oid = int(r['order_id'])
        g = groups.get(oid)
        if g is None:
            g = groups[oid] = {
                'order_id': oid, 'date': r['date'] or '',
                'customer': r['customer'] or '', 'order_num': r['order_num'] or '',
                'items': [],
            }
        g['items'].append({
            'product_id': int(product['product_id']),
            'product_name': r['product_name'] or '',
            'specification': r['specification'] or '',
            'raw_quantity': r['quantity'], 'raw_unit': r['unit'] or '',
        })

    if not groups:
        return {'enabled': True, 'docs': [], 'sku_count': 0,
                'other_label': other.label, 'window_days': window_days}

    # 对方这些单据里,命中 SKU 是否已有「未冲销」的流水 —— 已扣过还再扣 = 真重复
    oids = sorted(groups)
    marks = ','.join(['?'] * len(oids))
    led = conn.execute(
        f'SELECT order_pk, product_id, uniq_key, is_reversal '
        f'FROM stock_ledger WHERE biz_type = ? AND order_pk IN ({marks})',
        [other.biz_type] + oids).fetchall()
    rev_keys = {r['uniq_key'] for r in led if r['is_reversal']}
    live_pids = collections.defaultdict(set)
    reversed_pids = collections.defaultdict(set)
    for r in led:
        pid = int(r['product_id'] or 0)
        if r['is_reversal']:
            reversed_pids[int(r['order_pk'])].add(pid)
        elif (r['uniq_key'] + ':rev') not in rev_keys:
            live_pids[int(r['order_pk'])].add(pid)

    docs = []
    all_pids = set()
    for oid in oids:
        g = groups[oid]
        posted, reversed_here = set(), set()
        for it in g['items']:
            pid = it['product_id']
            all_pids.add(pid)
            it['posted'] = pid in live_pids.get(oid, set())
            it['reversed'] = pid in reversed_pids.get(oid, set())
            if it['posted']:
                posted.add(pid)
            if it['reversed']:
                reversed_here.add(pid)
        # 一行可能重复命中同一 SKU(不同明细行),按 pid 去重展示
        seen = set()
        uniq_items = []
        for it in g['items']:
            if it['product_id'] in seen:
                continue
            seen.add(it['product_id'])
            uniq_items.append(it)
        g['items'] = uniq_items
        g['posted_count'] = len(posted)
        g['reversed_count'] = len(reversed_here)
        g['already_posted'] = bool(posted)
        docs.append(g)

    return {'enabled': True, 'docs': docs, 'sku_count': len(all_pids),
            'other_label': other.label, 'window_days': window_days}


def get_stock_status(order_id, spec=None):
    """某单据的过账状态:已过账 / 跳过清单 / 未启用提示 / 能否过账 / **当前余额**。

    ⭐ 阶段 9:`spec` 默认入库(既有调用点一行不用改);
       出货 / 装柜传 SPEC_OUTBOUND / SPEC_LOADING 即可复用同一份逻辑。

    ⭐ **每行带余额**(阶段 9 · D1 对冲):
       扣减弹框要在用户点确认之前就显示「这个 SKU 现在有多少、扣完还剩多少」,
       否则用户没法判断这单扣得对不对(尤其出货与装柜都扣、可能重叠的场景)。
       余额只查一次(product_stock 批量 IN 查询),**不做 N+1**。
    """
    spec = spec or SPEC_INBOUND
    order_id = int(order_id)
    conn = _tx_conn()
    try:
        order_row = conn.execute(
            f'SELECT * FROM {spec.order_table} WHERE id = ?', (order_id,)).fetchone()
        if not order_row:
            raise PostingError(f'{spec.label}不存在', 404)
        order = dict(order_row)
        required = _is_posting_required(order.get('created_at'))
        wid = int(order.get('warehouse_id') or 1)
        # 阶段 4:弹框要显示仓库名(不只是 id)
        wh_row = conn.execute(
            'SELECT id, code, name, is_default FROM warehouses WHERE id = ?', (wid,)
        ).fetchone()

        records = [dict(r) for r in conn.execute(
            f'SELECT id, product_name, specification, quantity, unit '
            f'FROM {spec.record_table} WHERE order_pk = ? ORDER BY sort_order ASC, id ASC',
            (order_id,)).fetchall()]

        postings = [dict(r) for r in conn.execute(
            'SELECT * FROM stock_postings WHERE biz_type = ? AND order_pk = ? ORDER BY id ASC',
            (spec.biz_type, order_id)).fetchall()]
        # ⚠️ 2026-11-28:三类订单表 id 各自独立自增(出货单 #58 与装柜单 #58
        #    是两张完全不同的单),而 skips 表没有 biz_type —— 只按 order_pk 查
        #    会把别的业务的跳过行算到本单头上,还会被补过账误销(实测串单)。
        #    批次表已有 biz_type,且 posting_id 是 NOT NULL + FK → JOIN 过来
        #    是业务类型的唯一真相,不必给 skips 加冗余列、不必做 DDL 迁移。
        skips = [dict(r) for r in conn.execute(
            'SELECT s.* FROM stock_posting_skips s '
            'JOIN stock_postings p ON p.id = s.posting_id '
            'WHERE p.biz_type = ? AND s.order_pk = ? ORDER BY s.id ASC',
            (spec.biz_type, order_id)).fetchall()]

        posted_keys = {}
        posted_rows = []
        for r in conn.execute(
                "SELECT record_id, uniq_key, product_id, quantity, unit, is_reversal "
                'FROM stock_ledger WHERE biz_type = ? AND order_pk = ? AND is_reversal = 0',
                (spec.biz_type, order_id)).fetchall():
            posted_keys[int(r['record_id'])] = dict(r)
            posted_rows.append(dict(r))

        # ⭐ 2026-12-16:每行是否已冲销 —— 冲销是「追加 :rev 流水、正向流水仍在」,
        #   仅凭 state='posted' 会把已冲销行也算成「可冲销」。弹框必须逐行区分,
        #   否则部分冲销的单会显示「已扣减 6 行」(实际 5 行已冲),误导用户点必然 409 的确认。
        #   判据与下方 has_live / A6 守卫同口径:正向 uniq_key 有对应 :rev → 已冲销。
        rev_keys = {r[0] for r in conn.execute(
            'SELECT uniq_key FROM stock_ledger WHERE biz_type = ? AND order_pk = ? '
            'AND is_reversal = 1', (spec.biz_type, order_id)).fetchall()}

        skip_by_record = {}
        for s in skips:
            if not s.get('resolved'):
                skip_by_record[int(s['record_id'])] = s

        # ── D1:批量取本单涉及的 SKU 与其当前余额 ────────────────
        # 只查一次索引 + 一次 IN 查询,不做 N+1(明细可能几十行)。
        index, unit_map, piece_map = _load_ref_data(conn)
        rec_product = {}
        rec_planned = {}
        rec_planned_error = {}
        for rec in records:
            product, _how = resolve_product(
                rec.get('product_name'), rec.get('specification'), None, index)
            rec_product[int(rec['id'])] = product
            # ⭐ **预演本单将要扣/加多少**(D1:让弹框显示「扣减后余额」)
            #   用的是**和真正过账完全同一个折算函数**,所以预估就是实算。
            #   折算失败 → None(那一行过账时会被跳过,前端显示「折算不了」)。
            planned = None
            plan_error = None
            if product is None:
                plan_error = (f'匹配不到商品「{rec.get("product_name") or ""}」'
                              f'/{rec.get("specification") or ""}')
            else:
                q = _parse_qty(rec.get('quantity'))
                if q is None:
                    plan_error = f'数量「{rec.get("quantity") or ""}」不是正数'
                else:
                    ok, factor, rc, rt = convert_to_base_unit(
                        q, rec.get('unit'), product, unit_map, piece_map)
                    if ok and factor and factor > TOL:
                        planned = {
                            'qty': spec.sign * q * factor,
                            'unit': norm_unit(product.get('base_unit')),
                            'raw_qty': q,
                            'raw_unit': rec.get('unit') or '',
                        }
                    elif not ok:
                        plan_error = rt or rc or '折算失败'
                    else:
                        plan_error = '折算系数为 0,视为无换算规则'
            rec_planned[int(rec['id'])] = planned
            # ⭐ 2026-12-22:折算失败原因必须带出来 ——
            #   以前只把成功结果放进 rec_planned、失败原因(_rc/_rt)直接丢掉,
            #   前端余额对账表又只渲染 planned_qty 非空的行 → 折算失败的明细
            #   在弹框里**彻底消失**(实测 TD-2026-12-21-012:3 条明细只看到 2 条)。
            #   带出原因后,前端能把这类行单独列出来,用户一眼看到「哪一行为什么扣不了」。
            rec_planned_error[int(rec['id'])] = plan_error
        wanted_pids = sorted({int(p['product_id']) for p in rec_product.values()
                              if p is not None})
        stock_by_pid = {}
        if wanted_pids:
            marks = ','.join(['?'] * len(wanted_pids))
            for r in conn.execute(
                    'SELECT product_id, quantity, is_tracking FROM product_stock '
                    f'WHERE warehouse_id = ? AND product_id IN ({marks})',
                    [wid] + wanted_pids).fetchall():
                stock_by_pid[int(r['product_id'])] = {
                    'internal': float(r['quantity'] or 0),
                    'tracking': int(r['is_tracking'] or 0),
                }

        items = []
        posted_n = skipped_n = pending_n = 0
        blocking_n = 0  # 2026-12-22:缺换算规则/匹配不到/数量非法 → 整单拦截
        for rec in records:
            rid = int(rec['id'])
            led = posted_keys.get(rid)
            sk = skip_by_record.get(rid)
            if led:
                state = 'posted'
                posted_n += 1
            elif sk:
                state = 'skipped'
                skipped_n += 1
            else:
                state = 'pending'
                pending_n += 1
            product = rec_product.get(rid)
            pid = int(product['product_id']) if product else None
            st = stock_by_pid.get(pid) if pid else None
            internal = st['internal'] if st else 0.0
            tracking = st['tracking'] if st else 0
            planned = rec_planned.get(rid)
            planned_error = rec_planned_error.get(rid)
            balance = internal if tracking else 0.0
            # 2026-12-22:已过账行 planned_error 会在下面清掉(它入过账,不算缺失);
            # 只有没入账的行(含历史跳过行)才算阻断 —— 与 post_order 的 to_skip 同口径。
            if not led and planned_error:
                blocking_n += 1
            if led:
                # ⚠️ **已扣减的行不做「再扣一次」的预估**(2026-11-21 浏览器实测发现):
                #   幂等会挡住重复扣减 → 真实余额**不会再变**。
                #   若照样算一遍,弹框会显示一个永远达不到的「扣后余额」
                #   (实测:当前余额 -99,预估扣后 -199,实际再点余额纹丝不动)。
                #   已扣减行 → planned_qty=None(前端改显示**已扣减量**),
                #              balance_after=当前余额(反正已经扣完了)。
                planned = None
                planned_error = None  # 已过账行不显示「折算不了」(它已经入账过)
                balance_after = balance
            else:
                # 扣减后余额 = 当前对外显示值 + 本单将要动的量
                # ⚠️ 未启用的商品对外显示恒 0,扣减后也仍是 0(流水照记但不显形)
                balance_after = (balance + planned['qty']) if planned else None
            # 2026-12-26:按码卖的商品,余额对账表额外显示「换算支数」两列。
            # 口径与过账折算同源:支数 = 码余额 / 每支码数(ypp)。
            ypp = _yards_per_piece(product, unit_map)
            items.append({
                'record_id': rid,
                'product_id': pid,
                'product_name': rec.get('product_name') or '',
                'specification': rec.get('specification') or '',
                'raw_quantity': rec.get('quantity'),
                'raw_unit': rec.get('unit') or '',
                'state': state,
                # ⭐ 2026-12-16:该明细行是否已红字冲销(正向流水有对应 :rev)。
                #   仅 posted 行可能有值;pending/skipped 恒 False。
                'is_reversed': bool(led and f"{led['uniq_key']}:rev" in rev_keys),
                'posted_quantity': float(led['quantity']) if led else None,
                'posted_unit': led['unit'] if led else None,
                'reason_code': sk.get('reason_code') if sk else None,
                'reason_text': sk.get('reason_text') if sk else None,
                # 阶段 4:这条跳过行「补好数据后能不能再点过账补入」
                'resolvable': bool(sk) and sk.get('reason_code') in StockPostingSkip.RESOLVABLE,
                # ⭐ D1:当前余额 —— `balance` 是**对外显示值**(未启用恒 0,与库存页一致),
                #    `balance_internal` 是内部累计(与流水勾稽的那个数)。
                'balance': balance,
                'balance_internal': internal,
                'balance_after': balance_after,
                'yards_per_piece': ypp,
                'balance_zhi': (balance / ypp) if ypp else None,
                'balance_after_zhi': (balance_after / ypp)
                                     if (ypp and balance_after is not None) else None,
                'is_tracking': tracking,
                'balance_unit': (product.get('base_unit') if product else None) or '',
                # ⭐ D1:本单将要动的量(带符号:入库为正,出货装柜为负)
                'planned_qty': planned['qty'] if planned else None,
                'planned_unit': planned['unit'] if planned else None,
                # ⭐ 2026-12-22:预演折算失败原因(pending 行才有;已过账行恒 None)。
                #   前端据此把「折算不了」的明细单独列出,避免只显示能折算的行
                #   而让失败明细在弹框里凭空消失。
                'planned_error': planned_error,
            })

        # 未启用提示清单(已入账但 is_tracking=0)
        # ⚠️ 必须限定在「本单已入账的 SKU」里 —— 查全仓会把别的单的未启用商品也列进来,
        #    用户看到一堆不相关的行,还以为是自己这单没入账。
        untracked = []
        posted_pids = sorted({int(v['product_id']) for v in posted_rows}) \
            if posted_rows else []
        if posted_pids:
            marks = ','.join(['?'] * len(posted_pids))
            for r in conn.execute(
                    'SELECT ps.product_id, ps.quantity, ps.is_tracking, '
                    '       p.product_name, p.specification '
                    'FROM product_stock ps LEFT JOIN product p ON p.product_id = ps.product_id '
                    f'WHERE ps.warehouse_id = ? AND ps.is_tracking = 0 '
                    f'AND ps.product_id IN ({marks})',
                    [wid] + posted_pids).fetchall():
                untracked.append({
                    'product_id': int(r['product_id']),
                    'product_name': r['product_name'] or '',
                    'specification': r['specification'] or '',
                    'internal_total': float(r['quantity'] or 0),
                })

        reversed_batches = [p for p in postings if p.get('status') == 'reversed']

        # 「还欠一笔没冲销的」—— 跟 A6 守卫同一口径(流水为准,不看批次状态)
        # rev_keys 已在 items 循环前算好,这里复用(2026-12-16)。
        has_live = any(f'{r["uniq_key"]}:rev' not in rev_keys
                       for r in posted_rows)

        # 9.6b/D4:跨单重叠提示必须在 conn 关闭前算完(纯只读)
        cross_hint = find_cross_doc_hint(spec, order, wanted_pids, index, conn)
    finally:
        conn.close()

    # 「全部入账才算完成」:pending / 未解决 skipped 都为 0,且至少入过一行账。
    # 已冲销单仍算「曾完整过账」(正向流水还在账上,只是被反向流水抵掉)。
    is_complete = (posted_n > 0 and pending_n == 0 and skipped_n == 0)

    return {
        'label': spec.label,
        'sign': spec.sign,
        'posting_required': required,
        'is_complete': is_complete,
        'needs_posting': bool(required and not is_complete),
        'order': {
            'id': order_id,
            'date': order.get('date'),
            # 入库单是「供应商」,出货/装柜单是「客户」—— 两边都给,前端自己取
            'supplier': order.get('supplier'),
            'customer': order.get('customer'),
            'is_locked': int(order.get('is_locked') or 0),
            'warehouse_id': wid,
        },
        # 阶段 4:弹框要显示仓库名
        'warehouse': (dict(wh_row) if wh_row else
                      {'id': wid, 'code': '', 'name': '未知仓库', 'is_default': 0}),
        'postings': postings,
        'posting': postings[-1] if postings else None,
        'has_posting': bool(postings),
        'is_reversed': bool(reversed_batches),
        'items': items,
        'counts': {
            'total': len(records),
            'posted': posted_n,
            'skipped': skipped_n,
            'pending': pending_n,
        },
        'skipped': [s for s in skips if not s.get('resolved')],
        'skipped_all': skips,
        'not_tracking': untracked,
        # 9.6b/D4:跨单重叠提示(纯只读,不影响 can_post)
        'cross_doc_hint': cross_hint,
        # 能不能点「过账」:必须已锁定 + 还有没入账的行 + **没有缺失行**。
        # 2026-12-22 口径变更:有缺失(缺换算规则/匹配不到/数量非法,含历史跳过行
        # 未改正)就整单拦住,必须先改正源头再过账 —— 与 post_order 的
        # to_skip 守卫同口径(前端 can_post 与后端守卫必须一致,不能前端拦后端放行)。
        'can_post': bool(order.get('is_locked'))
                    and (pending_n > 0 or skipped_n > 0)
                    and blocking_n == 0,
        # 2026-12-22:是否有阻断过账的缺失行(前端据此给明确提示,不是泛泛的「无需过账」)
        'has_blocking_issues': blocking_n > 0,
        'blocking_count': blocking_n,
        # 能不能冲销:还有没被冲销的入账流水
        'can_reverse': bool(has_live),
        # ⭐ 2026-12-07:与 can_reverse **同值但单独取名** —— 前端 `refreshStockBadges()`
        #   要靠它回写 group 根节点的 `data-posted`(过账后放行 📝备注 / 📷订单图 的判据)。
        #   单笔接口以前只有 can_reverse、没有这个字段,导致过账/冲销后 data-posted 不刷新。
        #   ⚠️ **不许拿 can_reverse 顶替**(Global Constraint 2 + 批量版 :1114 的注释明令禁止):
        #   两条语义将来可能分叉(比如将来给 can_reverse 加「批次未关单」之类的附加条件),
        #   判据必须始终是「还有没被冲销的入账流水」。
        'has_live_posting': bool(has_live),
    }


# ── 批量版(阶段 4 · 列表页徽章)─────────────────────────────────────
def get_stock_status_bulk(order_ids, spec=None):
    """批量查多张单据的过账状态(只读)—— 给列表页渲染徽章用。

    ⭐ 阶段 9:`spec` 默认入库;出货 / 装柜传各自的 spec 复用同一份逻辑。

    ⚠️ 为什么要批量版:
       列表页一个日期区间可能有几十张单,前端逐单 GET /stock-status
       会打出同样多个请求(还带 N 次建连)。这里一次连接查完,O(1) 次查询。

    返回 {order_id: {posted, skipped, pending, total,
                     has_posting, is_reversed, can_reverse, has_live_posting,
                     posting_required, is_complete, needs_posting}}

    口径与 `get_stock_status` 完全一致:
      · posted  = 有正向流水的明细行数
      · skipped = 未解决的跳过行数(resolved=0)
      · pending = 总行数 − posted − skipped
      · can_reverse = 还有**没被冲销**的正向流水(A6 守卫同一口径:流水为准)
      · has_live_posting = 同 can_reverse,单独取名给前端当「已过账」判据(2026-12-02)
      · posting_required = created_at >= POSTING_REQUIRED_FROM(按创建时间,非业务日期)
      · is_complete = 至少入一行 + pending=0 + skipped=0;已冲销仍算曾完整过账
      · needs_posting = posting_required 且未完整过账 → 页面红标提示(不拦流程)
    """
    spec = spec or SPEC_INBOUND
    ids = []
    for i in (order_ids or []):
        try:
            ids.append(int(i))
        except (TypeError, ValueError):
            continue
    ids = sorted(set(ids))
    if not ids:
        return {}

    marks = ','.join(['?'] * len(ids))
    conn = _tx_conn()
    try:
        required_ids = set()
        locked_ids = set()
        for r in conn.execute(
                f'SELECT id, created_at, is_locked FROM {spec.order_table} '
                f'WHERE id IN ({marks})', ids).fetchall():
            if _is_posting_required(r['created_at']):
                required_ids.add(int(r['id']))
            if r['is_locked']:
                locked_ids.add(int(r['id']))

        totals = {oid: 0 for oid in ids}
        for r in conn.execute(
                f'SELECT order_pk, COUNT(*) AS n FROM {spec.record_table} '
                f'WHERE order_pk IN ({marks}) GROUP BY order_pk', ids).fetchall():
            totals[int(r['order_pk'])] = int(r['n'])

        posted_recs = {oid: set() for oid in ids}
        posted_keys = {oid: set() for oid in ids}
        for r in conn.execute(
                f'SELECT order_pk, record_id, uniq_key FROM stock_ledger '
                f'WHERE biz_type = ? AND is_reversal = 0 AND order_pk IN ({marks})',
                [spec.biz_type] + ids).fetchall():
            oid = int(r['order_pk'])
            posted_recs[oid].add(int(r['record_id']))
            posted_keys[oid].add(r['uniq_key'])

        rev_keys = {oid: set() for oid in ids}
        for r in conn.execute(
                f'SELECT order_pk, uniq_key FROM stock_ledger '
                f'WHERE biz_type = ? AND is_reversal = 1 AND order_pk IN ({marks})',
                [spec.biz_type] + ids).fetchall():
            rev_keys[int(r['order_pk'])].add(r['uniq_key'])

        # ⚠️ 2026-11-28:与 get_stock_status 同口径 —— skips 无 biz_type,
        #    必须 JOIN 批次表按业务隔离,否则同 id 的入库/出货/装柜单
        #    会互相「借」跳过行 → 徽章与「当日已过账」统计虚高。
        skip_recs = {oid: set() for oid in ids}
        for r in conn.execute(
                f'SELECT s.order_pk, s.record_id FROM stock_posting_skips s '
                f'JOIN stock_postings p ON p.id = s.posting_id '
                f'WHERE p.biz_type = ? AND s.resolved = 0 '
                f'AND s.order_pk IN ({marks})',
                [spec.biz_type] + ids).fetchall():
            skip_recs[int(r['order_pk'])].add(int(r['record_id']))

        batch_status = {oid: [] for oid in ids}
        for r in conn.execute(
                f'SELECT order_pk, status FROM stock_postings '
                f'WHERE biz_type = ? AND order_pk IN ({marks})',
                [spec.biz_type] + ids).fetchall():
            batch_status[int(r['order_pk'])].append(r['status'])

        # ⭐ 2026-12-22:批量版也要算「缺失行」——
        #   列表页首屏的过账按钮判据走这里,不算的话会出现「按钮亮着、点开被后端
        #   PostingError 409 拦」的割裂。与 post_order 计划阶段同一套折算口径:
        #   对每张单**未入账**的行(posted 之外的)做一次 resolve+convert 预演,
        #   只要有行失败 → has_blocking_issues=True → 首屏按钮禁用。
        #   ⚠️ 只读,不写任何表;已入账行跳过(幂等会挡,不算缺失)。
        index, unit_map, piece_map = _load_ref_data(conn)
        blocking = {oid: 0 for oid in ids}
        recs_by_order = {oid: [] for oid in ids}
        for r in conn.execute(
                f'SELECT id, order_pk, product_name, specification, quantity, unit '
                f'FROM {spec.record_table} WHERE order_pk IN ({marks})', ids).fetchall():
            rid = int(r['id'])
            oid = int(r['order_pk'])
            if rid not in posted_recs[oid]:
                recs_by_order[oid].append(dict(r))
        for oid in ids:
            for rec in recs_by_order[oid]:
                product, _how = resolve_product(
                    rec.get('product_name'), rec.get('specification'), None, index)
                if product is None:
                    blocking[oid] += 1
                    continue
                q = _parse_qty(rec.get('quantity'))
                if q is None:
                    blocking[oid] += 1
                    continue
                ok, factor, _rc, _rt = convert_to_base_unit(
                    q, rec.get('unit'), product, unit_map, piece_map)
                if not ok or not factor or factor <= TOL:
                    blocking[oid] += 1
    finally:
        conn.close()

    out = {}
    for oid in ids:
        posted_n = len(posted_recs[oid])
        # ⚠️ 「已入账」优先于「未入账」—— 与 `get_stock_status` 的逐行判定同一口径
        #   (那边是 `if led: posted / elif sk: skipped`,一行只归一类)。
        #   万一同一行既留了正向流水、又残留一条未解决的跳过行,这里也按「已入账」算,
        #   否则 skipped_n 会虚高 → 订单头徽章多报「N 行未入账」。
        skip_ids = {rid for rid in skip_recs[oid] if rid not in posted_recs[oid]}
        skipped_n = len(skip_ids)
        total = totals[oid]
        pending_n = max(0, total - posted_n - skipped_n)
        statuses = batch_status[oid]
        has_live = any(f'{k}:rev' not in rev_keys[oid] for k in posted_keys[oid])
        # 与单笔状态同一口径:至少入过一行 + 无待入账 + 无未解决跳过 = 完整过账
        is_complete = (posted_n > 0 and pending_n == 0 and skipped_n == 0)
        required = oid in required_ids
        out[oid] = {
            'total': total,
            'posted': posted_n,
            'skipped': skipped_n,
            'pending': pending_n,
            'has_posting': bool(statuses),
            'is_reversed': any(s == 'reversed' for s in statuses),
            'can_reverse': bool(has_live),
            # 2026-12-02:显式暴露「还欠一笔账」判据(与 A6 守卫同款)。
            # 前端用它决定「过账单放行按钮」的显隐,避免用 can_reverse 的语义绕路。
            'has_live_posting': bool(has_live),
            'posting_required': required,
            'is_complete': is_complete,
            'needs_posting': bool(required and not is_complete),
            # 2026-12-22:首屏按钮判据 —— 有缺失行就不让点(与单笔状态同口径)
            # ⚠️ can_post 必须和单笔版同口径输出,否则首屏模板拿不到该字段
            #    default(true) 兜底成「可点」→ 用户点了才被后端 409 拒(割裂)。
            'can_post': oid in locked_ids
                        and (pending_n > 0 or skipped_n > 0)
                        and blocking[oid] == 0,
            'has_blocking_issues': blocking[oid] > 0,
            'blocking_count': blocking[oid],
        }
    return out


def summarize_orders_by_date(date_str, spec, extra_ids=None, status_map=None):
    """按业务日期汇总当日订单的总数 / 已锁 / 已过账 / 已冲销(三页统计条共用)。

    口径与 page-meta 完全一致:
      · 业务日期 = `{spec.order_table}.date = date_str`,不随页面筛选范围变化;
      · 已过账 = `is_complete`(与「⛔ 待过账」红标同源);
      · 已冲销 = `is_reversed`(与「↩ 已冲销」徽章同源,取批次 status='reversed')。

    ⚠️ 已冲销单的 `is_complete` 仍为真(曾完整过账),统计条把两者分别计数,
       与订单头「徽章优先显示 ↩ 已冲销」不冲突,便于对账。

    extra_ids: 页面展示的其他订单 id,与当日 id 合并只查一次 bulk,避免重复查询。
    status_map: 外部已查好的 bulk 结果(必须包含当日全部订单 id),传入则跳过查询。
    返回 {'total','locked','posted','reversed','today_ids','status_map'}。
    """
    conn = get_db()
    try:
        rows = conn.execute(
            f'SELECT id, is_locked FROM {spec.order_table} WHERE date = ?',
            (date_str,)).fetchall()
    finally:
        conn.close()
    today_ids = [int(r['id']) for r in rows]
    locked_n = sum(1 for r in rows if r['is_locked'])
    if status_map is None:
        ids = sorted(set(today_ids) | {int(i) for i in (extra_ids or [])})
        status_map = get_stock_status_bulk(ids, spec=spec)
    return {
        'total': len(today_ids),
        'locked': locked_n,
        'posted': sum(1 for oid in today_ids
                      if status_map.get(oid, {}).get('is_complete')),
        'reversed': sum(1 for oid in today_ids
                        if status_map.get(oid, {}).get('is_reversed')),
        'today_ids': today_ids,
        'status_map': status_map,
    }
