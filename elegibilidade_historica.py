"""Separa participação no alvo, evidência de identidade e apuração histórica."""
import hashlib
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from avaliar_grade import percentual
from cadastro_historico import CAMPOS_TOTAIS
from historico_docentes import indice_semestre
from normalizar_disciplinas import ofertas
from validar_historico import GENERICO, chave_nome

BANCO_OFERTAS = Path("capturas_sadhi.sqlite")
ALVO_PADRAO = "2027.1"


def chave_catalogo(nome):
    return "local-" + hashlib.sha256(chave_nome(nome).encode()).hexdigest()[:16]


def ler_ofertas(caminho):
    if not caminho.is_file():
        return {}
    cargas = defaultdict(Counter)
    with closing(sqlite3.connect(caminho.resolve().as_uri() + "?mode=ro", uri=True)) as banco:
        for r in banco.execute("SELECT docente,periodo,secao,dados FROM capturas WHERE tipo='disciplinas' AND secao=''"):
            for docente, *_, carga, agrupamento, modulo in ofertas(*r):
                if carga > 0:
                    cargas[modulo][docente] += carga
    return cargas


def consultar_ids_legados(banco):
    if banco.execute("PRAGMA user_version").fetchone()[0] < 1:
        return []
    return [tuple(r) for r in banco.execute(
        """SELECT DISTINCT c.docente, i.candidato FROM capturas c
           JOIN identidades_historicas i ON i.id_origem=c.docente_id
           WHERE c.tipo='grade_final' AND i.candidato IS NOT NULL"""
    )]


def classe(d):
    if d.get("classificacao"):
        return d["classificacao"]
    nome = chave_nome(d["nome"])
    if nome in GENERICO or nome == "professor redes":
        return "generico"
    if not any(c.isalpha() for c in nome):
        return "desconhecida"
    if d.get("id_sadhi") or d.get("confirmacao_identidade") or d.get("nascido_de_oferta"):
        return "real"
    return "provisorio"


def preparar_catalogo(docentes, ofertas_alvo, alvo, ids_legados):
    linhas = {d["id"]: dict(d) for d in docentes}
    nomes = defaultdict(set)
    for d in linhas.values():
        for nome in [d["nome"], *d.get("aliases", [])]:
            nomes[chave_nome(nome)].add(d["id"])

    ambiguas = []
    for nome, carga in ofertas_alvo.items():
        ids = nomes[chave_nome(nome)]
        # Um cadastro explícito é preferido a uma linha transitória do catálogo.
        cadastrados = {k for k in ids if linhas[k]["cadastrado"]}
        ids = cadastrados or ids
        if len(ids) > 1:
            ambiguas.append(dict(nome=nome, horas_aula=carga, motivo="mais de uma identidade para o nome"))
            continue
        if not ids:
            chave = chave_catalogo(nome)
            linhas[chave] = dict(id=chave, nome=nome, aliases=[], periodos=[], cadastrado=False,
                                 aparece=[], semestres_observados=0, semestres_confirmados=0,
                                 semestres_validados=0, inconsistencias=0, situacao_validacao="pendente")
            nomes[chave_nome(nome)].add(chave)
        else:
            chave = next(iter(ids))
        linha = linhas[chave]
        linha["carga_alvo"] = linha.get("carga_alvo", 0) + carga
        linha["nascido_de_oferta"] = True

    legados, por_sadhi = defaultdict(set), defaultdict(set)
    for nome, id_sadhi in ids_legados:
        n = chave_nome(nome)
        legados[n].add(id_sadhi)
        por_sadhi[id_sadhi].add(n)
    confirmados = defaultdict(set)
    for d in linhas.values():
        if d.get("id_sadhi"):
            confirmados[d["id_sadhi"]].add(d["id"])
    candidatos = []
    for d in linhas.values():
        classificacao = classe(d)
        d["classificacao_efetiva"] = classificacao
        d["carga_alvo"] = d.get("carga_alvo", 0)
        ajuste = d.get("elegibilidade_por_semestre", {}).get(alvo, d.get("elegivel_escalonamento"))
        d["ajuste_alvo"] = ajuste
        d["participa_alvo"] = d["carga_alvo"] > 0
        d["elegivel_alvo"] = classificacao == "real" and d["participa_alvo"] and ajuste is not False
        d["categoria_alvo"] = ("real_com_participacao" if d["participa_alvo"]
                               else "real_sem_participacao") if classificacao == "real" else classificacao
        n = chave_nome(d["nome"])
        ids = legados[n]
        if classificacao in ("generico", "desconhecida") or d.get("confirmacao_identidade") or d.get("id_sadhi"):
            continue
        if len(nomes[n]) != 1 or len(ids) > 1:
            d["conflito_identidade"] = "Nome compartilhado ou múltiplos IDs legados."
            continue
        id_sadhi = next(iter(ids)) if ids else None
        if id_sadhi and (len(por_sadhi[id_sadhi]) != 1 or confirmados[id_sadhi] - {d["id"]}):
            d["conflito_identidade"] = "ID SADHI associado a múltiplos nomes ou cadastros."
            continue
        if id_sadhi or d["participa_alvo"]:
            fontes = (["ID observado no acervo docente"] if id_sadhi else []) + (
                ["Nome nas disciplinas do semestre-alvo"] if d["participa_alvo"] else []
            )
            candidato = dict(id=d["id"], nome=d["nome"], id_sadhi=id_sadhi, fontes=fontes)
            d["candidato_identidade"] = candidato
            candidatos.append(candidato)
    return sorted(linhas.values(), key=lambda d: chave_nome(d["nome"])), candidatos, ambiguas


