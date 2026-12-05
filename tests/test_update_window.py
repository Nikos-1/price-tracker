"""Η επικοινωνία με το παράθυρο «Γίνεται ενημέρωση» (χωρίς Windows: το PowerShell είναι ψεύτικο)."""
import json
import os
import threading
import time
from pathlib import Path

from pricetracker import updatewindow as uw


def test_opening_the_app_during_an_install_leaves_a_note(tmp_path):
    assert uw.opened_during_install(tmp_path) is False
    marker = tmp_path / "installing.json"
    marker.write_text("\ufeff" + json.dumps({"version": "9.9.9"}), encoding="utf-8")
    assert uw.opened_during_install(tmp_path) is True and (tmp_path / "reopen").exists()
    (tmp_path / "reopen").unlink()
    old = time.time() - 120
    os.utime(marker, (old, old))  # ξεχασμένο σημάδι: δεν κλειδώνει την εφαρμογή
    assert uw.opened_during_install(tmp_path) is False and not (tmp_path / "reopen").exists()
    marker.write_text("{", encoding="utf-8")
    assert uw.opened_during_install(tmp_path) is False


def test_reopen_keeps_the_switches_but_not_the_tray_start():
    argv = ["--tray", "--browser", "--no-check", "--data", r"C:\a b"]
    assert uw.reopen_args(argv) == ["--browser", "--no-check", "--data", r"C:\a b"]
    assert uw.reopen_args([r"--data=C:\x", "--tray"]) == [r"--data=C:\x"]
    assert uw.reopen_args([]) == []


class FakeProcess:
    def __init__(self):
        self.done = threading.Event()
        self.code = 0
        self.killed = False

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise TimeoutError
        return self.code

    def poll(self):
        return self.code if self.done.is_set() else None

    def kill(self):
        self.killed = True
        self.done.set()

    def end(self, code):
        self.code = code
        self.done.set()


class Events:
    def __init__(self):
        self.shown = []
        self.closed = []
        self.shown_event = threading.Event()
        self.closed_event = threading.Event()

    def on_shown(self, ok):
        self.shown.append(ok)
        self.shown_event.set()

    def on_closed(self, how):
        self.closed.append(how)
        self.closed_event.set()


def _open(tmp_path, events, spawned, **kw):
    def popen(cmd, **options):
        proc = FakeProcess()
        spawned.append((cmd, options, proc))
        return proc

    kw.setdefault("platform", "win32")
    return uw.open_update_window({"phase": "download", "version": "9.9.9", "percent": 0, "relaunch": False},
                                 app_name="Price Tracker", app_path=r"C:\a b\PriceTracker.exe",
                                 app_args=["--data", r"C:\d d"], directory=tmp_path, pid=1234,
                                 script="# παράθυρο\n", on_shown=events.on_shown, on_closed=events.on_closed,
                                 popen=popen, **kw)


def _status_file(cmd):
    return Path(cmd[cmd.index("-StatusFile") + 1])


def test_window_is_started_and_followed(tmp_path):
    ev, spawned = Events(), []
    win = _open(tmp_path, ev, spawned)
    cmd, options, proc = spawned[0]
    assert cmd[0].lower().endswith("powershell.exe") and "-Launch" in cmd
    assert cmd[cmd.index("-AppName") + 1] == "Price Tracker" and cmd[cmd.index("-AppPid") + 1] == "1234"
    assert cmd[cmd.index("-AppPath") + 1] == r"C:\a b\PriceTracker.exe"
    assert options["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"  # η νέα εφαρμογή ξεκινά καθαρή
    script = Path(cmd[cmd.index("-File") + 1]).read_bytes()
    assert script.startswith(b"\xef\xbb\xbf") and "παράθυρο".encode("utf-8") in script
    status = json.loads(_status_file(cmd).read_text(encoding="utf-8"))
    assert status["phase"] == "download" and status["appArgs"] == ["--data", r"C:\d d"]
    Path(cmd[cmd.index("-ShownFile") + 1]).write_text("")
    assert ev.shown_event.wait(5) and ev.shown == [True]
    win.send({"phase": "install", "version": "9.9.9"})
    status = json.loads(_status_file(cmd).read_text(encoding="utf-8"))
    assert status["phase"] == "install" and status["appArgs"] == ["--data", r"C:\d d"]
    proc.end(10)
    assert ev.closed_event.wait(5) and ev.closed == ["cancel"]


def test_window_that_never_appears_is_cancelled(tmp_path):
    ev, spawned = Events(), []
    win = _open(tmp_path, ev, spawned, timeout=0.3)
    assert ev.shown_event.wait(5) and ev.shown == [False]
    cmd, _, proc = spawned[0]
    assert proc.killed and json.loads(_status_file(cmd).read_text(encoding="utf-8"))["phase"] == "cancelled"
    win.send({"phase": "install", "version": "9.9.9"})  # αγνοείται: η εφαρμογή πήρε άλλο δρόμο
    assert json.loads(_status_file(cmd).read_text(encoding="utf-8"))["phase"] == "cancelled"


def test_no_window_outside_windows_or_when_powershell_does_not_start(tmp_path):
    ev, spawned = Events(), []
    _open(tmp_path, ev, spawned, platform="linux")
    assert ev.shown_event.wait(5) and ev.shown == [False] and spawned == []

    ev = Events()

    def broken(cmd, **options):
        raise OSError("blocked")

    uw.open_update_window({"phase": "install"}, app_name="x", app_path="", app_args=[], directory=tmp_path, pid=1,
                          script="", on_shown=ev.on_shown, on_closed=ev.on_closed, popen=broken, platform="win32")
    assert ev.shown_event.wait(5) and ev.shown == [False]


def test_old_leftovers_are_cleared(tmp_path):
    old = time.time() - 7200
    for name in ("status-1-1.json", "shown-1-1"):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (old, old))
    log = tmp_path / "update-window.log"
    log.write_bytes(b"line\n" * 100000)
    ev, spawned = Events(), []
    _open(tmp_path, ev, spawned, timeout=0.2)
    ev.shown_event.wait(5)
    assert not (tmp_path / "status-1-1.json").exists() and not (tmp_path / "shown-1-1").exists()
    assert log.stat().st_size <= 128 * 1024 and log.read_bytes().startswith(b"line\n")
