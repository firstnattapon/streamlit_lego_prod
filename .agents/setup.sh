#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="$REPO_DIR/.venv"
VENV_BIN="$VENV_DIR/bin"
BASHRC="${HOME}/.bashrc"

if [ ! -x "$VENV_BIN/python" ]; then
  python3 -m venv "$VENV_DIR"
fi

"$VENV_BIN/python" -m pip install --disable-pip-version-check -q -r "$REPO_DIR/requirements.txt" pytest

mkdir -p "$HOME"
touch "$BASHRC"
sed -i '/case \$- in/,/esac/d' "$BASHRC" 2>/dev/null || true
PATH_EXPORT="export PATH=\"${VENV_BIN}:\$PATH\""
grep -qxF "$PATH_EXPORT" "$BASHRC" || printf '%s\n' "$PATH_EXPORT" >> "$BASHRC"

# Optionally sync Webull/Firebase secrets from environment variables into .streamlit/secrets.toml.
# Never hardcodes or prints secret values; .streamlit/secrets.toml is gitignored.
"$VENV_BIN/python" - "$REPO_DIR" <<'PY'
import json
import os
import sys
import tomllib
from pathlib import Path

repo_dir = Path(sys.argv[1])
secret_keys = (
    "WEBULL_APP_KEY",
    "WEBULL_APP_SECRET",
    "WEBULL_TOKEN_TXT",
    "FIREBASE_SA_JSON",
)
config_keys = (
    "WEBULL_REGION_ID",
    "WEBULL_ENVIRONMENT",
    "FIREBASE_DB_URL",
    "FIREBASE_DB_URL_PAPER",
)

provided = {k: os.environ[k] for k in (*secret_keys, *config_keys) if os.environ.get(k, "").strip()}
if not any(k in provided for k in secret_keys):
    raise SystemExit(0)

secrets_path = repo_dir / ".streamlit" / "secrets.toml"
data: dict[str, str] = {}
if secrets_path.exists():
    with secrets_path.open("rb") as fh:
        data = {k: str(v) for k, v in tomllib.load(fh).items()}

data.update(provided)

if any(k in data for k in ("WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_TOKEN_TXT")):
    data.setdefault("WEBULL_REGION_ID", "th")
    data.setdefault("WEBULL_ENVIRONMENT", "prod")
if "FIREBASE_SA_JSON" in data:
    data.setdefault("FIREBASE_DB_URL", "https://lego-firebase-prod.asia-southeast1.firebasedatabase.app")

secrets_path.parent.mkdir(parents=True, exist_ok=True)
lines = [f"{key} = {json.dumps(val, ensure_ascii=False)}" for key, val in sorted(data.items())]
tmp_path = secrets_path.with_suffix(".toml.tmp")
fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, secrets_path)
except Exception:
    if tmp_path.exists():
        tmp_path.unlink()
    raise
PY
