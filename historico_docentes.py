"""Persistência e validação das fontes do histórico docente."""
import csv
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from gerar_encaixes import DIAS

BANCO_HISTORICO = Path("historico_docentes.sqlite")
DIAS_HISTORICOS = (*DIAS, "sábado", "domingo")
FAIXA_HORARIA = re.compile(
    r"(\d{1,2}:\d{2})\s*(?:às|as|[-–—])\s*(\d{1,2}:\d{2})", re.IGNORECASE
)
STATUS_DISPONIBILIDADE = {"preferencial", "não preferencial"}
APLICACAO_SQLITE = 0x49465248
CAMPOS_GRADE = ("dia", "faixa", "disciplina", "turma", "turno", "horas_aula")
ESQUEMA = """
CREATE TABLE IF NOT EXISTS capturas (
    id INTEGER PRIMARY KEY,
    docente_id TEXT NOT NULL,
    docente TEXT NOT NULL,
    semestre TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('disponibilidade', 'grade_final')),
    estado TEXT NOT NULL CHECK (
        estado IN ('validada', 'parcial', 'pendente', 'sem_aulas', 'sem_disponibilidade', 'falha')
    ),
    origem TEXT NOT NULL,
    capturada_em TEXT NOT NULL,
    normalizada_em TEXT,
    observacao TEXT NOT NULL,
    dados_json TEXT NOT NULL CHECK (json_valid(dados_json))
);
CREATE INDEX IF NOT EXISTS capturas_chave
ON capturas(docente_id, semestre, tipo, id);
CREATE TABLE IF NOT EXISTS faixas (
    captura_id INTEGER NOT NULL REFERENCES capturas(id),
    dia TEXT NOT NULL,
    faixa_original TEXT NOT NULL,
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL CHECK (inicio < fim),
    disciplina TEXT NOT NULL DEFAULT '',
    turma TEXT NOT NULL DEFAULT '',
    turno TEXT NOT NULL DEFAULT '',
    horas_aula INTEGER CHECK (horas_aula > 0),
    disponibilidade TEXT CHECK (disponibilidade IN ('preferencial', 'não preferencial')),
    PRIMARY KEY (captura_id, dia, inicio, fim)
);
CREATE VIEW IF NOT EXISTS capturas_vigentes AS
SELECT * FROM capturas AS c
WHERE c.id = (
    SELECT r.id FROM capturas AS r
    WHERE r.docente_id=c.docente_id AND r.semestre=c.semestre AND r.tipo=c.tipo
    ORDER BY CASE r.estado
        WHEN 'falha' THEN 2
        WHEN 'pendente' THEN 1
        ELSE 0 END, r.id DESC
    LIMIT 1
);
CREATE VIEW IF NOT EXISTS aulas_historicas AS
SELECT g.docente_id, g.semestre, f.*,
       COALESCE(p.disponibilidade, 'sem informação') AS classificacao
FROM capturas_vigentes g JOIN faixas f ON f.captura_id=g.id
LEFT JOIN capturas_vigentes d ON d.docente_id=g.docente_id AND d.semestre=g.semestre
    AND d.tipo='disponibilidade' AND d.estado IN ('validada','parcial')
LEFT JOIN faixas p ON p.captura_id=d.id AND p.dia=f.dia AND p.inicio=f.inicio AND p.fim=f.fim
WHERE g.tipo='grade_final' AND g.estado='validada';
"""


