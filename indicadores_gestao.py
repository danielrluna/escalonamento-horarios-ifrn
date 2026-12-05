"""Indicadores da gestão histórica calculados da revisão efetivamente exibida."""
from cadastro_historico import INVALIDAS

FORA_VINCULO = {"antes_ingresso", "depois_saida", "fora_atuacao", "afastamento"}


def ocorrencias_de_validacao(atribuicoes):
    for r in atribuicoes:
        original, atual = r["estado_original"], r["estado_corrigido"]
        if original not in INVALIDAS and atual == "validada":
            continue
        resolvida = original in INVALIDAS and atual == "validada" and bool(r["docente_corrigido"])
        yield {**r, "revisao_temporal": "resolvida" if resolvida else "pendente"}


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
