"""Persistência, prévia e auditoria do cadastro privado do histórico."""
import csv
import hashlib
import io
import json
import os
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from cadastro_historico import INVALIDAS, corresponde, limites, situacao, validar_cadastro
from validar_historico import chave_nome

APP_ID = 0x49465247
SCHEMA = """
CREATE TABLE revisoes (
    id INTEGER PRIMARY KEY,
    anterior INTEGER REFERENCES revisoes(id),
    criada_em TEXT NOT NULL,
    operacao TEXT NOT NULL,
    dados TEXT NOT NULL CHECK (json_valid(dados))
);
"""


def agora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def abrir(caminho):
    banco = sqlite3.connect(caminho, timeout=10)
    banco.row_factory = sqlite3.Row
    banco.execute("PRAGMA foreign_keys=ON")
    return banco


def inicializar(caminho, cadastro):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except FileExistsError:
        pass
    with closing(abrir(caminho)) as banco, banco:
        banco.execute("BEGIN IMMEDIATE")
        aplicacao = banco.execute("PRAGMA application_id").fetchone()[0]
        if aplicacao == APP_ID:
            return
        if aplicacao or banco.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise ValueError("O arquivo de gestão já existe e não é um banco de gestão do histórico.")
        banco.execute(SCHEMA)
        banco.execute(f"PRAGMA application_id={APP_ID}")
        inserir(banco, None, "Importação inicial do cadastro JSON", cadastro())


def atual(banco):
    return banco.execute("SELECT * FROM revisoes ORDER BY id DESC LIMIT 1").fetchone()


def inserir(banco, anterior, operacao, dados):
    return banco.execute(
        "INSERT INTO revisoes (anterior, criada_em, operacao, dados) VALUES (?,?,?,?)",
        (anterior, agora(), operacao, json.dumps(dados, ensure_ascii=False, sort_keys=True)),
    ).lastrowid


def desfazer(banco, revisao):
    corrente = atual(banco)
    if corrente["id"] != revisao or corrente["anterior"] is None:
        raise ValueError("A revisão mudou ou não há operação disponível para desfazer.")
    destino = banco.execute("SELECT * FROM revisoes WHERE id=?", (corrente["anterior"],)).fetchone()
    return inserir(banco, destino["anterior"], f"Desfazer operação da revisão {revisao}", json.loads(destino["dados"]))


def catalogo(pacote):
    perfis = {d["id"]: d for d in pacote["cadastro"]["docentes"]}
    ocorrencias = defaultdict(set)
    linhas = {}
    for a in pacote["original"]["aulas"]:
        if a["generico"] or not a["docente"]:
            continue
        nome = chave_nome(a["docente"])
        if a["id_cadastro"]:
            chave = a["id_cadastro"]
            cadastro = perfis[chave]
        else:
            marca = a.get("id_docente_original") or nome
            chave = "local-" + hashlib.sha256(marca.encode()).hexdigest()[:16]
            cadastro = {"id": chave, "nome": a["docente"], "aliases": [], "periodos": []}
        ocorrencias[chave].add(a["semestre"])
        linhas.setdefault(chave, cadastro)
    for chave, cadastro in perfis.items():
        linhas[chave] = cadastro
    estatistica = pacote["indicadores_temporais"]
    return [
        dict(d, cadastrado=chave in perfis, aparece=sorted(ocorrencias[chave]),
             semestres_observados=len(ocorrencias[chave]),
             inconsistencias=estatistica.get(chave, {}).get("atribuicoes_inconsistentes", 0),
             semestres_confirmados=estatistica.get(chave, {}).get("semestres_atuacao", 0),
             semestres_validados=estatistica.get(chave, {}).get("semestres_historico_validado", 0),
             situacao_validacao=("inconsistente" if estatistica.get(chave, {}).get("atribuicoes_inconsistentes")
                                 else "confirmado" if estatistica.get(chave, {}).get("semestres_atuacao")
                                 else "pendente"))
        for chave, d in sorted(linhas.items(), key=lambda t: chave_nome(t[1]["nome"]))
    ]


CAMPOS = {"nome", "id_sadhi", "ingresso", "saida", "situacao", "evidencia", "observacoes", "aliases",
          "elegivel_escalonamento", "classificacao"}
