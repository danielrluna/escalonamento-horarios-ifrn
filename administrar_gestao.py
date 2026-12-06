#!/usr/bin/env python3
"""Operações privadas de credenciais, snapshots e recuperação da gestão."""
import argparse
import getpass
import json
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from werkzeug.security import generate_password_hash

from configuracao_gestao import carregar_configuracao
from gestao_historico import inicializar
from historico_docentes import conectar
from snapshots_gestao import (
    OFERTAS_SQL, PAPEIS, base_instancia, comparar, extrair, gravar_json, ler_manifesto, recuperar,
    restaurar, salvar_backup, sem_laterais, sincronizar_diretorio, trava_instancia, validar_caminhos,
)


def salvar_senha(config):
    caminho = config.senha_arquivo
    if caminho is None:
        raise ValueError("Configure autenticação e senha_arquivo.")
    senha = getpass.getpass("Nova senha administrativa: ")
    if not 16 <= len(senha) <= 256 or senha != getpass.getpass("Confirme a nova senha: "):
        raise ValueError("Use de 16 a 256 caracteres e repita a senha corretamente.")
    caminho.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=caminho.parent,delete=False) as arquivo:
        temporario = Path(arquivo.name)
        try:
            arquivo.write((generate_password_hash(senha,method="scrypt:32768:8:1")+"\n").encode())
            arquivo.flush()
            os.fsync(arquivo.fileno())
            os.replace(temporario,caminho)
            sincronizar_diretorio(caminho.parent)
        finally:
            temporario.unlink(missing_ok=True)
    print("Hash gravado. Faça Reload para ativar a senha e revogar sessões anteriores.")


def ficticio(config):
    validar_caminhos(config)
    if any(p.exists() for p in config.bancos):
        raise ValueError("Use caminhos novos para os três bancos fictícios.")
    for p in config.bancos:
        p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    bruto,gestao,ofertas = config.bancos
    with closing(conectar(bruto)):
        pass
    inicializar(gestao,lambda:dict(docentes=[],correcoes=[]))
    linhas = [[{"texto":c} for c in linha] for linha in (
        ("Disciplina","CH no Módulo","Agrupamento","Módulo","Total"),("Manhã",),
        ("Disciplina Fictícia — Turma Fictícia","2","em pares de aulas geminadas","2027.1"),("Total","2"),
    )]
    with closing(sqlite3.connect(ofertas)) as banco,banco:
        banco.execute(OFERTAS_SQL)
        banco.execute("INSERT INTO capturas VALUES (?,?,?,?,?)",
                      ("Docente Fictício","2027.1","disciplinas","",json.dumps(linhas)))
    print("Três bancos fictícios criados nos caminhos configurados.")


