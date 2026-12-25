"""Ενημερώσεις από τα GitHub Releases του repo: έλεγχος, λήψη στο παρασκήνιο και εγκατάσταση.
Το πότε εγκαθίσταται το αποφασίζει η ροή (updateflow.py): ποτέ χωρίς επιλογή του χρήστη."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from . import __version__

log = logging.getLogger(__name__)

REPO = "Nikos-1/price-tracker"
DEFAULT_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
# Άλλη πηγή ενημερώσεων μόνο για δοκιμές από τον κώδικα, ποτέ στο εγκατεστημένο PriceTracker.exe
API_URL = (DEFAULT_API_URL if getattr(sys, "frozen", False)
           else os.environ.get("PRICETRACKER_UPDATE_URL", DEFAULT_API_URL))
ASSET_NAME = "PriceTracker-windows.zip"
CHECK_EVERY_HOURS = 12
# Χωρίς internet (π.χ. ο υπολογιστής μόλις ξύπνησε και το Wi-Fi δεν έχει συνδεθεί): νέα προσπάθεια σύντομα,
# όχι σε 12 ώρες. 15 λεπτά, μετά 30, 60, ως 2 ώρες.
NET_RETRY_MIN = (15, 30, 60, 120)

# Ο πρώτος έλεγχος γίνεται αμέσως στην εκκίνηση (σε λίγα δευτερόλεπτα), πριν από τον έλεγχο προϊόντων
STARTUP_DELAY_S = 3

SETUP_ASSET = "PriceTracker-Setup.exe"

# Τρέχει αφού κλείσει η εφαρμογή: είτε το πρόγραμμα εγκατάστασης αθόρυβα, είτε αντιγραφή των αρχείων (zip).
PS_SCRIPT = r"""
param([int]$ProcId, [string]$Mode, [string]$Src, [string]$Dst, [string]$Exe, [string]$Log, [string]$Scope,
      [string]$FailFile, [switch]$NoRestart, [string]$ExeArgs)
