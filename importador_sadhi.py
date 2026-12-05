"""Captura assistida das tabelas do SADHI. Execute com Python 3 e Playwright."""
import argparse
import csv
import json
import re
import sqlite3
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.sync_api import Error, TimeoutError as PlaywrightTimeout, sync_playwright

from gerar_encaixes import GRADE
from grade_coletiva import agrupar, diagnosticar, ler_quadro, pode_ler
from grade_turma_sadhi import diagnosticar_turmas, ler_dom_turmas, tabelas_visiveis
from historico_docentes import (
    BANCO_HISTORICO, FAIXA_HORARIA, STATUS_DISPONIBILIDADE, conferir_faixas, conectar,
    gravar_captura, gravar_pagina_turmas, id_provisorio, indice_semestre, janela_historica, ler_grade_final, limites_faixa,
    normalizar_dia, reconciliar_identidade, texto, validar_grade_final,
)

from navegacao_historica import (
    CHAVES_ID, LER_CONTEXTO, LER_IDENTIDADE, chave as chave_metadado, evidencias_ids, identidades, nomes, normalizar_id, selecionar_id, semestres,
)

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


def tabelas(contexto, com_origem=False, paginas=None):
    resultado = []
    diagnostico = []
    for aba, pagina in enumerate(contexto.pages if paginas is None else paginas, 1):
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
                        origem = url._replace(query="", fragment="").geturl()
                        resultado.append((origem, prefixo, dados, frame) if com_origem else dados)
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
                rotulos_de_relatorio = {
                    " ".join(rotulo.split()) for rotulo in frame.locator(
                        'a[href]:visible,button:visible,[role="button"]:visible'
                    ).all_inner_texts()
                    if re.search(r"grade|horário|disponibilidade", rotulo, re.IGNORECASE)
                    and len(rotulo.strip()) <= 90
                }
                if rotulos_de_relatorio:
                    print("    Rótulos de relatórios visíveis: " + " | ".join(sorted(rotulos_de_relatorio)[:12]))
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


def inspecionar_ids_disponibilidade(contexto):
    links = list(links_visiveis(contexto, "Ver Disponibilidade", historico=True))
    if not links:
        return
    print(f"Possíveis identificadores em {len(links)} links de disponibilidade:")
    amostras = {}
    for i, item in enumerate(links):
        for origem, campo, valor in evidencias_ids(item):
            amostras.setdefault((origem, campo), {})[i] = valor
    for (origem, campo), valores in sorted(amostras.items()):
        distintos = len(set(valores.values()))
        if origem == "href" and distintos == 1 and all(v.isalpha() for v in valores.values()):
            continue
        semantica = campo.partition("(")[2].rstrip(")") if origem == "coluna" else campo
        indicio = "rótulo de docente" if chave_metadado(semantica) in CHAVES_ID else "sentido não confirmado"
        print(f"  {origem} · {campo}: {len(valores)}/{len(links)} linhas, "
              f"{distintos} valores distintos ({indicio}).")
    if not amostras:
        print("  Nenhum candidato identificado nas fontes inspecionadas.")
    print("  Compare o mesmo docente em semestres distintos e confira o campo no cadastro.")
    print("  Um valor único por link também pode identificar apenas o relatório do semestre.")


def links_visiveis(contexto, rotulo, historico=False):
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
            selecionados = links.filter(visible=True).all()
            metadata = metadados_quadro(frame) if historico and selecionados else None
            for link in selecionados:
                item = link.evaluate(LER_IDENTIDADE if historico else """a => {
                    const linha = a.closest('tr,[role="row"]');
                    const campos = 'td,th,[role="cell"],[role="gridcell"],[role="rowheader"]';
                    const celulas = linha ? Array.from(linha.cells || linha.querySelectorAll(campos)) : [];
                    return {url: a.href, celulas: celulas.map(c => c.innerText.trim())};
                }""", timeout=3000)
                destino = urlsplit(item["url"])
                if (destino.scheme, destino.netloc) == (origem.scheme, origem.netloc):
                    if destino._replace(fragment="") != origem._replace(fragment=""):
                        if historico:
                            item["contexto"] = metadata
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


class FalhaDisponibilidade(ValueError):
    def __init__(self, mensagem, dados):
        super().__init__(mensagem)
        self.dados = dados


