"""Check that no real secret from your .env is tracked or hidden in Git history.

Run it BEFORE every push:  python scripts/check_secrets.py
It never prints a secret value, only the names of the settings that leaked.
"""
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
SECRET_WORDS = ("KEY", "SECRET", "PASSWORD", "TOKEN")
PUBLIC_DEMO_KEY = "it312-starter-" + "demo-key"   # split so this file does not flag itself


def git(*args):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        sys.exit(f"git failed: {result.stderr.strip()}")
    return result.stdout


env_file = ROOT / ".env"
if not env_file.exists():
    sys.exit("No .env file found - nothing to check against. Run from the project folder.")

secrets = {
    name: value for name, value in dotenv_values(env_file).items()
    if value and value != "change-me" and len(value) >= 8
    and any(word in name.upper() for word in SECRET_WORDS)
}
if not secrets:
    sys.exit("Your .env has no secret values to check. Did you generate them?")

problems = []

if git("ls-files", ".env").strip():
    problems.append(".env itself is tracked by Git")

history = git("log", "--all", "-p", "--no-color")
tracked_now = ""
for name in git("ls-files").splitlines():
    try:
        tracked_now += (ROOT / name).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        pass

for name, value in secrets.items():
    if value in history:
        problems.append(f"the value of {name} appears in the Git history")
    elif value in tracked_now:
        problems.append(f"the value of {name} appears in a tracked file")

if PUBLIC_DEMO_KEY in history or PUBLIC_DEMO_KEY in tracked_now:
    problems.append("the public starter-kit demo key appears in the repository")

if problems:
    print("FAIL - do not push yet:")
    for p in problems:
        print("  -", p)
    sys.exit(1)
print(f"PASS - checked {len(secrets)} secret values ({', '.join(secrets)}): none found in tracked files or history.")