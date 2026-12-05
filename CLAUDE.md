# Price Tracker

Windows app in Python (Flask, Playwright, pywebview). UI in Greek, dates DD/MM/YYYY,
24-hour time. `README.md` (Greek) describes the features and the data folders.

- Setup: `python -m venv .venv`, then `pip install -r requirements-dev.txt` inside it.
- Tests: `python -m pytest -q`
- Run in a browser: `python -m pricetracker --browser` (http://127.0.0.1:48231)
- A new `__version__` in `pricetracker/__init__.py` that reaches `main` publishes a release
  to installed apps. Do not change it unless I ask for a release.
- Shop parsing changes need a saved page in `tests/fixtures` and a test.
- Public repo: remove cookies and personal data from saved pages.
- The live database is `%LOCALAPPDATA%\PriceTracker\pricetracker.db`. Schema changes must
  upgrade existing databases (`pricetracker/db.py`).
