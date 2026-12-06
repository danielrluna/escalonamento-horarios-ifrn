"""Snapshots conjuntos, comparação lógica e restauração com recuperação offline."""
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

PAPEIS = ("historico", "gestao", "ofertas")
FORMATO = 1
LIMITE = 400 * 1024**2
MANIFESTO = "manifesto.json"
OFERTAS_SQL = """CREATE TABLE capturas (
    docente TEXT, periodo TEXT, tipo TEXT, secao TEXT, dados TEXT,
    PRIMARY KEY(docente, periodo, tipo, secao))"""
COLUNAS = {
    "historico": (0x49465248, 2, {
        "capturas": "id docente_id docente semestre tipo estado origem capturada_em normalizada_em observacao dados_json",
        "faixas": "captura_id dia faixa_original inicio fim disciplina turma turno horas_aula disponibilidade",
        "identidades_historicas": "id_origem candidato docente_id_validado evidencia validada_em",
        "capturas_paginas_turmas": "id semestre origem capturada_em sha256 dados_json",
    }),
    "gestao": (0x49465247, 0, {"revisoes": "id anterior criada_em operacao dados"}),
    "ofertas": (0, 0, {"capturas": "docente periodo tipo secao dados"}),
}
VISOES_HISTORICO = {"capturas_vigentes", "aulas_historicas", "capturas_reconciliadas", "aulas_reconciliadas"}


def canonico(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def hash_arquivo(caminho):
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024**2), b""):
            digest.update(bloco)
    return digest.hexdigest()


def banco(caminho, modo="ro"):
    return sqlite3.connect(caminho.resolve().as_uri() + "?mode=" + modo, uri=True, timeout=5)


