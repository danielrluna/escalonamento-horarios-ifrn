"""Captura assistida das tabelas do SADHI. Execute com Python 3 e Playwright."""
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

SITE = "https://lausana.ifrn.edu.br/sadhi/"
BANCO = Path("capturas_sadhi.sqlite").resolve()

# Preserva células mescladas e os sinais usados em grades visuais.
LER = """t => Array.from(t.rows).filter(r => r.getClientRects().length).map(r =>
    Array.from(r.cells).map(c => ({
        texto: c.innerText.trim(), linhas: c.rowSpan, colunas: c.colSpan,
        fundo: getComputedStyle(c).backgroundColor,
        marcas: Array.from(c.querySelectorAll('input[type=checkbox],input[type=radio]'))
            .map(e => e.checked),
        legendas: Array.from(c.querySelectorAll('[title],[aria-label],img[alt]'))
            .map(e => e.title || e.getAttribute('aria-label') || e.alt).filter(Boolean),
        dica: c.title
    })))"""


def tabelas(contexto):
    resultado = []
    for pagina in contexto.pages:
        for frame in pagina.frames:
            url = urlsplit(frame.url)
            if (url.scheme, url.netloc) != ("https", "lausana.ifrn.edu.br"):
                continue
            if not (url.path.rstrip("/") + "/").startswith("/sadhi/"):
                continue
            for tabela in frame.locator("table:visible").all():
                dados = tabela.evaluate(LER)
                if dados:
                    resultado.append(dados)
    return resultado


def capturar(contexto, banco):
    opcoes = tabelas(contexto)
    if not opcoes:
        print("Nenhuma tabela HTML visível. Abra o relatório e aguarde o carregamento.")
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
        print("Faça login no navegador e abra a tabela desejada.")
        while navegador.is_connected() and contexto.pages:
            if input("Enter para ler as tabelas abertas ou q para sair: ").strip().lower() == "q":
                break
            try:
                capturar(contexto, banco)
            except Error:
                print("A página mudou ou foi fechada. Reabra a tabela e tente novamente.")
        navegador.close()


if __name__ == "__main__":
    main()
