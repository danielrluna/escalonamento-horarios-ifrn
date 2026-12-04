"""Converta as capturas de disciplinas do SADHI em CSV."""
import argparse
import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path

COLUNAS = (
    "docente", "periodo_captura", "secao", "turno", "disciplina", "turma",
    "ch_no_modulo", "agrupamento", "modulo",
)
COLUNAS_BLOCOS = (*COLUNAS, "id_oferta", "bloco_na_oferta", "aulas_consecutivas")
BLOCOS_POR_AGRUPAMENTO = {
    "em pares de aulas geminadas": (2,),
    "quatro aulas geminadas": (4,),
    "duas aulas geminadas e uma separada": (2, 1),
    "indiferente": (1,),
}
CABECALHO = ["Disciplina", "CH no Módulo", "Agrupamento", "Módulo", "Total"]
TURNOS = {"manhã", "tarde", "noite"}


def ofertas(docente, periodo, secao, dados):
    linhas = json.loads(dados)
    cabecalho_encontrado = False
    turno = secao if secao.casefold() in TURNOS else ""
    carga = 0
    total = None
    for numero, linha in enumerate(linhas, 1):
        textos = [celula["texto"].strip() for celula in linha]
        if not any(textos):
            continue
        if total is not None:
            raise ValueError(f"Linha {numero}: conteúdo depois do total geral.")
        if textos == CABECALHO:
            cabecalho_encontrado = True
            continue
        if not cabecalho_encontrado:
            raise ValueError("Cabeçalho de disciplinas diferente do esperado.")
        if len(textos) == 1 and textos[0].casefold() in TURNOS:
            turno = textos[0]
            continue
        if len(textos) == 2 and textos[0].casefold() == "total":
            total = int(textos[1])
            continue
        # O subtotal do turno aparece apenas na primeira linha da célula mesclada.
        if len(textos) not in (4, 5) or not turno:
            raise ValueError(f"Linha {numero}: formato de oferta ou turno não reconhecido.")
        disciplina_turma, ch, agrupamento, modulo = textos[:4]
        disciplina, separador, turma = disciplina_turma.partition(" — ")
        if not separador or not disciplina.strip() or not turma.strip() or not modulo:
            raise ValueError(f"Linha {numero}: disciplina, turma ou módulo ausente.")
        carga_oferta = int(ch)
        if carga_oferta < 0:
            raise ValueError(f"Linha {numero}: carga horária negativa.")
        carga += carga_oferta
        yield (
            docente, periodo, secao, turno, disciplina.strip(), turma.strip(),
            carga_oferta, agrupamento, modulo,
        )
    if total is not None and total != carga:
        raise ValueError(f"O total do SADHI ({total}) difere da soma das ofertas ({carga}).")


def blocos_da_oferta(oferta, id_oferta):
    docente, _, _, _, disciplina, turma, carga, agrupamento, modulo = oferta
    if carga == 0:
        return
    if carga == 1:
        yield (*oferta, id_oferta, 1, 1)
        return
    contexto = f"{docente}, {disciplina}, {turma}, módulo {modulo}"
    chave = " ".join(agrupamento.casefold().split())
    padrao = BLOCOS_POR_AGRUPAMENTO.get(chave)
    if carga == 2 and chave in (
        "quatro aulas geminadas",
        "duas aulas geminadas e uma separada",
    ):
        padrao = (2,)
    if padrao is None:
        raise ValueError(f"{contexto}: agrupamento sem regra cadastrada: {agrupamento!r}.")
    total_do_padrao = sum(padrao)
    quantidade, sobra = divmod(carga, total_do_padrao)
    if sobra:
        raise ValueError(
            f"{contexto}: CH {carga} não é múltipla das {total_do_padrao} aulas "
            f"do agrupamento {agrupamento!r}."
        )
    for numero, duracao in enumerate(padrao * quantidade, 1):
        yield (*oferta, id_oferta, numero, duracao)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--banco", type=Path, default=Path("capturas_sadhi.sqlite"))
    parser.add_argument("--saida", type=Path)
    parser.add_argument(
        "--blocos", action="store_true",
        help="Exporta uma linha por bloco de aulas consecutivas.",
    )
    parser.add_argument("--modulo", help="Exporta apenas ofertas desse módulo, por exemplo 2027.1.")
    parser.add_argument(
        "--secao-vazia", action="store_true",
        help="Usa apenas capturas salvas com seção vazia, como as do lote.",
    )
    args = parser.parse_args()
    nome_padrao = "blocos_sadhi.csv" if args.blocos else "disciplinas_sadhi.csv"
    saida = args.saida if args.saida is not None else Path(nome_padrao)
    linhas = []
    try:
        uri = args.banco.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as banco:
            registros = banco.execute(
                """SELECT docente, periodo, secao, dados FROM capturas
                   WHERE tipo = ? ORDER BY docente, periodo, secao""",
                ("disciplinas",),
            )
            for docente, periodo, secao, dados in registros:
                if args.secao_vazia and secao.strip():
                    continue
                try:
                    linhas.extend(
                        oferta for oferta in ofertas(docente, periodo, secao, dados)
                        if args.modulo is None or oferta[-1] == args.modulo
                    )
                except (ValueError, TypeError, KeyError) as erro:
                    parser.error(f"{docente}, {periodo}, seção {secao!r}: {erro}")
        if not linhas:
            parser.error("Nenhuma oferta de disciplina encontrada no banco.")
        total_ch = sum(oferta[6] for oferta in linhas)
        colunas = COLUNAS
        unidade = "ofertas exportadas"
        if args.blocos:
            blocos = []
            pendencias = []
            for id_oferta, oferta in enumerate(linhas, 1):
                try:
                    blocos.extend(blocos_da_oferta(oferta, id_oferta))
                except ValueError as erro:
                    pendencias.append(str(erro))
            if pendencias:
                detalhes = "\n".join(f"  - {pendencia}" for pendencia in pendencias)
                parser.error(
                    f"{len(pendencias)} ofertas precisam de revisão antes de gerar os blocos.\n"
                    f"{detalhes}"
                )
            linhas = blocos
            if not linhas:
                parser.error("Nenhum bloco com carga positiva encontrado.")
            colunas = COLUNAS_BLOCOS
            unidade = "blocos exportados"
        with saida.open("x", encoding="utf-8-sig", newline="") as arquivo:
            escritor = csv.writer(arquivo, delimiter=";")
            escritor.writerow(colunas)
            escritor.writerows(linhas)
    except FileExistsError:
        parser.error(f"{saida} já existe. Escolha outro arquivo com --saida.")
    except (OSError, sqlite3.Error, ValueError) as erro:
        parser.error(str(erro))
    print(f"{len(linhas)} {unidade} para {saida}. Carga total: {total_ch} h/a.")


if __name__ == "__main__":
    main()
