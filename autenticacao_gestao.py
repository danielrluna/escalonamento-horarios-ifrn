"""Login de administrador e revogação de sessões no estado privado da instância."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import timedelta

from flask import abort, current_app, jsonify, redirect, render_template_string, request, session, url_for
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


def configurar_autenticacao(app, config):
    controle = config.controle
    controle.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = controle / "autenticacao.sqlite"
    hash_senha = config.senha_arquivo.read_text().strip()
    if not hash_senha.startswith("scrypt:32768:8:1$") or hash_senha.count("$") != 2:
        raise ValueError("Gere o hash de senha com administrar_gestao.py senha.")
    credencial = hashlib.sha256(hash_senha.encode()).hexdigest()
    with closing(sqlite3.connect(db)) as banco, banco:
        banco.execute("CREATE TABLE IF NOT EXISTS tentativas (instante INTEGER NOT NULL)")
        banco.execute("CREATE TABLE IF NOT EXISTS sessoes (id TEXT PRIMARY KEY, expira INTEGER NOT NULL, credencial TEXT NOT NULL)")
    db.chmod(0o600)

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
            with closing(sqlite3.connect(db)) as banco:
                if banco.execute("SELECT 1 FROM sessoes WHERE id=? AND expira>? AND credencial=?",
                                 (sid, int(time.time()), credencial)).fetchone():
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
            with closing(sqlite3.connect(db)) as banco, banco:
                banco.execute("BEGIN IMMEDIATE")
                banco.execute("DELETE FROM tentativas WHERE instante <= ?", (agora-JANELA,))
                bloqueado = banco.execute("SELECT COUNT(*) FROM tentativas").fetchone()[0] >= TENTATIVAS
                if not bloqueado:
                    banco.execute("INSERT INTO tentativas VALUES (?)", (agora,))
            if bloqueado:
                return render_template_string(LOGIN, csrf=csrf(), aviso="Aguarde antes de tentar novamente."), 429, {"Retry-After": str(JANELA)}
            usuario, senha = request.form.get("usuario",""), request.form.get("senha","")
            valida = check_password_hash(hash_senha, senha[:256])
            if valida and len(senha) <= 256 and secrets.compare_digest(usuario.encode(), config.administrador.encode()):
                sid = secrets.token_urlsafe(32)
                with closing(sqlite3.connect(db)) as banco, banco:
                    banco.execute("DELETE FROM sessoes WHERE expira<=? OR credencial<>? OR id=?",
                                  (agora, credencial, session.get("sid","")))
                    banco.execute("INSERT INTO sessoes VALUES (?,?,?)", (sid, agora+DURACAO, credencial))
                    banco.execute("DELETE FROM tentativas")
                session.clear()
                session["sid"] = sid
                session.permanent = True
                csrf()
                return redirect(url_for("inicio"), code=303)
            aviso, status = "Credenciais inválidas.", 401
        return render_template_string(LOGIN, csrf=csrf(), aviso=aviso), status

    @app.post("/logout")
    def logout():
        validar_formulario(csrf)
        with closing(sqlite3.connect(db)) as banco,banco:
            banco.execute("DELETE FROM sessoes WHERE id=?", (session["sid"],))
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
