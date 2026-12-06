"""Inspeção e associação dos blocos de horários pelo DOM já renderizado."""
import re
from collections import Counter
from urllib.parse import urlsplit


# Elementos HTML e papéis ARIA padronizados. Nenhuma classe do SADHI é presumida.
DOM_COLETIVO = r"""ler => {
    const seletor = 'table,[role="table"],[role="grid"],[role="treegrid"]';
    const elementos = Array.from(document.querySelectorAll(seletor));
    const indice = new Map(elementos.map((e, i) => [e, i]));
    const visivel = e => e.getClientRects().length && getComputedStyle(e).visibility === 'visible' &&
        getComputedStyle(e).display !== 'none';
    const arvore = e => {
        const caminho = [];
        for (let no = e; no && caminho.length < 6; no = no.parentElement) {
            const papel = no.getAttribute('role');
            caminho.unshift(no.localName + (papel ? '[role=' + papel + ']' : ''));
        }
        return caminho.join(' > ');
    };
    const docente = /^(?:(?:docente|professor(?:a)?)\s*:\s*)?([\p{L}\p{M}][\p{L}\p{M} .'’\-]{1,119})\s*\(\s*(\d+)\s*\)\s*:?$/iu;
    const contexto = /(?<![\p{L}])(?:manhã|tarde|noite)(?![\p{L}])|carga\s+horária|aulas\s+alocadas|\bh\s*\/\s*a\b/iu;
    const candidatos = new Set();
    const eventos = [];
    // Sobe apenas de texto visível até o elemento que contém o rótulo inteiro,
    // inclusive quando nome e número estão em elementos inline separados.
    const textos = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    for (let node = textos.nextNode(); node; node = textos.nextNode()) {
        if (!node.nodeValue.trim() || !/[\p{L}\p{N}]/u.test(node.nodeValue)) continue;
        for (let e = node.parentElement, nivel = 0; e && nivel < 5; e = e.parentElement, nivel++) {
            if (/^(?:script|style|template|body|html)$/i.test(e.localName) || e.matches(seletor)) break;
            if (e.textContent.length > 260) break;
            candidatos.add(e);
        }
    }
    const rotulos = new Map();
    for (const e of candidatos) {
        const linha = (e.innerText ?? e.textContent).trim().replace(/\s+/g, ' ');
        const m = linha.match(docente);
        if ((m || (linha.length <= 200 && contexto.test(linha) && !e.querySelector(seletor))) && visivel(e)) {
            rotulos.set(e, m ? {tipo: 'cabecalho', nome: m[1].trim(), id: m[2]}
                            : {tipo: 'contexto', texto: linha});
        }
    }
    // Prefere o elemento mais interno que contém o rótulo inteiro.
    const suprimidos = new Set();
    for (const [e, r] of rotulos) {
        for (let p = e.parentElement; p; p = p.parentElement) {
            const outro = rotulos.get(p);
            if (!outro) continue;
            if ((r.tipo === 'cabecalho' && outro.tipo === r.tipo && r.id === outro.id && r.nome === outro.nome) ||
                (r.tipo === 'contexto' && outro.tipo === r.tipo && r.texto === outro.texto)) suprimidos.add(p);
        }
    }
    const nos = [...elementos, ...Array.from(rotulos.keys()).filter(e => !suprimidos.has(e))];
    nos.sort((a, b) => a === b ? 0 : a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
    for (const e of nos) {
        if (!visivel(e)) continue;
        const tabelaPai = indice.get(e.parentElement?.closest(seletor)) ?? null;
        const comum = {arvore: arvore(e), pai: tabelaPai};
        if (indice.has(e)) {
            const dados = ler(e);
            const legenda = Array.from(e.children).find(c => c.localName === 'caption');
            eventos.push({...comum, tipo: 'tabela', indice: indice.get(e), dados,
                          legenda: legenda?.innerText.trim() || ''});
        } else {
            eventos.push({...comum, ...rotulos.get(e)});
        }
    }
    return {
        nativas: elementos.filter(e => e.localName === 'table').length,
        aria: elementos.filter(e => ['table', 'grid', 'treegrid'].includes(e.getAttribute('role'))).length,
        iframes: document.querySelectorAll('iframe,frame').length,
        ocupado: Array.from(document.querySelectorAll('[aria-busy="true"]')).some(visivel),
        prontidao: document.readyState,
        eventos
    };
}"""

DIAS = {
    "seg": "segunda", "segunda": "segunda", "ter": "terça", "terça": "terça",
    "qua": "quarta", "quarta": "quarta", "qui": "quinta", "quinta": "quinta",
    "sex": "sexta", "sexta": "sexta", "sáb": "sábado", "sab": "sábado", "sábado": "sábado",
    "dom": "domingo", "domingo": "domingo",
}
TURNOS = ("manhã", "tarde", "noite")
RE_TURNO = re.compile(r"(?<!\w)(manhã|tarde|noite)(?!\w)", re.IGNORECASE)


