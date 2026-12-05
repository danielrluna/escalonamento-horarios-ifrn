"""Indicadores da gestão histórica calculados da revisão efetivamente exibida."""
from cadastro_historico import INVALIDAS
from validar_historico import chave_nome

FORA_VINCULO = {"antes_ingresso", "depois_saida", "fora_atuacao", "afastamento"}


def resumo_acervo(pacote, docentes, validacao, qualidade):
    ids_corrigidos = {a["id_cadastro"] for a in pacote["aulas"] if a.get("correcao_id")}
    historicos = [d for d in docentes if (d["aparece"] or d["id"] in ids_corrigidos)
                  and d["classificacao_efetiva"] not in ("generico", "desconhecida")]
    confirmados = sum(d["identidade_docente"]["situacao"] == "confirmada" for d in historicos)
    ocorrencias = list(ocorrencias_de_validacao(validacao["atribuicoes"]))
    resolvidas = sum(r["revisao_temporal"] == "resolvida" for r in ocorrencias)
    return dict(
        docentes_confirmados=confirmados,
        docentes_periodo_confirmado=sum(d["semestres_confirmados"] > 0 for d in historicos),
        atuacao_sem_identidade=sum(d["semestres_confirmados"] > 0 and d["identidade_docente"]["situacao"] != "confirmada"
                                  for d in historicos),
        autoria_pendente=qualidade["autoria_pendente"],
        fora_periodo=sum(a["estado_temporal"] in FORA_VINCULO for a in pacote["aulas"]),
        aulas_corrigidas=sum(validacao["aplicacoes_por_correcao"].values()),
        inconsistencias=len(ocorrencias), resolvidas=resolvidas, pendentes=len(ocorrencias) - resolvidas,
    )


def detalhe_autoria_pendente(original, atual, docente, destino):
    """Explica uma posição já incluída na contagem de autoria pendente."""
    estado = atual["estado_temporal"]
    identidade = (docente or {}).get("identidade_docente", {})
    if estado == "correcoes_conflitantes":
        codigo, causa, acao = "regras", "Correções conflitantes", "regras"
        motivo = "Mais de uma regra se aplica à mesma aula."
    elif destino and not atual["docente"] and estado == "periodo_nao_verificado":
        codigo, causa, acao = "periodo_destino", "Atuação do destino pendente", "periodos"
        motivo = "A correção aponta para um docente cuja atuação ainda não está confirmada neste semestre."
    elif destino and not atual["docente"]:
        codigo, causa, acao = "correcao_incompleta", "Correção sem destino validado", "regras"
        motivo = "A correção não pôde ser aplicada à aula com a situação cadastrada do destino."
    elif estado == "identidade_ambigua" or identidade.get("situacao") == "conflito":
        codigo, causa, acao = "identidade_ambigua", "Identidade ambígua", "identidade"
        motivo = identidade.get("motivo") or "A origem corresponde a mais de uma identidade possível."
    elif not atual["docente"] or identidade.get("situacao") == "desconhecida":
        codigo, causa, acao = "sem_autoria", "Autoria histórica desconhecida", "transferencia"
        motivo = "A aula está preservada, mas a autoria ainda não é identificável nas fontes disponíveis."
    else:
        codigo, causa, acao = "identidade", "Identidade docente não confirmada", "identidade"
        if atual.get("correcao_id") and estado == "validada":
            motivo = "A transferência foi aplicada e a atuação está confirmada. Falta confirmar a identidade do destino."
        else:
            motivo = identidade.get("motivo") or "A aula tem um nome associado, mas sem confirmação de identidade."
    pessoa = destino or docente
    nome = pessoa["nome"] if pessoa else (atual["docente"] or original["docente"] or None)
    return {k: original[k] for k in ("semestre", "turma", "disciplina", "dia", "inicio", "fim", "captura_id",
                                    "referencia", "chave_atribuicao")} | dict(
        docente_id=pessoa["id"] if pessoa else None, docente=nome, docente_original=original["docente"] or None,
        docente_corrigido=atual["docente"] or None, codigo=codigo, causa=causa, motivo=motivo, acao=acao,
    )


def ocorrencias_de_validacao(atribuicoes):
    for r in atribuicoes:
        original, atual = r["estado_original"], r["estado_corrigido"]
        if original not in INVALIDAS and atual not in INVALIDAS:
            continue
        resolvida = original in INVALIDAS and atual == "validada" and bool(r["docente_corrigido"])
        yield {**r, "revisao_temporal": "resolvida" if resolvida else "pendente"}


