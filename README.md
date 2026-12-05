# Escalonamento de horários docentes do IFRN

Projeto experimental de escalonamento para o Campus Ipanguaçu. O site reúne a metodologia, o tutorial e as grades publicadas. [Site do projeto no GitHub Pages](https://danielrluna.github.io/escalonamento-horarios-ifrn/)

## Instalação em uma VM nova

Em uma VM Ubuntu ou Debian com Python 3.10 ou superior disponível nos repositórios e uma sessão gráfica para a coleta autenticada, abra a raiz do projeto e execute como o usuário que fará a coleta.

```bash
bash instalar_dependencias.sh
source .venv/bin/activate
```

O instalador usa APT para os pacotes do sistema ausentes, incluindo `python3`, `python3-venv`, `python3-pip`, `sqlite3`, certificados TLS, suporte a `xdg-open` e as bibliotecas do Chromium reportadas pelo Playwright. O APT pode solicitar `sudo`. A `.venv` existente é reutilizada. As dependências Python vêm do `requirements.txt`, e o Chromium é instalado e testado no ambiente do usuário. Para a coleta autenticada, use uma distribuição suportada pela versão instalada do Playwright. [Requisitos do Playwright](https://playwright.dev/python/docs/intro#system-requirements)

Para reaplicar os requisitos depois de uma mudança no projeto, rode novamente `bash instalar_dependencias.sh`. Para atualizar intencionalmente os pacotes Python dentro dos limites do projeto e sincronizar o navegador, execute:

```bash
source .venv/bin/activate
python -m pip install --upgrade -r requirements.txt
bash instalar_dependencias.sh
```

Use `bash instalar_dependencias.sh --verificar` para conferir o ambiente sem instalar pacotes.

### Requisito permanente de instalação e reprodutibilidade

Toda nova dependência necessária ao uso do projeto deve ser provisionada pelo processo de instalação automatizada. Em toda implementação, revise os três arquivos abaixo e atualize os que forem afetados na mesma entrega.

- `requirements.txt` declara os pacotes Python e os limites de versão necessários à compatibilidade.
- `instalar_dependencias.sh` provisiona os pacotes do sistema e as ferramentas externas e instala os requisitos Python no ambiente virtual.
- `README.md` documenta os pré-requisitos, os comandos de instalação e atualização e a forma de verificar o ambiente.

O instalador deve manter a `.venv` existente e permitir execuções repetidas. Uma máquina nova deve conseguir preparar o ambiente a partir do repositório seguindo as instruções documentadas. Ao alterar dependências, verifique tanto a instalação em um ambiente novo quanto a reaplicação em um ambiente existente.

### Inicializar a aplicação local

```bash
source .venv/bin/activate
python servir_historico.py
```

Abra [a aplicação local](http://127.0.0.1:8765/). Para ativar o ambiente em outro terminal, execute novamente `source .venv/bin/activate` na raiz.

## Backup e restauração dos bancos

```bash
bash backup_bancos.sh
```

O script usa o `sqlite3` da biblioteca padrão do Python. Cada execução com bancos disponíveis grava em um diretório privado sob `backups/`, identificado por data e hora UTC e um sufixo único. São selecionados `capturas_sadhi.sqlite`, `historico_docentes.sqlite` e `dados/gestao_historico.sqlite`, preservando esses caminhos dentro do backup. Bancos ausentes são informados e ignorados. Cada cópia passa por `PRAGMA integrity_check`. Se alguma cópia falhar, o script tenta os demais bancos e retorna erro ao final.

O SQLite faz um snapshot consistente de cada banco, incluindo transações confirmadas no WAL. Para guardar os três arquivos como um conjunto entre operações, encerre primeiro a coleta e a aplicação. Mantenha o diretório de backup em armazenamento privado.

### Restauração

Encerre o Flask, o importador e qualquer processo que esteja usando os bancos. Selecione o diretório de backup e o caminho de **um** banco por vez. O exemplo deixa o arquivo anterior e seus auxiliares em um diretório de reversão. Execute em Bash, na raiz do projeto.

```bash
set -e
backup='backups/SUBSTITUA-PELO-DIRETORIO-ESCOLHIDO'
banco='dados/gestao_historico.sqlite'
copia="$backup/$banco"

test "$(sqlite3 -readonly "$copia" 'PRAGMA integrity_check;')" = ok
mkdir -p -- "$(dirname -- "$banco")"
reserva=$(mktemp -d backups/antes-da-restauracao.XXXXXX)
temporario=$(mktemp -- "${banco}.restauracao.XXXXXX")
cp -- "$copia" "$temporario"
test "$(sqlite3 -readonly "$temporario" 'PRAGMA integrity_check;')" = ok

for sufixo in '' -wal -shm -journal; do
    if [ -e "$banco$sufixo" ]; then
        mv -- "$banco$sufixo" "$reserva/"
    fi
done
mv -- "$temporario" "$banco"
test "$(sqlite3 -readonly "$banco" 'PRAGMA integrity_check;')" = ok
printf 'Arquivos anteriores preservados em %s\n' "$reserva"
```

Para restaurar outro banco, ajuste `banco` para o caminho correspondente. Só reinicie a aplicação depois da verificação final. Se precisar reverter, com os processos parados, preserve a cópia restaurada junto com seus arquivos auxiliares em outro diretório e recoloque o conjunto anterior guardado em `reserva`.

## Reprodução automatizada

Na raiz do repositório, coloque uma cópia local autorizada de `capturas_sadhi.sqlite` com as disciplinas e as disponibilidades do período. Com a `.venv` preparada e o banco disponível, a reprodução dispensa login no SADHI e instalação do Chromium.

```bash
TEMPO=120 bash reproduzir_experimento.sh 2027.1
```

O script ativa a `.venv`, normaliza as ofertas, gera blocos e encaixes, cruza as disponibilidades, executa o CP-SAT, gera a grade e avalia a proposta. Cada execução grava seus CSVs, a grade semanal e os relatórios em um diretório novo sob `experiments/private/`, informado no terminal. O módulo padrão é `2027.1` e o limite padrão de busca é de 60 segundos. Para usar os filtros opcionais, execute `escalonar.py` diretamente, conforme as instruções abaixo.

## Teste local do site

```bash
python3 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

Abra [o site local](http://127.0.0.1:8000/) no navegador.

## Coleta autenticada na VM Ubuntu Desktop

Execute no diretório do projeto.

```bash
bash instalar_dependencias.sh
source .venv/bin/activate
python importador_sadhi.py
```

Faça login na janela aberta pelo importador, navegue até a tabela desejada e volte ao terminal para revisar a captura. O importador grava as tabelas em `capturas_sadhi.sqlite` no diretório de execução. A captura usa a sessão local do navegador com interface gráfica.

## Captura em lote

Na janela do importador, abra a lista de docentes do período desejado. Digite `b` no terminal para buscar links diretos com o rótulo **Ver vínculos** nas linhas visíveis. Indique a coluna com o nome e revise a lista antes de iniciar. Após a leitura, o importador pede confirmação para salvar as capturas novas.

A captura em lote usa os links da lista aberta e não percorre outras páginas. O comando `i` informa se o SADHI apresenta **Ver vínculos** como link ou botão. Fluxos com um botão de seleção ainda podem ser capturados pelo comando manual.

O resumo indica quem está sem aulas no período. Isso inclui registros com `0 h/a` na lista e aqueles cuja carga não aparece e cuja página de vínculos abre sem tabela. Falhas de navegação, de autenticação ou de leitura com carga informada aparecem como pendências.

## Captura da disponibilidade docente

Abra a lista do período que mostra **Ver Disponibilidade** ao lado dos docentes e digite `v` no terminal. O lote abre a grade **Disponibilidade de horários** pelos links dessa lista. Informe a coluna com o nome e o período. O lote pede confirmação antes de gravar as capturas novas sob o tipo `disponibilidade` no SQLite.

O importador confere a estrutura dos 80 horários da semana, mantém as faixas mostradas no SADHI e avisa se elas diferirem da grade local. Ele lê os rótulos **Preferencial** e **Não Preferencial** nas células. A grade incompleta, um rótulo desconhecido ou uma página sem a tabela aparecem como pendência. Se a disponibilidade estiver em outra página do SADHI, abra a tabela e use a captura manual, pressionando Enter no terminal e escolhendo o tipo `h`.

## Histórico oficial por turma

A fonte principal é o **relatório oficial de grades finais por turma do SADHI**. A janela abrange 2023.1 a 2026.2. O acervo docente e as disponibilidades já coletadas permanecem no banco para auditoria e comparação. O menu histórico coleta apenas as páginas oficiais por turma.

### Piloto INFO1M de 2023.1

Na VM do operador, com a `.venv` ativa, execute:

```bash
python importador_sadhi.py --historico --periodos 2023.1
```

1. Faça login e abra a grade final oficial da INFO1M de 2023.1. Se a página coletiva já exibir a turma e as demais grades, mantenha todas abertas no mesmo quadro.
2. Digite `i` e confira a seção **Diagnóstico das grades oficiais por turma**. Ela mostra a contagem de tabelas, rótulos, caminhos semânticos, formatos de linhas e mesclas, com os valores individuais mascarados.
3. Digite `t`, selecione o quadro quando houver mais de um e confirme a gravação. O comando preserva as tabelas e o contexto do quadro no SQLite histórico. A captura bruta ainda fica pendente de interpretação por turma. Quadros idênticos na mesma origem e no mesmo semestre reutilizam o ID da captura.
4. Para reproduzir o diagnóstico fora da sessão autenticada, informe o ID retornado pelo comando `t`:

```bash
python importador_sadhi.py --diagnosticar-turmas "$ID_CAPTURA"
```

O piloto em 2023.1 recuperou **30 h/a oficiais da INFO1M**, ante **15 h/a na reconstrução antiga**. A captura teve 42 tabelas semanais e 42 tabelas de professores, associadas pelo rótulo completo da turma. Execute o importador histórico sem `--periodos` para selecionar a janela completa. Abra o relatório de um semestre por vez e confirme cada captura nova com `t`.

### Formato normalizado e visualização

O visualizador usa grades oficiais por turma como fonte padrão e processa automaticamente as capturas do SQLite. O leitor associa as tabelas semanais às tabelas **Professores** pelo rótulo completo. A grade semanal determina as posições alocadas. Células apenas numéricas ficam fora da carga. A tabela de professores é usada para conferir docente, disciplina e total alocado, sem preencher lacunas da grade. Cada alerta mantém a referência à captura e, quando possível, à célula original. Uma grade cuja contagem de posições diverge do cabeçalho permanece incompleta. É possível revisar um formato excepcional com `--extracoes-turma`, que recebe JSONs privados com `captura_id` e uma lista `turmas`.

| Objeto | Campos |
| --- | --- |
| Turma | `turma`, `id_turma` quando disponível, `nominal`, `alocadas`, `referencia_nominal`, `referencia_alocadas`, `aulas` |
| Aula | `docente`, `disciplina`, `dia`, `turno`, `posicao`, `inicio`, `fim`, `referencia` |
| Evidências opcionais | `id_docente` com `evidencia_id_docente`, ou `id_aula_compartilhada` com `evidencia_compartilhamento` |

Cada referência é uma lista `[tabela, linha, coluna]` com índices a partir de 1 nas tabelas visíveis capturadas. Cada aula representa uma posição oficial. Uma célula geminada pode ser referenciada em várias posições distintas. Os totais são conferidos com os cabeçalhos referenciados. A turma cuja contagem diverge fica incompleta no visualizador, com o motivo registrado por turma.

A visão docente agrupa as aulas oficiais do mesmo professor por horário. A mesma faixa conta uma vez para a ocupação docente. Sobreposições e simultaneidades sem compartilhamento confirmado são registradas para revisão. O acervo docente antigo fornece candidatos de identidade. Só se usa seu ID como confirmado quando há correspondência documentada no banco. A coincidência de nomes sem ID serve apenas para agrupar um rótulo dentro do semestre, desde que não haja conflito de identificadores.

```bash
mkdir -p dados
saida=$(mktemp -d dados/historico-oficial.XXXXXX)
python visualizar_historico.py --saida "$saida"
xdg-open "$saida/historico_horarios.html"
```

Para revisar manualmente uma captura de formato excepcional, acrescente `--extracoes-turma CAMINHO.json`. O processamento automático continua nos demais quadros. Use `--legado-docente` apenas para consultar a visão antiga em outro diretório. A comparação local registra diferenças de carga e faixas e inclui o caso INFO1M de 2023.1. Para regenerar a interface após novas capturas, use um diretório novo com `--saida`.

O arquivo `--esquemas` usa o cabeçalho CSV `id_docente;semestre;esquema` e aceita `segunda-quarta`, `quarta-sexta` e `indefinido`. Um esquema pode ser inferido quando os dias ocupados são compatíveis com apenas um dos padrões. M1–M4 do primeiro dia, V5–V6 e N1–N4 do último dia são apurados independentemente de disponibilidades. Semestres ausentes e esquemas indefinidos ou candidatos ficam sem contagem crítica.

As capturas brutas, os indicadores, o HTML e os CSVs permanecem locais. `validar_historico.py` e `avaliar_historico.py` continuam disponíveis para consultar o acervo legado já capturado.

### Cadastro e validação temporal

Inicie a aplicação na raiz do projeto, com as dependências instaladas.

```bash
python servir_historico.py
```

Abra [a aplicação local](http://127.0.0.1:8765/). O Flask escuta apenas em `127.0.0.1`. O comando usa `historico_docentes.sqlite` em modo somente leitura e grava cadastro, confirmações, regras e auditoria em `dados/gestao_historico.sqlite`. Na primeira abertura, o arquivo `dados/cadastro_docentes.json` é importado se existir. Use `--cadastro-inicial` para indicar outro backup inicial. Depois disso, o SQLite de gestão é a fonte das edições. Use `--gestao` para escolher outro banco privado e `--porta` para mudar a porta local.

As grades antigas do SADHI podem exibir retroativamente o nome de quem substituiu um docente. O cadastro mantém ID interno, ID SADHI confirmado quando disponível, nome, aliases exatos, limites de vínculo, situação funcional, substituições, períodos de atuação e evidências. O campo `criterios_prioridade` reserva espaço para dados futuros.

Os limites de ingresso e saída são inclusivos, e saída significa o último semestre ativo. As contagens individuais usam apenas períodos de atuação explicitamente confirmados por evidência. Um vínculo aberto precisa ser informado no cadastro e não decorre automaticamente de uma data de ingresso. Grades sem esquema conhecido ou sem atribuições validadas ficam sem contagem crítica. A média usa somente semestres ativos, validados e apuráveis. O percentual de carga crítica usa somente a carga validada com esquema apurável. A cobertura histórica divide os semestres com atribuições validadas pelos semestres de atuação confirmada na janela.

No **Cadastro e validação em lote**, filtre por nome, situação ou semestre, marque os docentes desejados e faça a prévia. A ação **Preencher 2023.1** prepara a confirmação daquele semestre, preservando a data de ingresso. A data mais antiga observada no SADHI continua sendo exibida separadamente. A edição individual é feita na própria tabela.

Use **+ Novo docente** para cadastrar alguém que não aparece nas capturas. O ID interno é gerado na aplicação; um ID SADHI é opcional. A prévia verifica possíveis duplicidades com nomes, aliases e IDs já encontrados. Na transferência, **+ Novo docente de destino** permite fazer o cadastro sem sair da seção.

Em **Transferir atribuições**, escolha o nome original que consta no SADHI, o destino e o intervalo. É possível limitar por turmas, disciplinas e inconsistência temporal. Também é possível marcar várias linhas de uma mesma origem em **Inconsistências** e transferir somente essas posições. A seleção localiza as referências originais mesmo quando a autoria corrigida aparece como desconhecida.

A prévia apresenta os totais por semestre, turmas, disciplinas e choques de horário. Antes de confirmar, registre a atuação do destino no período com evidência. Quando houver regras conflitantes, escolha explicitamente quais ficarão subordinadas à transferência. As regras anteriores continuam valendo fora do escopo selecionado. Regras por intervalo e filtros também são avaliadas ao importar outras capturas. Seleções feitas por posição são restritas às referências conferidas.

Em **Auditoria**, consulte a revisão da transferência com origem, destino, critérios, referências afetadas, data, justificativa e evidência. As revisões antigas mantêm os valores anteriores. Use **Desfazer última operação** para restaurar o estado anterior sem modificar a captura bruta.

Em **Inconsistências**, a aba inicial mostra os casos pendentes. **Resolvidas** mostra atribuições originalmente inconsistentes com autoria corrigida e temporalmente validada, mantendo a trilha original. Os filtros no cabeçalho aceitam múltiplos valores por coluna. Na faixa, é possível filtrar por dia e pela sobreposição com o intervalo informado. O checkbox do cabeçalho seleciona só a página atual. **Selecionar todos os filtrados** inclui outras páginas. A transferência usa apenas a seleção que corresponde aos filtros e informa quantos itens marcados ficaram fora.

O dashboard separa **Base histórica**, **Qualidade dos dados**, **Inconsistências e correções** e **Elegibilidade ao escalonamento**. Um semestre com alguma grade validada indica presença no acervo. A completude compara turmas validadas com turmas identificadas nas páginas arquivadas. Os indicadores de inconsistência mostram separadamente a fração de ocorrências comprovadas na base oficial por turma e a fração entre as atribuições cuja situação original foi classificável. O funil mede ocupação em horários distintos por docente ou rótulo, enquanto a base oficial e os indicadores de qualidade contam posições por turma.

O seletor **Semestre-alvo** começa em `2027.1`. A aplicação lê em modo somente leitura as disciplinas com carga positiva das capturas com seção vazia de `capturas_sadhi.sqlite`, usando o mesmo normalizador do pipeline. A opção `--banco-ofertas` indica outro arquivo de disciplinas. O cadastro permite classificar registros e ajustar a elegibilidade por semestre, individualmente ou em lote. Registros históricos, genéricos, provisórios e de autoria desconhecida continuam disponíveis na consulta. O ranking aceita somente docentes reais elegíveis, com identidade confirmada, atuação validada e horário crítico apurável em semestres anteriores ao alvo.

Use **Validação histórica** no menu ou abra uma etapa pelos indicadores do dashboard.

- **Identidades docentes** mostra os candidatos por nome exato e único, com as fontes disponíveis, além dos confirmados e casos ambíguos. Pesquise, marque os pares conferidos e gere a prévia. A confirmação de identidade fica separada dos períodos de atuação.
- **Períodos de atuação** mostra a primeira e a última aparição, as atribuições, as inconsistências e a matriz dos oito semestres. Marque docentes para revisar um intervalo ou células para tratar semestres específicos. Use **Toda a janela histórica** quando a evidência cobrir os oito semestres. Registre afastamentos, retornos, períodos conflitantes ou pendentes nas células correspondentes. A matriz preserva as datas de ingresso e saída e tem precedência sobre os períodos antigos somente nas células revisadas.
- **Esquemas semanais** mostra os dias com aulas, as cargas diárias e a origem da classificação. Selecione as grades e confirme em lote o esquema observado. A classificação gravada pelo navegador tem precedência sobre o CSV na visão corrigida. Uma quarta-feira isolada é candidata aos dois padrões. Outro esquema e indefinido ficam sem contagem crítica. As grades registram a ocupação observada.
- **Elegibilidade ao semestre-alvo** mostra as disciplinas já importadas e permite registrar a revisão ou exclusão em lote. O ranking exige participação de um docente real nas disciplinas do semestre-alvo.

Cada etapa tem busca, contadores e filtro por situação. Confira a prévia antes de gravar. **Desfazer última operação** restaura a revisão anterior e mantém a trilha de auditoria. As confirmações ficam no banco de gestão e são refletidas nas grades, no dashboard e nos rankings durante a mesma sessão.

A prévia quantifica posições e semestres afetados, e a confirmação grava o JSON normalizado no SQLite privado em uma única revisão. Após a gravação, o painel e as grades passam a usar a nova revisão. O seletor **Atribuições** mantém disponíveis a autoria original e a corrigida.

Para importar períodos em lote, use CSV separado por ponto e vírgula com o cabeçalho `id;inicio;fim;evidencia`. `fim` vazio declara um período aberto. O campo `nome` pode substituir `id` quando a correspondência for inequívoca. A aplicação também restaura um cadastro JSON anterior mediante prévia. Os backups JSON e CSV e os valores de auditoria são baixados localmente. Após importar novas capturas na VM, use **Atualizar capturas locais** para reler a fonte enquanto o servidor continua aberto.

A edição pelo navegador dispensa gerar HTML manualmente. `visualizar_historico.py` permanece disponível para exportações estáticas de consulta. A camada temporal usa os ingressos informados de Daniel Luna (2026.1) e Lucas Paiva (2026.2). O registro de substituição de Marcos Antônio serve como contexto e não é usado para atribuir aulas sem evidência individual.

## Exportação das disciplinas

Com o banco de capturas na pasta do projeto, execute.

```bash
python3 normalizar_disciplinas.py
```

O script lê `capturas_sadhi.sqlite` e cria `disciplinas_sadhi.csv` com uma linha por oferta. Para usar outros caminhos, informe `--banco` e `--saida`. O CSV usa ponto e vírgula como separador e preserva o texto de agrupamento do SADHI.

Use `--modulo 2027.1` para exportar só esse módulo e `--secao-vazia` para usar só as capturas com seção vazia, como as do lote. O filtro ajuda quando uma captura manual com seção preenchida repete as ofertas do lote. O comando informa a carga total em h/a e lê o banco sem alterá-lo.

## Exportação dos blocos de aulas

```bash
python3 normalizar_disciplinas.py --blocos
```

O comando cria `blocos_sadhi.csv`. Cada linha representa um bloco de aulas consecutivas de uma oferta e mantém os dados de origem. A coluna `aulas_consecutivas` indica a duração do bloco. Para somar as aulas geradas, use essa coluna, pois `ch_no_modulo` repete a carga da oferta em cada bloco.

A exportação reconhece pares e grupos de quatro aulas geminadas. Para **Duas aulas geminadas e uma separada**, cada três aulas geram um bloco de duas e um bloco unitário. O agrupamento original permanece no CSV para o escalonador manter a aula unitária separada do par. Para **Indiferente**, cada aula gera um bloco unitário sem exigência de geminação. Uma oferta com carga de **1 h/a** sempre gera um bloco unitário, independentemente do agrupamento. Uma oferta de **2 h/a** marcada como **Quatro aulas geminadas** ou **Duas aulas geminadas e uma separada** gera um único encontro semanal de duas aulas consecutivas. Nos demais casos, se a carga positiva for incompatível com a duração ou o agrupamento não tiver regra cadastrada, o comando identifica a oferta e interrompe a exportação. O identificador da oferta vale dentro do CSV gerado.

Para gerar os blocos de um lote de 2027.1, use:

```bash
python3 normalizar_disciplinas.py --blocos --modulo 2027.1 --secao-vazia --saida blocos_2027_1_lote.csv
```

Se houver agrupamentos sem regra ou cargas incompatíveis, o comando lista todas as ofertas que precisam ser revistas antes de criar o CSV.

## Encaixes na grade do campus

```bash
python3 gerar_encaixes.py blocos_2027_1_lote.csv --saida encaixes_2027_1.csv
```

Cada linha indica um possível dia e horário de início de um bloco no turno da oferta. A grade de segunda a sexta tem seis horários pela manhã, seis à tarde e quatro à noite. A coluna `minutos_de_intervalo` soma o tempo de pausa entre as aulas do bloco. Os encaixes são candidatos calculados a partir da grade. A escolha do horário ainda depende da regra sobre intervalos, da disponibilidade e dos conflitos entre ofertas.

## Preferências docentes nos encaixes

Com as disponibilidades já salvas no SQLite, execute:

```bash
python cruzar_disponibilidade.py encaixes_2027_1.csv --saida encaixes_2027_1_com_disponibilidade.csv
```

O cruzamento usa docente, módulo, dia e faixa horária exata. Cada linha ganha três contagens de aulas: `preferenciais`, `nao_preferenciais` e `sem_informacao`. Uma captura ausente ou uma faixa divergente aparece como aula sem informação. Todas as opções de encaixe continuam no CSV para que o escalonador possa aplicar as regras de preferência.

## Primeira proposta de grade semanal

Com a `.venv` ativa:

```bash
python -m pip install -r requirements.txt
python escalonar.py encaixes_2027_1_com_disponibilidade.csv --saida proposta_grade_2027_1.csv
```

O CP-SAT escolhe um encaixe por bloco e impede sobreposição de docente ou turma dentro do módulo. Por padrão, permite atravessar intervalos dentro do turno, penaliza horários não preferenciais e prioriza opções com informação de disponibilidade. Em um agrupamento misto, a aula avulsa não fica imediatamente antes ou depois do par da mesma oferta. Para cenários mais restritos, use `--proibir-intervalos` ou `--bloquear-nao-preferenciais`. O segundo exige que todas as aulas do encaixe estejam marcadas como preferenciais.

O limite padrão de busca é de 60 segundos. Use `--tempo` para mudar esse limite. A saída indica se a solução é ótima ou apenas viável dentro do tempo. A proposta ainda precisa das regras de prioridade do campus, das restrições de salas e de eventuais exceções de simultaneidade.

## Abrir a grade no navegador

```bash
python3 visualizar_grade.py proposta_grade_2027_1.csv
xdg-open grade_semanal.html
```

Selecione o módulo e a turma ou docente. A página mostra os encontros na semana, os horários não preferenciais e os intervalos atravessados. Use **Imprimir / salvar PDF** para imprimir a vista atual. O HTML funciona localmente e contém os dados da proposta. Se usar `--saida` com um nome personalizado, coloque o arquivo em `dados/` para mantê-lo fora do Git.

## Avaliar uma proposta existente

```bash
python3 avaliar_grade.py proposta_grade_2027_1.csv --saida dados/avaliacao-2027-1
python3 visualizar_metricas.py dados/avaliacao-2027-1
xdg-open dados/avaliacao-2027-1/dashboard_metricas.html
```

A avaliação lê o CSV da proposta. Cada linha deve representar um bloco selecionado. Use um diretório de saída novo para cada avaliação. Por padrão, ambos os scripts usam `dados/avaliacao/`. O dashboard usa o estilo do portal e funciona como arquivo local, sem dependências externas.

| Arquivo | Conteúdo |
| --- | --- |
| `metricas_globais.json` | Indicadores consolidados e por módulo, nome e SHA-256 do CSV de origem e períodos de captura presentes no CSV |
| `metricas_docentes.csv` | Uma linha por docente e módulo, com horários diários em um campo JSON e satisfação indefinida em branco |
| `metricas_docentes.json` | Métricas individuais estruturadas, com satisfação indefinida em `null` |
| `dashboard_metricas.html` | Indicadores e composição das aulas por módulo, gráficos e tabela filtráveis por docente dentro do módulo |

Guarde os relatórios com identificação docente em `dados/` ou `experiments/private/` e abra o HTML localmente. A reprodução também conserva os CSVs intermediários, o CSV da proposta e `grade_semanal.html` no diretório da rodada.

A carga é a soma de `aulas_consecutivas`. A participação global de cada categoria usa o total de h/a como denominador. A satisfação é `100 × preferenciais / (preferenciais + nao_preferenciais)`. A cobertura é `100 × (preferenciais + nao_preferenciais) / horas_aula`. Quando a disponibilidade conhecida é zero, o índice individual fica indefinido. Média, mediana, mínimo, máximo e desvio padrão populacional usam apenas docentes com índice definido. O indicador “todas preferenciais” exige que toda a carga seja preferencial.

Turmas e ofertas são contadas dentro de cada módulo. O consolidado agrupa a satisfação pelo nome do docente, somando as aulas entre módulos antes de calcular seu índice. A média de dias com aulas considera cada par docente–módulo. Os dias indicam aulas previstas na grade semanal. Cada lacuna positiva entre blocos do mesmo docente no mesmo dia e módulo conta como uma janela, inclusive entre turnos. O tempo ocioso é a soma dessas lacunas, em minutos. Pausas internas entram no indicador de blocos com intervalo. Conflitos contam pares de blocos no mesmo módulo, dia, turno, posição e recurso. Um conflito de docente e um conflito de turma no mesmo par contam separadamente.

## Roadmap

### Equidade Temporal e Histórico de Penalizações Docentes

- Reutilizar a leitura validada no piloto de 2023.1 para conferir os totais por turma e completar a coleta dos oito semestres. Revisar separadamente formatos que não forem reconhecidos.
- Reconstruir a ocupação docente a partir das grades de turma, verificar identidades e compartilhamentos e registrar divergências em relação ao acervo legado.
- Consolidar as datas e os períodos de atuação do cadastro, revisar a autoria retroativa e medir cobertura temporal antes de usar o histórico na compensação. Preservar lacunas de autoria, esquema e fonte. Usar as disponibilidades históricas já arquivadas somente nas avaliações em que a origem e o período puderem ser confirmados.
- Depois de concluir a base oficial, estudar prioridade compensatória, decaimento temporal, normalização por carga e cobertura, rodízio de horários críticos e continuidade de esquema. A integração com a função objetivo depende da definição dos critérios e pesos.

## Desenvolvimento com Codex

Use esta pasta como raiz do projeto. O arquivo AGENTS.md orienta o trabalho do agente. O código pode ser editado no ambiente de desenvolvimento e executado na VM com acesso ao SADHI.

Use dados sintéticos no desenvolvimento. Com capturas existentes, a normalização e o escalonamento podem ser executados sem repetir a coleta.
