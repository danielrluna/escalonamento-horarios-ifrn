"""Valida extrações conferidas de páginas oficiais e reconstrói a visão docente."""
import json
import re
from collections import Counter, defaultdict
from itertools import combinations

from grade_coletiva import TURNOS
from grade_turma_sadhi import tabelas_visiveis
from historico_docentes import DIAS_HISTORICOS, limites_faixa, normalizar_dia
from validar_historico import ESQUEMAS, GENERICO, POSICOES_CRITICAS, PREFIXOS, chave_nome, classificar_esquema, codigo_critico

CABECALHO_SEMANAL = re.compile(
    r"(.+?)\s+-\s+Carga Horária da Turma no módulo:\s*(\d+) h/a\s*\((\d+) alocadas\)", re.I
)
CABECALHO_PROFESSORES = re.compile(r"Professores\s+-\s+(.+)", re.I)
CARGA_PROFESSOR = re.compile(r"(.+?)\s+-\s+\d+ h/a\s+-.*?·\s*alocadas:\s*(\d+)", re.I)
DIAS_UTEIS = DIAS_HISTORICOS[:5]


def paginas_oficiais(banco, periodos):
    if banco.execute("PRAGMA user_version").fetchone()[0] < 2:
        return {}
    return {
        r["id"]: r for r in banco.execute("SELECT * FROM capturas_paginas_turmas ORDER BY id")
        if r["semestre"] in periodos
    }


def inteiro(valor):
    if type(valor) is not int or valor < 0:
        raise ValueError("Carga horária precisa ser um inteiro não negativo.")
    return valor


def texto_obrigatorio(valor, campo):
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f"{campo} precisa estar preenchido.")
    return valor.strip()


def validar_referencia(tabelas, referencia):
    if not isinstance(referencia, list) or len(referencia) != 3:
        raise ValueError("Use [tabela, linha, coluna] com índices a partir de 1.")
    t, l, c = map(inteiro, referencia)
    if not (1 <= t <= len(tabelas) and 1 <= l <= len(tabelas[t-1]["dados"])
            and 1 <= c <= len(tabelas[t-1]["dados"][l-1])):
        raise ValueError("Referência de célula fora da página bruta.")
    return tabelas[t-1]["dados"][l-1][c-1]["texto"]


def validar_carga(tabelas, referencia, total):
    bruto = validar_referencia(tabelas, referencia)
    if not re.search(rf"(?<!\d){total}(?!\d)", bruto):
        raise ValueError("O total informado não aparece na célula referenciada.")
    return bruto


def normalizar_aula(aula, pagina, turma, tabelas):
    referencia = aula["referencia"]
    bruto = validar_referencia(tabelas, referencia)
    if not bruto.strip():
        raise ValueError("Uma aula precisa apontar para uma célula ocupada.")
    turno = texto_obrigatorio(aula["turno"], "turno").casefold()
    posicao = texto_obrigatorio(aula["posicao"], "posição").upper()
    if turno not in TURNOS or not re.fullmatch(PREFIXOS[turno] + r"[1-9][0-9]*", posicao):
        raise ValueError("A posição da aula difere do turno.")
    inicio, fim = limites_faixa(aula["inicio"] + " - " + aula["fim"])
    docente = aula.get("docente") or ""
    if not isinstance(docente, str):
        raise ValueError("O nome do docente precisa ser texto.")
    docente = docente.strip()
    id_docente = aula.get("id_docente")
    if id_docente is not None:
        id_docente = texto_obrigatorio(id_docente, "id_docente")
        texto_obrigatorio(aula.get("evidencia_id_docente"), "evidência do ID")
        if not docente:
            raise ValueError("Informe também o nome ao documentar um identificador docente.")
    disciplina = aula["disciplina"]
    if disciplina is not None:
        disciplina = texto_obrigatorio(disciplina, "disciplina")
    compartilhada = aula.get("id_aula_compartilhada")
    if compartilhada is not None:
        compartilhada = texto_obrigatorio(compartilhada, "identificador da aula compartilhada")
        texto_obrigatorio(aula.get("evidencia_compartilhamento"), "evidência de compartilhamento")
    return dict(
        semestre=pagina["semestre"], turmas=[turma], turma=turma["nome"], id_docente=id_docente,
        docente=docente, disciplina=disciplina, dia=normalizar_dia(aula["dia"]), turno=turno,
        posicao=posicao, inicio=inicio, fim=fim, faixa_original=aula["inicio"] + "–" + aula["fim"],
        horas_aula=1, origem=pagina["origem"], captura_id=pagina["id"], referencia=referencia,
        tipo_origem="grade_final_oficial_por_turma", status_validacao="validada", categoria_critica=None,
        generico=chave_nome(docente) in GENERICO, id_aula_compartilhada=compartilhada,
        evidencia_id_docente=aula.get("evidencia_id_docente"),
        evidencia_compartilhamento=aula.get("evidencia_compartilhamento"),
    )



