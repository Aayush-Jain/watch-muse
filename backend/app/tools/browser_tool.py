"""Persistent Playwright browser connector (headless or live shared browser on Mac)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any


class BrowserTool:
    def __init__(self, screenshots_dir: Path, headless: bool = True) -> None:
        self.screenshots_dir = screenshots_dir
        self.headless = headless
        self._playwright = None
        self._browser = None
        self._page = None
        self._lock = asyncio.Lock()

    async def _ensure_page(self):
        if self._page is not None and not self._page.is_closed():
            return self._page
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError("Playwright is not installed. Run: pip install playwright && playwright install chromium") from exc

        if self._playwright is None:
            self._playwright = await async_playwright().start()
        if self._browser is None:
            self._browser = await self._playwright.chromium.launch(headless=self.headless)
        self._page = await self._browser.new_page(viewport={"width": 1280, "height": 800})
        return self._page

    async def _save_screenshot(self, page) -> str:
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        out = self.screenshots_dir / "latest.png"
        await page.screenshot(path=str(out), full_page=False)
        return "/api/browser/screenshot"

    async def navigate(self, url: str) -> dict[str, Any]:
        async with self._lock:
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            page = await self._ensure_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            title = await page.title()
            text = await page.evaluate("() => (document.body?.innerText || '').slice(0, 4000)")
            shot = await self._save_screenshot(page)
            return {
                "url": page.url,
                "title": title,
                "text_excerpt": text.strip(),
                "screenshot_url": shot,
            }

    async def snapshot(self) -> dict[str, Any]:
        async with self._lock:
            page = await self._ensure_page()
            title = await page.title()
            text = await page.evaluate("() => (document.body?.innerText || '').slice(0, 5000)")
            links = await page.evaluate(
                """() => Array.from(document.querySelectorAll('a[href], button, input'))
                    .slice(0, 35)
                    .map(el => ({
                        tag: el.tagName.toLowerCase(),
                        text: (el.innerText || el.placeholder || el.name || '').trim().slice(0, 60),
                        href: el.getAttribute('href') || ''
                    }))"""
            )
            shot = await self._save_screenshot(page)
            return {
                "url": page.url,
                "title": title,
                "text_excerpt": text.strip(),
                "interactive_elements": links,
                "screenshot_url": shot,
            }

    async def click(self, selector: str) -> dict[str, Any]:
        async with self._lock:
            page = await self._ensure_page()
            await page.click(selector, timeout=10000)
            await page.wait_for_timeout(600)
            shot = await self._save_screenshot(page)
            return {"status": "clicked", "selector": selector, "url": page.url, "screenshot_url": shot}

    async def fill(self, selector: str, value: str, press_enter: bool = False) -> dict[str, Any]:
        async with self._lock:
            page = await self._ensure_page()
            await page.fill(selector, value, timeout=10000)
            if press_enter:
                await page.press(selector, "Enter")
                await page.wait_for_timeout(800)
            shot = await self._save_screenshot(page)
            return {"status": "filled", "selector": selector, "url": page.url, "screenshot_url": shot}

    async def close(self) -> None:
        async with self._lock:
            if self._browser:
                await self._browser.close()
                self._browser = None
                self._page = None
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
