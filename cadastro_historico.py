"""Valida o cadastro local e sobrepõe correções às atribuições, sem escrever na fonte."""
import json
from collections import Counter, defaultdict
from pathlib import Path

from avaliar_grade import percentual
from historico_docentes import indice_semestre, limites_faixa, normalizar_dia
from prioridades_docentes import validar_prioridades
from validar_historico import POSICOES_CRITICAS, ROTULOS_ESQUEMAS, chave_nome

PADRAO = Path("dados/cadastro_docentes.json")
ESTADOS_MATRIZ = {"atuacao", "fora", "afastamento", "pendente", "conflito"}
ESQUEMAS_REVISAO = frozenset(ROTULOS_ESQUEMAS)
INVALIDAS = {"fora_atuacao", "afastamento", "periodo_conflitante", "antes_ingresso", "depois_saida", "identidade_ambigua", "correcoes_conflitantes"}
CLASSIFICACOES = {"real", "historico", "generico", "provisorio", "desconhecida"}
CAMPOS_TOTAIS = tuple(POSICOES_CRITICAS)


def obrigatorio(registro, campo):
    valor = registro.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f"Preencha {campo} no cadastro histórico.")
    return valor.strip()


def limites(inicio, fim):
    a = indice_semestre(inicio) if inicio else None
    b = indice_semestre(fim) if fim else None
    if a is not None and b is not None and a > b:
        raise ValueError("O semestre inicial excede o final.")
    return a, b


def dentro(semestre, inicio, fim):
    atual = indice_semestre(semestre)
    a, b = limites(inicio, fim)
    return (a is None or a <= atual) and (b is None or atual <= b)


def ler_cadastro(caminho):
    if caminho is None or (caminho == PADRAO and not caminho.exists()):
        return {"docentes": [], "correcoes": []}
    return validar_cadastro(json.loads(caminho.read_text(encoding="utf-8")))


def validar_cadastro(dados):
    if not isinstance(dados, dict) or any(not isinstance(dados.get(k), list) for k in ("docentes", "correcoes")):
        raise ValueError("O cadastro deve conter listas de docentes e correções.")
    docentes = {}
    for d in dados["docentes"]:
        identificador = obrigatorio(d, "id")
        obrigatorio(d, "nome")
        if identificador in docentes:
            raise ValueError(f"ID interno repetido: {identificador}.")
        docentes[identificador] = d
        if d.get("classificacao") is not None and d["classificacao"] not in CLASSIFICACOES:
            raise ValueError("Classificação de docente inválida.")
        ajustes = d.get("elegibilidade_por_semestre", {})
        if not isinstance(ajustes, dict) or any(v is not None and type(v) is not bool for v in ajustes.values()):
            raise ValueError("Ajuste de elegibilidade inválido.")
        for semestre in ajustes:
            indice_semestre(semestre)
        for campo, validos in (("validacao_por_semestre", ESTADOS_MATRIZ),
                               ("esquemas_por_semestre", ESQUEMAS_REVISAO)):
            mapa = d.get(campo, {})
            if not isinstance(mapa, dict):
                raise ValueError("Validação por semestre inválida.")
            for semestre, registro in mapa.items():
                indice_semestre(semestre)
                if obrigatorio(registro, "valor") not in validos:
                    raise ValueError("Classificação por semestre inválida.")
                obrigatorio(registro, "evidencia")
                if campo == "validacao_por_semestre" and registro["valor"] == "atuacao" and not dentro(
                    semestre, d.get("ingresso"), d.get("saida")
                ):
                    raise ValueError(f"Atuação de {d['nome']} em {semestre} fora dos limites de ingresso e saída.")
        limites(d.get("ingresso"), d.get("saida"))
        aliases = d.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(a, str) or not a.strip() for a in aliases):
            raise ValueError("Aliases devem ser uma lista de nomes em texto.")
        periodos = d.get("periodos", [])
        if not isinstance(periodos, list):
            raise ValueError("Períodos de atuação devem ser uma lista.")
        for p in periodos:
            obrigatorio(p, "evidencia")
            inicio = obrigatorio(p, "inicio")
            limites(inicio, p.get("fim"))
            if not dentro(inicio, d.get("ingresso"), d.get("saida")) or (
                d.get("saida") and (not p.get("fim") or not dentro(p["fim"], d.get("ingresso"), d["saida"]))
            ):
                raise ValueError(f"Período fora dos limites de ingresso e saída de {d['nome']}.")
    for d in docentes.values():
        for relacionado in [d.get("substitui"), *(p.get("substitui") for p in d.get("periodos", []))]:
            if relacionado and (relacionado not in docentes or relacionado == d["id"]):
                raise ValueError("A substituição precisa apontar para outro docente cadastrado.")
    ids = set()
    for c in dados["correcoes"]:
        identificador = obrigatorio(c, "id")
        if identificador in ids:
            raise ValueError(f"Correção repetida: {identificador}.")
        ids.add(identificador)
        obrigatorio(c, "justificativa")
        obrigatorio(c, "evidencia")
        if not any(c.get(k) for k in ("nome_original", "id_sadhi_original", "atribuicoes")):
            raise ValueError("A correção precisa identificar o docente originalmente exibido.")
        limites(obrigatorio(c, "semestre_inicio"), obrigatorio(c, "semestre_fim"))
        if c.get("dia"):
            c["dia"] = normalizar_dia(c["dia"])
        if c.get("inicio") or c.get("fim"):
            c["inicio"], c["fim"] = limites_faixa(obrigatorio(c, "inicio") + " - " + obrigatorio(c, "fim"))
        anteriores = c.get("sobrepoe_regras", [])
        if not isinstance(anteriores, list) or any(r not in ids or r == identificador for r in anteriores):
            raise ValueError("Uma transferência só pode prevalecer sobre regras anteriores.")
        for campo in ("turmas", "disciplinas"):
            lista = c.get(campo, [])
            if not isinstance(lista, list) or any(not isinstance(v, str) or not v.strip() for v in lista):
                raise ValueError("Selecione rótulos completos de turmas e disciplinas.")
        if not isinstance(c.get("atribuicoes", []), list) or any(
            not isinstance(a, dict) or not a.get("chave") for a in c.get("atribuicoes", [])
        ):
            raise ValueError("A seleção de atribuições da transferência é inválida.")
        if "docente_corrigido" not in c or (
            c["docente_corrigido"] is not None and c["docente_corrigido"] not in docentes
        ):
            raise ValueError("Escolha um docente cadastrado ou registre autoria desconhecida.")
    validar_prioridades(dados)
    return dados