def dias_do_cabecalho(dados):
    for linha in dados[:10]:
        dias = set()
        for celula in linha:
            chave = " ".join(celula["texto"].casefold().split()).replace("‑", "-")
            chave = re.sub(r"\s*-?\s*feira$", "", chave).strip(". ")
            if chave in DIAS:
                dias.add(DIAS[chave])
        if len(dias) >= 3:
            return dias
    return set()


def turno_explicito(tabela, contexto):
    fontes = [
        tabela["legenda"],
        *(c["texto"] for linha in tabela["dados"][:3] if len(linha) <= 2 for c in linha),
    ]
    for grupo in (fontes, contexto[-1:]):
        turnos = {t.casefold() for fonte in grupo for t in RE_TURNO.findall(fonte)}
        if len(turnos) == 1:
            return next(iter(turnos))
    return None


def agrupar(snapshot):
    grades = {e["indice"] for e in snapshot["eventos"]
              if e["tipo"] == "tabela" and dias_do_cabecalho(e["dados"])}
    blocos = []
    for evento in snapshot["eventos"]:
        tipo = evento["tipo"]
        if evento["pai"] in grades:
            continue
        if tipo == "cabecalho":
            blocos.append({**evento, "tabelas": [], "contexto": [], "diagnostico": []})
        elif blocos:
            bloco = blocos[-1]
            if tipo == "contexto":
                if evento["texto"] not in bloco["contexto"]:
                    bloco["contexto"].append(evento["texto"])
            elif tipo == "tabela":
                bloco["diagnostico"].append(evento)
                if evento["indice"] in grades:
                    associados = bloco["tabelas"]
                    contexto = bloco["contexto"][associados[-1]["fim_contexto"]:] if associados else bloco["contexto"]
                    associados.append({
                        **evento, "turno": turno_explicito(evento, contexto),
                        "fim_contexto": len(bloco["contexto"]),
                    })
    duplicados = Counter(b["id"] for b in blocos)
    for bloco in blocos:
        tabelas = bloco["tabelas"]
        esperado = len(tabelas) == len(TURNOS)
        bloco["completo"] = (esperado and duplicados[bloco["id"]] == 1 and all(
            t["turno"] is None or t["turno"] == turno for t, turno in zip(tabelas, TURNOS)
        ))
    return blocos


def ler_quadro(frame, leitor):
    return frame.evaluate(f"() => ({DOM_COLETIVO})({leitor})")


def diagnosticar(snapshot, blocos):
    print(f"    Tabelas no DOM: {snapshot['nativas']} · grades ARIA: {snapshot['aria']} · "
          f"possíveis cabeçalhos de docentes: {len(blocos)}")
    print(f"    Frames filhos no DOM: {snapshot['iframes']} · documento: {snapshot['prontidao']} · "
          f"carregamento indicado por aria-busy: {'sim' if snapshot['ocupado'] else 'não'}")
    for inicio in range(0, len(blocos), 10):
        itens = ", ".join(
            f"#{i}: {len(b['diagnostico'])} ({len(b['tabelas'])} semanais)"
            for i, b in enumerate(blocos[inicio:inicio + 10], inicio + 1)
        )
        print(f"    Tabelas por cabeçalho: {itens}")
    for i, bloco in enumerate(blocos[:3], 1):
        print(f"    Bloco #{i} [texto com ID numérico]: {bloco['arvore']}")
        print(f"      Rótulos de turno/carga fora das tabelas: {len(bloco['contexto'])}")
        for tabela in bloco["diagnostico"][:5]:
            dados = tabela["dados"]
            primeiras = "/".join(str(len(l)) for l in dados[:4]) or "nenhuma"
            mesclas = sorted({(c["linhas"], c["colunas"]) for l in dados[:4] for c in l
                              if c["linhas"] != 1 or c["colunas"] != 1})
            print(f"      {tabela['arvore']} · {len(dados)} linhas · células iniciais {primeiras} · "
                  f"{len(dias_do_cabecalho(dados))} dias reconhecidos · mesclas {mesclas}")
    if not blocos:
        amostras = (e for e in snapshot["eventos"] if e["tipo"] == "tabela")
        for i, tabela in enumerate(amostras, 1):
            if i > 3:
                break
            print(f"    Tabela #{i}: {tabela['arvore']} · {len(tabela['dados'])} linhas")


def pode_ler(frame, dominio):
    from playwright.sync_api import Error

    url = urlsplit(frame.url)
    if (url.scheme, url.netloc) != ("https", dominio):
        return False
    try:
        return not frame.locator('input[type="password"]:visible').count()
    except Error:
        return False