IDENTIDADES = """
CREATE TABLE IF NOT EXISTS identidades_historicas (
    id_origem TEXT PRIMARY KEY,
    candidato TEXT,
    docente_id_validado TEXT,
    evidencia TEXT,
    validada_em TEXT,
    CHECK ((docente_id_validado IS NULL AND validada_em IS NULL) OR
           (docente_id_validado IS NOT NULL AND validada_em IS NOT NULL AND length(evidencia)>0))
);
INSERT OR IGNORE INTO identidades_historicas (id_origem)
SELECT DISTINCT docente_id FROM capturas;
CREATE VIEW IF NOT EXISTS capturas_reconciliadas AS
SELECT c.*, COALESCE(i.docente_id_validado,
       CASE WHEN c.docente_id LIKE 'provisorio:%' THEN c.docente_id
            ELSE c.docente_id || '@' || c.semestre END) AS id_analise,
       i.docente_id_validado IS NOT NULL AS identidade_validada
FROM capturas_vigentes c LEFT JOIN identidades_historicas i ON i.id_origem=c.docente_id;

CREATE VIEW IF NOT EXISTS aulas_reconciliadas AS
SELECT g.id_analise AS docente_id, g.semestre, f.*,
       COALESCE(p.disponibilidade, 'sem informação') AS classificacao
FROM capturas_reconciliadas g JOIN faixas f ON f.captura_id=g.id
LEFT JOIN capturas_reconciliadas d ON d.id_analise=g.id_analise AND d.semestre=g.semestre
    AND d.tipo='disponibilidade' AND d.estado IN ('validada','parcial')
LEFT JOIN faixas p ON p.captura_id=d.id AND p.dia=f.dia AND p.inicio=f.inicio AND p.fim=f.fim
WHERE g.tipo='grade_final' AND g.estado='validada';
PRAGMA user_version=1;
"""



TURMAS = """
CREATE TABLE IF NOT EXISTS capturas_paginas_turmas (
    id INTEGER PRIMARY KEY,
    semestre TEXT NOT NULL,
    origem TEXT NOT NULL,
    capturada_em TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    dados_json TEXT NOT NULL CHECK (json_valid(dados_json)),
    UNIQUE (semestre, origem, sha256)
);
PRAGMA user_version=2;
"""


