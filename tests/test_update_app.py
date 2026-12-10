"""Η σύνδεση της ροής ενημέρωσης με την εφαρμογή: έξοδος, δεύτερη εκκίνηση, ρυθμίσεις."""
import json
import pytest

from pricetracker import app as ptapp
from pricetracker.db import Database


class Flow:
    def __init__(self, hold=False, reopen=False):
        self.hold, self.again, self.calls = hold, reopen, []

    def hold_close(self):
        self.calls.append("hold_close")
        return self.hold

    def reopen(self):
        self.calls.append("reopen")
        return self.again


def shell(tmp_path, flow):
    s = ptapp.Shell(tmp_path)
    s.flow = flow
    s.done, s.shown = [], []
    s.on_quit = lambda: s.done.append("quit")
    s.present = lambda: s.shown.append("present")
    return s


def test_exit_waits_when_the_update_takes_over(tmp_path):
    s = shell(tmp_path, Flow(hold=True))
    s.quit()
    assert s.done == [] and not s.quitting


def test_exit_closes_when_nothing_waits(tmp_path):
    s = shell(tmp_path, Flow(hold=False))
    s.quit()
    assert s.done == ["quit"] and s.quitting


def test_opening_again_during_an_update_is_handled_by_the_update(tmp_path):
    s = shell(tmp_path, Flow(reopen=True))
    s.show()
    assert s.shown == []
    s.flow = Flow(reopen=False)
    s.show()
    assert s.shown == ["present"]


class Worker:
    def __init__(self, running=False, waiting=0):
        self.status, self.waiting = {"running": running}, waiting

    def pending(self):
        return self.waiting


class Quiet:
    hidden = False

    def __init__(self):
        self.notes = []

    def notify(self, text):
        self.notes.append(text)


def test_install_on_close_follows_the_settings_and_black_friday(tmp_path, monkeypatch):
    db = Database(tmp_path / "db.sqlite")
    ui = ptapp.UpdateUI(Quiet(), db, Worker(), None)
    monkeypatch.setattr(ptapp.analysis, "in_bf_window", lambda settings: False)
    assert ui.install_on_close() is True
    db.set_settings({"auto_update": False})
    assert ui.install_on_close() is False
    db.set_settings({"auto_update": True})
    monkeypatch.setattr(ptapp.analysis, "in_bf_window", lambda settings: True)
    assert ui.install_on_close() is False


def test_a_notification_only_when_the_app_is_in_the_tray(tmp_path):
    sh = Quiet()
    ui = ptapp.UpdateUI(sh, None, Worker(), None)
    ui.announce("9.9.9", True)
    assert sh.notes == []
    sh.hidden = True
    ui.announce("9.9.9", True)
    assert len(sh.notes) == 1 and "9.9.9" in sh.notes[0] and "έτοιμη" in sh.notes[0]


def test_a_running_or_waiting_price_check_counts_as_busy():
    assert ptapp.UpdateUI(None, None, Worker(), None).busy() is False
    assert ptapp.UpdateUI(None, None, Worker(running=True), None).busy() is True
    assert ptapp.UpdateUI(None, None, Worker(waiting=2), None).busy() is True


def test_a_launch_during_the_install_steps_aside(tmp_path, monkeypatch):
    updates = tmp_path / "updates"
    updates.mkdir()
    (updates / "installing.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")

    def locked(*a, **k):
        raise AssertionError("η εφαρμογή δεν έπρεπε να προχωρήσει")

    monkeypatch.setattr(ptapp, "acquire_instance_lock", locked)
    assert ptapp.main(["--data", str(tmp_path)]) == 0
    assert (updates / "reopen").exists()



def test_the_installer_opens_the_app_even_while_the_old_window_holds_its_marker(tmp_path, monkeypatch):
    """Από παλιά εγκατάσταση χρήστη: ο νέος εγκαταστάτης ανοίγει ο ίδιος την εφαρμογή από τη νέα θέση, ενώ το παράθυρο
    ενημέρωσης της παλιάς έκδοσης κρατά ακόμα το σημάδι του (και θα προσπαθούσε να ανοίξει τη διαγραμμένη παλιά θέση)."""
    updates = tmp_path / "updates"
    updates.mkdir()
    (updates / "installing.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")

    class Reached(Exception):
        pass

    def locked(*a, **k):
        raise Reached

    monkeypatch.setattr(ptapp, "acquire_instance_lock", locked)
    with pytest.raises(Reached):
        ptapp.main(["--data", str(tmp_path), "--after-install"])
    assert not (updates / "reopen").exists()


def test_a_second_launch_moves_no_data_while_the_first_one_runs(tmp_path, monkeypatch):
    monkeypatch.delenv("PRICETRACKER_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    moved = []
    monkeypatch.setattr(ptapp, "default_data_dir_with_events", lambda: moved.append(1) or (tmp_path / "docs", []))
    monkeypatch.setattr(ptapp, "acquire_instance_lock", lambda app_dir: False)
    shown = []
    monkeypatch.setattr(ptapp, "already_running", shown.append)
    assert ptapp.main([]) == 0
    assert shown == [tmp_path / "local" / "PriceTracker"]
    assert moved == [], "η μεταφορά των δεδομένων έγινε πριν από τον έλεγχο «τρέχει ήδη»"
