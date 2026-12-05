"""Normaliza grades finais e gera o Histórico de Horários local, em modo somente leitura."""
import argparse
import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from itertools import combinations
from pathlib import Path

from avaliar_grade import percentual
from cadastro_historico import PADRAO, aplicar_cadastro, indicadores_cadastro, ler_cadastro
from historico_docentes import BANCO_HISTORICO, DIAS_HISTORICOS, conectar, janela_historica
from normalizar_grades_turmas import extrair_paginas, paginas_oficiais, reconstruir_docentes
from validar_historico import (
    ESQUEMAS, GENERICO, POSICOES_CRITICAS, ROTULOS_ESQUEMAS, chave_nome, classificar_esquema, codigo_critico, interpretar, ler_esquemas,
)
from visualizar_metricas import CSS_PORTAL

CATEGORIAS = tuple(POSICOES_CRITICAS)
# Extrai a sigla que consta do rótulo. O relatório docente não fornece o cadastro oficial.
ROTULO_CURSO = re.compile(r"^(.+?)[ ]*\d+\s*[MVNT]$", re.IGNORECASE)
ARQUIVOS = ("horarios_historicos.json", "aulas_historicas.csv", "controle_historico.json",
            "divergencias_horarios_historicos.json", "historico_horarios.html", "validacao_temporal.json")


def fontes_do_banco(banco, periodos):
    vinculos = banco.execute("PRAGMA user_version").fetchone()[0] >= 1
    origem = ("SELECT c.*, i.candidato, i.docente_id_validado FROM capturas_vigentes c "
              "LEFT JOIN identidades_historicas i ON i.id_origem=c.docente_id"
              if vinculos else "SELECT c.*, NULL AS candidato, NULL AS docente_id_validado FROM capturas_vigentes c")
    filtros = ",".join("?" for _ in periodos)
    return [dict(r) for r in banco.execute(
        f"{origem} WHERE c.tipo='grade_final' AND c.semestre IN ({filtros}) ORDER BY c.semestre,c.id", periodos
    )]


def identificar(fontes):
    nomes_por_id, ids_por_nome, periodos_por_id = defaultdict(set), defaultdict(set), defaultdict(set)
    chaves_periodo = Counter()
    for fonte in fontes:
        nome = chave_nome(fonte["docente"])
        fonte["generico"] = nome in GENERICO
        id_docente = fonte["docente_id_validado"] or fonte["candidato"] or fonte["docente_id"]
        fonte["id_docente"] = id_docente if fonte["docente_id_validado"] or re.fullmatch(
            r"(?:sadhi|siape):[0-9]+", id_docente
        ) else None
        if fonte["generico"] or not fonte["id_docente"] or fonte["estado"] == "falha":
            continue
        nomes_por_id[id_docente].add(nome)
        ids_por_nome[nome].add(id_docente)
        periodos_por_id[id_docente].add(fonte["semestre"])
        chaves_periodo[id_docente, fonte["semestre"]] += 1
    for fonte in fontes:
        id_docente, semestre = fonte["id_docente"], fonte["semestre"]
        nome = chave_nome(fonte["docente"])
        if fonte["generico"]:
            estado = "generico"
        elif not id_docente:
            estado = "sem_identificador"
        elif chaves_periodo[id_docente, semestre] > 1:
            estado = "conflito"
        elif fonte["docente_id_validado"]:
            estado = "confirmado"
        elif len(nomes_por_id[id_docente]) > 1 or len(ids_por_nome[nome]) > 1:
            estado = "conflito"
        elif len(periodos_por_id[id_docente]) > 1:
            estado = "coerente_entre_semestres"
        else:
            estado = "observado_no_semestre"
        fonte["identidade"] = estado
        fonte["chave_docente"] = (id_docente if estado in (
            "confirmado", "coerente_entre_semestres", "observado_no_semestre"
        ) else f"captura:{fonte['id']}")


