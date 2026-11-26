# -*- coding: utf-8 -*-
"""库存数量「定点整数 ×10000」迁移 —— 内存副本演练（四步 SOP 第 2 步）。

⚠️ 只读演练：以 mode=ro 打开生产库，用 sqlite3.Connection.backup() 复制到
   **内存副本**，之后所有计算都在内存里做。不执行任何 DDL / DML，不写库文件。
   脚本前后会核对生产库文件的 size / mtime，证明确实没碰过。

用法：
    python -X utf8 tools/_qty_fixedpoint_drill.py

背景：
    库存账本 4 张表的数量列都是 REAL（IEEE-754 双精度），余额比较靠 1e-6 容差。
    用户 2026-11-25 拍板「底层应该用整数」→ 定点缩放整数，SCALE=10000
    （0.0001 单位），与项目既有 product_units.yards_per_piece ×100 同一套路。
    为什么不是纯 INTEGER：库里有真实业务小数（712.7 kg / 943.1 kg / -182.5 码 /
    540.2 / 661.6 / stock_postings.posted_qty 1043.5），直接 INTEGER 会丢数。

本演练回答 3 个问题：
    Q1 所有数量值能否被 ×10000 精确表示（无第 5 位小数）？
    Q2 逐值 round-trip（int / 10000）是否无损？
    Q3 balance_after 改用整数累加后能否逐行重算对上（A 档契约）？

迁移方案要点（供评审，本脚本不执行）：
    1. 停 5050（含 Werkzeug debug reloader），WAL 备份到 D:\\BAK\\worklog_YYYYMMDD_HHmm.db
    2. 显式列清单 + 断言：4 表 / 8 列，逐表行数不变、值集合不变
    3. 维护窗口内一次性重建表（SQLite 改列类型只能
       CREATE_new → INSERT SELECT CAST(ROUND(col*10000) AS INTEGER) → DROP → RENAME）；
       stock_ledger 的 3 个 no_update / no_delete / no_reuse 触发器必须先 DROP 再重建
       —— 这是「流水只追加」原则的**唯一一次例外**，要写进 audit_log，之后仍只追加。
    4. 持久化边界单点换算：models 层 to_i(q) / to_q(i)，API 与前端契约不变（仍传十进制数），
       下游不靠换算弥补；1e-6 容差比较改成整数精确比较。
    5. 独立进程复核：逐表逐值 round-trip、balance_after 整数重算、导出 CSV、5050 HTTP、
       盘点单 13 行、14 个库存测试全绿。
    6. 回滚：停服 → 备份覆盖 worklog.db → 清 -wal / -shm → 重启。

未纳入边界（需另行拍板）：
    · product.stock_quantity（商品档案静态快照，INTEGER 列但 382 行实际存 real）
    · task_items.quantity（任务流明细，不进过账）
    · shipping_records / inbound_records / loading_order_records .quantity（TEXT 原文）
    · stock_posting_skips.raw_quantity（TEXT 原文）
    · stock_ledger.unit_cost / amount（成本 V2 预留列，当前全 NULL，按 11-16 拍板不展开）
"""
import json
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / 'worklog.db'
SCALE = 10000
S = Decimal(SCALE)

# 显式清单：库存账本里真正参与余额计算 / 换算的列（4 张表 8 列）
QTY_COLS = (
    ('stock_count_items', 'book_quantity'),
    ('stock_count_items', 'actual_quantity'),
    ('product_stock', 'quantity'),
    ('stock_ledger', 'quantity'),
    ('stock_ledger', 'raw_quantity'),
    ('stock_ledger', 'factor'),
    ('stock_ledger', 'balance_after'),
    ('stock_postings', 'posted_qty'),
)


def to_fixed(value):
    """十进制值 -> 定点整数。返回 (int|None, err|None)。None 输入视为 NULL。"""
    if value is None:
        return None, None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None, 'not-decimal'
    if not d.is_finite():
        return None, 'not-finite'
    scaled = d * S
    if scaled != scaled.to_integral_value():
        return None, 'more-than-4-decimals'
    i = int(scaled)
    if not (-(2 ** 63) <= i < 2 ** 63):
        return None, 'int64-overflow'
    if Decimal(i) / S != d:
        return None, 'roundtrip-mismatch'
    return i, None


