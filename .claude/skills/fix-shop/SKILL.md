---
name: fix-shop
description: Use when a shop stops returning prices or search results, or when adding a shop
---
1. Save the failing page as `tests/fixtures/<shop>_product.html` or `<shop>_search.html`.
   The repo is public: strip cookies, account names and addresses.
2. Write a test that loads it and fails for the right reason.
3. Fix `pricetracker/extract.py`, `search.py` or `shops.py` without loosening other checks.
4. Run `python -m pytest -q`.
5. When adding or changing a default shop, confirm that existing users get it without
   losing their own edits or getting back shops they deleted (`_seed` in `pricetracker/db.py`).