def expandir_grade(tabela, indice):
    """Preserva a referência à célula física ao expandir linhas e colunas mescladas."""
    grade = {}
    for i, linha in enumerate(tabela, 1):
        j = 1
        for coluna, c in enumerate(linha, 1):
            while (i, j) in grade:
                j += 1
            altura, largura = c["linhas"], c["colunas"]
            if not 1 <= altura <= len(tabela) - i + 1 or not 1 <= largura <= 7 - j:
                raise ValueError("Mescla fora dos limites da grade semanal.")
            for x in range(i, i + altura):
                for y in range(j, j + largura):
                    if (x, y) in grade:
                        raise ValueError("Mesclas sobrepostas na grade semanal.")
                    grade[x, y] = (c["texto"].strip(), [indice, i, coluna])
            j += largura
    if len(grade) != len(tabela) * 6:
        raise ValueError("Posições ausentes na grade semanal.")
    return [[grade[i, j] for j in range(1, 7)] for i in range(1, len(tabela) + 1)]


def interpretar_semanal(tabela, indice):
    linhas = expandir_grade(tabela, indice)
    dias = tuple(normalizar_dia(valor) for valor, _ in linhas[1][1:])
    if chave_nome(linhas[1][0][0]) != "horários" or dias != DIAS_UTEIS:
        raise ValueError("Cabeçalho semanal diferente da sequência segunda a sexta.")
    aulas, avisos, faixas = [], [], []
    ultimo_fim = ""
    turno = None
    for posicao, linha in enumerate(linhas[2:], 1):
        faixa, _ = linha[0]
        inicio, fim = limites_faixa(faixa)
        turno_linha = "manhã" if inicio < "12:00" else "tarde" if inicio < "18:30" else "noite"
        if (turno and turno_linha != turno) or inicio < ultimo_fim:
            raise ValueError("Faixas de turnos diferentes ou fora de ordem na mesma tabela.")
        turno, ultimo_fim = turno_linha, fim
        codigo = PREFIXOS[turno] + str(posicao)
        faixas.append(dict(turno=turno, posicao=codigo, inicio=inicio, fim=fim))
        for dia, (valor, referencia) in zip(dias, linha[1:]):
            linhas_celula = valor.splitlines()
            if linhas_celula and linhas_celula[0].strip().isdecimal():
                linhas_celula.pop(0)
            conteudo = " ".join(l.strip() for l in linhas_celula).strip()
            if not conteudo:
                continue
            m = re.fullmatch(r"(.+?)\s+-\s*(.*)", conteudo)
            if not m:
                avisos.append(dict(codigo="celula_nao_interpretada", referencia=referencia, dia=dia, posicao=codigo))
                continue
            docente, disciplina = m[1].strip(), m[2].strip() or None
            if disciplina is None:
                avisos.append(dict(codigo="disciplina_nao_informada", referencia=referencia, dia=dia, posicao=codigo))
            aulas.append(dict(docente=docente, disciplina=disciplina, dia=dia, turno=turno,
                              posicao=codigo, inicio=inicio, fim=fim, referencia=referencia))
    return aulas, avisos, faixas