def gravar_pagina_turmas(banco, semestre, origem, dados):
    indice_semestre(semestre)
    payload = json.dumps(dados, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with banco:
        insercao = banco.execute(
            """INSERT INTO capturas_paginas_turmas (semestre, origem, capturada_em, sha256, dados_json)
               VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'), ?, ?)
               ON CONFLICT (semestre, origem, sha256) DO NOTHING""",
            (semestre, origem, digest, payload),
        )
        if insercao.rowcount:
            return insercao.lastrowid, True
        anterior = banco.execute(
            "SELECT id FROM capturas_paginas_turmas WHERE semestre=? AND origem=? AND sha256=?",
            (semestre, origem, digest),
        ).fetchone()
        return anterior["id"], False

def id_provisorio(semestre, url, bloco=None):
    endereco = urlsplit(url)
    # Mantém os valores do endereço fora do banco e do diagnóstico.
    referencia = (semestre, endereco.netloc, endereco.path,
                  sorted(parse_qsl(endereco.query, keep_blank_values=True)))
    if bloco is not None:
        referencia += (bloco,)
    digest = hashlib.sha256(json.dumps(referencia, ensure_ascii=False).encode()).hexdigest()
    return "provisorio:" + digest[:24]


def reconciliar_identidade(banco, id_origem, id_validado, evidencia):
    if not evidencia.strip():
        raise ValueError("Registre a evidência da identidade antes de confirmar a associação.")
    with banco:
        banco.execute("BEGIN IMMEDIATE")
        if not banco.execute("SELECT 1 FROM capturas WHERE docente_id=?", (id_origem,)).fetchone():
            raise ValueError("Identificador de origem sem capturas.")
        conflito = banco.execute(
            """SELECT 1 FROM capturas a JOIN capturas b
                   ON a.semestre=b.semestre AND a.tipo=b.tipo AND a.docente_id<>b.docente_id
               JOIN identidades_historicas i ON i.id_origem=b.docente_id
               WHERE a.docente_id=? AND i.docente_id_validado=?
                 AND a.estado<>'falha' AND b.estado<>'falha' LIMIT 1""",
            (id_origem, id_validado),
        ).fetchone()
        if conflito:
            raise ValueError("Há duas origens com capturas do mesmo tipo e semestre. Confira as fontes antes de associar.")
        banco.execute(
            """INSERT INTO identidades_historicas
                   (id_origem, docente_id_validado, evidencia, validada_em)
               VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))
               ON CONFLICT (id_origem) DO UPDATE SET
                   docente_id_validado=excluded.docente_id_validado,
                   evidencia=excluded.evidencia, validada_em=excluded.validada_em""",
            (id_origem, id_validado, evidencia.strip()),
        )


def conectar(caminho, somente_leitura=False):
    uri = caminho.resolve().as_uri() + ("?mode=ro" if somente_leitura else "?mode=rwc")
    banco = sqlite3.connect(uri, uri=True)
    banco.row_factory = sqlite3.Row
    banco.execute("PRAGMA foreign_keys=ON")
    try:
        aplicacao = banco.execute("PRAGMA application_id").fetchone()[0]
        if aplicacao == APLICACAO_SQLITE:
            versao = banco.execute("PRAGMA user_version").fetchone()[0]
            if versao < 2 and not somente_leitura:
                identidades = IDENTIDADES if versao == 0 else ""
                banco.executescript(f"BEGIN IMMEDIATE; {identidades} {TURMAS} COMMIT;")
            return banco
        if somente_leitura or aplicacao or banco.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise ValueError("O arquivo informado não é um banco histórico deste importador.")
        banco.executescript(f"BEGIN IMMEDIATE; {ESQUEMA} {IDENTIDADES} {TURMAS} PRAGMA application_id={APLICACAO_SQLITE}; COMMIT;")
        return banco
    except (ValueError, sqlite3.Error):
        banco.close()
        raise


def indice_semestre(semestre):
    if not re.fullmatch(r"[1-9][0-9]{3}\.[12]", semestre):
        raise ValueError(f"Semestre inválido: {semestre!r}. Use AAAA.1 ou AAAA.2.")
    ano, metade = map(int, semestre.split("."))
    return 2 * ano + metade - 1


def janela_historica(alvo, quantidade):
    if not 1 <= quantidade <= 8:
        raise ValueError("A janela deve ter de um a oito semestres.")
    fim = indice_semestre(alvo)
    return [f"{i // 2:04}.{i % 2 + 1}" for i in range(fim - quantidade, fim)]


def texto(valor):
    return " ".join(valor.casefold().split())


def normalizar_dia(valor):
    dia = re.sub(r"\s*[-‑–—]\s*|\s+", "-", texto(valor)).removesuffix("-feira")
    if dia not in DIAS_HISTORICOS:
        raise ValueError(f"Dia não reconhecido: {valor!r}.")
    return dia


def hora(valor):
    if not re.fullmatch(r"\d{1,2}:\d{2}", valor):
        raise ValueError(f"Hora inválida: {valor!r}.")
    h, m = map(int, valor.split(":"))
    if h > 23 or m > 59:
        raise ValueError(f"Hora inválida: {valor!r}.")
    return f"{h:02}:{m:02}"


def limites_faixa(valor):
    faixa = FAIXA_HORARIA.fullmatch(valor.strip())
    if faixa is None:
        raise ValueError(f"Faixa não reconhecida: {valor!r}.")
    inicio, fim = map(hora, faixa.groups())
    if inicio >= fim:
        raise ValueError(f"Faixa inválida: {valor!r}.")
    return inicio, fim


def conferir_faixas(faixas):
    finais = {}
    for f in sorted(faixas, key=lambda f: (f["dia"], f["inicio"], f["fim"])):
        if f["inicio"] < finais.get(f["dia"], ""):
            raise ValueError(f"Faixas repetidas ou sobrepostas em {f['dia']}, a partir de {f['inicio']}.")
        finais[f["dia"]] = f["fim"]


def ler_grade_final(caminho):
    """Recebe a transcrição explícita do relatório original conferida pelo operador."""
    faixas = []
    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter=";")
        if leitor.fieldnames != list(CAMPOS_GRADE):
            raise ValueError("Cabeçalho esperado: " + ";".join(CAMPOS_GRADE))
        for linha in leitor:
            try:
                if None in linha or None in linha.values():
                    raise ValueError("número incorreto de colunas")
                inicio, fim = limites_faixa(linha["faixa"])
                carga = int(linha["horas_aula"])
                if carga <= 0:
                    raise ValueError("horas_aula precisa ser um inteiro positivo")
                faixas.append(dict(
                    dia=normalizar_dia(linha["dia"]), faixa_original=linha["faixa"],
                    inicio=inicio, fim=fim, disciplina=linha["disciplina"].strip(),
                    turma=linha["turma"].strip(), turno=linha["turno"].strip(),
                    horas_aula=carga,
                ))
            except ValueError as erro:
                raise ValueError(f"Linha {leitor.line_num}: {erro}.") from erro
    if not faixas:
        raise ValueError("A transcrição está vazia. Registre 'sem aulas' apenas com evidência no SADHI.")
    conferir_faixas(faixas)
    return faixas


