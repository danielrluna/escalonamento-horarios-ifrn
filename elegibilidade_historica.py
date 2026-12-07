"""Separa participação no alvo, evidência de identidade e apuração histórica."""
import hashlib
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from avaliar_grade import percentual
from cadastro_historico import CAMPOS_TOTAIS, INVALIDAS
from historico_docentes import indice_semestre
from indicadores_gestao import FORA_VINCULO, detalhe_autoria_pendente
from normalizar_disciplinas import ofertas
from validar_historico import ESQUEMAS, GENERICO, chave_nome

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
        """SELECT DISTINCT c.docente, i.candidato, i.docente_id_validado
           FROM capturas_vigentes c JOIN identidades_historicas i ON i.id_origem=c.docente_id
           WHERE c.tipo='grade_final' AND c.estado <> 'falha'
                 AND (i.candidato IS NOT NULL OR i.docente_id_validado IS NOT NULL)"""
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


def preparar_catalogo(docentes, ofertas_alvo, alvo, ids_legados, nomes_professores=()):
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
                                 semestres_validados=0, inconsistencias_pendentes=0, inconsistencias_resolvidas=0,
                                 situacao_validacao="pendente")
            nomes[chave_nome(nome)].add(chave)
        else:
            chave = next(iter(ids))
        linha = linhas[chave]
        linha["carga_alvo"] = linha.get("carga_alvo", 0) + carga
        linha["nascido_de_oferta"] = True
        linha.setdefault("origem_identidade", {}).setdefault("ofertas", []).append(nome)

    legados, verificados, nomes_por_id = defaultdict(set), defaultdict(set), defaultdict(set)
    for nome, candidato, validado in ids_legados:
        n = chave_nome(nome)
        for identificador in (candidato, validado):
            if identificador and re.fullmatch(r"sadhi:[0-9]+", identificador):
                legados[n].add(identificador)
                nomes_por_id[identificador].add(n)
        if validado in legados[n]:
            verificados[n].add(validado)
    ids_por_cadastro = defaultdict(set)
    for d in linhas.values():
        origem = d.get("origem_identidade", {})
        for identificador in {*origem.get("ids", []), d.get("id_sadhi")} - {None, ""}:
            ids_por_cadastro[identificador].add(d["id"])
    professores = {chave_nome(n) for n in nomes_professores}
    candidatos = []
    for d in linhas.values():
        classificacao = classe(d)
        origem = d.get("origem_identidade", {})
        nomes_origem = {chave_nome(n) for n in [d["nome"], *d.get("aliases", []), *origem.get("nomes", [])]}
        observados = set().union(*(legados[n] for n in nomes_origem))
        brutos = set(origem.get("ids", []))
        persistido = d.get("id_sadhi")
        comprovados = brutos | set().union(*(verificados[n] for n in nomes_origem))
        ids = observados | comprovados | ({persistido} if persistido else set())
        ids_estaveis = {i for i in comprovados if re.fullmatch(r"sadhi:[0-9]+", i)}
        confirmacao = d.get("confirmacao_identidade")
        fontes = []
        motivo = ""
        if classificacao in ("generico", "desconhecida"):
            situacao = classificacao
            motivo = ("Rótulo coletivo exibido no SADHI." if situacao == "generico"
                      else "O rótulo de origem não identifica um docente.")
        elif any(nomes[n] - {d["id"]} for n in nomes_origem):
            situacao, motivo = "conflito", "O mesmo nome ou alias aparece em mais de um cadastro."
        elif len(ids) > 1 or any(ids_por_cadastro[i] - {d["id"]} or nomes_por_id[i] - nomes_origem for i in ids):
            situacao, motivo = "conflito", "As fontes associam IDs diferentes ao nome ou o mesmo ID a nomes distintos."
        elif confirmacao or persistido:
            situacao = "confirmada"
            fontes = list((confirmacao or {}).get("fontes", []))
            if persistido:
                fontes.append("ID SADHI no cadastro")
        elif ids_estaveis:
            situacao = "confirmada"
            if brutos:
                fontes.append("ID SADHI documentado na extração histórica")
            else:
                fontes.append("ID SADHI validado no acervo docente")
            if not d.get("classificacao"):
                classificacao = "real"
        else:
            nomes_grade = {chave_nome(n) for n in origem.get("nomes", [])}
            chave = chave_nome(d["nome"])
            if chave in nomes_grade and chave in professores:
                fontes += ["Célula da grade por turma", "Tabela complementar de professores"]
            if chave in nomes_grade and chave in legados and legados[chave]:
                fontes += ["Nome exato na grade por turma e no acervo por docente"]
            if origem.get("ofertas") and (nomes_grade or d["cadastrado"]):
                fontes += [f"Nome exato nas ofertas de {alvo}"]
            if fontes:
                situacao, motivo = "candidata", "Nome exato e único nas fontes indicadas. Falta registrar a confirmação."
                candidato = dict(id=d["id"], nome=d["nome"], id_sadhi=next(iter(ids), None), fontes=fontes)
                d["candidato_identidade"] = candidato
                candidatos.append(candidato)
            else:
                situacao = "sem_correspondencia"
                if nomes_grade:
                    fontes.append("Nome na grade por turma")
                if d["cadastrado"]:
                    fontes.append("Cadastro local")
                motivo = ("O nome da grade não tem outra correspondência inequívoca nas fontes."
                          if nomes_grade else "O cadastro não tem correspondência comprovável nas fontes do SADHI disponíveis.")
        if situacao == "conflito":
            d["conflito_identidade"] = motivo
        d["identidade_docente"] = dict(situacao=situacao, motivo=motivo, fontes=fontes,
                                       ids=sorted(ids), manual=d["id"].startswith("manual-"))
        d["classificacao_efetiva"] = classificacao
        d["carga_alvo"] = d.get("carga_alvo", 0)
        ajuste = d.get("elegibilidade_por_semestre", {}).get(alvo, d.get("elegivel_escalonamento"))
        d["ajuste_alvo"] = ajuste
        d["participa_alvo"] = d["carga_alvo"] > 0
        d["elegivel_alvo"] = classificacao == "real" and d["participa_alvo"] and ajuste is not False
        d["categoria_alvo"] = ("real_com_participacao" if d["participa_alvo"]
                               else "real_sem_participacao") if classificacao == "real" else classificacao
    return sorted(linhas.values(), key=lambda d: chave_nome(d["nome"])), candidatos, ambiguas


