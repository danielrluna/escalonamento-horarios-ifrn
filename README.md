# Escalonamento de horários docentes do IFRN

Projeto de escalonamento para o Campus Ipanguaçu. A primeira ferramenta é um importador local de tabelas do SADHI.

## Configuração na VM Ubuntu Desktop

Execute no diretório do projeto.

```bash
sudo apt update
sudo apt install -y python3-venv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
python importador_sadhi.py
```

Faça login na janela aberta pelo importador, navegue até a tabela desejada e volte ao terminal para revisar a captura. O importador grava as tabelas em `capturas_sadhi.sqlite` no diretório de execução. A captura usa a sessão local do navegador com interface gráfica.

## Desenvolvimento com Codex

Use esta pasta como raiz do projeto. O arquivo AGENTS.md orienta o trabalho do agente. O código pode ser editado no ambiente de desenvolvimento e executado na VM com acesso ao SADHI.

A captura das tabelas vem primeiro. A normalização dos dados e a integração com o escalonador são etapas posteriores.
