"""Gera uma grade semanal interativa a partir do CSV da proposta."""
import argparse
import csv
import json
from pathlib import Path

from gerar_encaixes import DIAS, GRADE

NUMEROS = (
    "primeiro_horario", "ultimo_horario", "minutos_de_intervalo",
    "preferenciais", "nao_preferenciais", "sem_informacao",
)
CHAVE = ("modulo", "id_oferta", "bloco_na_oferta")
CAMPOS = {*CHAVE, *NUMEROS, "dia", "turno", "inicio", "fim", "docente", "turma", "disciplina"}

PAGINA = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Grade semanal · Ipanguaçu</title>
<style>
:root{font-family:system-ui,sans-serif;color:#182c27;background:#f1f5f2}
*{box-sizing:border-box}
body{margin:0}
header{background:#12392f;color:#fff;padding:1.6rem max(1.2rem,calc((100vw - 1320px)/2))}
h1{margin:0;font-size:clamp(1.55rem,4vw,2.1rem)}
header p{margin:.45rem 0 0;color:#d3e8dc}
main{max-width:1360px;margin:auto;padding:1.2rem}
.filters{display:flex;align-items:end;gap:.8rem;flex-wrap:wrap}
label{display:grid;gap:.3rem;font-size:.88rem;font-weight:700}
select,button{max-width:min(27rem,85vw);padding:.55rem .65rem;border:1px solid #aabbb2;border-radius:.35rem;background:white;color:#182c27;font:inherit}
button{cursor:pointer}
#resumo{font-size:.94rem;color:#384b43}
section{margin-top:1.2rem;break-inside:avoid}
h2{margin:0 0 .45rem;font-size:1.08rem}
.scroll{overflow-x:auto;border:1px solid #c8d4cd;border-radius:.42rem;background:white}
table{width:100%;min-width:790px;border-collapse:collapse;table-layout:fixed}
th,td{padding:.44rem;border:1px solid #dde6df;vertical-align:top;text-align:left}
thead th{background:#e6efe8}
.hora{width:6.2rem;color:#344a40;font-size:.83rem}
tbody tr{height:2.75rem}
.bloco{background:#e1f1e8;border-left:4px solid #33815d}
.alerta{background:#fff0d8;border-left-color:#bd741d}
.sem{background:#eef0f6;border-left-color:#5a6690}
.bloco strong{display:block;font-size:.85rem;overflow-wrap:anywhere}
.bloco span{display:block;font-size:.77rem;overflow-wrap:anywhere;margin-top:.18rem}
.nota{color:#614300}
@media print{
  @page{size:landscape;margin:10mm}
  body,main{background:white;padding:0}
  header{padding:.35rem 0;color:#14291e;background:white}
  header p{color:#384b43}
  .filters{display:none}
  table{min-width:0}
  .scroll{overflow:visible}
  th,td{padding:.25rem}
  *{print-color-adjust:exact}
}
</style>
</head>
<body>
<header><h1>Grade semanal</h1><p>IFRN · Campus Ipanguaçu</p></header>
<main>
<div class="filters">
  <label>Módulo <select id="modulo"></select></label>
  <label>Visualizar por <select id="recurso"><option value="turma">Turma</option><option value="docente">Docente</option></select></label>
  <label><span id="rotulo">Turma</span> <select id="nome"></select></label>
  <button type="button" id="imprimir">Imprimir / salvar PDF</button>
</div>
<p id="resumo" aria-live="polite"></p>
<div id="semana"></div>
</main>
<script type="application/json" id="dados">__DADOS__</script>
<script>
const {dias, grade, blocos} = JSON.parse(document.getElementById("dados").textContent);
const modulo = document.getElementById("modulo");
const recurso = document.getElementById("recurso");
const nome = document.getElementById("nome");
const semana = document.getElementById("semana");
const resumo = document.getElementById("resumo");
const ordenar = valores => [...new Set(valores)].sort((a, b) => a.localeCompare(b, "pt-BR"));
const maiuscula = valor => valor.charAt(0).toUpperCase() + valor.slice(1);

function elemento(tag, texto) {
  const node = document.createElement(tag);
  if (texto !== undefined) node.textContent = texto;
  return node;
}

function preencher(select, valores) {
  const anterior = select.value;
  select.replaceChildren(...ordenar(valores).map(valor => new Option(valor, valor)));
  if (valores.includes(anterior)) select.value = anterior;
}

function mostrar() {
  const chave = recurso.value;
  const visiveis = blocos.filter(bloco => bloco.modulo === modulo.value && bloco[chave] === nome.value);
  const soma = campo => visiveis.reduce((total, bloco) => total + bloco[campo], 0);
  const ch = soma("preferenciais") + soma("nao_preferenciais") + soma("sem_informacao");
  resumo.textContent = nome.value + " · " + modulo.value + " · " + visiveis.length +
    " encontros · " + ch + " h/a · " + soma("preferenciais") + " preferenciais · " +
    soma("nao_preferenciais") + " não preferenciais · " + soma("sem_informacao") + " sem informação";
  semana.replaceChildren();

  for (const [turno, horarios] of Object.entries(grade)) {
    const encontros = visiveis.filter(bloco => bloco.turno === turno);
    if (!encontros.length) continue;
    const inicios = new Map(encontros.map(bloco => [bloco.dia + "/" + bloco.primeiro_horario, bloco]));
    const cobertos = new Set();
    const secao = elemento("section");
    secao.append(elemento("h2", maiuscula(turno)));
    const quadro = elemento("div");
    quadro.className = "scroll";
    const tabela = elemento("table");
    tabela.setAttribute("aria-label", "Horários do turno da " + turno);
    const cabecalho = tabela.createTHead().insertRow();
    const hora = elemento("th", "Horário");
    hora.className = "hora";
    cabecalho.append(hora, ...dias.map(dia => elemento("th", maiuscula(dia))));
    const corpo = tabela.createTBody();

    horarios.forEach(([inicio, fim], indice) => {
      const posicao = indice + 1;
      const linha = corpo.insertRow();
      const faixa = elemento("th", inicio + "–" + fim);
      faixa.scope = "row";
      faixa.className = "hora";
      linha.append(faixa);
      for (const dia of dias) {
        const id = dia + "/" + posicao;
        if (cobertos.has(id)) continue;
        const celula = linha.insertCell();
        const bloco = inicios.get(id);
        if (!bloco) continue;
        celula.rowSpan = bloco.ultimo_horario - posicao + 1;
        for (let i = posicao + 1; i <= bloco.ultimo_horario; i++) cobertos.add(dia + "/" + i);
        celula.className = "bloco" + (bloco.nao_preferenciais ? " alerta" : bloco.sem_informacao ? " sem" : "");
        celula.append(
          elemento("strong", bloco.disciplina),
          elemento("span", bloco[chave === "turma" ? "docente" : "turma"]),
          elemento("span", bloco.inicio + "–" + bloco.fim)
        );
        const notas = [];
        if (bloco.nao_preferenciais) notas.push(bloco.nao_preferenciais + " h/a não preferencial(is)");
        if (bloco.sem_informacao) notas.push(bloco.sem_informacao + " h/a sem informação");
        if (bloco.minutos_de_intervalo) notas.push("intervalo de " + bloco.minutos_de_intervalo + " min");
        if (notas.length) {
          const nota = elemento("span", notas.join(" · "));
          nota.className = "nota";
          celula.append(nota);
        }
      }
    });
    quadro.append(tabela);
    secao.append(quadro);
    semana.append(secao);
  }
}

function atualizarNomes() {
  document.getElementById("rotulo").textContent = maiuscula(recurso.value);
  preencher(nome, blocos.filter(bloco => bloco.modulo === modulo.value).map(bloco => bloco[recurso.value]));
  mostrar();
}
preencher(modulo, blocos.map(bloco => bloco.modulo));
modulo.addEventListener("change", atualizarNomes);
recurso.addEventListener("change", atualizarNomes);
nome.addEventListener("change", mostrar);
document.getElementById("imprimir").addEventListener("click", () => window.print());
atualizarNomes();
</script>
</body>
</html>
"""


def ler_grade(caminho):
    blocos = []
    chaves = set()
    ocupados = set()
    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter=";")
        faltantes = CAMPOS - set(leitor.fieldnames or [])
        if faltantes:
            raise ValueError(f"Colunas ausentes: {', '.join(sorted(faltantes))}.")
        for linha in leitor:
            bloco = {campo: linha[campo] for campo in CAMPOS}
            try:
                for campo in NUMEROS:
                    bloco[campo] = int(bloco[campo])
                chave = tuple(bloco[campo] for campo in CHAVE)
                if chave in chaves:
                    raise ValueError("há mais de um encaixe para o mesmo bloco. Use o CSV da proposta de grade.")
                chaves.add(chave)
                turno, dia = bloco["turno"], bloco["dia"]
                primeiro, ultimo = bloco["primeiro_horario"], bloco["ultimo_horario"]
                if dia not in DIAS or not 1 <= primeiro <= ultimo <= len(GRADE.get(turno, ())):
                    raise ValueError("horário fora da grade do campus.")
                for campo in ("turma", "docente"):
                    for aula in range(primeiro, ultimo + 1):
                        ocupacao = (bloco["modulo"], campo, bloco[campo], dia, turno, aula)
                        if ocupacao in ocupados:
                            raise ValueError(f"há sobreposição no horário de {campo}: {bloco[campo]}.")
                        ocupados.add(ocupacao)
            except (ValueError, TypeError) as erro:
                raise ValueError(f"Linha {leitor.line_num}: {erro}") from erro
            blocos.append(bloco)
    if not blocos:
        raise ValueError("O CSV da proposta está vazio.")
    return blocos


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="CSV da proposta gerado por escalonar.py.")
    parser.add_argument("--saida", type=Path, default=Path("grade_semanal.html"))
    args = parser.parse_args()
    try:
        blocos = ler_grade(args.csv)
        dados = json.dumps({"dias": DIAS, "grade": GRADE, "blocos": blocos}, ensure_ascii=False)
        # Protege o elemento script mesmo se houver caracteres HTML no CSV.
        dados = dados.replace("<", "\\u003c")
        with args.saida.open("x", encoding="utf-8") as arquivo:
            arquivo.write(PAGINA.replace("__DADOS__", dados, 1))
    except FileExistsError:
        parser.error(f"{args.saida} já existe. Escolha outro nome com --saida.")
    except (OSError, ValueError, csv.Error) as erro:
        parser.error(str(erro))
    print(f"Grade de {len(blocos)} encontros gerada em {args.saida}.")


if __name__ == "__main__":
    main()
