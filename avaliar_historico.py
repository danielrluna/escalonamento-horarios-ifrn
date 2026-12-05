"""Cruza grades finais e disponibilidades históricas do mesmo docente e semestre."""
import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from avaliar_grade import horarios_diarios, percentual
from historico_docentes import (
    BANCO_HISTORICO, DIAS_HISTORICOS, conectar, hora, indice_semestre,
    janela_historica, normalizar_dia,
)

ROTULOS = {
    "preferencial": "preferenciais",
    "não preferencial": "nao_preferenciais",
    "sem informação": "sem_informacao",
}
ARQUIVOS = ("metricas_historicas_globais.json", "metricas_historicas_docentes.json")


def ler_criterios(caminho):
    if caminho is None:
        return None
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    if not isinstance(dados, list):
        raise ValueError("O arquivo de horários críticos precisa conter uma lista de critérios.")
    criterios = []
    for item in dados:
        campos = {"inicio", "fim", "dias", "semestres"}
        if not isinstance(item, dict) or set(item) - campos or not {"inicio", "fim"} <= item.keys():
            raise ValueError("Cada critério exige inicio e fim e aceita dias e semestres.")
        if any(not isinstance(item[c], str) for c in ("inicio", "fim")):
            raise ValueError("inicio e fim precisam ser horas em texto.")
        inicio, fim = hora(item["inicio"]), hora(item["fim"])
        if inicio >= fim:
            raise ValueError("O início da faixa crítica precisa preceder o fim.")
        for chave in ("dias", "semestres"):
            valores = item.get(chave)
            if chave in item and (
                not isinstance(valores, list) or not valores or any(not isinstance(v, str) for v in valores)
            ):
                raise ValueError(f"{chave} deve ser uma lista de textos não vazia, quando informado.")
        semestres = sorted(set(item.get("semestres", [])), key=indice_semestre)
        dias = sorted({normalizar_dia(d) for d in item.get("dias", [])}, key=DIAS_HISTORICOS.index)
        criterios.append(dict(inicio=inicio, fim=fim, dias=dias, semestres=semestres))
    return criterios


def horario_critico(aula, criterios):
    return any(
        (not c["semestres"] or aula["semestre"] in c["semestres"])
        and (not c["dias"] or aula["dia"] in c["dias"])
        and aula["inicio"] < c["fim"] and c["inicio"] < aula["fim"]
        for c in criterios
    )


def mapa_horarios(ocupacao):
    return [
        dict(dia=dia, inicio=inicio, fim=fim, horas_aula=carga)
        for (dia, inicio, fim), carga in sorted(
            ocupacao.items(), key=lambda item: (DIAS_HISTORICOS.index(item[0][0]), *item[0][1:])
        )
    ]


def sumarizar(aulas, criterios):
    contagens = Counter()
    ocupacao = Counter()
    ocupacao_critica = Counter()
    for aula in aulas:
        carga = aula["horas_aula"]
        faixa = (aula["dia"], aula["inicio"], aula["fim"])
        ocupacao[faixa] += carga
        contagens[ROTULOS[aula["classificacao"]]] += carga
        if criterios is not None and horario_critico(aula, criterios):
            ocupacao_critica[faixa] += carga
    criticas = ocupacao_critica.total() if criterios is not None else None
    total = contagens.total()
    conhecidas = total - contagens["sem_informacao"]
    return {
        "horas_aula": total,
        **{campo: contagens[campo] for campo in ROTULOS.values()},
        "aulas_com_informacao": conhecidas,
        "satisfacao_pct": percentual(contagens["preferenciais"], conhecidas),
        "cobertura_pct": percentual(conhecidas, total),
        "penalizacoes_observadas": contagens["nao_preferenciais"] if conhecidas else None,
        "aulas_criticas": criticas,
        "aulas_criticas_pct": percentual(criticas, total) if criticas is not None else None,
        "mapa_horarios": mapa_horarios(ocupacao),
        "mapa_horarios_criticos": mapa_horarios(ocupacao_critica) if criterios is not None else None,
    }


def referencias(capturas):
    return {
        tipo: {
            "estado": capturas[tipo]["estado"],
            "captura_id": capturas[tipo]["id"],
            "capturada_em": capturas[tipo]["capturada_em"],
            "observacao": capturas[tipo]["observacao"],
            "origem": capturas[tipo]["origem"],
        } if tipo in capturas else {"estado": "sem_registro", "captura_id": None}
        for tipo in ("grade_final", "disponibilidade")
    }


