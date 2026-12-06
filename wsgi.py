"""Ponto de entrada WSGI para o perfil online."""
from configuracao_gestao import carregar_configuracao
from servir_historico import criar_app

config = carregar_configuracao(exigir_online=True)
application = criar_app(*config.bancos[:2], banco_ofertas=config.bancos[2], configuracao=config)
