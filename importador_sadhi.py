"""Captura assistida das tabelas do SADHI. Execute com Python 3 e Playwright."""
import json
import re
import sqlite3
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import Error, TimeoutError as PlaywrightTimeout, sync_playwright

from gerar_encaixes import GRADE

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
                for rotulo in ("Ver vínculos", "Ver Disponibilidade"):
                    nome = re.compile(rf"^{re.escape(rotulo)}$", re.IGNORECASE)
                    for papel in ("link", "button"):
                        total = frame.get_by_role(papel, name=nome).filter(visible=True).count()
                        print(f"    '{rotulo}' ({papel}): {total}")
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


def links_visiveis(contexto, rotulo):
    """Lê links explícitos de relatórios na lista que o operador abriu."""
    nome = re.compile(rf"^{re.escape(rotulo)}$", re.IGNORECASE)
    for pagina in contexto.pages:
        for frame in pagina.frames:
            origem = urlsplit(frame.url)
            if (origem.scheme, origem.netloc) != ("https", "lausana.ifrn.edu.br"):
                continue
            links = frame.get_by_role("link", name=nome).or_(
                frame.get_by_role("button", name=nome)
            ).and_(frame.locator("a[href]"))
            for link in links.filter(visible=True).all():
                item = link.evaluate("""a => {
                    const linha = a.closest('tr,[role="row"]');
                    const campos = 'td,th,[role="cell"],[role="gridcell"],[role="rowheader"]';
                    const celulas = linha ? Array.from(linha.cells || linha.querySelectorAll(campos)) : [];
                    return {url: a.href, celulas: celulas.map(c => c.innerText.trim())};
                }""", timeout=3000)
                destino = urlsplit(item["url"])
                if (destino.scheme, destino.netloc) == (origem.scheme, origem.netloc):
                    if destino._replace(fragment="") != origem._replace(fragment=""):
                        yield item


def abrir_relatorio(pagina, url):
    try:
        resposta = pagina.goto(url, wait_until="domcontentloaded", timeout=25000)
    except PlaywrightTimeout as erro:
        raise ValueError("A navegação não terminou em 25 segundos.") from erro
    origem = urlsplit(pagina.url)
    if (origem.scheme, origem.netloc) != ("https", "lausana.ifrn.edu.br"):
        raise ValueError("A página redirecionou para fora do SADHI. Verifique o login.")
    if resposta is None or not resposta.ok:
        status = f"HTTP {resposta.status}" if resposta else "sem resposta"
        raise ValueError(f"O relatório não abriu ({status}).")

def relatorio_disciplina(pagina, url, periodo, carga):
    abrir_relatorio(pagina, url)
    sadhi = ("https", "lausana.ifrn.edu.br")
    cabecalho = ["disciplina", "ch no módulo", "agrupamento", "módulo", "total"]
    limite = monotonic() + 12
    quadros = grades = 0
    relatorios = []
    while monotonic() < limite:
        quadros = grades = 0
        relatorios = []
        for frame in pagina.frames:
            endereco = urlsplit(frame.url)
            if (endereco.scheme, endereco.netloc) != sadhi:
                continue
            if frame.locator('input[type="password"]:visible').count():
                raise ValueError("O SADHI mostrou um formulário de login.")
            quadros += 1
            visiveis = frame.locator(GRADES)
            grades += visiveis.count()
            for candidata in visiveis.filter(has_text="CH no Módulo").all():
                dados = candidata.evaluate(LER, timeout=2000)
                if dados and [" ".join(c["texto"].casefold().split()) for c in dados[0]] == cabecalho:
                    relatorios.append(dados)
        if len(relatorios) > 1:
            raise ValueError("Há mais de uma tabela de disciplinas na página.")
        if relatorios:
            dados = relatorios[0]
            modulos = {linha[3]["texto"] for linha in dados[1:] if len(linha) in (4, 5)}
            if modulos == {periodo}:
                return dados
            if modulos:
                raise ValueError("As ofertas pertencem a outro período ou a vários módulos.")
        pagina.wait_for_timeout(300)
    if carga is None and quadros > 0 and grades == 0:
        return None
    if relatorios:
        raise ValueError("Tabela de disciplinas encontrada sem ofertas.")
    raise ValueError(
        f"Sem tabela de disciplinas reconhecida ({quadros} quadros SADHI, {grades} grades visíveis)."
    )


DIAS_DISPONIBILIDADE = [
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira",
]
STATUS_DISPONIBILIDADE = {"preferencial", "não preferencial"}
FAIXA_HORARIA = re.compile(
    r"(\d{1,2}:\d{2})\s*(?:às|as|[-–—])\s*(\d{1,2}:\d{2})", re.IGNORECASE
)