def cargas_professores(tabela):
    esperadas, avisos = Counter(), []
    for linha in tabela[1:]:
        for c in linha:
            partes = c["texto"].splitlines()
            if len(partes) >= 2 and (m := CARGA_PROFESSOR.fullmatch(partes[1].strip())):
                esperadas[partes[0].strip(), m[1].strip()] += int(m[2])
            elif partes and "sem professor vinculado" in partes[0].casefold():
                avisos.append(dict(codigo="disciplina_sem_professor_vinculado", detalhe=partes[0]))
    return esperadas, avisos


def conferir_professores(tabela, extraidas):
    esperadas, avisos = cargas_professores(tabela)
    observadas = Counter()
    for a in extraidas:
        observadas[a["docente"], a["disciplina"]] += 1
    esperadas_chave = {(chave_nome(d), chave_nome(c)): (d, c, n) for (d, c), n in esperadas.items()}
    observadas_chave = {(chave_nome(d), chave_nome(c or "")): (d, c, n) for (d, c), n in observadas.items()}
    for chave in esperadas_chave.keys() | observadas_chave.keys():
        docente, disciplina, _ = esperadas_chave.get(chave) or observadas_chave[chave]
        esp = esperadas_chave.get(chave, (None, None, 0))[2]
        obs = observadas_chave.get(chave, (None, None, 0))[2]
        if esp != obs:
            avisos.append(dict(codigo="divergencia_com_tabela_professores", docente=docente,
                               disciplina=disciplina, alocadas_professores=esp, extraidas=obs))
    return avisos


def interpretar_pagina(tabelas):
    registros, professores, problemas = {}, defaultdict(list), []
    reconhecidas = 0
    for indice, tabela in enumerate(tabelas, 1):
        dados = tabela["dados"]
        cabecalho = dados[0][0]["texto"].strip()
        if m := CABECALHO_SEMANAL.fullmatch(cabecalho):
            reconhecidas += 1
            nome, nominal, total = m.groups()
            nome = nome.strip()
            chave = chave_nome(nome)
            registro = registros.setdefault(chave, dict(
                turma=nome, nominal=0, alocadas=0, aulas=[], tabelas_grade=[], tabelas_professores=[],
                faixas=[], avisos=[], erros=[],
            ))
            registro["nominal"] += int(nominal)
            registro["alocadas"] += int(total)
            registro["tabelas_grade"].append(indice)
            try:
                aulas, avisos, faixas = interpretar_semanal(dados, indice)
                registro["aulas"].extend(aulas)
                registro["faixas"].extend(faixas)
                registro["avisos"].extend(avisos)
                if len(aulas) != int(total):
                    registro["erros"].append(f"Tabela {indice}: {len(aulas)} posições extraídas; {total} alocadas.")
            except (ValueError, IndexError, KeyError) as erro:
                registro["erros"].append(f"Tabela {indice}: {erro}")
        elif m := CABECALHO_PROFESSORES.fullmatch(cabecalho):
            professores[chave_nome(m[1])].append((indice, dados))
            reconhecidas += 1
        else:
            problemas.append(dict(codigo="tabela_nao_reconhecida", tabela=indice))
    for chave, registro in registros.items():
        complementares = professores.pop(chave, [])
        registro["tabelas_professores"] = [i for i, _ in complementares]
        if complementares:
            linhas = [[]] + [linha for _, tabela in complementares for linha in tabela[1:]]
            registro["avisos"].extend(conferir_professores(linhas, registro["aulas"]))
        else:
            registro["avisos"].append(dict(codigo="tabela_professores_ausente"))
    for grupo in professores.values():
        problemas.extend(dict(codigo="tabela_professores_sem_grade", tabela=i) for i, _ in grupo)
    return list(registros.values()), reconhecidas, problemas


