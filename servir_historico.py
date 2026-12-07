"""Aplicação Flask para gestão histórica local ou administrativa por WSGI."""
import argparse
import csv
import io
import json
import os
import secrets
import sqlite3
import tempfile
from dataclasses import replace
from collections import OrderedDict
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from threading import RLock

from collections import defaultdict

from flask import Flask, Response, abort, g, jsonify, request, send_file, session
from werkzeug.middleware.proxy_fix import ProxyFix

from autenticacao_gestao import configurar_autenticacao, somente_leitura, validar_csrf, validar_formulario, validar_origem
from configuracao_gestao import Configuracao, carregar_configuracao
from consultas_gestao import estado_consulta, historico_consulta
from snapshots_gestao import exportar, trava_instancia, validar_caminhos

from cadastro_historico import PADRAO, ler_cadastro, ocorrencias_de_validacao
from gestao_historico import (
    FONTES_VALIDACAO, abrir, agora, atual, catalogo, central_validacao, conflitos, desfazer, impacto, inicializar, inserir, previa_transferencia, previa_validacao, propor,
)
from historico_docentes import BANCO_HISTORICO, conectar, janela_historica
from indicadores_gestao import aulas_sem_autoria, indicadores_gestao, resumo_acervo
from elegibilidade_historica import (
    ALVO_PADRAO, BANCO_OFERTAS, consultar_ids_legados, diagnosticar, ler_ofertas, preparar_catalogo, registros_genericos,
)
from prioridades_docentes import OPERACOES, UFS, cadastro_prioridades, previa_prioridades
from validar_historico import ROTULOS_ESQUEMAS, ler_esquemas
from visualizar_historico import CSS_PORTAL, dados_oficiais

RAIZ = Path(__file__).resolve().parent
DB_GESTAO = RAIZ / "dados/gestao_historico.sqlite"


def arquivo_estado(caminho):
    return tuple((p.stat().st_size, p.stat().st_mtime_ns) if p.exists() else None
                 for p in (caminho, caminho.with_name(caminho.name + "-wal")))


