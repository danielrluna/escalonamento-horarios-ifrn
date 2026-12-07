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

from cadastro_historico import corresponde, limites, ocorrencias_de_validacao, situacao, validar_cadastro
from prioridades_docentes import OPERACOES, alterar_prioridades, associar_cidade
from validar_historico import BLOCOS_SEMANAIS, ROTULOS_ESQUEMAS, chave_nome, inferir_esquema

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


def abrir(caminho, *, somente_leitura=False):
    destino = caminho.resolve().as_uri() + "?mode=ro" if somente_leitura else caminho
    banco = sqlite3.connect(destino, uri=somente_leitura, timeout=10)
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
    ocorrencias, nomes, ids = defaultdict(set), defaultdict(set), defaultdict(set)
    cargas = Counter()
    linhas = {}
    origens = {}
    historico_pendente = set()
    for a, corrigida in zip(pacote["original"]["aulas"], pacote["aulas"], strict=True):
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
        origens[a["chave_atribuicao"]] = chave
        if corrigida["estado_temporal"] != "validada":
            historico_pendente.add(chave)
        ocorrencias[chave].add(a["semestre"])
        nomes[chave].add(a["docente"])
        cargas[chave] += 1
        if a.get("id_docente_original"):
            ids[chave].add(a["id_docente_original"])
        linhas.setdefault(chave, cadastro)
    for chave, cadastro in perfis.items():
        linhas[chave] = cadastro
    revisao = Counter((origens.get(r["chave_atribuicao"]), r["revisao_temporal"])
                      for r in ocorrencias_de_validacao(pacote["auditoria_temporal"]))
    estatistica = pacote["indicadores_temporais"]
    return [
        dict(d, cadastrado=chave in perfis, aparece=sorted(ocorrencias[chave]),
             origem_identidade=dict(nomes=sorted(nomes[chave]), ids=sorted(ids[chave]), aulas=cargas[chave]),
             semestres_observados=len(ocorrencias[chave]),
             inconsistencias_pendentes=revisao[chave, "pendente"],
             inconsistencias_resolvidas=revisao[chave, "resolvida"],
             semestres_confirmados=estatistica.get(chave, {}).get("semestres_atuacao", 0),
             semestres_validados=estatistica.get(chave, {}).get("semestres_historico_validado", 0),
             situacao_validacao=("inconsistente" if revisao[chave, "pendente"] else
                                 "confirmado" if chave not in historico_pendente and
                                 estatistica.get(chave, {}).get("semestres_historico_validado") else "pendente"))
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
        "cadastrado", "aparece", "semestres_observados", "inconsistencias_pendentes", "inconsistencias_resolvidas",
        "semestres_confirmados", "semestres_validados", "situacao_validacao",
        "classificacao_efetiva", "carga_alvo", "nascido_de_oferta", "ajuste_alvo", "participa_alvo",
        "elegivel_alvo", "categoria_alvo", "candidato_identidade", "conflito_identidade",
        "origem_identidade", "identidade_docente", "cidade_id",
    )}



def nome_para_comparar(nome):
    return "".join(c for c in unicodedata.normalize("NFKD", nome.casefold()) if c.isalnum())


def novo_docente(campos, disponiveis):
    if set(campos) - CAMPOS:
        raise ValueError("O cadastro contém campos desconhecidos.")
    nome = (campos.get("nome") or "").strip()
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


FONTES_VALIDACAO = {
    "operador": "Conhecimento do operador",
    "docente": "Confirmação pelo próprio docente",
    "colegas": "Informação de colegas do campus",
    "coordenacao": "Informação da coordenação",
    "suap": "Cadastro funcional do SUAP",
    "documento": "Documento oficial",
    "outra": "Outra fonte",
}


def fonte_validacao(pedido):
    fonte = pedido.get("fonte")
    if fonte is None:
        # Revisões e chamadas anteriores usam um campo de texto livre.
        if pedido.get("observacoes", "").strip():
            raise ValueError("Selecione uma fonte da informação para registrar as observações.")
        return {"evidencia": pedido.get("evidencia", "").strip()}
    if fonte not in FONTES_VALIDACAO:
        raise ValueError("Selecione uma fonte da informação.")
    observacoes = pedido.get("observacoes", "").strip()
    return {"fonte": FONTES_VALIDACAO[fonte], "observacoes": observacoes,
            "evidencia": FONTES_VALIDACAO[fonte] + (f" · {observacoes}" if observacoes else "")}


