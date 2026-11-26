# -*- coding: utf-8 -*-
"""诊断 inbound-records 商品明细操作列「点数」后绿色状态提示不可见问题。"""
import os
from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_diag_inbound_green")
os.makedirs(OUT, exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1600, "height": 1000})
    pg = ctx.new_page()
    pg.goto("http://127.0.0.1:5050/login", wait_until="networkidle")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("networkidle", timeout=10000)
    pg.goto("http://127.0.0.1:5050/inbound-records?start_date=2026-10-01&end_date=2026-12-31",
            wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(2500)
    pg.wait_for_timeout(1200)
    print("URL:", pg.url)
    print("TITLE:", pg.title())
    print("date-groups:", pg.eval_on_selector_all(".date-group", "els => els.map(e => e.getAttribute('data-locked'))"))
    print("placement-add-btn count:", pg.eval_on_selector_all(".placement-add-btn", "els => els.length"))
    print("placement-ok count:", pg.eval_on_selector_all(".placement-add-btn.placement-ok", "els => els.length"))
    print("status-badge count:", pg.eval_on_selector_all(".actions-cell .status-badge", "els => els.length"))

    # 取第一个有点数按钮且处于未锁定分组的行
    info = pg.evaluate("""() => {
      const btn = document.querySelector('.date-group[data-locked="0"] .placement-add-btn');
      if (!btn) return {err:'no editable placement-add-btn'};
      const cell = btn.closest('td.actions-cell');
      const grp = btn.closest('.date-group');
      const cs = getComputedStyle(cell);
      const rect = cell.getBoundingClientRect();
      const kids = [...cell.children].map(el => {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return {
          tag: el.tagName, cls: el.className, text: (el.textContent||'').trim().slice(0,40),
          display: s.display, visibility: s.visibility, w: Math.round(r.width),
          left: Math.round(r.left), right: Math.round(r.right),
          bg: s.backgroundColor, color: s.color
        };
      });
      return {
        groupLocked: grp.getAttribute('data-locked'),
        cell: {cls: cell.className, inlineStyle: cell.getAttribute('style'),
               whiteSpace: cs.whiteSpace, fontSize: cs.fontSize, overflow: cs.overflow,
               clientW: cell.clientWidth, scrollW: cell.scrollWidth,
               left: Math.round(rect.left), right: Math.round(rect.right)},
        kids
      };
    }""")
    print("CELL_INFO:", info)

    # 找出所有绿色系元素（点数按钮之后的）
    greens = pg.evaluate("""() => {
      const btn = document.querySelector('.date-group[data-locked="0"] .placement-add-btn');
      if (!btn) return [];
      const cell = btn.closest('td.actions-cell');
      return [...cell.querySelectorAll('*')].map(el => {
        const s = getComputedStyle(el);
        return {tag: el.tagName, cls: String(el.className), text:(el.textContent||'').trim().slice(0,30),
                bg:s.backgroundColor, color:s.color, display:s.display};
      }).filter(x => x.bg !== 'rgba(0, 0, 0, 0)' || x.color.startsWith('rgb'));
    }""")
    print("GREEN_CANDIDATES:", greens)

    pg.screenshot(path=os.path.join(OUT, "full.png"), full_page=False)
    # 裁剪某一行的操作列
    loc = pg.locator('.date-group[data-locked="0"] .placement-add-btn').first
    tr = loc.locator('xpath=ancestor::tr[1]')
    tr.screenshot(path=os.path.join(OUT, "row.png"))
    b.close()
print("OUT:", OUT)
