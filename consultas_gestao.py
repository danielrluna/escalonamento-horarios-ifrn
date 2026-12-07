"""Projeções dos dados enviados às consultas do visualizador."""

from cadastro_historico import situacao


def campos(registro, nomes):
    return {nome: registro[nome] for nome in nomes.split() if nome in registro}


def controle_consulta(controle):
    return {s: campos(c, "paginas_brutas capturadas grades_validadas aulas_validadas "
                         "pendencias_validacao validacao_temporal") for s, c in controle.items()}


def estados_periodos(docente, semestres):
    return {s: {"valor": "atuacao" if situacao(docente, s) == "validada" else "pendente"}
            for s in semestres}


def estado_consulta(pacote, docentes, central, prioridades, diagnostico, acervo, alvo, opcoes, carga):
    semestres = pacote["semestres"]
    ids = {d["id"]: str(i) for i, d in enumerate(docentes, 1)}
    cadastro = []
    for d in docentes:
        registro = campos(d, "id nome cadastrado classificacao_efetiva aparece situacao_validacao "
                             "inconsistencias_pendentes inconsistencias_resolvidas "
                             "semestres_observados semestres_validados semestres_confirmados "
                             "participa_alvo elegivel_alvo carga_alvo")
        registro["id"] = ids[d["id"]]
        registro["identidade_docente"] = campos(d["identidade_docente"], "situacao")
        registro["validacao_por_semestre"] = estados_periodos(d, semestres)
        cadastro.append(registro)
    atributos = []
    for r in prioridades["atributos_prioridade"]:
        linha = campos(r, "id nome carga_alvo com_aulas apurados criticos_total ch_apurada pct_carga_em_criticos "
                          "media_criticos cobertura_semestres_pct cobertura_carga_pct")
        linha["id"] = ids[r["id"]]
        linha["atributos"] = campos(r["atributos"], "grupo_id")
        linha["ultimo_esquema"] = campos(r["ultimo_esquema"], "semestre esquema") if r["ultimo_esquema"] else None
        linha["pendencias"] = ["Histórico apurável"] if "Histórico apurável" in r["pendencias"] else []
        atributos.append(linha)

    def ranking(linhas):
        return [campos(r, "id nome ativos com_aulas apurados sem_aulas ativos_aulas_nao_verificadas "
                          "ch_historica ch_apurada chegada_antecipada saida_tardia saida_noturna "
                          "criticos_total media_criticos pct_carga_em_criticos cobertura_semestres_pct "
                          "cobertura_carga_pct pendencia historico") | {
            "id": ids[r["id"]],
            "detalhes_semestres": [campos(s, "semestre atuacao esquema candidatos status_esquema situacao "
                                            "carga_conhecida carga_apurada criticos criticos_total")
                                  for s in r["detalhes_semestres"]]
        } for r in linhas]

    return dict(
        docentes=cadastro, controle=controle_consulta(pacote["controle"]), acervo=acervo,
        alvo=alvo, opcoes_alvo=opcoes, ofertas_alvo={"carga": carga},
        elegibilidade=diagnostico["elegibilidade"], ranking=ranking(diagnostico["ranking"]),
        insuficientes=ranking(diagnostico["insuficientes"]),
        cidades=[campos(c, "id nome uf distancia_km") for c in prioridades["cidades"]],
        grupos_rodizio={i: campos(g, "nome") for i, g in prioridades["grupos_rodizio"].items()},
        grupos_por_docente={ids[i]: g for i, g in prioridades["grupos_por_docente"].items() if i in ids},
        atributos_prioridade=atributos,
        validacao_historica={"esquemas": [
            campos(g, "id semestre docente esquema status_esquema esquemas_candidatos carga_por_dia "
                      "esquema_inferido status_inferencia candidatos_inferidos esquema_registrado esquema_confirmado") | {"id": ids.get(g["id"])}
            for g in central["esquemas"]
        ]},
    )


def historico_consulta(pacote):
    faixas = "turno posicao inicio fim"

    chaves = {}

    def chave(valor):
        return None if valor is None else str(chaves.setdefault(valor, len(chaves) + 1))

    def vista(dados):
        aulas = []
        for a in dados["aulas"]:
            aula = campos(a, f"semestre chave_docente docente disciplina dia {faixas} "
                              "horas_aula categoria_critica generico")
            estado = a.get("estado_temporal")
            aula["chave_docente"] = chave(a["chave_docente"])
            aula["estado_temporal"] = estado if estado in ("validada", "generico_excluido") else "atuacao_nao_confirmada"
            aula["turmas"] = [campos(t, "chave nome") for t in a["turmas"]]
            aulas.append(aula)
        return dict(aulas=aulas, grades=[
            campos(g, "semestre chave_docente docente generico status_validacao horas_aula esquema "
                      "status_esquema esquemas_candidatos identidade criticos") |
            {"chave_docente": chave(g["chave_docente"])} for g in dados["grades"]
        ], evolucao={chave(k): v for k, v in dados["evolucao"].items()})

    return campos(pacote, "fonte semestres rotulos_esquemas") | vista(pacote) | dict(
        original=vista(pacote["original"]),
        controle=controle_consulta(pacote["controle"]),
        indicadores_temporais={
            chaves["cadastro:" + i]: campos(v, "semestres_historico_validado semestres_atuacao cobertura_pct "
                                              "inconsistencias_pendentes inconsistencias_resolvidas "
                                              "criticos_total semestres_criticos_apuraveis "
                                              "media_criticos pct_carga_em_criticos")
            for i, v in pacote["indicadores_temporais"].items() if "cadastro:" + i in chaves
        },
        horarios={s: [campos(f, faixas) for f in horarios] for s, horarios in pacote["horarios"].items()},
        turmas_oficiais=[campos(t, "semestre chave nome status alocadas nominal") |
                        {"faixas": [campos(f, faixas) for f in t.get("faixas", [])]}
                        for t in pacote["turmas_oficiais"]],
    )
