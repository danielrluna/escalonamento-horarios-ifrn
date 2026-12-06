"""Cadastros privados versionados junto com as revisões do histórico."""
from math import isfinite
from unicodedata import normalize, category
from uuid import uuid4

from historico_docentes import indice_semestre

UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()
OPERACOES = {"cidade", "residencia", "grupo_rodizio", "atributos_prioridade"}
METRICAS = ("com_aulas", "apurados", "criticos_total", "ch_apurada", "pct_carga_em_criticos",
            "media_criticos", "cobertura_semestres_pct", "cobertura_carga_pct")


def chave(texto):
    letras = (c for c in normalize("NFKD", texto.casefold()) if category(c) != "Mn")
    return " ".join("".join(letras).split())


def texto(valor, mensagem, obrigatorio=True):
    if valor is None and not obrigatorio:
        return None
    if not isinstance(valor, str) or (obrigatorio and not valor.strip()):
        raise ValueError(mensagem)
    return valor.strip() or None


def numero(valor, mensagem, opcional=False):
    if opcional and valor is None:
        return
    if type(valor) not in (int, float) or valor < 0 or (type(valor) is float and not isfinite(valor)):
        raise ValueError(mensagem)


def referencia(valor, registros, mensagem):
    if valor is not None and (not isinstance(valor, str) or valor not in registros):
        raise ValueError(mensagem)


def mapa(registro, campo):
    valor = registro.get(campo, {})
    if not isinstance(valor, dict):
        raise ValueError(f"Mapa inválido no cadastro: {campo}.")
    return valor


def validar_prioridades(estado):
    cidades = mapa(estado, "cidades")
    grupos = mapa(estado, "grupos_rodizio")
    pares, nomes_grupos = set(), set()
    for cidade in cidades.values():
        nome = texto(cidade.get("nome"), "Informe o nome da cidade.")
        uf = cidade.get("uf")
        if uf not in UFS:
            raise ValueError("Selecione uma unidade federativa válida.")
        par = (chave(nome), uf)
        if par in pares:
            raise ValueError("Já existe uma cidade cadastrada com esse nome e UF.")
        pares.add(par)
        numero(cidade.get("distancia_km"), "Informe uma distância de referência válida em km.")
        texto(cidade.get("fonte"), "Informe a fonte em texto.", obrigatorio=False)
    for grupo in grupos.values():
        nome = chave(texto(grupo.get("nome"), "Informe o nome do grupo de rodízio."))
        if nome in nomes_grupos:
            raise ValueError("Já existe um grupo com esse nome.")
        nomes_grupos.add(nome)
        texto(grupo.get("observacoes"), "Informe as observações em texto.", obrigatorio=False)
    for cidade in mapa(estado, "residencias").values():
        referencia(cidade, cidades, "Selecione uma cidade cadastrada.")
    for semestre, registros in mapa(estado, "atributos_prioridade").items():
        indice_semestre(semestre)
        for registro in registros.values():
            reducao = registro.get("reducao")
            if reducao is not None and type(reducao) is not bool:
                raise ValueError("Use Sim, Não ou Não informado para a redução.")
            horas = registro.get("horas_reducao")
            numero(horas, "Informe uma quantidade válida de horas de redução.", opcional=True)
            if reducao is False and horas is not None:
                raise ValueError("A quantidade de horas só se aplica quando a redução existe ou está por confirmar.")
            referencia(registro.get("grupo_id"), grupos, "Selecione um grupo de rodízio cadastrado.")


def associar_cidade(estado, docente_id, cidade_id):
    referencia(cidade_id, estado.get("cidades", {}), "Selecione uma cidade cadastrada.")
    if cidade_id is None:
        estado.get("residencias", {}).pop(docente_id, None)
    else:
        estado.setdefault("residencias", {})[docente_id] = cidade_id


