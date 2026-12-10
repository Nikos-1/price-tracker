"""Πότε εγκαθίσταται μια ενημέρωση και τι βλέπει ο χρήστης (χωρίς Windows: όλα τα εξωτερικά είναι ψεύτικα)."""
from pricetracker.updateflow import UpdateFlow

PLAN = {"installer": r"C:\u\PriceTracker-Setup-9.9.9.exe", "args": ["/VERYSILENT", r"/DIR=C:\a b"],
        "src": r"C:\u\PriceTracker-Setup-9.9.9.exe", "mode": "setup"}


class FakeUI:
    def __init__(self):
        self.calls = []
        self.is_busy = False
        self.is_shutting_down = False
        self.on_close = True
        self.save_error = None
        self.silent_error = None

    def hide_app(self):
        self.calls.append("hide")

    def show_app(self):
        self.calls.append("show")

    def quit(self):
        self.calls.append("quit")

    def before_install(self, version):
        if self.save_error:
            raise self.save_error
        self.calls.append(f"pending {version}")

    def silent_install(self, plan, relaunch):
        if self.silent_error:
            raise self.silent_error
        self.calls.append(f"silent relaunch={relaunch}")

    def request_download(self):
        self.calls.append("download")

    def announce(self, version, ready):
        self.calls.append(f"announce {version} ready={ready}")

    def busy(self):
        return self.is_busy

    def shutting_down(self):
        return self.is_shutting_down

    def install_on_close(self):
        return self.on_close


class FakeWindow:
    def __init__(self, status, on_shown, on_closed):
        self.first = status
        self.sent = []
        self.on_shown = on_shown
        self.on_closed = on_closed
        self.broken = False

    def send(self, status):
        if self.broken:
            raise OSError("κλειδωμένο αρχείο")
        self.sent.append(status)


class Rig:
    def __init__(self):
        self.ui = FakeUI()
        self.windows = []
        self.clock = 1000.0
        self.flow = UpdateFlow(self.ui, self.open, now=lambda: self.clock)

    def open(self, status, on_shown, on_closed):
        self.windows.append(FakeWindow(status, on_shown, on_closed))
        return self.windows[-1]

    @property
    def win(self):
        return self.windows[-1]

    def ready(self, version="9.9.9"):
        self.flow.available(version, True)
        self.flow.downloaded(version, PLAN)


def test_downloads_in_background_and_waits_for_the_user():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.progress(57.8)
    assert r.flow.state() == {"status": "downloading", "version": "9.9.9", "percent": 57, "collapsed": False,
                              "queued": False, "install_failed": False}
    r.flow.downloaded("9.9.9", PLAN)
    r.flow.available("9.9.9", True)  # νέος έλεγχος μετά από 12 ώρες: μένει έτοιμη
    assert r.flow.state()["status"] == "ready" and r.flow.state()["percent"] == 100
    assert r.windows == [] and r.ui.calls == ["announce 9.9.9 ready=True"]


def test_exit_with_ready_update_installs_and_does_not_reopen():
    r = Rig()
    r.ready()
    r.ui.calls.clear()
    assert r.flow.hold_close() is True
    assert r.ui.calls == ["hide"] and r.win.first["phase"] == "install" and r.win.first["relaunch"] is False
    r.win.on_shown(True)
    sent = r.win.sent[-1]
    assert sent["phase"] == "install" and sent["installer"] == PLAN["installer"] and sent["args"] == PLAN["args"]
    assert sent["version"] == "9.9.9" and sent["relaunch"] is False
    assert r.ui.calls == ["hide", "pending 9.9.9", "quit"]
    assert r.flow.hold_close() is False  # η εφαρμογή κλείνει πια, τίποτα δεν την κρατά


def test_exit_while_downloading_waits_for_the_download():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.progress(10)
    r.ui.calls.clear()
    assert r.flow.hold_close() is True and r.win.first["phase"] == "download"
    r.win.on_shown(True)
    r.flow.progress(80)
    assert r.win.sent[-1] == {"phase": "download", "version": "9.9.9", "percent": 80, "relaunch": False}
    assert "quit" not in r.ui.calls
    r.flow.downloaded("9.9.9", PLAN)
    assert r.win.sent[-1]["phase"] == "install" and r.ui.calls[-2:] == ["pending 9.9.9", "quit"]


def test_exit_without_a_waiting_update_closes_normally():
    r = Rig()
    assert r.flow.hold_close() is False
    r.flow.available("9.9.9", False)  # σβηστή η αυτόματη λήψη
    assert r.flow.hold_close() is False
    r.flow.available("9.9.8", True)
    r.flow.download_failed()
    assert r.flow.state()["status"] == "failed" and r.flow.hold_close() is False and r.windows == []


