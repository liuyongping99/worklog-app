# -*- coding: utf-8 -*-
"""临时脚本：posted-order-edit 分支的浏览器实测（5051 副本实例）。

覆盖计划 Task 6 Step 3：
  1. 出货单（2 行明细）已锁定且已过账
  2. 📝备注 / 📷图片 两颗按钮**可见可点**（过账态放行）
  3. 备注弹框里日期/客户**置灰**，改备注能保存
  4. 补订单级图片能上传
  5. 明细行 🖼️ 仍不可见（冻结）
  6. 账务影响为 0（改备注 + 补图后，流水条数与余额不变）
  7. 对照：入库页「锁定未过账」单 → 备注/图片按钮**不可见**
  8. 冲销后 → data-posted 回落为 '0'，按钮隐藏

⚠️ 用法：python _browser_test_5051.py
"""
import os
import sqlite3
import sys

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)
os.environ['WORKLOG_DB'] = os.path.join(REPO, '_bt5051.db')
os.environ['PYTHONUTF8'] = '1'

# Windows 控制台默认 GBK → 打印 emoji 会 UnicodeEncodeError
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

from playwright.sync_api import sync_playwright  # noqa: E402

BASE = 'http://127.0.0.1:5051'
DB = os.environ['WORKLOG_DB']
OUT = os.path.join(REPO, '_bt_shots')
os.makedirs(OUT, exist_ok=True)

# 真实 PNG（Pillow 生成 8x8 白底）—— 手搓 hex 的 PNG 过不了 validate_image_content 的 Pillow 解码
def _make_png():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (8, 8), (255, 255, 255)).save(buf, format='PNG')
    return buf.getvalue()


PNG = _make_png()

results = []


def step(name, ok, detail=''):
    results.append((name, ok, detail))
    print(('  OK  ' if ok else ' FAIL ') + name + ((' | ' + detail) if detail else ''))


