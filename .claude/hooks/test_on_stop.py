"""Stop hook: run the tests before Claude says it is done, if app or test files changed."""
import json, os, subprocess, sys

data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
if data.get("stop_hook_active"):
    sys.exit(0)
root = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or "."
changed = subprocess.run(["git", "status", "--porcelain", "--", "pricetracker", "tests"],
                         cwd=root, capture_output=True).stdout.strip()
if not changed:
    sys.exit(0)
venv = os.path.join(root, ".venv", *(["Scripts", "python.exe"] if os.name == "nt" else ["bin", "python"]))
python = venv if os.path.exists(venv) else sys.executable
r = subprocess.run([python, "-m", "pytest", "-q", "-x"], cwd=root, capture_output=True,
                   env={**os.environ, "PYTHONIOENCODING": "utf-8"})
if r.returncode != 0:
    sys.stderr.buffer.write(b"Tests fail:\n" + (r.stdout + r.stderr)[-3000:])
    sys.exit(2)
