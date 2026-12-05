"""Metadados do histórico extraídos de elementos e endereços efetivamente visíveis."""
import re
from urllib.parse import parse_qsl, urlsplit

# Lê elementos semânticos. Os nomes de atributos são interpretados no Python.
LER_IDENTIDADE = """e => {
    const linha = e.closest('tr,[role="row"]');
    const tabela = linha?.closest('table,[role="table"],[role="grid"],[role="treegrid"]');
    const attrs = node => node ? Object.fromEntries(Array.from(node.attributes)
        .map(a => [a.name, a.value])) : {};
    const celulas = linha ? Array.from(linha.cells || linha.querySelectorAll(
        'td,th,[role="cell"],[role="gridcell"],[role="rowheader"]'
    )) : [];
    const cabecalhos = Array.from(tabela?.querySelectorAll(
        'thead tr,[role="row"]'
    ) || []).map(r => Array.from(r.cells || r.querySelectorAll('[role="columnheader"]')))
      .filter(c => c.length === celulas.length && c.every(h =>
          h.localName === 'th' || h.getAttribute('role') === 'columnheader'))
      .map(c => c.map(h => h.innerText.trim()));
    if (!cabecalhos.length && tabela?.rows?.length) {
        const primeira = Array.from(tabela.rows[0].cells);
        if (primeira.length === celulas.length && primeira.every(c => c.localName === 'th')) {
            cabecalhos.push(primeira.map(c => c.innerText.trim()));
        }
    }
    return {url: e.href || location.href, celulas: celulas.map(c => c.innerText.trim()),
            cabecalhos, atributos: [attrs(e), attrs(linha), ...celulas.map(attrs)]};
}"""

LER_CONTEXTO = """() => {
    const visivel = e => e.getClientRects().length && getComputedStyle(e).visibility === 'visible';
    const rotulo = e => e.getAttribute('aria-label') ||
        Array.from(e.labels || []).map(l => l.innerText.trim()).join(' ');
    const controles = Array.from(document.querySelectorAll(
        'select,[role="combobox"],[role="listbox"]'
    )).filter(visivel).map(e => {
        const opcoes = Array.from(e.selectedOptions || e.querySelectorAll('[aria-selected="true"]'));
        return [rotulo(e) || e.name || '', opcoes.map(o => o.textContent.trim())];
    });
    const textos = (document.body?.innerText || '').split('\\n').map(l => l.trim());
    return {url: location.href, controles,
            atributos: [document.body, ...document.querySelectorAll('main,[role="main"],h1,h2,h3')]
                .filter(e => e && visivel(e)).map(e => Object.fromEntries(
                    Array.from(e.attributes).map(a => [a.name, a.value]))),
            linhas: textos.filter(l => /^(?:docente|professor(?:a)?|semestre(?: letivo)?|per[ií]odo(?: letivo)?|ano letivo)\\s*:/i.test(l))};
}"""

PERIODO = re.compile(r"(?<![\d.])([1-9]\d{3})\s*[./-]\s*([12])(?![\d.])")
CHAVES_NOME = {"docente", "nome", "nomedocente", "nomedoprofessor", "professor", "professora"}
CHAVES_PERIODO = {"semestre", "semestreletivo", "periodo", "periodoletivo", "anoletivo", "modulo"}
# Só interpreta identificadores cujo nome explicita o que representam.
CHAVES_ID = {
    "docente": "sadhi", "iddocente": "sadhi", "docenteid": "sadhi",
    "codigodocente": "sadhi", "coddocente": "sadhi",
    "siape": "siape", "matriculasiape": "siape",
}
CHAVES_ID_COLUNA = {k: v for k, v in CHAVES_ID.items() if k != "docente"}


def chave(valor):
    return re.sub(r"[^a-z0-9]", "", valor.casefold().removeprefix("data-").replace("í", "i")
                   .replace("ó", "o").replace("é", "e"))


def normalizar_id(valor, origem="sadhi"):
    valor = valor.strip()
    if not valor:
        return None
    if ":" not in valor:
        valor = f"{origem}:{valor}"
    return valor if re.fullmatch(r"[a-z][a-z0-9_-]*:[\w.-]+", valor) else None


