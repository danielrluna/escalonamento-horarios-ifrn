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

O arquivo `--esquemas` usa o cabeçalho CSV `id_docente;semestre;esquema` e aceita `segunda-quarta`, `quarta-sexta`, `segunda-sexta`, `terca-quinta`, `outro` e `indefinido`. Os quatro blocos principais incluem todos os dias entre os extremos. A inferência escolhe o menor bloco compatível e deixa empates como candidatos. Apenas quarta-feira fica indefinida. Segunda–sexta é inferido somente quando há aulas nos cinco dias. Se for o único bloco compatível e faltarem dias, ele fica como candidato.

Para qualquer um dos quatro blocos, as posições críticas são M1–M4 do primeiro dia, V5–V6 do último dia e N1–N4 do último dia. A apuração conta apenas as posições ocupadas, uma vez por faixa do docente, mesmo quando a aula é compartilhada por várias turmas. Esquemas candidatos, **Outro esquema** e **Indefinido** ficam sem apuração enquanto não houver classificação compatível com uma regra. A visualização por docente usa uma legenda para distinguir as três categorias e as aulas regulares. Os dias observados na grade são dias com aulas.


As capturas brutas, os indicadores, o HTML e os CSVs permanecem locais. `validar_historico.py` e `avaliar_historico.py` continuam disponíveis para consultar o acervo legado já capturado.

### Cadastro e validação temporal

Inicie a aplicação na raiz do projeto, com as dependências instaladas.

```bash
python servir_historico.py
```