SITUACOES = {"ativo", "afastado", "saiu do campus", "aposentado", "desconhecido"}


def adicionar_periodo(docente, inicio, fim, evidencia):
    limites(inicio, fim)
    if not inicio or not evidencia.strip():
        raise ValueError("Informe o semestre inicial e a evidência da atuação.")
    periodo = dict(inicio=inicio, fim=fim or None, tipo="atuacao_confirmada", evidencia=evidencia.strip())
    periodos = docente.setdefault("periodos", [])
    if not any(p["inicio"] == inicio and p.get("fim") == (fim or None) for p in periodos):
        periodos.append(periodo)


def docente_editavel(linha):
    return {k: deepcopy(v) for k, v in linha.items() if k not in (
        "cadastrado", "aparece", "semestres_observados", "inconsistencias", "semestres_confirmados", "semestres_validados", "situacao_validacao",
        "classificacao_efetiva", "carga_alvo", "nascido_de_oferta", "ajuste_alvo", "participa_alvo",
        "elegivel_alvo", "categoria_alvo", "candidato_identidade", "conflito_identidade",
    )}



def nome_para_comparar(nome):
    return "".join(c for c in unicodedata.normalize("NFKD", nome.casefold()) if c.isalnum())


def novo_docente(campos, disponiveis):
    if set(campos) - CAMPOS:
        raise ValueError("O cadastro contém campos desconhecidos.")
    nome = campos.get("nome", "").strip()
    if not nome:
        raise ValueError("Informe o nome do docente.")
    id_sadhi = (campos.get("id_sadhi") or "").strip() or None
    if id_sadhi and id_sadhi.isdecimal():
        id_sadhi = "sadhi:" + id_sadhi
    aliases = campos.get("aliases", [])
    if not isinstance(aliases, list) or any(not isinstance(a, str) for a in aliases):
        raise ValueError("Os aliases precisam ser uma lista de nomes.")
    identificadores = {nome_para_comparar(n) for n in (nome, *aliases) if n.strip()}
    iguais = [d for d in disponiveis if
              id_sadhi and d.get("id_sadhi") == id_sadhi or
              identificadores & {nome_para_comparar(n) for n in [d["nome"], *d.get("aliases", [])]}]
    if iguais:
        raise ValueError("Possível duplicidade: " + "; ".join(f"{d['nome']} ({d['id']})" for d in iguais)
                         + ". Selecione o registro existente ou diferencie o cadastro com evidência.")
    estado = campos.get("situacao") or "desconhecido"
    if estado not in SITUACOES:
        raise ValueError("Escolha uma situação funcional disponível.")
    if campos.get("elegivel_escalonamento") not in (None, True, False):
        raise ValueError("Informe a elegibilidade ou deixe-a desconhecida.")
    return dict(campos, id="manual-" + uuid4().hex, nome=nome, id_sadhi=id_sadhi, situacao=estado,
                aliases=[a.strip() for a in aliases if a.strip()], periodos=[], criterios_prioridade={})

def campos_sobrepostos(a, b, campo):
    x, y = a.get(campo), b.get(campo)
    return not x or not y or chave_nome(x) == chave_nome(y)


def sobrepoe(a, b):
    if a["id"] in b.get("sobrepoe_regras", []):
        return False
    if a.get("atribuicoes") or b.get("atribuicoes"):
        exata, outra = (a, b) if a.get("atribuicoes") else (b, a)
        return any(corresponde(outra, {**alvo, "chave_atribuicao": alvo["chave"]})
                   for alvo in exata["atribuicoes"])
    for campo, lista in (("turma", "turmas"), ("disciplina", "disciplinas")):
        x = {chave_nome(v) for v in a.get(lista, []) or ([a[campo]] if a.get(campo) else [])}
        y = {chave_nome(v) for v in b.get(lista, []) or ([b[campo]] if b.get(campo) else [])}
        if x and y and not x & y:
            return False
    a0, a1 = limites(a["semestre_inicio"], a["semestre_fim"])
    b0, b1 = limites(b["semestre_inicio"], b["semestre_fim"])
    if a1 < b0 or b1 < a0:
        return False
    if any(not campos_sobrepostos(a, b, campo) for campo in (
        "nome_original", "id_sadhi_original", "turma", "disciplina", "dia"
    )):
        return False
    return not (a.get("fim") and b.get("inicio") and a["fim"] <= b["inicio"]
                or b.get("fim") and a.get("inicio") and b["fim"] <= a["inicio"])


