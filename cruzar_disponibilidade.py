"""Acrescenta a disponibilidade docente aos encaixes da grade."""
import argparse
import csv
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from gerar_encaixes import DIAS, GRADE
from importador_sadhi import FAIXA_HORARIA, ler_disponibilidade

CAMPOS_OBRIGATORIOS = {
    "docente", "modulo", "turno", "dia", "primeiro_horario", "ultimo_horario",
    "inicio", "fim",
}
CONTAGENS = ("preferenciais", "nao_preferenciais", "sem_informacao")


def carregar_disponibilidade(caminho):
    uri = caminho.resolve().as_uri() + "?mode=ro"
    disponibilidade = {}
    with closing(sqlite3.connect(uri, uri=True)) as banco:
        for docente, periodo, dados in banco.execute(
            "SELECT docente, periodo, dados FROM capturas WHERE tipo=? AND secao=?",
            ("disponibilidade", ""),
        ):
            try:
                resultado = ler_disponibilidade([json.loads(dados)])
                if resultado is None:
                    raise ValueError("grade incompleta")
                linhas, _ = resultado
            except (ValueError, TypeError, KeyError) as erro:
                raise ValueError(f"Disponibilidade de {docente} ({periodo}): {erro}") from erro
            for linha in linhas:
                faixa = FAIXA_HORARIA.fullmatch(" ".join(linha[0]["texto"].split()))
                if faixa is None:
                    continue
                inicio, fim = (hora.zfill(5) for hora in faixa.groups())
                for dia, celula in zip(DIAS, linha[1:]):
                    chave = (docente, periodo, dia, inicio, fim)
                    disponibilidade[chave] = " ".join(celula["texto"].casefold().split())
    return disponibilidade


def contar_status(linha, disponibilidade):
    turno = linha["turno"].strip().casefold()
    dia = linha["dia"].strip().casefold()
    horarios = GRADE.get(turno, ())
    primeiro = int(linha["primeiro_horario"])
    ultimo = int(linha["ultimo_horario"])
    if dia not in DIAS or not 1 <= primeiro <= ultimo <= len(horarios):
        raise ValueError("dia, turno ou posição fora da grade.")
    faixas = horarios[primeiro - 1:ultimo]
    if linha["inicio"] != faixas[0][0] or linha["fim"] != faixas[-1][1]:
        raise ValueError("hora de início ou fim diverge da grade. Regenere os encaixes.")
    prefixo = (linha["docente"], linha["modulo"], dia)
    status = Counter(disponibilidade.get((*prefixo, inicio, fim)) for inicio, fim in faixas)
    return dict(zip(CONTAGENS, (status["preferencial"], status["não preferencial"], status[None])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encaixes", type=Path, help="CSV gerado por gerar_encaixes.py.")
    parser.add_argument("--banco", type=Path, default=Path("capturas_sadhi.sqlite"))
    parser.add_argument("--saida", type=Path, default=Path("encaixes_com_disponibilidade.csv"))
    args = parser.parse_args()
    linhas = []
    try:
        disponibilidade = carregar_disponibilidade(args.banco)
        if not disponibilidade:
            parser.error("Nenhuma grade completa de disponibilidade foi encontrada no banco.")
        with args.encaixes.open(encoding="utf-8-sig", newline="") as entrada:
            leitor = csv.DictReader(entrada, delimiter=";")
            campos = leitor.fieldnames or []
            if CAMPOS_OBRIGATORIOS - set(campos) or set(CONTAGENS) & set(campos):
                parser.error("Use como entrada o CSV original gerado por gerar_encaixes.py.")
            for encaixe in leitor:
                try:
                    linhas.append({**encaixe, **contar_status(encaixe, disponibilidade)})
                except (ValueError, TypeError) as erro:
                    parser.error(f"Linha {leitor.line_num}: {erro}")
        if not linhas:
            parser.error("O CSV de encaixes está vazio.")
        with args.saida.open("x", encoding="utf-8-sig", newline="") as saida:
            escritor = csv.DictWriter(saida, (*campos, *CONTAGENS), delimiter=";")
            escritor.writeheader()
            escritor.writerows(linhas)
    except FileExistsError:
        parser.error(f"{args.saida} já existe. Escolha outro nome com --saida.")
    except (OSError, sqlite3.Error, ValueError, csv.Error) as erro:
        parser.error(str(erro))
    completas = sum(linha["sem_informacao"] == 0 for linha in linhas)
    print(f"{len(linhas)} encaixes em {args.saida}.")
    print(f"{completas} com dados para todas as aulas e {len(linhas) - completas} com dados faltantes.")


if __name__ == "__main__":
    main()
