"""
Run once to save your Instagram session cookies.
A real browser window will open — log in normally (including 2FA if needed).
Cookies are saved to ig_cookies.json and reused by the scraper (~90 day lifespan).
"""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

COOKIES_FILE = "ig_cookies.json"


def main():
    print("[setup] Opening browser — log in to Instagram, then close the tab or wait.")
    print("[setup] The window will close automatically once login is detected.\n")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            args=["--start-maximized"],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 900},
            locale="de-AT",
            timezone_id="Europe/Vienna",
        )

        page = context.new_page()
        page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded")

        print("[setup] Waiting for you to log in (up to 5 minutes)...")
        print("[setup] Tip: complete login, then wait for your feed to load fully.\n")

        # Poll for sessionid cookie — only set after successful login
        import time as _time
        deadline = _time.time() + 300
        logged_in = False
        while _time.time() < deadline:
            cookies = context.cookies("https://www.instagram.com")
            if any(c["name"] == "sessionid" for c in cookies):
                logged_in = True
                break
            page.wait_for_timeout(2000)

        if not logged_in:
            print("[setup] Timed out — sessionid cookie never appeared. Try again.")
            browser.close()
            return

        # Wait for feed to stabilise so all cookies are written
        page.wait_for_timeout(3000)

        cookies = context.cookies()
        Path(COOKIES_FILE).write_text(json.dumps(cookies, indent=2))
        browser.close()

    print(f"\n[setup] Saved {len(cookies)} cookies to {COOKIES_FILE}")
    print("[setup] Done — run the scraper normally now.")


if __name__ == "__main__":
    main()
