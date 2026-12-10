"""Λήψη στο παρασκήνιο: ο updater κατεβάζει και λέει στη ροή, δεν εγκαθιστά ποτέ μόνος του."""
import hashlib
import threading

import pytest
from flask import Flask, Response
from werkzeug.serving import make_server

from pricetracker import updater as upd
from pricetracker.db import Database
from pricetracker.web import create_app

SETUP = b"MZ" + b"x" * 400_000


class Server:
    def __init__(self, good_hash=True):
        app = Flask("rel")
        self.downloads = 0
        digest = hashlib.sha256(SETUP).hexdigest() if good_hash else "0" * 64

        @app.get("/latest")
        def latest():
            base = f"http://127.0.0.1:{self.srv.server_port}"
            return {"tag_name": "v9.9.9", "body": "", "assets": [
                {"name": upd.SETUP_ASSET, "browser_download_url": base + "/setup"},
                {"name": upd.SETUP_ASSET + ".sha256", "browser_download_url": base + "/setup.sha"}]}

        @app.get("/setup")
        def setup():
            self.downloads += 1
            return Response(SETUP, mimetype="application/octet-stream")

        @app.get("/setup.sha")
        def sha():
            return f"{digest}  {upd.SETUP_ASSET}"

        self.srv = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/latest"


class Flow:
    def __init__(self):
        self.calls = []
        self.percents = []
        self.plan = None

    def has(self, version):
        return self.plan is not None

    def available(self, version, downloading):
        self.calls.append(("available", version, downloading))

    def progress(self, percent):
        self.percents.append(int(percent))

    def downloaded(self, version, plan):
        self.calls.append(("downloaded", version))
        self.plan = plan

    def download_failed(self):
        self.calls.append(("failed",))

    def set_install_failed(self, version):
        self.calls.append(("install_failed", version))

    def install_now(self):
        self.calls.append(("install_now",))

    def state(self):
        return {"status": "ready" if self.plan else "none"}

    def later(self):
        self.calls.append(("later",))

    def show(self):
        self.calls.append(("show",))


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    """Σαν εγκατεστημένο με το PriceTracker-Setup.exe."""
    app_dir = tmp_path / "Programs" / "Price Tracker"
    app_dir.mkdir(parents=True)
    monkeypatch.setattr(upd, "is_frozen", lambda: True)
    monkeypatch.setattr(upd, "install_dir", lambda: app_dir)
    monkeypatch.setattr(upd, "installed_with_setup", lambda: True)

    def no_process(*a, **k):
        raise AssertionError("καμία εγκατάσταση χωρίς επιλογή του χρήστη")

    monkeypatch.setattr(upd.subprocess, "Popen", no_process)
    return app_dir


def _updater(tmp_path, monkeypatch, server):
    monkeypatch.setattr(upd, "API_URL", server.url)
    u = upd.Updater(Database(tmp_path / "db.sqlite"), tmp_path)
    u.flow = Flow()
    return u


def test_new_version_downloads_in_the_background_without_installing(tmp_path, monkeypatch, frozen):
    server = Server()
    u = _updater(tmp_path, monkeypatch, server)
    u.check_and_download()
    assert u.flow.calls == [("install_failed", None), ("available", "9.9.9", True), ("downloaded", "9.9.9")]
    assert u.flow.percents and u.flow.percents[-1] == 100 and u.flow.percents == sorted(u.flow.percents)
    plan = u.flow.plan
    assert plan["mode"] == "setup" and plan["installer"].endswith("PriceTracker-Setup-9.9.9.exe")
    assert plan["args"][:4] == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"]
    assert f"/DIR={frozen}" in plan["args"]
    # δεύτερη προσπάθεια, αν κάτι κρατούσε τα αρχεία: ο εγκαταστάτης κλείνει ό,τι τα κρατά
    assert plan["retry_args"] == plan["args"] + ["/FORCECLOSEAPPLICATIONS"]
    assert not (u.dir / "update_pending.txt").exists()
    u.check_and_download()  # επόμενος έλεγχος: ήδη έτοιμη, καμία νέα λήψη
    assert server.downloads == 1
    server.srv.shutdown()


def test_a_download_kept_from_last_time_is_not_fetched_again(tmp_path, monkeypatch, frozen):
    server = Server()
    _updater(tmp_path, monkeypatch, server).check_and_download()
    again = _updater(tmp_path, monkeypatch, server)  # νέα εκκίνηση της εφαρμογής
    again.check_and_download()
    assert server.downloads == 1 and again.flow.plan
    server.srv.shutdown()


