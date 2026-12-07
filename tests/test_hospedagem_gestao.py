import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from werkzeug.security import generate_password_hash

from administrar_gestao import ficticio, gerenciar_usuarios
from configuracao_gestao import Configuracao, RAIZ, carregar_configuracao
from gestao_historico import abrir, atual, inserir
from historico_docentes import conectar, gravar_pagina_turmas
from servir_historico import criar_app
from snapshots_gestao import (
    PAPEIS, base_instancia, comparar, exportar, extrair, gravar_json,
    recuperar, restaurar, sem_laterais, substituir, trava_instancia,
)

HTTPS = "https://gestao.example.test"
SENHA = "Senha exclusivamente ficticia 2027"
SEGREDO = " Chave ficticia somente para teste 1234 *! "*2


def incluir_grade_ficticia(config):
    titulo = dict(texto="Turma Fictícia - Carga Horária da Turma no módulo: 1 h/a (1 alocadas)", linhas=1, colunas=6)
    linhas = [
        ("Horários", "Segunda", "Terça", "Quarta", "Quinta", "Sexta"),
        ("07:00 - 07:45", "Docente Fictício - Disciplina Fictícia", "", "", "", ""),
    ]
    grade = [[titulo], *[[dict(texto=c, linhas=1, colunas=1) for c in linha] for linha in linhas]]
    with closing(conectar(config.bancos[0])) as banco:
        gravar_pagina_turmas(banco, "2026.2", "ORIGEM-PRIVADA", {"eventos": [{"tipo": "tabela", "dados": grade}]})


