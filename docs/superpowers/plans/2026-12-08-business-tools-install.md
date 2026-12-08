# Εγκατάσταση στο Program Files\Business Tools — πλάνο υλοποίησης

**Στόχος:** το Price Tracker εγκαθίσταται στο `Program Files\Business Tools\PriceTracker` (με επιλογή άλλου φακέλου) και ο
φάκελος δεδομένων γίνεται `Έγγραφα\Business Tools\PriceTracker`.

**Σχέδιο:** [2026-12-08-business-tools-install-design.md](../specs/2026-12-08-business-tools-install-design.md)

**Περιορισμοί:** το `__version__` δεν αλλάζει· η ζωντανή βάση μένει στο `%LOCALAPPDATA%\PriceTracker`· δεν αλλάζει
σχήμα βάσης· με `PRICETRACKER_DATA` ή `--data` δεν γίνεται μεταφορά.

## Εργασία 1: Μεταφορά του φακέλου δεδομένων

- `pricetracker/datafolder.py`: `resolve_data_dir(documents: Path) -> tuple[Path, list[str]]`. Μετονομασία ολόκληρου του
  φακέλου· αν αποτύχει ή υπάρχουν και οι δύο, αντιγραφή αρχείο προς αρχείο (έλεγχος μεγέθους, ώρα τροποποίησης όπως
  ήταν, νεότερο αρχείο κρατά το όνομα, το άλλο παίρνει επίθημα)· διαγραφή του παλιού μόνο όταν αντιγράφηκαν όλα· σε
  σφάλμα επιστρέφει τον παλιό φάκελο.
- `pricetracker/app.py`: `default_data_dir_with_events() -> tuple[Path, list[str]]`, το `main()` γράφει τα μηνύματα στο
  log μόλις ανοίξει.
- `tests/test_datafolder.py` (12 δοκιμές): νέα εγκατάσταση, μετονομασία με περιεχόμενο και ώρες, κενός φάκελος,
  αποτυχία μετονομασίας, ίδια αρχεία, ίδιο όνομα με άλλο περιεχόμενο (και προς τις δύο κατευθύνσεις), δεύτερη
  εκτέλεση χωρίς διπλά, αποτυχία αντιγραφής, μη εγγράψιμα Έγγραφα, `PRICETRACKER_DATA`, `default_data_dir`.
- Εκτέλεση: `python -m pytest tests/test_datafolder.py -q` → 12 passed. Πλήρης σειρά: `python -m pytest -q`.
- Κείμενα του προγράμματος: `Έγγραφα\Business Tools\PriceTracker` στις 3 υποδείξεις της σελίδας και στα σχόλια.

## Εργασία 2: Installer

- `installer/PriceTracker.iss`: `PrivilegesRequired=admin`, `DefaultDirName={autopf}\Business Tools\PriceTracker`,
  `DefaultGroupName=Business Tools`· φεύγουν `PrivilegesRequiredOverridesAllowed`, το `[Dirs]` και η συντόμευση
  φακέλου δεδομένων· το «Άνοιγμα» στο τέλος τρέχει με `runasoriginaluser`.
- `[Code]`: `InitializeWizard` (το `/DIR` μέσα στο `%LOCALAPPDATA%\Programs` γίνεται η προεπιλογή),
  `RemoveLegacyUserInstall` (σιωπηλός uninstaller της εγγραφής HKCU, αναμονή μέχρι να φύγει η εγγραφή),
  `KeepAutostart` (η αυτόματη εκκίνηση γράφεται ξανά με τη νέα διαδρομή).

## Εργασία 3: Έλεγχος σε Windows (CI)

- `.github/workflows/build.yml`: το smoke test πραγματικών φακέλων ελέγχει τη μεταφορά `Έγγραφα\PriceTracker` →
  `Business Tools\PriceTracker` και της βάσης στο AppData· το τεστ του installer εγκαθιστά χωρίς `/DIR` στο Program Files
  και ελέγχει συντόμευση, εκκίνηση και απεγκατάσταση.
- `tests/e2e_update_windows.py`: νέο σενάριο `legacy-default` (η δημοσιευμένη εγκατάσταση στο `%LOCALAPPDATA%\Programs`
  με αυτόματη εκκίνηση, μετά ο νέος installer με τα ορίσματα της παλιάς έκδοσης): νέα θέση, καμία παλιά, εγγραφές
  μητρώου, αυτόματη εκκίνηση, δεδομένα στη νέα θέση, απεγκατάσταση που αφήνει τα δεδομένα. Στα υπόλοιπα σενάρια: το
  `published` ελέγχει ότι φεύγει η εγγραφή του χρήστη και μπαίνει εγγραφή για όλους τους χρήστες.
- Αναμενόμενο: τα jobs `build` και `update-e2e` πράσινα (το `release` δεν τρέχει σε PR).

## Εργασία 4: Τεκμηρίωση

- `README.md`: διαδρομή εγκατάστασης, UAC, μία φορά ο νέος installer για όσους έχουν την παλιά, νέος φάκελος δεδομένων.

## Ό,τι ελέγχεται στον πραγματικό υπολογιστή

Παράθυρο UAC (το CI τρέχει ως διαχειριστής χωρίς UAC) και η περίπτωση «Όχι» στο UAC· ενημέρωση από την παλιά εγκατάσταση
με λογαριασμό που δεν είναι διαχειριστής (κωδικός άλλου λογαριασμού).
