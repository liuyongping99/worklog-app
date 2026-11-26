# -*- coding: utf-8 -*-
"""回归:确认共享弹框 JS 改动后,出货/装柜页的扣减按钮仍是 disabled 硬门槛。"""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)
    for name, url in [
        ("shipping", "http://127.0.0.1:5050/shipping-records?start_date=2026-11-01&end_date=2026-11-30"),
        ("loading", "http://127.0.0.1:5050/loading-orders?start_date=2026-11-01&end_date=2026-11-30"),
    ]:
        try:
            pg.goto(url, wait_until="commit", timeout=90000)
            pg.wait_for_timeout(3500)
            res = pg.evaluate("""() => {
              const all = [...document.querySelectorAll('.stock-post-btn')];
              return {total: all.length,
                      disabledCount: all.filter(b => b.disabled).length,
                      softCount: all.filter(b => b.classList.contains('sp-disabled')).length,
                      sample: all.length ? {disabled: all[0].disabled, cls: all[0].className,
                                            opacity: getComputedStyle(all[0]).opacity} : null};
            }""")
            print(name.upper(), res)
        except Exception as e:
            print(name.upper(), "UNAVAILABLE:", str(e)[:160])
    b.close()
