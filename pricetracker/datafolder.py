"""Πού μένει ο φάκελος δεδομένων: Έγγραφα\\Business Tools\\PriceTracker (πριν: Έγγραφα\\PriceTracker).

Όλες οι διαδρομές μέσα στη βάση είναι σχετικές με αυτόν τον φάκελο, άρα μεταφέρεται ολόκληρος. Ό,τι κι αν συμβεί,
δεν χάνεται αρχείο: ό,τι δεν μπορεί να μεταφερθεί μένει στον παλιό φάκελο, το πρόγραμμα συνεχίζει από εκεί και
ξαναδοκιμάζει στην επόμενη εκκίνηση.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .productdirs import remove_tree

SUBFOLDERS = ("Business Tools", "PriceTracker")
LEGACY_NAME = "PriceTracker"
SAME_TIME_SECONDS = 2  # δύο αρχεία με ίδιο μέγεθος και ώρα τροποποίησης ως προς αυτό το περιθώριο είναι το ίδιο αρχείο
LABEL_OLD_FOLDER = "από τον παλιό φάκελο"
LABEL_PREVIOUS = "προηγούμενο"
TMP_SUFFIX = ".pt-move"


def resolve_data_dir(documents: Path) -> tuple[Path, list[str]]:
    """Ο φάκελος δεδομένων που πρέπει να χρησιμοποιηθεί, μαζί με μηνύματα για το αρχείο καταγραφής.

    Μεταφέρει τον παλιό φάκελο στη νέα θέση. Αν δεν γίνει, επιστρέφει τον παλιό."""
    documents = Path(documents)
    legacy = documents / LEGACY_NAME
    target = documents.joinpath(*SUBFOLDERS)
    events: list[str] = []
    if not legacy.is_dir():
        return target, events
    done = f"Ο φάκελος δεδομένων μεταφέρθηκε: {legacy} → {target}"
    if not target.exists():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(legacy, target)  # ίδιος δίσκος: ατομική μετονομασία, χωρίς αντιγραφή
            return target, [done]
        except OSError as e:
            events.append(f"Δεν μετονομάστηκε ο φάκελος δεδομένων ({e}): γίνεται αντιγραφή αρχείο προς αρχείο")
    problem = _merge(legacy, target)
    if problem:
        events.append(f"Ο φάκελος δεδομένων μένει στον παλιό φάκελο {legacy} ({problem}): θα ξαναδοκιμαστεί στην επόμενη εκκίνηση")
        return legacy, events
    events.append(done)
    if legacy.exists():
        events.append(f"Έμειναν αρχεία στον παλιό φάκελο {legacy}: θα καθαριστούν στην επόμενη εκκίνηση")
    return target, events


def _merge(legacy: Path, target: Path) -> str | None:
    """Αντιγράφει ό,τι υπάρχει στον παλιό φάκελο και, μόνο αν αντιγράφηκαν όλα, τον αδειάζει.
    Επιστρέφει None σε επιτυχία, αλλιώς το πρόβλημα (και δεν σβήνεται τίποτα)."""
    copied: list[Path] = []
    try:
        target.mkdir(parents=True, exist_ok=True)
        for dirpath, _dirs, files in os.walk(legacy):
            here = Path(dirpath)
            into = target / here.relative_to(legacy)
            into.mkdir(parents=True, exist_ok=True)
            for name in files:
                _place(here / name, into / name)
                copied.append(here / name)
    except OSError as e:
        return f"{e.__class__.__name__}: {e}"
    finally:
        for stale in target.rglob("*" + TMP_SUFFIX):  # από μεταφορά που κόπηκε (π.χ. διακοπή ρεύματος)
            stale.unlink(missing_ok=True)
    for src in copied:
        remove_tree(src)
    for dirpath, _dirs, _files in os.walk(legacy, topdown=False):
        try:
            os.rmdir(dirpath)
        except OSError:
            pass  # δεν είναι άδειος (έμεινε κάτι που δεν σβήστηκε): θα ξαναδοκιμαστεί
    return None


def _same(a: Path, b: Path) -> bool:
    sa, sb = a.stat(), b.stat()
    return sa.st_size == sb.st_size and abs(sa.st_mtime - sb.st_mtime) <= SAME_TIME_SECONDS


def _copy(src: Path, dst: Path) -> Path:
    """Αντιγράφει σε προσωρινό αρχείο δίπλα στο dst, με την ώρα τροποποίησης του αρχείου, και ελέγχει το μέγεθος.
    Το προσωρινό έχει μοναδικό όνομα: ποτέ δεν πέφτει πάνω σε αρχείο του χρήστη (π.χ. ένα «x.tmp» δίπλα στο «x»)."""
    fd, name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=TMP_SUFFIX, dir=dst.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        shutil.copyfile(src, tmp)
        st = src.stat()
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        if tmp.stat().st_size != st.st_size:
            raise OSError(f"το αντίγραφο του {src.name} έχει άλλο μέγεθος")
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _candidates(directory: Path, name: str, label: str):
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        yield directory / f"{stem} ({label}{'' if n == 1 else f' {n}'}){ext}"
        n += 1


def _place(src: Path, dst: Path) -> None:
    """Βάζει το αρχείο του παλιού φακέλου στη νέα θέση. Αν εκεί υπάρχει ήδη άλλο αρχείο με το ίδιο όνομα, κρατούνται
    και τα δύο: το νεότερο (με την ώρα τροποποίησης) κρατά το όνομα, το άλλο παίρνει επίθημα."""
    if not dst.exists():
        os.replace(_copy(src, dst), dst)
        return
    if _same(src, dst):
        return  # έχει ήδη αντιγραφεί (διακοπή στη μέση σε προηγούμενη εκκίνηση)
    if src.stat().st_mtime > dst.stat().st_mtime:
        tmp = _copy(src, dst)
        try:
            for cand in _candidates(dst.parent, dst.name, LABEL_PREVIOUS):
                if not cand.exists():
                    os.replace(dst, cand)
                    break
                if _same(dst, cand):
                    break  # το ίδιο αρχείο έχει ήδη φυλαχτεί
            os.replace(tmp, dst)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        return
    for cand in _candidates(dst.parent, dst.name, LABEL_OLD_FOLDER):
        if not cand.exists():
            os.replace(_copy(src, cand), cand)
            return
        if _same(src, cand):
            return
