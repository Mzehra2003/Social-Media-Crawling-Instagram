# =========================================================
# SAVE INSTAGRAM LOGIN (run ONCE — not before every run)
# =========================================================
# The login is kept in a permanent browser profile (ig_profile/)
# instead of only a cookie file. Instagram then sees the same browser
# every day, so it stays logged in without asking for codes.
#
# Only run this again if ig_browser.py says the login expired.
# Use the DEDICATED bot account only — never a personal one.
# =========================================================
import asyncio
import os
import sys

from playwright.async_api import async_playwright

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config  # noqa: E402


LOGIN_TIMEOUT_SECONDS = 300


async def save_session():

    async with async_playwright() as p:

        context = await p.chromium.launch_persistent_context(
            config.BROWSER_PROFILE_DIR, headless=False
        )

        page = context.pages[0] if context.pages else await context.new_page()

        await page.goto("https://www.instagram.com/")

        await page.wait_for_timeout(3000)

        cookies = await context.cookies("https://www.instagram.com")

        if not any(c["name"] == "sessionid" for c in cookies):

            print("\n👉 Log in manually in the browser window (dedicated bot account).")
            print("👉 Complete any verification Instagram asks for.")
            print("👉 Tick 'Save login info' if Instagram offers it.")
            print(f"👉 Waiting up to {LOGIN_TIMEOUT_SECONDS // 60} minutes...\n")

        # =================================================
        # WAIT FOR LOGIN
        # Instagram sets a "sessionid" cookie once you are
        # logged in — more reliable than watching the URL.
        # =================================================
        for _ in range(LOGIN_TIMEOUT_SECONDS):

            cookies = await context.cookies("https://www.instagram.com")

            if any(c["name"] == "sessionid" for c in cookies):
                break

            await page.wait_for_timeout(1000)

        else:

            print("❌ Timed out — no login detected.")

            await context.close()

            return

        print("✅ Logged in")

        # extra buffer so all cookies finish setting
        await page.wait_for_timeout(5000)

        # cookie backup (the profile folder is the main copy)
        await context.storage_state(path=config.SESSION_FILE)

        print(f"✅ Login saved in browser profile -> {config.BROWSER_PROFILE_DIR}")
        print("⚠️  This folder works like a password. Never share or commit it.")
        print("👉 You don't need to run this again unless the collector says the login expired.")

        await context.close()


if __name__ == "__main__":

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows console + emoji

    asyncio.run(save_session())
