"""Valida grades coletivas, reconcilia fontes e avalia um semestre sem gravar no SQLite."""
import argparse
import csv
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from avaliar_grade import horarios_diarios, percentual
from avaliar_historico import ROTULOS, mapa_horarios, sumarizar
from grade_coletiva import DIAS, TURNOS
from historico_docentes import BANCO_HISTORICO, conectar, indice_semestre, limites_faixa, texto

DIAS_UTEIS = ("segunda", "terça", "quarta", "quinta", "sexta")
CABECALHO = re.compile(
    r"(manhã|tarde|noite):\s*(\d+) h/a\s*\((\d+) h/a compõem CH semanal\)\s*·\s*(\d+) alocada\(s\)",
    re.IGNORECASE,
)
GENERICO = {"ead", "ead - libras", "libras ead"}
ESQUEMAS = {"segunda-quarta": ("segunda", "quarta"), "quarta-sexta": ("quarta", "sexta")}
PREFIXOS = dict(manhã="M", tarde="V", noite="N")


def expandir(linhas):
    """Resolve rowspan/colspan em coordenadas de horário e dia."""
    grade = {}
    for i, linha in enumerate(linhas):
        j = 0
        for c in linha:
            while (i, j) in grade:
                j += 1
            altura, largura = c["linhas"], c["colunas"]
            if not (1 <= altura <= len(linhas) - i and 1 <= largura <= 6 - j):
                raise ValueError("Célula mesclada excede os limites da tabela.")
            for x in range(i, i + altura):
                for y in range(j, j + largura):
                    if (x, y) in grade:
                        raise ValueError("Células sobrepostas na tabela.")
                    grade[x, y] = c
            j += largura
    if len(grade) != 6 * len(linhas):
        raise ValueError("Tabela com posições ausentes.")
    return [[grade[i, j] for j in range(6)] for i in range(len(linhas))]


def interpretar(captura):
    tabelas = json.loads(captura["dados_json"])
    if len(tabelas) != 3:
        raise ValueError("Esperadas três tabelas, uma por turno.")
    aulas, avisos, totais = [], [], []
    ultimo_fim = ""
    for tabela, turno, quantidade in zip(tabelas, TURNOS, (6, 6, 4)):
        if len(tabela) != quantidade + 2:
            raise ValueError(f"{turno}: quantidade de faixas diferente da esperada.")
        grade = expandir(tabela)
        titulo = " ".join(grade[0][0]["texto"].split())
        m = CABECALHO.fullmatch(titulo)
        if not m or texto(m[1]) != turno or any(c is not grade[0][0] for c in grade[0]):
            raise ValueError(f"{turno}: cabeçalho de carga ou de alocação não reconhecido.")
        dias = tuple(DIAS.get(texto(c["texto"]).rstrip(".")) for c in grade[1][1:])
        if texto(grade[1][0]["texto"]) != "horários" or dias != DIAS_UTEIS:
            raise ValueError(f"{turno}: cabeçalho de dias não reconhecido.")
        nominal, semanal, alocadas = map(int, m.groups()[1:])
        por_turno, faixas_turno = [], []
        for posicao, linha in enumerate(grade[2:], 1):
            faixa = linha[0]["texto"]
            inicio, fim = limites_faixa(faixa)
            if inicio < ultimo_fim:
                raise ValueError(f"{turno}: faixas sobrepostas ou fora de ordem.")
            ultimo_fim = fim
            codigo = f"{PREFIXOS[turno]}{posicao}"
            faixas_turno.append(dict(turno=turno, posicao=codigo, inicio=inicio, fim=fim))
            for dia, c in zip(dias, linha[1:]):
                descricao = c["texto"].strip()
                if descricao.upper() in ("", "S/D"):
                    continue
                partes = [l.strip().partition(" - ") for l in descricao.splitlines() if l.strip()]
                separadas = all(p[0].strip() and p[1] and p[2].strip() for p in partes)
                mesma_disciplina = len({chave_nome(p[2]) for p in partes}) == 1
                turmas = list(dict.fromkeys(p[0].strip() for p in partes)) if separadas and mesma_disciplina else []
                disciplina = partes[0][2].strip() if turmas else descricao
                if not turmas:
                    avisos.append(dict(turno=turno, codigo="turma_nao_identificada", dia=dia, posicao=codigo))
                por_turno.append(dict(
                    semestre=captura["semestre"], dia=dia, turno=turno, posicao=codigo,
                    faixa_original=faixa, inicio=inicio, fim=fim, disciplina=disciplina,
                    turma=" / ".join(turmas), turmas=turmas, horas_aula=1,
                ))
        extraidas = len(por_turno)
        totais.append(dict(turno=turno, nominal=nominal, semanal=semanal,
                           alocadas_no_cabecalho=alocadas, extraidas=extraidas, faixas=faixas_turno))
        for codigo, a, b in (
            ("nominal_difere_semanal", nominal, semanal),
            ("semanal_difere_alocadas", semanal, alocadas),
            ("extraidas_diferem_alocadas", extraidas, alocadas),
        ):
            if a != b:
                avisos.append(dict(turno=turno, codigo=codigo, valores=[a, b]))
        aulas.extend(por_turno)
    return aulas, avisos, totais