def conflitos(regras):
    return [(a["id"], b["id"]) for i, a in enumerate(regras) for b in regras[i + 1:] if sobrepoe(a, b)]


def csv_periodos(conteudo):
    reader = csv.DictReader(io.StringIO(conteudo.lstrip("\ufeff")), delimiter=";")
    if not {"inicio", "fim", "evidencia"} <= set(reader.fieldnames or []) or not (
        {"id", "nome"} & set(reader.fieldnames or [])
    ):
        raise ValueError("O CSV deve conter id ou nome, início (inicio), fim e evidencia, separados por ponto e vírgula.")
    linhas = list(reader)
    if not linhas or any(None in linha or None in linha.values() for linha in linhas):
        raise ValueError("Confira as linhas e colunas do CSV.")
    return [{k: v.strip() for k, v in linha.items()} for linha in linhas]


def propor(estado, disponiveis, pedido, momento, pacote=None):
    tipo = pedido["tipo"]
    por_id = {d["id"]: d for d in disponiveis}
    docentes = {d["id"]: docente_editavel(d) for d in estado["docentes"]}
    if tipo == "novo_docente":
        d = novo_docente(pedido["docente"], disponiveis)
        docentes[d["id"]] = d
        rotulo = "Cadastro manual de " + d["nome"]
    elif tipo == "transferencia":
        regra, destino = preparar_transferencia(estado, disponiveis, pedido, momento, pacote)
        docentes[destino["id"]] = destino
        estado["correcoes"].append(regra)
        rotulo = f"Transferência de {regra['nome_original']} para {destino['nome']}"
    elif tipo == "confirmar_identidades":
        ids = list(dict.fromkeys(pedido["ids"]))
        if not ids or any(k not in por_id or not por_id[k].get("candidato_identidade") for k in ids):
            raise ValueError("Selecione correspondências candidatas ainda disponíveis.")
        for chave in ids:
            linha = por_id[chave]
            d = docentes.setdefault(chave, docente_editavel(linha))
            candidato = linha["candidato_identidade"]
            if candidato["id_sadhi"]:
                d["id_sadhi"] = candidato["id_sadhi"]
            d["confirmacao_identidade"] = dict(fontes=candidato["fontes"], nome=candidato["nome"],
                                               confirmada_em=momento)
        rotulo = f"Confirmação de {len(ids)} identidade(s) por correspondência exata"
    elif tipo in ("validar_periodos", "validar_esquemas"):
        evidencia = pedido["evidencia"].strip()
        celulas = {(c["id"], c["semestre"]) for c in pedido["celulas"]}
        if not celulas or not evidencia:
            raise ValueError("Selecione registros e informe a evidência da validação.")
        campo = "validacao_por_semestre" if tipo == "validar_periodos" else "esquemas_por_semestre"
        grade_disponivel = {(g["id"], g["semestre"]) for g in central_validacao(pacote, disponiveis)["esquemas"]
                            if g["id"]} if tipo == "validar_esquemas" else set()
        for chave, semestre in sorted(celulas):
            linha = por_id.get(chave)
            if not linha or linha["classificacao_efetiva"] in ("generico", "desconhecida") or semestre not in pacote["semestres"]:
                raise ValueError("Selecione docentes e semestres da janela histórica.")
            if tipo == "validar_esquemas" and (chave, semestre) not in grade_disponivel:
                raise ValueError("Selecione somente semestres com grade docente identificável.")
            d = docentes.setdefault(chave, docente_editavel(linha))
            d.setdefault(campo, {})[semestre] = dict(valor=pedido["valor"], evidencia=evidencia, alterada_em=momento)
        rotulo = f"Validação de {len(celulas)} período(s)" if tipo == "validar_periodos" else (
            f"Validação de {len(celulas)} esquema(s) semanal(is)"
        )
    elif tipo in ("lote", "edicao"):
        ids = list(dict.fromkeys(pedido["ids"]))
        if not ids or set(ids) - por_id.keys():
            raise ValueError("Selecione docentes disponíveis no histórico.")
        campos = pedido.get("campos", {})
        if set(campos) - CAMPOS:
            raise ValueError("A edição contém campos desconhecidos.")
        if len(ids) > 1 and {"nome", "id_sadhi", "aliases"} & campos.keys():
            raise ValueError("Nome, ID SADHI e aliases só podem ser editados individualmente.")
        for chave in ids:
            d = docentes.setdefault(chave, docente_editavel(por_id[chave]))
            if any(campos.get(k) and campos[k] != d.get(k) for k in ("ingresso", "saida")) and (
                not isinstance(campos.get("evidencia"), str) or not campos["evidencia"].strip()
            ):
                raise ValueError("Informe a evidência para alterar a data de ingresso ou saída.")
            d.update(campos)
            if "ajuste_alvo" in pedido:
                semestre = pedido["alvo"]
                limites(semestre, semestre)
                ajuste = pedido["ajuste_alvo"]
                if ajuste is not None and type(ajuste) is not bool:
                    raise ValueError("O ajuste do semestre precisa ser Sim, Não ou Automático.")
                mapa = d.setdefault("elegibilidade_por_semestre", {})
                if ajuste is None:
                    # Automático no alvo substitui seja qual for o ajuste global anterior.
                    mapa[semestre] = None
                else:
                    mapa[semestre] = ajuste
            if pedido.get("periodo"):
                p = pedido["periodo"]
                adicionar_periodo(d, p["inicio"], p.get("fim"), p["evidencia"])
        rotulo = f"Edição de {len(ids)} docente(s)"
    elif tipo == "csv":
        por_nome = defaultdict(list)
        for d in disponiveis:
            for nome in dict.fromkeys([chave_nome(d["nome"]), *(chave_nome(a) for a in d.get("aliases", []))]):
                por_nome[nome].append(d["id"])
        linhas = csv_periodos(pedido["conteudo"])
        for i, linha in enumerate(linhas, 2):
            candidatos = [linha["id"]] if linha.get("id") else por_nome[chave_nome(linha.get("nome", ""))]
            if len(candidatos) != 1 or candidatos[0] not in por_id:
                raise ValueError(f"Linha {i}: docente desconhecido ou ambíguo. Use o ID interno da tabela.")
            chave = candidatos[0]
            d = docentes.setdefault(chave, docente_editavel(por_id[chave]))
            adicionar_periodo(d, linha["inicio"], linha["fim"], linha["evidencia"])
        rotulo = f"Importação de {len(linhas)} período(s) por CSV"
    elif tipo == "regra":
        regra = dict(pedido["regra"], id=pedido.get("id") or uuid4().hex, alterada_em=momento)
        remover = set(pedido.get("remover", []))
        regras = [r for r in estado["correcoes"] if r["id"] not in remover | {regra["id"]}]
        if remover - {r["id"] for r in estado["correcoes"]}:
            raise ValueError("Uma regra selecionada para substituição não existe.")
        destino = regra.get("docente_corrigido")
        if destino in por_id and destino not in docentes:
            docentes[destino] = docente_editavel(por_id[destino])
        estado["correcoes"] = regras + [regra]
        rotulo = "Regra de correção histórica" + (f" e substituição de {len(remover)} regra(s)" if remover else "")
    elif tipo == "remover_regra":
        regras = estado["correcoes"]
        estado["correcoes"] = [r for r in regras if r["id"] != pedido["id"]]
        if len(regras) == len(estado["correcoes"]):
            raise ValueError("A regra indicada não existe.")
        rotulo = "Remoção de regra de correção"
    elif tipo == "json":
        novo = validar_cadastro(json.loads(pedido["conteudo"]))
        estado["correcoes"] = novo["correcoes"]
        docentes = {d["id"]: d for d in novo["docentes"]}
        rotulo = "Restauração do cadastro por JSON"
    else:
        raise ValueError("Operação desconhecida.")
    estado["docentes"] = list(docentes.values())
    ids_regras = {r["id"] for r in estado["correcoes"]}
    for r in estado["correcoes"]:
        if r.get("sobrepoe_regras"):
            r["sobrepoe_regras"] = [i for i in r["sobrepoe_regras"] if i in ids_regras]
    return validar_cadastro(estado), rotulo



