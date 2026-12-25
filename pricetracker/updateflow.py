"""Πότε εγκαθίσταται μια ενημέρωση και τι βλέπει ο χρήστης στο μεταξύ.

Χωρίς Windows και χωρίς παράθυρο της εφαρμογής: όλα τα εξωτερικά (ui, παράθυρο ενημέρωσης) δίνονται από έξω.

ui: hide_app(), show_app(), quit(), before_install(version), silent_install(plan, relaunch),
    request_download(), announce(version, ready), busy(), shutting_down(), install_on_close()
open_window(message, on_shown, on_closed): αντικείμενο με send(message)
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

# Πόσο μετράει ένα μήνυμα τερματισμού των Windows όταν τελικά δεν γίνεται τερματισμός (ακυρώθηκε).
SHUTDOWN_ASKED_S = 30


class _Session:
    """Ένα κλείσιμο ή «Εγκατάσταση τώρα» σε εξέλιξη."""

    def __init__(self, relaunch: bool):
        self.relaunch = relaunch
        self.shown = False
        self.handed_over = False
        self.window_installs = False
        self.window = None


class UpdateFlow:
    def __init__(self, ui, open_window, now=time.monotonic):
        self.ui = ui
        self.open_window = open_window
        self.now = now
        self._lock = threading.RLock()
        self.status = "none"  # none, available, downloading, ready, failed
        self.version = None
        self.percent = 0
        self.collapsed = False
        self.queued = False  # «Εγκατάσταση τώρα» που περιμένει τον έλεγχο τιμών να τελειώσει
        self.plan = None
        self._install_failed = None  # έκδοση της οποίας η εγκατάσταση δεν ολοκληρώθηκε την προηγούμενη φορά
        self._session: _Session | None = None
        self._leaving = False  # η εφαρμογή κλείνει με δική μας εντολή
        self._shutdown_asked = float("-inf")
        self._save_failed = False
        self.installing = False  # η εγκατάσταση ξεκινά μόλις κλείσει η εφαρμογή

    # ------------------------------------------------------------------ κατάσταση
    def state(self) -> dict:
        with self._lock:
            return {"status": self.status, "version": self.version, "percent": self.percent,
                    "collapsed": self.collapsed, "queued": self.queued,
                    "install_failed": self.version is not None and self.version == self._install_failed}

    def has(self, version: str) -> bool:
        """Αυτή η έκδοση έχει ήδη κατέβει και περιμένει."""
        with self._lock:
            return self.status == "ready" and self.version == version

    def set_install_failed(self, version: str | None):
        with self._lock:
            self._install_failed = version

    # ------------------------------------------------------------------ από τον updater
    def available(self, version: str, downloading: bool):
        with self._lock:
            if self.status == "ready" and version == self.version:
                return
            if self.status == "downloading" and version == self.version:
                return
            fresh = version != self.version
            if fresh:
                self.collapsed = False
            self.status = "downloading" if downloading else "available"
            self.version, self.percent, self.plan = version, 0, None
            if not downloading and fresh:
                self.ui.announce(version, False)

    def progress(self, percent: float):
        with self._lock:
            if self.status != "downloading":
                return
            value = max(0, min(100, int(percent)))
            if value == self.percent:
                return
            self.percent = value
            s = self._session
            if s and s.shown and not s.handed_over:
                self._tell(s, self._message(s, "download"))

    def downloaded(self, version: str, plan: dict):
        with self._lock:
            self.status, self.version, self.percent, self.plan = "ready", version, 100, plan
            if not self._leaving:
                self.ui.announce(version, True)
            s = self._session
            if s and s.shown and not s.handed_over:
                self._hand_over(s)

    def download_failed(self):
        with self._lock:
            if self.status != "downloading":
                return
            self.status, self.queued = "failed", False
            s = self._session
            if s and s.shown and not s.handed_over:
                self._download_failed_in(s)

    # ------------------------------------------------------------------ από τον χρήστη
    def later(self):
        with self._lock:
            self.collapsed, self.queued = True, False

    def show(self):
        with self._lock:
            self.collapsed = False

    def install_now(self):
        with self._lock:
            # Το κλικ δείχνει ότι ο χρήστης είναι ακόμα εδώ: ένας τερματισμός που ακυρώθηκε δεν μετράει.
            self._shutdown_asked = float("-inf")
            if self.status in ("available", "failed"):
                self.status, self.percent = "downloading", 0
                self.ui.request_download()
            if not self._may_start():
                return
            if self.ui.busy():
                self.queued, self.collapsed = True, False
                return
            self._start(True)

    def install_at_startup(self) -> bool:
        """Στο άνοιγμα της εφαρμογής: μια έκδοση που κατέβηκε εγκαθίσταται αμέσως, πριν από τον έλεγχο προϊόντων.
        Όχι αν ο χρήστης έκλεισε την αυτόματη ενημέρωση, στην περίοδο Black Friday, ή αν η εγκατάσταση αυτής της
        έκδοσης απέτυχε την προηγούμενη φορά (αλλιώς θα ξαναδοκίμαζε σε κάθε άνοιγμα). True: ξεκίνησε."""
        with self._lock:
            if self.status != "ready" or self.version == self._install_failed:
                return False
            if not self._may_start() or self._save_failed or not self.ui.install_on_close():
                return False
            self.install_now()
            return True

    def in_progress(self) -> bool:
        """Μια εγκατάσταση περιμένει, τρέχει ή η εφαρμογή κλείνει γι' αυτήν."""
        with self._lock:
            return self.queued or self._session is not None or self.installing or self._leaving

    def tick(self):
        """Καλείται κάθε λίγο: μια εγκατάσταση που περίμενε τον έλεγχο τιμών ξεκινά μόλις τελειώσει."""
        with self._lock:
            if self.queued and self._may_start() and not self.ui.busy():
                self._start(True)

    # ------------------------------------------------------------------ από την εφαρμογή
    def hold_close(self) -> bool:
        """True: την έξοδο την αναλαμβάνει η ενημέρωση και ο καλών δεν πρέπει να κλείσει την εφαρμογή."""
        with self._lock:
            s = self._session
            if s and not s.handed_over:
                # Έξοδος όσο περιμένει το «Εγκατάσταση τώρα»: ίδιο παράθυρο, χωρίς να ξανανοίξει η εφαρμογή.
                s.relaunch = False
                if s.shown:
                    self._tell(s, self._message(s, "download"))
                return True
            if not self._may_start() or self._save_failed or not (self.queued or self.ui.install_on_close()):
                return False
            if not self.queued and self.version is not None and self.version == self._install_failed:
                # Η εγκατάσταση αυτής της έκδοσης απέτυχε (π.χ. «Όχι» στην ερώτηση των Windows για δικαιώματα
                # διαχειριστή): δεν ξαναρωτάμε σε κάθε Έξοδο. Ο χρήστης ξαναδοκιμάζει με «Εγκατάσταση τώρα».
                return False
            self._start(False)
            return True

    def reopen(self) -> bool:
        """Ο χρήστης ξανάνοιξε την εφαρμογή όσο έτρεχε η ενημέρωση. True: το ανέλαβε η ενημέρωση."""
        with self._lock:
            s = self._session
            if not s:
                return False
            if not s.handed_over:
                self._bring_back(s)
                return True
            if not s.window_installs:
                return False
            # Η εφαρμογή ήδη κλείνει για την εγκατάσταση: το παράθυρο θα την ανοίξει ξανά μόλις τελειώσει.
            s.relaunch = True
            self._tell(s, self._install_message(s))
            return True

    def system_shutdown(self):
        """Τερματισμός ή αποσύνδεση των Windows: καμία εγκατάσταση."""
        with self._lock:
            self._shutdown_asked, self.queued = self.now(), False
            s = self._session
            if not s or s.handed_over:
                return
            self._tell(s, self._message(s, "cancelled"))
            self._session = None
            self._quit()

    # ------------------------------------------------------------------ εσωτερικά
    def _may_start(self) -> bool:
        shutting = self.ui.shutting_down() or self.now() - self._shutdown_asked < SHUTDOWN_ASKED_S
        return (self.status in ("downloading", "ready") and self._session is None and not self._leaving
                and not shutting)

    def _message(self, s: _Session, phase: str) -> dict:
        return {"phase": phase, "version": self.version, "percent": self.percent, "relaunch": s.relaunch}

    def _install_message(self, s: _Session) -> dict:
        return {**self._message(s, "install"), "installer": self.plan["installer"], "args": list(self.plan["args"]),
                "retryArgs": list(self.plan.get("retry_args") or [])}

    def _tell(self, s: _Session, message: dict) -> bool:
        try:
            s.window.send(message)
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("update window: %s", e)
            return False

    def _quit(self):
        self._leaving = True
        self.ui.quit()

    def _bring_back(self, s: _Session):
        self._tell(s, self._message(s, "cancelled"))
        self._session = None
        self.ui.show_app()

    def _saved(self, s: _Session) -> bool:
        """Πριν από κάθε εγκατάσταση γράφεται ποια έκδοση μπαίνει. Αν δεν γράφεται, δεν εγκαθίσταται τίποτα."""
        try:
            self.ui.before_install(self.version)
            return True
        except Exception:  # noqa: BLE001
            log.exception("update: cannot save before install")
            self._save_failed = True  # το επόμενο κλείσιμο περνά κανονικά
            self._bring_back(s)
            return False

    def _silent_install(self, s: _Session):
        """Όταν δεν υπάρχει δικό μας παράθυρο: αθόρυβα, όπως γινόταν πριν."""
        try:
            self.ui.silent_install(self.plan, s.relaunch)
        except Exception:  # noqa: BLE001
            log.exception("update: silent install did not start")
            if s.relaunch:
                self._bring_back(s)
                return
        else:
            self.installing = True
        s.handed_over = True
        self._quit()

    def _hand_over(self, s: _Session):
        if not self._saved(s):
            return
        if not self._tell(s, self._install_message(s)):
            self._tell(s, self._message(s, "cancelled"))
            self._silent_install(s)
            return
        s.handed_over = s.window_installs = self.installing = True
        self._quit()

    def _download_failed_in(self, s: _Session):
        if s.relaunch:
            self._bring_back(s)
            return
        self._tell(s, self._message(s, "failed"))
        s.handed_over = True
        self._quit()

    def _no_window(self, s: _Session):
        if self.status == "ready":
            if self._saved(s):
                self._silent_install(s)
            return
        # Με «Εγκατάσταση τώρα» η εφαρμογή δεν εξαφανίζεται χωρίς εξήγηση: ξαναφαίνεται και κατεβάζει.
        if s.relaunch:
            self._session = None
            self.ui.show_app()
            return
        s.handed_over = True
        self._quit()

    def _start(self, relaunch: bool):
        s = self._session = _Session(relaunch)
        self.queued = False
        self.ui.hide_app()
        s.window = self.open_window(self._message(s, "install" if self.status == "ready" else "download"),
                                    lambda ok: self._shown(s, ok), lambda how: self._closed(s, how))

    def _shown(self, s: _Session, ok: bool):
        with self._lock:
            if self._session is not s or s.handed_over:
                return
            if not ok:
                self._no_window(s)
                return
            s.shown = True
            if self.status == "ready":
                self._hand_over(s)
            elif self.status == "failed":
                self._download_failed_in(s)
            else:
                self._tell(s, self._message(s, "download"))

    def _closed(self, s: _Session, how: str):
        with self._lock:
            if self._session is not s or s.handed_over:
                return
            # Ένα παράθυρο που δεν εμφανίστηκε ποτέ το χειρίζεται το _shown.
            if how != "cancel" and not s.shown:
                return
            self._session = None
            # Μετά το «Εγκατάσταση τώρα» το πρόγραμμα δεν χάνεται: «Ακύρωση» (ή παράθυρο που χάθηκε) το ξαναφέρνει.
            if s.relaunch:
                self.ui.show_app()
                return
            self._quit()