def test_close_without_update_button_during_download():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.hold_close()
    r.win.on_shown(True)
    r.ui.calls.clear()
    r.win.on_closed("cancel")
    assert r.ui.calls == ["quit"]
    r.flow.downloaded("9.9.9", PLAN)  # η λήψη τελειώνει την ώρα που κλείνουμε: καμία εγκατάσταση, καμία ειδοποίηση
    assert r.ui.calls == ["quit"]


def test_install_now_reopens_the_app():
    r = Rig()
    r.ready()
    r.ui.calls.clear()
    r.flow.install_now()
    assert r.win.first["relaunch"] is True
    r.win.on_shown(True)
    assert r.win.sent[-1]["relaunch"] is True and r.ui.calls == ["hide", "pending 9.9.9", "quit"]


def test_cancel_after_install_now_brings_the_app_back():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.ui.calls.clear()
    r.flow.install_now()
    r.win.on_shown(True)
    r.win.on_closed("cancel")
    assert r.ui.calls == ["hide", "show"] and r.flow.state()["status"] == "downloading"
    r.flow.downloaded("9.9.9", PLAN)
    assert "quit" not in r.ui.calls  # η ακύρωση ισχύει: δεν εγκαθίσταται χωρίς νέα επιλογή


def test_install_now_waits_for_the_running_price_check():
    r = Rig()
    r.ready()
    r.ui.is_busy = True
    r.flow.install_now()
    assert r.flow.state()["queued"] is True and r.windows == []
    r.flow.tick()
    assert r.windows == []
    r.ui.is_busy = False
    r.flow.tick()
    assert r.flow.state()["queued"] is False and r.win.first["relaunch"] is True


def test_later_collapses_the_message_and_forgets_a_queued_install():
    r = Rig()
    r.ready()
    r.ui.is_busy = True
    r.flow.install_now()
    r.flow.later()
    assert r.flow.state()["collapsed"] is True and r.flow.state()["queued"] is False
    r.ui.is_busy = False
    r.flow.tick()
    assert r.windows == []
    r.flow.show()
    assert r.flow.state()["collapsed"] is False
    r.flow.later()
    r.flow.available("10.0.0", True)  # πιο νέα έκδοση: το μήνυμα ξαναφαίνεται
    assert r.flow.state()["collapsed"] is False


def test_no_install_on_exit_when_not_allowed_but_the_button_works():
    r = Rig()
    r.ready()
    r.ui.on_close = False  # περίοδος Black Friday ή σβηστή η αυτόματη λήψη
    assert r.flow.hold_close() is False and r.windows == []
    r.flow.install_now()
    assert r.win.first["relaunch"] is True


def test_exit_while_an_asked_for_install_waits_installs_without_reopening():
    r = Rig()
    r.ready()
    r.ui.on_close = False
    r.ui.is_busy = True
    r.flow.install_now()
    assert r.flow.hold_close() is True and r.win.first["relaunch"] is False


def test_windows_shutdown_never_starts_an_install():
    r = Rig()
    r.ready()
    r.ui.is_shutting_down = True
    assert r.flow.hold_close() is False and r.windows == []
    r.ui.is_shutting_down = False
    r.flow.system_shutdown()
    assert r.flow.hold_close() is False and r.windows == []
    r.clock += 31  # ο τερματισμός ακυρώθηκε
    assert r.flow.hold_close() is True


def test_windows_shutdown_cancels_the_window():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.hold_close()
    r.win.on_shown(True)
    r.ui.calls.clear()
    r.flow.system_shutdown()
    assert r.win.sent[-1]["phase"] == "cancelled" and r.ui.calls == ["quit"]
    r.flow.downloaded("9.9.9", PLAN)
    assert not any(c.startswith("pending") for c in r.ui.calls)


def test_without_a_window_a_ready_update_installs_silently():
    r = Rig()
    r.ready()
    r.ui.calls.clear()
    r.flow.hold_close()
    r.win.on_shown(False)
    assert r.ui.calls == ["hide", "pending 9.9.9", "silent relaunch=False", "quit"]


def test_without_a_window_during_download():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.ui.calls.clear()
    r.flow.install_now()
    r.win.on_shown(False)  # μετά το «Εγκατάσταση τώρα» η εφαρμογή δεν εξαφανίζεται χωρίς εξήγηση
    assert r.ui.calls == ["hide", "show"]
    r.ui.calls.clear()
    r.flow.hold_close()
    r.win.on_shown(False)
    assert r.ui.calls == ["hide", "quit"]


