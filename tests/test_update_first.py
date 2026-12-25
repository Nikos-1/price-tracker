"""Στο άνοιγμα: πρώτα ο έλεγχος για νέα έκδοση και η εγκατάστασή της, μετά ο έλεγχος προϊόντων."""
import threading
import time

from pricetracker import updater as upd
from pricetracker import worker as wk
from pricetracker.db import Database
from pricetracker.worker import Worker
from test_update_flow import Rig


# ------------------------------------------------------------------ ροή
def test_a_downloaded_version_installs_at_startup_and_reopens():
    r = Rig()
    r.ready()
    r.ui.calls.clear()
    assert r.flow.install_at_startup() is True
    assert r.ui.calls == ["hide"] and r.win.first["relaunch"] is True  # ανοίγει ξανά με τη νέα έκδοση
    assert r.flow.in_progress()
    r.win.on_shown(True)
    assert r.ui.calls == ["hide", "pending 9.9.9", "quit"] and r.flow.installing


def test_no_install_at_startup_when_off_black_friday_failed_or_not_downloaded():
    r = Rig()
    r.flow.available("9.9.9", False)  # σβηστή η αυτόματη λήψη
    assert r.flow.install_at_startup() is False
    r = Rig()
    r.ready()
    r.ui.on_close = False  # ρύθμιση κλειστή ή περίοδος Black Friday
    assert r.flow.install_at_startup() is False
    r = Rig()
    r.ready()
    r.flow.set_install_failed("9.9.9")  # απέτυχε την προηγούμενη φορά: όχι σε κάθε άνοιγμα
    assert r.flow.install_at_startup() is False
    r = Rig()
    r.ready()
    r.ui.is_shutting_down = True
    assert r.flow.install_at_startup() is False
    assert r.windows == [] and not r.flow.in_progress()


def test_cancel_at_startup_brings_the_app_back_and_ends_the_wait():
    r = Rig()
    r.ready()
    r.flow.install_at_startup()
    r.win.on_closed("cancel")
    assert r.ui.calls[-1] == "show" and not r.flow.in_progress()


def test_a_busy_worker_queues_the_startup_install():
    r = Rig()
    r.ready()
    r.ui.is_busy = True  # ο χρήστης πρόσθεσε ήδη προϊόν
    assert r.flow.install_at_startup() is True and r.windows == [] and r.flow.in_progress()
    r.ui.is_busy = False
    r.flow.tick()
    assert len(r.windows) == 1


# ------------------------------------------------------------------ updater
class StartupFlow:
    def __init__(self, starts=True, installs=True):
        self.starts, self.installs = starts, installs
        self.installing = False
        self.polls = 0

    def install_at_startup(self):
        return self.starts

    def in_progress(self):
        self.polls += 1
        if self.polls >= 2:
            self.installing = self.installs
            return self.installs
        return True


class FakeStop:
    def __init__(self, limit=10):
        self.n, self.limit = 0, limit

    def wait(self, t):
        self.n += 1
        return self.n > self.limit

    def is_set(self):
        return self.n > self.limit


def _updater(tmp_path, monkeypatch, flow):
    monkeypatch.setattr(upd, "is_frozen", lambda: True)
    u = upd.Updater(Database(tmp_path / "db.sqlite"), tmp_path)
    u.flow = flow
    monkeypatch.setattr(u, "check_and_download", lambda *a, **k: None)
    return u


def test_updater_waits_for_the_install_before_releasing_the_product_check(tmp_path, monkeypatch):
    flow = StartupFlow(starts=True, installs=True)
    u = _updater(tmp_path, monkeypatch, flow)
    u._stop = FakeStop(limit=5)
    u._startup()
    assert flow.installing and u._stop.n > 5  # περίμενε ως το κλείσιμο της εφαρμογής


def test_updater_releases_the_product_check_when_the_install_does_not_happen(tmp_path, monkeypatch):
    flow = StartupFlow(starts=True, installs=False)  # «Ακύρωση»
    u = _updater(tmp_path, monkeypatch, flow)
    u._stop = FakeStop(limit=50)
    u._startup()
    assert u._stop.n < 50 and not flow.installing


def test_updater_without_a_new_version_releases_at_once(tmp_path, monkeypatch):
    flow = StartupFlow(starts=False)
    u = _updater(tmp_path, monkeypatch, flow)
    u._stop = FakeStop(limit=0)
    u._startup()
    assert flow.polls == 0 and u._stop.n == 0


def test_startup_done_is_set_even_when_the_check_crashes(tmp_path, monkeypatch):
    u = upd.Updater(Database(tmp_path / "db.sqlite"), tmp_path)
    monkeypatch.setattr(upd, "STARTUP_DELAY_S", 0)

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(u, "_startup", boom)
    t = threading.Thread(target=lambda: _swallow(u._loop), daemon=True)
    t.start()
    assert u.startup_done.wait(5)
    u.stop()


def _swallow(fn):
    try:
        fn()
    except RuntimeError:
        pass


# ------------------------------------------------------------------ worker
def _worker(tmp_path):
    w = Worker(Database(tmp_path / "db.sqlite"), tmp_path)
    w.enqueued = []
    w.enqueue = lambda kind, **kw: w.enqueued.append(kind) or True
    w._thread = threading.Thread(target=lambda: None)
    w._sched = threading.Thread(target=lambda: None)
    return w


def _until(cond, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_product_check_waits_for_the_update_check(tmp_path):
    w = _worker(tmp_path)
    gate = threading.Event()
    w.start(check_on_start=True, after=gate)
    assert _until(lambda: w.status["waiting_update"])
    time.sleep(0.2)
    assert "check_all" not in w.enqueued
    gate.set()
    assert _until(lambda: "check_all" in w.enqueued)
    assert not w.status["waiting_update"]


def test_product_check_starts_anyway_after_the_maximum_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(wk, "STARTUP_WAIT_MAX_S", 0.1)
    w = _worker(tmp_path)
    w.start(check_on_start=True, after=threading.Event())
    assert _until(lambda: "check_all" in w.enqueued)


def test_no_check_on_start_means_no_waiting(tmp_path):
    w = _worker(tmp_path)
    w.start(check_on_start=False, after=threading.Event())
    time.sleep(0.1)
    assert w.enqueued == [] and not w.status["waiting_update"]