def diagnosticar(pacote, docentes, alvo):
    por_id = {d["id"]: d for d in docentes}
    por_nome = defaultdict(list)
    for d in docentes:
        por_nome[chave_nome(d["nome"])].append(d)
    por_sadhi = defaultdict(list)
    for d in docentes:
        if d.get("id_sadhi"):
            por_sadhi[d["id_sadhi"]].append(d)
    historico, antes_identificacao, identificadas = defaultdict(set), defaultdict(set), defaultdict(set)
    temporais_por_semestre = defaultdict(set)
    genericas = desconhecidas = identificadas_atr = validadas_atr = 0
    limite = indice_semestre(alvo)
    for a in pacote["aulas"]:
        nome = chave_nome(a["docente"] or "")
        possiveis = por_sadhi[a["id_docente"]] if a["id_docente"] else []
        d = por_id.get(a["id_cadastro"]) or (possiveis[0] if len(possiveis) == 1 else None)
        if not d and len(por_nome[nome]) == 1:
            d = por_nome[nome][0]
        if a["generico"] or d and d["classificacao_efetiva"] == "generico":
            genericas += 1
            continue
        desconhecidas += not a["docente"] or bool(d and d["classificacao_efetiva"] == "desconhecida")
        classe_pendente = d and d["classificacao_efetiva"] in ("provisorio", "desconhecida")
        identidade = bool(a["docente"] and a["identidade"] != "ambigua" and not classe_pendente and (
            a["id_docente"] or d and (d.get("confirmacao_identidade") or d.get("id_sadhi"))
        ))
        identificadas_atr += identidade
        validadas_atr += a["estado_temporal"] == "validada"
        if indice_semestre(a["semestre"]) >= limite or not a["docente"] or (
            d and d["classificacao_efetiva"] == "desconhecida"
        ):
            continue
        if d:
            historico[d["id"]].add(a["semestre"])
        ocupacao = (a["semestre"], a["dia"], a["inicio"], a["fim"])
        antes_identificacao[d["id"] if d else "rotulo:" + nome].add(ocupacao)
        if identidade and d:
            identificadas[d["id"]].add(ocupacao)
            if a["estado_temporal"] == "validada":
                temporais_por_semestre[d["id"], a["semestre"]].add(ocupacao)

    elegiveis = [d for d in docentes if d["elegivel_alvo"]]
    ids_elegiveis = {d["id"] for d in elegiveis}
    indicadores = pacote["indicadores_temporais"]
    temporais = Counter()
    for (chave, _), faixas in temporais_por_semestre.items():
        temporais[chave] += len(faixas)
    aptas, apuradas = {}, {}
    linhas = []
    for d in docentes:
        chave = d["id"]
        serie = [s for s in indicadores.get(chave, {}).get("serie", []) if indice_semestre(s["semestre"]) < limite]
        ativos = sum(s["atuacao"] for s in serie)
        vistos = [s for s in serie if s["carga_validada"] is not None]
        conferidos = [s for s in vistos if
                       s["carga_validada"] == len(temporais_por_semestre[chave, s["semestre"]])]
        esquemas = [s for s in conferidos if s["esquema"] in ("segunda-quarta", "quarta-sexta")]
        medidos = [s for s in esquemas if s["criticos"] is not None]
        if chave in ids_elegiveis and chave in temporais and esquemas:
            aptas[chave] = sum(s["carga_validada"] for s in esquemas)
        if chave in aptas and medidos:
            apuradas[chave] = sum(s["carga_validada"] for s in medidos)
        if chave not in ids_elegiveis:
            continue
        categorias = {k: sum(s["criticos"][k] for s in medidos) for k in CAMPOS_TOTAIS} if chave in apuradas else {}
        total = sum(categorias.values()) if categorias else None
        linhas.append(dict(
            id=chave, nome=d["nome"], ativos=ativos if ativos else None, apurados=len(medidos) if categorias else None,
            historico=len(historico[chave]), validados=len(vistos), esquemas=len(esquemas),
            status_esquemas=dict(Counter(s["status_esquema"] for s in vistos)),
            **{k: categorias.get(k) for k in CAMPOS_TOTAIS},
            criticos_total=total, media_criticos=total / len(medidos) if total is not None else None,
            pct_carga_em_criticos=percentual(total, apuradas[chave]) if total is not None else None,
            cobertura_pct=percentual(len(conferidos), ativos),
            pendencia=("Sem histórico" if not historico[chave] else "Identidade sem confirmação" if chave not in identificadas
                       else "Sem validação temporal" if not vistos else "Identidade parcial na carga validada" if not conferidos
                       else "Esquema indefinido ou candidato" if not esquemas
                       else "Carga crítica não apurável" if total is None else None),
        ))
    etapas = [
        ("Ocupação histórica com nome", {k: len(v) for k, v in antes_identificacao.items()}),
        ("Identificação confirmada", {k: len(v) for k, v in identificadas.items()}),
        ("Validação temporal", temporais),
        ("Elegibilidade no semestre-alvo", {k: v for k, v in temporais.items() if k in ids_elegiveis}),
        ("Esquema semanal classificado", aptas),
        ("Horários críticos apuráveis", apuradas),
    ]
    funil = []
    for nome, grupo in etapas:
        pessoas, carga = len(grupo), sum(grupo.values())
        funil.append(dict(etapa=nome, docentes=pessoas, horas=carga,
                          docentes_excluidos=funil[-1]["docentes"] - pessoas if funil else None,
                          horas_excluidas=funil[-1]["horas"] - carga if funil else None))
    ranking = sorted([r for r in linhas if r["criticos_total"] is not None],
                     key=lambda r: (-r["criticos_total"], r["nome"]))
    series_nao_genericas = [s for chave, indicador in indicadores.items()
                            if chave in por_id and por_id[chave]["classificacao_efetiva"] not in ("generico", "desconhecida")
                            for s in indicador["serie"]]
    cobertura_esquemas = dict(
        numerador=sum(s["carga_validada"] or 0 for s in series_nao_genericas if s["criticos"] is not None),
        denominador=sum(s["carga_validada"] or 0 for s in series_nao_genericas),
    )
    return dict(
        qualidade=dict(identificadas=identificadas_atr, validadas=validadas_atr,
                       pendentes=len(pacote["aulas"]) - genericas - validadas_atr, genericas=genericas,
                       desconhecidas=desconhecidas),
        cobertura_esquemas=cobertura_esquemas,
        ranking=ranking, insuficientes=[r for r in linhas if r["criticos_total"] is None], funil=funil,
        elegibilidade=dict(participantes=sum(d["participa_alvo"] for d in docentes), elegiveis=len(elegiveis),
                           com_historico=sum(bool(r["historico"]) for r in linhas),
                           validados=sum(bool(r["validados"]) for r in linhas),
                           esquema_apuravel=len(ranking), criticos=sum(r["criticos_total"] > 0 for r in ranking),
                           insuficientes=len(linhas) - len(ranking)),
    )
