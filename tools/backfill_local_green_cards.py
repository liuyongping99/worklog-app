# -*- coding: utf-8 -*-
"""错绿牌回填:按 2026-12-15 第 2 批口径复判**本地模糊匹配**判出的绿牌。

背景(第 2 批正确性收口查出来的):
  · 绿牌 =「已核对无误」,必须有核对者。
  · 生产库 1,926 张出货绿牌里,**1,872 张来自 DeepSeek 语义比对**,
    只有 **12 张来自本地 RapidFuzz**(字符相似度)。
  · 已知的 5 条错绿牌(image 2785/3156/3832/3887/10448)**全部**出自本地路径。
  · 新口径:本地模糊匹配出的结论**最高只到黄牌**;规格存在且未命中 → 更不能判绿。

本工具做什么:
  扫出所有 `match_status='green'` 且 `match_source='local_fuzzy'` 的图片,
  用**新口径**复判一次,列出「会被降级」的清单。

⚠️ **默认只读(dry-run),不改任何数据**;要真改必须显式加 --apply。
⚠️ 只碰 local_fuzzy 来源的绿牌 —— DeepSeek 判的绿牌是语义结论,不该被字符匹配器复判。
⚠️ --apply 写库前会把受影响行的旧值导出成 JSON 备份(默认 log/ 目录)。

用法:
    python -X utf8 tools/backfill_local_green_cards.py              # 只看清单(dry-run)
    python -X utf8 tools/backfill_local_green_cards.py --apply      # 真改(先备份)
    python -X utf8 tools/backfill_local_green_cards.py --apply --yes # 跳过交互确认

退出码:0 = 正常(无论有没有待降级的行);1 = 执行出错
"""
import argparse
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from blueprints._helpers import match_label_to_row  # noqa: E402

DB_PATH = os.environ.get('WORKLOG_DB') or os.path.join(ROOT, 'worklog.db')
BACKUP_DIR = os.path.join(ROOT, 'log')

# (业务, 图片表, 明细表)
TARGETS = [
    ('shipping', 'shipping_images', 'shipping_records'),
    ('inbound', 'inbound_images', 'inbound_records'),
    ('loading', 'loading_order_images', 'loading_order_records'),
]


def _latest_ocr_text(cur, image_id):
    cur.execute(
        "SELECT ocr_text FROM ocr_match_event "
        "WHERE image_id = ? AND event_type = 'record_ocr' AND ocr_text IS NOT NULL "
        "ORDER BY id DESC LIMIT 1", (image_id,))
    row = cur.fetchone()
    return (row[0] or '') if row else ''


def scan(conn):
    """扫出待降级的行。返回 list[dict]。"""
    cur = conn.cursor()
    out = []
    for biz, img_t, rec_t in TARGETS:
        cur.execute(
            "SELECT i.id, i.order_pk, i.record_pk, i.match_score, i.reason, "
            "       r.product_name, r.specification "
            "FROM %s i JOIN %s r ON r.id = i.record_pk "
            "WHERE i.match_status = 'green' AND i.match_source = 'local_fuzzy' "
            "  AND i.record_pk IS NOT NULL ORDER BY i.id" % (img_t, rec_t))
        for row in cur.fetchall():
            image_id, order_pk, record_pk = row[0], row[1], row[2]
            old_score, old_reason = row[3], row[4]
            product_name, specification = row[5] or '', row[6] or ''
            ocr_text = _latest_ocr_text(cur, image_id)
            if not ocr_text.strip():
                continue
            status, score, reason = match_label_to_row(
                ocr_text, product_name, specification)
            if status == 'green':
                continue        # 复判仍是绿 → 不动
            out.append({
                'biz': biz,
                'image_id': image_id,
                'order_pk': order_pk,
                'record_pk': record_pk,
                'table': img_t,
                'old_status': 'green',
                'old_score': old_score,
                'old_reason': old_reason,
                'new_status': status,
                'new_score': score,
                'new_reason': reason,
                'product_name': product_name,
                'specification': specification,
                'ocr_text': ocr_text[:160],
            })
    return out


def print_report(rows):
    if not rows:
        print('✅ 没有需要降级的本地绿牌 —— 本次不用动数据。')
        return
    print('待降级 %d 张(全部来自本地 RapidFuzz 路径):\n' % len(rows))
    header = ('%-9s %-7s %-8s %-14s %-16s %s'
              % ('业务', 'image_id', 'order', '品名', '记录规格', '新结论'))
    print(header)
    print('-' * 100)
    for r in rows:
        print('%-9s %-7d %-8d %-14s %-16s %s(%s)'
              % (r['biz'], r['image_id'], r['order_pk'],
                 (r['product_name'] or '')[:12],
                 (r['specification'] or '')[:14],
                 r['new_status'], (r['new_reason'] or '')[:44]))


def apply_changes(conn, rows):
    if not rows:
        print('无需写入。')
        return
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = __import__('datetime').datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_path = os.path.join(
        BACKUP_DIR, 'backfill_local_green_backup_%s.json' % stamp)
    with open(backup_path, 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print('旧值备份已写入: %s' % backup_path)

    cur = conn.cursor()
    for r in rows:
        cur.execute(
            'UPDATE %s SET match_status = ?, match_score = ?, reason = ? WHERE id = ?'
            % r['table'],
            (r['new_status'], r['new_score'], r['new_reason'], r['image_id']))
    conn.commit()
    print('已写入 %d 行。' % len(rows))


def main():
    ap = argparse.ArgumentParser(description='错绿牌回填(local_fuzzy 绿牌复判)')
    ap.add_argument('--apply', action='store_true',
                    help='真改数据库(默认只 dry-run 出清单)')
    ap.add_argument('--yes', action='store_true', help='跳过交互确认')
    args = ap.parse_args()

    if not os.path.exists(DB_PATH):
        print('找不到数据库: %s' % DB_PATH)
        return 1

    if args.apply:
        conn = sqlite3.connect(DB_PATH)
    else:
        conn = sqlite3.connect('file:%s?mode=ro' % DB_PATH.replace('\\', '/'), uri=True)

    try:
        rows = scan(conn)
        print('数据库: %s' % DB_PATH)
        print('模式  : %s' % ('APPLY(会写库)' if args.apply else 'DRY-RUN(只读)'))
        print()
        print_report(rows)
        if args.apply and rows:
            if not args.yes:
                ans = input('\n确认写入 %d 行?输入 yes 继续:' % len(rows)).strip().lower()
                if ans != 'yes':
                    print('已取消。')
                    return 0
            apply_changes(conn, rows)
        elif not args.apply and rows:
            print('\n(这是 dry-run,数据库未改动。确认后加 --apply 执行)')
    finally:
        conn.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
