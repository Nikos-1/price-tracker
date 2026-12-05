"""Πραγματική αναβάθμιση στα Windows: δύο εγκαταστάτες (τρέχων κώδικας και μια «99.0.0») χτισμένοι να
ενημερώνονται από τοπικό server. Μόνο για το GitHub Actions: κλείνει όποιο PriceTracker.exe τρέχει.

    python tests/e2e_update_windows.py <φάκελος εργασίας> [<δημοσιευμένο PriceTracker-Setup.exe>]
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pricetracker import __version__ as CURRENT  # noqa: E402
from pricetracker.db import Database  # noqa: E402

FEED_PORT, APP_PORT = 48555, 48411
NEW = "99.0.0"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"]
ISCC = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe"


def say(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def build(work: Path, version: str) -> Path:
    """Αντίγραφο του κώδικα με άλλη πηγή ενημερώσεων (ποτέ δεν δημοσιεύεται)."""
    src = work / f"build-{version}"
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "dist", "build", "__pycache__"))
    updater = src / "pricetracker" / "updater.py"
    text, n = re.subn(r"^DEFAULT_API_URL = .*$", f'DEFAULT_API_URL = "http://127.0.0.1:{FEED_PORT}/latest"',
                      updater.read_text(encoding="utf-8"), flags=re.M)
    assert n == 1
    updater.write_text(text, encoding="utf-8")
    init = src / "pricetracker" / "__init__.py"
    init.write_text(init.read_text(encoding="utf-8").replace(f'"{CURRENT}"', f'"{version}"'), encoding="utf-8")
    subprocess.run(["pyinstaller", "PriceTracker.spec", "--noconfirm", "--log-level", "WARN"], cwd=src, check=True)
    subprocess.run([str(ISCC), "/Q", f"/DMyAppVersion={version}", r"installer\PriceTracker.iss"], cwd=src,
                   check=True)
    return src / "dist" / "PriceTracker-Setup.exe"


class Feed:
    """Ο «GitHub»: το τελευταίο release και τα αρχεία του."""

    def __init__(self, setup: Path):
        data = setup.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        self.delay = 0.0  # πόσο διαρκεί η λήψη
        feed = self
        base = f"http://127.0.0.1:{FEED_PORT}"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/latest":
                    body = json.dumps({"tag_name": "v" + NEW, "body": "", "assets": [
                        {"name": "PriceTracker-Setup.exe", "browser_download_url": base + "/setup"},
                        {"name": "PriceTracker-Setup.exe.sha256", "browser_download_url": base + "/sha"}]}).encode()
                elif self.path == "/sha":
                    body = f"{digest}  PriceTracker-Setup.exe".encode()
                else:
                    body = data
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                step = max(1, len(body) // 40)
                for i in range(0, len(body), step):
                    if self.path == "/setup" and feed.delay:
                        time.sleep(feed.delay / 40)
                    self.wfile.write(body[i:i + step])

        self.server = ThreadingHTTPServer(("127.0.0.1", FEED_PORT), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def api(path, body=None, method="GET"):
    data = json.dumps(body or {}).encode() if method == "POST" else None
    req = urllib.request.Request(f"http://127.0.0.1:{APP_PORT}{path}", data=data, method=method,
                                 headers={"X-PriceTracker": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def status():
    try:
        return api("/api/status")
    except OSError:
        return None


def wait(what, fn, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        value = fn()
        if value:
            say(f"✓ {what} ({time.time() - t0:.1f} s)")
            return value
        time.sleep(0.5)
    raise AssertionError(f"δεν έγινε: {what}")


def running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq PriceTracker.exe", "/NH"], capture_output=True).stdout
    return b"PriceTracker.exe" in out


def kill():
    subprocess.run(["taskkill", "/F", "/T", "/IM", "PriceTracker.exe"], capture_output=True)
    wait("η εφαρμογή έκλεισε", lambda: not running() and status() is None, 30)


class Install:
    """Μια εγκατάσταση σε φάκελο με κενά και ελληνικά, με δικό της φάκελο δεδομένων."""

    def __init__(self, work: Path, name: str, setup: Path):
        self.dir = work / "pt e2e" / name / "Price Tracker"
        self.data = work / "pt e2e" / name / "τα δεδομένα"
        self.data.mkdir(parents=True)
        Database(self.data / "pricetracker.db").create_product("E2E")
        self.run_setup(setup)

    def run_setup(self, setup):
        subprocess.run([str(setup), *SILENT, f"/DIR={self.dir}"], check=True, timeout=300)
        assert (self.dir / "PriceTracker.exe").exists()

    def start(self):
        env = {**os.environ, "PRICETRACKER_PORT": str(APP_PORT)}
        proc = subprocess.Popen([str(self.dir / "PriceTracker.exe"), "--tray", "--no-check", "--data",
                                 str(self.data)], env=env)
        wait("η εφαρμογή ξεκίνησε", status, 90)
        return proc

    def log(self) -> str:
        f = self.data / "updates" / "update-window.log"
        return f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""

    def dump(self):
        for name in ("updates/update-window.log", "updates/setup.log", "updates/update.log", "app.log"):
            f = self.data / name
            if f.exists():
                print(f"----- {name}\n" + f.read_text(encoding="utf-8", errors="replace")[-4000:], flush=True)

    def has_product(self):
        return any(p.get("name") == "E2E" for p in api("/api/products"))

    def check_version_by_starting(self, version):
        self.start()
        assert status()["version"] == version, status()["version"]
        assert self.has_product(), "χάθηκαν δεδομένα"
        kill()


def flow_status():
    s = status()
    return ((s or {}).get("update") or {}).get("flow", {}) or {}


def ready(app):
    api("/api/update/check", method="POST")
    wait("η νέα έκδοση κατέβηκε και περιμένει", lambda: flow_status().get("status") == "ready", 240)


def scenario_install_now(app: Install):
    proc = app.start()
    ready(app)
    time.sleep(15)
    assert proc.poll() is None and status()["version"] == CURRENT, "εγκαταστάθηκε χωρίς να το διαλέξει ο χρήστης"
    api("/api/update/install", method="POST")
    proc.wait(timeout=60)
    wait("η εφαρμογή ξανάνοιξε με τη νέα έκδοση", lambda: (status() or {}).get("version") == NEW, 240)
    assert app.has_product(), "χάθηκαν δεδομένα"
    wait("το παράθυρο τελείωσε", lambda: "installed" in app.log(), 30)
    assert "phase install" in app.log()
    kill()


def scenario_exit(app: Install):
    proc = app.start()
    ready(app)
    api("/api/window/close-choice", {"choice": "exit"}, "POST")
    proc.wait(timeout=60)
    wait("το παράθυρο εγκατέστησε μετά την έξοδο", lambda: "installed" in app.log(), 240)
    time.sleep(15)
    assert not running(), "η εφαρμογή ξανάνοιξε μετά την έξοδο"
    app.check_version_by_starting(NEW)


def scenario_exit_while_downloading(app: Install, feed: Feed):
    feed.delay = 30
    proc = app.start()
    api("/api/update/check", method="POST")
    wait("γίνεται λήψη", lambda: flow_status().get("status") == "downloading", 60)
    api("/api/window/close-choice", {"choice": "exit"}, "POST")
    wait("το παράθυρο δείχνει τη λήψη", lambda: "phase download" in app.log(), 60)
    wait("λήψη και εγκατάσταση τελείωσαν", lambda: "installed" in app.log(), 240)
    proc.wait(timeout=60)
    feed.delay = 0
    time.sleep(10)
    assert not running(), "η εφαρμογή ξανάνοιξε μετά την έξοδο"
    app.check_version_by_starting(NEW)


def scenario_open_during_install(app: Install):
    proc = app.start()
    ready(app)
    api("/api/window/close-choice", {"choice": "exit"}, "POST")
    marker = app.data / "updates" / "installing.json"
    wait("ξεκίνησε η εγκατάσταση", marker.exists, 60)
    proc.wait(timeout=60)
    env = {**os.environ, "PRICETRACKER_PORT": str(APP_PORT)}
    subprocess.Popen([str(app.dir / "PriceTracker.exe"), "--no-check", "--data", str(app.data)], env=env)
    wait("το παράθυρο είδε ότι ο χρήστης την άνοιξε", lambda: "opened by the user" in app.log(), 60)
    wait("άνοιξε με τη νέα έκδοση μετά την εγκατάσταση", lambda: (status() or {}).get("version") == NEW, 240)
    assert app.has_product(), "χάθηκαν δεδομένα"
    kill()


def scenario_from_published(app: Install, candidate: Path):
    """Όπως θα κάνει η σημερινή έκδοση: τρέχει αθόρυβα τον νέο εγκαταστάτη πάνω στην παλιά εγκατάσταση."""
    app.start()
    old = status()["version"]
    say(f"δημοσιευμένη έκδοση: {old}")
    kill()
    app.run_setup(candidate)
    app.check_version_by_starting(CURRENT)


def main():
    work = Path(sys.argv[1]).resolve()
    published = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    work.mkdir(parents=True, exist_ok=True)
    say(f"χτίσιμο {CURRENT} και {NEW}")
    old, new = build(work, CURRENT), build(work, NEW)
    feed = Feed(new)
    plan = [("now", old, scenario_install_now), ("exit", old, scenario_exit),
            ("slow", old, lambda a: scenario_exit_while_downloading(a, feed)),
            ("reopen", old, scenario_open_during_install)]
    if published:
        plan.append(("published", published, lambda a: scenario_from_published(a, old)))
    failed = []
    for name, setup, scenario in plan:
        say(f"===== σενάριο {name}")
        app = None
        try:
            app = Install(work, name, setup)
            scenario(app)
            say(f"ΠΕΡΑΣΕ {name}")
        except Exception as e:  # noqa: BLE001
            failed.append(name)
            say(f"ΑΠΕΤΥΧΕ {name}: {type(e).__name__}: {e}")
            if app:
                app.dump()
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/IM", "PriceTracker.exe"], capture_output=True)
            subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
                            "Where-Object { $_.CommandLine -like '*update-window.ps1*' } | "
                            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
            time.sleep(5)
    if failed:
        sys.exit("απέτυχαν: " + ", ".join(failed))
    say(f"πέρασαν όλα τα σενάρια ({len(plan)})")


if __name__ == "__main__":
    main()
