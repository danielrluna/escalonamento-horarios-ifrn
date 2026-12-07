# Escalonamento de horários docentes

- Use Python. Documente os comandos de execução no README quando mudarem.
- Inclua toda nova dependência no mecanismo de instalação automatizada. Em toda implementação, revise `requirements.txt`, `instalar_dependencias.sh` e `README.md` e atualize os arquivos afetados na mesma entrega. Declare pacotes Python em `requirements.txt` e dependências do sistema ou ferramentas externas no instalador. Preserve a `.venv` existente e mantenha o provisionamento idempotente e reproduzível em novas máquinas.
- Execute a captura autenticada na VM do operador. O login é manual, na janela do navegador.
- Mantenha credenciais, estado autenticado do navegador, bancos reais e exportações do SADHI fora do Git. Use dados sintéticos em exemplos de desenvolvimento.
- Preserve a confirmação do operador antes de gravar ou substituir capturas.
- Trate o banco de capturas como dados de origem. Ao evoluir o escalonador, preserve a rastreabilidade para a tabela e o período de origem.
- Considere a ordem de prioridade já definida ao implementar regras de escalonamento: redução de carga horária, maior distância e maior carga horária no semestre. A mudança de bloco de dias entre semestres deve gerar penalidade. Confirme a forma de cálculo antes de definir pesos.

## Separação dos ambientes

- Desenvolva, use o Codex, importe o SADHI com Playwright e Chromium, modele e execute CP-SAT, algoritmos e experimentos somente no ambiente local. Mantenha comparação de algoritmos e geração de resultados experimentais locais.
- Restrinja o PythonAnywhere à gestão, consulta, validação, correção, auditoria e exportação de bancos. Use o mesmo código em perfil WSGI autenticado, com dependências de `requirements-web.txt` instaladas por `instalar_dependencias_web.sh`.
- Preserve a execução local independente por `python servir_historico.py`. Mantenha dados, backups e segredos de cada instância fora do checkout online e de diretórios públicos.
- Separe atualização de código e transferência de dados. Use snapshots verificados com prévia, confirmação e recuperação. Transfira dados reais ao provedor somente após autorização do operador.

## Acesso à gestão histórica

- Aplique autorização no servidor. Permita ao visualizador somente as rotas de consulta classificadas e use projeções explícitas para limitar os dados retornados pela API e pelo histórico. Preserve os controles HTTPS, cookies, CSRF e validação de origem.
- Administre contas pelo console. Mantenha cadastro de usuários, hashes e sessões no diretório privado de controle e faça backup do cadastro separadamente dos snapshots docentes.
- Use bancos fictícios ou temporários em testes. Conceda acesso de visualização a dados individuais reais somente após autorização do responsável pelo tratamento.