$ErrorActionPreference = 'Continue'
"$(Get-Date -Format s) Αναμονή για κλείσιμο της εφαρμογής ($ProcId), τρόπος: $Mode" | Out-File -Append -Encoding utf8 $Log
try { Wait-Process -Id $ProcId -Timeout 90 -ErrorAction SilentlyContinue } catch {}
Start-Sleep -Seconds 2
if ($Mode -eq 'setup') {
  # /CURRENTUSER για εγκατάσταση στον χρήστη, /ALLUSERS για Program Files (ζητά άδεια διαχειριστή)
  $p = Start-Process -FilePath $Src -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',$Scope,"/DIR=`"$Dst`"" -Wait -PassThru
  "$(Get-Date -Format s) setup exit $($p.ExitCode)" | Out-File -Append -Encoding utf8 $Log
  if ($p.ExitCode -ne 0) { "$($p.ExitCode)" | Out-File -Encoding ascii $FailFile }
} else {
  robocopy $Src $Dst /E /R:10 /W:2 /NFL /NDL /NJH /NJS /NP | Out-File -Append -Encoding utf8 $Log
  $rc = $LASTEXITCODE
  "$(Get-Date -Format s) robocopy exit $rc" | Out-File -Append -Encoding utf8 $Log
  # robocopy: 0-7 = επιτυχία (με ή χωρίς αλλαγές), 8 και πάνω = κάποια αρχεία δεν αντιγράφηκαν
  if ($rc -ge 8) { "$rc" | Out-File -Encoding ascii $FailFile }
}
if ($NoRestart) { exit }  # η ενημέρωση έγινε επειδή ο χρήστης έκλεισε την εφαρμογή
if ($ExeArgs) { Start-Process -FilePath $Exe -ArgumentList $ExeArgs } else { Start-Process -FilePath $Exe }
"""

# Φορητή έκδοση: «εγκαταστάτης» του παραθύρου ενημέρωσης είναι αυτή η αντιγραφή.
COPY_SCRIPT = r"""
param([string]$Src, [string]$Dst, [string]$Log)
Start-Sleep -Seconds 2
robocopy $Src $Dst /E /R:10 /W:2 /NFL /NDL /NJH /NJS /NP | Out-File -Append -Encoding utf8 $Log
# robocopy: 0-7 = επιτυχία (με ή χωρίς αλλαγές), 8 και πάνω = κάποια αρχεία δεν αντιγράφηκαν
if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }
exit 0
"""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def parse_version(v: str) -> tuple:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) if nums else (0,)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    return Path(sys.executable).parent


def install_dir_writable() -> bool:
    """Μπορεί ο χρήστης να γράψει στον φάκελο της εφαρμογής; Όχι στο Program Files χωρίς δικαιώματα διαχειριστή."""
    probe = install_dir() / ".pt-write-test"
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def installed_with_setup() -> bool:
    """Εγκατεστημένο με το PriceTracker-Setup.exe (υπάρχει πρόγραμμα απεγκατάστασης δίπλα στο exe)."""
    return any(install_dir().glob("unins*.exe"))


def powershell_exe() -> str:
    return (os.environ.get("SystemRoot") or r"C:\Windows") + r"\System32\WindowsPowerShell\v1.0\powershell.exe"


def is_network_error(e: BaseException) -> bool:
    """Σφάλμα σύνδεσης (δεν βρέθηκε ο server, δεν υπάρχει δίκτυο, άργησε), όχι λάθος της εφαρμογής."""
    import socket
    import urllib.error

    if isinstance(e, urllib.error.HTTPError):
        return False  # ο server απάντησε
    if isinstance(e, urllib.error.URLError):
        e = e.reason if isinstance(e.reason, BaseException) else e
    return isinstance(e, (socket.gaierror, TimeoutError, ConnectionError)) or (
        isinstance(e, OSError) and getattr(e, "winerror", None) in (11001, 11002, 11004, 10051, 10060, 10065))


class Updater:
    def __init__(self, db, data_dir: Path, worker=None, notify=None):
        self.db = db
        self.dir = Path(data_dir) / "updates"
        self.worker = worker
        self.notify = notify or (lambda msg: None)
        self.flow = None  # UpdateFlow, από το app.py
        self._work = threading.Lock()  # ένας έλεγχος ή μία λήψη κάθε φορά
        self.state = {"supported": is_frozen(), "current": __version__, "latest": None, "available": False,
                      "state": "idle", "message": "", "checked_at": None, "notes": ""}
        self._release = None
        self._stop = threading.Event()
        # Τελείωσε ο πρώτος έλεγχος για νέα έκδοση (και η εγκατάστασή της, αν έγινε): τότε ξεκινά ο έλεγχος προϊόντων
        self.startup_done = threading.Event()

    # ------------------------------------------------------------------ δημόσια
    def status(self) -> dict:
        s = dict(self.state)
        s["flow"] = self.flow.state() if self.flow is not None else None
        s["startup_done"] = self.startup_done.is_set()
        return s

    def start(self):
        threading.Thread(target=self._loop, name="updater", daemon=True).start()
        threading.Thread(target=self._ticker, name="updater-tick", daemon=True).start()

    def stop(self):
        self._stop.set()

    def check_async(self, force=False):
        threading.Thread(target=self._safe, args=(self.check_and_download, force), daemon=True).start()

    def install(self):
        """«Εγκατάσταση τώρα» (μήνυμα ή Ρυθμίσεις)."""
        if self.flow is not None and self.flow.state()["status"] != "none":
            self.flow.install_now()
        else:
            # Περιμένει έναν έλεγχο που τρέχει ήδη στο παρασκήνιο: το κλικ δεν χάνεται
            threading.Thread(target=self._safe, args=(self.check_and_download, True, True), kwargs={"wait": True},
                             daemon=True).start()

    def request_download(self):
        """Από τη ροή, όταν ο χρήστης ζήτησε εγκατάσταση και η έκδοση δεν έχει κατέβει ακόμα."""
        def go():
            self._safe(self._download_current, wait=True)

        threading.Thread(target=go, name="updater-download", daemon=True).start()

    def mark_pending(self, version: str):
        """Ποια έκδοση πάει να εγκατασταθεί: αν η εφαρμογή ξανανοίξει με την παλιά, η εγκατάσταση δεν ολοκληρώθηκε."""
        self.dir.mkdir(parents=True, exist_ok=True)
        self._fail_file().unlink(missing_ok=True)
        (self.dir / "update_pending.txt").write_text(version, encoding="utf-8")

    # ------------------------------------------------------------------ εσωτερικά
    def _loop(self):
        try:
            if self._stop.wait(STARTUP_DELAY_S):  # να προλάβει να ανοίξει το παράθυρο της εφαρμογής
                return
            ok = self._startup()
        finally:
            self.startup_done.set()
        fails = 0
        first = True
        while not self._stop.is_set():
            if not first:
                ok = self._safe(self.check_and_download)
            first = False
            if ok is False:  # δεν υπήρχε σύνδεση: ξανά σε λίγο
                wait = NET_RETRY_MIN[min(fails, len(NET_RETRY_MIN) - 1)] * 60
                fails += 1
            else:
                wait, fails = CHECK_EVERY_HOURS * 3600, 0
            if self._stop.wait(wait):
                return

    def _startup(self):
        """Ο πρώτος έλεγχος στην εκκίνηση: έλεγχος, λήψη και, αν γίνεται, εγκατάσταση πριν από τον έλεγχο προϊόντων.
        Επιστρέφει ό,τι και το _safe."""
        ok = self._safe(self.check_and_download, wait=True)
        if ok is False or self.flow is None or not is_frozen():
            return ok
        try:
            if not self.flow.install_at_startup():
                return ok
            log.info("update: installing at startup, product check waits")
            # Η εφαρμογή κλείνει για την εγκατάσταση και ανοίγει ξανά με τη νέα έκδοση. Αν ο χρήστης πατήσει
            # «Ακύρωση» ή η εγκατάσταση δεν ξεκινήσει, η αναμονή τελειώνει και ξεκινά ο έλεγχος προϊόντων.
            while self.flow.in_progress() and not self.flow.installing and not self._stop.wait(1):
                pass
            while self.flow.installing and not self._stop.wait(1):
                pass  # η εφαρμογή κλείνει: κανένας έλεγχος προϊόντων με την παλιά έκδοση
        except Exception:  # noqa: BLE001
            log.exception("update at startup failed")
        return ok

    def _ticker(self):
        while not self._stop.wait(2):
            if self.flow is not None:
                try:
                    self.flow.tick()
                except Exception:  # noqa: BLE001
                    log.exception("update tick failed")

    def _safe(self, fn, *args, wait=False):
        """None: έγινε (ή έτρεχε ήδη). False: δεν υπήρχε σύνδεση στο internet. Άλλο σφάλμα: φαίνεται όπως είναι."""
        if not self._work.acquire(blocking=wait):
            return None
        try:
            fn(*args)
            return None
        except Exception as e:  # noqa: BLE001
            if is_network_error(e):
                log.warning("update check: no connection (%s)", e)
                self.state.update(state="idle", message="Δεν υπήρχε σύνδεση στο internet για τον έλεγχο νέας "
                                                         "έκδοσης. Θα ξαναδοκιμάσει σε λίγο.")
                return False
            log.exception("update failed")
            self.state.update(state="error", message=f"Η ενημέρωση απέτυχε: {e}")
            return None
        finally:
            self._work.release()

    def fetch_latest(self) -> dict | None:
        req = urllib.request.Request(API_URL, headers={"Accept": "application/vnd.github+json",
                                                       "User-Agent": f"PriceTracker/{__version__}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode("utf-8"))
        assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
        if ASSET_NAME not in assets and SETUP_ASSET not in assets:
            return None
        return {"version": data.get("tag_name", "").lstrip("v"), "url": assets.get(ASSET_NAME),
                "sha_url": assets.get(ASSET_NAME + ".sha256"), "setup_url": assets.get(SETUP_ASSET),
                "setup_sha_url": assets.get(SETUP_ASSET + ".sha256"), "notes": data.get("body") or ""}

    def check(self) -> bool:
        self.state.update(state="checking", message="Έλεγχος για νέα έκδοση…")
        rel = self.fetch_latest()
        self.state["checked_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        if not rel:
            self.state.update(state="idle", message="Δεν βρέθηκε έκδοση για λήψη")
            return False
        self.state["latest"] = rel["version"]
        newer = parse_version(rel["version"]) > parse_version(__version__)
        self.state.update(available=newer, notes=rel["notes"][:2000])
        self._release = rel if newer else None
        self.state.update(state="idle", message=(f"Υπάρχει νέα έκδοση {rel['version']}" if newer
                                                  else "Έχεις την τελευταία έκδοση"))
        return newer

    def check_and_download(self, force=False, wanted=False):
        """Έλεγχος και λήψη στο παρασκήνιο. wanted: ο χρήστης ζήτησε ήδη «Εγκατάσταση τώρα»."""
        if not self.check():
            return
        if not is_frozen() or self.flow is None:
            self.state["message"] += " (η αυτόματη εγκατάσταση γίνεται μόνο στο PriceTracker.exe)"
            return
        ver = self._release["version"]
        self.flow.set_install_failed(ver if self._failed_version() == ver else None)
        if self.flow.has(ver):
            self._say_ready(ver)
            if wanted:
                self.flow.install_now()
            return
        if not wanted and not self.db.get_settings().get("auto_update", True):
            self.flow.available(ver, False)
            return
        self.flow.available(ver, True)
        if wanted:
            self.flow.install_now()
        self._download_current()

    def _say_ready(self, version: str):
        self.state.update(state="idle", message=f"Η νέα έκδοση {version} είναι έτοιμη για εγκατάσταση")

    def _download_current(self):
        try:
            if self._release is None and not self.check():
                raise RuntimeError("Δεν βρέθηκε νέα έκδοση")
            rel = self._release
            if self.flow.has(rel["version"]):
                return
            plan = self.install_plan(rel, self.flow.progress)
        except Exception:
            self.flow.download_failed()
            raise
        self._say_ready(rel["version"])
        self.flow.downloaded(rel["version"], plan)

    def install_plan(self, rel: dict, progress=None) -> dict:
        """Κατεβάζει ό,τι χρειάζεται και λέει πώς εγκαθίσταται: τι τρέχει το παράθυρο ενημέρωσης."""
        target = install_dir()
        if installed_with_setup() and rel.get("setup_url"):
            src = self.download_setup(rel, progress)
            # /CURRENTUSER για εγκατάσταση στον χρήστη, /ALLUSERS για Program Files (ζητά άδεια διαχειριστή)
            scope = "/CURRENTUSER" if install_dir_writable() else "/ALLUSERS"
            args = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", scope, f"/DIR={target}",
                    f"/LOG={self.dir / 'setup.log'}"]
            # Αν κάτι κρατά τα αρχεία (π.χ. άνοιγμα της εφαρμογής ακριβώς τώρα), ο εγκαταστάτης εγκαταλείπει με
            # κωδικό 5. Στη δεύτερη προσπάθεια κλείνει ο ίδιος ό,τι τα κρατά.
            return {"mode": "setup", "src": str(src), "installer": str(src), "args": args,
                    "retry_args": args + ["/FORCECLOSEAPPLICATIONS"]}
        src = self.download(rel, progress)
        script = self.dir / "copy_update.ps1"
        script.write_text(COPY_SCRIPT, encoding="utf-8-sig")
        return {"mode": "copy", "src": str(src), "installer": powershell_exe(),
                "args": ["-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script),
                         "-Src", str(src), "-Dst", str(target), "-Log", str(self.dir / "update.log")]}

    def _fail_file(self) -> Path:
        return self.dir / "update_failed.txt"

    def _failed_version(self) -> str | None:
        """Αν η τελευταία σιωπηλή εγκατάσταση απέτυχε, ποια έκδοση ήταν."""
        f, pending = self._fail_file(), self.dir / "update_pending.txt"
        want = pending.read_text(encoding="utf-8").strip() if pending.exists() else None
        if want and parse_version(want) <= parse_version(__version__):
            # Η ενημέρωση πέτυχε: καθαρισμός, ώστε να μη μετρήσει ποτέ ως αποτυχία
            pending.unlink(missing_ok=True)
            f.unlink(missing_ok=True)
            return None
        if want:
            # Ξεκίνησε η εγκατάσταση, αλλά η εφαρμογή ξανάνοιξε με την παλιά έκδοση: απέτυχε
            # (ανεξάρτητα από το πόση ώρα πέρασε, αλλιώς λήψη-κλείσιμο-αποτυχία ξανά και ξανά)
            return want
        return "?" if f.exists() else None

    def _fetch(self, url: str, sha_url: str | None, dest: Path, progress=None) -> Path:
        if not sha_url:  # χωρίς έλεγχο ακεραιότητας δεν εγκαθίσταται τίποτα
            raise RuntimeError("Η νέα έκδοση δεν έχει αρχείο ελέγχου (.sha256), δεν εγκαθίσταται")
        self.dir.mkdir(parents=True, exist_ok=True)
        headers = {"User-Agent": f"PriceTracker/{__version__}"}
        with urllib.request.urlopen(urllib.request.Request(sha_url, headers=headers), timeout=30) as r:
            expected = r.read().decode().split()[0].strip().lower()
        if dest.exists() and _sha256(dest) == expected:  # κατέβηκε ήδη, π.χ. πριν από επανεκκίνηση
            if progress:
                progress(100)
            return dest
        part = dest.with_name(dest.name + ".part")
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=300) as r, \
                open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while chunk := r.read(65536):
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(99, done * 100 // total))
        if _sha256(part) != expected:
            part.unlink(missing_ok=True)
            raise RuntimeError("Το αρχείο της ενημέρωσης δεν πέρασε τον έλεγχο ακεραιότητας")
        os.replace(part, dest)
        if progress:
            progress(100)
        return dest

    def download_setup(self, rel: dict, progress=None) -> Path:
        self.state.update(state="downloading", message=f"Λήψη έκδοσης {rel['version']}…")
        return self._fetch(rel["setup_url"], rel.get("setup_sha_url"),
                           self.dir / f"PriceTracker-Setup-{rel['version']}.exe", progress)

    def download(self, rel: dict, progress=None) -> Path:
        if not rel.get("url"):
            raise RuntimeError("Η νέα έκδοση δεν έχει αρχείο zip")
        self.state.update(state="downloading", message=f"Λήψη έκδοσης {rel['version']}…")
        zpath = self._fetch(rel["url"], rel.get("sha_url"), self.dir / f"PriceTracker-{rel['version']}.zip",
                            progress)
        target = self.dir / f"PriceTracker-{rel['version']}"
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        with zipfile.ZipFile(zpath) as z:
            for m in z.namelist():  # προστασία από διαδρομές έξω από τον φάκελο
                if m.startswith(("/", "\\")) or ".." in Path(m).parts:
                    raise RuntimeError("Μη έγκυρο αρχείο ενημέρωσης")
            z.extractall(target)
        zpath.unlink(missing_ok=True)
        if not (target / "PriceTracker.exe").exists():
            raise RuntimeError("Το πακέτο της ενημέρωσης δεν περιέχει το PriceTracker.exe")
        return target

    def launch_installer(self, src, mode: str = "copy", relaunch: bool = True):
        """Αθόρυβη εγκατάσταση αφού κλείσει η εφαρμογή. Μόνο όταν δεν ανοίγει το παράθυρο ενημέρωσης."""
        target = install_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        script = self.dir / "apply_update.ps1"
        script.write_text(PS_SCRIPT, encoding="utf-8-sig")
        cmd = [powershell_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
               "-File", str(script), "-ProcId", str(os.getpid()), "-Mode", mode, "-Src", str(src),
               "-Dst", str(target), "-Exe", str(target / "PriceTracker.exe"),
               "-Log", str(self.dir / "update.log"),
               "-Scope", "/CURRENTUSER" if install_dir_writable() else "/ALLUSERS",
               "-FailFile", str(self._fail_file())]
        if not relaunch:
            cmd.append("-NoRestart")
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: κανένα παράθυρο κονσόλας
        subprocess.Popen(cmd, creationflags=flags, close_fds=True,
                         env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
