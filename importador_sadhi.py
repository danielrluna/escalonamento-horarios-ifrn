"""Captura assistida das tabelas do SADHI. Execute com Python 3 e Playwright."""
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

SITE = "https://lausana.ifrn.edu.br/sadhi/"
BANCO = Path("capturas_sadhi.sqlite").resolve()

# Preserva o formato de captura usado no banco, inclusive para grades ARIA.
LER = """t => {
    const grade = 'table,[role="table"],[role="grid"],[role="treegrid"]';
    const celula = 'th,td,[role="cell"],[role="gridcell"],[role="columnheader"],[role="rowheader"]';
    const visivel = e => e.getClientRects().length && getComputedStyle(e).visibility === 'visible';
    const linhas = t.rows || t.querySelectorAll('[role="row"]');
    return Array.from(linhas)
        .filter(r => visivel(r) && r.closest(grade) === t)
        .map(r => Array.from(r.cells || r.querySelectorAll(celula))
            .filter(c => visivel(c) && c.closest('tr,[role="row"]') === r)
            .map(c => ({
                texto: c.innerText.trim(),
                linhas: c.rowSpan ?? (Number(c.getAttribute('aria-rowspan')) || 1),
                colunas: c.colSpan ?? (Number(c.getAttribute('aria-colspan')) || 1),
                fundo: getComputedStyle(c).backgroundColor,
                marcas: Array.from(c.querySelectorAll('input[type=checkbox],input[type=radio]'))
                    .map(e => e.checked),
                legendas: Array.from(c.querySelectorAll('[title],[aria-label],img[alt]'))
                    .map(e => e.title || e.getAttribute('aria-label') || e.alt).filter(Boolean),
                dica: c.title
            })))
        .filter(linha => linha.length);
}"""
GRADES = 'table:visible,[role="table"]:visible,[role="grid"]:visible,[role="treegrid"]:visible'


def tabelas(contexto):
    resultado = []
    diagnostico = []
    for aba, pagina in enumerate(contexto.pages, 1):
        for quadro, frame in enumerate(pagina.frames, 1):
            url = urlsplit(frame.url)
            prefixo = f"Aba {aba}, quadro {quadro}"
            if (url.scheme, url.netloc) != ("https", "lausana.ifrn.edu.br"):
                diagnostico.append(f"{prefixo}: fora do domínio SADHI ou quadro sem URL própria.")
                continue
            try:
                if frame.locator('input[type="password"]:visible').count():
                    diagnostico.append(f"{prefixo}: formulário de login visível.")
                    continue

                candidatos = frame.locator(GRADES).all()
                tabelas_lidas = 0
                for tabela in candidatos:
                    dados = tabela.evaluate(LER, timeout=3000)
                    if dados:
                        resultado.append(dados)
                        tabelas_lidas += 1
                nativos = frame.locator("table").count()
                linhas_aria = frame.locator('[role="row"]:visible').count()
                objetos = frame.locator("canvas:visible, embed:visible, object:visible").count()
                diagnostico.append(
                    f"{prefixo}: {nativos} tabelas HTML, {len(candidatos)} grades visíveis, "
                    f"{linhas_aria} linhas ARIA visíveis, {objetos} objetos (canvas/embed/object), "
                    f"{tabelas_lidas} grades com células legíveis."
                )
            except Error:
                diagnostico.append(f"{prefixo}: mudou ou foi fechado durante a leitura.")
    return resultado, diagnostico


