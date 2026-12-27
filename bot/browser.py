from __future__ import annotations

from playwright.sync_api import sync_playwright

from .profiles import browser_dir


class Browser:
    """Persistent Chrome profile: you sign in once by hand, the bot reuses the session.

    The bot never sees or stores your LinkedIn / Naukri passwords.
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.pw = None
        self.context = None
        self.page = None

    def __enter__(self):
        profile_dir = browser_dir(self.cfg.path("paths.browser_profile", ".browser_profile"))
        profile_dir.mkdir(parents=True, exist_ok=True)
        self.pw = sync_playwright().start()
        opts = dict(
            user_data_dir=str(profile_dir),
            headless=bool(self.cfg.get("behavior.headless", False)),
            no_viewport=True,
            args=["--start-maximized"],
        )
        channel = self.cfg.get("behavior.browser_channel", "chrome")
        if channel:
            opts["channel"] = channel
        try:
            self.context = self.pw.chromium.launch_persistent_context(**opts)
        except Exception:
            if not channel:
                raise
            opts.pop("channel")  # fall back to Playwright's bundled Chromium
            self.context = self.pw.chromium.launch_persistent_context(**opts)
        self.context.set_default_timeout(15000)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        return self

    def __exit__(self, *exc):
        try:
            if self.context:
                self.context.close()
        except Exception:
            pass  # already closed (e.g. the window was closed by hand)
        finally:
            if self.pw:
                self.pw.stop()
