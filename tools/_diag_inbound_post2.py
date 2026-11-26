# -*- coding: utf-8 -*-
"""补充证据:disabled 按钮视觉态 + 点击是否真的无反应 + 待过账单状态。"""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)
    pg.goto("http://127.0.0.1:5050/inbound-records?start_date=2026-11-20&end_date=2026-11-30",
            wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(2000)

    print("STYLES:", pg.evaluate("""() => {
      const pick = b => { const s = getComputedStyle(b); return {
        disabled: b.disabled, bg: s.backgroundColor, color: s.color,
        opacity: s.opacity, cursor: s.cursor, filter: s.filter,
        text: b.textContent.trim(), title: b.title }; };
      const d = document.querySelector('.stock-post-btn[disabled]');
      const e = document.querySelector('.stock-post-btn:not([disabled])');
      return {disabledBtn: d ? pick(d) : null, enabledBtn: e ? pick(e) : null};
    }"""))

    print("STATUS_452:", pg.evaluate("""async () => {
      const r = await fetch('/api/v1/inbound-orders/452/stock-status');
      return await r.json();
    }"""))

    # 点击 disabled 按钮,看 onclick 是否执行(用一个探针覆盖 window 函数计数)
    pg.evaluate("""() => { window.__spCalled = 0;
      window.openStockPostModal = new Proxy(window.openStockPostModal,
        {apply(t, self, args) { window.__spCalled++; return Reflect.apply(t, self, args); }}); }""")
    dbtn = pg.locator(".stock-post-btn[disabled]").first
    dbtn.scroll_into_view_if_needed()
    dbtn.click(force=True)
    pg.wait_for_timeout(800)
    print("CLICK_DISABLED:", pg.evaluate("""() => ({callCount: window.__spCalled,
      modal: document.getElementById('stockPostModal').className,
      toast: [...document.querySelectorAll('.page-toast')].map(e => e.textContent.trim())})"""))
    b.close()
