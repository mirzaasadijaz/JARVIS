"""Playwright browser tools: public web pages only.

Keeps one browser page across tool calls, so "go to X" then "click the login
button" refers to the same page. Playwright's objects only work on the thread
that created them, so everything here runs on one dedicated thread.
"""

import atexit
import queue
import threading
from concurrent.futures import Future

from langchain_core.tools import tool

from core.public_proxy import start_public_proxy
from core.safe_urls import check_public_url

ACTION_TIMEOUT_MS = 15_000


class _BrowserThread:
    def __init__(self):
        self._jobs: queue.Queue = queue.Queue()
        self._thread = None
        self._lock = threading.Lock()
        self._playwright = self._browser = self._page = self._proxy = None

    def run(self, action):
        """Runs action(page) on the browser thread and returns its result."""
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="jarvis-browser", daemon=True)
                self._thread.start()
        future: Future = Future()
        self._jobs.put((action, future))
        return future.result(timeout=60)

    def _work(self):
        while True:
            action, future = self._jobs.get()
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(action(self._open_page()))
            except BaseException as exc:  # noqa: BLE001 - handed to the caller
                future.set_exception(exc)

    def _open_page(self):
        if self._page is None or self._page.is_closed():
            from playwright.sync_api import sync_playwright

            if self._browser is None:
                self._playwright = sync_playwright().start()
                if self._proxy is None:
                    self._proxy, self._proxy_url = start_public_proxy()
                self._browser = self._playwright.chromium.launch(
                    headless=True,
                    # "<-loopback>": by default the browser would skip the proxy for local addresses.
                    proxy={"server": self._proxy_url, "bypass": "<-loopback>"},
                    args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
                )
            # A fresh context: no cookies or sign-ins from your own browser, no downloads.
            context = self._browser.new_context(accept_downloads=False, service_workers="block")
            context.set_default_timeout(ACTION_TIMEOUT_MS)
            context.route("**/*", _guard)
            self._page = context.new_page()
        return self._page

    def close(self):
        if self._thread is None or self._browser is None:
            return

        def shut(_page):
            self._browser.close()
            self._playwright.stop()
            self._page = self._browser = self._playwright = None

        try:
            future: Future = Future()
            self._jobs.put((shut, future))
            future.result(timeout=5)
        except Exception:  # noqa: BLE001 - best effort while exiting
            pass


def _guard(route) -> None:
    """Refuses other kinds of address early. The proxy (core/public_proxy.py) is what checks every connection."""
    url = route.request.url
    if url.startswith(("data:", "blob:")):
        route.continue_()
        return
    try:
        check_public_url(url)
    except ValueError:
        route.abort("blockedbyclient")
    else:
        route.continue_()


_browser_thread = _BrowserThread()
atexit.register(_browser_thread.close)


@tool
def browser_navigate(url: str) -> str:
    """Open a public http(s) web page in the browser."""
    try:
        check_public_url(url)
    except ValueError as exc:
        return f"Error: {exc}"

    def go(page):
        page.goto(url, wait_until="domcontentloaded")
        # The proxy already refused a redirect to a local address. Say so instead of showing its error page.
        try:
            check_public_url(page.url)
        except ValueError:
            page.goto("about:blank")
            return "Error: that page redirected to an address Jarvis won't open."
        return f"Navigated to {page.url}"

    return _browser_thread.run(go)


@tool
def browser_click(selector: str) -> str:
    """Click an element on the current page, identified by a CSS selector or text.

    Args:
        selector: A CSS selector (e.g. "#submit-button") or visible text
            (Playwright's `text=` prefix also works here, e.g. "text=Log in")
    """
    _browser_thread.run(lambda page: page.click(selector))
    return f"Clicked: {selector}"


@tool
def browser_type(selector: str, text: str) -> str:
    """Type text into an input field.

    Args:
        selector: CSS selector for the input field
        text: The text to type
    """
    _browser_thread.run(lambda page: page.fill(selector, text))
    return f"Typed {len(text)} characters into {selector}"


@tool
def browser_get_text() -> str:
    """Get the visible text content of the current page."""
    return _browser_thread.run(lambda page: page.inner_text("body"))


@tool
def browser_get_html() -> str:
    """Get the HTML of the current page (long pages are cut)."""
    return _browser_thread.run(lambda page: page.content())


def close() -> None:
    """Call when shutting down. Not an agent tool, just cleanup."""
    _browser_thread.close()
