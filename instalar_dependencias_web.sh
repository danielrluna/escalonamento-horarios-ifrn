#!/usr/bin/env bash
set -euo pipefail
raiz="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ambiente="${HORARIO_VENV_WEB:-$raiz/.venv-web}"
python_web="${HORARIO_PYTHON_WEB:-python3}"
umask 077
"$python_web" -c 'import sys; assert sys.version_info >= (3, 10), "Use Python 3.10 ou superior"'
if [[ ! -e "$ambiente" && ! -L "$ambiente" ]]; then
    "$python_web" -m venv "$ambiente"
fi
[[ -f "$ambiente/pyvenv.cfg" && -x "$ambiente/bin/python" ]]
"$ambiente/bin/python" - <<'PYWEB'
from importlib.util import find_spec
if any(find_spec(nome) is not None for nome in ("playwright", "ortools")):
    raise SystemExit("Use um ambiente virtual separado das dependências locais.")
PYWEB
"$ambiente/bin/python" -m pip install --no-cache-dir -r "$raiz/requirements-web.txt"
"$ambiente/bin/python" -m pip check
PYTHONPATH="$raiz" "$ambiente/bin/python" -c 'import sqlite3, servir_historico; sqlite3.connect(":memory:").execute("SELECT json_valid(?)", ("{}",))'
