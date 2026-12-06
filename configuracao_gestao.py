"""Perfis independentes da aplicação e dos comandos administrativos."""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Configuracao:
    ambiente: str = "local"
    bancos: tuple = (RAIZ / "historico_docentes.sqlite", RAIZ / "dados/gestao_historico.sqlite",
                     RAIZ / "capturas_sadhi.sqlite")
    backups: Path = RAIZ / "backups"
    controle: Path = RAIZ / "dados/.controle-gestao"
    instancia: str = "local"
    autenticar: bool = False
    administrador: str = "admin"
    senha_arquivo: Path | None = None
    segredo: str | None = None
    host: str | None = None
    proxy_https: bool = False
    exportar_snapshots: bool = True
    exportar_cadastros: bool = True
    importar_cadastros: bool = True

    @property
    def online(self):
        return self.ambiente == "online"


def carregar_configuracao(arquivo=None, *, exigir_online=False):
    arquivo = arquivo or os.environ.get("HORARIO_CONFIG")
    if not arquivo:
        if exigir_online:
            raise ValueError("Defina HORARIO_CONFIG para o perfil online privado.")
        return Configuracao()
    arquivo = Path(arquivo).expanduser().resolve()
    dados = json.loads(arquivo.read_text())
    ambiente = dados["ambiente"]
    if ambiente not in ("local", "online") or (exigir_online and ambiente != "online"):
        raise ValueError("Perfil de execução incompatível.")
    online = ambiente == "online"

    def caminho(chave, padrao=None):
        valor = dados.get(chave)
        if valor:
            return (arquivo.parent / Path(valor).expanduser()).resolve()
        if padrao is None:
            raise ValueError(f"Configure {chave}.")
        return padrao

    def opcao(chave, padrao):
        valor = dados.get(chave, padrao)
        if type(valor) is not bool:
            raise ValueError(f"Use true ou false em {chave}.")
        return valor

    padrao = Configuracao()
    bancos = tuple(caminho(k, None if online else p) for k,p in zip(
        ("banco_historico", "banco_gestao", "banco_ofertas"), padrao.bancos))
    controle = caminho("controle", None if online else bancos[1].parent / ".controle-gestao")
    backups = caminho("backups", None if online else padrao.backups)
    if not online and "autenticar" not in dados:
        raise ValueError("Defina autenticar explicitamente no perfil local externo.")
    autenticar = opcao("autenticar", online)
    importar = opcao("importar_cadastros", not online)
    if online and (not autenticar or importar):
        raise ValueError("O perfil online exige autenticação e bloqueia importações pelo navegador.")
    instancia = dados.get("instancia", ambiente)
    if not isinstance(instancia,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", instancia):
        raise ValueError("Identificador de instância inválido.")
    host = dados.get("host")
    if online and (not isinstance(host,str) or not re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+",host)):
        raise ValueError("Configure o hostname público exato, sem protocolo.")
    segredo = os.environ.get("HORARIO_SECRET_KEY")
    arquivo_segredo = caminho("segredo_arquivo") if autenticar and not segredo else None
    if arquivo_segredo:
        if online and (arquivo_segredo.is_relative_to(RAIZ) or arquivo_segredo.stat().st_mode & 0o077):
            raise ValueError("Mantenha o arquivo de segredo privado, fora do checkout e com modo 600.")
        segredo = arquivo_segredo.read_text().strip()
    if autenticar and (len(segredo or "") < 32 or len(set(segredo)) < 12):
        raise ValueError("Configure uma chave aleatória com pelo menos 32 caracteres.")
    senha = caminho("senha_arquivo") if autenticar else None
    if online and any(p.is_relative_to(RAIZ) for p in (*bancos, controle, backups, senha, arquivo)):
        raise ValueError("Mantenha configuração, bancos, backups e segredos fora do checkout.")
    if online and (arquivo.stat().st_mode & 0o077 or (senha.exists() and senha.stat().st_mode & 0o077)):
        raise ValueError("Proteja o arquivo de configuração e o hash da senha com modo 600.")
    administrador = dados.get("administrador", "admin")
    if not isinstance(administrador,str) or not administrador.strip() or len(administrador) > 128:
        raise ValueError("Nome de administrador inválido.")
    return Configuracao(ambiente=ambiente, bancos=bancos, backups=backups, controle=controle, instancia=instancia,
                        autenticar=autenticar, administrador=administrador, senha_arquivo=senha, segredo=segredo,
                        host=host, proxy_https=opcao("proxy_https",False),
                        exportar_snapshots=opcao("exportar_snapshots",True),
                        exportar_cadastros=opcao("exportar_cadastros",True), importar_cadastros=importar)
