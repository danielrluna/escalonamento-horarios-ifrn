"""Diagnóstico e preservação das páginas oficiais de grades por turma."""
import re
from collections import Counter

# Somente elementos HTML/ARIA definidos pelos padrões. Nenhum seletor do relatório é presumido.
DOM_TURMAS = r"""ler => {
    const seletor = 'table,[role="table"],[role="grid"],[role="treegrid"]';
    const visivel = e => e.getClientRects().length && getComputedStyle(e).visibility === 'visible';
    const rotulo = e => (e.innerText ?? e.textContent).trim();
    const papel = e => e.localName + (e.getAttribute('role') ? '[role=' + e.getAttribute('role') + ']' : '');
    const elementos = Array.from(document.querySelectorAll('*'));
    const ordem = new Map(elementos.map((e, i) => [e, i]));
    const caminho = e => {
        const partes = [];
        for (let p = e; p && partes.length < 7; p = p.parentElement) {
            partes.unshift(papel(p) + ':' + ordem.get(p));
        }
        return partes.join(' > ');
    };
    const tabelas = elementos.filter(e => e.matches(seletor));
    const eventos = [];
    for (const e of elementos) {
        if (e.matches(seletor)) {
            if (!visivel(e)) continue;
            const dados = ler(e);
            const legenda = Array.from(e.children).find(c => c.localName === 'caption');
            eventos.push({
                tipo: 'tabela', ordem: ordem.get(e), caminho: caminho(e),
                tabela_pai: ordem.get(e.parentElement?.closest(seletor)) ?? null,
                legenda: legenda ? rotulo(legenda) : '', rotulo_aria: e.getAttribute('aria-label') || '',
                atributos: e.getAttributeNames().filter(n => n.startsWith('data-') || n.startsWith('aria-')),
                dados
            });
            continue;
        }
        if (e.closest(seletor) || e.matches('script,style,template,textarea,input,option,select,button,a,nav,header,footer')
            || e.closest('nav,header,footer,a,button,label,script,style,template,select')) continue;
        // Guarda os textos próximos às tabelas, inclusive em contêineres comuns e em cabeçalhos.
        // Concatenar os filhos inline preserva rótulos divididos entre spans.
        const semBlocos = !Array.from(e.children).some(c =>
            /^(article|aside|div|section|p|h[1-6]|li|ul|ol|main|table)$/i.test(c.localName) || c.matches(seletor));
        const temTextoProprio = Array.from(e.childNodes).some(n => n.nodeType === 3 && n.textContent.trim());
        const ehCabecalho = e.matches('h1,h2,h3,h4,h5,h6,[role="heading"],dt,legend,summary');
        if (!(ehCabecalho || (semBlocos && temTextoProprio)) || e.textContent.length > 600 || !visivel(e)) continue;
        const texto = rotulo(e);
        if (texto && texto.length <= 600) {
            eventos.push({tipo: 'rotulo', ordem: ordem.get(e), caminho: caminho(e), texto,
                          cabecalho: ehCabecalho,
                          atributos: e.getAttributeNames().filter(n => n.startsWith('data-') || n.startsWith('aria-'))});
        }
    }
    return {
        nativas: tabelas.filter(e => e.localName === 'table').length,
        aria: tabelas.filter(e => ['table','grid','treegrid'].includes(e.getAttribute('role'))).length,
        iframes: document.querySelectorAll('iframe,frame').length,
        ocupado: Array.from(document.querySelectorAll('[aria-busy="true"]')).some(visivel),
        prontidao: document.readyState, eventos
    };
}"""

CONHECIDOS = set("""
horário horários hora horário turno manhã tarde noite seg ter qua qui sex sáb sab dom
segunda terça quarta quinta sexta sábado domingo feira turma turmas curso cursos
disciplina disciplinas docente docentes professor professora professores componente
componentes curricular grade final grades finais aula aulas alocada alocadas alocado
alocados alocação carga horária nominal semanal semestre período letivo h ha ch
compõem total dia semana por de do da e em s d
""".split())
FAIXA = re.compile(r"\b\d{1,2}:\d{2}\s*(?:às|as|[-–—])\s*\d{1,2}:\d{2}\b", re.IGNORECASE)


