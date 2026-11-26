# -*- coding: utf-8 -*-
"""诊断 inbound-records「📥 过账」按钮点击无反应(只观察,不点确认、不写库)。"""
import os
from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_diag_inbound_post")
os.makedirs(OUT, exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    errors, consoles, responses = [], [], []
    pg.on("pageerror", lambda e: errors.append(str(e)[:300]))
    pg.on("console", lambda m: consoles.append((m.type, m.text[:250])) if m.type in ("error", "warning") else None)
    pg.on("response", lambda r: responses.append((r.status, r.url[:160])) if r.status >= 400 else None)

    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)
    pg.goto("http://127.0.0.1:5050/inbound-records?start_date=2026-10-01&end_date=2026-12-31",
            wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(2500)

    info = pg.evaluate("""() => {
      const btns = [...document.querySelectorAll('.stock-post-btn')];
      return {
        total: btns.length,
        rows: btns.map(b => {
          const g = b.closest('.date-group');
          return {disabled: b.disabled, title: b.title, onclick: b.getAttribute('onclick'),
                  locked: g && g.getAttribute('data-locked'),
                  order: g && g.getAttribute('data-order-id'),
                  date: g && g.querySelector('.group-date') && g.querySelector('.group-date').textContent.trim(),
                  badges: g && g.querySelector('.stock-badge-area') && g.querySelector('.stock-badge-area').textContent.trim().replace(/\\s+/g,' ')};
        }),
        fnDefined: typeof window.openStockPostModal,
        modalDefined: typeof window.confirmStockPost,
        modalEl: !!document.getElementById('stockPostModal'),
        modalClass: document.getElementById('stockPostModal') ? document.getElementById('stockPostModal').className : null
      };
    }""")
    print("BUTTONS:", info["total"], "fnDefined:", info["fnDefined"],
          "confirmDefined:", info["modalDefined"], "modalEl:", info["modalEl"])
    for r in info["rows"][:12]:
        print("  ", r)

    # 点第一个可用按钮;没有则点第一个(即使 disabled,用 JS 强制触发 onclick 观察函数本身)
    first_enabled = pg.locator(".stock-post-btn:not([disabled])").first
    if first_enabled.count():
        btn = first_enabled
        print("CLICK MODE: enabled button")
        btn.scroll_into_view_if_needed()
        btn.click()
    else:
        print("CLICK MODE: no enabled button -> force invoke openStockPostModal via JS on first order")
        oid = info["rows"][0]["order"] if info["rows"] else None
        pg.evaluate("(oid) => { if (oid && typeof openStockPostModal === 'function') openStockPostModal(oid); }", oid)

    pg.wait_for_timeout(2500)
    after = pg.evaluate("""() => {
      const m = document.getElementById('stockPostModal');
      return {modalClass: m ? m.className : null,
              modalDisplay: m ? getComputedStyle(m).display : null,
              bodyText: m ? m.textContent.replace(/\\s+/g,' ').trim().slice(0, 500) : null,
              toast: document.body.textContent.includes('请先锁定订单')};
    }""")
    print("AFTER_CLICK:", after)
    print("PAGE_ERRORS:", errors)
    print("CONSOLE_ERRORS:", consoles[:12])
    print("HTTP_ERRORS:", responses[:12])
    pg.screenshot(path=os.path.join(OUT, "after_click.png"), full_page=False)
    b.close()
print("OUT:", OUT)
