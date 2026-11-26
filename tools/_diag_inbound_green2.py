# -*- coding: utf-8 -*-
"""诊断 v2:定位「✅ 已核查」绿色提示被裁的祖先链,并对比三页。"""
import os
from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_diag_inbound_green")
os.makedirs(OUT, exist_ok=True)

JS = """() => {
  const toggles = [...document.querySelectorAll('.date-group[data-locked="0"] .record-verified-toggle')];
  if (!toggles.length) return {err:'no toggle in editable group',
      totalToggles: document.querySelectorAll('.record-verified-toggle').length};
  const t = toggles[0], cell = t.closest('td.actions-cell'), tr = t.closest('tr');
  const r = t.getBoundingClientRect(), cr = cell.getBoundingClientRect();
  const ancestors = [];
  let el = t.parentElement;
  while (el && ancestors.length < 12) {
    const s = getComputedStyle(el), b = el.getBoundingClientRect();
    ancestors.push({tag: el.tagName, cls: String(el.className).slice(0,60),
      overflowX: s.overflowX, overflowY: s.overflowY,
      left: Math.round(b.left), right: Math.round(b.right),
      clientW: el.clientWidth, scrollW: el.scrollWidth});
    el = el.parentElement;
  }
  const cx = Math.min(r.left + r.width/2, window.innerWidth - 2);
  const hit = document.elementFromPoint(cx, r.top + r.height/2);
  return {
    toggle: {left: Math.round(r.left), right: Math.round(r.right), w: Math.round(r.width),
             text: t.textContent.trim(), display: getComputedStyle(t).display},
    cell: {left: Math.round(cr.left), right: Math.round(cr.right), w: Math.round(cr.width),
           whiteSpace: getComputedStyle(cell).whiteSpace, scrollW: cell.scrollWidth, clientW: cell.clientWidth},
    hitAtToggleCenter: hit ? (hit.tagName + '.' + String(hit.className).slice(0,50)) : null,
    ancestors
  };
}"""

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1600, "height": 1000})
    pg = ctx.new_page()
    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)

    for name, url in [
        ("inbound", "http://127.0.0.1:5050/inbound-records?start_date=2026-10-01&end_date=2026-12-31"),
        ("shipping", "http://127.0.0.1:5050/shipping-records?start_date=2026-10-01&end_date=2026-12-31"),
        ("loading", "http://127.0.0.1:5050/loading-orders?start_date=2026-10-01&end_date=2026-12-31"),
    ]:
        pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        pg.wait_for_timeout(1800)
        res = pg.evaluate(JS)
        print("\n=== %s ===" % name)
        print(res)

        if name == "inbound" and "toggle" in res:
            # 滚动到该行,截一张包含右侧溢出区域的图
            pg.evaluate("""() => {
              const t = document.querySelector('.date-group[data-locked="0"] .record-verified-toggle');
              if (t) t.scrollIntoView({block:'center', inline:'end'});
            }""")
            pg.wait_for_timeout(500)
            pg.screenshot(path=os.path.join(OUT, "inbound_scrolled.png"))
            box = pg.evaluate("""() => {
              const t = document.querySelector('.date-group[data-locked="0"] .record-verified-toggle');
              const tr = t.closest('tr'); const r = tr.getBoundingClientRect();
              return {x: Math.max(0, r.left - 20), y: Math.max(0, r.top - 30),
                      width: Math.min(660, window.innerWidth - Math.max(0, r.left - 20)),
                      height: r.height + 60};
            }""")
            pg.screenshot(path=os.path.join(OUT, "inbound_row_zoom.png"), clip=box)
    b.close()
print("OUT:", OUT)
