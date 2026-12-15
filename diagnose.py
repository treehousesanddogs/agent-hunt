import sys
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8")
url = sys.argv[1]
with sync_playwright() as p:
    for headless in (False, True):
        b = p.chromium.launch(headless=headless)
        page = b.new_page()
        page.goto(url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(4000)
        anchors = page.query_selector_all("a[href]")
        jobs = [a for a in anchors if "/jobs/" in (a.get_attribute("href") or "")]
        box = page.query_selector("input[placeholder*='earch' i]")
        print(f"headless={headless}: title={page.title()!r}, anchors={len(anchors)}, "
              f"job links={len(jobs)}, search box found={box is not None}, "
              f"visible={box.is_visible() if box else None}")
        b.close()