def aula_normalizada(aula, fonte):
    turmas = []
    for rotulo in aula["turmas"]:
        grupo = ROTULO_CURSO.fullmatch(rotulo)
        turmas.append(dict(chave=chave_nome(rotulo), turma_id=None, nome=rotulo,
                           curso=grupo[1].strip() if grupo else None,
                           curso_origem="prefixo_do_rotulo" if grupo else None))
    return dict(
        aula, turmas=turmas, id_docente=fonte["id_docente"], docente=fonte["docente"],
        chave_docente=fonte["chave_docente"], generico=fonte["generico"], captura_id=fonte["id"],
        origem=fonte["origem"], tipo_origem="grade_final_legada_por_docente", status_validacao="validada",
    )



def ler_faixas_conferidas(banco, fonte):
    faixas = banco.execute("SELECT * FROM faixas WHERE captura_id=? ORDER BY dia,inicio", (fonte["id"],))
    return [dict(
        semestre=fonte["semestre"], dia=f["dia"], turno=f["turno"], posicao=None,
        faixa_original=f["faixa_original"], inicio=f["inicio"], fim=f["fim"], disciplina=f["disciplina"],
        turma=f["turma"], turmas=[f["turma"]] if f["turma"] else [], horas_aula=f["horas_aula"],
    ) for f in faixas if f["horas_aula"] is not None]

def reconstruir(banco, periodos, confirmacoes):
    fontes = fontes_do_banco(banco, periodos)
    identificar(fontes)
    grades, divergencias, aulas = [], [], []
    horarios = defaultdict(dict)
    for fonte in fontes:
        semestre = fonte["semestre"]
        grade = {k: fonte[k] for k in ("semestre", "id_docente", "chave_docente", "docente", "generico",
                                      "identidade", "origem", "estado")}
        grade.update(captura_id=fonte["id"], status_validacao="pendente")
        grades.append(grade)
        contexto = dict(semestre=semestre, captura_id=fonte["id"], docente=fonte["docente"])
        if fonte["identidade"] == "conflito":
            divergencias.append(dict(**contexto, codigo="identidade_inconsistente"))
        if fonte["estado"] == "falha":
            grade["status_validacao"] = "falha"
            divergencias.append(dict(**contexto, codigo="falha_de_captura", detalhe=fonte["observacao"]))
            continue
        if fonte["estado"] == "sem_aulas":
            interpretadas, avisos, totais = [], [], []
        else:
            try:
                interpretadas, avisos, totais = interpretar(fonte)
            except (ValueError, TypeError, KeyError, IndexError) as erro:
                interpretadas = ler_faixas_conferidas(banco, fonte) if fonte["estado"] == "validada" else []
                if not interpretadas:
                    divergencias.append(dict(**contexto, codigo="estrutura_nao_validada", detalhe=str(erro)))
                    continue
                avisos, totais = [dict(codigo="transcricao_sem_posicao_verificada")], []
        divergencias.extend({**contexto, **aviso} for aviso in avisos)
        if any(a["codigo"] == "extraidas_diferem_alocadas" for a in avisos):
            continue
        for turno in totais:
            for f in turno["faixas"]:
                horarios[semestre][f["posicao"], f["inicio"], f["fim"]] = f
        dias = sorted({a["dia"] for a in interpretadas}, key=DIAS_HISTORICOS.index)
        registrado = None if fonte["generico"] or fonte["identidade"] == "conflito" else confirmacoes.get(
            (fonte["id_docente"], semestre)
        )
        esquema, status, candidatos = classificar_esquema([] if fonte["generico"] else dias, registrado)
        normalizadas = [aula_normalizada(a, fonte) for a in interpretadas]
        apuravel = bool(normalizadas) and esquema in ESQUEMAS and status != "conflitante" and all(
            a["posicao"] for a in normalizadas
        )
        for a in normalizadas:
            a["categoria_critica"] = codigo_critico(a, esquema) if apuravel else None
        categorias = Counter(a["categoria_critica"] for a in normalizadas)
        grade.update(status_validacao="validada", horas_aula=sum(a["horas_aula"] for a in normalizadas),
                     dias=dias, esquema=esquema, status_esquema=status, esquemas_candidatos=candidatos,
                     criticos={k: categorias[k] for k in CATEGORIAS} if apuravel else None)
        aulas.extend(normalizadas)
    return aulas, grades, divergencias, {
        s: sorted(perfil.values(), key=lambda f: (f["inicio"], f["fim"])) for s, perfil in horarios.items()
    }