def dias_da_grade(textos):
    return [re.sub(r"\s*[-‑–—]\s*|\s+", "-", dia) for dia in textos]


def ler_disponibilidade(tabelas_do_relatorio):
    """Reconstrói os turnos mesmo quando os cabeçalhos são lidos primeiro."""
    cabecalhos = []
    faixas = []
    for dados in tabelas_do_relatorio:
        linhas = [
            (linha, [" ".join(c["texto"].casefold().split()) for c in linha])
            for linha in dados if linha
        ]
        titulos = [
            linha for linha, textos in linhas
            if len(textos) == 6 and dias_da_grade(textos[1:]) == DIAS_DISPONIBILIDADE
        ]
        if not titulos:
            continue
        cabecalhos.extend(titulos)
        for linha, textos in linhas:
            horario = FAIXA_HORARIA.fullmatch(textos[0])
            if horario is None:
                continue
            # Ignora células extras vazias sem deslocar os cinco status do SADHI.
            celulas = [
                (celula, texto)
                for celula, texto in zip(linha[1:], textos[1:])
                if texto
            ]
            if len(celulas) != len(DIAS_DISPONIBILIDADE):
                raise ValueError(
                    f"Faixa {textos[0]}: esperados cinco status, encontrados {len(celulas)}."
                )
            status_invalidos = [texto for _, texto in celulas if texto not in STATUS_DISPONIBILIDADE]
            if status_invalidos:
                raise ValueError(f"Faixa {textos[0]}: status desconhecido {status_invalidos[0]!r}.")
            inicio, fim = (hora.zfill(5) for hora in horario.groups())
            faixas.append((inicio, fim, [linha[0], *(celula for celula, _ in celulas)]))

    if len(cabecalhos) != len(GRADE) or len(faixas) != sum(map(len, GRADE.values())):
        return None
    faixas.sort(key=lambda item: item[0])
    dados = []
    diferencas = []
    fim_anterior = ""
    posicao = 0
    for (turno, horarios), cabecalho in zip(GRADE.items(), cabecalhos):
        dados.append(cabecalho)
        for inicio_local, fim_local in horarios:
            inicio, fim, linha = faixas[posicao]
            posicao += 1
            if not (fim_anterior <= inicio < fim <= "23:59"):
                raise ValueError(f"Faixa sobreposta ou inválida: {inicio} às {fim}.")
            fim_anterior = fim
            if (inicio, fim) != (inicio_local, fim_local):
                diferencas.append(
                    f"{turno}: SADHI {inicio}–{fim}, grade local {inicio_local}–{fim_local}"
                )
            dados.append(linha)
    return dados, diferencas


def relatorio_disponibilidade(pagina, url):
    abrir_relatorio(pagina, url)
    limite = monotonic() + 12
    tabelas_do_relatorio = []
    while monotonic() < limite:
        tabelas_do_relatorio = []
        for frame in pagina.frames:
            endereco = urlsplit(frame.url)
            if (endereco.scheme, endereco.netloc) != ("https", "lausana.ifrn.edu.br"):
                continue
            if frame.locator('input[type="password"]:visible').count():
                raise ValueError("O SADHI mostrou um formulário de login.")
            candidatas = frame.locator(GRADES)
            tabelas_do_relatorio.extend(
                candidata.evaluate(LER, timeout=2000) for candidata in candidatas.all()
            )
        disponibilidade = ler_disponibilidade(tabelas_do_relatorio)
        if disponibilidade is not None:
            return disponibilidade
        pagina.wait_for_timeout(300)
    linhas = [linha for dados in tabelas_do_relatorio for linha in dados if linha]
    faixas = [
        linha for linha in linhas
        if FAIXA_HORARIA.fullmatch(" ".join(linha[0]["texto"].split()))
    ]
    cabecalhos = sum(
        len(linha) == 6 and dias_da_grade(
            [" ".join(c["texto"].casefold().split()) for c in linha[1:]]
        ) == DIAS_DISPONIBILIDADE
        for linha in linhas
    )
    raise ValueError(
        "Grade de disponibilidade não reconhecida em Ver Disponibilidade "
        f"({len(tabelas_do_relatorio)} grades visíveis, {cabecalhos} cabeçalhos "
        f"com dias reconhecidos, {len(faixas)} faixas horárias reconhecidas)."
    )