def celulas_validacao(pedido):
    return {(c["id"], c["semestre"]) for c in pedido["celulas"]}


def previa_validacao(pedido, pacote, docentes):
    celulas = celulas_validacao(pedido)
    por_id = {d["id"]: d for d in docentes}
    valor = pedido["valor"]
    estados = {"validada": "atuacao", "fora_atuacao": "fora", "afastamento": "afastamento",
               "periodo_conflitante": "conflito", "periodo_nao_verificado": "pendente"}
    avisos = []
    novas_confirmacoes = 0

    def avisar(d, semestre, mensagem, bloqueante=False):
        avisos.append(dict(docente=d["nome"], semestre=semestre, motivo=mensagem, bloqueante=bloqueante))

    for chave, semestre in sorted(celulas):
        d = por_id.get(chave)
        if not d or d["classificacao_efetiva"] in ("generico", "desconhecida") or semestre not in pacote["semestres"]:
            raise ValueError("Selecione docentes e semestres da janela histórica.")
        atual = situacao(d, semestre)
        novas_confirmacoes += valor == "atuacao" and atual != "validada"
        if atual in ("antes_ingresso", "depois_saida") and valor != "fora":
            motivo = "Semestre anterior ao ingresso." if atual == "antes_ingresso" else "Semestre posterior à saída."
            avisar(d, semestre, motivo, True)
        elif atual in estados and estados[atual] not in ("pendente", valor):
            aviso = {"validada": "Substitui um período de atuação confirmado.",
                     "fora_atuacao": "Substitui um período registrado como fora do campus.",
                     "afastamento": "Substitui um afastamento registrado.",
                     "periodo_conflitante": "Substitui um período registrado como conflitante."}
            avisar(d, semestre, aviso[atual])
    if valor != "atuacao":
        afetadas = Counter((a["id_cadastro"], a["semestre"]) for a in pacote["aulas"]
                           if a.get("correcao_id") and a["estado_temporal"] == "validada")
        for chave, semestre in sorted(celulas & afetadas.keys()):
            avisar(por_id[chave], semestre,
                   f"{afetadas[chave, semestre]} aula(s) com autoria corrigida perderiam a validação do destino.", True)
    return dict(docentes=len({chave for chave, _ in celulas}), semestres=sorted({s for _, s in celulas}),
                registros=len(celulas), novas_confirmacoes=novas_confirmacoes if valor == "atuacao" else None, avisos=avisos)


