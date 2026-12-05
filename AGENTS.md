# Escalonamento de horários docentes

- Use Python. Documente os comandos de execução no README quando mudarem.
- Inclua toda nova dependência no mecanismo de instalação automatizada. Em toda implementação, revise `requirements.txt`, `instalar_dependencias.sh` e `README.md` e atualize os arquivos afetados na mesma entrega. Declare pacotes Python em `requirements.txt` e dependências do sistema ou ferramentas externas no instalador. Preserve a `.venv` existente e mantenha o provisionamento idempotente e reproduzível em novas máquinas.
- Execute a captura autenticada na VM do operador. O login é manual, na janela do navegador.
- Mantenha credenciais, estado autenticado do navegador, bancos reais e exportações do SADHI fora do Git. Use dados sintéticos em exemplos de desenvolvimento.
- Preserve a confirmação do operador antes de gravar ou substituir capturas.
- Trate o banco de capturas como dados de origem. Ao evoluir o escalonador, preserve a rastreabilidade para a tabela e o período de origem.
- Considere a ordem de prioridade já definida ao implementar regras de escalonamento: redução de carga horária, maior distância e maior carga horária no semestre. A mudança de bloco de dias entre semestres deve gerar penalidade. Confirme a forma de cálculo antes de definir pesos.