def periodo_confirmado(docente, semestre):
    registro = docente.get("validacao_por_semestre", {}).get(semestre)
    if registro:
        return registro["valor"] == "atuacao"
    return any(dentro(semestre, p["inicio"], p.get("fim")) for p in docente.get("periodos", []))


def situacao(docente, semestre):
    if not docente:
        return "sem_cadastro"
    atual = indice_semestre(semestre)
    inicio, fim = limites(docente.get("ingresso"), docente.get("saida"))
    if inicio is not None and atual < inicio:
        return "antes_ingresso"
    if fim is not None and atual > fim:
        return "depois_saida"
    registro = docente.get("validacao_por_semestre", {}).get(semestre, {})
    estado = {"fora": "fora_atuacao", "afastamento": "afastamento", "conflito": "periodo_conflitante"}
    if registro.get("valor") in estado:
        return estado[registro["valor"]]
    return "validada" if periodo_confirmado(docente, semestre) else "periodo_nao_verificado"


def chave_atribuicao(aula):
    return json.dumps([aula["captura_id"], aula["referencia"], aula["semestre"], aula["turma"],
                       aula["dia"], aula["inicio"], aula["fim"]], ensure_ascii=False, separators=(",", ":"))


def corresponde(c, aula, estado_temporal=None):
    if c.get("somente_inconsistentes") and estado_temporal is not None and estado_temporal not in (
        "antes_ingresso", "depois_saida"
    ):
        return False
    if c.get("atribuicoes") and not any(
        r["chave"] == (aula.get("chave_atribuicao") or chave_atribuicao(aula)) for r in c["atribuicoes"]
    ):
        return False
    for campo, lista in (("turma", "turmas"), ("disciplina", "disciplinas")):
        if c.get(lista) and chave_nome(aula.get(campo) or "") not in map(chave_nome, c[lista]):
            return False
    if not dentro(aula["semestre"], c["semestre_inicio"], c["semestre_fim"]):
        return False
    for chave, campo in (("nome_original", "docente"), ("turma", "turma"), ("disciplina", "disciplina")):
        if c.get(chave) and chave_nome(c[chave]) != chave_nome(aula.get(campo) or ""):
            return False
    if c.get("id_sadhi_original") and c["id_sadhi_original"] != aula["id_docente"]:
        return False
    if c.get("dia") and c["dia"] != aula["dia"]:
        return False
    return not c.get("inicio") or (c["inicio"] <= aula["inicio"] and aula["fim"] <= c["fim"])


