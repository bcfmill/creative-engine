# Contributing

Use Python 3.11+ in a fresh virtual environment. From this checkout run

```sh
python -m pip install -e ".[test]"
python -m playwright install chromium
python -m pytest -q
python tools/replay.py
```

Use synthetic fixtures for tests. Keep model clients mocked in CI. For browser behavior include the viewport, input method, motion setting, failure before the patch and observed result afterward. For a prompt change compare the same briefs and report failures as well as successes. Never commit keys, private references, user work or generated run folders.
