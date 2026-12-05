"""Το μήνυμα νέας έκδοσης μέσα στη σελίδα, σε πραγματικό browser."""
import os
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from pricetracker.db import Database
from pricetracker.web import create_app
from pricetracker.worker import Worker

CHROME = "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome"

pytestmark = pytest.mark.skipif(not (os.environ.get("PRICETRACKER_BROWSER") or Path(CHROME).exists()),
                                reason="no browser available")


class Flow:
    def __init__(self):
        self.now = {"status": "downloading", "version": "9.9.9", "percent": 40, "collapsed": False, "queued": False,
                    "install_failed": False}
        self.calls = []

    def state(self):
        return dict(self.now)

    def later(self):
        self.calls.append("later")
        self.now.update(collapsed=True, queued=False)

    def show(self):
        self.calls.append("show")
        self.now["collapsed"] = False


class Updater:
    def __init__(self):
        self.flow = Flow()
        self.installs = 0

    def status(self):
        return {"supported": True, "available": True, "latest": "9.9.9", "message": "", "flow": self.flow.state()}

    def install(self):
        self.installs += 1
        self.flow.now["queued"] = True

    def check_async(self, force=False):
        pass


@pytest.fixture()
def site(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    updater = Updater()
    app = create_app(db, Worker(db, tmp_path), tmp_path, updater=updater)
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/", updater
    srv.shutdown()


def test_the_message_later_and_install_now(site, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    url, updater = site
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("PRICETRACKER_BROWSER") or CHROME)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        banner, chip = page.locator("#upd-banner"), page.locator("#upd-chip")
        expect(banner).to_be_visible()
        expect(page.locator("#upd-text")).to_have_text(
            "Υπάρχει νέα έκδοση 9.9.9. Κατεβαίνει στο παρασκήνιο (40%).")
        expect(chip).to_be_hidden()

        updater.flow.now.update(status="ready", percent=100)
        expect(page.locator("#upd-text")).to_have_text("Υπάρχει νέα έκδοση 9.9.9. Είναι έτοιμη για εγκατάσταση.",
                                                       timeout=15000)

        page.click("#upd-later")
        expect(banner).to_be_hidden()
        expect(chip).to_have_text("⬆ Νέα έκδοση 9.9.9")
        chip.click()
        expect(banner).to_be_visible()

        page.click("#upd-now")
        expect(page.locator("#upd-text")).to_have_text(
            "Η νέα έκδοση 9.9.9 θα εγκατασταθεί μόλις τελειώσει ο τρέχων έλεγχος τιμών.")
        expect(page.locator("#upd-now")).to_be_hidden()
        assert updater.installs == 1 and updater.flow.calls == ["later", "show"]

        updater.flow.now.update(queued=False, install_failed=True)
        expect(page.locator("#upd-text")).to_have_text(
            "Η εγκατάσταση της έκδοσης 9.9.9 δεν ολοκληρώθηκε. Μπορείς να ξαναδοκιμάσεις.", timeout=15000)
        if os.environ.get("PT_SHOTS"):
            page.screenshot(path=str(Path(os.environ["PT_SHOTS"]) / "banner.png"))
            page.set_viewport_size({"width": 900, "height": 600})
            page.screenshot(path=str(Path(os.environ["PT_SHOTS"]) / "banner-narrow.png"))
            page.click("#upd-later")
            page.screenshot(path=str(Path(os.environ["PT_SHOTS"]) / "chip.png"))
        assert errors == []
        browser.close()