def registros_genericos(pacote, docentes):
    conhecidos = {chave_nome(d["nome"]): d for d in docentes if d["classificacao_efetiva"] == "generico"}
    registros = {}
    for a in pacote["original"]["aulas"]:
        chave = chave_nome(a["docente"] or "")
        if not chave or not a["generico"]:
            continue
        r = registros.setdefault(chave, dict(nome=a["docente"], cadastrado=False, participa_alvo=False,
                                           aparece=set(), origem_identidade=dict(nomes=[a["docente"]], aulas=0),
                                           identidade_docente=dict(situacao="generico", manual=False,
                                                                   motivo="Rótulo coletivo exibido no SADHI.",
                                                                   fontes=["Grade por turma"], ids=[])))
        r["aparece"].add(a["semestre"])
        r["origem_identidade"]["aulas"] += 1
    for chave in sorted(registros.keys() | conhecidos.keys()):
        r, d = registros.get(chave), conhecidos.get(chave, {})
        if r:
            yield {**r, **d, "aparece": sorted(r["aparece"]), "origem_identidade": r["origem_identidade"]}
        else:
            yield d


def detalhe_semestres(serie, semestres, cargas, conferidos, apurados, sem_aulas, origem, grades):
    por_semestre = {s["semestre"]: s for s in serie}
    detalhes = []
    for semestre in semestres:
        s = por_semestre.get(semestre, {})
        carga = cargas.get(semestre)
        medido = apurados.get(semestre)
        grade = grades.get(semestre, {})
        captura_sem_aulas = None
        if medido:
            situacao, motivo = "apurado", "Identidade e atuação confirmadas e esquema apurável."
        elif carga is not None:
            situacao = "aulas_sem_apuracao"
            if not s.get("atuacao"):
                motivo = "A atuação no semestre ainda não está confirmada."
            elif semestre not in conferidos:
                motivo = "As atribuições conhecidas ainda não estão integralmente conferidas."
            elif s.get("status_esquema") == "conflitante":
                motivo = "O esquema registrado é incompatível com os dias observados."
            elif s.get("status_esquema") == "candidato":
                motivo = "O esquema semanal ainda é candidato."
            elif s.get("esquema") not in ESQUEMAS:
                motivo = "O esquema semanal não tem regra de apuração aplicável."
            else:
                motivo = "As faixas não estão verificadas ou apresentam sobreposições."
        elif semestre in origem:
            situacao, motivo = "dados_insuficientes", "Há atribuições de origem sem autoria confirmada na visão corrigida."
        elif semestre in sem_aulas:
            captura_sem_aulas = sem_aulas[semestre]
            situacao, motivo, carga = "sem_aulas", "Relatório docente identificado registra ausência de aulas.", 0
        elif s.get("situacao_cadastral") in FORA_VINCULO:
            situacao, motivo = "fora_atuacao", "O cadastro registra ausência de atuação no semestre."
        else:
            situacao = "dados_insuficientes"
            motivo = ("Atuação confirmada, mas a presença ou ausência de aulas não pôde ser verificada."
                      if s.get("atuacao") else "Sem confirmação de atuação ou de aulas neste semestre.")
        criticos = medido["criticos"] if medido else None
        detalhes.append(dict(
            semestre=semestre, atuacao=bool(s.get("atuacao")), situacao=situacao, motivo=motivo,
            esquema=s.get("esquema") or grade.get("esquema"),
            status_esquema=s.get("status_esquema") or grade.get("status_esquema"),
            candidatos=s.get("esquemas_candidatos") or grade.get("esquemas_candidatos", []),
            carga_conhecida=carga, carga_apurada=medido["carga_validada"] if medido else None,
            criticos=criticos, criticos_total=sum(criticos.values()) if criticos is not None else None,
            captura_sem_aulas=captura_sem_aulas,
        ))
    return detalhes


