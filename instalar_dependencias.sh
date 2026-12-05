#!/usr/bin/env bash
# Prepara ou verifica a VM do operador sem substituir o ambiente virtual.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

verificar=0
case "${1:-}" in
    "") ;;
    --verificar) verificar=1 ;;
    -h|--help) echo "Uso: bash instalar_dependencias.sh [--verificar]"; exit 0 ;;
    *) echo "Uso: bash instalar_dependencias.sh [--verificar]" >&2; exit 2 ;;
esac
if (( $# > 1 )); then
    echo "Uso: bash instalar_dependencias.sh [--verificar]" >&2
    exit 2
fi

etapa="verificação do sistema"
venv="não verificada"
base="não verificados"
libs="não verificadas"
python_deps="não verificadas"
chromium="não verificado"
pendencias=0
resumo() {
    local codigo=$?
    printf '\nResumo da preparação\n'
    printf '  Pacotes básicos: %s\n  Ambiente virtual: %s\n' "$base" "$venv"
    printf '  Pacotes Python: %s\n  Bibliotecas do Chromium: %s\n  Chromium: %s\n' \
        "$python_deps" "$libs" "$chromium"
    if (( codigo && pendencias )); then
        printf 'Há pendências nos itens indicados acima.\n'
    elif (( codigo )); then
        printf 'Não foi possível concluir a etapa: %s.\n' "$etapa" >&2
    elif (( verificar )); then
        printf 'Verificação concluída.\n'
    else
        printf 'Ambiente pronto. Para ativar: source .venv/bin/activate\n'
    fi
}
trap resumo EXIT

if [[ ! -r /etc/os-release ]]; then
    echo "Não foi possível identificar a distribuição." >&2
    exit 1
fi
source /etc/os-release
case "${ID:-}" in
    ubuntu|debian) ;;
    *) echo "Este instalador foi preparado para Ubuntu e Debian." >&2; exit 1 ;;
esac

instalado() {
    [[ $(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null) == installed ]]
}

apt_atualizado=0
executar_apt() {
    if (( EUID == 0 )); then
        apt-get "$@"
    else
        if ! command -v sudo >/dev/null; then
            echo "A instalação de pacotes do sistema requer sudo nesta VM." >&2
            return 1
        fi
        sudo apt-get "$@"
    fi
}

atualizar_apt() {
    if (( ! apt_atualizado )); then
        executar_apt update
        apt_atualizado=1
    fi
}

pacotes=(python3 python3-venv python3-pip sqlite3 ca-certificates xdg-utils)
faltantes=()
for pacote in "${pacotes[@]}"; do
    if ! instalado "$pacote"; then faltantes+=("$pacote"); fi
done
if (( ${#faltantes[@]} == 0 )); then
    base="já instalados"
elif (( verificar )); then
    base="ausentes: ${faltantes[*]}"
    pendencias=1
else
    etapa="instalação dos pacotes básicos"
    atualizar_apt
    executar_apt install -y --no-upgrade --no-install-recommends "${faltantes[@]}"
    for pacote in "${faltantes[@]}"; do instalado "$pacote"; done
    base="instalados: ${faltantes[*]}"
fi
if instalado sqlite3; then
    sqlite3 -version
fi

etapa="ambiente virtual"
python_venv=".venv/bin/python"
if [[ ! -e .venv && ! -L .venv ]]; then
    if (( verificar )); then
        venv="ausente"
        exit 1
    fi
    python3 -c 'import sys; sys.exit("O projeto requer Python 3.10 ou superior.") if sys.version_info < (3, 10) else None'
    python3 -m venv .venv
    venv="criada"
elif [[ ! -x "$python_venv" || ! -f .venv/pyvenv.cfg ]]; then
    venv="existente, mas inválida"
    echo "Confira a .venv antes de executar novamente." >&2
    exit 1
else
    venv="existente, preservada"
fi
"$python_venv" -c 'import sys; sys.exit("A .venv precisa usar Python 3.10 ou superior.") if sys.version_info < (3, 10) else None'

etapa="dependências Python"
if (( ! verificar )); then
    "$python_venv" -m pip install -r requirements.txt
fi
"$python_venv" -m pip check
"$python_venv" - <<'PY'
import sqlite3
from importlib.metadata import version

from flask import Flask
from ortools.sat.python import cp_model
from playwright.sync_api import sync_playwright

with sqlite3.connect(":memory:") as banco:
    banco.execute("SELECT json_valid('{}')").fetchone()
print("SQLite do Python:", sqlite3.sqlite_version)
for pacote in ("Flask", "ortools", "playwright"):
    print(pacote + ":", version(pacote))
PY
python_deps="verificadas"

etapa="bibliotecas do Chromium"
bibliotecas_ausentes() {
    local relatorio linha
    if relatorio=$(LC_ALL=C "$python_venv" -m playwright install-deps --dry-run chromium 2>&1); then
        return 0
    fi
    if [[ $relatorio != *"Missing system dependencies ("* ]]; then
        printf '%s\n' "$relatorio" >&2
        return 1
    fi
    # O simulador APT do Playwright também pode listar atualizações de pacotes já presentes.
    while IFS= read -r linha; do
        if [[ $linha =~ ^[[:space:]]+([a-z0-9][a-z0-9+.-]*(:[a-z0-9-]+)?)[[:space:]]*$ ]] &&
           ! instalado "${BASH_REMATCH[1]}"; then
            printf '%s\n' "${BASH_REMATCH[1]}"
        fi
    done <<< "$relatorio"
}
if ! bibliotecas=$(bibliotecas_ausentes); then
    if (( verificar )); then
        libs="não foi possível verificar"
        pendencias=1
    else
        atualizar_apt
        bibliotecas=$(bibliotecas_ausentes)
    fi
fi
if [[ -n $bibliotecas ]]; then
    mapfile -t pacotes_chromium <<< "$bibliotecas"
    if (( verificar )); then
        libs="ausentes: ${pacotes_chromium[*]}"
        pendencias=1
    else
        atualizar_apt
        executar_apt install -y --no-upgrade --no-install-recommends "${pacotes_chromium[@]}"
        restantes=$(bibliotecas_ausentes)
        if [[ -n $restantes ]]; then
            printf 'Bibliotecas ainda ausentes:\n%s\n' "$restantes" >&2
            exit 1
        fi
        libs="instaladas: ${pacotes_chromium[*]}"
    fi
elif [[ $libs == "não verificadas" ]]; then
    libs="já instaladas"
fi

etapa="instalação e teste do Chromium"
if (( ! verificar )); then
    PLAYWRIGHT_SKIP_BROWSER_GC=1 "$python_venv" -m playwright install chromium
fi
if "$python_venv" - <<'PY'
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    navegador = pw.chromium.launch(channel="chromium", headless=True)
    print("Chromium:", navegador.version)
    navegador.close()
PY
then
    chromium="executado com sucesso"
else
    chromium="falhou no teste de execução"
    pendencias=1
fi
exit "$pendencias"