def inspecionar_turmas(aulas):
    por_turma = defaultdict(list)
    for aula in aulas:
        for turma in aula["turmas"]:
            por_turma[aula["semestre"], turma["chave"], aula["dia"]].append(aula)
    divergencias = []
    for (semestre, turma, dia), encontros in por_turma.items():
        for a, b in combinations(encontros, 2):
            if a["inicio"] >= b["fim"] or b["inicio"] >= a["fim"]:
                continue
            mesma_aula = ((a["inicio"], a["fim"], chave_nome(a["disciplina"] or ""))
                          == (b["inicio"], b["fim"], chave_nome(b["disciplina"])))
            divergencias.append(dict(
                semestre=semestre, turma=turma, dia=dia,
                codigo="docencia_compartilhada_a_conferir" if mesma_aula and a["chave_docente"] != b["chave_docente"]
                else "conflito_horario_turma",
                capturas=[a["captura_id"], b["captura_id"]], inicio=max(a["inicio"], b["inicio"]),
                fim=min(a["fim"], b["fim"]),
            ))
    return divergencias


def controle(periodos, aulas, grades, divergencias):
    por_semestre = {}
    for semestre in periodos:
        registros = [g for g in grades if g["semestre"] == semestre]
        validas = [g for g in registros if g["status_validacao"] == "validada"]
        pessoas = [g for g in validas if not g["generico"]]
        faixas = [a for a in aulas if a["semestre"] == semestre]
        definida = [g for g in pessoas if g["criticos"] is not None]
        por_semestre[semestre] = dict(
            capturadas=sum(g["estado"] != "falha" for g in registros), grades_validadas=len(validas),
            docentes_identificados=len({g["chave_docente"] for g in registros if not g["generico"] and g["id_docente"]
                                       and g["estado"] != "falha" and g["identidade"] not in ("conflito", "sem_identificador")}),
            identidades_pendentes=sum(g["identidade"] in ("conflito", "sem_identificador")
                                      for g in registros if not g["generico"]),
            genericos=sum(g["generico"] for g in registros), falhas=sum(g["estado"] == "falha" for g in registros),
            pendencias_validacao=sum(g["status_validacao"] == "pendente" for g in registros),
            rotulos_turma=len({t["chave"] for a in faixas for t in a["turmas"]}),
            turmas_com_id_oficial=len({t["turma_id"] for a in faixas for t in a["turmas"] if t["turma_id"]}),
            aulas_validadas=sum(a["horas_aula"] for a in faixas),
            aulas_em_turmas_compartilhadas=sum(a["horas_aula"] for a in faixas if len(a["turmas"]) > 1),
            aulas_sem_turma=sum(a["horas_aula"] for a in faixas if not a["turmas"]),
            aulas_sem_curso=sum(a["horas_aula"] for a in faixas if not a["turmas"] or
                                any(t["curso"] is None for t in a["turmas"])),
            docentes_com_esquema=len(definida),
            cobertura_esquema_pct=percentual(sum(g["horas_aula"] for g in definida),
                                             sum(g["horas_aula"] for g in pessoas)),
            divergencias=dict(Counter(d["codigo"] for d in divergencias if d["semestre"] == semestre)),
        )
    return por_semestre


def evolucao(periodos, grades):
    grupos = defaultdict(dict)
    for g in grades:
        if not g["generico"]:
            grupos[g["chave_docente"]][g["semestre"]] = g
    for chave, registros in grupos.items():
        serie = [dict(
            semestre=s, estado=registros[s]["status_validacao"] if s in registros else "ausente",
            carga=registros.get(s, {}).get("horas_aula"), esquema=registros.get(s, {}).get("esquema"),
            status_esquema=registros.get(s, {}).get("status_esquema"),
            criticos=registros.get(s, {}).get("criticos"),
        ) for s in periodos]
        amostras = [r for r in serie if r["criticos"] is not None]
        mudancas = [
            dict(de=a["semestre"], para=b["semestre"], anterior=a["esquema"], atual=b["esquema"])
            for a, b in zip(serie, serie[1:])
            if a["criticos"] is not None and b["criticos"] is not None and a["esquema"] != b["esquema"]
        ]
        yield chave, dict(serie=serie, mudancas=mudancas, semestres_com_criticos_apuraveis=len(amostras),
                          criticos_acumulados={k: sum(r["criticos"][k] for r in amostras) for k in CATEGORIAS}
                          if amostras else None,
                          semestres_validados=sum(r["estado"] == "validada" for r in serie))


