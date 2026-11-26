# -*- coding: utf-8 -*-
"""顺带体检:出货页操作列是否存在与入库页同款的绿色提示裁剪隐患(只测不改)。"""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)
    try:
        pg.goto("http://127.0.0.1:5050/shipping-records?start_date=2026-09-01&end_date=2026-12-31",
                wait_until="commit", timeout=90000)
        pg.wait_for_timeout(4000)
        res = pg.evaluate("""() => {
          const groups = [...document.querySelectorAll('.date-group[data-locked="0"]')];
          const cells = groups.flatMap(g => [...g.querySelectorAll('td.actions-cell')]);
          const tg = document.querySelectorAll('.date-group[data-locked="0"] .record-verified-toggle');
          const over = cells.filter(c => c.scrollWidth > c.clientWidth + 1).length;
          if (!tg.length) return {editableGroups: groups.length, actionsCells: cells.length,
                  toggleCount: 0, overflowCells: over,
                  sample: cells.length ? {w: cells[0].clientWidth, sw: cells[0].scrollWidth,
                                          whiteSpace: getComputedStyle(cells[0]).whiteSpace} : null};
          const t = tg[0], cell = t.closest('td.actions-cell');
          const r = t.getBoundingClientRect(), cr = cell.getBoundingClientRect();
          return {toggleCount: tg.length, cellW: Math.round(cr.width), cellScrollW: cell.scrollWidth,
                  cellRight: Math.round(cr.right), toggleRight: Math.round(r.right),
                  insideCell: r.right <= cr.right + 1,
                  whiteSpace: getComputedStyle(cell).whiteSpace,
                  clippedPx: Math.round(r.right - cr.right)};
        }""")
        print("SHIPPING_CHECK:", res)
    except Exception as e:
        print("SHIPPING_CHECK_UNAVAILABLE:", str(e)[:180])
    b.close()
