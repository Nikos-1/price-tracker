"""Μεταφορά του φακέλου δεδομένων από Έγγραφα\\PriceTracker σε Έγγραφα\\Business Tools\\PriceTracker."""
import os

import pytest

from pricetracker import app as app_module
from pricetracker import datafolder

OLD_TIME = 1_700_000_000  # Νοέμβριος 2023: ώρα τροποποίησης που πρέπει να διατηρηθεί


def put(root, rel, text="x", mtime=OLD_TIME):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def tree(root):
    """Σχετική διαδρομή → (περιεχόμενο, ώρα τροποποίησης) για κάθε αρχείο του φακέλου."""
    return {p.relative_to(root).as_posix(): (p.read_text(encoding="utf-8"), int(p.stat().st_mtime))
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def docs(tmp_path):
    d = tmp_path / "Documents"
    d.mkdir()
    return d


def fill_legacy(docs):
    legacy = docs / "PriceTracker"
    put(legacy, "Αντίγραφο βάσης.db", "db")
    put(legacy, "Ρυθμίσεις.json", "{}")
    put(legacy, "Προϊόντα/2026-11-10 Κουζίνα Pitsos/20261110_083012_Plaisio.jpg", "jpg")
    put(legacy, "Αποδείξεις/2026/2026-11-12 Plaisio - Κουζίνα.pdf", "pdf")
    return legacy


def test_fresh_install_uses_new_folder_and_creates_nothing_else(docs):
    target, events = datafolder.resolve_data_dir(docs)
    assert target == docs / "Business Tools" / "PriceTracker"
    assert events == []
    assert not (docs / "PriceTracker").exists()


def test_whole_folder_is_renamed_with_content_and_times(docs):
    legacy = fill_legacy(docs)
    before = tree(legacy)
    target, events = datafolder.resolve_data_dir(docs)
    assert target == docs / "Business Tools" / "PriceTracker"
    assert tree(target) == before
    assert not legacy.exists()
    assert events and "μεταφέρθηκε" in events[0]


def test_empty_legacy_folder_is_moved_too(docs):
    (docs / "PriceTracker").mkdir()
    target, _ = datafolder.resolve_data_dir(docs)
    assert target.is_dir() and not (docs / "PriceTracker").exists()


def test_when_rename_fails_files_are_copied_checked_and_old_folder_removed(docs, monkeypatch):
    legacy = fill_legacy(docs)
    before = tree(legacy)
    real = os.replace

    def replace(src, dst):
        if os.fspath(src) == os.fspath(legacy):
            raise PermissionError("το κρατά το OneDrive")
        return real(src, dst)

    monkeypatch.setattr(datafolder.os, "replace", replace)
    target, events = datafolder.resolve_data_dir(docs)
    assert target == docs / "Business Tools" / "PriceTracker"
    assert tree(target) == before
    assert not legacy.exists()
    assert not list(target.rglob("*.tmp")) and not list(target.rglob("*.pt-move"))


def test_both_folders_exist_identical_files_are_not_duplicated(docs):
    legacy = fill_legacy(docs)
    target = docs / "Business Tools" / "PriceTracker"
    put(target, "Ρυθμίσεις.json", "{}")  # ίδιο μέγεθος και ώρα: έχει ήδη αντιγραφεί
    put(target, "Προϊόντα/2026-11-20 Άλλο/b.jpg", "new")  # νέο αρχείο που υπάρχει μόνο εκεί
    resolved, _ = datafolder.resolve_data_dir(docs)
    assert resolved == target
    assert not legacy.exists()
    files = tree(target)
    assert sorted(files) == sorted([
        "Αντίγραφο βάσης.db", "Ρυθμίσεις.json", "Προϊόντα/2026-11-10 Κουζίνα Pitsos/20261110_083012_Plaisio.jpg",
        "Αποδείξεις/2026/2026-11-12 Plaisio - Κουζίνα.pdf", "Προϊόντα/2026-11-20 Άλλο/b.jpg"])


def test_same_name_with_different_content_keeps_both(docs):
    legacy = docs / "PriceTracker"
    put(legacy, "Αντίγραφο βάσης.db", "παλιό")
    target = docs / "Business Tools" / "PriceTracker"
    put(target, "Αντίγραφο βάσης.db", "νέο-και-μεγαλύτερο", mtime=OLD_TIME + 99999)
    resolved, _ = datafolder.resolve_data_dir(docs)
    assert resolved == target and not legacy.exists()
    files = tree(target)
    assert files["Αντίγραφο βάσης.db"][0] == "νέο-και-μεγαλύτερο"
    kept = [v[0] for k, v in files.items() if k != "Αντίγραφο βάσης.db"]
    assert kept == ["παλιό"], files


def test_newer_file_of_the_old_folder_keeps_the_name_and_the_other_is_kept_beside_it(docs):
    legacy = docs / "PriceTracker"
    put(legacy, "Αντίγραφο βάσης.db", "σημερινό", mtime=OLD_TIME + 99999)  # το ημερήσιο αντίγραφο ανανεώθηκε στον παλιό φάκελο
    target = docs / "Business Tools" / "PriceTracker"
    put(target, "Αντίγραφο βάσης.db", "χθεσινό-που-αντιγράφηκε-πριν")
    resolved, _ = datafolder.resolve_data_dir(docs)
    assert resolved == target and not legacy.exists()
    files = tree(target)
    assert files["Αντίγραφο βάσης.db"][0] == "σημερινό"
    assert [v[0] for k, v in files.items() if k != "Αντίγραφο βάσης.db"] == ["χθεσινό-που-αντιγράφηκε-πριν"]


def test_a_second_run_after_a_conflict_does_not_pile_up_copies(docs, monkeypatch):
    legacy = docs / "PriceTracker"
    put(legacy, "Ρυθμίσεις.json", "παλιό")
    put(legacy, "z.pdf", "pdf")
    target = docs / "Business Tools" / "PriceTracker"
    put(target, "Ρυθμίσεις.json", "νέο-και-μεγαλύτερο", mtime=OLD_TIME + 99999)
    real = datafolder.shutil.copyfile
    monkeypatch.setattr(datafolder.shutil, "copyfile",
                        lambda s, d, *a, **k: (_ for _ in ()).throw(OSError("κολλάει")) if str(s).endswith("z.pdf") else real(s, d, *a, **k))
    assert datafolder.resolve_data_dir(docs)[0] == legacy  # το z.pdf δεν αντιγράφεται: μένει όλο στον παλιό φάκελο
    monkeypatch.setattr(datafolder.shutil, "copyfile", real)
    assert datafolder.resolve_data_dir(docs)[0] == target
    assert sorted(tree(target)) == ["z.pdf", "Ρυθμίσεις (από τον παλιό φάκελο).json", "Ρυθμίσεις.json"]


def test_failed_copy_keeps_every_old_file_and_old_folder_is_used(docs, monkeypatch):
    legacy = fill_legacy(docs)
    before = tree(legacy)
    target = docs / "Business Tools" / "PriceTracker"
    put(target, "κάτι.txt", "υπάρχει ήδη")  # υπάρχουν και οι δύο φάκελοι: δεν γίνεται απλή μετονομασία
    real = datafolder.shutil.copyfile

    def copyfile(src, dst, *a, **k):
        if os.fspath(src).endswith(".pdf"):
            raise OSError("δεν γράφεται")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(datafolder.shutil, "copyfile", copyfile)
    resolved, events = datafolder.resolve_data_dir(docs)
    assert resolved == legacy
    assert tree(legacy) == before
    assert not list(target.rglob("*.tmp")) and not list(target.rglob("*.pt-move"))
    assert any("ξαναδοκιμαστεί" in e for e in events)
    # την επόμενη φορά, χωρίς το σφάλμα, ολοκληρώνεται χωρίς διπλά αρχεία
    monkeypatch.setattr(datafolder.shutil, "copyfile", real)
    resolved, _ = datafolder.resolve_data_dir(docs)
    assert resolved == target and not legacy.exists()
    assert tree(target).keys() >= before.keys()


def test_unwritable_documents_falls_back_to_old_folder(docs, monkeypatch):
    legacy = fill_legacy(docs)

    def boom(*a, **k):
        raise PermissionError("μόνο ανάγνωση")

    monkeypatch.setattr(datafolder.os, "replace", boom)
    monkeypatch.setattr(datafolder.shutil, "copyfile", boom)
    resolved, events = datafolder.resolve_data_dir(docs)
    assert resolved == legacy and tree(legacy)
    assert events


def test_default_data_dir_with_override_does_nothing_to_documents(docs, tmp_path, monkeypatch):
    fill_legacy(docs)
    monkeypatch.setattr(app_module, "documents_dir", lambda: docs)
    monkeypatch.setenv("PRICETRACKER_DATA", str(tmp_path / "φορητό"))
    path, events = app_module.default_data_dir_with_events()
    assert path == tmp_path / "φορητό" and events == []
    assert (docs / "PriceTracker").is_dir()


def test_default_data_dir_migrates_the_real_documents_folder(docs, monkeypatch):
    legacy = fill_legacy(docs)
    before = tree(legacy)
    monkeypatch.setattr(app_module, "documents_dir", lambda: docs)
    monkeypatch.delenv("PRICETRACKER_DATA", raising=False)
    path = app_module.default_data_dir()
    assert path == docs / "Business Tools" / "PriceTracker" and tree(path) == before


def test_a_user_file_named_like_a_temporary_copy_is_kept(docs):
    """Στη νέα θέση υπάρχει ήδη «σημειώσεις.txt.tmp» του χρήστη: η αντιγραφή του «σημειώσεις.txt» δεν το πατά."""
    legacy, target = docs / "PriceTracker", docs / "Business Tools" / "PriceTracker"
    put(legacy, "σημειώσεις.txt", "παλιό")
    put(target, "σημειώσεις.txt.tmp", "δικό μου")
    path, _events = datafolder.resolve_data_dir(docs)
    assert path == target
    assert tree(target) == {"σημειώσεις.txt": ("παλιό", OLD_TIME), "σημειώσεις.txt.tmp": ("δικό μου", OLD_TIME)}


def test_temporary_copies_of_an_interrupted_move_are_cleaned(docs):
    legacy, target = docs / "PriceTracker", docs / "Business Tools" / "PriceTracker"
    put(legacy, "Αποδείξεις/a.pdf", "pdf")
    put(target, "Αποδείξεις/.a.pdf.k3j2.pt-move", "μισό")
    datafolder.resolve_data_dir(docs)
    assert tree(target) == {"Αποδείξεις/a.pdf": ("pdf", OLD_TIME)}