def inserir_faixas(banco, captura_id, faixas):
    banco.executemany(
        """INSERT INTO faixas VALUES
        (:captura_id, :dia, :faixa_original, :inicio, :fim, :disciplina,
         :turma, :turno, :horas_aula, :disponibilidade)""",
        ({
            "disciplina": "", "turma": "", "turno": "", "horas_aula": None,
            "disponibilidade": None, **f, "captura_id": captura_id,
        } for f in faixas),
    )


def gravar_captura(banco, docente_id, docente, semestre, tipo, estado,
                  origem, observacao, dados, faixas, candidato=None):
    payload = json.dumps(dados, ensure_ascii=False, sort_keys=True)
    chave = docente_id, semestre, tipo
    with banco:
        banco.execute("BEGIN IMMEDIATE")
        banco.execute(
            """INSERT INTO identidades_historicas (id_origem, candidato) VALUES (?, ?)
               ON CONFLICT (id_origem) DO UPDATE SET candidato=excluded.candidato
               WHERE identidades_historicas.candidato IS NULL AND excluded.candidato IS NOT NULL""",
            (docente_id, candidato),
        )
        anterior = banco.execute(
            """SELECT id, estado, origem, observacao, dados_json FROM capturas
            WHERE docente_id=? AND semestre=? AND tipo=? AND (estado='falha')=?
            ORDER BY id DESC LIMIT 1""", (*chave, estado == "falha")
        ).fetchone()
        if anterior and tuple(anterior)[1:] == (estado, origem, observacao, payload):
            return anterior["id"], False
        # Ao reabrir a mesma grade já transcrita, mantém a captura e as faixas conferidas.
        if anterior and estado == "pendente" and anterior["estado"] == "validada" and (
            anterior["origem"], anterior["dados_json"]
        ) == (origem, payload):
            return anterior["id"], False
        cursor = banco.execute(
            """INSERT INTO capturas (docente_id, docente, semestre, tipo, estado, origem,
                    capturada_em, observacao, dados_json)
               VALUES (?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'), ?, ?)""",
            (docente_id, docente, semestre, tipo, estado, origem, observacao, payload),
        )
        inserir_faixas(banco, cursor.lastrowid, faixas)
        return cursor.lastrowid, True


def validar_grade_final(banco, captura_id, faixas):
    with banco:
        cursor = banco.execute(
            """UPDATE capturas SET estado='validada',
                 normalizada_em=strftime('%Y-%m-%dT%H:%M:%fZ','now')
               WHERE id=? AND tipo='grade_final' AND estado='pendente'
                 AND id=(SELECT MAX(r.id) FROM capturas r
                         WHERE r.docente_id=capturas.docente_id AND r.semestre=capturas.semestre
                           AND r.tipo='grade_final' AND r.estado<>'falha')""",
            (captura_id,),
        )
        if cursor.rowcount != 1:
            raise ValueError("Selecione a captura pendente mais recente da grade final.")
        inserir_faixas(banco, captura_id, faixas)