def test_with_automatic_download_off_only_the_message_appears(tmp_path, monkeypatch, frozen):
    server = Server()
    u = _updater(tmp_path, monkeypatch, server)
    u.db.set_settings({"auto_update": False})
    u.check_and_download()
    assert u.flow.calls[-1] == ("available", "9.9.9", False) and server.downloads == 0
    u.check_and_download(wanted=True)  # ο χρήστης πάτησε «Εγκατάσταση τώρα»
    assert ("install_now",) in u.flow.calls and u.flow.plan and server.downloads == 1
    server.srv.shutdown()


def test_an_install_that_did_not_finish_last_time_is_reported(tmp_path, monkeypatch, frozen):
    server = Server()
    u = _updater(tmp_path, monkeypatch, server)
    u.mark_pending("9.9.9")
    u.check_and_download()
    assert u.flow.calls[0] == ("install_failed", "9.9.9") and u.flow.plan  # ξαναδοκιμάζει την επόμενη φορά
    server.srv.shutdown()


def test_a_broken_download_is_told_to_the_flow(tmp_path, monkeypatch, frozen):
    server = Server(good_hash=False)
    u = _updater(tmp_path, monkeypatch, server)
    u._safe(u.check_and_download)
    assert u.flow.calls[-1] == ("failed",) and u.status()["state"] == "error"
    assert "ακεραιότητας" in u.status()["message"]
    server.srv.shutdown()


def test_portable_copy_is_installed_by_copying_the_files(tmp_path, monkeypatch, frozen):
    monkeypatch.setattr(upd, "installed_with_setup", lambda: False)
    u = upd.Updater(Database(tmp_path / "db.sqlite"), tmp_path)
    folder = u.dir / "PriceTracker-9.9.9"
    folder.mkdir(parents=True)
    monkeypatch.setattr(u, "download", lambda rel, progress=None: folder)
    plan = u.install_plan({"version": "9.9.9", "url": "x", "setup_url": None})
    assert plan["mode"] == "copy" and plan["installer"].lower().endswith("powershell.exe")
    assert not plan.get("retry_args")  # η αντιγραφή ξαναδοκιμάζει μόνη της (robocopy)
    assert plan["args"][plan["args"].index("-Src") + 1] == str(folder)
    assert plan["args"][plan["args"].index("-Dst") + 1] == str(frozen)
    script = (u.dir / "copy_update.ps1").read_text(encoding="utf-8-sig")
    assert "robocopy" in script and "$LASTEXITCODE -ge 8" in script


def test_silent_fallback_after_exit_does_not_open_the_app(tmp_path, monkeypatch, frozen):
    started = []
    monkeypatch.setattr(upd.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    u = upd.Updater(Database(tmp_path / "db.sqlite"), tmp_path)
    u.dir.mkdir(parents=True)
    u.launch_installer(u.dir / "s.exe", "setup", relaunch=False)
    u.launch_installer(u.dir / "s.exe", "setup", relaunch=True)
    assert "-NoRestart" in started[0][0] and "-NoRestart" not in started[1][0]
    assert started[0][1]["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert "if ($NoRestart)" in upd.PS_SCRIPT


class FakeWorker:
    status = {"running": False}
    health = {}

    def pending(self):
        return 0


def test_buttons_of_the_message(tmp_path, monkeypatch, frozen):
    u = upd.Updater(Database(tmp_path / "db.sqlite"), tmp_path)
    u.flow = Flow()
    c = create_app(u.db, FakeWorker(), tmp_path, updater=u, exports_dir=tmp_path / "exp").test_client()
    u.flow.plan = {"mode": "setup"}  # κάτι περιμένει
    assert c.post("/api/update/later").status_code == 200
    assert c.post("/api/update/show").status_code == 200
    assert c.post("/api/update/install").status_code == 200
    assert u.flow.calls == [("later",), ("show",), ("install_now",)]
    assert c.get("/api/update").get_json()["flow"] == {"status": "ready"}
    assert c.get("/api/status").get_json()["update"]["flow"] == {"status": "ready"}


def test_install_now_waits_for_a_check_that_is_already_running(tmp_path, monkeypatch):
    """«Εγκατάσταση τώρα» ενώ τρέχει ο έλεγχος των 12 ωρών: το κλικ δεν χάνεται, γίνεται μόλις τελειώσει ο έλεγχος."""
    u = upd.Updater(None, tmp_path)
    done = threading.Event()
    calls = []
    monkeypatch.setattr(u, "check_and_download", lambda force=False, wanted=False: (calls.append(wanted), done.set()))
    u._work.acquire()  # ο έλεγχος στο παρασκήνιο
    u.install()
    assert not done.wait(0.3)
    u._work.release()
    assert done.wait(5) and calls == [True]
