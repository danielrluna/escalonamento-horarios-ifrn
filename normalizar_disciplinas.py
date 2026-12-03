"""Converta as capturas de disciplinas do SADHI em CSV."""
import argparse
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

COLUNAS = (
    "docente", "periodo_captura", "secao", "turno", "disciplina", "turma",
    "ch_no_modulo", "agrupamento", "modulo",
)
CABECALHO = ["Disciplina", "CH no Módulo", "Agrupamento", "Módulo", "Total"]
TURNOS = {"manhã", "tarde", "noite"}


def ofertas(docente, periodo, secao, dados):
    linhas = json.loads(dados)
    cabecalho_encontrado = False
    turno = secao if secao.casefold() in TURNOS else ""
    carga = 0
    total = None
    for numero, linha in enumerate(linhas, 1):
        textos = [celula["texto"].strip() for celula in linha]
        if not any(textos):
            continue
        if total is not None:
            raise ValueError(f"Linha {numero}: conteúdo depois do total geral.")
        if textos == CABECALHO:
            cabecalho_encontrado = True
            continue
        if not cabecalho_encontrado:
            raise ValueError("Cabeçalho de disciplinas diferente do esperado.")
        if len(textos) == 1 and textos[0].casefold() in TURNOS:
            turno = textos[0]
            continue
        if len(textos) == 2 and textos[0].casefold() == "total":
            total = int(textos[1])
            continue
        # O subtotal do turno aparece apenas na primeira linha da célula mesclada.
        if len(textos) not in (4, 5) or not turno:
            raise ValueError(f"Linha {numero}: formato de oferta ou turno não reconhecido.")
        disciplina_turma, ch, agrupamento, modulo = textos[:4]
        disciplina, separador, turma = disciplina_turma.partition(" — ")
        if not separador or not disciplina.strip() or not turma.strip() or not modulo:
            raise ValueError(f"Linha {numero}: disciplina, turma ou módulo ausente.")
        carga_oferta = int(ch)
        if carga_oferta < 0:
            raise ValueError(f"Linha {numero}: carga horária negativa.")
        carga += carga_oferta
        yield (
            docente, periodo, secao, turno, disciplina.strip(), turma.strip(),
            carga_oferta, agrupamento, modulo,
        )
    if total is not None and total != carga:
        raise ValueError(f"O total do SADHI ({total}) difere da soma das ofertas ({carga}).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--banco", type=Path, default=Path("capturas_sadhi.sqlite"))
    parser.add_argument("--saida", type=Path, default=Path("disciplinas_sadhi.csv"))
    args = parser.parse_args()
    linhas = []
    try:
        uri = args.banco.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as banco:
            registros = banco.execute(
                """SELECT docente, periodo, secao, dados FROM capturas
                   WHERE tipo = ? ORDER BY docente, periodo, secao""",
                ("disciplinas",),
            )
            for docente, periodo, secao, dados in registros:
                try:
                    linhas.extend(ofertas(docente, periodo, secao, dados))
                except (ValueError, TypeError, KeyError) as erro:
                    parser.error(f"{docente}, {periodo}, seção {secao!r}: {erro}")
        if not linhas:
            parser.error("Nenhuma oferta de disciplina encontrada no banco.")
        with args.saida.open("x", encoding="utf-8-sig", newline="") as arquivo:
            escritor = csv.writer(arquivo, delimiter=";")
            escritor.writerow(COLUNAS)
            escritor.writerows(linhas)
    except FileExistsError:
        parser.error(f"{args.saida} já existe. Escolha outro arquivo com --saida.")
    except (OSError, sqlite3.Error) as erro:
        parser.error(str(erro))
    print(f"{len(linhas)} ofertas exportadas para {args.saida}.")


if __name__ == "__main__":
    main()
