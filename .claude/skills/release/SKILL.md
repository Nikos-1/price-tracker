---
name: release
description: Publish a new Price Tracker version to installed apps
argument-hint: "[version]"
disable-model-invocation: true
---
Release Price Tracker version $ARGUMENTS.

1. Start from an up-to-date `main` and make a branch.
2. Set `__version__` in `pricetracker/__init__.py` to `$ARGUMENTS`.
3. Update `README.md` if this version changes what it describes.
4. Run `python -m pytest -q`. Stop if anything fails.
5. Commit, push the branch, open a pull request and wait for its checks.
6. Ask me before merging: the merge itself publishes the release to installed apps.
7. After the merge, follow the "Build Windows app" run on `main` and tell me whether
   release `v$ARGUMENTS` was published.
