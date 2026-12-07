"""Autenticação e autorização no estado privado da instância."""
import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import timedelta

from flask import abort, current_app, g, jsonify, redirect, render_template_string, request, session, url_for
from werkzeug.security import check_password_hash

DURACAO = 1800
JANELA = 300
TENTATIVAS = 5
LOGIN = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Gestão do histórico docente</title><main><h1>Gestão do histórico docente</h1>
{% if aviso %}<p role="alert">{{ aviso }}</p>{% endif %}
<form method="post" action="{{ url_for('login') }}">
<input type="hidden" name="csrf" value="{{ csrf }}">
<p><label>Usuário <input name="usuario" autocomplete="username" maxlength="128" required></label></p>
<p><label>Senha <input name="senha" type="password" autocomplete="current-password" maxlength="256" required></label></p>
<button>Entrar</button></form></main></html>"""


PERFIS = ("administrador", "visualizador")
CONSULTAS = frozenset({"inicio", "javascript", "estilo", "historico", "estado"})


def abrir_autenticacao(caminho):
    banco = sqlite3.connect(caminho, timeout=10)
    banco.row_factory = sqlite3.Row
    banco.execute("PRAGMA foreign_keys=ON")
    return banco


def preparar_autenticacao(config):
    if not config.autenticar:
        raise ValueError("Configure um perfil com autenticação.")
    config.controle.mkdir(mode=0o700, parents=True, exist_ok=True)
    caminho = config.controle / "autenticacao.sqlite"
    if any(p.resolve() == caminho.resolve() or (p.exists() and caminho.exists() and p.samefile(caminho))
           for p in (*config.bancos, config.senha_arquivo)):
        raise ValueError("Mantenha a autenticação separada dos bancos do projeto e do hash inicial.")
    fd = os.open(caminho, os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
    with closing(abrir_autenticacao(caminho)) as banco, banco:
        banco.execute("BEGIN IMMEDIATE")
        tabelas = {r[0] for r in banco.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if "usuarios" in tabelas:
            if not banco.execute("SELECT 1 FROM usuarios WHERE ativo=1 AND perfil='administrador'").fetchone():
                raise ValueError("O cadastro privado precisa de um administrador ativo.")
            if {"sessoes", "tentativas"} <= tabelas:
                return caminho
        else:
            hash_senha = config.senha_arquivo.read_text(encoding="utf-8").strip()
            if not hash_senha.startswith("scrypt:32768:8:1$") or hash_senha.count("$") != 2:
                raise ValueError("Gere o hash inicial com administrar_gestao.py senha.")
            banco.execute("""CREATE TABLE usuarios (
                id INTEGER PRIMARY KEY, usuario TEXT NOT NULL UNIQUE, nome TEXT NOT NULL,
                perfil TEXT NOT NULL CHECK (perfil IN ('administrador', 'visualizador')),
                ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)), hash_senha TEXT NOT NULL,
                versao INTEGER NOT NULL DEFAULT 0
            )""")
            banco.execute("INSERT INTO usuarios (usuario,nome,perfil,hash_senha) VALUES (?,?,'administrador',?)",
                          (config.administrador, config.administrador, hash_senha))
            banco.execute("PRAGMA secure_delete=ON")
            banco.execute("DROP TABLE IF EXISTS tentativas")
            banco.execute("DROP TABLE IF EXISTS sessoes")
        banco.execute("""CREATE TABLE IF NOT EXISTS sessoes (
            id TEXT PRIMARY KEY, expira INTEGER NOT NULL,
            usuario_id INTEGER NOT NULL REFERENCES usuarios(id)
        )""")
        banco.execute("CREATE INDEX IF NOT EXISTS sessoes_usuario ON sessoes(usuario_id)")
        banco.execute("CREATE TABLE IF NOT EXISTS tentativas (usuario_id INTEGER NOT NULL, instante INTEGER NOT NULL)")
        banco.execute("CREATE INDEX IF NOT EXISTS tentativas_usuario ON tentativas(usuario_id)")
    return caminho


def chave_sessao(sid):
    return hashlib.sha256(sid.encode()).hexdigest()


def somente_leitura():
    return getattr(g, "perfil", None) == "visualizador"


def configurar_autenticacao(app, config):
    db = preparar_autenticacao(config)
    # Mantém o custo de verificação para usuários desconhecidos ou inativos.
    hash_ficticio = "scrypt:32768:8:1$usuario-desconhecido$" + "0" * 128

    app.config.update(SECRET_KEY=config.segredo, SESSION_COOKIE_NAME="__Host-ifrn-gestao" if config.online else "ifrn-gestao",
                      SESSION_COOKIE_SECURE=config.online, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_PATH="/",
                      PERMANENT_SESSION_LIFETIME=timedelta(seconds=DURACAO), SESSION_REFRESH_EACH_REQUEST=False)

    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    @app.before_request
    def proteger():
        if request.endpoint == "login":
            return
        sid = session.get("sid")
        if sid:
            with closing(abrir_autenticacao(db)) as banco:
                conta = banco.execute("""
                    SELECT u.perfil FROM sessoes s JOIN usuarios u ON u.id=s.usuario_id
                    WHERE s.id=? AND s.expira>? AND u.ativo=1
                """, (chave_sessao(sid), int(time.time()))).fetchone()
            if conta:
                g.perfil = conta["perfil"]
                if somente_leitura() and not (
                    request.endpoint == "logout" and request.method == "POST"
                    or request.endpoint in CONSULTAS and request.method in ("GET", "HEAD")
                ):
                    registrar_recusa("permissao_insuficiente")
                    return jsonify(erro="Permissão insuficiente."), 403
                return
            session.clear()
        if request.method == "GET" and request.endpoint == "inicio":
            return redirect(url_for("login"))
        registrar_recusa("sessao_invalida" if sid else "sessao_ausente")
        return jsonify(erro="Autenticação necessária."), 401

    @app.route("/login", methods=["GET", "POST"])
    def login():
        aviso, status = None, 200
        if request.method == "POST":
            if "csrf" not in session:
                registrar_recusa("sessao_ausente")
                abort(403)
            validar_formulario(csrf)
            agora = int(time.time())
            usuario, senha = request.form.get("usuario", ""), request.form.get("senha", "")
            with closing(abrir_autenticacao(db)) as banco, banco:
                banco.execute("BEGIN IMMEDIATE")
                conta = banco.execute("SELECT * FROM usuarios WHERE usuario=? AND ativo=1", (usuario,)).fetchone()
                chave = conta["id"] if conta else 0
                banco.execute("DELETE FROM tentativas WHERE instante <= ?", (agora-JANELA,))
                bloqueado = banco.execute("SELECT COUNT(*) FROM tentativas WHERE usuario_id=?", (chave,)).fetchone()[0] >= TENTATIVAS
                if not bloqueado:
                    banco.execute("INSERT INTO tentativas VALUES (?,?)", (chave, agora))
            if bloqueado:
                registrar_recusa("limite_login")
                return render_template_string(LOGIN, csrf=csrf(), aviso="Aguarde antes de tentar novamente."), 429, {"Retry-After": str(JANELA)}
            valida = check_password_hash(conta["hash_senha"] if conta else hash_ficticio, senha[:256])
            sid = None
            if valida and conta and len(senha) <= 256:
                with closing(abrir_autenticacao(db)) as banco, banco:
                    banco.execute("BEGIN IMMEDIATE")
                    vigente = banco.execute("SELECT * FROM usuarios WHERE id=?", (chave,)).fetchone()
                    if vigente == conta:
                        sid = secrets.token_urlsafe(32)
                        banco.execute("DELETE FROM sessoes WHERE expira<=? OR id=?",
                                      (agora, chave_sessao(session.get("sid", ""))))
                        banco.execute("INSERT INTO sessoes VALUES (?,?,?)", (chave_sessao(sid), agora+DURACAO, chave))
                        banco.execute("DELETE FROM tentativas WHERE usuario_id=?", (chave,))
            if sid:
                session.clear()
                session["sid"] = sid
                session.permanent = True
                csrf()
                return redirect(url_for("inicio"), code=303)
            registrar_recusa("credenciais_invalidas")
            aviso, status = "Credenciais inválidas.", 401
        return render_template_string(LOGIN, csrf=csrf(), aviso=aviso), status

    @app.post("/logout")
    def logout():
        validar_formulario(csrf)
        with closing(abrir_autenticacao(db)) as banco, banco:
            banco.execute("DELETE FROM sessoes WHERE id=?", (chave_sessao(session["sid"]),))
        session.clear()
        return redirect(url_for("login"), code=303)

    return csrf


def registrar_recusa(motivo):
    current_app.logger.warning("gestao_recusa motivo=%s endpoint=%s", motivo, request.endpoint or "desconhecido")


def validar_csrf(recebido, esperado):
    if not secrets.compare_digest(recebido.encode(), esperado.encode()):
        registrar_recusa("csrf_invalido")
        abort(403)


def validar_origem():
    if request.headers.get("Origin") not in (None, request.host_url.rstrip("/")):
        registrar_recusa("origem_invalida")
        abort(403)


def validar_formulario(csrf):
    validar_csrf(request.form.get("csrf", ""), csrf())
    validar_origem()
