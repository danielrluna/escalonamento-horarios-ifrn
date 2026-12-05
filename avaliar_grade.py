"""Avalia as alocações de uma proposta de grade, sem acessar o SADHI."""
import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from statistics import mean, median, pstdev

from gerar_encaixes import DIAS, GRADE, em_minutos

CHAVE = ("modulo", "id_oferta", "bloco_na_oferta")
STATUS = ("preferenciais", "nao_preferenciais", "sem_informacao")
NUMEROS = (*STATUS, "aulas_consecutivas", "minutos_de_intervalo",
           "primeiro_horario", "ultimo_horario")
CAMPOS = {*CHAVE, *NUMEROS, "docente", "turma", "dia", "turno", "inicio", "fim"}
SAIDAS = ("metricas_globais.json", "metricas_docentes.csv", "metricas_docentes.json")


def identidade(valor):
    return " ".join(valor.casefold().split())


def ler_proposta(conteudo):
    leitor = csv.DictReader(io.StringIO(conteudo.decode("utf-8-sig"), newline=""), delimiter=";")
    faltantes = CAMPOS - set(leitor.fieldnames or [])
    if faltantes:
        raise ValueError(f"Colunas ausentes: {', '.join(sorted(faltantes))}.")
    chaves = set()
    blocos = []
    for linha in leitor:
        try:
            if None in linha or None in linha.values():
                raise ValueError("número incorreto de campos")
            bloco = {campo: valor.strip() for campo, valor in linha.items()}
            chave = tuple(bloco[campo] for campo in CHAVE)
            if not all(chave) or not bloco["docente"] or not bloco["turma"]:
                raise ValueError("identificação incompleta")
            if chave in chaves:
                raise ValueError("bloco repetido; use a proposta, com um encaixe por bloco")
            for campo in NUMEROS:
                bloco[campo] = int(bloco[campo])
            primeiro, ultimo = bloco["primeiro_horario"], bloco["ultimo_horario"]
            grade = GRADE.get(bloco["turno"], ())
            if bloco["dia"] not in DIAS or not 1 <= primeiro <= ultimo <= len(grade):
                raise ValueError("horário fora da grade")
            faixas = grade[primeiro - 1:ultimo]
            pausa = sum(em_minutos(b[0]) - em_minutos(a[1]) for a, b in pairwise(faixas))
            if (bloco["inicio"], bloco["fim"], bloco["minutos_de_intervalo"]) != (
                faixas[0][0], faixas[-1][1], pausa
            ):
                raise ValueError("início, fim ou intervalo diverge da grade")
            if (len(faixas) != bloco["aulas_consecutivas"]
                    or any(bloco[campo] < 0 for campo in STATUS)
                    or sum(bloco[campo] for campo in STATUS) != len(faixas)):
                raise ValueError("duração ou contagens de preferência inconsistentes")
        except ValueError as erro:
            raise ValueError(f"Linha {leitor.line_num}: {erro}.") from erro
        chaves.add(chave)
        blocos.append(bloco)
    if not blocos:
        raise ValueError("O CSV da proposta está vazio.")
    return blocos


def percentual(parte, total):
    return 100 * parte / total if total else None


def totais(blocos):
    contagens = {campo: sum(b[campo] for b in blocos) for campo in STATUS}
    carga = sum(b["aulas_consecutivas"] for b in blocos)
    conhecidas = carga - contagens["sem_informacao"]
    return {
        "horas_aula": carga,
        **contagens,
        "aulas_com_informacao": conhecidas,
        "cobertura_pct": percentual(conhecidas, carga),
        "blocos_com_intervalo": sum(b["minutos_de_intervalo"] > 0 for b in blocos),
    }


def horarios_diarios(blocos, dias=DIAS):
    por_dia = defaultdict(list)
    for bloco in blocos:
        por_dia[bloco["dia"]].append((bloco["inicio"], bloco["fim"]))
    horarios = {}
    janelas = minutos = 0
    for dia in dias:
        if dia not in por_dia:
            continue
        faixas = sorted(por_dia[dia])
        inicio, fim = faixas[0]
        for proximo_inicio, proximo_fim in faixas[1:]:
            if proximo_inicio > fim:
                janelas += 1
                minutos += em_minutos(proximo_inicio) - em_minutos(fim)
            fim = max(fim, proximo_fim)
        horarios[dia] = {"inicio_primeira": inicio, "fim_ultima": fim}
    return horarios, janelas, minutos