def ler_dom_turmas(frame, leitor):
    return frame.evaluate(f"() => ({DOM_TURMAS})({leitor})")


def tabelas_visiveis(snapshot):
    return [e for e in snapshot["eventos"] if e["tipo"] == "tabela" and e["dados"]]


def mascara(texto):
    def linha(valor):
        if FAIXA.fullmatch(valor.strip()):
            return "<faixa>"
        valor = re.sub(r"\d+(?:[.,]\d+)?", "#", valor)
        valor = re.sub(r"[^\W\d_]+", lambda m: m[0] if m[0].casefold() in CONHECIDOS else "<texto>", valor)
        valor = re.sub(r"(?:<texto>\s+)+<texto>", "<texto>", valor)
        return valor[:140]
    return " /linha/ ".join(linha(l) for l in texto.splitlines()[:4])


def diagnosticar_turmas(snapshot):
    tabelas = tabelas_visiveis(snapshot)
    rotulos = [e for e in snapshot["eventos"] if e["tipo"] == "rotulo"]
    print(f"    DOM: {snapshot['nativas']} tabelas HTML e {snapshot['aria']} grades ARIA; "
          f"{len(tabelas)} tabelas visíveis com células; {snapshot['iframes']} frames filhos.")
    print(f"    Documento: {snapshot['prontidao']}; aria-busy: {'sim' if snapshot['ocupado'] else 'não'}.")
    print(f"    Rótulos externos às tabelas: {len(rotulos)}; "
          f"{sum(e['cabecalho'] for e in rotulos)} cabeçalhos semânticos.")
    formatos = Counter(
        (len(t["dados"]), tuple(len(l) for l in t["dados"][:4]), t["tabela_pai"] is not None)
        for t in tabelas
    )
    for (linhas, celulas, aninhada), n in formatos.most_common(8):
        print(f"      {n} tabela(s): {linhas} linhas, células iniciais {celulas}, "
              f"aninhada={'sim' if aninhada else 'não'}")
    por_assinatura = set()
    for n, tabela in enumerate(tabelas, 1):
        linhas = tabela["dados"]
        assinatura = (
            len(linhas), tuple(len(l) for l in linhas[:4]),
            tuple(mascara(c["texto"]) for linha in linhas[:3] for c in linha),
        )
        if len(por_assinatura) >= 8:
            break
        if assinatura in por_assinatura:
            continue
        por_assinatura.add(assinatura)
        print(f"    Tabela #{n}: {tabela['caminho']}")
        anteriores = [r for r in rotulos if r["ordem"] < tabela["ordem"]]
        if anteriores:
            print("      Rótulos anteriores: " + " | ".join(mascara(r["texto"]) for r in anteriores[-4:]))
        if tabela["legenda"] or tabela["rotulo_aria"]:
            print(f"      Legenda: {mascara(tabela['legenda'])}; ARIA: {mascara(tabela['rotulo_aria'])}")
        if tabela["atributos"]:
            print("      Atributos: " + ", ".join(tabela["atributos"]))
        amostras = list(range(min(3, len(linhas))))
        amostras += [i for i, linha in enumerate(linhas[3:], 3)
                     if sum(bool(c["texto"].strip()) for c in linha) >= 2][:3]
        for i in amostras:
            celulas = []
            for c in linhas[i][:12]:
                valor = mascara(c["texto"]) or "∅"
                if c["linhas"] != 1 or c["colunas"] != 1:
                    valor += f" [mescla {c['linhas']}×{c['colunas']}]"
                if c["legendas"] or c["dica"]:
                    valor += " [legenda]"
                celulas.append(valor)
            print(f"      Linha {i + 1}: " + " | ".join(celulas))
    if rotulos and not tabelas:
        print("    Primeiros rótulos: " + " | ".join(mascara(e["texto"]) for e in rotulos[:8]))