def chave_nome(nome):
    return unicodedata.normalize("NFC", texto(nome))



def inferir_esquema(dias):
    """Um subconjunto não vazio é suficiente quando apenas um esquema é compatível."""
    observados = set(dias)
    candidatos = [nome for nome, permitidos in ESQUEMAS.items()
                  if observados and observados <= set(permitidos)]
    if len(candidatos) == 1:
        return candidatos[0], "inferido", candidatos
    return "indefinido", "candidato" if candidatos else "indefinido", candidatos

def codigo_critico(aula, esquema):
    if esquema not in ESQUEMAS:
        return None
    primeiro, ultimo = ESQUEMAS[esquema]
    dia, posicao = aula["dia"], aula["posicao"]
    if dia == primeiro and posicao in {"M1", "M2", "M3", "M4"}:
        return "chegada_antecipada"
    if dia == ultimo and posicao in {"V5", "V6"}:
        return "saida_tardia"
    if dia == ultimo and posicao in {"N1", "N2", "N3", "N4"}:
        return "saida_noturna"
    return None


def criticos(aulas, esquema):
    if esquema not in ESQUEMAS:
        return None
    marcadas = [(a, a["categoria_critica"]) for a in aulas if a["categoria_critica"]]
    categorias = Counter(c for _, c in marcadas)
    situacoes = Counter(ROTULOS[a["classificacao"]] for a, _ in marcadas)
    return dict(total=len(marcadas), chegada_antecipada=categorias["chegada_antecipada"],
                saida_tardia=categorias["saida_tardia"], saida_noturna=categorias["saida_noturna"],
                **{chave: situacoes[chave] for chave in ROTULOS.values()})


def ler_esquemas(caminho):
    if caminho is None:
        return {}
    esquemas = {}
    with caminho.open(encoding="utf-8-sig", newline="") as arq:
        leitor = csv.DictReader(arq, delimiter=";")
        if leitor.fieldnames != ["id_docente", "semestre", "esquema"]:
            raise ValueError("Cabeçalho de esquemas esperado: id_docente;semestre;esquema")
        for linha in leitor:
            par = linha["id_docente"], linha["semestre"]
            indice_semestre(par[1])
            if not par[0] or par in esquemas or linha["esquema"] not in {*ESQUEMAS, "indefinido"}:
                raise ValueError(f"Esquema inválido ou duplicado na linha {leitor.line_num}.")
            esquemas[par] = linha["esquema"]
    return esquemas


def associar(grades, disponibilidades):
    gd = Counter(chave_nome(g["docente"]) for g in grades)
    ids = Counter(g["candidato"] for g in grades)
    ds = defaultdict(list)
    for d in disponibilidades:
        ds[chave_nome(d["docente"])].append(d)
    for g in grades:
        chave = chave_nome(g["docente"])
        grupo = ds[chave]
        codigo = g["candidato"]
        if chave in GENERICO:
            yield g, None, "generico"
        elif not (codigo and re.fullmatch(r"sadhi:[0-9]+", codigo) and ids[codigo] == 1):
            yield g, None, "id_da_grade_ausente_ou_repetido"
        elif gd[chave] != 1 or len(grupo) != 1:
            yield g, None, "nome_ausente_ou_ambiguo"
        elif any(grupo[0][k] and grupo[0][k] != codigo for k in ("candidato", "docente_id_validado")) or (
            g["docente_id_validado"] and g["docente_id_validado"] != codigo
        ):
            yield g, None, "conflito_de_identificadores"
        else:
            yield g, grupo[0], "nome_exato_unico"