def diagnosticar(pacote, docentes, alvo, *, incluir_linhas=False):
    por_id = {d["id"]: d for d in docentes}
    por_nome = defaultdict(list)
    for d in docentes:
        for nome in {chave_nome(n) for n in [d["nome"], *d.get("aliases", [])]}:
            por_nome[nome].append(d)
    por_sadhi = defaultdict(list)
    for d in docentes:
        if d.get("id_sadhi"):
            por_sadhi[d["id_sadhi"]].append(d)
    historico, antes_identificacao, identificadas = defaultdict(set), defaultdict(set), defaultdict(set)
    temporais_por_semestre = defaultdict(set)
    conhecidas_por_docente = defaultdict(lambda: defaultdict(set))
    periodos_pendentes, identidades_pendentes = defaultdict(set), defaultdict(set)
    genericas = desconhecidas = identificadas_atr = validadas_atr = 0
    limite = indice_semestre(alvo) if alvo else None
    semestres = [s for s in pacote["semestres"] if limite is not None and indice_semestre(s) < limite]
    sem_aulas_por_id = defaultdict(dict)
    for registro in pacote.get("sem_aulas_verificados", []):
        sem_aulas_por_id[registro["id_docente"]][registro["semestre"]] = registro["captura_id"]
    pendencias_autoria = []
    temporais_pendentes = 0
    destinos_correcao = {r["id"]: r["docente_corrigido"] for r in pacote["cadastro"]["correcoes"]}
    for original, a in zip(pacote["original"]["aulas"], pacote["aulas"], strict=True):
        nome = chave_nome(a["docente"] or "")
        possiveis = por_sadhi[a["id_docente"]] if a["id_docente"] else []
        d = por_id.get(a["id_cadastro"]) or (possiveis[0] if len(possiveis) == 1 else None)
        if not d and len(por_nome[nome]) == 1:
            d = por_nome[nome][0]
        if a["generico"] or d and d["classificacao_efetiva"] == "generico":
            genericas += 1
            continue
        desconhecidas += not a["docente"] or bool(d and d["classificacao_efetiva"] == "desconhecida")
        identidade = bool(a["docente"] and a["identidade"] != "ambigua" and (
            d["identidade_docente"]["situacao"] == "confirmada" if d else a["id_docente"]
        ))
        identificadas_atr += identidade
        validadas_atr += a["estado_temporal"] == "validada"
        if not identidade and a["estado_temporal"] not in FORA_VINCULO:
            destino = por_id.get(destinos_correcao.get(a.get("correcao_id")))
            pendencias_autoria.append(detalhe_autoria_pendente(original, a, d, destino))
        temporais_pendentes += a["estado_temporal"] not in INVALIDAS | {"validada"}
        if alvo is None or indice_semestre(a["semestre"]) >= limite:
            continue
        if not d and not a.get("correcao_id"):
            # Uma atribuição afastada da visão corrigida ainda é evidência de uma pendência.
            origem = por_nome[chave_nome(original["docente"] or "")]
            possivel = por_id.get(original["id_cadastro"]) or (origem[0] if len(origem) == 1 else None)
            if possivel and possivel["classificacao_efetiva"] not in ("generico", "desconhecida"):
                historico[possivel["id"]].add(a["semestre"])
                if a["estado_temporal"] == "identidade_ambigua":
                    identidades_pendentes[possivel["id"]].add(a["semestre"])
                else:
                    periodos_pendentes[possivel["id"]].add(a["semestre"])
        if not a["docente"] or (
            d and d["classificacao_efetiva"] == "desconhecida"
        ):
            continue
        if d:
            historico[d["id"]].add(a["semestre"])
            if not identidade:
                identidades_pendentes[d["id"]].add(a["semestre"])
            if a["estado_temporal"] in ("sem_cadastro", "periodo_nao_verificado"):
                periodos_pendentes[d["id"]].add(a["semestre"])
        ocupacao = (a["semestre"], a["dia"], a["inicio"], a["fim"])
        antes_identificacao[d["id"] if d else "rotulo:" + nome].add(ocupacao)
        if d:
            conhecidas_por_docente[d["id"]][a["semestre"]].add(ocupacao)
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
    grades_docentes = defaultdict(dict)
    for g in pacote["grades"]:
        possiveis = por_nome[chave_nome(g["docente"])]
        perfil = por_id.get(g["id_cadastro"]) or (possiveis[0] if len(possiveis) == 1 else None)
        if perfil and not g["generico"]:
            grades_docentes[perfil["id"]][g["semestre"]] = g

    aptas, apuradas = {}, {}
    linhas = []
    for d in docentes:
        chave = d["id"]
        serie = [s for s in indicadores.get(chave, {}).get("serie", []) if s["semestre"] in semestres]
        cargas = {s: len(faixas) for s, faixas in conhecidas_por_docente[chave].items()}
        ativos = sum(s["atuacao"] for s in serie)
        vistos = [s for s in serie if s["carga_validada"] is not None]
        conferidos = [s for s in vistos if
                       s["carga_validada"] == len(temporais_por_semestre[chave, s["semestre"]]) == cargas.get(s["semestre"])]
        esquemas = [s for s in conferidos if s["esquema"] in ESQUEMAS
                    and s["status_esquema"] != "conflitante"]
        medidos = [s for s in esquemas if s["criticos"] is not None]
        if chave in ids_elegiveis and chave in temporais and esquemas:
            aptas[chave] = sum(s["carga_validada"] for s in esquemas)
        if chave in aptas and medidos:
            apuradas[chave] = sum(s["carga_validada"] for s in medidos)
        if chave not in ids_elegiveis:
            continue
        categorias = {k: sum(s["criticos"][k] for s in medidos) for k in CAMPOS_TOTAIS} if chave in apuradas else {}
        total = sum(categorias.values()) if categorias else None
        medidos_por_semestre = {s["semestre"]: s for s in medidos}
        ids_confirmados = d["identidade_docente"]["ids"] if d["identidade_docente"]["situacao"] == "confirmada" else []
        sem_aulas = sem_aulas_por_id[ids_confirmados[0]] if len(ids_confirmados) == 1 else {}
        detalhes = detalhe_semestres(
            serie, semestres, cargas, {s["semestre"] for s in conferidos}, medidos_por_semestre,
            sem_aulas, historico[chave] - cargas.keys(), grades_docentes[chave]
        )
        semestres_sem_aulas = sum(s["situacao"] == "sem_aulas" for s in detalhes)
        carga_historica = sum(cargas.values()) if cargas or semestres_sem_aulas else None
        carga_apurada = apuradas.get(chave, 0)
        pendencias = []
        if not historico[chave]:
            situacao = "Docente sem histórico anterior"
        else:
            if chave not in identificadas or identidades_pendentes[chave] or len(conferidos) < len(vistos):
                pendencias.append("identidade")
            if periodos_pendentes[chave]:
                pendencias.append("periodos")
            if len(esquemas) < len(conferidos):
                pendencias.append("esquemas")
            if len(medidos) < len(esquemas):
                pendencias.append("diagnostico")
            if total is None and not pendencias:
                pendencias.append("periodos")
            if total is not None:
                situacao = ("Histórico parcialmente apurável" if pendencias or historico[chave] - medidos_por_semestre.keys()
                            else "Histórico apurado sem horários críticos" if total == 0
                            else "Histórico apurado")
            else:
                situacao = {
                    "identidade": "Identidade histórica pendente",
                    "periodos": "Período de atuação pendente",
                    "esquemas": "Esquema semanal não identificado",
                    "diagnostico": "Horários críticos sem apuração",
                }[pendencias[0]]
        linhas.append(dict(
            id=chave, nome=d["nome"], ativos=ativos, com_aulas=len(cargas), apurados=len(medidos),
            sem_aulas=semestres_sem_aulas,
            dados_insuficientes=sum(s["situacao"] == "dados_insuficientes" for s in detalhes),
            ativos_aulas_nao_verificadas=sum(s["atuacao"] and s["situacao"] == "dados_insuficientes" for s in detalhes),
            ch_historica=carga_historica, ch_apurada=carga_apurada, detalhes_semestres=detalhes,
            historico=len(historico[chave]), validados=len(vistos), esquemas=len(esquemas),
            status_esquemas=dict(Counter(s["status_esquema"] for s in vistos)),
            **{k: categorias.get(k) for k in CAMPOS_TOTAIS},
            criticos_total=total, origem_preferencia_critica="desconhecida" if total else None,
            media_criticos=total / len(medidos) if total is not None else None,
            pct_carga_em_criticos=percentual(total, carga_apurada) if total is not None else None,
            cobertura_semestres_pct=percentual(len(medidos), len(cargas)),
            cobertura_carga_pct=percentual(carga_apurada, carga_historica),
            pendencia=situacao, acoes=pendencias,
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
        **({"linhas_historicas": {r["id"]: r for r in linhas}} if incluir_linhas else {}),
        qualidade=dict(identificadas=identificadas_atr, validadas=validadas_atr,
                       pendentes=temporais_pendentes, genericas=genericas,
                       desconhecidas=desconhecidas, autoria_pendente=len(pendencias_autoria)),
        cobertura_esquemas=cobertura_esquemas, pendencias_autoria=pendencias_autoria,
        ranking=ranking, insuficientes=[r for r in linhas if r["pendencia"] != "Histórico apurado"], funil=funil,
        elegibilidade=dict(participantes=sum(d["participa_alvo"] for d in docentes), elegiveis=len(elegiveis),
                           participantes_reais=sum(d["participa_alvo"] and d["classificacao_efetiva"] == "real"
                                                   for d in docentes),
                           com_historico=sum(bool(r["historico"]) for r in linhas),
                           conciliados=len(ids_elegiveis & identificadas.keys()),
                           validados=sum(bool(r["validados"]) for r in linhas),
                           esquema_apuravel=len(ranking), criticos=sum(r["criticos_total"] > 0 for r in ranking),
                           insuficientes=len(linhas) - len(ranking)),
    )