def preparar_transferencia(estado, disponiveis, pedido, momento, pacote):
    origem = pedido["nome_original"].strip()
    por_id = {d["id"]: d for d in disponiveis}
    if pedido.get("novo_docente"):
        destino = novo_docente(pedido["novo_docente"], disponiveis)
    elif pedido.get("destino") in por_id:
        destino = docente_editavel(por_id[pedido["destino"]])
    else:
        raise ValueError("Selecione ou cadastre o docente de destino.")
    if chave_nome(origem) in {chave_nome(d) for d in [destino["nome"], *destino.get("aliases", [])]}:
        raise ValueError("Origem e destino precisam ser docentes distintos.")
    if pedido.get("periodo_destino"):
        p = pedido["periodo_destino"]
        adicionar_periodo(destino, p["inicio"], p.get("fim"), p["evidencia"])
    # O rótulo docente de origem pode ter sido ocultado na versão corrigida.
    originais = {
        a["chave_atribuicao"]: a for a in pacote["original"]["aulas"]
        if not a["generico"] and chave_nome(a["docente"]) == chave_nome(origem)
    }
    if not originais:
        raise ValueError("A origem não foi encontrada nas capturas brutas.")
    atribuicoes = set(pedido.get("selecionadas", []))
    if atribuicoes - originais.keys():
        raise ValueError("A seleção contém aulas de outra origem ou já não disponíveis na captura.")
    selecionaveis = [originais[k] for k in atribuicoes] if atribuicoes else list(originais.values())
    ids_origem = {a["id_docente"] for a in selecionaveis if a["id_docente"]}
    if len(ids_origem) > 1:
        raise ValueError("O nome de origem tem IDs divergentes. Selecione apenas posições de um mesmo docente.")
    if destino.get("id_sadhi") in ids_origem:
        raise ValueError("O identificador confirmado do destino é igual ao da origem.")
    if atribuicoes:
        semestres = sorted({originais[k]["semestre"] for k in atribuicoes})
        inicial, final = semestres[0], semestres[-1]
    else:
        inicial, final = pedido["semestre_inicio"], pedido["semestre_fim"]
    if not inicial or not final:
        raise ValueError("Informe os dois limites do intervalo da transferência.")
    limites(inicial, final)
    regra = dict(
        id=uuid4().hex, tipo="transferencia", alterada_em=momento,
        nome_original=origem, docente_corrigido=destino["id"],
        semestre_inicio=inicial, semestre_fim=final,
        turmas=pedido.get("turmas", []), disciplinas=pedido.get("disciplinas", []),
        somente_inconsistentes=bool(pedido.get("somente_inconsistentes")),
        atribuicoes=[{**{k: originais[chave][k] for k in (
            "semestre", "turma", "disciplina", "dia", "inicio", "fim", "docente", "id_docente",
        )}, "chave": chave} for chave in sorted(atribuicoes)],
        justificativa=pedido["justificativa"], evidencia=pedido["evidencia"],
        sobrepoe_regras=list(dict.fromkeys(pedido.get("substituir", []))),
    )
    if len(ids_origem) == 1 and all(a["id_docente"] for a in selecionaveis):
        regra["id_sadhi_original"] = next(iter(ids_origem))
    if set(regra["sobrepoe_regras"]) - {r["id"] for r in estado["correcoes"]}:
        raise ValueError("Uma regra selecionada para substituição não existe.")
    transferidas = [a for a in originais.values() if corresponde(regra, a, a["estado_temporal_original"])]
    if not transferidas:
        raise ValueError("Nenhuma atribuição da captura corresponde aos critérios da transferência.")
    regra["atribuicoes_na_operacao"] = [
        {k: a[k] for k in ("chave_atribuicao", "semestre", "turma", "disciplina", "dia", "inicio", "fim",
                          "captura_id", "referencia")} for a in transferidas
    ]
    return regra, destino