def inspecionar_navegacao(contexto):
    print("Diagnóstico de navegação do SADHI")
    encontrou = False
    for aba, pagina in enumerate(contexto.pages, 1):
        for quadro, frame in enumerate(pagina.frames, 1):
            url = urlsplit(frame.url)
            if (url.scheme, url.netloc) != ("https", "lausana.ifrn.edu.br"):
                continue
            prefixo = f"Aba {aba}, quadro {quadro}"
            try:
                if frame.locator('input[type="password"]:visible').count():
                    continue
                encontrou = True
                seletores = frame.locator(
                    'select:visible,[role="combobox"]:visible,[role="listbox"]:visible'
                )
                detalhes = seletores.evaluate_all("""elementos => elementos.map(e => ({
                    tag: e.localName,
                    role: e.getAttribute('role'),
                    opcoes: e.options ? e.options.length : e.querySelectorAll('[role="option"]').length
                }))""")
                print(f"  {prefixo}: {len(detalhes)} controles de seleção.")
                for i, item in enumerate(detalhes, 1):
                    tipo = item["role"] or item["tag"]
                    print(f"    {i}. {tipo}: {item['opcoes']} opções no HTML.")
                for rotulo, seletor in (
                    ("campos de busca", 'input[type="search"]:visible,[role="searchbox"]:visible'),
                    ("links", "a[href]:visible"),
                    ("botões", 'button:visible,[role="button"]:visible,input[type="submit"]:visible'),
                    ("controles de próxima página", 'a[rel="next"]:visible,[aria-label*="próxim" i]:visible'),
                ):
                    print(f"    {rotulo}: {frame.locator(seletor).count()}")
            except Error:
                print(f"  {prefixo}: mudou ou foi fechado durante a inspeção.")
    if not encontrou:
        print("  Abra a lista de docentes em uma aba do SADHI após o login.")


def capturar(contexto, banco):
    opcoes, diagnostico = tabelas(contexto)
    if not opcoes:
        print("Nenhuma grade legível encontrada. Abra o relatório e aguarde o carregamento.")
        print("Diagnóstico da captura (apenas contagens da estrutura):")
        for linha in diagnostico:
            print(f"  {linha}")
        return
    for i, dados in enumerate(opcoes, 1):
        amostra = " | ".join(c["texto"] for linha in dados[:2] for c in linha)
        print(f"{i}. {len(dados)} linhas — {amostra[:160]}")
    escolha = input("Número da tabela (Enter cancela): ").strip()
    if not escolha.isdecimal() or not 1 <= int(escolha) <= len(opcoes):
        return
    dados = opcoes[int(escolha) - 1]
    for linha in dados:
        print(" | ".join(c["texto"] or str(c["marcas"] or c["legendas"] or c["fundo"]) for c in linha))
    docente = input("Docente conforme o SADHI: ").strip()
    periodo = input("Período letivo (ex. 2027.1): ").strip()
    tipo = input("Tipo [d]isciplinas ou [h]orários de disponibilidade: ").strip().lower()
    if not docente or not periodo or tipo not in ("d", "h"):
        print("Captura cancelada. Informe os três campos.")
        return
    secao = input("Seção ou página (Enter para tabela única): ").strip()
    chave = (docente, periodo, {"d": "disciplinas", "h": "disponibilidade"}[tipo], secao)
    anterior = banco.execute("SELECT dados FROM capturas WHERE docente=? AND periodo=? AND tipo=? AND secao=?", chave).fetchone()
    payload = json.dumps(dados, ensure_ascii=False)
    if anterior and anterior[0] == payload:
        print("Essa captura já está salva.")
        return
    acao = "Substituir a captura anterior" if anterior else "Salvar a captura"
    if input(f"{acao} de {docente} ({periodo})? [s/N] ").strip().lower() == "s":
        with banco:
            banco.execute("INSERT OR REPLACE INTO capturas VALUES (?,?,?,?,?)", (*chave, payload))
        print(f"Salvo em {BANCO}")


def main():
    with sqlite3.connect(BANCO) as banco, sync_playwright() as pw:
        banco.execute("""CREATE TABLE IF NOT EXISTS capturas (
            docente TEXT, periodo TEXT, tipo TEXT, secao TEXT, dados TEXT,
            PRIMARY KEY(docente, periodo, tipo, secao))""")
        navegador = pw.chromium.launch(headless=False)
        contexto = navegador.new_context()
        pagina = contexto.new_page()
        try:
            pagina.goto(SITE, wait_until="domcontentloaded")
        except Error:
            print("A abertura demorou ou falhou. Verifique a aba e tente recarregá-la.")
        print("Importador SADHI — leitura de tabelas HTML e grades ARIA")
        print("Faça login no navegador e abra a tabela desejada.")
        while navegador.is_connected() and contexto.pages:
            comando = input("Enter para ler tabelas, i para inspecionar ou q para sair: ").strip().lower()
            if comando == "q":
                break
            try:
                if comando == "i":
                    inspecionar_navegacao(contexto)
                elif not comando:
                    capturar(contexto, banco)
            except Error:
                print("A página mudou ou foi fechada. Reabra a tabela e tente novamente.")
        navegador.close()


if __name__ == "__main__":
    main()