def alterar_prioridades(estado, docentes, pedido):
    tipo = pedido["tipo"]
    if tipo in ("cidade", "grupo_rodizio"):
        registros = estado.setdefault("cidades" if tipo == "cidade" else "grupos_rodizio", {})
        identificador = pedido.get("id")
        referencia(identificador, registros, "O registro selecionado não existe.")
        campos = pedido["campos"]
        nome = texto(campos.get("nome"), "Informe o nome.")
        registro = {"nome": nome}
        if tipo == "cidade":
            registro.update(uf=campos["uf"].strip().upper(), distancia_km=campos["distancia_km"],
                            fonte=texto(campos.get("fonte"), "Informe a fonte em texto.", obrigatorio=False))
        else:
            registro = dict(registros.get(identificador, {}), nome=nome)
            if "observacoes" in campos:
                observacoes = texto(campos["observacoes"], "Informe as observações em texto.", obrigatorio=False)
                if observacoes:
                    registro["observacoes"] = observacoes
                else:
                    registro.pop("observacoes", None)
        registros[identificador or uuid4().hex] = registro
        return ("Edição" if identificador else "Cadastro") + (
            f" de cidade: {nome}/{registro['uf']}" if tipo == "cidade" else f" de grupo de rodízio: {nome}")

    ids = list(dict.fromkeys(pedido["ids"]))
    if not ids or set(ids) - docentes.keys():
        raise ValueError("Selecione docentes disponíveis.")
    if tipo == "residencia":
        for identificador in ids:
            associar_cidade(estado, identificador, pedido["cidade_id"])
        return f"Associação de cidade de residência para {len(ids)} docente(s)"

    alvo = pedido.get("alvo")
    if not alvo:
        raise ValueError("Selecione o semestre-alvo.")
    campos = pedido["campos"]
    if not campos or set(campos) - {"reducao", "horas_reducao", "grupo_id"}:
        raise ValueError("Selecione os atributos do semestre que deseja alterar.")
    registros = estado.setdefault("atributos_prioridade", {}).setdefault(alvo, {})
    somente_grupo = campos.keys() == {"grupo_id"}
    removendo_grupo = somente_grupo and campos["grupo_id"] is None
    for identificador in ids:
        anterior = registros.get(identificador, {})
        if not docentes[identificador]["elegivel_alvo"] and not (removendo_grupo and anterior.get("grupo_id")):
            raise ValueError("Novas associações e atributos exigem docentes reais elegíveis no semestre-alvo.")
        registro = dict(anterior, **campos)
        if campos.get("reducao") is False and "horas_reducao" not in campos:
            registro.pop("horas_reducao", None)
        registro = {k: v for k, v in registro.items() if v is not None}
        if registro:
            registros[identificador] = registro
        else:
            registros.pop(identificador, None)
    if somente_grupo:
        acao = "Remoção de associação de rodízio" if removendo_grupo else "Associação de rodízio"
        return f"{acao} de {len(ids)} docente(s) em {alvo}"
    return f"Edição dos atributos de {len(ids)} docente(s) em {alvo}"


def cadastro_prioridades(estado, docentes, linhas_historicas, alvo):
    cidades = {i: dict(cidade, id=i, docentes=[]) for i, cidade in estado.get("cidades", {}).items()}
    residencias = estado.get("residencias", {})
    grupos = estado.get("grupos_rodizio", {})
    registros = estado.get("atributos_prioridade", {}).get(alvo, {})
    linhas = []
    for d in docentes:
        cidade = cidades.get(residencias.get(d["id"]))
        d["cidade_id"] = cidade["id"] if cidade else None
        if cidade:
            cidade["docentes"].append(dict(id=d["id"], nome=d["nome"]))
        if not d["elegivel_alvo"]:
            continue
        historico = linhas_historicas[d["id"]]
        esquema = max((s for s in historico["detalhes_semestres"]
                       if s["esquema"] and s["status_esquema"] in ("confirmado", "inferido")),
                      key=lambda s: s["semestre"], default=None)
        atributos = registros.get(d["id"], {})
        distancia = cidade["distancia_km"] if cidade else None
        pendencias = []
        if not cidade:
            pendencias.append("Cidade de residência")
        if distancia is None:
            pendencias.append("Distância de referência")
        if atributos.get("reducao") is None:
            pendencias.append("Situação de redução")
        if atributos.get("reducao") is True and atributos.get("horas_reducao") is None:
            pendencias.append("Horas de redução")
        if not historico["apurados"]:
            pendencias.append("Histórico apurável")
        linhas.append(dict(id=d["id"], nome=d["nome"], carga_alvo=d["carga_alvo"], cidade_id=d["cidade_id"],
                           distancia_km=distancia, atributos=atributos, ultimo_esquema=esquema,
                           pendencias=pendencias, **{k: historico[k] for k in METRICAS}))
    grupos_por_docente = {i: r["grupo_id"] for i, r in registros.items() if r.get("grupo_id")}
    reducoes_por_docente = {i: r["reducao"] for i, r in registros.items() if r.get("reducao") is not None}
    return dict(cidades=list(cidades.values()), grupos_rodizio=grupos,
                grupos_por_docente=grupos_por_docente, reducoes_por_docente=reducoes_por_docente,
                atributos_prioridade=linhas)


def previa_prioridades(antes, depois, docentes, pedido):
    tipo = pedido["tipo"]
    if tipo in ("cidade", "grupo_rodizio"):
        campo = "cidades" if tipo == "cidade" else "grupos_rodizio"
        anteriores, novos = antes.get(campo, {}), depois[campo]
        identificador = pedido.get("id") or next(iter(novos.keys() - anteriores.keys()))
        novo = novos[identificador]
        efeito = []
        if tipo == "cidade":
            efeito = [d["nome"] for d in docentes if antes.get("residencias", {}).get(d["id"]) == identificador]
        anterior = anteriores.get(identificador)
        return [] if anterior == novo else [dict(nome=novo["nome"], antes=anterior, depois=novo, associados=efeito)]
    if tipo == "residencia":
        antigos, novos = (e.get("residencias", {}) for e in (antes, depois))
        cidades = depois.get("cidades", {})
        obter = cidades.get
    else:
        antigos, novos = (e.get("atributos_prioridade", {}).get(pedido["alvo"], {}) for e in (antes, depois))
        obter = lambda registro: registro
    nomes = {d["id"]: d["nome"] for d in docentes}
    return [dict(nome=nomes[i], antes=obter(antigos.get(i)), depois=obter(novos.get(i)))
            for i in dict.fromkeys(pedido["ids"]) if antigos.get(i) != novos.get(i)]