def avaliar_semestre(semestre, capturas, aulas, criterios):
    fontes = referencias(capturas)
    estado_grade = fontes["grade_final"]["estado"]
    resposta = dict(semestre=semestre, fontes=fontes)
    if estado_grade not in ("validada", "sem_aulas"):
        return {**resposta, "metricas": None}
    horarios, janelas, minutos = horarios_diarios(aulas, dias=DIAS_HISTORICOS)
    return {
        **resposta,
        "metricas": {
            **sumarizar(aulas, criterios),
            "dias_com_aulas": len(horarios),
            "esquema_semanal": list(horarios),
            "horarios_por_dia": horarios,
            "janelas": janelas,
            "tempo_ocioso_min": minutos,
            "aulas": [
                {
                    **{campo: a[campo] for campo in (
                        "dia", "faixa_original", "inicio", "fim", "disciplina", "turma",
                        "turno", "horas_aula", "classificacao",
                    )},
                    "horario_critico": horario_critico(a, criterios) if criterios is not None else None,
                }
                for a in sorted(aulas, key=lambda a: (DIAS_HISTORICOS.index(a["dia"]), a["inicio"]))
            ],
        },
    }


def esquemas(evolucao):
    modos = Counter(
        tuple(s["metricas"]["esquema_semanal"]) for s in evolucao
        if s["metricas"] and s["metricas"]["dias_com_aulas"]
    )
    mudancas = []
    transicoes = 0
    for anterior, atual in zip(evolucao, evolucao[1:]):
        a, b = anterior["metricas"], atual["metricas"]
        if not a or not b or not a["dias_com_aulas"] or not b["dias_com_aulas"]:
            continue
        transicoes += 1
        if a["esquema_semanal"] != b["esquema_semanal"]:
            mudancas.append(dict(de=anterior["semestre"], para=atual["semestre"],
                                  dias_antes=a["esquema_semanal"], dias_depois=b["esquema_semanal"]))
    maximo = max(modos.values(), default=0)
    return dict(
        esquemas_predominantes=[list(dias) for dias in modos if modos[dias] == maximo],
        frequencia_esquema_predominante=maximo,
        transicoes_comparaveis=transicoes,
        mudancas_de_esquema=mudancas,
    )


def cobertura_semestres(evolucao):
    fontes_grade = Counter(s["fontes"]["grade_final"]["estado"] for s in evolucao)
    fontes_disp = Counter(s["fontes"]["disponibilidade"]["estado"] for s in evolucao)
    grades = fontes_grade["validada"] + fontes_grade["sem_aulas"]
    return dict(
        semestres_disponiveis=grades,
        semestres_com_aulas=fontes_grade["validada"],
        semestres_sem_aulas=fontes_grade["sem_aulas"],
        semestres_com_disponibilidade=fontes_disp["validada"] + fontes_disp["parcial"],
        semestres_com_aulas_classificadas=sum(
            bool(s["metricas"] and s["metricas"]["aulas_com_informacao"]) for s in evolucao
        ),
        cobertura_grades_pct=percentual(grades, len(evolucao)),
        situacao_grades=dict(fontes_grade),
        situacao_disponibilidades=dict(fontes_disp),
    )