def main():
    before = (DB.stat().st_size, DB.stat().st_mtime_ns)

    # 只读源 → 内存副本；此后不再打开生产库
    src = sqlite3.connect('file:%s?mode=ro' % DB.as_posix(), uri=True)
    mem = sqlite3.connect(':memory:')
    src.backup(mem)
    src.close()
    mem.row_factory = sqlite3.Row

    report = {
        'db': str(DB),
        'scale': SCALE,
        'mode': 'memory-copy drill / read-only',
        'columns': [],
        'balance_recompute': {},
        'db_unchanged': None,
        'verdict': None,
    }

    failures = []
    for table, col in QTY_COLS:
        rows = mem.execute('SELECT "%s" AS v FROM "%s"' % (col, table)).fetchall()
        non_null = 0
        converted = 0
        errs = {}
        max_abs = 0
        for r in rows:
            if r['v'] is None:
                continue
            non_null += 1
            i, err = to_fixed(r['v'])
            if err:
                errs[err] = errs.get(err, 0) + 1
                failures.append((table, col, str(r['v']), err))
            else:
                converted += 1
                max_abs = max(max_abs, abs(i))
        entry = {
            'table': table, 'column': col,
            'rows': len(rows), 'non_null': non_null,
            'converted': converted, 'errors': errs,
            'max_abs_scaled': max_abs,
        }
        report['columns'].append(entry)

    # Q3：balance_after 用整数逐行重算（按 仓库 + 商品 分组，id 顺序累加）
    ledger = mem.execute(
        'SELECT id, warehouse_id, product_id, quantity, raw_quantity, factor, '
        'balance_after FROM stock_ledger ORDER BY id'
    ).fetchall()
    running = {}
    checked = 0
    mism = []
    factor_mism = []
    for r in ledger:
        key = (r['warehouse_id'], r['product_id'])
        q_i, e1 = to_fixed(r['quantity'])
        b_i, e2 = to_fixed(r['balance_after'])
        raw_i, e3 = to_fixed(r['raw_quantity'])
        f_i, e4 = to_fixed(r['factor'])
        if None in (q_i, b_i) or e1 or e2:
            mism.append((r['id'], 'unconvertible'))
            continue
        acc = running.get(key, 0) + q_i
        running[key] = acc
        checked += 1
        if acc != b_i:
            mism.append((r['id'], key, q_i, b_i, acc))
        # 软校验：|quantity| 是否等于 |raw_quantity * factor|（迁移后应仍成立）
        if raw_i is not None and f_i is not None:
            expect = int((Decimal(raw_i) * Decimal(f_i) / S).to_integral_value())
            if abs(q_i) != abs(expect):
                factor_mism.append((r['id'], q_i, expect))
    report['balance_recompute'] = {
        'ledger_rows': len(ledger),
        'checked': checked,
        'mismatch': len(mism),
        'mismatch_sample': mism[:10],
        'factor_relation_mismatch': len(factor_mism),
        'factor_sample': factor_mism[:10],
        'factor_note': (
            '信息项，不阻塞：全库仅 id=7 一行「归零校准」adjust，业务上 '
            'raw_quantity=0、quantity=584 本身就是校准差额，不是 raw*factor '
            '的换算结果。迁移前后该语义不变，故不参与 verdict。'
        ),
        'note': '整数精确比较，容差 0（不再需要 1e-6）',
    }

    after = (DB.stat().st_size, DB.stat().st_mtime_ns)
    report['db_unchanged'] = (before == after)
    ok = (not failures) and (not mism) and report['db_unchanged']
    report['verdict'] = 'PASS - 可进入迁移方案评审' if ok else 'FAIL - 需先处置异常值'
    report['failure_sample'] = failures[:10]

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    mem.close()
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