def avaliar_coletivas(banco, semestre, confirmar, esquemas):
    fontes = defaultdict(list)
    for r in banco.execute(
        """SELECT c.*, i.candidato, i.docente_id_validado FROM capturas_vigentes c
           LEFT JOIN identidades_historicas i ON i.id_origem=c.docente_id
           WHERE c.semestre=? ORDER BY c.id""", (semestre,),
    ):
        fontes[r["tipo"]].append(r)
    if not fontes["grade_final"]:
        raise ValueError("Nenhuma grade final encontrada no semestre.")
    resultados, identidades, divergencias = [], [], []
    usados = set()
    for grade, disp, evidencia in associar(fontes["grade_final"], fontes["disponibilidade"]):
        codigo = grade["candidato"]
        confirmado = bool(disp and (confirmar or (
            grade["docente_id_validado"] == codigo == disp["docente_id_validado"]
        )))
        if disp:
            usados.add(disp["id"])
        identidade = dict(
            nome_grade=grade["docente"], id_docente=codigo, id_captura_grade=grade["id"],
            id_origem_grade=grade["docente_id"], id_captura_disponibilidade=disp["id"] if disp else None,
            id_origem_disponibilidade=disp["docente_id"] if disp else None,
            nome_disponibilidade=disp["docente"] if disp else None, evidencia=evidencia,
            estado=("conciliada_no_relatorio" if confirmado else "candidata" if disp else evidencia),
            evidencia_identificador="ID numérico do cabeçalho da grade" if codigo else None,
        )
        identidades.append(identidade)
        base = dict(docente=grade["docente"], id_docente=codigo, captura_grade=grade["id"],
                    captura_disponibilidade=disp["id"] if disp else None,
                    identidade=identidade["estado"], generico=evidencia == "generico",
                    estado_disponibilidade=disp["estado"] if disp else "sem_registro")
        try:
            aulas, avisos, totais = interpretar(grade)
        except (ValueError, KeyError, TypeError, IndexError) as erro:
            divergencias.append({**base, "codigo": "estrutura_invalida", "detalhe": str(erro)})
            resultados.append({**base, "grade_validada": False, "metricas": None})
            continue
        divergencias.extend({**base, **aviso} for aviso in avisos)
        valida = all(a["codigo"] != "extraidas_diferem_alocadas" for a in avisos)
        if not valida:
            resultados.append({**base, "grade_validada": False, "totais_turnos": totais, "metricas": None})
            continue
        disponibilidade = {}
        if confirmado and disp["estado"] in ("validada", "parcial"):
            disponibilidade = {
                (f["dia"], f["inicio"], f["fim"]): f["disponibilidade"]
                for f in banco.execute("SELECT * FROM faixas WHERE captura_id=?", (disp["id"],))
            }
        if disp and disp["estado"] == "falha":
            divergencias.append({**base, "codigo": "falha_disponibilidade", "detalhe": disp["observacao"]})
        horarios, janelas, ociosidade = horarios_diarios(aulas)
        dias = list(horarios)
        par = codigo, semestre
        if par in esquemas and not base["generico"]:
            esquema, fonte_esquema = esquemas[par], "confirmado_pelo_operador"
        else:
            esquema, fonte_esquema, _ = inferir_esquema([] if base["generico"] else dias)
        for a in aulas:
            a["classificacao"] = disponibilidade.get((a["dia"], a["inicio"], a["fim"])) or "sem informação"
            a["categoria_critica"] = codigo_critico(a, esquema)
        metricas = dict(
            **sumarizar(aulas, None), horarios_por_dia=horarios, dias=dias, dias_com_aulas=len(dias),
            janelas=janelas, tempo_ocioso_min=ociosidade, criticos=criticos(aulas, esquema),
        )
        metricas["aulas_criticas"] = metricas["criticos"]["total"] if metricas["criticos"] is not None else None
        resultados.append(dict(
            **base, grade_validada=True, sem_aulas=not aulas, totais_turnos=totais, metricas=metricas,
            esquema_semanal=esquema, fonte_esquema=fonte_esquema, aulas=aulas,
        ))
    sobra = [dict(captura=d["id"], docente=d["docente"], estado=d["estado"])
             for d in fontes["disponibilidade"] if d["id"] not in usados]
    divergencias.extend(
        dict(captura_disponibilidade=d["id"], docente=d["docente"],
             codigo="falha_disponibilidade_sem_par", detalhe=d["observacao"])
        for d in fontes["disponibilidade"] if d["id"] not in usados and d["estado"] == "falha"
    )
    return resultados, identidades, divergencias, sobra


