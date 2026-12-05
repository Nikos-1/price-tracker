"""Ανοίγει το παράθυρο «Γίνεται ενημέρωση» (update_window.ps1) με το Windows PowerShell και του γράφει
την κατάσταση σε αρχείο. Το παράθυρο ζει και αφού κλείσει η εφαρμογή."""
from __future__ import annotations

import itertools
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

# Το «installing.json» το κρατά το παράθυρο όσο τρέχει ο εγκαταστάτης και το ανανεώνει συνέχεια.
MARKER, REOPEN, MARKER_FRESH_S = "installing.json", "reopen", 30
LEFTOVERS, LEFTOVER_S = ("status-*.json", "status-*.json.tmp", "shown-*"), 3600
LOG, LOG_MAX = "update-window.log", 256 * 1024
CREATE_NO_WINDOW = 0x08000000

_opened = itertools.count(1)


def opened_during_install(directory: Path, now: float | None = None) -> bool:
    """True: αυτή τη στιγμή γίνεται εγκατάσταση, οπότε η εφαρμογή δεν πρέπει να ανοίξει τώρα. Αφήνει στο
    παράθυρο σημείωμα να την ανοίξει όταν τελειώσει. Ένα ξεχασμένο σημάδι δεν μετράει."""
    try:
        marker = Path(directory) / MARKER
        if abs((time.time() if now is None else now) - marker.stat().st_mtime) > MARKER_FRESH_S:
            return False
        if not isinstance(json.loads(marker.read_text(encoding="utf-8-sig")).get("version"), str):
            return False
        (Path(directory) / REOPEN).write_text("", encoding="utf-8")
        return True
    except (OSError, ValueError, AttributeError):
        return False


def reopen_args(argv: list[str]) -> list[str]:
    """Οι διακόπτες για να ξανανοίξει η εφαρμογή όπως ήταν. Το «--tray» όχι: όποιος την ξανανοίγει θέλει να τη δει."""
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("--browser", "--no-check") or a.startswith("--data="):
            out.append(a)
        elif a == "--data" and i + 1 < len(argv):
            out += [a, argv[i + 1]]
            i += 1
        i += 1
    return out


def _tidy(directory: Path):
    """Ό,τι άφησε πίσω ένα παράθυρο που κόπηκε βίαια, και το log του όταν μεγαλώσει. Ποτέ δεν σταματά την ενημέρωση."""
    for pattern in LEFTOVERS:
        for f in directory.glob(pattern):
            try:
                if time.time() - f.stat().st_mtime > LEFTOVER_S:
                    f.unlink()
            except OSError:
                pass
    try:
        f = directory / LOG
        if f.stat().st_size <= LOG_MAX:
            return
        tail = f.read_bytes()[-LOG_MAX // 2:]
        f.write_bytes(tail[tail.find(b"\n") + 1:])
    except OSError:
        pass


def _write_status(path: Path, status: dict):
    """Σε προσωρινό αρχείο και μετά μετονομασία, ώστε το παράθυρο να μη διαβάζει ποτέ μισή κατάσταση.
    Όσο το διαβάζει (ή το κρατά το antivirus) η μετονομασία αποτυγχάνει για λίγο: ξαναδοκιμή."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    for attempt in range(21):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 20:
                raise
            time.sleep(0.025)


class _Window:
    def __init__(self, status_file: Path | None, app_args: list[str]):
        self.status_file = status_file
        self.app_args = app_args
        self.abandoned = False

    def full(self, status: dict) -> dict:
        return {**status, "appArgs": self.app_args} if self.app_args else dict(status)

    def send(self, status: dict):
        if self.status_file is not None and not self.abandoned:
            _write_status(self.status_file, self.full(status))


def _later(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def open_update_window(status: dict, *, app_name: str, app_path: str, app_args: list[str], directory: Path, pid: int,
                       script: str, on_shown, on_closed, popen=subprocess.Popen, platform: str = sys.platform,
                       timeout: float = 30.0) -> _Window:
    """on_shown(True/False): αν φάνηκε το παράθυρο. on_closed("cancel"/"exit"): όταν κλείσει.
    Σε πολύ αργό υπολογιστή το PowerShell αργεί: το περιμένουμε 30 δευτερόλεπτα."""
    if platform != "win32":
        _later(on_shown, False)
        return _Window(None, [])
    directory = Path(directory)
    stamp = f"{int(time.time() * 1000)}-{next(_opened)}"
    ps1, status_file, shown_file = (directory / "update-window.ps1", directory / f"status-{stamp}.json",
                                    directory / f"shown-{stamp}")
    window = _Window(status_file, list(app_args))
    started = time.monotonic()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        _tidy(directory)
        # Με BOM: αλλιώς το Windows PowerShell 5.1 διαβάζει λάθος τα ελληνικά του script.
        ps1.write_text(script.lstrip("\ufeff"), encoding="utf-8-sig")
        _write_status(status_file, window.full(status))
        exe = (os.environ.get("SystemRoot") or r"C:\Windows") + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
        cmd = [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), "-Launch", "-AppName", app_name]
        if app_path:
            cmd += ["-AppPath", app_path]
        cmd += ["-StatusFile", str(status_file), "-ShownFile", str(shown_file), "-LogFile", str(directory / LOG),
                "-AppPid", str(pid)]
        child = popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                      close_fds=True, creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                      env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except Exception as e:  # noqa: BLE001
        log.warning("update window did not start: %s", e)
        _later(on_shown, False)
        return window

    def watch():
        while not shown_file.exists():
            if child.poll() is not None:
                break
            if time.monotonic() - started > timeout:
                # Ένα παράθυρο που θα εμφανιστεί αργά πρέπει να φύγει: η εφαρμογή πήρε ήδη τον άλλο δρόμο.
                window.abandoned = True
                try:
                    _write_status(status_file, window.full({**status, "phase": "cancelled"}))
                except OSError:
                    pass
                child.kill()
                log.warning("update window not shown after %.0f s", timeout)
                on_shown(False)
                return
            time.sleep(0.1)
        ok = shown_file.exists()
        log.info("update window %s after %.1f s", "shown" if ok else "ended before it was shown",
                 time.monotonic() - started)
        on_shown(ok)
        code = child.wait()
        on_closed("cancel" if code == 10 else "exit")

    _later(watch)
    return window