def q(sql, args=()):
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def login(page):
    page.goto(f'{BASE}/login', wait_until='domcontentloaded')
    # option 文本是「名字（角色）」，不是纯名字 → 按 value 选（staff id=1）
    page.select_option('select[name="staff_id"]', value='1')
    page.click('button[type="submit"]')
    page.wait_for_load_state('domcontentloaded')
    assert '/login' not in page.url, '登录失败'


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1600, 'height': 1100})
        console_errors = []
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: console_errors.append(str(e)))

        login(page)
        step('登录（选人即登录）', True, page.url)

        # ═══ 出货页 ═══════════════════════════════════════════
        page.goto(f'{BASE}/shipping-records?start_date=2026-12-02&end_date=2026-12-02',
                  wait_until='networkidle')
        page.screenshot(path=os.path.join(OUT, '01_shipping.png'), full_page=True)

        grp = page.locator('.date-group[data-order-id="1"]')
        posted = grp.get_attribute('data-posted')
        locked = grp.get_attribute('data-locked')
        step('出货页 · 已过账单 data-posted="1"', posted == '1', f'实际={posted} locked={locked}')

        note_btn = grp.locator('button.note-btn').first
        img_btn = grp.locator('button.posted-allow:has-text("图片")').first
        step('过账态 · 📝备注按钮可见', note_btn.is_visible())
        step('过账态 · 📷订单图按钮可见', img_btn.is_visible())

        row_img = grp.locator('button.record-image-btn')
        row_img_n = row_img.count()
        row_img_vis = row_img_n > 0 and row_img.first.is_visible()
        step('过账态 · 明细行 🖼️ 仍不可见（冻结）', not row_img_vis,
             f'count={row_img_n} visible={row_img_vis}')
        page.screenshot(path=os.path.join(OUT, '02_posted_buttons.png'), full_page=True)

        # 账务快照
        before_ledger = q('SELECT COUNT(*) n, COALESCE(SUM(quantity),0) s FROM stock_ledger')[0]
        before_stock = q('SELECT product_id, quantity FROM product_stock ORDER BY product_id')
        before_postings = q('SELECT COUNT(*) n FROM stock_postings')[0]['n']

        # ── 备注弹框 ────────────────────────────────────────
        note_btn.click()
        page.wait_for_timeout(600)
        modal = page.locator('#noteModal.show')
        step('备注弹框已打开', modal.count() > 0)
        date_input = page.locator('#noteDateInput')
        cust_input = page.locator('#noteCustomerInput')
        step('备注弹框 · 日期输入框置灰', date_input.is_disabled())
        step('备注弹框 · 客户输入框置灰', cust_input.is_disabled())
        page.screenshot(path=os.path.join(OUT, '03_note_modal.png'), full_page=True)

        page.locator('#noteTextarea').fill('浏览器实测：过账后补的订单备注')
        page.locator('#noteModal button:has-text("保存")').first.click()
        page.wait_for_timeout(1500)
        page.screenshot(path=os.path.join(OUT, '04_note_saved.png'), full_page=True)

        saved = q('SELECT order_note FROM shipping_orders WHERE id=1')[0]['order_note']
        step('备注保存成功（库里 order_note 已更新）',
             saved == '浏览器实测：过账后补的订单备注', f'实际={saved!r}')

        # 账务影响为 0（改备注）
        after_ledger = q('SELECT COUNT(*) n, COALESCE(SUM(quantity),0) s FROM stock_ledger')[0]
        after_stock = q('SELECT product_id, quantity FROM product_stock ORDER BY product_id')
        after_postings = q('SELECT COUNT(*) n FROM stock_postings')[0]['n']
        step('改备注 · 流水条数不变', before_ledger['n'] == after_ledger['n'],
             f"{before_ledger['n']} -> {after_ledger['n']}")
        step('改备注 · 流水 SUM 不变', before_ledger['s'] == after_ledger['s'],
             f"{before_ledger['s']} -> {after_ledger['s']}")
        step('改备注 · product_stock 不变', before_stock == after_stock)
        step('改备注 · stock_postings 不变', before_postings == after_postings)

        # ── 补订单级图片 ────────────────────────────────────
        before_imgs = q('SELECT COUNT(*) n FROM shipping_images')[0]['n']
        img_btn.click()
        page.wait_for_timeout(600)
        step('图片上传弹框已打开', page.locator('#imageModal.show').count() > 0)
        page.locator('#fileInput').set_input_files(files=[{
            'name': 'bt_5051.png', 'mimeType': 'image/png', 'buffer': PNG}])
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(OUT, '05_image_selected.png'), full_page=True)
        page.locator('#imageModal button:has-text("确认上传")').first.click()
        page.wait_for_timeout(2500)
        page.screenshot(path=os.path.join(OUT, '06_image_uploaded.png'), full_page=True)
        after_imgs = q('SELECT COUNT(*) n FROM shipping_images')[0]['n']
        step('订单级图片上传成功', after_imgs == before_imgs + 1,
             f'{before_imgs} -> {after_imgs}')

        # 账务影响为 0（补图）
        after2_ledger = q('SELECT COUNT(*) n, COALESCE(SUM(quantity),0) s FROM stock_ledger')[0]
        after2_stock = q('SELECT product_id, quantity FROM product_stock ORDER BY product_id')
        step('补订单图 · 流水不变', after2_ledger == after_ledger)
        step('补订单图 · product_stock 不变', after2_stock == after_stock)

        # ── 冲销后 data-posted 回落 ─────────────────────────
        page.goto(f'{BASE}/shipping-records?start_date=2026-12-02&end_date=2026-12-02',
                  wait_until='networkidle')
        grp = page.locator('.date-group[data-order-id="1"]')
        grp.locator('button:has-text("冲销")').first.click()
        page.wait_for_timeout(900)
        page.screenshot(path=os.path.join(OUT, '07_reverse_confirm.png'), full_page=True)
        confirm = page.locator('button:has-text("确定冲销"), button:has-text("确认冲销"), '
                               '.dialog button:has-text("冲销")').first
        if confirm.count() > 0:
            confirm.click()
            page.wait_for_timeout(2500)
        page.screenshot(path=os.path.join(OUT, '08_reversed.png'), full_page=True)

        pg2 = page.locator('.date-group[data-order-id="1"]')
        posted2 = pg2.get_attribute('data-posted')
        note_vis2 = pg2.locator('button.note-btn').first.is_visible()
        img_vis2 = pg2.locator('button.posted-allow:has-text("图片")').first.is_visible()
        step('冲销后 · data-posted 回落为 "0"', posted2 == '0', f'实际={posted2}')
        step('冲销后 · 📝备注按钮隐藏', not note_vis2)
        step('冲销后 · 📷订单图按钮隐藏', not img_vis2)

        # ═══ 入库页（锁定未过账 对照）═══════════════════════════
        page.goto(f'{BASE}/inbound-records?start_date=2026-12-02&end_date=2026-12-02',
                  wait_until='networkidle')
        page.screenshot(path=os.path.join(OUT, '09_inbound.png'), full_page=True)
        igrp = page.locator('.date-group[data-order-id="1"]')
        iposted = igrp.get_attribute('data-posted')
        inote_vis = igrp.locator('button.note-btn').first.is_visible()
        iimg_vis = igrp.locator('button.posted-allow:has-text("图片")').first.is_visible()
        step('对照 · 入库单 data-posted="0"（未过账）', iposted == '0', f'实际={iposted}')
        step('对照 · 锁定未过账 📝备注按钮不可见', not inote_vis)
        step('对照 · 锁定未过账 📷订单图按钮不可见', not iimg_vis)

        browser.close()

    print()
    print('=' * 62)
    ok = sum(1 for _n, o, _d in results if o)
    print(f'实测结果: {ok}/{len(results)} 通过')
    print('截图目录:', OUT)
    if console_errors:
        print('Console 错误:')
        for e in console_errors[:10]:
            print('  -', e)
    return 0 if ok == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
