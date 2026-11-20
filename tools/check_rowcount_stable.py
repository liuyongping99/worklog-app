"""改库前后行数比对 —— 证明「这次改动没动数据」。

用途:任何写库动作(加列 / 重建表 / 迁移 / 批量 UPDATE)前后各跑一次,
     逐表比对行数,确认**零数据损失**。
阶段 1.6 用它证明了:补 FK 重建 4 张表后,生产库 48 张表 52230 行**一行没少**。

⚠️ 只比对「行数」,不比对行内容 —— 内容级校验靠 `tools/verify_stock_balance.py`
   (流水余额链)和 `_verify_backup.py`(整库逐表比对 + 哈希)。

用法:
    python tools/check_rowcount_stable.py --db worklog.db            # 快照当前行数
    python tools/check_rowcount_stable.py --db worklog.db --compare snapshot.json
"""
import argparse
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def snapshot(db):
    conn = sqlite3.connect(db)
    out = {}
    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                          "AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        t = r[0]
        try:
            out[t] = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        except Exception as e:
            out[t] = 'ERR:%s' % e
    conn.close()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.path.join(ROOT, 'worklog.db'))
    ap.add_argument('--snapshot', help='把当前行数写到该 JSON 文件')
    ap.add_argument('--compare', help='和该 JSON 文件的行数快照比对')
    args = ap.parse_args()

    db = os.path.abspath(args.db)
    if not os.path.exists(db):
        print(f'库不存在: {db}')
        return 2

    cur = snapshot(db)
    total = sum(v for v in cur.values() if isinstance(v, int))
    print(f'库: {db}')
    print(f'表数: {len(cur)}  合计行数: {total}')

    if args.snapshot:
        with open(args.snapshot, 'w', encoding='utf-8') as f:
            json.dump(cur, f, ensure_ascii=False, indent=1)
        print(f'✅ 快照已写入 {args.snapshot}')

    if args.compare:
        with open(args.compare, 'r', encoding='utf-8') as f:
            old = json.load(f)
        diffs = []
        for t in sorted(set(old) | set(cur)):
            o, c = old.get(t, '<无表>'), cur.get(t, '<无表>')
            if o != c:
                diffs.append(f'{t}: {o} → {c}')
        if diffs:
            print('\n❌ 行数变化:')
            for d in diffs:
                print('   ' + d)
            return 1
        print(f'\n✅ 所有表行数零变化({len(cur)} 张表)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