def resumo(resultados):
    validos = [r for r in resultados if r["grade_validada"]]
    aulas = [a for r in validos for a in r["aulas"]]
    aulas_criticas = [a for a in aulas if a["categoria_critica"]]
    com_esquema = [r for r in validos if r["esquema_semanal"] in ESQUEMAS]
    totais_criticos = Counter(a["categoria_critica"] for a in aulas_criticas)
    situacoes_criticas = Counter(ROTULOS[a["classificacao"]] for a in aulas_criticas)
    metr = sumarizar(aulas, None)
    horas_com_esquema = sum(len(r["aulas"]) for r in com_esquema)
    metr["aulas_criticas"] = len(aulas_criticas) if com_esquema else None
    metr["aulas_criticas_pct"] = percentual(len(aulas_criticas), horas_com_esquema)
    metr["mapa_horarios_criticos"] = mapa_horarios(Counter(
        (a["dia"], a["inicio"], a["fim"]) for a in aulas_criticas
    )) if com_esquema else None
    return dict(
        grades=len(resultados), grades_validadas=len(validos), sem_aulas=sum(r["sem_aulas"] for r in validos),
        conciliadas=sum(r["identidade"] == "conciliada_no_relatorio" for r in resultados),
        identidades_pendentes=sum(r["identidade"] not in ("conciliada_no_relatorio", "generico") for r in resultados),
        identidades_excluidas=sum(r["identidade"] == "generico" for r in resultados),
        situacao_disponibilidades=dict(Counter(r["estado_disponibilidade"] for r in resultados)),
        esquemas=dict(Counter(r["esquema_semanal"] for r in validos)),
        docentes_com_esquema_definido=len(com_esquema), horas_aula_com_esquema=horas_com_esquema,
        cobertura_esquema_pct=percentual(horas_com_esquema, len(aulas)),
        cobertura_grade_pct=percentual(len(validos), len(resultados)),
        metricas=metr,
        criticos=dict(
            total=len(aulas_criticas), chegada_antecipada=totais_criticos["chegada_antecipada"],
            saida_tardia=totais_criticos["saida_tardia"], saida_noturna=totais_criticos["saida_noturna"],
            **{k: situacoes_criticas[k] for k in ROTULOS.values()},
        ) if com_esquema else None,
    )


def rankings(resultados):
    def ranking(chave):
        linhas = [
            dict(docente=r["docente"], id_docente=r["id_docente"], quantidade=valor,
                 cobertura_pct=r["metricas"]["cobertura_pct"])
            for r in resultados if r["metricas"] and (valor := r["metricas"][chave]) is not None
        ]
        return sorted(linhas, key=lambda r: (-r["quantidade"], chave_nome(r["docente"])))
    return dict(ocupacao_critica=ranking("aulas_criticas"), violacoes_preferencia=ranking("penalizacoes_observadas"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--semestre", default="2026.2")
    parser.add_argument("--banco", type=Path, default=BANCO_HISTORICO)
    parser.add_argument("--saida", type=Path, default=Path("dados/historico-2026-2"))
    parser.add_argument("--esquemas", type=Path, help="CSV privado de esquemas confirmados.")
    parser.add_argument("--confirmar-inequivocas", action="store_true",
                        help="Autoriza os pares exatos e únicos somente nos relatórios desta execução.")
    args = parser.parse_args()
    try:
        indice_semestre(args.semestre)
        with closing(conectar(args.banco, somente_leitura=True)) as banco:
            banco.execute("BEGIN")
            resultados, identidades, divergencias, sobra = avaliar_coletivas(
                banco, args.semestre, args.confirmar_inequivocas, ler_esquemas(args.esquemas)
            )
        pessoas = [r for r in resultados if not r["generico"]]
        origem = dict(semestre=args.semestre, banco=args.banco.name, confirmacao_no_relatorio=args.confirmar_inequivocas)
        relatorios = {
            "metricas_historicas_globais.json": {**origem, "docentes": resumo(pessoas),
                                                "genericos": resumo([r for r in resultados if r["generico"]]),
                                                "divergencias_por_tipo": dict(Counter(d["codigo"] for d in divergencias))},
            "metricas_historicas_docentes.json": {**origem, "docentes": resultados},
            "identidades_historicas.json": {**origem, "correspondencias": identidades, "disponibilidades_sem_par": sobra},
            "divergencias_historicas.json": {**origem, "divergencias": divergencias},
            "rankings_historicos.json": {**origem, **rankings(pessoas)},
        }
        args.saida.mkdir(parents=True, exist_ok=True)
        if any((args.saida / nome).exists() for nome in relatorios):
            raise ValueError("A pasta contém relatórios anteriores. Escolha outra com --saida.")
        for nome, dados in relatorios.items():
            with (args.saida / nome).open("x", encoding="utf-8") as arq:
                json.dump(dados, arq, ensure_ascii=False, indent=2)
                arq.write("\n")
    except (OSError, ValueError, sqlite3.Error, csv.Error) as erro:
        parser.error(str(erro))
    print(f"{len(resultados)} grades verificadas. Relatórios locais em {args.saida}.")


if __name__ == "__main__":
    main()