def test_silent_install_that_does_not_start_after_install_now_brings_the_app_back():
    r = Rig()
    r.ready()
    r.ui.silent_error = OSError("blocked")
    r.ui.calls.clear()
    r.flow.install_now()
    r.win.on_shown(False)
    assert r.ui.calls == ["hide", "pending 9.9.9", "show"]


def test_window_that_cannot_be_told_to_install_falls_back_to_silent():
    r = Rig()
    r.ready()
    r.flow.hold_close()
    r.win.broken = True
    r.ui.calls.clear()
    r.win.on_shown(True)
    assert r.ui.calls == ["pending 9.9.9", "silent relaunch=False", "quit"]


def test_download_failure_while_the_window_waits():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.hold_close()
    r.win.on_shown(True)
    r.ui.calls.clear()
    r.flow.download_failed()
    assert r.win.sent[-1]["phase"] == "failed" and r.ui.calls == ["quit"]

    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.install_now()
    r.win.on_shown(True)
    r.ui.calls.clear()
    r.flow.download_failed()
    assert r.win.sent[-1]["phase"] == "cancelled" and r.ui.calls == ["show"]


def test_reopen_before_the_handover_brings_the_app_back():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.hold_close()
    r.win.on_shown(True)
    r.ui.calls.clear()
    assert r.flow.reopen() is True
    assert r.win.sent[-1]["phase"] == "cancelled" and r.ui.calls == ["show"]
    assert r.flow.reopen() is False


def test_reopen_after_the_handover_asks_the_window_to_open_it_again():
    r = Rig()
    r.ready()
    r.flow.hold_close()
    r.win.on_shown(True)
    assert r.flow.reopen() is True
    assert r.win.sent[-1]["phase"] == "install" and r.win.sent[-1]["relaunch"] is True


def test_if_the_pending_note_cannot_be_written_nothing_is_installed():
    r = Rig()
    r.ready()
    r.ui.save_error = OSError("disk full")
    r.flow.hold_close()
    r.ui.calls.clear()
    r.win.on_shown(True)
    assert r.ui.calls == ["show"] and r.win.sent[-1]["phase"] == "cancelled"
    assert r.flow.hold_close() is False  # ο χρήστης δεν μένει κλειδωμένος


def test_exit_from_the_tray_while_install_now_waits_for_the_download():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.install_now()
    r.win.on_shown(True)
    assert r.flow.hold_close() is True  # τώρα είναι έξοδος: ίδιο παράθυρο, χωρίς να ξανανοίξει
    assert r.win.sent[-1]["relaunch"] is False and len(r.windows) == 1


def test_install_now_without_automatic_download_downloads_first():
    r = Rig()
    r.flow.available("9.9.9", False)
    assert r.ui.calls == ["announce 9.9.9 ready=False"]
    r.ui.calls.clear()
    r.flow.install_now()
    assert r.flow.state()["status"] == "downloading" and r.ui.calls == ["download", "hide"]
    assert r.win.first["phase"] == "download"


def test_failed_install_of_last_time_is_reported():
    r = Rig()
    r.flow.set_install_failed("9.9.9")
    r.ready()
    assert r.flow.state()["install_failed"] is True
    r.flow.available("10.0.0", True)
    assert r.flow.state()["install_failed"] is False


def test_the_window_gets_the_second_try_arguments():
    r = Rig()
    r.flow.available("9.9.9", True)
    r.flow.downloaded("9.9.9", {**PLAN, "retry_args": ["/VERYSILENT", "/FORCECLOSEAPPLICATIONS"]})
    r.flow.install_now()
    r.win.on_shown(True)
    assert r.win.sent[-1]["retryArgs"] == ["/VERYSILENT", "/FORCECLOSEAPPLICATIONS"]


def test_a_failed_install_is_not_retried_on_every_exit():
    """Π.χ. «Όχι» στην ερώτηση των Windows για δικαιώματα διαχειριστή: η επόμενη Έξοδος δεν ξαναρωτά."""
    r = Rig()
    r.flow.set_install_failed("9.9.9")
    r.ready()
    assert r.flow.state()["install_failed"] is True
    assert r.flow.hold_close() is False and r.windows == []
    r.flow.install_now()  # ο χρήστης ξαναδοκιμάζει μόνος του
    assert r.windows and r.win.first["relaunch"] is True


def test_a_newer_version_installs_on_exit_again_after_an_older_one_failed():
    r = Rig()
    r.flow.set_install_failed("9.9.8")
    r.ready("9.9.9")
    assert r.flow.hold_close() is True and r.win.first["phase"] == "install"
