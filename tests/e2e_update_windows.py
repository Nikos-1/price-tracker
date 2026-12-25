"""Πραγματική αναβάθμιση στα Windows: δύο εγκαταστάτες (τρέχων κώδικας και μια «99.0.0») χτισμένοι να
ενημερώνονται από τοπικό server. Μόνο για το GitHub Actions: κλείνει όποιο PriceTracker.exe τρέχει.

    python tests/e2e_update_windows.py <φάκελος εργασίας> [<δημοσιευμένο PriceTracker-Setup.exe> [<παλιό, μόνο για τον χρήστη>]]

Ο νέος installer εγκαθιστά για όλους τους χρήστες (Program Files\\Business Tools\\PriceTracker) και αφαιρεί μόνος του την
παλιά εγκατάσταση του χρήστη (ως την 0.9.0, %LOCALAPPDATA%\\Programs\\PriceTracker).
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
FEED = None  # ο Feed του main()
NEW = "99.0.0"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
SILENT_PER_USER = SILENT + ["/CURRENTUSER"]  # η δημοσιευμένη έκδοση εγκαθίσταται μόνο για τον χρήστη
APP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F3B2C1E-7A4D-4F0B-9C2E-5D8A1B3E7F42}_is1"
PROGRAM_FILES = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
NEW_DIR = PROGRAM_FILES / "Business Tools" / "PriceTracker"
LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
OLD_DIR = LOCAL / "Programs" / "PriceTracker"
START_MENU = (Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" /
              "Programs" / "Business Tools")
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
        # Η νέα έκδοση φαίνεται μόνο όταν το θέλει το σενάριο: αλλιώς ο έλεγχος της εκκίνησης θα την εγκαθιστούσε
        # αμέσως (σενάριο startup) και τα άλλα σενάρια δεν θα έφταναν ποτέ στο «Εγκατάσταση τώρα» ή στην Έξοδο.
        self.offer = False
        feed = self
        base = f"http://127.0.0.1:{FEED_PORT}"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/latest":
                    body = json.dumps({"tag_name": "v" + (NEW if feed.offer else CURRENT), "body": "", "assets": [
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


def running_from(directory: Path) -> bool:
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                          "Get-Process PriceTracker -ErrorAction SilentlyContinue | ForEach-Object { $_.Path }"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    return str(directory / "PriceTracker.exe").lower() in out.lower()


def kill():
    subprocess.run(["taskkill", "/F", "/T", "/IM", "PriceTracker.exe"], capture_output=True)
    wait("η εφαρμογή έκλεισε", lambda: not running() and status() is None, 30)


class Install:
    """Μια εγκατάσταση σε φάκελο με κενά και ελληνικά, με δικό της φάκελο δεδομένων."""

    def __init__(self, work: Path, name: str, setup: Path, per_user: bool = False):
        self.dir = work / "pt e2e" / name / "Price Tracker"
        self.data = work / "pt e2e" / name / "τα δεδομένα"
        self.data.mkdir(parents=True)
        Database(self.data / "pricetracker.db").create_product("E2E")
        self.run_setup(setup, per_user)

    def run_setup(self, setup, per_user: bool = False):
        subprocess.run([str(setup), *(SILENT_PER_USER if per_user else SILENT), f"/DIR={self.dir}"], check=True,
                       timeout=300)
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


def startup_check_done():
    wait("τελείωσε ο έλεγχος της εκκίνησης", lambda: ((status() or {}).get("update") or {}).get("startup_done"), 60)


def ready(app):
    startup_check_done()
    FEED.offer = True
    api("/api/update/check", method="POST")
    wait("η νέα έκδοση κατέβηκε και περιμένει", lambda: flow_status().get("status") == "ready", 240)


def scenario_startup(app: Install, feed: Feed):
    """Νέα έκδοση ήδη στο άνοιγμα: εγκαθίσταται πρώτα και η εφαρμογή ανοίγει ξανά με αυτήν."""
    feed.offer = True
    proc = app.start()
    proc.wait(timeout=240)
    wait("η εφαρμογή ξανάνοιξε με τη νέα έκδοση", lambda: (status() or {}).get("version") == NEW, 240)
    assert app.has_product(), "χάθηκαν δεδομένα"
    wait("το παράθυρο τελείωσε", lambda: "installed" in app.log(), 30)
    assert "phase install" in app.log()
    kill()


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
    startup_check_done()  # χωρίς νέα έκδοση
    feed.offer = True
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
    assert not reg_exists("HKCU", APP_KEY), "έμεινε εγγραφή εγκατάστασης χρήστη"
    assert reg_exists("HKLM", APP_KEY), "ο νέος installer δεν εγκατέστησε για όλους τους χρήστες"
    app.check_version_by_starting(CURRENT)


def reg_exists(hive: str, key: str, value: str | None = None) -> bool:
    cmd = ["reg", "query", f"{hive}\\{key}"] + (["/v", value] if value else [])
    return subprocess.run(cmd, capture_output=True).returncode == 0


def reg_value(hive: str, key: str, value: str) -> str:
    out = subprocess.run(["reg", "query", f"{hive}\\{key}", "/v", value], capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    return out


def documents_dir() -> Path:
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "[Environment]::GetFolderPath('MyDocuments')"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    return Path(out)


def clean_real_folders(docs: Path):
    """Ό,τι αγγίζει το σενάριο των πραγματικών φακέλων: πρόγραμμα, δεδομένα, μενού Έναρξη."""
    subprocess.run(["taskkill", "/F", "/T", "/IM", "PriceTracker.exe"], capture_output=True)
    for unins in (NEW_DIR / "unins000.exe", OLD_DIR / "unins000.exe"):
        if unins.exists():
            subprocess.run([str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES"], timeout=120)
    time.sleep(3)
    for d in (docs / "PriceTracker", docs / "Business Tools" / "PriceTracker", LOCAL / "PriceTracker",
              NEW_DIR.parent, OLD_DIR, START_MENU):
        shutil.rmtree(d, ignore_errors=True)


def install_legacy(legacy: Path) -> Path:
    """Όπως έχει ο χρήστης μιας παλιάς έκδοσης: εγκατάσταση στο %LOCALAPPDATA%\\Programs, με αυτόματη εκκίνηση,
    δεδομένα στα Έγγραφα και στο AppData. Επιστρέφει τον φάκελο Έγγραφα."""
    docs = documents_dir()
    clean_real_folders(docs)
    subprocess.run([str(legacy), *SILENT_PER_USER, "/TASKS=autostart"], check=True, timeout=300)
    assert (OLD_DIR / "PriceTracker.exe").exists(), "δεν εγκαταστάθηκε η παλιά έκδοση στο " + str(OLD_DIR)
    assert reg_exists("HKCU", APP_KEY)
    assert reg_exists("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "PriceTracker")
    shots = docs / "PriceTracker" / "Προϊόντα" / "2026-11-10 E2E"
    shots.mkdir(parents=True)
    (shots / "shot.jpg").write_bytes(b"jpg")
    (docs / "PriceTracker" / "Ρυθμίσεις.json").write_text("{}", encoding="utf-8")
    (LOCAL / "PriceTracker").mkdir(parents=True, exist_ok=True)
    Database(LOCAL / "PriceTracker" / "pricetracker.db").create_product("E2E")
    return docs


def run_setup_like_the_old_version(candidate: Path, work: Path, name: str):
    """Ο νέος installer με τα ορίσματα της παλιάς έκδοσης (/CURRENTUSER και /DIR με τον δικό της φάκελο).
    Χωρίς -Wait: αυτό θα περίμενε και την εφαρμογή που ανοίγει ο installer, ώσπου να κλείσει."""
    log = work / f"{name}-setup.log"
    cmd = (f"$p = Start-Process -FilePath '{candidate}' -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',"
           f"'/CURRENTUSER','/DIR=\"{OLD_DIR}\"','/LOG=\"{log}\"' -PassThru; $null = $p.Handle; $p.WaitForExit(); exit $p.ExitCode")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", cmd], timeout=300)
    if log.exists():
        print(f"----- {log.name}\n" + log.read_text(encoding="utf-8", errors="replace")[-3000:], flush=True)
    assert r.returncode == 0, f"ο installer τελείωσε με κωδικό {r.returncode}"


def scenario_legacy_default(legacy: Path, candidate: Path, work: Path):
    """Αναβάθμιση από την παλιά εγκατάσταση χρήστη, όπως την κάνει η παλιά έκδοση (0.8.x: πάντα ξανανοίγει)."""
    docs = install_legacy(legacy)
    run_setup_like_the_old_version(candidate, work, "legacy")
    # νέα θέση, καμία παλιά
    assert (NEW_DIR / "PriceTracker.exe").exists(), "δεν εγκαταστάθηκε στο " + str(NEW_DIR)
    assert not (OLD_DIR / "PriceTracker.exe").exists(), "έμεινε η παλιά εγκατάσταση στο " + str(OLD_DIR)
    assert not reg_exists("HKCU", APP_KEY), "έμεινε η εγγραφή της παλιάς εγκατάστασης στο μητρώο του χρήστη"
    assert reg_exists("HKLM", APP_KEY), "δεν υπάρχει εγγραφή για όλους τους χρήστες"
    assert (START_MENU / "Price Tracker.lnk").exists(), "δεν υπάρχει συντόμευση στο μενού Έναρξη\\Business Tools"
    run_value = reg_value("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "PriceTracker")
    assert str(NEW_DIR) in run_value, "η αυτόματη εκκίνηση δεν δείχνει τη νέα θέση: " + run_value
    # η παλιά έκδοση θα άνοιγε τη διαγραμμένη παλιά θέση: την ανοίγει ο εγκαταστάτης από τη νέα
    wait("ο εγκαταστάτης άνοιξε την εφαρμογή από τη νέα θέση", lambda: running_from(NEW_DIR), 60)
    kill()
    # η εφαρμογή ανοίγει από τη νέα θέση και βρίσκει τα δεδομένα στη νέα θέση
    env = {**os.environ, "PRICETRACKER_PORT": str(APP_PORT)}
    subprocess.Popen([str(NEW_DIR / "PriceTracker.exe"), "--tray", "--no-check"], env=env)
    wait("η εφαρμογή ξεκίνησε από το Program Files", status, 90)
    assert status()["version"] == CURRENT
    assert any(p.get("name") == "E2E" for p in api("/api/products")), "χάθηκαν δεδομένα"
    kill()
    moved = docs / "Business Tools" / "PriceTracker"
    assert (moved / "Προϊόντα" / "2026-11-10 E2E" / "shot.jpg").exists(), "δεν μεταφέρθηκαν τα αρχεία στα Έγγραφα"
    assert not (docs / "PriceTracker").exists(), "έμεινε ο παλιός φάκελος Έγγραφα\\PriceTracker"
    # απεγκατάσταση: φεύγει το πρόγραμμα, μένουν τα δεδομένα
    subprocess.run([str(NEW_DIR / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES"], timeout=120)
    wait("φεύγει το πρόγραμμα", lambda: not (NEW_DIR / "PriceTracker.exe").exists(), 60)
    assert (moved / "Προϊόντα" / "2026-11-10 E2E" / "shot.jpg").exists(), "η απεγκατάσταση έσβησε τα δεδομένα"


def scenario_legacy_exit(legacy: Path, candidate: Path, work: Path):
    """Η 0.9.0 εγκαθιστά στην Έξοδο: το παράθυρο ενημέρωσής της κρατά το installing.json και η εφαρμογή δεν ξανανοίγει."""
    install_legacy(legacy)
    updates = LOCAL / "PriceTracker" / "updates"
    updates.mkdir(parents=True, exist_ok=True)
    (updates / "installing.json").write_text(json.dumps({"version": NEW}), encoding="utf-8")
    (updates / "status-1765000000000-1.json").write_text(json.dumps({"phase": "install", "version": NEW, "relaunch": False}),
                                            encoding="utf-8")
    run_setup_like_the_old_version(candidate, work, "legacy-exit")
    assert (NEW_DIR / "PriceTracker.exe").exists(), "δεν εγκαταστάθηκε στο " + str(NEW_DIR)
    time.sleep(10)
    assert not running(), "η εφαρμογή άνοιξε, ενώ ο χρήστης την είχε κλείσει"


def run_scenario(name: str, fn) -> bool:
    """Τρέχει ένα σενάριο· επιστρέφει True αν πέρασε. Μετά κλείνει ό,τι έμεινε ανοιχτό."""
    say(f"===== σενάριο {name}")
    ctx: dict = {}
    ok = True
    try:
        fn(ctx)
        say(f"ΠΕΡΑΣΕ {name}")
    except Exception as e:  # noqa: BLE001
        ok = False
        say(f"ΑΠΕΤΥΧΕ {name}: {type(e).__name__}: {e}")
        if ctx.get("app"):
            ctx["app"].dump()
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/IM", "PriceTracker.exe"], capture_output=True)
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
                        "Where-Object { $_.CommandLine -like '*update-window.ps1*' } | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
        time.sleep(5)
    return ok


def main():
    work = Path(sys.argv[1]).resolve()
    published = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    legacy = Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else None
    work.mkdir(parents=True, exist_ok=True)
    say(f"χτίσιμο {CURRENT} και {NEW}")
    old, new = build(work, CURRENT), build(work, NEW)
    global FEED
    feed = FEED = Feed(new)
    plan = [("startup", old, lambda a: scenario_startup(a, feed)), ("now", old, scenario_install_now), ("exit", old, scenario_exit),
            ("slow", old, lambda a: scenario_exit_while_downloading(a, feed)),
            ("reopen", old, scenario_open_during_install)]
    if published:
        plan.append(("published", published, lambda a: scenario_from_published(a, old)))
    failed = []
    legacy_plan = [("legacy-exit", scenario_legacy_exit), ("legacy-default", scenario_legacy_default)] if legacy else []
    # πρώτα, σε καθαρό μηχάνημα: δουλεύουν με τους πραγματικούς φακέλους του χρήστη
    for name, scenario in legacy_plan:
        if not run_scenario(name, lambda ctx, sc=scenario: sc(legacy, old, work)):
            failed.append(name)

    def install_and_run(ctx, name, setup, scenario):
        feed.offer = False
        ctx["app"] = Install(work, name, setup)
        scenario(ctx["app"])

    for name, setup, scenario in plan:
        if not run_scenario(name, lambda ctx, n=name, st=setup, sc=scenario: install_and_run(ctx, n, st, sc)):
            failed.append(name)
    if failed:
        sys.exit("απέτυχαν: " + ", ".join(failed))
    say(f"πέρασαν όλα τα σενάρια ({len(plan) + len(legacy_plan)})")


if __name__ == "__main__":
    main()
