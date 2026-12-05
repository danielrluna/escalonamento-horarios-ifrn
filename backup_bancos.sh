#!/usr/bin/env bash
# Gera cópias consistentes por banco com a API SQLite da biblioteca padrão.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
umask 077

if [[ ${1:-} == "--help" || ${1:-} == "-h" ]]; then
    echo "Uso: bash backup_bancos.sh"
    exit 0
fi
if (( $# )); then
    echo "Uso: bash backup_bancos.sh" >&2
    exit 2
fi
if ! command -v python3 >/dev/null; then
    echo "Instale o Python 3 com bash instalar_dependencias.sh." >&2
    exit 1
fi

python3 - <<'PY'
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import mkdtemp, mkstemp
from os import close

BANCOS = (
    Path("capturas_sadhi.sqlite"),
    Path("historico_docentes.sqlite"),
    Path("dados/gestao_historico.sqlite"),
)


def copiar_banco(origem, destino):
    destino.parent.mkdir(parents=True, exist_ok=True)
    descritor, nome = mkstemp(prefix=".copia-", dir=destino.parent)
    close(descritor)
    temporario = Path(nome)
    try:
        uri = origem.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as fonte, closing(sqlite3.connect(temporario)) as copia:
            fonte.backup(copia)
            modo = copia.execute("PRAGMA journal_mode=DELETE").fetchone()
            if modo != ("delete",):
                raise sqlite3.DatabaseError(f"Não foi possível finalizar a cópia em arquivo único: {modo}.")
            resultado = copia.execute("PRAGMA integrity_check").fetchall()
            if resultado != [("ok",)]:
                raise sqlite3.DatabaseError(f"Falha na verificação de integridade: {resultado}")
        temporario.rename(destino)
    finally:
        if temporario.exists():
            temporario.unlink()


def main():
    raiz = Path("backups")
    raiz.mkdir(exist_ok=True)
    pasta = None
    copiados = ausentes = falhas = 0
    for origem in BANCOS:
        try:
            if not origem.exists():
                print(f"Ausente: {origem}")
                ausentes += 1
                continue
            if not origem.is_file():
                raise OSError("O caminho não é um arquivo.")
            if pasta is None:
                data = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                pasta = Path(mkdtemp(prefix=data + "-", dir=raiz))
            destino = pasta / origem
            copiar_banco(origem, destino)
            copiados += 1
            print(f"Verificado: {destino.resolve()}")
        except (OSError, sqlite3.Error) as erro:
            falhas += 1
            print(f"Falha ao copiar {origem}: {erro}", file=sys.stderr)
    print(f"Resumo: {copiados} cópia(s) verificada(s), {ausentes} banco(s) ausente(s), {falhas} falha(s).")
    return int(bool(falhas))


try:
    sys.exit(main())
except OSError as erro:
    sys.exit(f"Não foi possível preparar o diretório de backups: {erro}")
PY