def aplicar_cadastro(aulas, cadastro):
    perfil = {d["id"]: d for d in cadastro["docentes"]}
    por_nome, por_sadhi = defaultdict(set), defaultdict(set)
    for d in perfil.values():
        for nome in [d["nome"], *d.get("aliases", [])]:
            por_nome[chave_nome(nome)].add(d["id"])
        if d.get("id_sadhi"):
            por_sadhi[d["id_sadhi"]].add(d["id"])
    originais, corrigidas, auditoria = [], [], []
    aplicacoes = Counter()
    for aula in aulas:
        nomes = por_nome[chave_nome(aula["docente"] or "")]
        ids = por_sadhi[aula["id_docente"]]
        # Uma evidência de ID e um alias divergentes exigem revisão.
        candidatos = nomes | ids
        id_interno = next(iter(candidatos)) if len(candidatos) == 1 else None
        divergencia = id_interno and aula["id_docente"] and perfil[id_interno].get("id_sadhi") not in (
            None, "", aula["id_docente"]
        )
        if divergencia:
            id_interno = None
        status = ("generico_excluido" if aula["generico"] else "autoria_desconhecida" if not aula["docente"]
                  else "identidade_ambigua" if len(candidatos) > 1 or divergencia
                  else situacao(perfil.get(id_interno), aula["semestre"]))
        base = dict(aula, docente_original=aula["docente"], id_docente_original=aula["id_docente"],
                    id_cadastro=id_interno, estado_temporal_original=status, estado_temporal=status,
                    chave_atribuicao=chave_atribuicao(aula))
        final = dict(base)
        regras = [c for c in cadastro["correcoes"] if corresponde(c, base, status)] if not aula["generico"] else []
        superadas = {id_regra for c in regras for id_regra in c.get("sobrepoe_regras", [])}
        regras = [c for c in regras if c["id"] not in superadas]
        if len(regras) > 1:
            final.update(docente="", id_docente=None, id_cadastro=None, estado_temporal="correcoes_conflitantes")
        elif regras:
            c = regras[0]
            d = perfil.get(c["docente_corrigido"])
            aplicacoes[c["id"]] += 1
            final.update(docente=d["nome"] if d else "", id_docente=d.get("id_sadhi") if d else None,
                         id_cadastro=d["id"] if d else None,
                         estado_temporal=situacao(d, aula["semestre"]) if d else "autoria_desconhecida",
                         correcao_id=c["id"])
        # Uma atribuição que continua inconsistente não ganha autoria por aparecer no SADHI.
        if final["estado_temporal"] in INVALIDAS or (
            regras and final["estado_temporal"] != "validada"
        ):
            final.update(docente="", id_docente=None, id_cadastro=None)
        if regras or status in INVALIDAS:
            auditoria.append(dict(
                semestre=aula["semestre"], turma=aula["turma"], disciplina=aula["disciplina"],
                dia=aula["dia"], inicio=aula["inicio"], fim=aula["fim"], captura_id=aula["captura_id"],
                referencia=aula["referencia"], chave_atribuicao=base["chave_atribuicao"],
                docente_original=aula["docente"],
                id_cadastro_original=id_interno, estado_original=status, docente_corrigido=final["docente"] or None,
                estado_corrigido=final["estado_temporal"],
                correcoes=[{k: c[k] for k in ("id", "docente_corrigido", "justificativa", "evidencia")} for c in regras],
            ))
        originais.append(base)
        corrigidas.append(final)
    return originais, corrigidas, auditoria, dict(aplicacoes)


def ocorrencias_de_validacao(atribuicoes):
    for r in atribuicoes:
        original, atual = r["estado_original"], r["estado_corrigido"]
        if original not in INVALIDAS and atual not in INVALIDAS:
            continue
        resolvida = original in INVALIDAS and atual == "validada" and bool(r["docente_corrigido"])
        yield {**r, "revisao_temporal": "resolvida" if resolvida else "pendente"}


def indicadores_cadastro(cadastro, periodos, grades, auditoria):
    saida = {}
    validadas = {(g["id_cadastro"], g["semestre"]): g for g in grades}
    ocorrencias = Counter((r["id_cadastro_original"], r["semestre"], r["revisao_temporal"])
                         for r in ocorrencias_de_validacao(auditoria))
    for d in cadastro["docentes"]:
        chave = d["id"]
        serie = []
        for s in periodos:
            grade = validadas.get((chave, s))
            serie.append(dict(
                semestre=s, atuacao=periodo_confirmado(d, s), situacao_cadastral=situacao(d, s),
                carga_validada=grade["horas_aula"] if grade else None,
                esquema=grade["esquema"] if grade else None, criticos=grade["criticos"] if grade else None,
                status_esquema=grade["status_esquema"] if grade else None,
                esquemas_candidatos=grade.get("esquemas_candidatos", []) if grade else [],
                inconsistencias_pendentes=ocorrencias[chave, s, "pendente"],
                inconsistencias_resolvidas=ocorrencias[chave, s, "resolvida"],
            ))
        ativos = [r for r in serie if r["atuacao"]]
        observados = [r for r in ativos if r["carga_validada"] is not None]
        apurados = [r for r in observados if r["criticos"] is not None]
        total = sum(sum(r["criticos"].values()) for r in apurados) if apurados else None
        carga_apurada = sum(r["carga_validada"] for r in apurados)
        saida[chave] = dict(
            serie=serie, semestres_atuacao=len(ativos), semestres_historico_validado=len(observados),
            semestres_criticos_apuraveis=len(apurados), criticos_total=total,
            media_criticos=total / len(apurados) if apurados else None,
            pct_carga_em_criticos=percentual(total, carga_apurada) if total is not None else None,
            cobertura_pct=percentual(len(observados), len(ativos)), carga_apurada=carga_apurada,
            inconsistencias_pendentes=sum(r["inconsistencias_pendentes"] for r in serie),
            inconsistencias_resolvidas=sum(r["inconsistencias_resolvidas"] for r in serie),
        )
    return saida