def criar_app(banco_bruto=RAIZ / BANCO_HISTORICO, gestao=DB_GESTAO, cadastro_inicial=PADRAO,
              esquemas=None, extracoes=(), banco_ofertas=RAIZ / BANCO_OFERTAS, configuracao=None):
    config = configuracao or replace(Configuracao(), controle=gestao.resolve().parent / ".controle-gestao")
    config = replace(config, bancos=tuple(p.resolve() for p in (banco_bruto,gestao,banco_ofertas)))
    banco_bruto, gestao, banco_ofertas = config.bancos
    esquemas = esquemas.resolve() if esquemas else None
    extracoes = tuple(p.resolve() for p in extracoes)
    if config.online and (not config.autenticar or config.importar_cadastros or not config.host
                          or not config.segredo or not config.senha_arquivo or esquemas or extracoes):
        raise ValueError("Perfil online exige autenticação e fontes SQLite administrativas.")
    validar_caminhos(config)
    with trava_instancia(config):
        with closing(conectar(banco_bruto, somente_leitura=True)):
            pass
        if config.online and not all(p.is_file() for p in config.bancos):
            raise ValueError("Prepare os três bancos privados antes do Reload.")
        if cadastro_inicial == PADRAO:
            padrao = RAIZ / PADRAO
            cadastro_inicial = padrao if padrao.exists() else None
        inicializar(gestao, lambda: ler_cadastro(cadastro_inicial))
    periodo = janela_historica("2027.1", 8)
    app = Flask(__name__, static_folder=None)
    app.config.update(TRUSTED_HOSTS=[config.host] if config.online else ["127.0.0.1","localhost"],
                      MAX_CONTENT_LENGTH=2 * 1024 * 1024, DEBUG=False)
    if config.online and config.proxy_https:
        app.wsgi_app = ProxyFix(app.wsgi_app,x_proto=1)
    token = secrets.token_urlsafe(32)
    trava = RLock()
    previas = OrderedDict()

    @app.before_request
    def verificar_transporte():
        if config.online:
            if not request.is_secure:
                abort(400)
            g.nonce_csp = secrets.token_urlsafe(18)
        if not config.online and request.remote_addr not in ("127.0.0.1", "::1"):
            abort(403)

    csrf = configurar_autenticacao(app,config) if config.autenticar else lambda: token

    @app.before_request
    def proteger_bancos():
        contexto = trava_instancia(config)
        try:
            contexto.__enter__()
        except ValueError:
            return jsonify(erro="Instância em manutenção. Tente novamente depois."), 503
        g.trava_bancos = contexto

    @app.teardown_request
    def liberar_bancos(_erro):
        contexto = g.pop("trava_bancos",None)
        if contexto:
            contexto.__exit__(None,None,None)

    @lru_cache(maxsize=2)
    def calcular_historico(estado_serializado, _fonte):
        with closing(conectar(banco_bruto, somente_leitura=True)) as banco:
            banco.execute("BEGIN")
            return dados_oficiais(banco, periodo, ler_esquemas(esquemas), extracoes, json.loads(estado_serializado))

    def calcular(estado_serializado, fonte):
        estado = json.loads(estado_serializado)
        historico = {campo: estado[campo] for campo in ("docentes", "correcoes")}
        return calcular_historico(json.dumps(historico, ensure_ascii=False, sort_keys=True), fonte)

    def identificador_fonte():
        return tuple(arquivo_estado(p) for p in (banco_bruto, banco_ofertas, *extracoes, *((esquemas,) if esquemas else ())))

    @lru_cache(maxsize=2)
    def fontes_alvo(_fonte):
        with closing(conectar(banco_bruto, somente_leitura=True)) as banco:
            legados = consultar_ids_legados(banco)
        return ler_ofertas(banco_ofertas), legados

    def contexto_alvo(pacote, alvo, fonte):
        ofertas, legados = fontes_alvo(fonte)
        opcoes = sorted(ofertas)
        if alvo is not None and alvo not in opcoes:
            raise ValueError("O semestre-alvo precisa ter disciplinas importadas com carga a alocar.")
        if alvo is None:
            alvo = ALVO_PADRAO if ALVO_PADRAO in ofertas else next(reversed(opcoes), None)
        alvo_ofertas = ofertas.get(alvo, {})
        docentes, candidatos, ambiguas = preparar_catalogo(
            catalogo(pacote), alvo_ofertas, alvo, legados, pacote["nomes_professores"]
        )
        return docentes, candidatos, ambiguas, opcoes, alvo_ofertas, alvo

    def corrente():
        with closing(abrir(gestao, somente_leitura=True)) as banco:
            return dict(atual(banco))

    def exigir_token():
        validar_csrf(request.headers.get("X-Gestao-Local", ""), csrf())
        if not request.is_json:
            abort(415)
        validar_origem()

    @app.after_request
    def resposta_privada(resposta):
        resposta.headers["Cache-Control"] = "no-store"
        resposta.headers["X-Content-Type-Options"] = "nosniff"
        resposta.headers["X-Frame-Options"] = "SAMEORIGIN"
        resposta.headers["Referrer-Policy"] = "same-origin"
        if config.online and request.is_secure:
            resposta.headers["Strict-Transport-Security"] = "max-age=31536000"
            resposta.headers["Content-Security-Policy"] = (
                f"default-src 'self'; script-src 'self' 'nonce-{getattr(g, 'nonce_csp', '')}'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'"
            )
        return resposta

    @app.get("/")
    def inicio():
        html = (RAIZ / "gestao_historico.html").read_text(encoding="utf-8")
        return (html.replace("__TOKEN__", csrf())
                .replace("__SOMENTE_LEITURA__", "sim" if somente_leitura() else "nao")
                .replace("__IMPORTACOES__", "sim" if config.importar_cadastros and not somente_leitura() else "nao")
                .replace("__EXPORTACOES__", "sim" if config.exportar_cadastros and not somente_leitura() else "nao")
                .replace("__SNAPSHOTS__", "sim" if config.exportar_snapshots and not somente_leitura() else "nao")
                .replace("__AUTENTICAR__", "sim" if config.autenticar else "nao"))

    @app.get("/gestao.js")
    def javascript():
        return send_file(RAIZ / "gestao_historico.js")

    @app.get("/site.css")
    def estilo():
        return send_file(CSS_PORTAL)

    @app.get("/historico")
    def historico():
        r = corrente()
        pacote, _, _ = calcular(r["dados"], identificador_fonte())
        html = (RAIZ / "historico_horarios.template.html").read_text(encoding="utf-8")
        if config.online:
            html = html.replace("<script", f'<script nonce="{g.nonce_csp}"')
        leitura = somente_leitura()
        if leitura:
            pacote = historico_consulta(pacote)
        payload = json.dumps(pacote, ensure_ascii=False).replace("<", "\\u003c")
        modo = "turma" if request.args.get("modo") == "turma" else "docente"
        perfil = "sim" if leitura else "nao"
        return (html.replace("<body>", f'<body data-gestao="web" data-modo="{modo}" data-somente-leitura="{perfil}">', 1)
                .replace("__CSS__", CSS_PORTAL.read_text(encoding="utf-8"), 1)
                .replace("__DADOS__", payload, 1))

    @app.get("/api/estado")
    def estado():
        r = corrente()
        fonte = identificador_fonte()
        pacote, problemas, validacao = calcular(r["dados"], fonte)
        try:
            docentes, candidatos, ambiguas, opcoes, ofertas_alvo, alvo = contexto_alvo(
                pacote, request.args.get("alvo"), fonte
            )
        except ValueError as erro:
            return jsonify(erro=str(erro)), 400
        diagnostico = diagnosticar(pacote, docentes, alvo, incluir_linhas=True)
        prioridades = cadastro_prioridades(json.loads(r["dados"]), docentes, diagnostico.pop("linhas_historicas"), alvo)
        acervo = resumo_acervo(pacote, docentes, validacao, diagnostico["qualidade"])
        central = central_validacao(pacote, docentes)
        if somente_leitura():
            return jsonify(estado_consulta(pacote, docentes, central, prioridades, diagnostico, acervo,
                                           alvo, opcoes, sum(ofertas_alvo.values())) |
                           {"opcoes_esquema": list(ROTULOS_ESQUEMAS.items())})
        with closing(abrir(gestao)) as banco:
            auditoria = [dict(x) for x in banco.execute(
                "SELECT id, anterior, criada_em, operacao FROM revisoes ORDER BY id DESC LIMIT 50"
            )]
        escopos = defaultdict(lambda: {"turmas": set(), "disciplinas": set()})
        for a in pacote["original"]["aulas"]:
            if a["docente"] and not a["generico"]:
                escopos[a["docente"]]["turmas"].add(a["turma"])
                if a.get("disciplina"):
                    escopos[a["docente"]]["disciplinas"].add(a["disciplina"])
        return jsonify(acervo=acervo,
                       escopos_sadhi={d: {k: sorted(v) for k, v in campos.items()} for d, campos in escopos.items()},
                       revisao=r["id"], desfazivel=r["anterior"] is not None, docentes=docentes,
                       genericos_historicos=list(registros_genericos(pacote, docentes)),
                       regras=pacote["cadastro"]["correcoes"], controle=pacote["controle"],
                       conflitos_regras=conflitos(pacote["cadastro"]["correcoes"]),
                       nomes_sadhi=sorted({a["docente"] for a in pacote["original"]["aulas"]
                                          if a["docente"] and not a["generico"]}, key=str.casefold),
                       inconsistencias=list(ocorrencias_de_validacao(validacao["atribuicoes"])),
                       sem_autoria=list(aulas_sem_autoria(pacote, docentes)),
                       problemas_grade=[p for p in problemas if p["codigo"] in (
                           "sobreposicao_docente", "aulas_simultaneas_sem_compartilhamento_confirmado",
                           "possivel_aula_compartilhada", "extracao_turma_divergente", "celula_nao_interpretada",
                       )],
                       coberturas=indicadores_gestao(pacote, validacao["atribuicoes"]),
                       alvo=alvo, opcoes_alvo=opcoes, correspondencias=candidatos,
                       ofertas_alvo=dict(docentes=len(ofertas_alvo), carga=sum(ofertas_alvo.values()),
                                         ambiguas=ambiguas),
                       validacao_historica=central, fontes_validacao=list(FONTES_VALIDACAO.items()),
                       opcoes_esquema=list(ROTULOS_ESQUEMAS.items()),
                       **diagnostico, **prioridades, ufs=UFS, auditoria=auditoria)

    def guardar_previa(revisao, fonte, rotulo, candidato):
        chave = secrets.token_urlsafe(20)
        previas[chave] = (session.get("sid") if config.autenticar else None, revisao["id"], fonte, rotulo, candidato)
        while len(previas) > 24:
            previas.popitem(last=False)
        return chave

    @app.post("/api/previa")
    def previa():
        exigir_token()
        pedido = request.get_json()
        if not isinstance(pedido,dict):
            return jsonify(erro="Envie uma operação JSON."), 400
        if not config.importar_cadastros and pedido.get("tipo") in ("csv","json"):
            return jsonify(erro="Importação disponível apenas no ambiente local."), 403
        with trava:
            r = corrente()
            fonte = identificador_fonte()
            antes, _, _ = calcular(r["dados"], fonte)
            try:
                estado_anterior = json.loads(r["dados"])
                conflitos_anteriores = set(conflitos(antes["cadastro"]["correcoes"]))
                docentes, _, _, _, _, alvo = contexto_alvo(antes, pedido.get("alvo"), fonte)
                if "ajuste_alvo" in pedido:
                    if alvo is None:
                        raise ValueError("Importe disciplinas antes de revisar a elegibilidade.")
                    pedido["alvo"] = alvo
                if pedido.get("revisao", r["id"]) != r["id"]:
                    return jsonify(erro="O cadastro mudou. Atualize a página antes de gerar outra prévia."), 409
                tipo = pedido["tipo"]
                if tipo == "atributos_prioridade":
                    pedido["alvo"] = alvo
                lote_validacao = None
                if tipo == "validar_periodos":
                    lote_validacao = previa_validacao(pedido, antes, docentes)
                    if any(a["bloqueante"] for a in lote_validacao["avisos"]):
                        return jsonify(erro="Revise os conflitos bloqueantes antes de confirmar.",
                                       lote_validacao=lote_validacao), 422
                candidato, rotulo = propor(json.loads(r["dados"]), docentes, pedido, agora(), antes)
                if tipo in OPERACOES:
                    mudancas = previa_prioridades(estado_anterior, candidato, docentes, pedido)
                    if not mudancas:
                        return jsonify(erro="A operação não altera o cadastro."), 400
                    chave = guardar_previa(r, fonte, rotulo, candidato)
                    return jsonify(chave=chave, operacao=rotulo, mudancas=mudancas)
                regra_nova = candidato["correcoes"][-1] if tipo in ("regra", "transferencia") else None
                transferencia = None
                if tipo == "transferencia":
                    destino = next(d for d in candidato["docentes"] if d["id"] == regra_nova["docente_corrigido"])
                    transferencia = previa_transferencia(regra_nova, destino, antes)
                id_novo = regra_nova["id"] if regra_nova else None
                pares = [p for p in conflitos(candidato["correcoes"])
                         if p not in conflitos_anteriores or id_novo in p]
                if pares:
                    anteriores = sorted({a for a, b in pares if b == id_novo})
                    return jsonify(erro="Há regras sobrepostas. Resolva a sobreposição antes de confirmar.",
                                   conflitos=pares, anteriores=anteriores, transferencia=transferencia), 409
                if transferencia and transferencia["temporais"]:
                    return jsonify(erro="Confirme a atuação do destino nos semestres indicados antes de transferir.",
                                   transferencia=transferencia), 422
                serializado = json.dumps(candidato, ensure_ascii=False, sort_keys=True)
                depois, _, _ = calcular(serializado, fonte)
                diferenca = impacto(antes, depois)
                if tipo == "json":
                    cidades_anteriores = estado_anterior.get("cidades", {})
                    removidas = cidades_anteriores.keys() - candidato.get("cidades", {}).keys()
                    associados = defaultdict(int)
                    for identificador in estado_anterior.get("residencias", {}).values():
                        associados[identificador] += 1
                    diferenca["cidades_removidas"] = [
                        dict(nome=cidades_anteriores[i]["nome"], uf=cidades_anteriores[i]["uf"],
                             associados=associados[i]) for i in sorted(removidas)
                    ]
                if tipo in ("editar_cadastro", "novo_docente") and "cidade_id" in pedido:
                    id_docente = pedido["ids"][0] if tipo == "editar_cadastro" else candidato["docentes"][-1]["id"]
                    perfil = next(d for d in candidato["docentes"] if d["id"] == id_docente)
                    mudancas = previa_prioridades(estado_anterior, candidato, [perfil],
                                                  {"tipo": "residencia", "ids": [id_docente]})
                    if mudancas:
                        diferenca["residencia_cadastral"] = mudancas
                novos_docentes, *_ = contexto_alvo(depois, alvo, fonte)
                def resumo(pacote, catalogo_alvo):
                    analise = diagnosticar(pacote, catalogo_alvo, alvo)
                    esquema = analise["cobertura_esquemas"]
                    return dict(identificadas=analise["qualidade"]["identificadas"],
                                temporais=analise["qualidade"]["validadas"],
                                esquemas=f"{esquema['numerador']}/{esquema['denominador']}",
                                ranking=len(analise["ranking"]))
                diferenca["validacao"] = [resumo(antes, docentes), resumo(depois, novos_docentes)]
                if identificador_fonte() != fonte:
                    return jsonify(erro="A fonte mudou. Gere uma nova prévia."), 409
                if serializado == r["dados"]:
                    return jsonify(erro="A operação não altera o cadastro."), 400
            except (ValueError, KeyError, AttributeError, TypeError, OverflowError) as erro:
                return jsonify(erro=str(erro)), 400
            chave = guardar_previa(r, fonte, rotulo, candidato)
            return jsonify(chave=chave, operacao=rotulo, transferencia=transferencia, lote_validacao=lote_validacao, **diferenca)

    @app.post("/api/confirmar")
    def confirmar():
        exigir_token()
        with trava, closing(abrir(gestao)) as banco, banco:
            pedido = request.get_json()
            chave = pedido.get("chave") if isinstance(pedido,dict) else None
            entrada = previas.get(chave) if isinstance(chave,str) else None
            if not entrada or (config.autenticar and entrada[0] != session.get("sid")):
                return jsonify(erro="A prévia expirou. Gere outra antes de confirmar."), 409
            del previas[chave]
            _, revisao, fonte, rotulo, candidato = entrada
            banco.execute("BEGIN IMMEDIATE")
            if atual(banco)["id"] != revisao or fonte != identificador_fonte():
                return jsonify(erro="O cadastro ou a fonte mudou. Gere outra prévia."), 409
            nova = inserir(banco, revisao, rotulo, candidato)
        return jsonify(revisao=nova)

    @app.post("/api/desfazer")
    def reverter():
        exigir_token()
        pedido = request.get_json()
        if not isinstance(pedido,dict):
            return jsonify(erro="Envie uma operação JSON."), 400
        with trava, closing(abrir(gestao)) as banco, banco:
            banco.execute("BEGIN IMMEDIATE")
            try:
                nova = desfazer(banco, pedido.get("revisao"))
            except ValueError as erro:
                return jsonify(erro=str(erro)), 409
        return jsonify(revisao=nova)

    @app.get("/api/auditoria/<int:revisao>")
    def revisar(revisao):
        with closing(abrir(gestao)) as banco:
            r = banco.execute("SELECT * FROM revisoes WHERE id=?", (revisao,)).fetchone()
        if not r:
            abort(404)
        return jsonify({**dict(r), "dados": json.loads(r["dados"])})

    @app.get("/backup/<formato>")
    def backup(formato):
        if not config.exportar_cadastros:
            abort(404)
        cadastro = json.loads(corrente()["dados"])
        if formato == "json":
            corpo = json.dumps(cadastro, ensure_ascii=False, indent=2)
            mime, nome = "application/json", "cadastro_historico.json"
        elif formato in ("docentes.csv", "correcoes.csv"):
            secao = formato.split(".")[0]
            padrao = ("id", "nome") if secao == "docentes" else ("id", "nome_original", "alterada_em")
            campos = list(dict.fromkeys([*padrao, *(k for d in cadastro[secao] for k in d)]))
            buffer = io.StringIO()
            escritor = csv.DictWriter(buffer, campos, delimiter=";")
            escritor.writeheader()
            for d in cadastro[secao]:
                escritor.writerow({
                    k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict))
                    else "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                    for k, v in d.items()
                })
            corpo, mime, nome = "\ufeff" + buffer.getvalue(), "text/csv", formato
        else:
            abort(404)
        return Response(corpo, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{nome}"'})

    @app.post("/backup/snapshot")
    def snapshot():
        if not config.exportar_snapshots:
            abort(404)
        validar_formulario(csrf)
        config.backups.mkdir(mode=0o700,parents=True,exist_ok=True)
        arquivo = tempfile.TemporaryFile(dir=config.backups)
        try:
            with trava:
                manifesto = exportar(config,arquivo)
            tamanho = arquivo.tell()
            arquivo.seek(0)
            resposta = send_file(arquivo,mimetype="application/zip",as_attachment=True,
                                download_name=f"{manifesto['id']}.horario-snapshot.zip")
            resposta.content_length = tamanho
            return resposta
        except (OSError,ValueError,sqlite3.Error):
            arquivo.close()
            app.logger.exception("Falha ao exportar snapshot")
            return jsonify(erro="Falha ao exportar snapshot. Consulte o log administrativo."), 503

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--banco", type=Path)
    parser.add_argument("--gestao", type=Path)
    parser.add_argument("--cadastro-inicial", type=Path, default=PADRAO)
    parser.add_argument("--porta", type=int, default=8765)
    parser.add_argument("--esquemas", type=Path)
    parser.add_argument("--banco-ofertas", type=Path,
                        help="Banco das disciplinas do semestre-alvo, aberto em modo somente leitura.")
    parser.add_argument("--extracoes-turma", type=Path, nargs="+", default=())
    args = parser.parse_args()
    try:
        config = carregar_configuracao(args.config)
        if config.online:
            raise ValueError("Inicialize o perfil online por WSGI.")
        banco_bruto,gestao,ofertas = (a or b for a,b in zip((args.banco,args.gestao,args.banco_ofertas),config.bancos))
        if args.gestao and not (args.config or os.environ.get("HORARIO_CONFIG")):
            config = replace(config,controle=gestao.resolve().parent / ".controle-gestao")
        app = criar_app(banco_bruto,gestao,args.cadastro_inicial,args.esquemas,args.extracoes_turma,ofertas,config)
    except (OSError, ValueError, KeyError, sqlite3.Error) as erro:
        parser.error(str(erro))
    app.run(host="127.0.0.1", port=args.porta, debug=False)


if __name__ == "__main__":
    main()
