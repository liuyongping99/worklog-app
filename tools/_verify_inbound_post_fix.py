# -*- coding: utf-8 -*-
"""验证 inbound「📥 过账」按钮：软禁用可见 + 点击有明确提示 + 可用时弹框正常。"""
import os
from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_diag_inbound_post")
os.makedirs(OUT, exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)[:250]))
    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)
    pg.goto("http://127.0.0.1:5050/inbound-records?start_date=2026-11-20&end_date=2026-11-30",
            wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(2200)

    def styles(sel):
        return pg.evaluate("""(sel) => {
          const b = document.querySelector(sel);
          if (!b) return null;
          const s = getComputedStyle(b), g = b.closest('.date-group');
          return {disabled: b.disabled, cls: b.className, title: b.title,
                  bg: s.backgroundColor, opacity: s.opacity, filter: s.filter, cursor: s.cursor,
                  locked: g && g.getAttribute('data-locked'), order: g && g.getAttribute('data-order-id')};
        }""", sel)

    locked_pending = styles('.date-group[data-locked="0"] .stock-post-btn')  # 452 未锁定待过账
    posted = styles('.date-group[data-locked="1"] .stock-sp-none, .date-group[data-locked="1"] .stock-post-btn.sp-disabled')
    ready = styles('.stock-post-btn:not(.sp-disabled)')
    print("未锁定待过账:", locked_pending)
    print("已过账(软禁用):", posted)
    print("可用:", ready)

    def click_and_read(sel):
        pg.evaluate("() => { window.__toasts = []; const old = window.pageToast; if (typeof old === 'function') window.pageToast = function(m,t){ window.__toasts.push(m); return old(m,t); }; }")
        loc = pg.locator(sel).first
        loc.scroll_into_view_if_needed()
        loc.click()
        pg.wait_for_timeout(1400)
        return pg.evaluate("""() => ({toasts: window.__toasts || [],
            modal: document.getElementById('stockPostModal').className})""")

    r1 = click_and_read('.date-group[data-locked="0"] .stock-post-btn')
    print("点击未锁定:", r1)
    pg.screenshot(path=os.path.join(OUT, "after_fix_unlocked.png"))

    # 刷新 toast 探针(页面未重载,探针仍在)
    r2 = click_and_read('.date-group[data-locked="1"] .stock-post-btn.sp-disabled')
    print("点击已过账/无待入账:", r2)
    pg.screenshot(path=os.path.join(OUT, "after_fix_posted.png"))

    r3 = click_and_read('.stock-post-btn:not(.sp-disabled)')
    print("点击可用按钮:", r3)
    pg.screenshot(path=os.path.join(OUT, "after_fix_ready.png"))

    checks = {
        "未锁定按钮不再 disabled": bool(locked_pending and not locked_pending["disabled"]),
        "未锁定按钮视觉灰化": bool(locked_pending and locked_pending["opacity"] == "0.5"),
        "灰化按钮与可用按钮视觉有差异": bool(locked_pending and ready and locked_pending["opacity"] != ready["opacity"]),
        "点击未锁定给出明确提示": any("先锁定" in t for t in r1["toasts"]),
        "点击无待入账给出明确提示": any("无需过账" in t for t in r2["toasts"]),
        "可用按钮仍正常弹框": "show" in r3["modal"],
        "无 JS 异常": not errors,
    }
    for k, v in checks.items():
        print("  %s: %s" % (k, "PASS" if v else "FAIL"))
    print("PAGE_ERRORS:", errors)
    print("RESULT:", "PASS" if all(checks.values()) else "FAIL")
    b.close()
print("OUT:", OUT)