def propor(estado, disponiveis, pedido, momento, pacote=None):
    tipo = pedido["tipo"]
    por_id = {d["id"]: d for d in disponiveis}
    docentes = {d["id"]: docente_editavel(d) for d in estado["docentes"]}
    if tipo in OPERACOES:
        rotulo = alterar_prioridades(estado, por_id, pedido)
        if tipo == "residencia" and pedido["cidade_id"]:
            for chave in pedido["ids"]:
                linha = por_id[chave]
                # Perfis apenas de oferta precisam continuar no cadastro ao trocar o alvo.
                if not linha["aparece"] and not linha["cadastrado"]:
                    docentes[chave] = docente_editavel(linha)
            estado["docentes"] = list(docentes.values())
        return validar_cadastro(estado), rotulo
    if tipo == "novo_docente":
        d = novo_docente(pedido["docente"], disponiveis)
        docentes[d["id"]] = d
        associar_cidade(estado, d["id"], pedido.get("cidade_id"))
        rotulo = "Cadastro manual de " + d["nome"]
    elif tipo == "transferencia":
        regra, destino = preparar_transferencia(estado, disponiveis, pedido, momento, pacote)
        docentes[destino["id"]] = destino
        estado["correcoes"].append(regra)
        rotulo = f"Transferência de {regra['nome_original']} para {destino['nome']}"
    elif tipo == "confirmar_identidades":
        ids = list(dict.fromkeys(pedido["ids"]))
        fonte = fonte_validacao(pedido)
        evidencia = fonte["evidencia"]
        if not ids:
            raise ValueError("Selecione as identidades conferidas.")
        if len(ids) > 1 and any(not por_id.get(k, {}).get("candidato_identidade") for k in ids):
            raise ValueError("A confirmação em lote exige correspondências exatas e inequívocas.")
        for chave in ids:
            linha = por_id.get(chave)
            if not linha or linha["identidade_docente"]["situacao"] not in ("candidata", "sem_correspondencia"):
                raise ValueError("Revise as identidades conflitantes individualmente no cadastro.")
            candidato = linha.get("candidato_identidade")
            if not candidato and not (evidencia and (linha["aparece"] or linha["cadastrado"])):
                raise ValueError("Informe a evidência para confirmar identidades sem correspondência candidata.")
            d = docentes.setdefault(chave, docente_editavel(linha))
            fontes = list(candidato["fontes"]) if candidato else []
            if evidencia:
                fontes.append(evidencia)
            d["confirmacao_identidade"] = dict(fontes=fontes, nome=linha["nome"], confirmada_em=momento, **fonte)
        rotulo = f"Confirmação de {len(ids)} identidade(s) histórica(s)"
    elif tipo == "validar_periodos":
        fonte = fonte_validacao(pedido)
        celulas = celulas_validacao(pedido)
        if not celulas or not fonte["evidencia"]:
            raise ValueError("Selecione docentes, semestres e a fonte da informação.")
        for chave, semestre in sorted(celulas):
            linha = por_id.get(chave)
            if not linha or linha["classificacao_efetiva"] in ("generico", "desconhecida") or semestre not in pacote["semestres"]:
                raise ValueError("Selecione docentes e semestres da janela histórica.")
            d = docentes.setdefault(chave, docente_editavel(linha))
            d.setdefault("validacao_por_semestre", {})[semestre] = dict(valor=pedido["valor"], alterada_em=momento, **fonte)
        rotulo = f"Validação de {len(celulas)} período(s)"
    elif tipo == "corrigir_esquema":
        if set(pedido) - {"tipo", "id", "semestre", "valor", "fonte", "observacoes", "evidencia", "alvo"}:
            raise ValueError("Selecione somente um docente e um semestre para corrigir o esquema.")
        chave, semestre, valor = pedido["id"], pedido["semestre"], pedido["valor"]
        if not isinstance(chave, str) or not isinstance(semestre, str):
            raise ValueError("Selecione somente um docente e um semestre para corrigir o esquema.")
        if valor not in ROTULOS_ESQUEMAS:
            raise ValueError("Selecione um esquema semanal válido.")
        fonte = fonte_validacao(pedido)
        if not fonte["evidencia"]:
            raise ValueError("Informe a fonte da informação.")
        grade = next((g for g in central_validacao(pacote, disponiveis)["esquemas"]
                      if (g["id"], g["semestre"]) == (chave, semestre)), None)
        if grade is None:
            raise ValueError("Selecione uma grade docente identificada.")
        if grade["bloqueio_esquema"]:
            raise ValueError(grade["bloqueio_esquema"])
        if valor in BLOCOS_SEMANAIS and not set(grade["carga_por_dia"]) <= BLOCOS_SEMANAIS[valor]:
            raise ValueError("A grade tem aulas fora do bloco escolhido.")
        if grade["esquema_registrado"] == valor:
            raise ValueError("Esse esquema já está registrado para o semestre.")
        d = docentes.setdefault(chave, docente_editavel(por_id[chave]))
        # A revisão anterior guarda a classificação e a fonte anteriores.
        d.setdefault("esquemas_por_semestre", {})[semestre] = dict(valor=valor, alterada_em=momento, **fonte)
        rotulo = f"Correção de esquema de {d['nome']} em {semestre}"
    elif tipo in ("lote", "edicao", "editar_cadastro"):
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
            if tipo != "editar_cadastro" and any(campos.get(k) and campos[k] != d.get(k) for k in ("ingresso", "saida")) and (
                not isinstance(campos.get("evidencia"), str) or not campos["evidencia"].strip()
            ):
                raise ValueError("Informe a evidência para alterar a data de ingresso ou saída.")
            if tipo == "editar_cadastro":
                if len(ids) != 1 or set(campos) - {"nome", "id_sadhi", "situacao", "ingresso", "saida", "observacoes"}:
                    raise ValueError("Selecione os campos do cadastro individual.")
                if "situacao" in campos and campos["situacao"] not in SITUACOES | {None, d.get("situacao")}:
                    raise ValueError("Escolha uma situação funcional disponível.")
                id_sadhi = campos.get("id_sadhi")
                if id_sadhi and id_sadhi.isdecimal():
                    campos["id_sadhi"] = "sadhi:" + id_sadhi
                novos = {k: campos[k] for k in ("nome", "id_sadhi") if k in campos and campos[k] != d.get(k)}
                if novos:
                    novos.setdefault("nome", d["nome"])
                    novo_docente(novos, [outro for outro in disponiveis if outro["id"] != chave])
                if "cidade_id" in pedido:
                    associar_cidade(estado, chave, pedido["cidade_id"])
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
        for campo in ("cidades", "residencias", "grupos_rodizio", "atributos_prioridade"):
            if campo in novo:
                estado[campo] = novo[campo]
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
    atribuicoes = set(pedido.get("selecionadas", []))
    if not origem and not atribuicoes:
        raise ValueError("Selecione as posições exatas para corrigir aulas sem autoria na origem.")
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
    atribuicoes = Counter()
    for a in pacote["original"]["aulas"]:
        if a["generico"] or not a["docente"]:
            continue
        ids = set(por_nome[chave_nome(a["docente"])])
        chave = a["id_cadastro"] or (next(iter(ids)) if len(ids) == 1 else None)
        if chave:
            atribuicoes[chave] += 1
    corrigidas = Counter(a["id_cadastro"] for a in pacote["aulas"] if a["id_cadastro"] and
                         not a["generico"] and a.get("correcao_id"))
    destinos_pendentes = Counter(
        r["correcoes"][0]["docente_corrigido"] for r in pacote["auditoria_temporal"]
        if r["estado_corrigido"] != "validada" and len(r["correcoes"]) == 1
        and r["correcoes"][0]["docente_corrigido"]
    )
    por_id = {d["id"]: d for d in docentes}
    excluidos = {d["id"] for d in docentes if d["classificacao_efetiva"] in ("generico", "desconhecida")}
    esquemas = []
    for g in pacote["grades"]:
        ids = set(por_nome[chave_nome(g["docente"])])
        if g["generico"]:
            continue
        chave = g["id_cadastro"] or (next(iter(ids)) if len(ids) == 1 else None)
        if chave in excluidos:
            continue
        inferido, estado_inferencia, candidatos = inferir_esquema(g["dias"])
        docente = por_id.get(chave)
        semestre = g["semestre"]
        operador = (docente or {}).get("esquemas_por_semestre", {}).get(semestre, {}).get("valor")
        registrado = operador or g["esquema_registrado"]
        identidade = chave if g["identidade"] != "ambigua" else None
        bloqueio = None
        if not identidade:
            bloqueio = "Revise a identidade docente."
        elif situacao(docente, semestre) != "validada":
            bloqueio = "Atuação no semestre sem confirmação."
        esquemas.append({k: g[k] for k in ("semestre", "docente", "esquema", "status_esquema",
                                          "esquemas_candidatos", "carga_por_dia")} |
                        {"id": identidade, "esquema_inferido": inferido, "status_inferencia": estado_inferencia,
                         "candidatos_inferidos": candidatos, "esquema_confirmado": operador,
                         "esquema_registrado": registrado,
                         "bloqueio_esquema": bloqueio})
    return dict(atribuicoes=dict(atribuicoes),
                inconsistencias_pendentes={d["id"]: d["inconsistencias_pendentes"] for d in docentes},
                inconsistencias_resolvidas={d["id"]: d["inconsistencias_resolvidas"] for d in docentes},
                atribuicoes_corrigidas=dict(corrigidas), destinos_pendentes=dict(destinos_pendentes), esquemas=esquemas)