def extrair_paginas(paginas, arquivos):
    aulas, turmas, problemas = [], {}, []
    paginas_revisadas = set()
    assinaturas = {}
    excecoes = {}
    for arquivo in arquivos:
        pacote = json.loads(arquivo.read_text(encoding="utf-8"))
        captura_id = inteiro(pacote["captura_id"])
        if captura_id not in paginas:
            raise ValueError(f"{arquivo.name}: captura ausente, fora da janela ou fornecida mais de uma vez.")
        if captura_id in excecoes:
            raise ValueError("Captura fornecida mais de uma vez.")
        registros = pacote["turmas"]
        if not isinstance(registros, list) or not registros:
            raise ValueError(f"{arquivo.name}: informe as turmas da extração conferida.")
        excecoes[captura_id] = registros
    interpretadas = {}
    nomes_professores = set()
    for captura_id, pagina in paginas.items():
        periodo = pagina["semestre"]
        tabelas = tabelas_visiveis(json.loads(pagina["dados_json"]))
        for tabela in tabelas:
            dados = tabela["dados"]
            if CABECALHO_PROFESSORES.fullmatch(dados[0][0]["texto"].strip()):
                cargas, _ = cargas_professores(dados)
                nomes_professores.update(nome for nome, _ in cargas)
        automatico = captura_id not in excecoes
        if automatico:
            registros, reconhecidas, avisos_pagina = interpretar_pagina(tabelas)
            interpretadas[captura_id] = reconhecidas
            problemas.extend(dict(semestre=periodo, captura_id=captura_id, **p) for p in avisos_pagina)
        else:
            registros = excecoes[captura_id]
            refs = {a["referencia"][0] for r in registros for a in r["aulas"]}
            interpretadas[captura_id] = len(refs)
        if registros:
            paginas_revisadas.add(captura_id)
        for registro in registros:
            nome = texto_obrigatorio(registro["turma"], "turma")
            oficial = registro.get("id_turma")
            turma = dict(nome=nome, chave=chave_nome(nome), turma_id=oficial, curso=None,
                         curso_origem=None)
            # O rótulo é a chave de pesquisa/comparação, não um identificador administrativo.
            chave = (periodo, turma["chave"])
            assinatura = (
                registro.get("nominal"), registro.get("alocadas"),
                tuple(sorted(json.dumps({k: v for k, v in a.items() if k != "referencia"},
                                        ensure_ascii=False, sort_keys=True) for a in registro.get("aulas", []))),
                bool(registro.get("erros")),
            )
            if chave in turmas:
                anterior = turmas[chave]
                if anterior["status"] in ("validada", "sem_aulas") and assinatura == assinaturas[chave]:
                    continue
                problemas.append(dict(semestre=periodo, turma=nome, captura_id=captura_id,
                                       captura_anterior=anterior["captura_id"], codigo="turma_em_capturas_repetidas"))
                # Não somar revisões concorrentes nem escolher uma delas silenciosamente.
                aulas = [a for a in aulas if (a["semestre"], a["turmas"][0]["chave"]) != chave]
                anterior["status"] = "incompleta"
                continue
            meta = dict(turma, semestre=periodo, captura_id=captura_id, status="pendente")
            turmas[chave] = meta
            assinaturas[chave] = assinatura
            if automatico:
                meta.update(tabelas_grade=registro["tabelas_grade"], tabelas_professores=registro["tabelas_professores"],
                            faixas=registro["faixas"])
                problemas.extend(dict(semestre=periodo, turma=nome, captura_id=captura_id, **p)
                                 for p in registro["avisos"])
            try:
                nominal, total = inteiro(registro["nominal"]), inteiro(registro["alocadas"])
                meta.update(nominal=nominal, alocadas=total)
                if automatico:
                    if registro["erros"]:
                        raise ValueError(" ".join(registro["erros"]))
                else:
                    validar_carga(tabelas, registro["referencia_nominal"], nominal)
                    validar_carga(tabelas, registro["referencia_alocadas"], total)
                if not isinstance(registro["aulas"], list):
                    raise ValueError("As aulas precisam ser uma lista de posições individuais.")
                extraidas = [normalizar_aula(a, pagina, turma, tabelas) for a in registro["aulas"]]
                meta["extraidas"] = len(extraidas)
                if len(extraidas) != total:
                    raise ValueError(f"{len(extraidas)} posições extraídas; {total} alocadas no relatório.")
                chaves = Counter((a["dia"], a["turno"], a["posicao"]) for a in extraidas)
                if any(v > 1 for v in chaves.values()):
                    raise ValueError("Há mais de uma aula extraída da mesma posição da turma.")
                meta["status"] = "validada" if total else "sem_aulas"
                aulas.extend(extraidas)
                if nominal != total:
                    problemas.append(dict(semestre=periodo, turma=nome, captura_id=captura_id,
                                         codigo="carga_nominal_difere_alocadas", nominal=nominal, alocadas=total))
            except (ValueError, KeyError, TypeError, AttributeError) as erro:
                meta["status"] = "incompleta"
                problemas.append(dict(semestre=periodo, turma=nome, captura_id=captura_id,
                                       codigo="extracao_turma_divergente", detalhe=str(erro)))
    return aulas, list(turmas.values()), problemas, paginas_revisadas, interpretadas, sorted(nomes_professores)