def sincronizar_diretorio(pasta):
    fd = os.open(pasta, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def gravar_json(caminho, dados):
    with tempfile.NamedTemporaryFile(dir=caminho.parent, delete=False) as arquivo:
        temporario = Path(arquivo.name)
        try:
            arquivo.write(canonico(dados))
            arquivo.flush()
            os.fsync(arquivo.fileno())
            os.replace(temporario, caminho)
            sincronizar_diretorio(caminho.parent)
        finally:
            temporario.unlink(missing_ok=True)


def base_instancia(config):
    caminho = config.controle / "base.json"
    return ler_manifesto(caminho) if caminho.exists() else None


@contextmanager
def trava_instancia(config, *, exclusiva=False, recuperar=False):
    config.controle.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(config.controle / "operacoes.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "rb") as arquivo:
        try:
            modo = fcntl.LOCK_EX if exclusiva else fcntl.LOCK_SH
            fcntl.flock(arquivo, modo | fcntl.LOCK_NB)
        except BlockingIOError as erro:
            raise ValueError("Instância ocupada ou em manutenção. Tente novamente.") from erro
        if not recuperar and (config.controle / "restauracao.json").exists():
            raise ValueError("Restauração pendente. Execute o procedimento de recuperação.")
        yield


def validar_caminhos(config):
    caminhos = [p.resolve() for p in config.bancos]
    if len(set(caminhos)) != 3:
        raise ValueError("Configure três bancos distintos.")
    existentes = [p for p in caminhos if p.exists()]
    if any(a.samefile(b) for i,a in enumerate(existentes) for b in existentes[i+1:]):
        raise ValueError("Os bancos não podem apontar para o mesmo arquivo físico.")


def identificar(caminho, papel, *, verificar=False, ate_revisao=None):
    app_id, versao, tabelas = COLUNAS[papel]
    with closing(banco(caminho)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if (db.execute("PRAGMA application_id").fetchone()[0], db.execute("PRAGMA user_version").fetchone()[0]) != (app_id, versao):
            raise ValueError(f"Versão ou identificação incompatível no banco {papel}.")
        objetos = db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()
        if ({nome for tipo,nome,_,_ in objetos if tipo == "table"} != tabelas.keys()
                or {nome for tipo,nome,_,_ in objetos if tipo == "view"} != (VISOES_HISTORICO if papel == "historico" else set())
                or any(tipo not in ("table","view","index") or (sql or "").upper().startswith("CREATE VIRTUAL")
                       for tipo,_,_,sql in objetos)):
            raise ValueError(f"Objetos incompatíveis no banco {papel}.")
        if verificar and (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                          or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise ValueError(f"Falha de integridade no banco {papel}.")

        logico = hashlib.sha256()
        revisao = None
        for tabela, campos in tabelas.items():
            if [r[1] for r in db.execute(f'PRAGMA table_xinfo("{tabela}")')] != campos.split():
                raise ValueError(f"Colunas incompatíveis em {papel}.{tabela}.")
            logico.update(canonico(tabela))
            hashes = []
            consulta = f'SELECT * FROM "{tabela}"'
            linhas = db.execute(consulta + " WHERE id <= ?", (ate_revisao,)) if ate_revisao is not None else db.execute(consulta)
            for linha in linhas:
                valores = list(linha)
                for i,campo in enumerate(campos.split()):
                    valor = valores[i]
                    if isinstance(valor,bytes):
                        valores[i] = {"blob_sha256": hashlib.sha256(valor).hexdigest()}
                    elif campo in ("dados_json","dados") and isinstance(valor,str):
                        try:
                            valores[i] = {"json": json.loads(valor)}
                        except ValueError:
                            if papel == "gestao":
                                raise ValueError("Revisão de gestão contém JSON inválido.") from None
                hashes.append(hashlib.sha256(canonico(valores)).digest())
            for item in sorted(hashes):
                logico.update(item)
            if papel == "gestao":
                revisao = db.execute("SELECT MAX(id) FROM revisoes").fetchone()[0]
                if revisao is None:
                    raise ValueError("Banco de gestão sem revisão.")
                if verificar:
                    from cadastro_historico import validar_cadastro
                    validar_cadastro(json.loads(db.execute("SELECT dados FROM revisoes WHERE id=?", (revisao,)).fetchone()[0]))
        esquema = hashlib.sha256(canonico(objetos)).hexdigest()
        return {"application_id":app_id,"user_version":versao,"esquema_sha256":esquema,
                "logico_sha256":logico.hexdigest(),"revisao":revisao}


@contextmanager
def congelar(caminhos):
    # Sem escritas de dados. Os três locks impedem commits durante o intervalo comum.
    with ExitStack() as pilha:
        for caminho in sorted(caminhos):
            conexao = pilha.enter_context(closing(banco(caminho, "rw")))
            conexao.execute("BEGIN IMMEDIATE")
        yield


def copiar_sqlite(origem, destino):
    with closing(banco(origem)) as fonte, closing(sqlite3.connect(destino)) as copia:
        fonte.backup(copia)
        if copia.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise ValueError("A cópia SQLite não ficou em arquivo único.")
    destino.chmod(0o600)


def codigo_atual():
    # PythonAnywhere pode operar sem git disponível no processo WSGI.
    from configuracao_gestao import RAIZ
    git = RAIZ / ".git"
    try:
        valor = (git / "HEAD").read_text().strip()
        if valor.startswith("ref: "):
            ref = valor[5:]
            if (git / ref).exists():
                valor = (git / ref).read_text().strip()
            else:
                valor = next(l.split()[0] for l in (git / "packed-refs").read_text().splitlines()
                             if l.endswith(" " + ref))
        return valor if len(valor) in (40,64) and all(c in "0123456789abcdef" for c in valor) else None
    except (OSError, StopIteration):
        return None


def exportar(config, saida, *, base=None):
    """Grava em arquivo aberto pelo chamador, sob a trava da instância."""
    validar_caminhos(config)
    base = base if base is not None else base_instancia(config)
    if base:
        validar_manifesto(base)
    config.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=config.backups, prefix=".snapshot-") as pasta:
        arquivos = {papel:Path(pasta)/f"{papel}.sqlite" for papel in PAPEIS}
        with congelar(config.bancos):
            for papel,origem in zip(PAPEIS,config.bancos):
                copiar_sqlite(origem, arquivos[papel])
        if sum(p.stat().st_size for p in arquivos.values()) > LIMITE:
            raise ValueError("Conjunto SQLite acima do limite de exportação.")
        info = {}
        for papel,caminho in arquivos.items():
            info[papel] = dict(identificar(caminho,papel,verificar=True), bytes=caminho.stat().st_size,
                               sha256=hash_arquivo(caminho))
        manifesto = dict(formato=FORMATO,id=uuid.uuid4().hex,ambiente=config.ambiente,instancia=config.instancia,
                         criado_em=datetime.now(timezone.utc).isoformat(),codigo=codigo_atual(),
                         snapshot_base=base["id"] if base else None, bancos=info)
        with zipfile.ZipFile(saida,"w",compression=zipfile.ZIP_STORED) as zipado:
            zipado.writestr(MANIFESTO,canonico(manifesto))
            for papel,caminho in arquivos.items():
                zipado.write(caminho,f"{papel}.sqlite")
        return manifesto


def validar_manifesto(m):
    def hex_valido(s, n):
        return isinstance(s,str) and len(s) == n and all(c in "0123456789abcdef" for c in s)
    if (not isinstance(m,dict) or m.get("formato") != FORMATO or not hex_valido(m.get("id"),32)
            or m.get("ambiente") not in ("local","online") or not isinstance(m.get("instancia"),str)
            or not isinstance(m.get("bancos"),dict) or set(m["bancos"]) != set(PAPEIS)
            or (m.get("snapshot_base") is not None and not hex_valido(m["snapshot_base"],32))):
        raise ValueError("Manifesto de snapshot inválido.")
    for papel in PAPEIS:
        item = m["bancos"][papel]
        if (not isinstance(item,dict) or any(not hex_valido(item.get(k),64) for k in ("esquema_sha256","logico_sha256","sha256"))
                or type(item.get("bytes")) is not int or not 0 < item["bytes"] <= LIMITE):
            raise ValueError("Metadados de banco inválidos no manifesto.")
    return m


def ler_manifesto(caminho):
    if caminho.suffix == ".json":
        if caminho.stat().st_size > 64*1024:
            raise ValueError("Manifesto muito grande.")
        return validar_manifesto(json.loads(caminho.read_bytes()))
    with zipfile.ZipFile(caminho) as zipado:
        return manifesto_zip(zipado)


def manifesto_zip(zipado):
    if sorted(zipado.namelist()) != sorted([MANIFESTO, *(f"{p}.sqlite" for p in PAPEIS)]):
        raise ValueError("Arquivos inesperados no snapshot.")
    if zipado.getinfo(MANIFESTO).file_size > 64*1024:
        raise ValueError("Manifesto muito grande.")
    return validar_manifesto(json.loads(zipado.read(MANIFESTO)))


def extrair(snapshot, pasta):
    pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
    with zipfile.ZipFile(snapshot) as zipado:
        manifesto = manifesto_zip(zipado)
        if sum(zipado.getinfo(f"{p}.sqlite").file_size for p in PAPEIS) > LIMITE:
            raise ValueError("Snapshot acima do limite de extração.")
        for papel,item in manifesto["bancos"].items():
            nome = f"{papel}.sqlite"
            if zipado.getinfo(nome).file_size != item["bytes"]:
                raise ValueError(f"Tamanho divergente em {papel}.")
            caminho = pasta / nome
            with zipado.open(nome) as fonte, caminho.open("xb") as destino:
                caminho.chmod(0o600)
                shutil.copyfileobj(fonte,destino)
            if hash_arquivo(caminho) != item["sha256"]:
                raise ValueError(f"SHA-256 divergente em {papel}.")
            if any(item[k] != v for k,v in identificar(caminho,papel,verificar=True).items()):
                raise ValueError(f"Revisão, conteúdo lógico ou esquema divergente em {papel}.")
        return manifesto


def comparar(config, entrada, base, *, recuperar_backup=False):
    validar_caminhos(config)
    presentes = [p.is_file() for p in config.bancos]
    if not any(presentes):
        if any(p.exists() for p in config.bancos):
            raise ValueError("Destino inválido.")
        return "instalacao-inicial", {}
    if not all(presentes):
        raise ValueError("Destino incompleto. Execute a recuperação administrativa.")
    with congelar(config.bancos):
        destino = {p:identificar(c,p,verificar=True) for p,c in zip(PAPEIS,config.bancos)}
    bancos = entrada["bancos"]
    if any(destino[p]["esquema_sha256"] != bancos[p]["esquema_sha256"] for p in PAPEIS):
        raise ValueError("Esquemas do destino e do snapshot diferem. A restauração foi bloqueada.")
    iguais = lambda a,b: (a["esquema_sha256"],a["logico_sha256"]) == (b["esquema_sha256"],b["logico_sha256"])
    if all(iguais(destino[p],bancos[p]) for p in PAPEIS):
        return "conteudo-identico", destino
    if recuperar_backup:
        return "restauracao-de-backup-local", destino
    if not base or entrada["snapshot_base"] != base["id"]:
        raise ValueError("O snapshot não declara a base comum esperada. Substituição bloqueada.")
    mudancas_destino = [p for p in PAPEIS if not iguais(destino[p],base["bancos"][p])]
    if mudancas_destino:
        mudancas_origem = [p for p in PAPEIS if not iguais(bancos[p],base["bancos"][p])]
        raise ValueError("O destino mudou desde a base comum. "
                         f"Bancos alterados no destino: {', '.join(mudancas_destino)}. "
                         f"Bancos alterados na origem: {', '.join(mudancas_origem) or 'nenhum'}. "
                         "Preserve os snapshots dos dois ambientes. Substituição bloqueada.")
    return "avanco-a-partir-da-base-comum", destino


def sem_laterais(config):
    for p in config.bancos:
        for sufixo in ("-wal","-shm","-journal"):
            if p.with_name(p.name+sufixo).exists():
                raise ValueError(f"SQLite em uso ou com arquivo auxiliar em {p.name}. Encerre todos os clientes e verifique o SQLite.")


def substituir(arquivos, config):
    for papel,destino in zip(PAPEIS, config.bancos):
        destino.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destino.parent,delete=False) as saida:
            temporario = Path(saida.name)
            try:
                with (arquivos/f"{papel}.sqlite").open("rb") as origem:
                    shutil.copyfileobj(origem,saida)
                saida.flush()
                os.fsync(saida.fileno())
                os.replace(temporario,destino)
                sincronizar_diretorio(destino.parent)
            finally:
                temporario.unlink(missing_ok=True)


def salvar_backup(config, prefixo=""):
    config.backups.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=config.backups,delete=False) as arquivo:
        temporario = Path(arquivo.name)
        try:
            manifesto = exportar(config,arquivo)
            nome = config.backups / f"{prefixo}{manifesto['id']}.horario-snapshot.zip"
            arquivo.flush()
            os.fsync(arquivo.fileno())
            os.replace(temporario,nome)
            sincronizar_diretorio(config.backups)
        finally:
            temporario.unlink(missing_ok=True)
    return nome,manifesto


def recuperar(config):
    marcador = config.controle / "restauracao.json"
    if not marcador.exists():
        raise ValueError("Nenhuma restauração pendente.")
    registro = json.loads(marcador.read_bytes())
    sem_laterais(config)
    if registro["bancos"] != [str(p.resolve()) for p in config.bancos]:
        raise ValueError("Use a mesma configuração de caminhos da restauração original.")
    if registro["backup"]:
        with tempfile.TemporaryDirectory(dir=config.backups,prefix=".recuperacao-") as pasta:
            extrair(Path(registro["backup"]),Path(pasta))
            substituir(Path(pasta),config)
    else:
        for p in config.bancos:
            if p.exists():
                p.unlink()
                sincronizar_diretorio(p.parent)
    if registro["base"]:
        gravar_json(config.controle/"base.json",registro["base"])
    else:
        (config.controle/"base.json").unlink(missing_ok=True)
    marcador.unlink()
    sincronizar_diretorio(config.controle)


def restaurar(config, arquivos, entrada, destino, *, adotar_base=True):
    sem_laterais(config)
    backup = None
    if destino:
        backup, manifesto_backup = salvar_backup(config,"antes-")
        if any(destino[p]["logico_sha256"] != manifesto_backup["bancos"][p]["logico_sha256"] or
               destino[p]["esquema_sha256"] != manifesto_backup["bancos"][p]["esquema_sha256"] for p in PAPEIS):
            raise ValueError("O destino mudou durante a restauração. Refaça a prévia.")
    sem_laterais(config)
    marcador = config.controle/"restauracao.json"
    gravar_json(marcador,dict(backup=str(backup) if backup else None,base=base_instancia(config),
                             bancos=[str(p.resolve()) for p in config.bancos]))
    try:
        substituir(arquivos,config)
        if adotar_base:
            gravar_json(config.controle/"base.json",entrada)
        marcador.unlink()
        sincronizar_diretorio(config.controle)
    except (OSError, ValueError, sqlite3.Error):
        if marcador.exists():
            recuperar(config)
        raise
    return backup