def campos(item):
    url = urlsplit(item["url"])
    yield from parse_qsl(url.query)
    partes = url.path.strip("/").split("/")
    for anterior, seguinte in zip(partes, partes[1:]):
        if anterior.casefold() in ("docente", "docentes") and seguinte.isascii() and seguinte.isdecimal():
            yield "docente", seguinte
    for atributos in item.get("atributos", []):
        for nome, valor in atributos.items():
            if nome.startswith("data-"):
                yield nome, valor


def identidades(item, coluna=None, origem="sadhi"):
    ids = set()
    for nome, valor in campos(item):
        prefixo = CHAVES_ID.get(chave(nome))
        if prefixo and valor.strip().isascii() and valor.strip().isdecimal():
            ids.add(normalizar_id(valor, prefixo))
    for cabecalho in item.get("cabecalhos", []):
        for rotulo, valor in zip(cabecalho, item["celulas"]):
            prefixo = CHAVES_ID_COLUNA.get(chave(rotulo))
            if prefixo and valor.strip().isascii() and valor.strip().isdecimal():
                ids.add(normalizar_id(valor, prefixo))
    if coluna is not None and len(item["celulas"]) > coluna:
        valor = item["celulas"][coluna].strip()
        if valor.isascii() and valor.isdecimal():
            ids.add(normalizar_id(valor, origem))
    return ids


def selecionar_id(ids):
    # O mesmo ID do SADHI é preferido ao SIAPE quando a página fornece os dois.
    sadhi = {i for i in ids if i.startswith("sadhi:")}
    candidatos = sadhi or ids
    return next(iter(candidatos)) if len(candidatos) == 1 else None


def nomes(item, coluna=None):
    if coluna is not None and len(item["celulas"]) > coluna:
        valores = [item["celulas"][coluna]]
        return {v.strip() for v in valores if any(c.isalpha() for c in v)}
    valores = []
    for cabecalho in item.get("cabecalhos", []):
        valores.extend(valor for rotulo, valor in zip(cabecalho, item["celulas"])
                       if chave(rotulo) in CHAVES_NOME)
    for nome, valor in (l.split(":", 1) for l in item.get("linhas", [])):
        if chave(nome) in CHAVES_NOME:
            valores.append(valor)
    for rotulo, opcoes in item.get("controles", []):
        if chave(rotulo) in CHAVES_NOME - {"nome"}:
            valores.extend(opcoes)
    for atributos in item.get("atributos", []):
        valores.extend(valor for rotulo, valor in atributos.items()
                       if rotulo.startswith("data-") and chave(rotulo) in {"nomedocente", "nomedoprofessor"})
    return {v.strip() for v in valores if v.strip() and any(c.isalpha() for c in v)}


def semestres(item):
    valores = [v for k, v in campos(item) if chave(k) in CHAVES_PERIODO]
    valores += [v for k, v in (l.split(":", 1) for l in item.get("linhas", []))
                if chave(k) in CHAVES_PERIODO]
    for rotulo, opcoes in item.get("controles", []):
        if chave(rotulo) in CHAVES_PERIODO:
            valores.extend(opcoes)
        elif not rotulo:
            valores.extend(o for o in opcoes if PERIODO.fullmatch(o.strip()))
    return {f"{ano}.{metade}" for valor in valores for ano, metade in PERIODO.findall(valor)}


def evidencias_ids(item):
    """Mantém o local de cada candidato para o diagnóstico, sem presumir seu sentido."""
    url = urlsplit(item["url"])
    for nome, valor in parse_qsl(url.query):
        if valor:
            yield "consulta", nome, valor
    for i, parte in enumerate(url.path.strip("/").split("/"), 1):
        if parte:
            yield "href", f"segmento {i}", parte
    for i, atributos in enumerate(item.get("atributos", [])):
        local = ("link", "linha")[i] if i < 2 else f"célula {i - 1}"
        for nome, valor in atributos.items():
            if nome.startswith("data-") or nome in ("id", "name", "value"):
                if valor:
                    yield local, nome, valor
    for i, valor in enumerate(item["celulas"], 1):
        if valor.isdecimal():
            rotulos = {c[i - 1] for c in item.get("cabecalhos", []) if len(c) >= i}
            rotulo = next(iter(rotulos)) if len(rotulos) == 1 else ""
            yield "coluna", f"{i}" + (f" ({rotulo})" if rotulo else ""), valor
