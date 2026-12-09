#!/bin/zsh
# Double-clicking opens a public link; explicit arguments pass through.
cd -- "$(dirname -- "$0")"
if (( $# == 0 )); then
  set -- --public
fi
if [[ -x .venv-model/bin/python ]]; then
  PYTHON_BIN=".venv-model/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
else
  PYTHON_BIN="/usr/bin/python3"
fi
exec "$PYTHON_BIN" -m scripts.sharing "$@"