def capturar_lote(contexto, banco, tipo="disciplinas"):
    rotulo = "Ver Disponibilidade" if tipo == "disponibilidade" else "Ver vínculos"
    links = list(links_visiveis(contexto, rotulo))
    if not links or any(not link["celulas"] for link in links):
        print(f"O lote precisa de um link direto '{rotulo}' em cada linha da lista.")
        print("Se há um botão único ou os links aparecem após selecionar o docente, descreva esse fluxo.")
        return
    print("Colunas da primeira linha da lista:")
    for numero, texto in enumerate(links[0]["celulas"], 1):
        print(f"  {numero}. {texto}")
    coluna = input("Coluna com o nome do docente (Enter cancela): ").strip()
    if not coluna.isdecimal() or int(coluna) < 1:
        return
    indice = int(coluna) - 1
    docentes = {}
    destinos = set()
    for link in links:
        celulas = link["celulas"]
        if indice >= len(celulas) or not celulas[indice]:
            print("Coluna de docente ausente ou vazia em uma linha. Lote cancelado.")
            return
        docente = celulas[indice]
        if docente in docentes or link["url"] in destinos:
            print("Há nomes ou destinos repetidos na lista. Lote cancelado.")
            return
        cargas = [c for c in celulas if re.fullmatch(r"\d+(?:[.,]\d+)?\s*h/a", c, re.IGNORECASE)]
        carga = cargas[0] if len(cargas) == 1 else None
        docentes[docente] = (link["url"], carga)
        destinos.add(link["url"])
    print(f"{len(docentes)} docentes com link direto na lista aberta ({tipo}):")
    for docente, (_, carga) in docentes.items():
        print(f"  {docente}: {carga or 'carga não identificada na lista'}")
    periodo = input("Período das ofertas (Enter cancela): ").strip()
    if not periodo or input("Capturar os relatórios listados? [s/N] ").strip().lower() != "s":
        return
    pagina = contexto.new_page()
    novas = []
    existentes = 0
    pendentes = []
    sem_carga = []
    nao_tentadas = 0
    try:
        for docente, (url, carga) in docentes.items():
            chave = (docente, periodo, tipo, "")
            if banco.execute(
                "SELECT 1 FROM capturas WHERE docente=? AND periodo=? AND tipo=? AND secao=?",
                chave,
            ).fetchone():
                existentes += 1
                continue
            if (
                tipo == "disciplinas" and carga
                and re.fullmatch(r"0+(?:[.,]0+)?\s*h/a", carga, re.IGNORECASE)
            ):
                sem_carga.append((docente, "0 h/a na lista do SADHI"))
                continue
            try:
                if tipo == "disponibilidade":
                    dados, diferencas = relatorio_disponibilidade(pagina, url)
                    for diferenca in diferencas:
                        print(f"  {docente}: {diferenca}.")
                else:
                    dados = relatorio_disciplina(pagina, url, periodo, carga)
            except (Error, ValueError) as erro:
                motivo = str(erro) if isinstance(erro, ValueError) else "o navegador não concluiu a leitura do relatório"
                pendentes.append((docente, carga, motivo))
                if tipo == "disponibilidade" and not novas and len(pendentes) == 3:
                    nao_tentadas = len(docentes) - existentes - len(pendentes)
                    break
                continue
            if dados is None:
                sem_carga.append((docente, "sem carga informada e sem tabela de vínculos"))
                continue
            print(f"  {docente}: {len(dados)} linhas reconhecidas.")
            novas.append((*chave, json.dumps(dados, ensure_ascii=False)))
    finally:
        pagina.close()

    print(
        f"{len(novas)} capturas novas, {existentes} já existentes, "
        f"{len(sem_carga)} sem aulas no período, {len(pendentes)} pendências."
    )
    if nao_tentadas:
        print(f"{nao_tentadas} restantes sem tentativa após três falhas iniciais de disponibilidade.")
    for docente, motivo in sem_carga:
        print(f"  {docente}: {motivo}.")
    for docente, carga, motivo in pendentes:
        print(f"  {docente} ({carga or 'carga desconhecida'}): {motivo}")
    if novas and input("Salvar as capturas novas? [s/N] ").strip().lower() == "s":
        with banco:
            banco.executemany("INSERT OR IGNORE INTO capturas VALUES (?,?,?,?,?)", novas)
        print(f"Lote salvo em {BANCO}.")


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
            comando = input("Enter para ler tabelas, i para inspecionar, b para disciplinas, v para disponibilidade ou q para sair: ").strip().lower()
            if comando == "q":
                break
            try:
                if comando == "i":
                    inspecionar_navegacao(contexto)
                elif comando == "b":
                    capturar_lote(contexto, banco)
                elif comando == "v":
                    capturar_lote(contexto, banco, tipo="disponibilidade")
                elif not comando:
                    capturar(contexto, banco)
            except Error:
                print("A página mudou ou foi fechada. Reabra a tabela e tente novamente.")
        navegador.close()


if __name__ == "__main__":
    main()
