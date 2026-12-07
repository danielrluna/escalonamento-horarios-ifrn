# Implantação administrativa no PythonAnywhere

O PythonAnywhere será usado para consulta, cadastro, validação, correção, auditoria e exportação dos bancos do projeto. Desenvolvimento, Codex, importação SADHI, Playwright, Chromium, modelagem matemática, CP-SAT, escalonamento, comparação de algoritmos e experimentos científicos são executados localmente. A gestão online utiliza o mesmo código em um perfil WSGI. Cada ambiente mantém seus próprios arquivos SQLite.

## Plano e espaço

A conta gratuita oferece uma aplicação web, um worker, expiração mensal e 512 MiB de armazenamento. Contas novas não incluem tarefa agendada. O acesso externo passa pela lista de permissões do provedor. Use os controles manuais de renovação e backup. [Plano gratuito](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/) · [Acesso externo](https://help.pythonanywhere.com/pages/403ForbiddenError/) · [Quota de disco](https://help.pythonanywhere.com/pages/DiskQuota/)

| Item | Estimativa |
|---|---:|
| Três bancos atuais, com os tamanhos aproximados informados | 31–33 MiB |
| Checkout e metadados Git | 4–6 MiB |
| Ambiente virtual web limpo, medido localmente | 19 MiB |
| Instalação ativa, incluindo margem para controle da aplicação | 55–65 MiB |
| Cada snapshot do volume atual | 31–33 MiB |
| Janela de trabalho para restauração com entrada, extração e cópia de segurança | Aproximadamente 175–220 MiB no total |

Confira a quota real no painel e o espaço ocupado antes de enviar ou restaurar arquivos. A revisão de gestão cresce a cada operação, pois contém o estado completo do cadastro. Um único worker pode ficar ocupado durante geração de snapshot ou cálculo de uma prévia grande. Ajuste a retenção conforme o espaço medido.

## Preparação da conta e instalação

1. Crie uma conta gratuita em [PythonAnywhere](https://www.pythonanywhere.com/), quando a implantação tiver autorização.
2. No painel **Web**, adicione um aplicativo gratuito com configuração manual e um Python compatível com Flask 3.1. Use a mesma versão no app e no ambiente virtual.
3. Em um console Bash administrativo, clone o GitHub por HTTPS em um checkout separado dos dados. O console é usado para provisionamento, atualização e backups. Todo o desenvolvimento ocorre na máquina local. [Git no PythonAnywhere](https://help.pythonanywhere.com/pages/ExternalVCS/)
4. Instale as dependências web com o script idempotente. Ajuste o executável para a versão escolhida no painel.

```bash
umask 077
git clone https://github.com/danielrluna/escalonamento-horarios-ifrn.git "$HOME/horario-app"
cd "$HOME/horario-app"
HORARIO_PYTHON_WEB=python3 HORARIO_VENV_WEB="$HOME/.venv-horario-web" bash instalar_dependencias_web.sh
mkdir -m 700 -p "$HOME/horario-ficticio"
cp gestao-config.exemplo.json "$HOME/horario-ficticio/gestao-config.json"
chmod 600 "$HOME/horario-ficticio/gestao-config.json"
python3 -c 'import secrets; print(secrets.token_urlsafe(48))' > "$HOME/horario-ficticio/segredo.txt"
chmod 600 "$HOME/horario-ficticio/segredo.txt"
```

Edite a cópia privada de configuração e ajuste `host`, `instancia` e os demais caminhos. Caminhos relativos são resolvidos a partir do arquivo de configuração. A chave pode vir de `segredo_arquivo` ou da variável externa `HORARIO_SECRET_KEY`. Use uma chave aleatória exclusiva da instância. Mantenha segredo, hash, configuração, bancos, diretório de controle e backups fora do checkout e de qualquer mapeamento **Static files** do painel. O exemplo versionado contém apenas nomes e caminhos de referência.

O instalador usa `requirements-web.txt` e instala Flask e suas dependências transitivas. O ambiente exige Python 3.10 ou superior e SQLite com JSON e suporte às verificações de esquema. Use uma versão recente do Python oferecida pelo provedor e execute o ensaio com dados fictícios para verificar a biblioteca SQLite vinculada. O provisionamento local continua em `instalar_dependencias.sh` e `requirements.txt`.

## Autenticação e WSGI com dados fictícios

Em uma instalação nova, defina a senha inicial por entrada oculta. O comando grava um hash scrypt com sal no diretório privado. Use uma senha exclusiva de 16 a 256 caracteres. Para uma instalação existente, preserve o hash e passe à migração descrita na seção de gerenciamento de usuários.

```bash
"$HOME/.venv-horario-web/bin/python" administrar_gestao.py --config "$HOME/horario-ficticio/gestao-config.json" senha
"$HOME/.venv-horario-web/bin/python" administrar_gestao.py --config "$HOME/horario-ficticio/gestao-config.json" ficticio
```

No painel **Web**, aponte **Virtualenv** para `/home/SEU_USUARIO/.venv-horario-web` e configure o arquivo WSGI do provedor para carregar o ponto de entrada do repositório. Use o hostname exato fornecido pelo painel.

```python
import os
import sys
from pathlib import Path

raiz = Path("/home/SEU_USUARIO")
sys.path.insert(0, str(raiz / "horario-app"))
os.environ["HORARIO_CONFIG"] = str(raiz / "horario-ficticio" / "gestao-config.json")
from wsgi import application
```

Ative **Force HTTPS**, faça **Reload** e abra a URL HTTPS. O aplicativo exige HTTPS e verifica o host. O exemplo usa o esquema HTTPS do WSGI. Use `proxy_https: true` somente se o proxy confiável do provedor substituir o cabeçalho `X-Forwarded-Proto` e o ambiente WSGI não receber o esquema correto diretamente. Confira o acesso direto a uma URL HTTP e a uma HTTPS no ensaio. [Configuração Flask/WSGI](https://help.pythonanywhere.com/pages/Flask/) · [Forçar HTTPS](https://help.pythonanywhere.com/pages/ForcingHTTPS/)

Teste login, logout, dashboard, histórico, cadastros, validação, auditoria e download com dados fictícios. O perfil online bloqueia no servidor a importação de períodos CSV e a restauração de cadastro JSON pelo navegador. As exportações continuam disponíveis em **Diagnóstico → Auditoria** quando habilitadas. Não há endpoints de captura, scripts, experimentos ou execução do solver.

A sessão dura 30 minutos, usa cookie Secure, HttpOnly e SameSite=Lax e é revogada no logout. Escritas e download de snapshot por POST exigem token CSRF e validação de origem. O servidor verifica o estado e o perfil atual da conta a cada requisição. Cinco tentativas em cinco minutos acionam o limite persistente da conta. Identificadores desconhecidos ou inativos compartilham um limite separado. Tentativas contra um visualizador não consomem a cota do administrador. A conta cujo identificador for usado repetidamente ainda pode sofrer um bloqueio temporário.

A troca de senha, a desativação e a alteração de perfil revogam as sessões da conta sem exigir **Reload**. A troca da chave secreta invalida todos os cookies e exige **Reload**. Em caso de comprometimento, revogue as sessões afetadas e troque as credenciais comprometidas.

Para diagnosticar um erro de autenticação, consulte o log de erros da aplicação no painel **Web**. Os eventos `gestao_recusa` informam apenas o motivo e o endpoint. `sessao_ausente` indica que o POST de login chegou sem a sessão do formulário, ou que uma rota privada foi chamada sem sessão autenticada. `sessao_invalida` indica uma sessão revogada ou expirada ainda identificável. `csrf_invalido` indica que o token recebido diverge do esperado. `origem_invalida` indica que a origem enviada não corresponde à origem pública da aplicação. A política `same-origin` mantém o formulário do mesmo site funcional e suprime a referência para sites externos. Um cabeçalho `Origin: null` continua sendo recusado.

## Gerenciamento de usuários

Execute na aba **Consoles → Bash**, no checkout da aplicação. Ajuste os caminhos do ambiente virtual e da configuração privada conforme a instalação.

```bash
cd "$HOME/horario-app"
gestao() {
  "$HOME/.venv-horario-web/bin/python" administrar_gestao.py --config "$HOME/horario-privado/gestao-config.json" "$@"
}
gestao usuarios listar
gestao usuarios criar revisora --nome "Pessoa Revisora" --perfil visualizador
gestao usuarios nome revisora "Nome de Exibição"
gestao usuarios senha revisora
gestao usuarios desativar revisora
gestao usuarios ativar revisora
gestao usuarios revogar revisora
# Quando houver autorização para conceder privilégios administrativos
gestao usuarios perfil revisora administrador
gestao usuarios perfil revisora visualizador
```

`criar` e `senha` pedem a senha pelo terminal com entrada oculta. O identificador é único e diferencia maiúsculas de minúsculas. `listar` mostra identificadores, nomes de exibição, perfis e estado ativo. Para desativar ou rebaixar a última conta administrativa ativa, crie ou promova outra conta, ative-a e confirme o login administrativo antes de alterar a anterior. Para recuperar o acesso quando a senha da última conta foi esquecida, use `gestao usuarios senha IDENTIFICADOR` no console privado.

### Migração da conta existente

1. Desative temporariamente o app no painel **Web** e encerre outros processos que acessem a autenticação. Faça uma cópia privada pré-migração de `controle/autenticacao.sqlite`, se existir, e do arquivo configurado em `senha_arquivo`. Preserve a restauração compatível com a versão anterior enquanto houver necessidade de rollback.
2. Após a atualização autorizada do código, execute `gestao usuarios listar`. A migração usa o identificador configurado em `administrador` e importa o hash do arquivo `senha_arquivo` para a tabela privada. Repetir o comando preserva usuários e senhas já migrados.
3. Faça **Reload** e entre com as credenciais administrativas existentes. A migração encerra sessões do esquema anterior. A partir daí, `usuarios senha` atualiza a credencial ativa no SQLite. Mantenha o caminho `senha_arquivo` na configuração para compatibilidade com a instalação inicial e guarde a cópia legada em local privado enquanto precisar de rollback.

### Backup e recuperação do cadastro de usuários

O backup contém nomes de usuário, nomes de exibição, perfis, estado ativo e hashes de senha. Guarde-o em diretório privado com acesso restrito. Escolha um arquivo novo a cada execução e confira sua integridade.

```bash
umask 077
mkdir -p "$HOME/horario-privado/backups-usuarios"
copia_usuarios="$HOME/horario-privado/backups-usuarios/usuarios-$(date -u +%Y%m%dT%H%M%SZ).sqlite"
gestao usuarios backup "$copia_usuarios"
"$HOME/.venv-horario-web/bin/python" -c 'import sqlite3, sys; from pathlib import Path; c = sqlite3.connect(Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True); assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]' "$copia_usuarios"
```

Para recuperar, desative o app e encerre os comandos administrativos. Preserve o banco de autenticação atual e eventuais arquivos `-wal`, `-shm` e `-journal` juntos em uma pasta privada de contingência. Copie o backup verificado para `autenticacao.sqlite` no diretório configurado em `controle`, com modo 600. Execute `gestao usuarios listar` para verificar as contas e recriar as estruturas de sessão vazias. Faça **Reload** e confirme um novo login administrativo. Considere as contas e senhas do momento do backup ao revisar o acesso recuperado. Os snapshots docentes contêm apenas os três bancos do projeto e seu manifesto. Sua restauração preserva o cadastro de usuários e as sessões da instância de destino.

### Dados disponíveis ao visualizador

| Consulta | Informações visíveis |
| --- | --- |
| Dashboard | Totais por semestre, cobertura, confirmação de identidades e atuação e contagens de qualidade e correções. |
| Histórico por turma e docente | Nomes, turmas, disciplinas, horários, cargas, situação de validação resumida, esquemas e evolução por semestre. A comparação com a grade original permanece disponível. |
| Cadastros | Nome e classificação do docente, semestres observados, contagens de validação e participação no semestre-alvo. Cidades com UF e distância de referência sem associação residencial. Grupos com nome e integrantes por semestre-alvo. |
| Prioridades | Carga do semestre-alvo, grupo de rodízio, esquema e indicadores de histórico, ocupação crítica e cobertura. |
| Validação histórica | Situação resumida da identidade, confirmação de atuação por semestre, esquemas e cargas por dia. |

A resposta do servidor omite observações, evidências, fontes privadas, IDs SADHI, vínculos residenciais, distância individual, redução de carga e seu motivo, situação funcional, datas de ingresso e saída, correções detalhadas, informações de conta e diagnóstico técnico. O acesso oferece dados nominais e deve ser concedido somente após autorização do responsável pelo tratamento dos dados. As funções de exportação são bloqueadas para o visualizador. Informações exibidas no navegador ainda podem ser copiadas manualmente.

## Transferência inicial dos dados reais

Somente depois de autorização para tratar os dados no provedor, prepare uma configuração real em outro diretório privado e com outra senha e chave. Configure caminhos novos para os três bancos reais. Preserve o ambiente fictício separado. A transferência usa snapshots por canal autenticado e autorizado. Evite anexos públicos, Git e e-mail. O upload manual pela área **Files** pode ser usado conforme o limite do painel; mantenha o arquivo no diretório privado. [Transferência de arquivos](https://help.pythonanywhere.com/pages/UploadingAndDownloadingFiles/)

No ambiente local, com os bancos de origem disponíveis, gere o snapshot. Pare a coleta/importação para garantir que os três bancos representem a mesma entrega de dados. O snapshot adquire bloqueios de escrita SQLite nos três bancos antes de copiar via API de backup. A operação captura um intervalo comum sem commits entre as cópias. Atividades locais que gravam em etapas devem terminar antes da exportação.

```bash
bash backup_bancos.sh --snapshot
.venv/bin/python administrar_gestao.py verificar /caminho/snapshot.horario-snapshot.zip
```

No destino, após enviar o arquivo, mantenha o app desabilitado ou em manutenção e encerre qualquer cliente SQLite. Rode a primeira linha para ver a prévia e a segunda somente após conferir o identificador. Na primeira implantação real os três destinos precisam estar ausentes.

```bash
"$HOME/.venv-horario-web/bin/python" administrar_gestao.py --config /caminho/gestao-config.json restaurar /caminho/snapshot.horario-snapshot.zip
"$HOME/.venv-horario-web/bin/python" administrar_gestao.py --config /caminho/gestao-config.json restaurar /caminho/snapshot.horario-snapshot.zip --confirmar ID_DA_PREVIA
```

Aponte o WSGI para a configuração real e faça Reload. Confirme as revisões e a integridade administrativa antes de retomar as escritas. A restauração aceita o esquema histórico v2 e os esquemas atuais de gestão e ofertas. A instalação fictícia, a transferência e a atualização de código são operações separadas.

## Snapshots, divergências e retenção

Use `administrar_gestao.py --config ARQUIVO exportar` para salvar uma cópia manual no diretório configurado. Em **Diagnóstico → Auditoria**, o botão **Baixar snapshot dos três bancos** gera um download autenticado e temporário. O ZIP contém os arquivos consolidados e o manifesto de origem, instância, horário UTC, versão do formato e dos esquemas, revisões, código quando disponível, ID da base, tamanho e SHA-256. A revisão de gestão inclui a trilha de auditoria. A revisão lógica dos bancos de origem é representada pelo digest do conteúdo das tabelas. O manifesto tem verificação de integridade e deve ser recebido por um canal confiável. O aplicativo não cifra os arquivos dos bancos e snapshots em repouso.

Após uma transferência aceita, registre o mesmo snapshot como base também na origem. Durante esse procedimento mantenha a origem sem novas edições até registrar a base. O comando só aceita conteúdo logicamente idêntico ao snapshot. A opção `--confirmar` recebe o ID mostrado na prévia.

```bash
python administrar_gestao.py --config ARQUIVO adotar-base SNAPSHOT
python administrar_gestao.py --config ARQUIVO adotar-base SNAPSHOT --confirmar ID_DA_PREVIA
```

Depois, exportações registram o ID da base comum. Para visualização ou aplicação de uma transferência, `restaurar` usa a última base registrada. Se for necessário indicar a base verificada explicitamente, informe `--base ARQUIVO_DA_BASE`. Guarde cópias das bases aceitas e verifique sua procedência. A decisão compara o esquema e os registros lógicos de cada banco, inclusive a trilha de revisões, e confere a ancestralidade da auditoria de gestão. Timestamps e hashes físicos servem ao manifesto e à integridade da transferência. Quando houver divergência, preserve os snapshots de ambos os ambientes e resolva a escolha dos dados administrativamente. O procedimento bloqueia a substituição e não faz fusão.

Use `espaco` para consultar bytes dos bancos, arquivos laterais, controle e backups. Compare com a quota no painel. Para retirar um backup antigo do ambiente online, baixe e verifique o arquivo primeiro. Use `excluir-backup SNAPSHOT` e repita com `--confirmar ID_DA_PREVIA` após conferir a prévia. A retenção é manual. Guarde a última cópia de recuperação e as bases necessárias em armazenamento privado. O tamanho máximo do conjunto aceito pelo procedimento é de 400 MiB, sujeito à quota e à margem temporária. O modo tradicional de `backup_bancos.sh`, sem argumentos, preserva as cópias locais por banco e pode ser mantido junto dos snapshots conjuntos.

## Restauração e recuperação

Faça a restauração offline. Desative temporariamente o app no painel e encerre clientes locais, importadores e consoles que possam manter conexões. O aplicativo e os comandos administrativos cooperam por trava de instância. Outros clientes SQLite precisam estar encerrados. O procedimento recusa arquivos WAL, SHM ou journal no destino. Se houver arquivos laterais após uma interrupção, reabra o SQLite com a versão compatível e diagnostique ou faça checkpoint por procedimento controlado. Preserve esses arquivos junto ao banco enquanto houver recuperação pendente.

Uma restauração confirmada cria uma cópia de segurança do destino, grava um marcador privado e substitui cada arquivo com troca atômica. Se a troca conjunta for interrompida, o aplicativo fica em manutenção. Use `recuperar` com a mesma configuração para repor o conjunto e a referência de base. O comando é retomável caso uma segunda falha interrompa a recuperação. Confira o log e a integridade e só então reative o app. Prepare espaço para o snapshot recebido, sua extração, o backup de segurança e arquivos temporários.

Para voltar deliberadamente a um backup da própria instância, coloque-o no diretório privado de backups e use `restaurar SNAPSHOT --backup-proprio`. Confira a prévia e confirme com o ID. Esse modo mantém a referência de base e cria uma cópia da situação anterior. Use-o para recuperação administrativa. A troca de dados entre instâncias usa a verificação normal de divergência.

## Atualizações, renovação e continuidade local

1. Desenvolva e teste localmente.
2. Valide o resultado e faça commit e push pelo ambiente local.
3. No PythonAnywhere, atualize somente o checkout com `git pull --ff-only` na branch aprovada. Se as dependências web mudarem, rode novamente o instalador com o mesmo ambiente virtual.
4. Faça Reload e valide o acesso privado. Bancos, backups, senhas e configuração ficam fora do checkout.

A migração multiusuário afeta somente o banco de autenticação no diretório privado de controle. Em futura mudança de esquema, exporte e verifique um snapshot antes de atualizar, ensaie a migração localmente numa cópia e documente a forma de voltar ao código e aos dados compatíveis. A validação de esquemas bloqueia uma restauração incompatível.

Acompanhe a data de expiração no painel **Web** e renove a aplicação mensalmente. Faça backups manuais regulares e antes de operações administrativas importantes. O comando local `python servir_historico.py` continua usando o perfil de loopback e seus bancos próprios. O perfil local incorporado declara autenticação desabilitada e exige loopback. Um perfil local externo deve declarar `autenticar` explicitamente. A aplicação local funciona durante indisponibilidade ou expiração do servidor online.

Valide a atualização multiusuário no plano gratuito durante a janela autorizada. A autenticação da aplicação usa senha e não oferece MFA próprio. Downloads contêm dados privados e exigem controle de acesso e retenção também após saírem do servidor.
