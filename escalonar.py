"""Escolhe um horário por bloco e gera uma proposta de grade semanal."""
import argparse
import csv
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from ortools.sat.python import cp_model

from gerar_encaixes import DIAS, GRADE

CAMPOS = {
    "modulo", "id_oferta", "bloco_na_oferta", "docente", "turma", "disciplina",
    "agrupamento", "dia", "turno", "inicio", "fim", "primeiro_horario",
    "ultimo_horario", "aulas_consecutivas", "minutos_de_intervalo", "preferenciais",
    "nao_preferenciais", "sem_informacao",
}
CONTAGENS = ("preferenciais", "nao_preferenciais", "sem_informacao")
MISTO = "duas aulas geminadas e uma separada"


def texto(valor):
    return " ".join(valor.casefold().split())


def ler_encaixes(caminho):
    blocos = defaultdict(list)
    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter=";")
        campos = leitor.fieldnames or []
        faltantes = CAMPOS - set(campos)
        if faltantes:
            raise ValueError(f"Colunas ausentes: {', '.join(sorted(faltantes))}.")
        for linha in leitor:
            try:
                if None in linha or None in linha.values():
                    raise ValueError("número incorreto de campos")
                for campo in (
                    *CONTAGENS, "aulas_consecutivas", "minutos_de_intervalo",
                    "primeiro_horario", "ultimo_horario",
                ):
                    linha[campo] = int(linha[campo])
                turno = linha["turno"] = texto(linha["turno"])
                dia = linha["dia"] = texto(linha["dia"])
                horarios = GRADE.get(turno, ())
                primeiro, ultimo = linha["primeiro_horario"], linha["ultimo_horario"]
                if dia not in DIAS or not 1 <= primeiro <= ultimo <= len(horarios):
                    raise ValueError("dia, turno ou posição fora da grade")
                if (linha["inicio"], linha["fim"]) != (horarios[primeiro - 1][0], horarios[ultimo - 1][1]):
                    raise ValueError("início ou fim diferente da grade")
                duracao = linha["aulas_consecutivas"]
                if (
                    ultimo - primeiro + 1 != duracao
                    or any(linha[k] < 0 for k in (*CONTAGENS, "minutos_de_intervalo"))
                    or sum(linha[k] for k in CONTAGENS) != duracao
                ):
                    raise ValueError("duração ou contagens de preferência inconsistentes")
                chave = tuple(linha[k].strip() for k in ("modulo", "id_oferta", "bloco_na_oferta"))
                identidade = ("docente", "turma", "disciplina", "turno", "agrupamento", "aulas_consecutivas")
                if not all(chave) or not all(texto(linha[k]) for k in ("docente", "turma", "disciplina")):
                    raise ValueError("identificação do bloco incompleta")
                if blocos[chave] and any(linha[k] != blocos[chave][0][k] for k in identidade):
                    raise ValueError("o mesmo bloco tem dados de origem diferentes")
                blocos[chave].append(linha)
            except ValueError as erro:
                raise ValueError(f"Linha {leitor.line_num}: {erro}.") from erro
    if not blocos:
        raise ValueError("O CSV de encaixes está vazio.")
    return campos, blocos


def criar_modelo(blocos, args):
    modelo = cp_model.CpModel()
    ocupacoes = defaultdict(list)
    mistos = defaultdict(list)
    opcoes = []
    total_aulas = sum(candidatos[0]["aulas_consecutivas"] for candidatos in blocos.values())
    faltantes = []

    for chave, candidatos in blocos.items():
        escolhas = []
        for linha in candidatos:
            if args.bloquear_nao_preferenciais and (linha["nao_preferenciais"] or linha["sem_informacao"]):
                continue
            if args.proibir_intervalos and linha["minutos_de_intervalo"]:
                continue
            variavel = modelo.new_bool_var(f"encaixe_{len(opcoes)}")
            opcoes.append((linha, variavel))
            escolhas.append(variavel)
            prefixo = (chave[0], linha["dia"], linha["turno"])
            for posicao in range(linha["primeiro_horario"], linha["ultimo_horario"] + 1):
                for recurso in ("docente", "turma"):
                    ocupacoes[(*prefixo, posicao, recurso, texto(linha[recurso]))].append(variavel)
            if texto(linha["agrupamento"]) == MISTO:
                mistos[(chave[:2], linha["dia"], linha["turno"])].append((linha, variavel))
        if escolhas:
            modelo.add_exactly_one(escolhas)
        else:
            linha = candidatos[0]
            faltantes.append(f"{linha['disciplina']} / {linha['turma']} / bloco {chave[2]}")
    if faltantes:
        raise ValueError(f"{len(faltantes)} blocos ficaram sem encaixe com os filtros. Exemplo: {faltantes[0]}.")

    for escolhas in ocupacoes.values():
        if len(escolhas) > 1:
            modelo.add_at_most_one(escolhas)
    for grupo in mistos.values():
        for (a, x), (b, y) in combinations(grupo, 2):
            if {a["aulas_consecutivas"], b["aulas_consecutivas"]} == {1, 2} and (
                a["ultimo_horario"] + 1 == b["primeiro_horario"]
                or b["ultimo_horario"] + 1 == a["primeiro_horario"]
            ):
                modelo.add_at_most_one([x, y])

    modelo.minimize(sum(
        ((total_aulas + 1) * linha["sem_informacao"] + linha["nao_preferenciais"]) * variavel
        for linha, variavel in opcoes
    ))
    return modelo, opcoes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encaixes", type=Path, help="CSV com as contagens de disponibilidade.")
    parser.add_argument("--saida", type=Path, default=Path("proposta_grade.csv"))
    parser.add_argument("--tempo", type=int, default=60, help="Limite de busca em segundos.")
    parser.add_argument("--bloquear-nao-preferenciais", action="store_true")
    parser.add_argument("--proibir-intervalos", action="store_true")
    args = parser.parse_args()
    if args.tempo < 1:
        parser.error("--tempo precisa ser positivo.")

    try:
        campos, blocos = ler_encaixes(args.encaixes)
        modelo, opcoes = criar_modelo(blocos, args)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = args.tempo
        estado = solver.solve(modelo)
        if estado == cp_model.INFEASIBLE:
            parser.error("As restrições são incompatíveis. O modelo não admite uma grade completa.")
        if estado == cp_model.UNKNOWN:
            parser.error("O limite de busca terminou sem encontrar uma grade. Aumente --tempo.")
        if estado not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            parser.error(f"O solver retornou {solver.status_name(estado)}.")
        grade = [linha for linha, variavel in opcoes if solver.boolean_value(variavel)]
        grade.sort(key=lambda linha: (linha["modulo"], DIAS.index(linha["dia"]), linha["inicio"], linha["turma"]))
        with args.saida.open("x", encoding="utf-8-sig", newline="") as arquivo:
            escritor = csv.DictWriter(arquivo, campos, delimiter=";")
            escritor.writeheader()
            escritor.writerows(grade)
    except FileExistsError:
        parser.error(f"{args.saida} já existe. Escolha outro nome com --saida.")
    except (OSError, ValueError, csv.Error) as erro:
        parser.error(str(erro))

    totais = ", ".join(f"{sum(linha[k] for linha in grade)} {k.replace('_', ' ')}" for k in CONTAGENS)
    print(f"{len(grade)} blocos em {args.saida}. Aulas: {totais}.")
    print("Preferências otimizadas." if estado == cp_model.OPTIMAL else "Grade viável dentro do tempo de busca.")


if __name__ == "__main__":
    main()
