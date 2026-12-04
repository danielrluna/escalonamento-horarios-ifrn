"""Enumera as posições possíveis de cada bloco na grade de Ipanguaçu."""
import argparse
import csv
from itertools import pairwise
from pathlib import Path

DIAS = ("segunda", "terça", "quarta", "quinta", "sexta")
GRADE = {
    "manhã": (
        ("07:00", "07:45"), ("07:45", "08:30"),
        ("08:50", "09:35"), ("09:35", "10:20"),
        ("10:30", "11:15"), ("11:15", "12:00"),
    ),
    "tarde": (
        ("13:00", "13:45"), ("13:45", "14:30"),
        ("14:40", "15:25"), ("15:25", "16:10"),
        ("16:30", "17:15"), ("17:15", "18:00"),
    ),
    "noite": (
        ("19:00", "19:45"), ("19:45", "20:30"),
        ("20:45", "21:30"), ("21:30", "22:15"),
    ),
}
COLUNAS_ENCAIXE = (
    "dia", "primeiro_horario", "ultimo_horario",
    "inicio", "fim", "minutos_de_intervalo",
)
COLUNAS_BLOCO = {"turno", "modulo", "id_oferta", "bloco_na_oferta", "aulas_consecutivas"}


def em_minutos(hora):
    h, m = map(int, hora.split(":"))
    return 60 * h + m


def encaixes(bloco, linha):
    turno = bloco["turno"].strip().casefold()
    horarios = GRADE.get(turno)
    if horarios is None:
        raise ValueError(f"Linha {linha}: turno desconhecido: {bloco['turno']!r}.")
    try:
        duracao = int(bloco["aulas_consecutivas"])
    except (TypeError, ValueError) as erro:
        raise ValueError(f"Linha {linha}: duração inválida.") from erro
    if not 1 <= duracao <= len(horarios):
        raise ValueError(f"Linha {linha}: bloco de {duracao} aula(s) não cabe no turno {turno}.")

    for dia in DIAS:
        for posicao in range(len(horarios) - duracao + 1):
            janela = horarios[posicao:posicao + duracao]
            pausa = sum(
                em_minutos(inicio_seguinte) - em_minutos(fim_anterior)
                for (_, fim_anterior), (inicio_seguinte, _) in pairwise(janela)
            )
            yield {
                **bloco,
                "dia": dia,
                "primeiro_horario": posicao + 1,
                "ultimo_horario": posicao + duracao,
                "inicio": janela[0][0],
                "fim": janela[-1][1],
                "minutos_de_intervalo": pausa,
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blocos", type=Path, help="CSV gerado pelo conversor com --blocos.")
    parser.add_argument("--saida", type=Path, default=Path("encaixes_sadhi.csv"))
    args = parser.parse_args()

    candidatos = []
    quantidade = 0
    try:
        with args.blocos.open(encoding="utf-8-sig", newline="") as entrada:
            leitor = csv.DictReader(entrada, delimiter=";")
            campos = leitor.fieldnames or []
            faltantes = COLUNAS_BLOCO - set(campos)
            if faltantes:
                parser.error(f"Colunas ausentes: {', '.join(sorted(faltantes))}.")
            if set(COLUNAS_ENCAIXE) & set(campos):
                parser.error("Use o CSV de blocos como entrada.")
            for bloco in leitor:
                if None in bloco or None in bloco.values():
                    parser.error(f"Linha {leitor.line_num}: número incorreto de campos.")
                candidatos.extend(encaixes(bloco, leitor.line_num))
                quantidade += 1
        if not quantidade:
            parser.error("O CSV não tem blocos.")
        with args.saida.open("x", encoding="utf-8-sig", newline="") as saida:
            escritor = csv.DictWriter(saida, (*campos, *COLUNAS_ENCAIXE), delimiter=";")
            escritor.writeheader()
            escritor.writerows(candidatos)
    except FileExistsError:
        parser.error(f"{args.saida} já existe. Escolha outro nome com --saida.")
    except (OSError, ValueError, csv.Error) as erro:
        parser.error(str(erro))
    print(f"{len(candidatos)} encaixes para {quantidade} blocos em {args.saida}.")


if __name__ == "__main__":
    main()
