#!/usr/bin/env bash
# One-shot environment setup. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"
ENV=./env312

if [ ! -x "$ENV/bin/python" ]; then
  if command -v conda >/dev/null 2>&1; then
    conda create -y -p "$ENV" python=3.12
  elif command -v python3.12 >/dev/null 2>&1; then
    python3.12 -m venv "$ENV"
  else
    echo "Need conda or python3.12 on PATH (Python 3.12 is required)." >&2
    exit 1
  fi
fi

"$ENV/bin/python" -m pip install --upgrade pip
"$ENV/bin/pip" install -r requirements.txt
[ -d auden_src ] || git clone --depth 1 https://github.com/AudenAI/Auden.git auden_src
"$ENV/bin/pip" install -e ./auden_src
"$ENV/bin/pip" install -r requirements-data.txt

echo
echo "Environment ready. Next: download the models once with"
echo "  $ENV/bin/python download_models.py"
echo "then start the demo with  $ENV/bin/python app.py  (http://localhost:8000)"