def avaliar(banco, periodos, criterios):
    capturas = defaultdict(dict)
    nomes = {}
    identidades_validadas = set()
    origens = defaultdict(set)
    aulas = defaultdict(list)
    filtros = ",".join("?" for _ in periodos)
    tem_correspondencias = banco.execute("PRAGMA user_version").fetchone()[0] >= 1
    fonte = ("SELECT * FROM capturas_reconciliadas" if tem_correspondencias else
             "SELECT *, docente_id || '@' || semestre AS id_analise, 0 AS identidade_validada "
             "FROM capturas_vigentes")
    # Prioriza uma revisão aproveitável se houver uma tentativa de falha de outra origem reconciliada.
    for r in banco.execute(
        f"{fonte} WHERE semestre IN ({filtros}) ORDER BY semestre, estado='falha' DESC, id", periodos
    ):
        docente_id = r["id_analise"]
        capturas[docente_id, r["semestre"]][r["tipo"]] = r
        nomes[docente_id] = r["docente"]
        origens[docente_id].add(r["docente_id"])
        if r["identidade_validada"]:
            identidades_validadas.add(docente_id)
    tabela_aulas = "aulas_reconciliadas" if tem_correspondencias else "aulas_historicas"
    for r in banco.execute(
        f"SELECT * FROM {tabela_aulas} WHERE semestre IN ({filtros}) ORDER BY semestre, dia, inicio",
        periodos,
    ):
        docente_id = r["docente_id"] if tem_correspondencias else f"{r['docente_id']}@{r['semestre']}"
        aulas[docente_id, r["semestre"]].append(r)
    docentes = []
    for docente_id, nome in sorted(nomes.items()):
        evolucao = [
            avaliar_semestre(s, capturas.get((docente_id, s), {}), aulas.get((docente_id, s), []), criterios)
            for s in periodos
        ]
        acumulado = sumarizar([a for s in periodos for a in aulas.get((docente_id, s), [])], criterios)
        cobertura = cobertura_semestres(evolucao)
        validada = docente_id in identidades_validadas
        docentes.append(dict(docente_id=docente_id, docente=nome, **cobertura,
                             ids_de_origem=sorted(origens[docente_id]),
                             identidade_validada=validada,
                             penalizacoes_elegiveis_compensacao=(
                                 acumulado["penalizacoes_observadas"] if validada else None
                             ),
                             acumulado=acumulado if cobertura["semestres_disponiveis"] else None,
                             evolucao=evolucao, **esquemas(evolucao)))

    por_semestre = {}
    for i, semestre in enumerate(periodos):
        evolucao = [d["evolucao"][i] for d in docentes]
        cobertura = cobertura_semestres(evolucao)
        # Aqui o universo é o conjunto de docentes observados na janela, por semestre.
        por_semestre[semestre] = dict(
            docentes_no_historico=len(docentes),
            docentes_com_grade=cobertura["semestres_disponiveis"],
            docentes_com_aulas=cobertura["semestres_com_aulas"],
            docentes_com_disponibilidade=cobertura["semestres_com_disponibilidade"],
            situacao_grades=cobertura["situacao_grades"],
            situacao_disponibilidades=cobertura["situacao_disponibilidades"],
            metricas=sumarizar(
                [a for (_, s), faixas in aulas.items() if s == semestre for a in faixas], criterios
            ) if cobertura["semestres_disponiveis"] else None,
        )
    cobertura = cobertura_semestres([s for d in docentes for s in d["evolucao"]])
    globais = dict(
        semestres_disponiveis=sum(p["docentes_com_grade"] > 0 for p in por_semestre.values()),
        docentes_no_historico=len(docentes),
        identidades_validadas=len(identidades_validadas),
        identidades_pendentes=len(docentes) - len(identidades_validadas),
        cobertura_pares_docente_semestre_pct=cobertura["cobertura_grades_pct"],
        acumulado=sumarizar([a for faixas in aulas.values() for a in faixas], criterios)
        if cobertura["semestres_disponiveis"] else None,
        por_semestre=por_semestre,
    )
    return globais, docentes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alvo", default="2027.1", help="Semestre a escalonar.")
    parser.add_argument("--semestres", type=int, default=8, help="Tamanho da janela histórica, de 1 a 8.")
    parser.add_argument("--banco", type=Path, default=BANCO_HISTORICO)
    parser.add_argument("--criticos", type=Path, help="JSON com os critérios institucionais.")
    parser.add_argument("--saida", type=Path, default=Path("dados/historico"))
    args = parser.parse_args()
    try:
        periodos = janela_historica(args.alvo, args.semestres)
        criterios = ler_criterios(args.criticos)
        with closing(conectar(args.banco, somente_leitura=True)) as banco:
            banco.execute("BEGIN")  # Usa a mesma revisão em todas as leituras.
            globais, docentes = avaliar(banco, periodos, criterios)
        origem = dict(banco=args.banco.name, alvo=args.alvo, semestres=periodos, criterios_criticos=criterios)
        args.saida.mkdir(parents=True, exist_ok=True)
        caminhos = [args.saida / nome for nome in ARQUIVOS]
        for caminho in caminhos:
            if caminho.exists():
                raise FileExistsError(f"{caminho} já existe. Use outro diretório de saída.")
        for caminho, dados in zip(caminhos, ({**origem, **globais}, {**origem, "docentes": docentes})):
            with caminho.open("x", encoding="utf-8") as arquivo:
                json.dump(dados, arquivo, ensure_ascii=False, indent=2)
                arquivo.write("\n")
    except (OSError, ValueError, sqlite3.Error) as erro:
        parser.error(str(erro))
    print(f"{len(docentes)} docente(s) com registros na janela. Métricas locais em {args.saida}.")


if __name__ == "__main__":
    main()