def inspecionar(config,args):
    config.backups.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=config.backups,prefix=".validar-") as pasta:
        arquivos = Path(pasta)
        manifesto = extrair(args.snapshot,arquivos)
        if args.comando == "verificar":
            print(json.dumps(manifesto,ensure_ascii=False,indent=2))
            return
        if args.comando == "adotar-base":
            situacao,_ = comparar(config,manifesto,None)
            if situacao != "conteudo-identico":
                raise ValueError("Só é possível adotar como base um snapshot idêntico à instância.")
            if args.confirmar == manifesto["id"]:
                gravar_json(config.controle/"base.json",manifesto)
                print("Base registrada.")
            else:
                print(f"Base proposta {manifesto['id']}. Repita com --confirmar {manifesto['id']}.")
            return
        base = ler_manifesto(args.base) if args.base else base_instancia(config)
        backup_proprio = args.backup_proprio
        if backup_proprio and (not args.snapshot.resolve().is_relative_to(config.backups.resolve())
                               or manifesto["instancia"] != config.instancia
                               or manifesto["ambiente"] != config.ambiente):
            raise ValueError("Recuperação de backup exige um snapshot próprio no diretório privado de backups.")
        sem_laterais(config)
        situacao,destino = comparar(config,manifesto,base,recuperar_backup=backup_proprio)
        if situacao == "avanco-a-partir-da-base-comum":
            from snapshots_gestao import identificar
            ultimo = base["bancos"]["gestao"]["revisao"]
            prefixo = identificar(arquivos/"gestao.sqlite","gestao",ate_revisao=ultimo)
            if prefixo["logico_sha256"] != base["bancos"]["gestao"]["logico_sha256"]:
                raise ValueError("A auditoria de origem não descende da revisão registrada na base.")
        print(json.dumps(dict(decisao=situacao,entrada=manifesto["id"],origem=manifesto["instancia"],
                              base=base["id"] if base else None,destino=config.instancia,
                              bancos={p:dict(entrada=manifesto["bancos"][p]["revisao"],
                                            destino=destino.get(p,{}).get("revisao"),
                                            alterado=destino.get(p,{}).get("logico_sha256") != manifesto["bancos"][p]["logico_sha256"])
                                      for p in PAPEIS}),ensure_ascii=False,indent=2))
        if situacao == "conteudo-identico":
            print("Conteúdo idêntico. Para registrar a base, use adotar-base.")
            return
        if args.confirmar != manifesto["id"]:
            print(f"Prévia. Após conferir, repita com --confirmar {manifesto['id']}.")
            return
        backup = restaurar(config,arquivos,manifesto,destino,adotar_base=not backup_proprio)
        print("Restauração confirmada.")
        if backup:
            print(f"Cópia de recuperação: {backup}")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path)
    comandos = parser.add_subparsers(dest="comando",required=True)
    for comando in ("senha","ficticio","exportar","recuperar","espaco"):
        comandos.add_parser(comando)
    for comando in ("verificar","restaurar","adotar-base"):
        sub = comandos.add_parser(comando)
        sub.add_argument("snapshot",type=Path)
        if comando != "verificar":
            sub.add_argument("--confirmar")
        if comando == "restaurar":
            sub.add_argument("--base",type=Path)
            sub.add_argument("--backup-proprio",action="store_true")
    excluir = comandos.add_parser("excluir-backup")
    excluir.add_argument("snapshot",type=Path)
    excluir.add_argument("--confirmar")
    args = parser.parse_args()
    try:
        config = carregar_configuracao(args.config)
        with trava_instancia(config,exclusiva=args.comando not in ("exportar","verificar","espaco"),
                             recuperar=args.comando == "recuperar"):
            if args.comando == "senha":
                salvar_senha(config)
            elif args.comando == "ficticio":
                ficticio(config)
            elif args.comando == "exportar":
                print(salvar_backup(config)[0])
            elif args.comando == "recuperar":
                recuperar(config)
                print("Bancos e referência de base recuperados.")
            elif args.comando == "espaco":
                for caminho in (*config.bancos,config.backups,config.controle):
                    arquivos = (caminho.rglob("*") if caminho.is_dir() else
                                [caminho,*(caminho.with_name(caminho.name+s) for s in ("-wal","-shm","-journal"))])
                    print(sum(p.stat().st_size for p in arquivos if p.is_file()),"bytes",caminho)
                for p in sorted(config.backups.glob("*.horario-snapshot.zip")):
                    print(p.stat().st_size,"bytes",p.name)
            elif args.comando == "excluir-backup":
                caminho = args.snapshot.resolve()
                if caminho.parent != config.backups.resolve() or not caminho.name.endswith(".horario-snapshot.zip"):
                    raise ValueError("Escolha um snapshot no diretório de backups configurado.")
                manifesto = ler_manifesto(caminho)
                if args.confirmar != manifesto["id"]:
                    print(f"Revise o arquivo {caminho.name} e repita com --confirmar {manifesto['id']}.")
                else:
                    caminho.unlink()
                    sincronizar_diretorio(config.backups)
                    print("Snapshot selecionado removido.")
            else:
                inspecionar(config,args)
    except (OSError,ValueError,sqlite3.Error,zipfile.BadZipFile,KeyError,TypeError) as erro:
        parser.exit(1,f"{erro}\n")


if __name__ == "__main__":
    main()