def previa_transferencia(regra, destino, pacote):
    itens = regra["atribuicoes_na_operacao"]
    dias = {(a["semestre"], a["dia"]) for a in itens}
    transf = {a["chave_atribuicao"] for a in itens}
    no_destino = [
        a for a in pacote["aulas"] if a["id_cadastro"] == destino["id"] and a["chave_atribuicao"] not in transf
        and (a["semestre"], a["dia"]) in dias
    ]
    choques = []
    for i, a in enumerate(itens):
        for b in [*no_destino, *itens[:i]]:
            if (a["semestre"], a["dia"]) == (b["semestre"], b["dia"]) and a["inicio"] < b["fim"] and b["inicio"] < a["fim"]:
                choques.append(dict(semestre=a["semestre"], dia=a["dia"], inicio=a["inicio"], fim=a["fim"],
                                    turma=a["turma"], outra_turma=b["turma"], outra_disciplina=b["disciplina"]))
    por_semestre = Counter(a["semestre"] for a in itens)
    ocupadas = {(a["semestre"], a["dia"], a["inicio"], a["fim"]) for a in itens}
    temporais = [dict(semestre=s, aulas=n, estado=situacao(destino, s))
                 for s, n in sorted(por_semestre.items()) if situacao(destino, s) != "validada"]
    return dict(origem=regra["nome_original"], destino=destino["nome"], aulas=len(itens),
                por_semestre=dict(sorted(por_semestre.items())), horas_distintas=dict(sorted(Counter(
                    f[0] for f in ocupadas
                ).items())), turmas=sorted({a["turma"] for a in itens}),
                disciplinas=sorted({a["disciplina"] for a in itens if a["disciplina"]}),
                choques=choques, temporais=temporais)

