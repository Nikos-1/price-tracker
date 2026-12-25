"""Το πραγματικό παράθυρο στα Windows, με ψεύτικο εγκαταστάτη (ένα Python script)."""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from pricetracker import updatewindow as uw

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="μόνο στα Windows")

SCRIPT = Path(__file__).resolve().parent.parent / "pricetracker" / "update_window.ps1"
RECORD = "import json, sys; open(sys.argv[1], 'w', encoding='utf-8').write(json.dumps(sys.argv[2:]))\n"


def _wait_file(path, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if path.exists() and path.stat().st_size:
            return json.loads(path.read_text(encoding="utf-8"))
        time.sleep(0.2)
    return None


# Ψεύτικος εγκαταστάτης που δεν μπορεί να αλλάξει τα αρχεία τις πρώτες N φορές (κωδικός 5 του Inno Setup).
BUSY = ("import sys; from pathlib import Path\n"
        "runs = Path(sys.argv[1]); n = len(runs.read_text(encoding='utf-8').splitlines()) if runs.exists() else 0\n"
        "with runs.open('a', encoding='utf-8') as f: f.write(sys.argv[3] + '\\n')\n"
        "raise SystemExit(5 if n < int(sys.argv[2]) else 0)\n")


def _run(tmp_path, relaunch, installer_code=0, switches=("--data", r"C:\φάκελος με κενά"), busy=None):
    work = tmp_path / "φάκελος με κενά"
    work.mkdir()
    record = work / "record.py"
    record.write_text(RECORD, encoding="utf-8")
    installed, reopened = work / "installed.json", work / "reopened.json"
    app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])  # «η εφαρμογή»
    shown, closed = threading.Event(), threading.Event()
    result = {}

    def on_shown(ok):
        result["shown"] = ok
        shown.set()

    def on_closed(how):
        result["closed"] = how
        closed.set()

    try:
        win = uw.open_update_window(
            {"phase": "install", "version": "9.9.9", "percent": 100, "relaunch": relaunch},
            app_name="Price Tracker", app_path=sys.executable, app_args=[str(record), str(reopened), *switches],
            directory=work / "updates", pid=app.pid, script=SCRIPT.read_text(encoding="utf-8-sig"),
            on_shown=on_shown, on_closed=on_closed)
        assert shown.wait(45) and result["shown"], _log(work)
        args = [str(record), str(installed), "/VERYSILENT", rf"/DIR={work}\Price Tracker"]
        if installer_code:
            args = ["-c", f"raise SystemExit({installer_code})"]
        extra = {}
        if busy is not None:
            (work / "busy.py").write_text(BUSY, encoding="utf-8")
            args = [str(work / "busy.py"), str(work / "runs.txt"), str(busy), "first"]
            extra = {"retryArgs": args[:-1] + ["second /FORCECLOSEAPPLICATIONS"]}
        win.send({"phase": "install", "version": "9.9.9", "percent": 100, "relaunch": relaunch,
                  "installer": sys.executable, "args": args, **extra})
        time.sleep(1.5)
        assert not installed.exists(), "ο εγκαταστάτης ξεκίνησε πριν κλείσει η εφαρμογή"
        # Το σημάδι του πραγματικού παραθύρου: το γράφει μόλις διαβάσει το μήνυμα, που σε αργό μηχάνημα παίρνει
        # πάνω από 1,5 δευτ. (έτσι απέτυχε μία φορά στο GitHub).
        deadline = time.time() + 20
        while not uw.opened_during_install(work / "updates") and time.time() < deadline:
            time.sleep(0.2)
        assert uw.opened_during_install(work / "updates") is True, _log(work)
        (work / "updates" / "reopen").unlink(missing_ok=True)
    finally:
        app.kill()
        app.wait()
    return work, installed, reopened, closed, result


def _log(work):
    f = work / "updates" / "update-window.log"
    return f.read_text(encoding="utf-8", errors="replace") if f.exists() else "(χωρίς log)"


def test_install_after_the_app_exits_without_opening_it(tmp_path):
    work, installed, reopened, closed, result = _run(tmp_path, relaunch=False)
    assert _wait_file(installed) == ["/VERYSILENT", rf"/DIR={work}\Price Tracker"], _log(work)
    assert closed.wait(30) and result["closed"] == "exit", _log(work)
    assert "installed" in _log(work)
    time.sleep(3)
    assert not reopened.exists()


def test_install_now_opens_the_app_again_with_its_switches(tmp_path):
    work, installed, reopened, closed, result = _run(tmp_path, relaunch=True)
    assert _wait_file(installed) is not None, _log(work)
    assert _wait_file(reopened) == ["--data", r"C:\φάκελος με κενά"], _log(work)
    assert closed.wait(30) and result["closed"] == "exit", _log(work)
    assert not (work / "updates" / "installing.json").exists()


def _close_windows(tmp_path):
    subprocess.run(["taskkill", "/F", "/FI", "WINDOWTITLE eq Γίνεται ενημέρωση"], capture_output=True)
    for line in subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | "
             f"Where-Object {{ $_.CommandLine -like '*{tmp_path.name}*' }} | "
             "ForEach-Object { Stop-Process -Id $_.ProcessId -Force; $_.ProcessId }"],
            capture_output=True, text=True).stdout.split():
        print("κλείσιμο παραθύρου", line)


def test_files_in_use_are_tried_once_more_and_then_the_app_opens(tmp_path):
    work, _, reopened, closed, result = _run(tmp_path, relaunch=True, busy=1)
    assert _wait_file(reopened) is not None, _log(work)
    assert closed.wait(30) and result["closed"] == "exit", _log(work)
    assert (work / "runs.txt").read_text(encoding="utf-8").splitlines() == ["first", "second /FORCECLOSEAPPLICATIONS"]
    assert "trying again" in _log(work) and "installed" in _log(work)
    assert not (work / "updates" / "installing.json").exists()


def test_files_still_in_use_are_not_tried_a_third_time(tmp_path):
    work, _, reopened, closed, _ = _run(tmp_path, relaunch=True, busy=5)
    try:
        assert _wait_file(reopened) is not None, _log(work)
        time.sleep(8)
        assert len((work / "runs.txt").read_text(encoding="utf-8").splitlines()) == 2, _log(work)
        assert "install failed 5" in _log(work) and not closed.is_set()
    finally:
        _close_windows(tmp_path)


def test_failed_installer_keeps_the_window_with_a_message(tmp_path):
    work, _, reopened, closed, _ = _run(tmp_path, relaunch=True, installer_code=3)
    assert _wait_file(reopened) is not None, _log(work)  # μετά το «Εγκατάσταση τώρα» η εφαρμογή ανοίγει ξανά
    assert "install failed 3" in _log(work)
    assert not closed.wait(3), "το μήνυμα αποτυχίας πρέπει να μένει"
    _close_windows(tmp_path)