def legado_por_nome(banco, periodos):
    confirmados = defaultdict(set)
    observados = defaultdict(set)
    if banco.execute("PRAGMA user_version").fetchone()[0] >= 1:
        for r in banco.execute(
            """SELECT c.docente,c.semestre,i.candidato,i.docente_id_validado FROM capturas_vigentes c
               JOIN identidades_historicas i ON c.docente_id=i.id_origem WHERE c.tipo='grade_final'"""
        ):
            if r["semestre"] in periodos:
                chave = (r["semestre"], chave_nome(r["docente"]))
                if r["candidato"]:
                    observados[chave].add(r["candidato"])
                if r["docente_id_validado"]:
                    confirmados[chave].add(r["docente_id_validado"])
    return confirmados, observados


def reconstruir_docentes(aulas, banco, periodos, esquemas):
    confirmados, observados = legado_por_nome(banco, periodos)
    ids_por_nome = defaultdict(set)
    nomes_por_id = defaultdict(set)
    for a in aulas:
        if a["generico"] or not a["docente"]:
            continue
        chave = a["semestre"], chave_nome(a["docente"])
        if a["id_docente"]:
            ids_por_nome[chave].add(a["id_docente"])
            nomes_por_id[a["id_docente"]].add(chave[1])
        ids_por_nome[chave].update(confirmados[chave])
        for id_docente in confirmados[chave]:
            nomes_por_id[id_docente].add(chave[1])

    grupos, problemas, grades = defaultdict(list), [], []
    for a in aulas:
        semestre, nome = a["semestre"], chave_nome(a["docente"])
        chave = semestre, nome
        if not nome:
            a.update(chave_docente=None, identidade="sem_nome")
            if not a.get("docente_original"):
                problemas.append(dict(semestre=semestre, turma=a["turma"], captura_id=a["captura_id"],
                                       codigo="docente_nao_informado"))
            continue
        candidatos = ids_por_nome[chave]
        id_docente = next(iter(candidatos)) if len(candidatos) == 1 else None
        conflito = len(candidatos) > 1 or (id_docente is not None and len(nomes_por_id[id_docente]) > 1)
        a["candidatos_legado"] = sorted(observados[chave])
        if a["generico"]:
            a.update(chave_docente=f"generico:{semestre}:{nome}", identidade="generico")
        elif a.get("id_cadastro"):
            a.update(chave_docente=f"cadastro:{a['id_cadastro']}", identidade="cadastro_local")
        elif conflito:
            a.update(chave_docente=None, identidade="ambigua")
            problemas.append(dict(semestre=semestre, turma=a["turma"], captura_id=a["captura_id"],
                                   codigo="identidade_docente_ambigua", referencia=a["referencia"]))
            continue
        elif id_docente:
            a.update(id_docente=id_docente, chave_docente=id_docente, identidade="confirmada")
        else:
            # Agrupamento por rótulo dentro do semestre. A chave não é um ID nem cria vínculo longitudinal.
            a.update(chave_docente=f"nome_no_semestre:{semestre}:{nome}", identidade="nome_no_semestre")
        grupos[semestre, a["chave_docente"]].append(a)

    ordem_dias = {d: i for i, d in enumerate(DIAS_HISTORICOS)}
    for (semestre, chave), faixas in grupos.items():
        primeiro = faixas[0]
        id_docente = primeiro["id_docente"]
        dias = sorted({a["dia"] for a in faixas}, key=ordem_dias.get)
        por_hora = defaultdict(list)
        for a in faixas:
            por_hora[(a["dia"], a["inicio"], a["fim"])].append(a)
        for (dia, inicio, fim), grupo in por_hora.items():
            if len(grupo) < 2:
                continue
            ids = {a["id_aula_compartilhada"] for a in grupo}
            explicita = len(ids) == 1 and None not in ids and len({chave_nome(a["disciplina"] or "") for a in grupo}) == 1
            if not explicita:
                problemas.append(dict(semestre=semestre, docente=primeiro["docente"], dia=dia, inicio=inicio,
                                       fim=fim, codigo=("possivel_aula_compartilhada" if all(a["disciplina"] for a in grupo)
                                               and len({chave_nome(a["disciplina"]) for a in grupo}) == 1
                                               else "aulas_simultaneas_sem_compartilhamento_confirmado"),
                                       turmas=sorted({a["turma"] for a in grupo})))
        choques = [(a, b) for a, b in combinations(por_hora, 2)
                   if a[0] == b[0] and a[1] < b[2] and b[1] < a[2]]
        for a, b in choques:
            problemas.append(dict(semestre=semestre, docente=primeiro["docente"], dia=a[0],
                                   codigo="sobreposicao_docente", faixas=[list(a[1:]), list(b[1:])]))
        registrado = None if primeiro["generico"] else esquemas.get(
            (primeiro.get("id_cadastro"), semestre), esquemas.get((id_docente, semestre))
        )
        esquema, status, esquemas_candidatos = classificar_esquema([] if primeiro["generico"] else dias, registrado)
        apuravel = esquema in ESQUEMAS and status != "conflitante" and not choques and all(a["posicao"] for a in faixas)
        criticos = None
        if apuravel:
            categorias_por_hora = [{codigo_critico(a, esquema) for a in grupo} for grupo in por_hora.values()]
            if all(len(categorias) == 1 for categorias in categorias_por_hora):
                contagem = Counter(next(iter(categorias)) for categorias in categorias_por_hora)
                criticos = {k: contagem[k] for k in POSICOES_CRITICAS}
        for a in faixas:
            a["categoria_critica"] = codigo_critico(a, esquema) if criticos is not None else None
        grades.append(dict(
            semestre=semestre, chave_docente=chave, id_docente=id_docente, docente=primeiro["docente"],
            id_cadastro=primeiro.get("id_cadastro"),
            generico=primeiro["generico"], identidade=primeiro["identidade"], dias=dias,
            carga_por_dia=dict(Counter(dia for dia, _, _ in por_hora)),
            horas_aula=len(por_hora), status_validacao="validada", estado="validada", esquema=esquema,
            status_esquema=status, esquemas_candidatos=esquemas_candidatos, esquema_registrado=registrado, criticos=criticos,
        ))
    return grades, problemas