def impacto(antes, depois):
    chaves = ("docente", "id_cadastro", "estado_temporal", "categoria_critica", "correcao_id")
    afetadas = [b for a, b in zip(antes["aulas"], depois["aulas"], strict=True)
                if any(a.get(k) != b.get(k) for k in chaves)]
    def quantificar(pacote):
        return sum(a["estado_temporal"] == "validada" for a in pacote["aulas"])
    def apuradas(pacote):
        valores = [v["criticos_total"] for v in pacote["indicadores_temporais"].values()
                   if v["criticos_total"] is not None]
        return sum(valores) if valores else None
    return dict(aulas=len(afetadas), semestres=sorted({a["semestre"] for a in afetadas}),
                validas_antes=quantificar(antes), validas_depois=quantificar(depois),
                criticos_antes=apuradas(antes), criticos_depois=apuradas(depois))


def central_validacao(pacote, docentes):
    """Resume as evidências nas mesmas identidades e posições usadas pelo histórico."""
    por_nome = defaultdict(list)
    for d in docentes:
        for nome in {d["nome"], *d.get("aliases", [])}:
            por_nome[chave_nome(nome)].append(d["id"])
    atribuicoes, inconsistencias = Counter(), Counter()
    for a in pacote["original"]["aulas"]:
        if a["generico"] or not a["docente"]:
            continue
        ids = set(por_nome[chave_nome(a["docente"])])
        chave = a["id_cadastro"] or (next(iter(ids)) if len(ids) == 1 else None)
        if chave:
            atribuicoes[chave] += 1
            inconsistencias[chave] += a["estado_temporal"] in INVALIDAS
    corrigidas = Counter(a["id_cadastro"] for a in pacote["aulas"] if a["id_cadastro"] and
                         not a["generico"] and a.get("correcao_id"))
    excluidos = {d["id"] for d in docentes if d["classificacao_efetiva"] in ("generico", "desconhecida")}
    esquemas = []
    for g in pacote["grades"]:
        ids = set(por_nome[chave_nome(g["docente"])])
        if g["generico"]:
            continue
        chave = g["id_cadastro"] or (next(iter(ids)) if len(ids) == 1 else None)
        if chave in excluidos:
            continue
        esquemas.append({k: g[k] for k in ("semestre", "docente", "esquema", "status_esquema",
                                          "esquemas_candidatos", "carga_por_dia")} |
                        {"id": chave if g["identidade"] != "ambigua" else None})
    return dict(atribuicoes=dict(atribuicoes), inconsistencias=dict(inconsistencias),
                atribuicoes_corrigidas=dict(corrigidas), esquemas=esquemas)