class HospedagemTest(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)
        self.local = self.config("local")
        with redirect_stdout(io.StringIO()):
            ficticio(self.local)

    def config(self, instancia):
        pasta = self.raiz/instancia
        pasta.mkdir()
        return Configuracao(bancos=tuple(pasta/f"{p}.sqlite" for p in PAPEIS), backups=pasta/"backups",
                             controle=pasta/"controle",instancia=instancia)

    def web(self, config):
        return criar_app(*config.bancos[:2],banco_ofertas=config.bancos[2],configuracao=config).test_client()

    def login(self, cliente, senha=SENHA, usuario="admin"):
        pagina = cliente.get("/login",base_url=HTTPS)
        csrf = re.search(r'name="csrf" value="([^"]+)"',pagina.text)[1]
        return cliente.post("/login",base_url=HTTPS,data={"csrf":csrf,"usuario":usuario,"senha":senha})

    def online(self):
        arquivo = self.raiz/"senha.hash"
        arquivo.write_text(generate_password_hash(SENHA,method="scrypt:32768:8:1"))
        arquivo.chmod(0o600)
        return replace(self.local,ambiente="online",instancia="teste-online",autenticar=True,senha_arquivo=arquivo,
                       segredo=SEGREDO,host="gestao.example.test",importar_cadastros=False)

    def test_local_loopback_e_operacoes(self):
        cliente = self.web(self.local)
        self.assertEqual(cliente.get("/",environ_overrides={"REMOTE_ADDR":"192.0.2.10"}).status_code,403)
        home = cliente.get("/")
        self.assertIn('data-importacoes="sim"',home.text)
        csrf = re.search(r'name="token-local" content="([^"]+)"',home.text)[1]
        cab = {"X-Gestao-Local":csrf}
        p = cliente.post("/api/previa",headers=cab,json={"tipo":"novo_docente","docente":{"nome":"Pessoa Fictícia"}})
        self.assertEqual(p.status_code,200,p.json)
        c = cliente.post("/api/confirmar",headers=cab,json={"chave":p.json["chave"]})
        self.assertEqual(c.status_code,200,c.json)
        e = cliente.get("/api/estado").json
        self.assertTrue(any(d["nome"] == "Pessoa Fictícia" for d in e["docentes"]))
        self.assertEqual(cliente.get(f"/api/auditoria/{e['revisao']}").status_code,200)
        self.assertEqual(cliente.post("/api/desfazer",headers=cab,json={"revisao":e["revisao"]}).status_code,200)
        self.assertFalse(any(d["nome"] == "Pessoa Fictícia" for d in cliente.get("/api/estado").json["docentes"]))

    def test_inconsistencias_no_cadastro_apos_corrigir_e_desfazer(self):
        incluir_grade_ficticia(self.local)
        with closing(abrir(self.local.bancos[1])) as banco, banco:
            r = atual(banco)
            dados = json.loads(r["dados"])
            periodo = [dict(inicio="2026.2", fim="2026.2", evidencia="Evidência fictícia")]
            dados["docentes"] = [
                dict(id="origem", nome="Docente Fictício", ingresso="2027.1", periodos=[]),
                dict(id="destino", nome="Docente Destino", periodos=periodo),
            ]
            inserir(banco, r["id"], "Preparação fictícia", dados)
        cliente = self.web(self.local)
        csrf = re.search(r'name="token-local" content="([^"]+)"', cliente.get("/").text)[1]
        cab = {"X-Gestao-Local": csrf}

        def conferir(pendentes, resolvidas, situacao_origem, situacao_destino):
            estado = cliente.get("/api/estado").json
            docentes = {d["id"]: d for d in estado["docentes"]}
            origem, destino = docentes["origem"], docentes["destino"]
            self.assertEqual(origem["situacao_validacao"], situacao_origem)
            self.assertEqual(destino["situacao_validacao"], situacao_destino)
            self.assertEqual(estado["acervo"]["inconsistencias"], 1)
            self.assertEqual(len(estado["inconsistencias"]), 1)
            ocorrencia = estado["inconsistencias"][0]
            self.assertEqual(ocorrencia["estado_original"], "antes_ingresso")
            self.assertEqual(ocorrencia["revisao_temporal"], "resolvida" if resolvidas else "pendente")
            self.assertEqual(ocorrencia["docente_corrigido"], destino["nome"] if resolvidas else None)
            self.assertEqual((estado["acervo"]["pendentes"], estado["acervo"]["resolvidas"]),
                             (pendentes, resolvidas))
            historico = json.loads(re.search(r'id="dados">(.*?)</script>', cliente.get("/historico").text)[1])
            indicador = historico["indicadores_temporais"]["origem"]
            semestre = next(s for s in indicador["serie"] if s["semestre"] == "2026.2")
            for campo, esperado in (("inconsistencias_pendentes", pendentes),
                                   ("inconsistencias_resolvidas", resolvidas)):
                self.assertEqual(origem[campo], esperado)
                self.assertEqual(destino[campo], 0)
                self.assertEqual(estado["validacao_historica"][campo]["origem"], esperado)
                self.assertEqual(indicador[campo], esperado)
                self.assertEqual(semestre[campo], esperado)
            self.assertEqual(historico["original"]["aulas"][0]["docente"], origem["nome"])
            self.assertEqual(historico["auditoria_temporal"][0]["chave_atribuicao"], ocorrencia["chave_atribuicao"])
            return estado

        inicial = conferir(1, 0, "inconsistente", "pendente")
        previa = cliente.post("/api/previa", headers=cab, json={"tipo": "regra", "regra": {
            "nome_original": "Docente Fictício", "docente_corrigido": "destino",
            "semestre_inicio": "2026.2", "semestre_fim": "2026.2",
            "justificativa": "Correção fictícia", "evidencia": "Evidência fictícia",
        }})
        self.assertEqual(previa.status_code, 200, previa.json)
        self.assertEqual(cliente.get("/api/estado").json["revisao"], inicial["revisao"])
        confirmacao = cliente.post("/api/confirmar", headers=cab, json={"chave": previa.json["chave"]})
        self.assertEqual(confirmacao.status_code, 200, confirmacao.json)
        corrigido = conferir(0, 1, "pendente", "confirmado")
        desfeito = cliente.post("/api/desfazer", headers=cab, json={"revisao": corrigido["revisao"]})
        self.assertEqual(desfeito.status_code, 200, desfeito.json)
        conferir(1, 0, "inconsistente", "pendente")
        auditoria = cliente.get(f"/api/auditoria/{corrigido['revisao']}")
        self.assertEqual(auditoria.status_code, 200)
        self.assertEqual(auditoria.json["dados"]["correcoes"][0]["justificativa"], "Correção fictícia")

    def test_online_autenticacao_csrf_e_funcionalidades(self):
        config = self.online()
        cliente = self.web(config)
        self.assertEqual(cliente.get("/",base_url=HTTPS).status_code,302)
        self.assertEqual(cliente.get("/login",base_url=HTTPS.replace("https:","http:")).status_code,400)
        for caminho in ("/api/estado","/historico","/backup/json","/api/auditoria/1","/gestao.js","/gestao.sqlite"):
            self.assertEqual(cliente.get(caminho,base_url=HTTPS).status_code,401)
        self.assertEqual(cliente.post("/backup/snapshot",base_url=HTTPS).status_code,401)
        self.assertEqual(cliente.post("/login",base_url=HTTPS,data={"senha":SENHA}).status_code,403)
        resposta = self.login(cliente)
        self.assertEqual(resposta.status_code,303)
        cookie = resposta.headers["Set-Cookie"]
        for trecho in ("__Host-ifrn-gestao=","Secure","HttpOnly","SameSite=Lax"):
            self.assertIn(trecho,cookie)
        home = cliente.get("/",base_url=HTTPS)
        self.assertIn('data-importacoes="nao"',home.text)
        self.assertIn("max-age=",home.headers["Strict-Transport-Security"])
        historico = cliente.get("/historico?modo=turma",base_url=HTTPS)
        self.assertEqual(historico.status_code,200)
        nonce = re.search(r'<script nonce="([^"]+)"',historico.text)[1]
        self.assertIn(f"'nonce-{nonce}'",historico.headers["Content-Security-Policy"])
        csrf = re.search(r'name="token-local" content="([^"]+)"',home.text)[1]
        cab = {"X-Gestao-Local":csrf}
        self.assertEqual(cliente.post("/api/previa",base_url=HTTPS,json={}).status_code,403)
        self.assertEqual(cliente.post("/api/previa",base_url=HTTPS,json={},headers={**cab,"Origin":"https://other.test"}).status_code,403)
        for tipo in ("csv","json","capturar_sadhi","escalonar"):
            self.assertIn(cliente.post("/api/previa",base_url=HTTPS,headers=cab,json={"tipo":tipo}).status_code,(400,403))
        self.assertEqual(cliente.get("/gestao.sqlite",base_url=HTTPS).status_code,404)
        cidade = {"tipo":"cidade","campos":{"nome":"Cidade Fictícia","uf":"RN","distancia_km":2}}
        p = cliente.post("/api/previa",base_url=HTTPS,headers=cab,json=cidade)
        self.assertEqual(p.status_code,200,p.json)
        outro = cliente.application.test_client()
        self.assertEqual(self.login(outro).status_code,303)
        tela = outro.get("/",base_url=HTTPS)
        csrf_outro = re.search(r'name="token-local" content="([^"]+)"',tela.text)[1]
        self.assertEqual(outro.post("/api/confirmar",base_url=HTTPS,json={"chave":p.json["chave"]},
                         headers={"X-Gestao-Local":csrf_outro}).status_code,409)
        self.assertEqual(cliente.post("/api/confirmar",base_url=HTTPS,headers=cab,
                                      json={"chave":p.json["chave"]}).status_code,200)
        self.assertEqual(cliente.post("/backup/snapshot",base_url=HTTPS,data={}).status_code,403)
        backup = cliente.post("/backup/snapshot",base_url=HTTPS,data={"csrf":csrf})
        self.assertEqual(backup.status_code,200,backup.text if backup.status_code != 200 else "")
        pacote = self.raiz/"download.zip"
        pacote.write_bytes(backup.data)
        manifesto = extrair(pacote,self.raiz/"download")
        self.assertEqual(manifesto["ambiente"],"online")
        backup.close()
        oferta = next(d for d in cliente.get("/api/estado",base_url=HTTPS).json["docentes"] if d["elegivel_alvo"])
        validacao = cliente.post("/api/previa",base_url=HTTPS,headers=cab,json={
            "tipo":"validar_periodos","celulas":[{"id":oferta["id"],"semestre":"2026.2"}],
            "valor":"atuacao","fonte":"operador","observacoes":"Validação fictícia"})
        self.assertEqual(validacao.status_code,200,validacao.json)
        confirmacao = cliente.post("/api/confirmar",base_url=HTTPS,headers=cab,json={"chave":validacao.json["chave"]})
        self.assertEqual(confirmacao.status_code,200,confirmacao.json)
        revisao = confirmacao.json["revisao"]
        auditoria = cliente.get(f"/api/auditoria/{revisao}",base_url=HTTPS).json
        docente = next(d for d in auditoria["dados"]["docentes"] if d["id"] == oferta["id"])
        self.assertEqual(docente["validacao_por_semestre"]["2026.2"]["valor"],"atuacao")
        self.assertEqual(cliente.post("/api/desfazer",base_url=HTTPS,headers=cab,json={"revisao":revisao}).status_code,200)
        self.assertEqual(cliente.get("/backup/json",base_url=HTTPS).status_code,200)
        self.assertEqual(cliente.post("/logout",base_url=HTTPS,data={"csrf":csrf}).status_code,303)
        self.assertEqual(cliente.get("/api/estado",base_url=HTTPS).status_code,401)

    def test_login_recusa_sem_expor_dados(self):
        cliente = self.web(self.online())
        formulario = {"csrf":"token-incorreto-ficticio","usuario":"admin","senha":SENHA}
        with self.assertLogs(cliente.application.logger,level="WARNING") as logs:
            self.assertEqual(cliente.post("/login",base_url=HTTPS,data=formulario).status_code,403)
            pagina = cliente.get("/login",base_url=HTTPS)
            self.assertEqual(pagina.headers["Referrer-Policy"], "same-origin")
            self.assertEqual(cliente.post("/login",base_url=HTTPS,data=formulario).status_code,403)
            csrf = re.search(r'name="csrf" value="([^"]+)"',pagina.text)[1]
            self.assertEqual(cliente.get("/favicon.ico",base_url=HTTPS).status_code,401)
            for origem in ("null","https://other.test"):
                self.assertEqual(cliente.post("/login",base_url=HTTPS,data={**formulario,"csrf":csrf},
                                              headers={"Origin":origem}).status_code,403)
        self.assertEqual([linha.rsplit("motivo=",1)[1] for linha in logs.output],[
            "sessao_ausente endpoint=login","csrf_invalido endpoint=login",
            "sessao_ausente endpoint=desconhecido","origem_invalida endpoint=login","origem_invalida endpoint=login",
        ])
        self.assertFalse(any(v in "\n".join(logs.output) for v in (SENHA,csrf,formulario["csrf"],"https://other.test")))
        self.assertEqual(cliente.post("/login",base_url=HTTPS,data={**formulario,"csrf":csrf},
                                      headers={"Origin":HTTPS}).status_code,303)

    def test_limite_persistente_de_login(self):
        config = self.online()
        for _ in range(5):
            self.assertEqual(self.login(self.web(config),"incorreta").status_code,401)
        self.assertEqual(self.login(self.web(config)).status_code,429)

    def usuarios(self, config, acao, usuario="leitor", senha=SENHA, **opcoes):
        with patch("getpass.getpass", return_value=senha), redirect_stdout(io.StringIO()) as saida:
            gerenciar_usuarios(config, SimpleNamespace(acao=acao, usuario=usuario, **opcoes))
        return saida.getvalue()

    def test_migracao_e_contas_privadas(self):
        config = self.online()
        config.controle.mkdir(exist_ok=True)
        arquivo = config.controle / "autenticacao.sqlite"
        legado = config.senha_arquivo.read_text()
        # Simula um banco e um cookie emitidos pela aplicação anterior.
        with closing(sqlite3.connect(arquivo)) as db, db:
            db.execute("CREATE TABLE sessoes (id TEXT PRIMARY KEY, expira INTEGER, credencial TEXT)")
            db.execute("CREATE TABLE tentativas (instante INTEGER)")
            db.execute("INSERT INTO sessoes VALUES ('anterior',9999999999,'credencial fictícia')")
        cliente = self.web(config)
        with cliente.session_transaction(base_url=HTTPS) as sessao:
            sessao["sid"] = "anterior"
        self.assertEqual(cliente.get("/api/estado", base_url=HTTPS).status_code, 401)
        self.assertEqual(self.login(cliente).status_code, 303)
        with closing(sqlite3.connect(arquivo)) as db:
            self.assertEqual(db.execute("SELECT hash_senha FROM usuarios").fetchone()[0], legado)
        self.usuarios(config, "criar", nome="Pessoa Leitor", perfil="visualizador")
        self.usuarios(config, "nome", nome="Nome de Exibição")
        with self.assertRaisesRegex(ValueError, "já existe"):
            self.usuarios(config, "criar", nome="Duplicado", perfil="administrador")
        with self.assertRaisesRegex(ValueError, "última conta"):
            self.usuarios(config, "desativar", usuario="admin")
        with self.assertRaisesRegex(ValueError, "última conta"):
            self.usuarios(config, "perfil", usuario="admin", perfil="visualizador")
        self.assertIn("Nome de Exibição", self.usuarios(config, "listar"))
        self.assertNotIn(legado, self.usuarios(config, "listar"))
        # Reinicialização usa a tabela, mesmo sem o arquivo legado.
        config.senha_arquivo.unlink()
        self.assertEqual(self.login(self.web(config)).status_code, 303)
        backup = self.raiz / "usuarios.sqlite"
        self.usuarios(config, "backup", destino=backup)
        with closing(sqlite3.connect(backup)) as copia:
            self.assertEqual(copia.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall(),
                             [("usuarios",)])
        controle_recuperado = self.raiz / "recuperado"
        controle_recuperado.mkdir()
        (controle_recuperado / arquivo.name).write_bytes(backup.read_bytes())
        recuperado = self.web(replace(config, controle=controle_recuperado))
        self.assertEqual(self.login(recuperado, usuario="leitor").status_code, 303)

    def test_visualizador_consultas_projecao_e_bloqueios(self):
        config = self.online()
        incluir_grade_ficticia(config)
        with closing(abrir(config.bancos[1])) as banco, banco:
            r = atual(banco)
            dados = json.loads(r["dados"])
            dados.update(
                docentes=[dict(id="cadastro-privado", nome="Docente Fictício", classificacao="real",
                               id_sadhi="sadhi:9000", situacao="afastado", evidencia="EVIDENCIA-PRIVADA",
                               aliases=["ALIAS-PRIVADO"], periodos=[dict(inicio="2026.1", fim="2026.2")])],
                cidades={"cidade": dict(nome="Cidade Fictícia", uf="RN", distancia_km=12, fonte="FONTE-PRIVADA")},
                residencias={"cadastro-privado": "cidade"},
                grupos_rodizio={"grupo": dict(nome="Grupo Fictício", observacoes="OBSERVACAO-PRIVADA")},
                atributos_prioridade={"2027.1": {"cadastro-privado": dict(grupo_id="grupo", reducao=True, horas_reducao=2)}},
            )
            revisao = inserir(banco, r["id"], "AUDITORIA-PRIVADA", dados)
        admin = self.web(config)
        self.usuarios(config, "criar", nome="Leitor", perfil="visualizador")
        cliente = admin.application.test_client()
        self.assertEqual(self.login(cliente, usuario="leitor").status_code, 303)
        self.assertEqual(self.login(admin).status_code, 303)
        antes = [p.read_bytes() for p in config.bancos]
        home = cliente.get("/", base_url=HTTPS)
        self.assertIn('data-somente-leitura="sim"', home.text)
        self.assertIn("Somente leitura", home.text)
        self.assertIn('data-exportacoes="nao"', home.text)
        self.assertNotIn("Set-Cookie", cliente.get("/favicon.ico", base_url=HTTPS).headers)
        csrf = re.search(r'name="token-local" content="([^"]+)"', home.text)[1]
        consulta = cliente.get("/api/estado?alvo=2027.1", base_url=HTTPS)
        self.assertEqual(consulta.status_code, 200, consulta.text)
        self.assertEqual(consulta.json["docentes"][0]["validacao_por_semestre"]["2026.2"]["valor"], "atuacao")
        docente = consulta.json["docentes"][0]
        self.assertEqual((docente["inconsistencias_pendentes"], docente["inconsistencias_resolvidas"]), (0, 0))
        self.assertNotIn("inconsistencias", consulta.json)
        self.assertEqual(consulta.json["cidades"][0]["nome"], "Cidade Fictícia")
        self.assertEqual(consulta.json["grupos_rodizio"]["grupo"], {"nome": "Grupo Fictício"})
        self.assertEqual(consulta.json["atributos_prioridade"][0]["atributos"], {"grupo_id": "grupo"})
        self.assertTrue({"auditoria", "funil", "problemas_grade", "regras", "desfazivel", "revisao"}.isdisjoint(consulta.json))
        for recurso in ("/gestao.js", "/site.css"):
            with closing(cliente.get(recurso, base_url=HTTPS)) as resposta:
                self.assertEqual(resposta.status_code, 200)
        for modo in ("turma", "docente"):
            resposta = cliente.get(f"/historico?modo={modo}&revisao={revisao}", base_url=HTTPS)
            self.assertEqual(resposta.status_code, 200)
            visao = json.loads(re.search(r'id="dados">(.*?)</script>', resposta.text)[1])
            self.assertTrue({"cadastro", "auditoria_temporal", "divergencias_turmas"}.isdisjoint(visao))
            aula = visao["aulas"][0]
            self.assertEqual(aula["docente"], "Docente Fictício")
            self.assertEqual(aula["turmas"][0]["nome"], "Turma Fictícia")
            self.assertTrue({"captura_id", "referencia", "origem", "id_docente"}.isdisjoint(aula))
            self.assertIn(aula["chave_docente"], visao["evolucao"])
            for privado in ("PRIVADA", "PRIVADO", "sadhi:9000", "cadastro-privado", "horas_reducao"):
                self.assertNotIn(privado, consulta.text + resposta.text)
        for rota in (f"/api/auditoria/{revisao}", "/backup/json", "/backup/docentes.csv",
                     "/backup/correcoes.csv", "/backup/snapshot", "/diagnostico", "/api/usuarios"):
            self.assertEqual(cliente.get(rota, base_url=HTTPS).status_code, 403, rota)
        for rota in ("/api/previa", "/api/confirmar", "/api/desfazer", "/api/estado"):
            self.assertEqual(cliente.post(rota, base_url=HTTPS, json={"revisao": revisao},
                                          headers={"X-Gestao-Local": csrf, "Origin": HTTPS}).status_code, 403, rota)
        self.assertEqual(cliente.post("/backup/snapshot", base_url=HTTPS,
                                      data={"csrf": csrf}, headers={"Origin": HTTPS}).status_code, 403)
        self.assertEqual([p.read_bytes() for p in config.bancos], antes)
        self.assertEqual(admin.get(f"/api/auditoria/{revisao}", base_url=HTTPS).status_code, 200)
        self.assertEqual(cliente.post("/logout", base_url=HTTPS, data={"csrf": csrf}).status_code, 303)
        self.assertEqual(cliente.get("/api/estado", base_url=HTTPS).status_code, 401)

    def test_revogacao_ativacao_perfil_e_limite_por_conta(self):
        config = self.online()
        admin = self.web(config)
        self.usuarios(config, "criar", nome="Leitor", perfil="visualizador")
        leitor = admin.application.test_client()
        for _ in range(5):
            self.assertEqual(self.login(leitor, "incorreta", "leitor").status_code, 401)
        self.assertEqual(self.login(leitor, usuario="leitor").status_code, 429)
        self.assertEqual(self.login(admin).status_code, 303)
        nova_senha = "Outra senha ficticia de teste"
        self.usuarios(config, "senha", senha=nova_senha)
        self.assertEqual(self.login(leitor, usuario="leitor").status_code, 401)
        self.assertEqual(self.login(leitor, nova_senha, "leitor").status_code, 303)
        segundo = admin.application.test_client()
        self.assertEqual(self.login(segundo, nova_senha, "leitor").status_code, 303)
        for acao, opcoes in (("perfil", {"perfil":"administrador"}), ("revogar", {}), ("desativar", {})):
            self.usuarios(config, acao, **opcoes)
            for navegador in (leitor, segundo):
                self.assertEqual(navegador.get("/api/estado", base_url=HTTPS).status_code, 401)
                if acao != "desativar":
                    self.assertEqual(self.login(navegador, nova_senha, "leitor").status_code, 303)
        self.assertEqual(self.login(leitor, nova_senha, "leitor").status_code, 401)
        self.usuarios(config, "ativar")
        self.assertEqual(self.login(leitor, nova_senha, "leitor").status_code, 303)
        self.assertEqual(leitor.get("/api/auditoria/1", base_url=HTTPS).status_code, 200)
        self.usuarios(config, "perfil", perfil="visualizador")
        self.assertEqual(leitor.get("/api/estado", base_url=HTTPS).status_code, 401)
        self.assertEqual(self.login(leitor, nova_senha, "leitor").status_code, 303)
        self.assertEqual(leitor.get("/api/auditoria/1", base_url=HTTPS).status_code, 403)
        self.usuarios(config, "senha", usuario="leitor", senha=SENHA)
        self.assertEqual(leitor.get("/api/estado", base_url=HTTPS).status_code, 401)
        self.assertEqual(self.login(leitor, usuario="leitor").status_code, 303)
        self.assertEqual(admin.get("/api/auditoria/1", base_url=HTTPS).status_code, 200)

    def test_restauracao_docente_preserva_cadastro_e_sessoes(self):
        config = self.online()
        admin = self.web(config)
        self.usuarios(config, "criar", nome="Leitor", perfil="visualizador")
        leitor = admin.application.test_client()
        self.assertEqual(self.login(leitor, usuario="leitor").status_code, 303)
        arquivo, pasta, manifesto = self.snapshot(config, "docentes")
        with zipfile.ZipFile(arquivo) as zipado:
            self.assertNotIn("autenticacao.sqlite", zipado.namelist())
        self.editar(config, "Mudança fictícia posterior")
        auth = config.controle / "autenticacao.sqlite"
        antes = auth.read_bytes()
        with trava_instancia(config, exclusiva=True):
            decisao, destino = comparar(config, manifesto, None, recuperar_backup=True)
            self.assertNotEqual(decisao, "conteudo-identico")
            restaurar(config, pasta, manifesto, destino, adotar_base=False)
        self.assertEqual(auth.read_bytes(), antes)
        estado = leitor.get("/api/estado", base_url=HTTPS)
        self.assertEqual(estado.status_code, 200)
        self.assertNotIn("Mudança fictícia posterior", estado.text)
        self.assertEqual(self.login(admin).status_code, 303)

    def test_perfis_wsgi_e_comando_local(self):
        config = self.online()
        dados = dict(ambiente="online",instancia=config.instancia,host=config.host,senha_arquivo=str(config.senha_arquivo),
                     controle=str(config.controle),backups=str(config.backups),
                     **dict(zip(("banco_historico","banco_gestao","banco_ofertas"),map(str,config.bancos))))
        caminho = self.raiz/"config.json"
        caminho.write_text(json.dumps(dados))
        caminho.chmod(0o600)
        env = {**os.environ,"HORARIO_CONFIG":str(caminho),"HORARIO_SECRET_KEY":SEGREDO,"PYTHONPATH":str(RAIZ)}
        bancos_antes = [p.read_bytes() for p in config.bancos]
        programa = "import sys, wsgi; assert wsgi.application and 'playwright' not in sys.modules and 'ortools' not in sys.modules"
        subprocess.run([sys.executable,"-c",programa],env=env,cwd=self.raiz,check=True,capture_output=True)
        self.assertEqual([p.read_bytes() for p in config.bancos],bancos_antes)
        dados.update(autenticar=False)
        caminho.write_text(json.dumps(dados))
        with self.assertRaises(ValueError):
            carregar_configuracao(caminho,exigir_online=True)
        dados.update(ambiente="local")
        caminho.write_text(json.dumps(dados))
        programa = ("import runpy,sys; from unittest.mock import patch; "
                    f"sys.argv=['servir_historico.py','--config',{str(caminho)!r}]; "
                    "p=patch('flask.Flask.run'); run=p.start(); "
                    f"runpy.run_path({str(RAIZ/'servir_historico.py')!r},run_name='__main__'); "
                    "run.assert_called_once_with(host='127.0.0.1',port=8765,debug=False)")
        subprocess.run([sys.executable,"-c",programa],env=env,cwd=self.raiz,check=True,capture_output=True)

    def snapshot(self, config, nome):
        arquivo = self.raiz/f"{nome}.zip"
        with trava_instancia(config),arquivo.open("wb") as saida:
            manifesto = exportar(config,saida)
        pasta = self.raiz/nome
        self.assertEqual(extrair(arquivo,pasta),manifesto)
        return arquivo,pasta,manifesto

    def editar(self,config,nome):
        with closing(abrir(config.bancos[1])) as db,db:
            r = atual(db)
            dados = json.loads(r["dados"])
            dados["docentes"].append({"id":nome,"nome":nome})
            inserir(db,r["id"],"Fixture",dados)

    def test_snapshots_base_divergencia_e_recuperacao(self):
        _,pasta,base = self.snapshot(self.local,"base")
        destino = self.config("destino")
        with trava_instancia(destino,exclusiva=True):
            decisao,atualizado = comparar(destino,base,None)
            self.assertEqual(decisao,"instalacao-inicial")
            restaurar(destino,pasta,base,atualizado)
        with trava_instancia(self.local):
            gravar_json(self.local.controle/"base.json",base)
        self.editar(self.local,"Pessoa da origem")
        _,pasta_nova,novo = self.snapshot(self.local,"novo")
        self.assertEqual(novo["snapshot_base"],base["id"])
        with trava_instancia(destino,exclusiva=True):
            decisao,anterior = comparar(destino,novo,base)
            self.assertEqual(decisao,"avanco-a-partir-da-base-comum")
            original = substituir
            def falhar_uma_vez(pasta,config):
                if pasta == pasta_nova:
                    original(pasta,replace(config,bancos=config.bancos[:2]))
                    raise OSError("Falha após substituir parte do conjunto")
                return original(pasta,config)
            with patch("snapshots_gestao.substituir",side_effect=falhar_uma_vez),self.assertRaises(OSError):
                restaurar(destino,pasta_nova,novo,anterior)
            self.assertEqual(comparar(destino,base,base)[0],"conteudo-identico")
            self.assertEqual(base_instancia(destino)["id"],base["id"])
            self.assertFalse((destino.controle/"restauracao.json").exists())
            # Simula interrupção que não executa o rollback no mesmo processo.
            with patch("snapshots_gestao.substituir",side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
                restaurar(destino,pasta_nova,novo,anterior)
        with self.assertRaises(ValueError),trava_instancia(destino):
            pass
        with trava_instancia(destino,exclusiva=True,recuperar=True):
            recuperar(destino)
        self.editar(destino,"Pessoa do destino")
        with self.assertRaisesRegex(ValueError,"mudou desde a base"),trava_instancia(destino,exclusiva=True):
            comparar(destino,novo,base)
        _,_,independente = self.snapshot(destino,"divergente")
        self.assertEqual(independente["bancos"]["gestao"]["revisao"],novo["bancos"]["gestao"]["revisao"])
        self.assertNotEqual(independente["bancos"]["gestao"]["logico_sha256"],novo["bancos"]["gestao"]["logico_sha256"])

    def test_cli_previa_transferencia_e_base(self):
        pacote,_,base = self.snapshot(self.local,"cli-base")
        destino = self.config("cli-destino")
        config = self.raiz/"cli.json"
        config.write_text(json.dumps(dict(ambiente="local",autenticar=False,instancia=destino.instancia,
                           backups=str(destino.backups),controle=str(destino.controle),
                           **dict(zip(("banco_historico","banco_gestao","banco_ofertas"),map(str,destino.bancos))))))
        def comando(*args):
            return subprocess.run([sys.executable,str(RAIZ/"administrar_gestao.py"),"--config",str(config),*map(str,args)],
                                  cwd=self.raiz,check=True,capture_output=True,text=True).stdout
        self.assertIn("instalacao-inicial",comando("restaurar",pacote))
        self.assertFalse(any(p.exists() for p in destino.bancos))
        self.assertIn("Restauração confirmada",comando("restaurar",pacote,"--confirmar",base["id"]))
        with trava_instancia(self.local):
            gravar_json(self.local.controle/"base.json",base)
        self.editar(self.local,"Pessoa nova da origem")
        pacote,_,novo = self.snapshot(self.local,"cli-avanco")
        self.assertIn("avanco-a-partir-da-base-comum",comando("restaurar",pacote))
        self.assertEqual(base_instancia(destino)["id"],base["id"])
        self.assertIn("Restauração confirmada",comando("restaurar",pacote,"--confirmar",novo["id"]))
        self.assertEqual(base_instancia(destino)["id"],novo["id"])
        self.assertEqual(len(list(destino.backups.glob("antes-*.horario-snapshot.zip"))),1)

    def test_wal_integridade_e_lock(self):
        with closing(sqlite3.connect(self.local.bancos[1])) as db:
            db.execute("PRAGMA journal_mode=WAL").fetchone()
            db.execute("BEGIN")
            db.execute("SELECT COUNT(*) FROM revisoes").fetchone()
            self.editar(self.local,"Pessoa em WAL")
            with self.assertRaisesRegex(ValueError,"arquivo auxiliar"):
                sem_laterais(self.local)
            pacote,_,base = self.snapshot(self.local,"wal")
            self.assertEqual(base["bancos"]["gestao"]["revisao"],2)
        adulterado = self.raiz/"adulterado.zip"
        with zipfile.ZipFile(pacote) as origem,zipfile.ZipFile(adulterado,"w") as destino:
            for nome in origem.namelist():
                dados = origem.read(nome)
                destino.writestr(nome,b"x"+dados[1:] if nome == "gestao.sqlite" else dados)
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            extrair(adulterado,self.raiz/"adulterado")
        with trava_instancia(self.local), self.assertRaises(ValueError), trava_instancia(self.local,exclusiva=True):
            pass