Abra [a aplicação local](http://127.0.0.1:8765/). O Flask escuta apenas em `127.0.0.1`. O comando usa `historico_docentes.sqlite` em modo somente leitura e grava cadastro, confirmações, regras e auditoria em `dados/gestao_historico.sqlite`. Na primeira abertura, o arquivo `dados/cadastro_docentes.json` é importado se existir. Use `--cadastro-inicial` para indicar outro backup inicial. Depois disso, o SQLite de gestão é a fonte das edições. Use `--gestao` para escolher outro banco privado e `--porta` para mudar a porta local.

As grades antigas do SADHI podem exibir retroativamente o nome de quem substituiu um docente. O cadastro mantém ID interno, ID SADHI confirmado quando disponível, nome, aliases exatos, limites de vínculo, situação funcional, substituições, períodos de atuação e evidências.

Os limites de ingresso e saída são inclusivos, e saída significa o último semestre ativo. As contagens individuais usam apenas períodos de atuação explicitamente confirmados por evidência. Um vínculo aberto precisa ser informado no cadastro e não decorre automaticamente de uma data de ingresso. Grades sem esquema conhecido ou sem atribuições validadas ficam sem contagem crítica. A média usa somente semestres ativos, validados e apuráveis. O percentual de carga crítica usa a carga total dos semestres apurados. A conferência temporal apresentada no histórico individual compara os semestres com atribuições validadas aos semestres de atuação confirmada. As duas coberturas de apuração do ranking têm denominadores próprios.

Use o menu lateral para abrir **Dashboard**, **Prioridades do escalonamento**, **Histórico**, **Cadastro**, **Ferramentas de validação** e **Diagnóstico**. Em telas menores, o menu fica acima do conteúdo. A categoria da página atual fica aberta e o estado das outras categorias é lembrado na sessão. Em **Ferramentas de validação → Inconsistências**, os atalhos de atribuição dão acesso às pendências de autoria, às regras e às transferências.

Em **Cadastro → Cidades**, informe o município, a UF e a distância de referência até o campus. A fonte ou o método é opcional. A pesquisa e os cabeçalhos ordenam e filtram a lista. Abra a contagem de associados para consultar os docentes. Uma cidade por par de nome e UF guarda a única distância de referência, compartilhada por todos os associados. As alterações passam por prévia e confirmação. A página oferece cadastro e edição.

Em **Cadastro → Docentes**, use **+ Novo docente** ou **Editar**. Somente o nome é obrigatório. A saída aparece para aposentadoria e saída definitiva do campus. Expanda **Classificação do registro** para cadastrar um docente histórico ou um registro genérico. A prévia de criação verifica nomes, aliases e IDs SADHI já encontrados. Na transferência, **+ Novo docente de destino** permite cadastrar sem sair da seção. Na linha do cadastro, **Avançado → Consultar e editar aliases** mantém os nomes alternativos e mostra a evidência cadastral anterior quando disponível.

Combine a pesquisa por nome, acima da tabela, com os filtros de classificação, situação funcional, vínculo, residência, participação no semestre-alvo e validação temporal. Os filtros rápidos ativam ou desativam as opções correspondentes. O vínculo é derivado da situação funcional cadastrada. Ativos e afastados continuam vinculados, enquanto saída definitiva e aposentadoria indicam desligamento. Situações ausentes ou desconhecidas deixam o vínculo em aberto. A participação usa as ofertas dos docentes reais no semestre mostrado. A elegibilidade é exibida à parte e também considera os ajustes do alvo. Os contadores são do catálogo inteiro. **Registros cadastrados** conta somente perfis gravados no banco de gestão. Os contadores de situação, vínculo e residência se referem aos registros de pessoas. **Históricos desligados** conta pessoas classificadas como históricas ou observadas no acervo com desligamento informado.

As colunas **Inconsistências pendentes** e **Inconsistências resolvidas** contam as ocorrências na linha do docente de origem. A situação **Inconsistente** exige uma ocorrência pendente. A situação **Confirmado** exige aulas com atuação validada em pelo menos um semestre e todas as atribuições de origem temporalmente validadas na visão corrigida. Os demais casos ficam **Pendentes**. A confirmação da identidade, a revisão dos períodos e a apuração dos esquemas semanais seguem os critérios próprios da validação histórica.

A cidade pode ser definida no formulário individual ou para vários docentes. A seleção do cabeçalho marca todos os resultados filtrados. Os lotes de associação e edição avançada usam apenas os selecionados que continuam no filtro no momento da prévia. O contador indica quantos marcados ficaram de fora. Use **Limpar seleção** para começar outro lote. A prévia identifica o alcance antes da confirmação. Use **Desfazer última associação** enquanto ela for a última operação ou **Diagnóstico → Auditoria** para desfazer a última operação do cadastro. Em **Edição avançada de períodos e dados históricos em lote**, é possível alterar a situação funcional, classificar registros genéricos e preparar a confirmação de 2023.1 com evidência.

O banco de gestão existente é compatível sem migração SQL manual. As revisões antigas são lidas com os novos cadastros vazios quando as chaves estiverem ausentes. A primeira gravação de cada tipo adiciona os respectivos mapas de cidades, residências, grupos e atributos por semestre à revisão. Os dados anteriores, inclusive aliases, observações, evidências e validações, permanecem disponíveis. As alterações de residência e distância valem na revisão corrente, inclusive ao trocar o semestre-alvo. Para reproduzir os dados de um experimento, registre a revisão exibida em **Auditoria** junto com o semestre-alvo e as referências das fontes. A revisão preserva os valores de residência, distância e atributos usados naquele momento. Mantenha o banco, backups e auditorias com informações individuais fora do Git.

Em **Transferir atribuições**, escolha o nome original que consta no SADHI, o destino e o intervalo. É possível limitar por turmas, disciplinas e inconsistência temporal. Também é possível marcar várias linhas de uma mesma origem em **Inconsistências** e transferir somente essas posições. A seleção localiza as referências originais mesmo quando a autoria corrigida aparece como desconhecida.

A prévia apresenta os totais por semestre, turmas, disciplinas e choques de horário. Antes de confirmar, registre a atuação do destino no período com evidência. Quando houver regras conflitantes, escolha explicitamente quais ficarão subordinadas à transferência. As regras anteriores continuam valendo fora do escopo selecionado. Regras por intervalo e filtros também são avaliadas ao importar outras capturas. Seleções feitas por posição são restritas às referências conferidas.

Em **Auditoria**, consulte a revisão da transferência com origem, destino, critérios, referências afetadas, data, justificativa e evidência. As revisões antigas mantêm os valores anteriores. Use **Desfazer última operação** para restaurar o estado anterior sem modificar a captura bruta.

Em **Inconsistências**, a aba inicial mostra os casos pendentes. **Resolvidas** mostra atribuições originalmente inconsistentes com autoria corrigida e temporalmente validada, mantendo a trilha original. Os filtros no cabeçalho aceitam múltiplos valores por coluna. Na faixa, é possível filtrar por dia e pela sobreposição com o intervalo informado. O checkbox do cabeçalho seleciona só a página atual. **Selecionar todos os filtrados** inclui outras páginas. A transferência usa apenas a seleção que corresponde aos filtros e informa quantos itens marcados ficaram fora.

O **Dashboard histórico** resume o acervo e oferece acesso às grades, ao cadastro, à validação e às inconsistências. Para cada semestre, a tabela distingue as grades armazenadas, as cargas conferidas e as aulas cujo docente tem atuação confirmada. A conferência da carga compara as posições extraídas com o total alocado no relatório de cada turma. **Importações** detalha as diferenças entre carga nominal e alocada e as páginas ou grades a revisar. As aulas com autoria pendente ficam separadas das atribuições comprovadamente incompatíveis com o período de atuação.

Clique em **Aulas com autoria pendente de confirmação** para abrir as mesmas posições contadas no indicador. A lista agrupa as aulas por docente ou rótulo e motivo, com detalhes de semestre, turma, disciplina, horário e autoria na visão original e corrigida. Registros genéricos e incompatibilidades comprovadas com o período de atuação ficam fora dessa contagem. Uma atuação pendente, por si só, não entra no indicador quando a identidade da autoria já está confirmada.

Siga a ação do grupo. Quando as aulas já têm uma transferência aplicada e a atuação do destino está confirmada, revise a identidade do cadastro de destino uma vez para resolver todas as aulas associadas. Se a fonte mostrar um rótulo genérico, revise a classificação no **Cadastro de docentes**. Para autoria desconhecida, reabra a **Transferência de atribuições** com as posições exatas do grupo quando houver evidência. Para correções incompletas ou conflitantes, use o atalho para atuação ou regras, conforme o motivo. A comparação entre os indicadores de cadastro e atuação usa a mesma população de docentes históricos, mas cada indicador mede sua própria confirmação.

Em **Prioridades do escalonamento**, o seletor oferece semestres com disciplinas importadas e carga positiva. A aplicação consulta as capturas de seção vazia de `capturas_sadhi.sqlite` em modo somente leitura, com o mesmo normalizador do pipeline. Use `--banco-ofertas` para indicar outro banco de ofertas. O ranking usa apenas docentes reais elegíveis no alvo e semestres anteriores com identidade confirmada, atuação confirmada e horários apuráveis. O cálculo parte das atribuições corrigidas e conta cada faixa de ocupação docente uma vez. A tabela de situações indica a etapa de revisão por docente. Um total de zero indica histórico apurado sem ocorrências. O traço indica ausência de apuração. Se só parte do histórico pôde ser apurada, o total corresponde aos semestres mostrados.

Em **Atributos de prioridade**, confira o grupo de rodízio do semestre, os dados de residência, a carga a escalonar, o histórico e o último esquema confirmado ou inferido antes do alvo. Edite a redução e suas horas quando conhecidas para uma linha ou para os docentes selecionados. No lote, use **Preservar** para manter valores individuais. **Não informado** deixa a situação de redução em aberto. **Somente com pendências** filtra falta de cidade, distância, situação da redução, horas de uma redução declarada ou histórico apurável. O grupo é opcional.

Em **Cadastro → Grupos de rodízio**, use **Novo grupo** ou **Editar** para informar o nome e, se necessário, observações. Escolha o semestre-alvo para consultar os totais de associados. Clique na contagem de um grupo para filtrar a lista de docentes. Combine a pesquisa por nome com os filtros de residência, classificação, situação funcional, vínculo, participação e grupo, incluindo **Sem grupo associado**. A tabela mostra a cidade, a distância de referência até o campus, a carga a escalonar, a situação da redução de CH e o grupo atual.

Use **Editar associação** na linha de um docente ou marque os registros desejados e use **Editar associações selecionadas**. A operação usa apenas os selecionados no filtro atual. Escolha o grupo de destino ou **Remover associação**, revise a prévia com a ação por docente e os grupos de origem e destino, e confirme. Novas associações exigem docentes reais elegíveis naquele semestre. Uma associação existente pode ser removida mesmo se o docente perder a elegibilidade. A auditoria permite desfazer a última operação. O catálogo é compartilhado entre semestres, e a composição é definida em cada semestre. A regra provisória é de no máximo um grupo por docente em cada semestre, sujeita à revisão na modelagem matemática. As observações são opcionais e entram nas revisões do banco de gestão já existente, sem migração SQL.

Em **Sugestões por cidade**, dois ou mais docentes elegíveis da mesma cidade podem servir de ponto de partida para o nome de um grupo. A sugestão abre o formulário de cadastro. Grupo e cidade têm identificadores independentes. O operador escolhe o nome do grupo e pode deixá-lo vazio, distribuir docentes da mesma cidade entre vários grupos, reunir docentes de cidades diferentes ou manter docentes sem grupo.

Abra o nome do docente no ranking para ver os semestres, os esquemas, as cargas e os motivos de ausência de apuração. **Semestres de atuação** contam as confirmações de vínculo. **Semestres com aulas** contam os semestres com ocupação associada ao docente na visão corrigida. **Semestres apurados** exigem identidade e atuação confirmadas, atribuições integralmente conferidas e um esquema apurável. A CH histórica conhecida soma as faixas registradas, incluindo as de semestres sem apuração. A CH apurada soma todas as faixas dos semestres apurados. A mesma faixa compartilhada conta uma vez.

| Indicador do ranking | Cálculo |
|---|---|
| Média de horários críticos | CH crítica total ÷ semestres apurados |
| CH crítica (%) | CH crítica total ÷ CH apurada × 100 |
| Cobertura por semestre (%) | Semestres apurados ÷ semestres com aulas × 100 |
| Cobertura por carga (%) | CH apurada ÷ CH histórica conhecida × 100 |

Um semestre comprovadamente sem aulas fica fora da cobertura por semestre. A situação **Sem aulas** requer um relatório docente que registre a ausência e tenha identidade validada, sem atribuição de origem que a contradiga. Quando a presença ou a ausência de aulas não pode ser verificada, o semestre aparece como **Dados insuficientes**. Assim, 100% de cobertura das aulas conhecidas pode coexistir com lacunas no período de atuação.

**Ocupação crítica** é uma aula alocada em uma posição crítica do esquema semanal. Ela sempre conta na CH crítica histórica. **Imposição crítica** é uma ocupação em posição crítica que a disponibilidade original conhecida do docente indicava como não preferencial. As disponibilidades originais até 2027.1 não estão acessíveis. A origem das preferências críticas fica desconhecida, inclusive nos relatórios históricos. Disponibilidades alteradas pela comissão não servem para distinguir ocupações voluntárias de impostas. A primeira coleta da disponibilidade original está prevista para 2027.2.

Em **Diagnóstico técnico**, expanda as métricas, as exclusões por etapa ou as divergências nas grades. O diagnóstico conta outros recortes, como horários distintos por docente ou rótulo. Os indicadores do acervo contam posições nas grades por turma.

Use **Validação histórica** no menu ou abra a aba correspondente pelos indicadores do dashboard. Cada aba tem seus próprios filtros, indicadores de progresso e seleção.

- **Identidades docentes** mostra o nome da fonte, o vínculo cadastral e a evidência usada para identificar cada registro. IDs SADHI documentados ou já validados identificam o docente quando as fontes são compatíveis e o vínculo é único. O filtro **Nome exato e inequívoco** reúne candidatos à confirmação em lote, como um mesmo nome nas células da grade, na tabela complementar de professores e em um único cadastro. Um nome exato pode ser confirmado pelo operador sem atribuir um ID apenas candidato. Cadastros manuais confirmados dispensam ID SADHI. Ambiguidades são revistas no cadastro, e é possível confirmar individualmente um cadastro sem correspondência mediante fonte. Use **Ver aulas com autoria desconhecida** para revisar posições de aula, separadamente da confirmação da identidade. Identidade conhecida e período de atuação são verificações distintas.
- **Períodos de atuação** usa quatro etapas. Filtre e marque docentes por situação, participação, nome ou quantidade de semestres com atuação confirmada. Selecione os semestres separadamente, inclusive semestres não consecutivos, e escolha a situação comum ao lote. **Confirmados** no filtro indica que todos os semestres têm situação conhecida. A coluna de atuação conta apenas os semestres de atuação confirmada. A prévia mostra o alcance, as aulas afetadas e os conflitos. Trocar uma atuação ou um afastamento registrado exige conferir o aviso. Um conflito com datas de ingresso ou saída, ou uma mudança que invalide a atuação de destino de uma autoria corrigida, bloqueia o lote para revisão. Datas cadastrais e períodos fora da seleção são preservados.
- **Esquemas semanais** mostra os dias com aulas, a carga diária, o esquema inferido, o esquema utilizado e sua situação. Filtre por docente, semestre, esquema, situação ou participação no semestre-alvo. O filtro **A revisar** reúne candidatos, casos indefinidos e conflitos. Uma inferência inequívoca alimenta a apuração quando identidade e atuação estão confirmadas. Para corrigir uma classificação, abra **Corrigir esquema** na linha de um docente e semestre e informe a fonte. A correção individual tem precedência sobre a inferência. A auditoria preserva o esquema e a fonte das revisões anteriores.

Escolha **Fonte da informação** e registre, se necessário, observações complementares. Na validação em lote, a mesma fonte vale para toda a seleção. A fonte da correção individual também fica gravada na revisão da auditoria. Após **Confirmar e salvar**, a aplicação atualiza as grades, os contadores, o dashboard e o ranking. **Desfazer última operação** restaura a revisão anterior e registra a reversão na auditoria.

A revisão em lote da elegibilidade fica em **Prioridades do escalonamento → Revisar elegibilidade dos participantes**. O seletor **Atribuições** no histórico mantém disponíveis as visões de autoria original e corrigida.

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

## Hospedagem administrativa

A preparação para o plano gratuito do PythonAnywhere usa WSGI autenticado, um perfil de configuração privado e dependências web separadas. O ambiente online é destinado à gestão, consulta, validação, correção, auditoria e exportação. Desenvolvimento, Codex, SADHI, Playwright, Chromium, modelagem matemática, CP-SAT, escalonamento e experimentos permanecem locais. Continue iniciando a aplicação local com `python servir_historico.py`, independentemente do servidor online.

Use `bash instalar_dependencias_web.sh` para preparar um ambiente virtual web. Use `bash backup_bancos.sh --snapshot` para gerar um snapshot verificado dos três bancos locais. As restaurações são administrativas e interativas por prévia e confirmação. O procedimento completo, incluindo dados fictícios, autenticação, divergências e recuperação, está na [documentação de implantação](docs/implantacao_pythonanywhere.md).

A gestão autenticada oferece os perfis `administrador` e `visualizador`. O visualizador consulta o dashboard, grades, cadastros, validação histórica e indicadores de prioridade em **Somente leitura**. O servidor bloqueia mudanças, auditoria detalhada, diagnóstico técnico e exportações para esse perfil. A permissão para consultar dados individuais reais depende de autorização do responsável pelo tratamento.

O cadastro privado usa `controle/autenticacao.sqlite` e fica fora dos snapshots docentes. A migração aproveita o hash do administrador já cadastrado e exige um novo login. Use `python administrar_gestao.py --config ARQUIVO usuarios --help` para ver os comandos. Os exemplos para o console do PythonAnywhere e a recuperação independente de usuários estão no [guia de implantação](docs/implantacao_pythonanywhere.md#gerenciamento-de-usuários).

## Roadmap

- A autenticação HTTPS administrativa foi validada no PythonAnywhere gratuito. Na próxima atualização autorizada, conferir a migração da conta existente, as permissões do visualizador e a recuperação separada do cadastro de usuários com dados fictícios.
- Conceder acessos de visualização a dados individuais reais após autorização do responsável pelo tratamento. Revisar periodicamente as contas ativas, a quota, a renovação e a recuperação da instância.

### Equidade Temporal e Histórico de Penalizações Docentes

- Oito semestres integram o dashboard histórico. Revisar as grades com extração incompleta em 2024.2, conferindo as referências e as cargas alocadas nas páginas já arquivadas.
- A página de prioridades apura quatro blocos semanais a partir da ocupação reconstruída das grades de turma. Revisar os candidatos e os casos indefinidos com evidência por docente e semestre, bem como as divergências de autoria e compartilhamento.
- Consolidar os períodos de atuação, revisar a autoria retroativa e preservar as lacunas de identidade, esquema e cobertura antes de usar o histórico na compensação.
- A partir de 2027.2, preservar as disponibilidades originais e distinguir as ocupações críticas originalmente preferenciais, impostas e de origem desconhecida. Contabilizar toda ocupação crítica no histórico. Na futura função objetivo, dispensar a penalização específica por imposição quando a posição crítica tiver sido originalmente preferencial. Manter indisponibilidades absolutas explicitamente identificadas como restrições rígidas.
- Usar os filtros combinados do cadastro para revisar a classificação, a situação, o vínculo e a participação no semestre-alvo antes de completar os atributos.
- Preencher e conferir os cadastros privados de residência e redução de CH. Revisar os grupos no cadastro próprio e confirmar a composição por semestre-alvo. Na modelagem matemática, reavaliar a regra provisória de um grupo por docente e semestre.
- Na modelagem futura, preservar a ordem de prioridade por existência de redução de CH, maior distância da residência fixa ao campus e maior CH no semestre. Usar compensação por ocupação crítica, continuidade dos esquemas semanais e rodízio como critérios complementares. A mudança de bloco de dias entre semestres deverá gerar penalidade. Validar a forma de cálculo antes de definir pesos, normalização ou pontuação combinada.

## Desenvolvimento com Codex

Use esta pasta como raiz do projeto. O arquivo AGENTS.md orienta o trabalho do agente. O código pode ser editado no ambiente de desenvolvimento e executado na VM com acesso ao SADHI.

Execute a suíte automatizada, incluindo as regressões de autenticação HTTPS, com `.venv/bin/python -m unittest discover -s tests`. Use dados sintéticos no desenvolvimento. Com capturas existentes, a normalização e o escalonamento podem ser executados sem repetir a coleta.
