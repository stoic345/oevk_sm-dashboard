"""Wake a sleeping Streamlit Community Cloud app.

A plain HTTP GET to a sleeping app returns the "Zzzz" interstitial page (HTTP 200)
but does NOT actually wake the container — the wake-up requires clicking the
"Yes, get this app back up!" button, which fires a JavaScript-driven request to
the Streamlit Cloud backend.

This script uses Playwright (headless Chromium) to:
  1) navigate to the app URL,
  2) detect & click the wake-up button if the app is asleep,
  3) wait until the real app shell renders (segmented nav present),
  4) exit 0 on success, 1 if the app never rendered (so the CI run turns red and
     GitHub notifies the repo owner instead of failing silently).

Important: on *.streamlit.app the actual app runs inside an iframe (/~/+/). The
sleep page is in the top document, the app's nav is inside the iframe, so every
check has to look at all frames, not just the main page.

Run as:
    python scripts/wake_streamlit.py [URL]
"""
from __future__ import annotations

import sys
import time

from playwright.sync_api import sync_playwright

# ?nostats=1 unterdrückt die Zugriffsstatistik im Dashboard — Keep-alive-Aufrufe sollen
# nicht als Besucher gezählt werden.
DEFAULT_URL = "https://sm-dashboard.streamlit.app/?nostats=1"

WAKE_LABEL = "get this app back up"            # Button der Zzzz-Seite (nicht lokalisiert)
NAV_SELECTOR = '[data-testid="stButtonGroup"] button'


def _count_in_frames(page, selector: str) -> int:
    n = 0
    for fr in page.frames:
        try:
            n += fr.locator(selector).count()
        except Exception:
            pass
    return n


def _find_wake_button(page):
    for fr in page.frames:
        try:
            btn = fr.get_by_role("button", name=WAKE_LABEL, exact=False)
            if btn.count() and btn.first.is_visible():
                return btn.first
        except Exception:
            pass
    return None


def _attempt(page, url: str) -> bool:
    """One load of the URL. Returns True when the app's nav rendered."""
    page.goto(url, wait_until="domcontentloaded")
    print("[wake] page loaded")

    # Phase 1: up to 30 s warten, bis entweder die Zzzz-Seite oder die App da ist.
    wake_clicked = False
    deadline = time.time() + 30
    while time.time() < deadline:
        if _count_in_frames(page, NAV_SELECTOR):
            break
        btn = _find_wake_button(page)
        if btn is not None:
            print("[wake] sleep page detected - clicking wake-up button")
            btn.click()
            wake_clicked = True
            break
        time.sleep(1)
    if not wake_clicked:
        print("[wake] no sleep page seen (app awake or still loading)")

    # Phase 2: auf die echte App warten (Aufwachen dauert typisch 1-3 Minuten).
    deadline = time.time() + (300 if wake_clicked else 90)
    while time.time() < deadline:
        if _count_in_frames(page, NAV_SELECTOR):
            time.sleep(5)  # Session kurz offen lassen, damit sie als Traffic zählt
            tabs = []
            for fr in page.frames:
                try:
                    tabs += fr.locator(NAV_SELECTOR).all_inner_texts()
                except Exception:
                    pass
            print(f"[wake] app rendered, nav tabs: {tabs}")
            return True
        # Falls die Zzzz-Seite erst spät auftaucht, trotzdem noch klicken.
        if not wake_clicked:
            btn = _find_wake_button(page)
            if btn is not None:
                print("[wake] late sleep page - clicking wake-up button")
                btn.click()
                wake_clicked = True
                deadline = time.time() + 300
        time.sleep(2)
    print("[wake] app did not render in time")
    return False


def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    print(f"[wake] target: {url}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 oevk-keep-alive/1.0"
            ),
        )
        page = ctx.new_page()
        page.set_default_timeout(60_000)
        ok = False
        for attempt in (1, 2):
            try:
                ok = _attempt(page, url)
            except Exception as ex:
                print(f"[wake] attempt {attempt} error: {ex}")
            if ok:
                break
            print(f"[wake] attempt {attempt} failed")
        browser.close()

    print("[wake] done" if ok else "[wake] FAILED - app not reachable")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
