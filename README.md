# Escalonamento de horários docentes do IFRN

Projeto experimental de escalonamento para o Campus Ipanguaçu. O site reúne a metodologia, o tutorial e as grades publicadas. [Site do projeto no GitHub Pages](https://danielrluna.github.io/escalonamento-horarios-ifrn/)

## Reprodução automatizada

Na raiz do repositório, coloque uma cópia local autorizada de `capturas_sadhi.sqlite` com as disciplinas e as disponibilidades do período. Com o banco disponível, a reprodução dispensa login no SADHI e instalação do Chromium.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
TEMPO=120 bash reproduzir_experimento.sh 2027.1
```

O script ativa a `.venv`, normaliza as ofertas, gera blocos e encaixes, cruza as disponibilidades, executa o CP-SAT e gera `grade_semanal.html` na raiz. O módulo padrão é `2027.1` e o limite padrão de busca é de 60 segundos. Antes de rodar, preserve as saídas locais que queira guardar. O script remove os CSVs de saída do módulo e o HTML local antes de gerar novos arquivos. Para usar os filtros opcionais, execute `escalonar.py` diretamente, conforme as instruções abaixo.

## Teste local do site

```bash
python3 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

Abra [o site local](http://127.0.0.1:8000/) no navegador.

## Coleta autenticada na VM Ubuntu Desktop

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

## Captura em lote

Na janela do importador, abra a lista de docentes do período desejado. Digite `b` no terminal para buscar links diretos com o rótulo **Ver vínculos** nas linhas visíveis. Indique a coluna com o nome e revise a lista antes de iniciar. Após a leitura, o importador pede confirmação para salvar as capturas novas.

A captura em lote usa os links da lista aberta e não percorre outras páginas. O comando `i` informa se o SADHI apresenta **Ver vínculos** como link ou botão. Fluxos com um botão de seleção ainda podem ser capturados pelo comando manual.

O resumo indica quem está sem aulas no período. Isso inclui registros com `0 h/a` na lista e aqueles cuja carga não aparece e cuja página de vínculos abre sem tabela. Falhas de navegação, de autenticação ou de leitura com carga informada aparecem como pendências.

## Captura da disponibilidade docente

Abra a lista do período que mostra **Ver Disponibilidade** ao lado dos docentes e digite `v` no terminal. O lote abre a grade **Disponibilidade de horários** pelos links dessa lista. Informe a coluna com o nome e o período. O lote pede confirmação antes de gravar as capturas novas sob o tipo `disponibilidade` no SQLite.

O importador confere a estrutura dos 80 horários da semana, mantém as faixas mostradas no SADHI e avisa se elas diferirem da grade local. Ele lê os rótulos **Preferencial** e **Não Preferencial** nas células. A grade incompleta, um rótulo desconhecido ou uma página sem a tabela aparecem como pendência. Se a disponibilidade estiver em outra página do SADHI, abra a tabela e use a captura manual, pressionando Enter no terminal e escolhendo o tipo `h`.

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

## Desenvolvimento com Codex

Use esta pasta como raiz do projeto. O arquivo AGENTS.md orienta o trabalho do agente. O código pode ser editado no ambiente de desenvolvimento e executado na VM com acesso ao SADHI.

Use dados sintéticos no desenvolvimento. Com capturas existentes, a normalização e o escalonamento podem ser executados sem repetir a coleta.
