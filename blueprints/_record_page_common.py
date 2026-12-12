"""三个记录页（出货 / 入库 / 装柜）共用的 context 构建片段。

2026-12-12 低风险抽取：只收三页**逐字相同**的几段 + 日期参数解析。
2026-12-12 追加 eff_zhi：摆放图「有效支数」的全仓唯一口径，从四页 8 处同构实现收敛。
刻意不收的部分（三页口径不同，强行合并会引入隐式换算）：
  - 图片分流（ShippingImage 逐行查 / inbound group 自带 / LoadingOrderImage.get_all_by_orders）
  - placement_match（shipping 模块级函数 / inbound 内联 / loading 内联 + is_unload）
  - placement_groups（items 字段不同：shipping 无 quantity，loading 有 is_unload）
  - 过账状态（SPEC_OUTBOUND / 默认 / SPEC_LOADING）
  - trend / eod（shipping 全有，inbound 仅 trend，loading 都无）

这些纯函数只做数据整形，不碰 DB 连接、不碰 request、不碰模板。
"""
from datetime import timedelta

from models import Product


def eff_zhi(p):
    """摆放图「有效支数」——全仓唯一口径，2026-12-12 收敛。

    三要素（改这里必须同步两处注释锚点：前端 placement_count.js / mobile_placement.js，
    以及 models/order_placements.py 的等价内联）：
      1. manual_count（人工输入）优先；
      2. 否则回退 n_marks（点击点数），缺省 0；
      3. is_unload（卸载货物）取负，从记录总数扣减。

    来源：shipping.py / inbound.py / loading.py / mobile_shipping.py 共 8 处
    原本同构实现（含 2026-12-12 修复的移动端漏取负），归一化后逐字一致。
    前端两份 JS 跨语言无法共用代码，靠本函数作为注释锚点对齐；
    models 层因分层倒置（models 不得 import blueprints）保留等价内联，见该文件注记。

    p 为摆放图 dict；返回已带符号的支数（int 或 float，随来源）。
    """
    mc = p.get('manual_count')
    base = mc if mc is not None else (p.get('n_marks') or 0)
    return -base if p.get('is_unload') else base


# 缺省日期区间：params 为空时「今天往前推 N 天 → 今天」（含今天共 N+1 天）。
# 三页历史默认值不同，集中在此处，避免散落在各路由里。
DEFAULT_DAYS_BACK = {
    'shipping': 1,   # 最近 2 天
    'inbound': 2,    # 最近 3 天
    'loading': 9,    # 最近 10 天
}


def resolve_date_range(start_date, end_date, today, days_back):
    """把 request.args 里的日期解析为 (start_date, end_date) ISO 字符串。

    任一参数为空 → 整段回退到 today 往前推 days_back 天（与三页原逻辑一致，
    不沿用「只给一端」的混合区间）。today 为 date 对象。
    """
    start_date = (start_date or '').strip()
    end_date = (end_date or '').strip()
    if not start_date or not end_date:
        end = today
        start = end - timedelta(days=days_back)
        return start.isoformat(), end.isoformat()
    return start_date, end_date


def build_unit_list(units):
    """ProductUnit 行 → 模板用单位列表。yards_per_piece 存 ×100，此处 /100.0 取真值。"""
    return [{
        'product_name': u['product_name'],
        'spec_keyword': u['spec_keyword'] or '',
        'yards_per_piece': u['yards_per_piece'] / 100.0,
        'is_usingyardforcounting': bool(u['is_usingyardforcounting'])
    } for u in units]


def build_piece_conv_list(piece_convs):
    """PieceConversion 行 → 模板用件数换算列表。"""
    return [{
        'product_name': pc['product_name'],
        'spec_keyword': pc['spec_keyword'] or '',
        'units_per_piece': pc['units_per_piece'],
        'target_unit': pc['target_unit'],
    } for pc in piece_convs]


def backfill_product_codes(groups, code_lookup):
    """三页明细行回填商品编号 + aux_unit 原文（一次查表 + 内存匹配，不逐行查库）。

    原地修改 groups，无返回值。三页原本逐字相同。
    """
    for group in groups:
        for item in group['records']:
            item['product_code'] = Product.match_code(
                item.get('product_name', ''), item.get('specification', ''), code_lookup)
            item['product_aux_unit'] = Product.get_aux_unit_by_code(
                item['product_code'], code_lookup)


def build_record_by_pk(groups):
    """把所有 group 的 records 合并成 record_by_pk（模板给图片叠加品名/规格用）。"""
    record_by_pk = {}
    for grp in groups:
        for r in grp.get('records', []):
            record_by_pk[r['id']] = r
    return record_by_pk