def aulas_sem_autoria(pacote, docentes):
    desconhecidos = {d["id"] for d in docentes if d["classificacao_efetiva"] == "desconhecida"}
    nomes = {chave_nome(n) for d in docentes if d["id"] in desconhecidos for n in [d["nome"], *d["aliases"]]}
    for original, atual in zip(pacote["original"]["aulas"], pacote["aulas"], strict=True):
        if atual["generico"] or atual["estado_temporal"] in INVALIDAS:
            continue
        if atual["docente"] and atual["id_cadastro"] not in desconhecidos and chave_nome(atual["docente"]) not in nomes:
            continue
        yield {k: original[k] for k in ("semestre", "turma", "disciplina", "dia", "inicio", "fim", "chave_atribuicao")} | {
            "docente_original": original["docente"], "docente_corrigido": None,
            "estado_original": original["estado_temporal"], "estado_corrigido": atual["estado_temporal"],
            "revisao_temporal": "sem_autoria",
        }


def indicadores_gestao(pacote, atribuicoes):
    originais = [a for a in pacote["original"]["aulas"] if not a["generico"]]
    corrigidas = [a for a in pacote["aulas"] if not a["generico"]]
    estados = [a["estado_temporal"] for a in originais]
    invalidas = sum(e in FORA_VINCULO for e in estados)
    avaliada = invalidas + estados.count("validada")
    resolvidas = sum(r["estado_original"] in FORA_VINCULO and r["estado_corrigido"] == "validada"
                    and bool(r["docente_corrigido"]) for r in atribuicoes)
    temporal = list(pacote["indicadores_temporais"].values())
    return [
        dict(
            nome="Cobertura da importação",
            numerador=sum(c["grades_validadas"] > 0 for c in pacote["controle"].values()),
            denominador=len(pacote["semestres"]),
            formula="Semestres com pelo menos uma grade de turma validada / semestres da janela",
            descricao="Mede o alcance da coleta. Um semestre presente pode ter turmas faltantes.",
        ),
        dict(
            nome="Cobertura da validação temporal",
            numerador=sum(a["estado_temporal"] == "validada" for a in corrigidas),
            denominador=len(corrigidas),
            formula="Atribuições corrigidas ou originais com atuação confirmada / atribuições não genéricas",
            descricao="Inclui correções com destino temporalmente válido. Pendências e autoria desconhecida "
                      "ficam no denominador. Registros genéricos ficam fora.",
        ),
        dict(
            nome="Cobertura da identificação docente",
            numerador=sum(bool(a["docente"] and (a["id_cadastro"] or a["id_docente"])
                               and a.get("identidade") != "ambigua") for a in corrigidas),
            denominador=len(corrigidas),
            formula="Atribuições da visão corrigida com docente identificado / atribuições não genéricas",
            descricao="Exige um ID de cadastro ou SADHI associado ao nome. Rótulos sem ID e autoria desconhecida "
                      "não contam como identificação, mesmo que a aula esteja alocada.",
        ),
        dict(
            nome="Taxa de inconsistências temporais",
            numerador=invalidas,
            denominador=avaliada,
            formula="Atribuições originais comprovadamente fora do vínculo / atribuições originais classificadas quanto ao vínculo",
            descricao="Considera a origem, inclusive casos depois corrigidos. Exclui genéricos e pendências da base avaliada.",
        ),
        dict(
            nome="Taxa de resolução das inconsistências",
            numerador=resolvidas,
            denominador=invalidas,
            formula="Atribuições originais fora do vínculo com destino validado / atribuições originais fora do vínculo",
            descricao="Somente autoria corrigida e temporalmente validada conta como resolução. "
                      "Autoria desconhecida e regras conflitantes permanecem pendentes.",
        ),
        dict(
            nome="Cobertura dos esquemas semanais",
            numerador=sum(d["carga_apurada"] for d in temporal),
            denominador=sum(s["carga_validada"] or 0 for d in temporal for s in d["serie"]),
            formula="h/a temporalmente validadas com esquema apurável / h/a temporalmente validadas de ocupação docente",
            descricao="Conta horários distintos do docente; exclui genéricos. Esquemas indefinidos ou não apuráveis "
                      "ficam fora do numerador.",
        ),
    ]
