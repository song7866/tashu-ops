#!/bin/zsh
cd -- "$(dirname -- "$0")"
if [[ -x .venv-model/bin/python ]]; then
  PYTHON_BIN=".venv-model/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  PYTHON_BIN="/usr/bin/python3"
fi
"$PYTHON_BIN" serve.py --port 8766