def exportar_csv(caminho, aulas):
    campos = ("semestre", "id_docente", "docente", "turma_id", "turma", "curso", "disciplina", "dia",
              "turno", "posicao", "inicio", "fim", "horas_aula", "categoria_critica", "generico",
              "status_validacao", "captura_id", "tipo_origem", "origem", "docente_original",
              "estado_temporal_original", "estado_temporal", "correcao_id")
    with caminho.open("x", encoding="utf-8-sig", newline="") as arq:
        escritor = csv.DictWriter(arq, campos, delimiter=";")
        escritor.writeheader()
        for aula in aulas:
            turmas = aula["turmas"]
            linha = {campo: aula.get(campo) for campo in campos}
            for campo, chave in (("turma_id", "turma_id"), ("turma", "nome"), ("curso", "curso")):
                linha[campo] = " | ".join(dict.fromkeys(t[chave] for t in turmas if t[chave]))
            escritor.writerow({k: "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                               for k, v in linha.items()})



def comparar_legado(banco, periodos, aulas, grades, turmas, esquemas):
    antigas, grade_antiga, _, _ = reconstruir(banco, periodos, esquemas)
    por_identidade = defaultdict(list)
    por_nome = defaultdict(list)
    for g in grade_antiga:
        if g["status_validacao"] != "validada" or g["generico"]:
            continue
        if g["id_docente"]:
            por_identidade[g["semestre"], g["id_docente"]].append(g)
        por_nome[g["semestre"], chave_nome(g["docente"])].append(g)
    novas_por_nome = Counter((g["semestre"], chave_nome(g["docente"])) for g in grades if not g["generico"])
    comparacoes = []
    for g in grades:
        if g["generico"]:
            continue
        nome = g["semestre"], chave_nome(g["docente"])
        exatas = por_identidade[g["semestre"], g["id_docente"]] if g["id_docente"] else []
        candidatas = por_nome[nome] if novas_por_nome[nome] == 1 else []
        if len(exatas) == 1:
            anterior, evidencia = exatas[0], "id"
        elif len(candidatas) == 1 and (not g["id_docente"] or not candidatas[0]["id_docente"]):
            anterior, evidencia = candidatas[0], "nome_exato_candidato"
        else:
            anterior, evidencia = None, "sem_correspondencia_inequivoca"
        antigas_faixas = {
            (a["dia"], a["inicio"], a["fim"], chave_nome(a["disciplina"] or ""))
            for a in antigas if anterior and a["captura_id"] == anterior["captura_id"]
        }
        novas_faixas = {
            (a["dia"], a["inicio"], a["fim"], chave_nome(a["disciplina"] or ""))
            for a in aulas if a["semestre"] == g["semestre"] and a.get("chave_docente") == g["chave_docente"]
        }
        comparacoes.append(dict(
            codigo="comparacao_docente_legado", semestre=g["semestre"], docente=g["docente"],
            evidencia=evidencia, carga_oficial=g["horas_aula"],
            carga_legada=anterior["horas_aula"] if anterior else None,
            somente_na_fonte_oficial=sorted(novas_faixas - antigas_faixas) if anterior else None,
            somente_na_fonte_legada=sorted(antigas_faixas - novas_faixas) if anterior else None,
        ))
    referencia = {
        (a["dia"], a["inicio"], a["fim"], chave_nome(a["disciplina"] or ""))
        for a in antigas if a["semestre"] == "2023.1" and any(
            re.sub(r"\s+", "", t["chave"]) == "info1m" for t in a["turmas"]
        )
    }
    oficial = next((t for t in turmas if t["semestre"] == "2023.1" and
                    re.sub(r"\s+", "", t["chave"]) == "info1m"), None)
    distribuicao = Counter(
        a["docente"] for a in aulas if oficial and a["semestre"] == "2023.1"
        and any(t["chave"] == oficial["chave"] for t in a["turmas"])
    )
    comparacoes.append(dict(
        codigo="referencia_info1m", semestre="2023.1", turma="INFO1M",
        esperado_oficial_informado=30, carga_legada=len(referencia) if referencia else None,
        carga_oficial_importada=oficial["alocadas"] if oficial and oficial["status"] == "validada" else None,
        distribuicao_docente=dict(sorted(distribuicao.items())),
    ))
    sem_aulas_verificados = [
        {k: g[k] for k in ("semestre", "id_docente", "captura_id")}
        for g in grade_antiga if g["estado"] == "sem_aulas" and g["status_validacao"] == "validada"
        and g["identidade"] == "confirmado" and g["id_docente"]
    ]
    return comparacoes, sem_aulas_verificados


def dados_oficiais(banco, periodos, esquemas, extracoes, cadastro):
    paginas = paginas_oficiais(banco, periodos)
    aulas, turmas, problemas, revisadas, interpretadas, nomes_professores = extrair_paginas(paginas, extracoes)
    originais, corrigidas, temporal, aplicacoes = aplicar_cadastro(aulas, cadastro)
    revisados = {(d["id"], s): registro["valor"] for d in cadastro["docentes"]
                 for s, registro in d.get("esquemas_por_semestre", {}).items()}
    esquemas_corrigidos = esquemas | revisados
    grades_originais, _ = reconstruir_docentes(originais, banco, periodos, esquemas)
    grades, identidade = reconstruir_docentes(corrigidas, banco, periodos, esquemas_corrigidos)
    elegiveis, _ = reconstruir_docentes(
        [dict(a) for a in corrigidas if a["estado_temporal"] == "validada"], banco, periodos, esquemas_corrigidos
    )
    indicadores = indicadores_cadastro(cadastro, periodos, elegiveis, temporal)
    pendencias = Counter((a["semestre"], a["docente"], a["estado_temporal"])
                         for a in corrigidas if a["estado_temporal"] in ("sem_cadastro", "periodo_nao_verificado"))
    pendencias_cadastro = [
        dict(semestre=s, docente=nome, estado=estado, atribuicoes=n)
        for (s, nome, estado), n in sorted(pendencias.items())
    ]
    problemas.extend(identidade)
    problemas.extend(inspecionar_turmas(aulas))
    comparacoes, sem_aulas_verificados = comparar_legado(banco, periodos, originais, grades_originais, turmas, esquemas)
    horarios = defaultdict(dict)
    for a in aulas:
        chave = a["posicao"], a["inicio"], a["fim"]
        horarios[a["semestre"]][chave] = {k: a[k] for k in ("turno", "posicao", "inicio", "fim")}
    for t in turmas:
        for f in t.get("faixas", []):
            horarios[t["semestre"]][f["posicao"], f["inicio"], f["fim"]] = f
    acompanhamento = controle(periodos, aulas, grades, problemas)
    for s, c in acompanhamento.items():
        quadros = [r["id"] for r in paginas.values() if r["semestre"] == s]
        oficiais = [t for t in turmas if t["semestre"] == s]
        estados = Counter(a["estado_temporal"] for a in corrigidas if a["semestre"] == s)
        c["validacao_temporal"] = dict(estados)
        c["cobertura_temporal_pct"] = percentual(estados["validada"], sum(estados.values()))
        c["paginas_brutas"] = len(quadros)
        c["tabelas_interpretadas"] = sum(interpretadas.get(i, 0) for i in quadros)
        c["docentes_por_rotulo"] = len({g["chave_docente"] for g in grades if g["semestre"] == s and not g["generico"]})
        c["capturadas"] = len(oficiais)
        c["grades_validadas"] = sum(t["status"] in ("validada", "sem_aulas") for t in oficiais)
        c["rotulos_turma"] = len(oficiais)
        c["pendencias_validacao"] = sum(i not in revisadas for i in quadros) + sum(
            t["status"] == "incompleta" for t in oficiais
        )
    pacote = dict(
        fonte="oficial_por_turma", semestres=periodos, aulas=corrigidas, grades=grades,
        rotulos_esquemas=ROTULOS_ESQUEMAS, nomes_professores=nomes_professores,
        original=dict(aulas=originais, grades=grades_originais, evolucao=dict(evolucao(periodos, grades_originais))),
        cadastro=cadastro, indicadores_temporais=indicadores, auditoria_temporal=temporal,
        sem_aulas_verificados=sem_aulas_verificados,
        pendencias_cadastro=pendencias_cadastro,
        turmas_oficiais=turmas, horarios={s: list(f.values()) for s, f in horarios.items()},
        evolucao=dict(evolucao(periodos, grades)), controle=acompanhamento,
        divergencias_turmas=[
            {k: p[k] for k in ("semestre", "turma", "codigo") if k in p}
            for p in problemas if p.get("turma")
        ],
    )
    return pacote, problemas + comparacoes, dict(
        indicadores=indicadores, atribuicoes=temporal, pendencias_cadastro=pendencias_cadastro,
        aplicacoes_por_correcao=aplicacoes,
        correcoes_sem_alvo=[c["id"] for c in cadastro["correcoes"] if c["id"] not in aplicacoes],
    )

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--banco", type=Path, default=BANCO_HISTORICO)
    parser.add_argument("--cadastro", type=Path, default=PADRAO,
                        help="JSON local com períodos de atuação e correções conferidas.")
    parser.add_argument("--esquemas", type=Path, help="CSV privado com esquemas conferidos.")
    parser.add_argument("--extracoes-turma", type=Path, nargs="+",
                        help="Extrações JSON conferidas com referência à captura bruta por turma.")
    parser.add_argument("--legado-docente", action="store_true",
                        help="Exporta explicitamente a reconstrução antiga, apenas para comparação.")
    parser.add_argument("--saida", type=Path, default=Path("dados/historico-oficial-turmas"))
    args = parser.parse_args()
    try:
        periodos = janela_historica("2027.1", 8)
        if args.legado_docente and args.extracoes_turma:
            raise ValueError("Escolha a fonte oficial por turma ou a visão legada.")
        esquemas = ler_esquemas(args.esquemas)
        validacao_temporal = None
        with closing(conectar(args.banco, somente_leitura=True)) as banco:
            banco.execute("BEGIN")
            if args.legado_docente:
                aulas, grades, divergencias, horarios = reconstruir(banco, periodos, esquemas)
                divergencias.extend(inspecionar_turmas(aulas))
                pacote = dict(fonte="legado_por_docente", semestres=periodos, aulas=aulas, grades=grades,
                              rotulos_esquemas=ROTULOS_ESQUEMAS,
                              horarios=horarios, evolucao=dict(evolucao(periodos, grades)),
                              controle=controle(periodos, aulas, grades, divergencias))
            else:
                pacote, divergencias, validacao_temporal = dados_oficiais(
                    banco, periodos, esquemas, args.extracoes_turma or [], ler_cadastro(args.cadastro)
                )
                aulas = pacote["aulas"]
        acompanhamento = pacote["controle"]
        args.saida.mkdir(parents=True, exist_ok=True)
        normalizadas, csv_aulas, auditoria, problemas, interface, temporal = [args.saida / n for n in ARQUIVOS]
        if any((args.saida / n).exists() for n in ARQUIVOS):
            raise FileExistsError("A pasta contém uma exportação anterior. Escolha outra com --saida.")
        jsons = [(normalizadas, pacote), (auditoria, acompanhamento), (problemas, divergencias)]
        if validacao_temporal is not None:
            jsons.append((temporal, validacao_temporal))
        for caminho, dados in jsons:
            with caminho.open("x", encoding="utf-8") as arq:
                json.dump(dados, arq, ensure_ascii=False, indent=2)
                arq.write("\n")
        exportar_csv(csv_aulas, aulas)
        template = Path(__file__).resolve().with_name("historico_horarios.template.html").read_text(encoding="utf-8")
        seguro = json.dumps(pacote, ensure_ascii=False).replace("<", "\\u003c")
        with interface.open("x", encoding="utf-8") as arq:
            arq.write(template.replace("__CSS__", CSS_PORTAL.read_text(encoding="utf-8"), 1)
                      .replace("__DADOS__", seguro, 1))
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, csv.Error) as erro:
        parser.error(str(erro))
    print(f"{len(aulas)} posições validadas. Interface local em {interface}.")


if __name__ == "__main__":
    main()