def relatorio_disponibilidade(pagina, url, ler=ler_disponibilidade):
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
        disponibilidade = ler(tabelas_do_relatorio)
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
    raise FalhaDisponibilidade(
        "Grade de disponibilidade não reconhecida em Ver Disponibilidade "
        f"({len(tabelas_do_relatorio)} grades visíveis, {cabecalhos} cabeçalhos "
        f"com dias reconhecidos, {len(faixas)} faixas horárias reconhecidas).", tabelas_do_relatorio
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


def ler_disponibilidade_historica(tabelas_selecionadas):
    """Usa os cabeçalhos e as faixas do relatório, sem a grade do semestre atual."""
    faixas = []
    for tabela in tabelas_selecionadas:
        dias = ()
        for linha in tabela:
            textos = [texto(c["texto"]) for c in linha]
            if len(textos) > 1:
                try:
                    cabecalho = tuple(map(normalizar_dia, textos[1:]))
                except ValueError:
                    cabecalho = ()
                if cabecalho and len(set(cabecalho)) == len(cabecalho):
                    dias = cabecalho
                    continue
            if not dias or not FAIXA_HORARIA.fullmatch(textos[0]):
                continue
            inicio, fim = limites_faixa(textos[0])
            valores = textos[1:]
            if len(valores) != len(dias):
                # A estrutura conhecida às vezes tem células extras vazias.
                sem_vazios = [valor for valor in valores if valor]
                if len(sem_vazios) == len(dias):
                    valores = sem_vazios
                else:
                    raise ValueError("Quantidade de células divergente do cabeçalho de dias.")
            for dia, valor in zip(dias, valores):
                if valor and valor not in STATUS_DISPONIBILIDADE:
                    raise ValueError(f"Rótulo de disponibilidade desconhecido: {valor!r}.")
                faixas.append(dict(
                    dia=dia, faixa_original=linha[0]["texto"], inicio=inicio, fim=fim,
                    disponibilidade=valor or None,
                ))
    conferir_faixas(faixas)
    if not any(f["disponibilidade"] for f in faixas):
        raise ValueError("Nenhuma preferência declarada reconhecida nas tabelas selecionadas.")
    return faixas


def selecionar_tabelas_historicas(contexto):
    opcoes, diagnostico = tabelas(contexto, com_origem=True)
    if not opcoes:
        print("\n".join(diagnostico))
        return None
    for i, (origem, quadro, tabela, _) in enumerate(opcoes, 1):
        amostra = " | ".join(c["texto"] for c in tabela[0])
        print(f"{i}. {quadro} · {origem} · {len(tabela)} linhas · {amostra[:160]}")
    while True:
        selecao = input("Número(s) da(s) tabela(s), separados por espaço (q cancela): ").strip().lower().split()
        if selecao == ["q"]:
            raise ValueError("Seleção cancelada.")
        if not selecao and len(opcoes) == 1:
            selecao = ["1"]
        if selecao and all(i.isdecimal() and 1 <= int(i) <= len(opcoes) for i in selecao):
            break
        print("Seleção inválida. Informe os números exibidos.")
    escolhidas = [opcoes[i - 1] for i in dict.fromkeys(map(int, selecao))]
    if len({(origem, quadro) for origem, quadro, _, _ in escolhidas}) != 1:
        raise ValueError("Selecione tabelas do mesmo quadro do navegador.")
    origem, _, _, frame = escolhidas[0]
    dados = [tabela for _, _, tabela, _ in escolhidas]
    for tabela in dados:
        for linha in tabela:
            print(" | ".join(c["texto"] for c in linha))
        print()
    return origem, dados, metadados_quadro(frame)


def metadados_quadro(frame):
    dados = frame.evaluate(LER_CONTEXTO)
    dados["celulas"] = []
    return dados


def escolher_semestre(detectados, periodos):
    if len(detectados) > 1:
        raise ValueError("Há semestres divergentes na página. Abra apenas o relatório do período desejado.")
    if detectados:
        semestre = next(iter(detectados))
        print(f"Semestre identificado: {semestre}.")
    elif len(periodos) == 1:
        semestre = periodos[0]
        print(f"Semestre da sessão: {semestre}.")
    else:
        semestre = escolher_opcao(f"Semestre do relatório ({', '.join(periodos)}): ",
                                   {p: p for p in periodos})
        if semestre is None:
            raise ValueError("Seleção de semestre cancelada.")
    if semestre not in periodos:
        raise ValueError("O semestre detectado ou informado está fora da seleção desta sessão.")
    return semestre


def escolher_nome(candidatos):
    return next(iter(candidatos)) if len(candidatos) == 1 else None


def capturar_historico(contexto, banco, periodos):
    tipo = escolher_opcao("[d]isponibilidade ou [g]rade final adotada (Enter cancela): ",
                           {"d": "disponibilidade", "g": "grade_final"})
    if not tipo:
        return
    modo = escolher_opcao("[t]abela, [a]usência explícita, [f]alha ou [q] cancelar [t]: ",
                           {"t": "t", "a": "a", "f": "f", "q": None}, "t")
    if modo is None:
        return
    metadata = None
    faixas = []
    observacao = ""
    dados = []
    origem = SITE
    if modo == "t":
        try:
            selecao = selecionar_tabelas_historicas(contexto)
            if selecao is None:
                modo = "f"
                observacao = "Nenhuma tabela legível no relatório."
            else:
                origem, dados, metadata = selecao
        except Error:
            modo = "f"
            observacao = "O navegador não concluiu a leitura."
            print(observacao)
        if modo == "t" and tipo == "grade_final":
            estado = "pendente"
        elif modo == "t":
            try:
                faixas = ler_disponibilidade_historica(dados)
                incompleta = any(f["disponibilidade"] is None for f in faixas)
                if not incompleta:
                    incompleta = input(
                        "O relatório exibiu todos os turnos e faixas do semestre? [s/N] "
                    ).strip().lower() != "s"
                estado = "parcial" if incompleta else "validada"
                if not incompleta:
                    observacao = "Perfil estrutural conferido pelo operador."
            except ValueError as erro:
                estado, observacao = "falha", str(erro)
                print(f"Falha de interpretação: {erro}")
    if modo in ("a", "f"):
        estado = "falha" if modo == "f" else (
            "sem_aulas" if tipo == "grade_final" else "sem_disponibilidade"
        )
        if not observacao:
            observacao = input("Transcreva a mensagem do SADHI ou descreva a falha: ").strip()
        if not observacao:
            raise ValueError("Informe a evidência da ausência ou o motivo da falha.")
        pagina = contexto.pages[-1]
        url = urlsplit(pagina.url)
        if (url.scheme, url.netloc) == ("https", "lausana.ifrn.edu.br"):
            origem = url._replace(query="", fragment="").geturl()
            metadata = metadados_quadro(pagina.main_frame)
    semestre = escolher_semestre(semestres(metadata) if metadata else set(), periodos)
    docente_id = id_do_historico(banco, identidades(metadata)) if metadata else None
    if docente_id is None:
        docente_id = normalizar_id(input("ID do docente (aceita só o número, Enter cancela): "))
    if not docente_id:
        raise ValueError("Captura cancelada por falta de identificador válido.")
    docente = escolher_nome(nomes(metadata)) if metadata else None
    if not docente:
        anterior = banco.execute(
            "SELECT docente FROM capturas WHERE docente_id=? ORDER BY id DESC LIMIT 1", (docente_id,)
        ).fetchone()
        docente = anterior["docente"] if anterior else input("Nome exibido no SADHI: ").strip()
    if not docente:
        raise ValueError("Captura cancelada por falta de nome.")
    print(f"{docente} · {docente_id} · {semestre} · {tipo}: {estado}.")
    if tipo == "grade_final" and estado in ("pendente", "sem_aulas"):
        print("Confirme que o relatório é a grade oficial efetivamente adotada no semestre.")
    anterior = banco.execute(
        "SELECT id, estado FROM capturas_vigentes WHERE docente_id=? AND semestre=? AND tipo=?",
        (docente_id, semestre, tipo),
    ).fetchone()
    if anterior:
        print(f"Captura anterior: {anterior['id']} ({anterior['estado']}).")
    if input("Registrar a captura ou revisão acima? [s/N] ").strip().lower() == "s":
        captura_id, nova = gravar_captura(
            banco, docente_id, docente, semestre, tipo, estado, origem, observacao, dados, faixas
        )
        print(f"Captura {captura_id} " + ("registrada." if nova else "já registrada."))


def id_do_historico(banco, candidatos):
    """Mantém o identificador já usado quando a página expõe mais de um cadastro."""
    existentes = {
        valor for valor in candidatos if banco.execute(
            "SELECT 1 FROM capturas WHERE docente_id=? LIMIT 1", (valor,)
        ).fetchone()
    }
    if len(existentes) > 1:
        return None
    return next(iter(existentes)) if existentes else selecionar_id(candidatos)


def escolher_opcao(pergunta, opcoes, padrao=None):
    while True:
        escolha = input(pergunta).strip().lower()
        if not escolha:
            return padrao
        if escolha in opcoes:
            return opcoes[escolha]
        print("Opção inválida. Escolha uma das opções indicadas.")


def coluna_da_lista(pergunta, links):
    celulas = next((item["celulas"] for item in links if item["celulas"]), [])
    for i, valor in enumerate(celulas, 1):
        print(f"  {i}. {valor}")
    return escolher_opcao(pergunta, {str(i + 1): i for i in range(len(celulas))})


def pessoas_do_lote(links, semestre):
    coluna_nome = None
    if any(not escolher_nome(nomes(item)) for item in links) and any(i["celulas"] for i in links):
        coluna_nome = coluna_da_lista(
            "Coluna do nome (Enter usa os nomes detectados e mantém os demais para revisão): ", links
        )
    for item in links:
        docente = escolher_nome(nomes(item, coluna_nome)) or "Nome pendente"
        candidato = selecionar_id(identidades(item))
        yield item, id_provisorio(semestre, item["url"]), docente, candidato


def assinatura_grade(tabela):
    """Usa o primeiro cabeçalho observado no piloto, com sua geometria."""
    return tuple((texto(c["texto"]), c["linhas"], c["colunas"]) for c in tabela[0])


def referencia_de_grade(banco, semestre):
    amostras = banco.execute(
        """SELECT id, docente, dados_json FROM capturas_vigentes
           WHERE semestre=? AND tipo='grade_final' AND estado='validada' ORDER BY id""",
        (semestre,),
    ).fetchall()
    if not amostras:
        raise ValueError("Valide primeiro uma grade manual deste semestre para usar como referência do lote.")
    if len(amostras) == 1:
        amostra = amostras[0]
    else:
        print("Referências de grade final conferidas:")
        for r in amostras:
            print(f"  {r['id']}. {r['docente']}")
        amostra = escolher_opcao(f"ID da captura de referência [{amostras[0]['id']}]: ",
                                  {str(r["id"]): r for r in amostras}, amostras[0])
    return Counter(assinatura_grade(t) for t in json.loads(amostra["dados_json"]))


def referencias_de_disponibilidade(banco, semestre):
    perfis = {}
    for r in banco.execute(
        """SELECT f.captura_id, f.dia, f.inicio, f.fim
           FROM capturas_vigentes c JOIN faixas f ON c.id=f.captura_id
           WHERE c.semestre=? AND c.tipo='disponibilidade' AND c.estado='validada'
             AND c.observacao='Perfil estrutural conferido pelo operador.'""",
        (semestre,),
    ):
        perfis.setdefault(r["captura_id"], set()).add((r["dia"], r["inicio"], r["fim"]))
    return list(perfis.values())


def conferir_contexto_relatorio(metadata, item, semestre):
    periodos = semestres(metadata)
    if periodos and periodos != {semestre}:
        raise ValueError("O relatório exibiu semestre diferente ou ambíguo.")
    esperado = identidades(item)
    detectado = identidades(metadata)
    tipos_comuns = {i.split(":")[0] for i in esperado} & {i.split(":")[0] for i in detectado}
    if any({i for i in esperado if i.startswith(p + ":")} !=
           {i for i in detectado if i.startswith(p + ":")} for p in tipos_comuns):
        raise ValueError("O relatório exibiu outro identificador de docente.")


def disponibilidade_completa(dados, faixas, referencia):
    if not all(f["disponibilidade"] for f in faixas):
        return False
    posicoes = {(f["dia"], f["inicio"], f["fim"]) for f in faixas}
    if referencia:
        return posicoes in referencia
    # O leitor já usado em produção valida a estrutura de 80 posições.
    # As horas históricas são lidas das células do SADHI e não são substituídas por GRADE.
    return ler_disponibilidade(dados) is not None


def ler_disponibilidade_do_lote(pagina, item, semestre, referencia):
    interpretada = None
    erro_estrutura = None

    def ler(dados):
        nonlocal interpretada, erro_estrutura
        interpretada = None
        try:
            faixas = ler_disponibilidade_historica(dados)
            completa = disponibilidade_completa(dados, faixas, referencia)
        except ValueError as erro:
            erro_estrutura = str(erro)
            return None
        interpretada = (dados, faixas)
        return interpretada if completa else None

    try:
        dados, faixas = relatorio_disponibilidade(pagina, item["url"], ler=ler)
        estado, motivo = "validada", ""
    except FalhaDisponibilidade as erro:
        if interpretada:
            dados, faixas = interpretada
            estado, motivo = "parcial", "A grade não cobre todas as posições esperadas com rótulo reconhecido."
        else:
            dados, faixas = erro.dados, []
            estado, motivo = "falha", erro_estrutura or str(erro)
    try:
        conferir_contexto_relatorio(metadados_quadro(pagina.main_frame), item, semestre)
    except ValueError as erro:
        estado, faixas, motivo = "falha", [], str(erro)
    origem = urlsplit(pagina.url)._replace(query="", fragment="").geturl()
    return estado, origem, dados, faixas, motivo


def ler_relatorio_historico(contexto, pagina, item, semestre, tipo, referencia):
    if tipo == "disponibilidade":
        return ler_disponibilidade_do_lote(pagina, item, semestre, referencia)
    abrir_relatorio(pagina, item["url"])
    limite = monotonic() + 12
    vistos = []
    while monotonic() < limite:
        for frame in pagina.frames:
            url = urlsplit(frame.url)
            if (url.scheme, url.netloc) == ("https", "lausana.ifrn.edu.br"):
                if frame.locator('input[type="password"]:visible').count():
                    raise ValueError("O SADHI mostrou um formulário de login.")
        opcoes, _ = tabelas(contexto, com_origem=True, paginas=[pagina])
        quadros = {}
        for endereco, quadro, tabela, frame in opcoes:
            quadros.setdefault(quadro, (endereco, frame, []))[2].append(tabela)
        encontrados = []
        for endereco, frame, tabelas_do_quadro in quadros.values():
            dados = [t for t in tabelas_do_quadro if assinatura_grade(t) in referencia]
            if Counter(assinatura_grade(t) for t in dados) != referencia:
                continue
            conferir_contexto_relatorio(metadados_quadro(frame), item, semestre)
            encontrados.append(("pendente", endereco, dados, [], ""))
        if len(encontrados) > 1:
            raise ValueError("Mais de um quadro corresponde ao relatório esperado.")
        if encontrados and encontrados == vistos:
            return encontrados[0]
        vistos = encontrados
        pagina.wait_for_timeout(350)
    raise ValueError("Tabelas esperadas não reconhecidas no relatório de grade final.")


def quadros_de_horarios(contexto):
    dominio = urlsplit(SITE).netloc
    for i, pagina in enumerate(contexto.pages, 1):
        for j, frame in enumerate(pagina.frames, 1):
            if pode_ler(frame, dominio):
                yield f"Aba {i}, quadro {j}", pagina, frame


def inspecionar_paginas_turmas(contexto):
    print("Diagnóstico das grades oficiais por turma")
    encontrou = False
    for local, pagina, frame in quadros_de_horarios(contexto):
        encontrou = True
        try:
            primeira = ler_dom_turmas(frame, LER)
            pagina.wait_for_timeout(300)
            atual = ler_dom_turmas(frame, LER)
            print(f"  {local} · {'iframe' if frame.parent_frame else 'quadro principal'} · "
                  f"{len(pagina.frames)} quadro(s) na aba")
            diagnosticar_turmas(atual)
            if primeira != atual:
                print("    A estrutura mudou durante a leitura. Aguarde o carregamento e repita i.")
        except Error:
            print(f"  {local}: o quadro navegou ou fechou durante a inspeção.")
    if not encontrou:
        print("  Abra a página autenticada do SADHI após o login.")


def capturar_pagina_turmas(contexto, banco, periodos):
    opcoes = []
    for local, pagina, frame in quadros_de_horarios(contexto):
        snapshot = ler_dom_turmas(frame, LER)
        tabelas = tabelas_visiveis(snapshot)
        if tabelas:
            opcoes.append((local, pagina, frame, snapshot))
            print(f"  {len(opcoes)}. {local}: {len(tabelas)} tabelas com células.")
    if not opcoes:
        raise ValueError("Nenhuma tabela HTML ou ARIA legível. Use i para inspecionar o relatório.")
    escolhida = opcoes[0] if len(opcoes) == 1 else escolher_opcao(
        "Quadro que contém o relatório oficial por turma (Enter cancela): ",
        {str(i): valor for i, valor in enumerate(opcoes, 1)},
    )
    if not escolhida:
        return
    local, pagina, frame, snapshot = escolhida
    pagina.wait_for_timeout(350)
    atual = ler_dom_turmas(frame, LER)
    if snapshot != atual or atual["ocupado"] or atual["prontidao"] == "loading":
        raise ValueError("O relatório ainda está mudando. Aguarde o carregamento e repita t.")
    semestre = escolher_semestre(semestres(metadados_quadro(frame)), periodos)
    origem = urlsplit(frame.url)._replace(query="", fragment="").geturl()
    print(f"{local} · {semestre} · {len(tabelas_visiveis(atual))} tabelas legíveis.")
    print("A captura do quadro inteiro fica pendente de interpretação e validação por turma.")
    if escolher_opcao("Este quadro mostra a grade final oficial por turma. Registrar? [s/N] ",
                      {"s": True, "n": False}):
        numero, nova = gravar_pagina_turmas(banco, semestre, origem, atual)
        print(f"Captura bruta por turma {numero} " + ("registrada." if nova else "já registrada."))


def listar_paginas_turmas(banco, periodos):
    for semestre in periodos:
        paginas = banco.execute(
            """SELECT id, capturada_em FROM capturas_paginas_turmas WHERE semestre=? ORDER BY id""", (semestre,)
        ).fetchall()
        legadas = banco.execute(
            "SELECT count(*) FROM capturas_vigentes WHERE semestre=? AND tipo='grade_final'", (semestre,)
        ).fetchone()[0]
        print(f"{semestre}: {len(paginas)} quadro(s) bruto(s) por turma; {legadas} grades docentes legadas.")
        for r in paginas:
            print(f"  Captura {r['id']} · {r['capturada_em']} · pendente de interpretação por turma.")


def inspecionar_grade_coletiva(contexto):
    print("Diagnóstico da grade coletiva")
    for local, pagina, frame in quadros_de_horarios(contexto):
        try:
            primeira = ler_quadro(frame, LER)
            pagina.wait_for_timeout(350)
            snapshot = ler_quadro(frame, LER)
        except Error:
            print(f"  {local}: quadro mudou durante a leitura.")
            continue
        print(f"  {local} · {'iframe' if frame.parent_frame else 'quadro principal'} · "
              f"{len(pagina.frames)} quadro(s) na aba")
        diagnosticar(snapshot, agrupar(snapshot))
        if snapshot != primeira:
            print("    O conteúdo mudou entre as leituras. Aguarde o carregamento e repita i.")
    for i, pagina in enumerate(contexto.pages, 1):
        if urlsplit(pagina.url).netloc == urlsplit(SITE).netloc:
            externos = sum(urlsplit(f.url).netloc != urlsplit(SITE).netloc
                           for f in pagina.frames if f.parent_frame)
            if externos:
                print(f"  Aba {i}: {externos} iframe(s) fora da origem SADHI ou ainda sem endereço próprio.")


def capturar_grade_coletiva(contexto, banco, periodos):
    """Retorna False apenas quando a página aberta permite tentar a via por links."""
    candidatas = []
    for local, pagina, frame in quadros_de_horarios(contexto):
        try:
            snapshot = ler_quadro(frame, LER)
        except Error:
            continue
        blocos = agrupar(snapshot)
        indicio_coletivo = len(blocos) >= 2 and any(
            b["tabelas"] or b["contexto"] or len(b["diagnostico"]) >= 2 for b in blocos
        )
        if indicio_coletivo or any(len(b["tabelas"]) >= 2 for b in blocos):
            candidatas.append((local, pagina, frame, snapshot, blocos))
    if not candidatas:
        return False
    if len(candidatas) == 1:
        escolhida = candidatas[0]
    else:
        for i, (local, _, _, _, blocos) in enumerate(candidatas, 1):
            print(f"  {i}. {local}: {len(blocos)} possíveis cabeçalhos.")
        escolhida = escolher_opcao(
            "Quadro da página coletiva (Enter cancela): ",
            {str(i): candidata for i, candidata in enumerate(candidatas, 1)},
        )
        if escolhida is None:
            return True
    local, pagina, frame, snapshot, blocos = escolhida
    pagina.wait_for_timeout(400)
    confirmacao = ler_quadro(frame, LER)
    if confirmacao != snapshot or snapshot["ocupado"] or snapshot["prontidao"] == "loading":
        print(f"{local}: a página ainda está carregando ou mudou. Aguarde e repita g.")
        return True
    completos = [b for b in blocos if b["completo"]]
    print(f"{local}: {len(blocos)} cabeçalhos; {len(completos)} blocos com três tabelas semanais.")
    if not completos:
        print("A estrutura dos blocos ainda não foi reconhecida. Digite i e confira o diagnóstico da grade coletiva.")
        return True
    semestre = escolher_semestre(semestres(metadados_quadro(frame)), periodos)
    url = frame.url
    origem = urlsplit(url)._replace(query="", fragment="").geturl()
    alvos = []
    for i, b in enumerate(blocos, 1):
        if not b["completo"]:
            print(f"  Bloco {i}: {len(b['tabelas'])} tabelas semanais; pendente de conferência.")
            continue
        candidato = normalizar_id(b["id"])
        docente_id = id_provisorio(semestre, url, bloco=candidato)
        existente = banco.execute(
            """SELECT 1 FROM capturas_vigentes c
               LEFT JOIN identidades_historicas i ON i.id_origem=c.docente_id
               WHERE c.semestre=? AND c.tipo='grade_final' AND c.estado<>'falha'
                 AND (c.docente_id IN (?, ?) OR i.candidato=? OR i.docente_id_validado=?)
               LIMIT 1""",
            (semestre, docente_id, candidato, candidato, candidato),
        ).fetchone()
        if existente:
            continue
        dados = [t["dados"] for t in b["tabelas"]]
        contexto_bloco = list(dict.fromkeys(
            [*b["contexto"], *(t["legenda"] for t in b["tabelas"] if t["legenda"])]
        ))
        observacao = "Página coletiva." + (" " + " | ".join(contexto_bloco) if contexto_bloco else "")
        alvos.append((docente_id, b["nome"], semestre, "grade_final", "pendente",
                      origem, observacao, dados, [], candidato))
    print(f"{len(alvos)} grades novas, {len(completos) - len(alvos)} já registradas, "
          f"{len(blocos) - len(completos)} blocos sem associação segura.")
    if alvos and escolher_opcao("Esta é a grade final oficial do semestre. Gravar as tabelas? [s/N] ",
                                 {"s": True, "n": False}):
        novas = sum(gravar_captura(banco, *registro)[1] for registro in alvos)
        print(f"{novas} grades salvas. As faixas ficam pendentes de validação para o cruzamento.")
    return True


def rotulos_grade_final(contexto):
    rotulos = set()
    for pagina in contexto.pages:
        for frame in pagina.frames:
            url = urlsplit(frame.url)
            if (url.scheme, url.netloc) != ("https", "lausana.ifrn.edu.br"):
                continue
            links = frame.locator("a[href]:visible")
            for rotulo in links.evaluate_all("""links => links.map(l =>
                l.getAttribute('aria-label') || l.innerText.trim())"""):
                if re.search(r"grade|horário", rotulo, re.IGNORECASE) and not re.search(
                    r"disponibilidade", rotulo, re.IGNORECASE
                ):
                    rotulos.add(rotulo)
    return rotulos


def capturar_lote_historico(contexto, banco, periodos, tipo):
    if tipo == "disponibilidade":
        rotulo = "Ver Disponibilidade"
    else:
        if capturar_grade_coletiva(contexto, banco, periodos):
            return
        candidatos = rotulos_grade_final(contexto)
        if len(candidatos) == 1:
            rotulo = next(iter(candidatos))
            print(f"Link de grade identificado na lista: {rotulo}.")
        else:
            if candidatos:
                print("Links que mencionam grade ou horário: " + " | ".join(sorted(candidatos)))
            rotulo = input("Rótulo exato do link da grade final exibido na lista (Enter cancela): ").strip()
            if not rotulo:
                return
    links = list(links_visiveis(contexto, rotulo, historico=True))
    if not links:
        raise ValueError("Nenhum link direto encontrado. Abra a lista e confira o rótulo com i.")
    detectados = set().union(*(semestres(i) | semestres(i["contexto"]) for i in links))
    semestre = escolher_semestre(detectados, periodos)
    referencia = (referencia_de_grade(banco, semestre) if tipo == "grade_final"
                  else referencias_de_disponibilidade(banco, semestre))
    if tipo == "disponibilidade" and not referencia:
        print("Completude pela estrutura conhecida da lista: 80 posições com classificação reconhecida.")
    pessoas = list(pessoas_do_lote(links, semestre))
    capturas = []
    totais = Counter()
    alvos = []
    vistos = set()
    for item, docente_id, docente, candidato in pessoas:
        if docente_id in vistos:
            totais["links_repetidos"] += 1
            continue
        vistos.add(docente_id)
        anterior = banco.execute(
            """SELECT c.estado, i.docente_id_validado FROM capturas_vigentes c
               LEFT JOIN identidades_historicas i ON i.id_origem=c.docente_id
               WHERE c.docente_id=? AND c.semestre=? AND c.tipo=?""",
            (docente_id, semestre, tipo),
        ).fetchone()
        if anterior and anterior["estado"] not in ("falha", "parcial"):
            totais["ja_registradas"] += 1
        else:
            alvos.append((item, docente_id, docente, candidato))
            totais["identidades_a_conferir"] += not anterior or not anterior["docente_id_validado"]
    print(f"{len(alvos)} relatórios para ler em {semestre}. Identidades pendentes não bloqueiam a captura.")
    if tipo == "grade_final" and alvos:
        print(f"Confirme que '{rotulo}' abre as grades finais adotadas neste semestre.")
    if not alvos or not escolher_opcao("Ler os relatórios desta página? [s/N] ", {"s": True, "n": False}):
        print(f"Resumo: {dict(totais)}")
        return
    pagina = contexto.new_page()
    try:
        for item, docente_id, docente, candidato in alvos:
            try:
                estado, origem, dados, faixas, motivo = ler_relatorio_historico(
                    contexto, pagina, item, semestre, tipo, referencia
                )
            except (Error, ValueError) as erro:
                estado, dados, faixas = "falha", [], []
                motivo = str(erro) if isinstance(erro, ValueError) else "O navegador não concluiu a leitura."
                origem = urlsplit(item["url"])._replace(query="", fragment="").geturl()
            if estado != "falha" and docente == "Nome pendente":
                try:
                    docente = escolher_nome(nomes(metadados_quadro(pagina.main_frame))) or docente
                except Error:
                    pass
            print(f"  {docente} · {docente_id}: {estado}. {motivo}")
            totais[estado] += 1
            capturas.append((docente_id, docente, semestre, tipo, estado, origem, motivo,
                             dados, faixas, candidato))
    finally:
        pagina.close()
    print(f"Resumo: {dict(totais)}")
    if escolher_opcao("Registrar as capturas e pendências acima? [s/N] ", {"s": True, "n": False}):
        novas = sum(gravar_captura(banco, *registro)[1] for registro in capturas)
        print(f"{novas} novos registros; {len(capturas) - novas} leituras idênticas já registradas.")


def listar_historico(banco, periodos):
    for periodo in periodos:
        print(periodo)
        linhas = banco.execute(
            """SELECT c.id, c.docente_id, c.docente, c.tipo, c.estado, c.observacao,
                      i.candidato, i.docente_id_validado
               FROM capturas c LEFT JOIN identidades_historicas i ON i.id_origem=c.docente_id
               WHERE c.semestre=? ORDER BY c.docente, c.tipo, c.id""", (periodo,)
        )
        for r in linhas:
            identidade = r["docente_id_validado"] or "identidade pendente"
            if not r["docente_id_validado"] and r["candidato"]:
                identidade += f" (candidato {r['candidato']})"
            print(f"  {r['id']} · {r['docente']} · {r['docente_id']} · {identidade} · "
                  f"{r['tipo']} · {r['estado']} · {r['observacao']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historico", action="store_true", help="Usa apenas o banco histórico.")
    parser.add_argument("--periodos", nargs="+", help="Semestres que podem ser capturados nesta sessão.")
    parser.add_argument("--alvo", default="2027.1", help="Período a escalonar. A sessão histórica começa no semestre anterior.")
    parser.add_argument("--banco-historico", type=Path, default=BANCO_HISTORICO)
    operacoes = parser.add_mutually_exclusive_group()
    operacoes.add_argument("--diagnosticar-turmas", type=int, metavar="CAPTURA",
                          help="Diagnostica uma captura bruta por turma sem expor os dados individuais.")
    operacoes.add_argument("--ver-captura", type=int, metavar="CAPTURA",
                           help="Exibe localmente o JSON original de uma captura histórica.")
    operacoes.add_argument("--reconciliar", nargs=2, metavar=("ID_ORIGEM", "ID_DOCENTE"),
                           help="Confirma a correspondência após verificação documental.")
    operacoes.add_argument("--validar-grade", nargs=2, metavar=("CAPTURA", "CSV"),
                        help="Confere a transcrição de uma grade histórica capturada manualmente.")
    args = parser.parse_args()
    try:
        janela = janela_historica("2027.1", 8)
        periodos = sorted(set(args.periodos or janela), key=indice_semestre)
        if args.historico and (not set(periodos) <= set(janela)
                               or any(indice_semestre(p) >= indice_semestre(args.alvo) for p in periodos)):
            raise ValueError("Selecione semestres entre 2023.1 e 2026.2, anteriores ao alvo.")
        if (args.historico or args.validar_grade or args.reconciliar) and (args.banco_historico.resolve() == BANCO or (
            args.banco_historico.exists() and BANCO.exists() and args.banco_historico.samefile(BANCO)
        )):
            raise ValueError("O banco histórico deve ser separado do banco de capturas atual.")
        if args.diagnosticar_turmas is not None:
            with closing(conectar(args.banco_historico, somente_leitura=True)) as banco:
                if banco.execute("PRAGMA user_version").fetchone()[0] < 2:
                    raise ValueError("Nenhuma captura bruta por turma neste banco histórico.")
                registro = banco.execute(
                    "SELECT semestre, dados_json FROM capturas_paginas_turmas WHERE id=?",
                    (args.diagnosticar_turmas,),
                ).fetchone()
            if not registro:
                raise ValueError("Captura bruta por turma não encontrada.")
            print(f"Diagnóstico das grades oficiais por turma · captura {args.diagnosticar_turmas} · "
                  f"{registro['semestre']}")
            diagnosticar_turmas(json.loads(registro["dados_json"]))
            return
        if args.reconciliar:
            id_origem, valor = args.reconciliar
            destino = normalizar_id(valor)
            if not destino or destino.startswith(("provisorio:", "local:")):
                raise ValueError("Informe um identificador validado de cadastro, como um número do SADHI.")
            with closing(conectar(args.banco_historico, somente_leitura=True)) as banco:
                registros = banco.execute(
                    """SELECT DISTINCT docente, semestre FROM capturas
                       WHERE docente_id=? ORDER BY semestre""", (id_origem,)
                ).fetchall()
            if not registros:
                raise ValueError("Identificador de origem sem capturas.")
            for r in registros:
                print(f"  {r['docente']} · {r['semestre']}")
            evidencia = input("Evidência consultada para confirmar a identidade: ").strip()
            if not evidencia:
                raise ValueError("Informe a evidência para validar a associação.")
            if escolher_opcao(f"Associar {id_origem} a {destino}? [s/N] ", {"s": True, "n": False}):
                with closing(conectar(args.banco_historico)) as banco:
                    reconciliar_identidade(banco, id_origem, destino, evidencia)
                print("Correspondência validada.")
            return
        if args.ver_captura is not None:
            with closing(conectar(args.banco_historico, somente_leitura=True)) as banco:
                registro = banco.execute(
                    "SELECT * FROM capturas WHERE id=?", (args.ver_captura,)
                ).fetchone()
            if registro is None:
                raise ValueError("Captura histórica não encontrada.")
            dados = dict(registro)
            dados["dados"] = json.loads(dados.pop("dados_json"))
            print(json.dumps(dados, ensure_ascii=False, indent=2))
            return
        if args.validar_grade:
            captura, caminho = args.validar_grade
            faixas = ler_grade_final(Path(caminho))
            with closing(conectar(args.banco_historico, somente_leitura=True)) as banco:
                registro = banco.execute(
                    "SELECT docente_id, semestre, estado, tipo FROM capturas WHERE id=?", (int(captura),)
                ).fetchone()
            if not registro or registro["tipo"] != "grade_final" or registro["estado"] != "pendente":
                raise ValueError("Informe o ID de uma captura pendente de grade final.")
            print(f"Captura {captura}, {registro['docente_id']}, {registro['semestre']}. "
                  f"{len(faixas)} faixas e {sum(f['horas_aula'] for f in faixas)} h/a.")
            for f in faixas:
                print(*(f[k] for k in ("dia", "faixa_original", "disciplina", "turma", "turno", "horas_aula")),
                      sep=" | ")
            if input("As faixas conferem com o relatório final e a transcrição está completa? [s/N] ").strip().lower() == "s":
                with closing(conectar(args.banco_historico)) as banco:
                    validar_grade_final(banco, int(captura), faixas)
                print("Grade final validada.")
            return
    except (OSError, ValueError, sqlite3.Error, csv.Error) as erro:
        parser.error(str(erro))

    with ExitStack() as pilha:
        if args.historico:
            banco = pilha.enter_context(closing(conectar(args.banco_historico)))
            print(f"Banco histórico: {args.banco_historico}")
            comandos = "t para grade final por turma, l para listar, i para inspecionar ou q para sair: "
        else:
            banco = pilha.enter_context(closing(sqlite3.connect(BANCO)))
            banco.execute("""CREATE TABLE IF NOT EXISTS capturas (
                docente TEXT, periodo TEXT, tipo TEXT, secao TEXT, dados TEXT,
                PRIMARY KEY(docente, periodo, tipo, secao))""")
            comandos = "Enter para ler tabelas, i para inspecionar, b para disciplinas, v para disponibilidade ou q para sair: "
        pw = pilha.enter_context(sync_playwright())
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
            try:
                comando = input(comandos).strip().lower()
                if comando == "q":
                    break
                if comando == "i":
                    if args.historico:
                        inspecionar_paginas_turmas(contexto)
                    else:
                        inspecionar_navegacao(contexto)
                        inspecionar_ids_disponibilidade(contexto)
                elif args.historico:
                    if comando == "l":
                        listar_paginas_turmas(banco, periodos)
                    elif comando == "t":
                        capturar_pagina_turmas(contexto, banco, periodos)
                    elif comando:
                        print("No histórico, use t para grades oficiais por turma, i para inspecionar ou l para listar.")
                elif comando == "b":
                    capturar_lote(contexto, banco)
                elif comando == "v":
                    capturar_lote(contexto, banco, tipo="disponibilidade")
                elif not comando:
                    capturar(contexto, banco)
            except Error:
                print("A página mudou ou foi fechada. Reabra a tabela e tente novamente.")
            except (ValueError, sqlite3.Error) as erro:
                print(erro)
            except (EOFError, KeyboardInterrupt):
                break
        navegador.close()


if __name__ == "__main__":
    main()