def avaliar_docentes(blocos):
    grupos = defaultdict(list)
    for bloco in blocos:
        grupos[bloco["modulo"], identidade(bloco["docente"])].append(bloco)
    docentes = []
    for (modulo, _), grupo in sorted(grupos.items()):
        resumo = totais(grupo)
        horarios, janelas, minutos = horarios_diarios(grupo)
        docentes.append({
            "modulo": modulo,
            "docente": grupo[0]["docente"],
            **resumo,
            "satisfacao_pct": percentual(resumo["preferenciais"], resumo["aulas_com_informacao"]),
            "dias_com_aulas": len(horarios),
            "dias": list(horarios),
            "horarios_por_dia": horarios,
            "janelas": janelas,
            "tempo_ocioso_min": minutos,
        })
    return docentes


def avaliar_global(blocos, docentes):
    resumo = totais(blocos)
    por_docente = defaultdict(Counter)
    for docente in docentes:
        por_docente[identidade(docente["docente"])].update({campo: docente[campo] for campo in STATUS})
    indices = [
        percentual(d["preferenciais"], d["preferenciais"] + d["nao_preferenciais"])
        for d in por_docente.values() if d["preferenciais"] or d["nao_preferenciais"]
    ]

    ocupacoes = Counter()
    for bloco in blocos:
        for recurso in ("docente", "turma"):
            for posicao in range(bloco["primeiro_horario"], bloco["ultimo_horario"] + 1):
                ocupacao = (bloco["modulo"], bloco["dia"], bloco["turno"], posicao,
                            recurso, identidade(bloco[recurso]))
                ocupacoes[ocupacao] += 1
    conflitos = Counter()
    for ocupacao, quantidade in ocupacoes.items():
        conflitos[ocupacao[-2]] += quantidade * (quantidade - 1) // 2

    return {
        **resumo,
        "docentes": len(por_docente),
        "turmas": len({(b["modulo"], identidade(b["turma"])) for b in blocos}),
        "ofertas": len({(b["modulo"], b["id_oferta"]) for b in blocos}),
        "blocos": len(blocos),
        **{f"{campo}_pct": percentual(resumo[campo], resumo["horas_aula"]) for campo in STATUS},
        "docentes_todas_preferenciais": sum(
            d["nao_preferenciais"] == d["sem_informacao"] == 0 for d in por_docente.values()
        ),
        "docentes_sem_informacao": len(por_docente) - len(indices),
        "satisfacao_media_pct": mean(indices) if indices else None,
        "satisfacao_mediana_pct": median(indices) if indices else None,
        "satisfacao_minima_pct": min(indices) if indices else None,
        "satisfacao_maxima_pct": max(indices) if indices else None,
        "satisfacao_desvio_padrao_pp": pstdev(indices) if indices else None,
        "media_dias_com_aulas": mean(d["dias_com_aulas"] for d in docentes),
        "conflitos_docentes": conflitos["docente"],
        "conflitos_turmas": conflitos["turma"],
        "conflitos": conflitos.total(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposta", type=Path, help="CSV gerado por escalonar.py.")
    parser.add_argument("--saida", type=Path, default=Path("dados/avaliacao"), help="Diretório de saída.")
    args = parser.parse_args()
    try:
        conteudo = args.proposta.read_bytes()
        blocos = ler_proposta(conteudo)
        docentes = avaliar_docentes(blocos)
        modulos = sorted({b["modulo"] for b in blocos})
        globais = {
            "origem": {
                "proposta": args.proposta.name,
                "sha256": hashlib.sha256(conteudo).hexdigest(),
                "periodos_captura": sorted({b["periodo_captura"] for b in blocos if b.get("periodo_captura")}),
            },
            "total": avaliar_global(blocos, docentes),
            "por_modulo": {
                modulo: avaliar_global(
                    [b for b in blocos if b["modulo"] == modulo],
                    [d for d in docentes if d["modulo"] == modulo],
                )
                for modulo in modulos
            },
        }
        args.saida.mkdir(parents=True, exist_ok=True)
        global_json, docente_csv, docente_json = (args.saida / nome for nome in SAIDAS)
        for caminho in (global_json, docente_csv, docente_json):
            if caminho.exists():
                raise FileExistsError(f"{caminho} já existe. Escolha outro diretório com --saida.")
        for caminho, dados in ((global_json, globais), (docente_json, docentes)):
            with caminho.open("x", encoding="utf-8") as arquivo:
                json.dump(dados, arquivo, ensure_ascii=False, indent=2)
                arquivo.write("\n")
        with docente_csv.open("x", encoding="utf-8-sig", newline="") as arquivo:
            escritor = csv.DictWriter(arquivo, fieldnames=list(docentes[0]), delimiter=";")
            escritor.writeheader()
            for docente in docentes:
                escritor.writerow({
                    **docente,
                    "dias": ", ".join(docente["dias"]),
                    "horarios_por_dia": json.dumps(docente["horarios_por_dia"], ensure_ascii=False),
                })
    except (OSError, ValueError, csv.Error) as erro:
        parser.error(str(erro))
    print(f"Métricas geradas em {args.saida}.")


if __name__ == "__main__":
    main()
