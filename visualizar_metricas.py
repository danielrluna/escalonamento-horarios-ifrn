"""Gera um dashboard HTML local a partir das métricas de uma proposta."""
import argparse
import json
from html import escape
from pathlib import Path

from avaliar_grade import SAIDAS

CSS_PORTAL = Path(__file__).resolve().parent / "docs/assets/site.css"
PAGINA = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Avaliação da grade · Horários IFRN</title>
<style>
__CSS__
.filters { display:flex; flex-wrap:wrap; gap:.75rem 1rem; align-items:end; }
label { display:grid; gap:.25rem; font-weight:700; }
select { font:inherit; padding:.45rem; max-width:min(25rem, 85vw); color:inherit;
         background:white; border:1px solid #899e90; border-radius:.4rem; }
.charts { grid-template-columns:repeat(auto-fit,minmax(min(100%,27rem),1fr)); }
.bars { list-style:none; padding:0; margin:0; max-height:22rem; overflow:auto; }
.bars li { display:grid; grid-template-columns:minmax(0,1fr) minmax(3rem,30%) auto;
           align-items:center; gap:.55rem; overflow-wrap:anywhere; font-size:.9rem; }
meter { width:100%; accent-color:var(--green); }
meter::-webkit-meter-optimum-value { background:var(--green); }
[data-cor="nao"]::-webkit-meter-optimum-value { background:#a05719; }
[data-cor="sem"]::-webkit-meter-optimum-value { background:#58647b; }
.scroll { overflow:auto; max-height:38rem; }
table { width:100%; border-collapse:collapse; font-size:.9rem; }
th, td { padding:.55rem .65rem; border-bottom:1px solid var(--line); text-align:left; }
thead { position:sticky; top:0; background:#e6efe8; }
th button { border:0; background:transparent; text-align:left; font:inherit;
            color:var(--deep); font-weight:700; cursor:pointer; }
td:last-child { min-width:13rem; white-space:pre-line; }
</style>
</head>
<body>
<a class="skip" href="#conteudo">Ir para o conteúdo</a>
<header class="site-header"><div class="wrap header-inner">
  <span class="brand"><span class="brand-mark">IFRN</span> Horários docentes</span>
  <span>Campus Ipanguaçu</span>
</div></header>
<main id="conteudo">
  <header class="page-intro"><div class="wrap">
    <h1>Avaliação da grade semanal</h1>
    <p class="lede">Proposta experimental · relatório local com identificação docente</p>
  </div></header>
  <div class="wrap section stack">
    <div class="filters"><label>Módulo <select id="modulo"></select></label></div>
    <section aria-labelledby="indicadores">
      <h2 id="indicadores">Indicadores do módulo</h2>
      <dl id="cards" class="grid metrics"></dl>
    </section>
    <section class="card" aria-labelledby="composicao">
      <h2 id="composicao">Composição das aulas do módulo</h2>
      <ul id="aulas" class="bars"></ul>
    </section>
    <section class="stack" aria-labelledby="docentes">
      <h2 id="docentes">Métricas por docente</h2>
      <div class="filters">
        <label>Docente <select id="docente"></select></label>
        <label>Ordem dos rankings e da carga
          <select id="ordem"><option value="-1">Decrescente</option><option value="1">Crescente</option></select>
        </label>
      </div>
      <p id="contagem" aria-live="polite"></p>
      <div class="grid charts">
        <section class="card"><h3>Ranking de atendimento (%)</h3><ul id="ranking" class="bars"></ul></section>
        <section class="card"><h3>Ranking de aulas não preferenciais</h3><ul id="penalizacoes" class="bars"></ul></section>
        <section class="card"><h3>Dias com aulas</h3><ul id="dias" class="bars"></ul></section>
        <section class="card"><h3>Distribuição da satisfação</h3><ul id="distribuicao" class="bars"></ul></section>
        <section class="card"><h3>Carga semanal individual (h/a)</h3><ul id="carga" class="bars"></ul></section>
      </div>
      <section class="card">
        <h3>Tabela de métricas individuais</h3>
        <p>Use os cabeçalhos para alternar a ordem crescente e decrescente.</p>
        <div class="scroll" tabindex="0"><table aria-label="Métricas individuais">
          <thead><tr id="colunas"></tr></thead><tbody id="linhas"></tbody>
        </table></div>
      </section>
    </section>
    <section class="card">
      <h2>Legenda e fórmulas</h2>
      <ul>
        <li>h/a é a soma das aulas consecutivas dos blocos escolhidos. Os percentuais globais das três categorias dividem cada contagem pelo total de h/a. A cobertura divide as h/a com informação pelo total.</li>
        <li>A satisfação individual divide as aulas preferenciais pelas aulas com informação. Um docente sem informação fica sem índice e fora do ranking e das estatísticas de satisfação. “Todas preferenciais” exige cobertura completa e todas as aulas preferenciais.</li>
        <li>A média de satisfação dá o mesmo peso a cada docente com índice definido. O desvio padrão populacional é expresso em pontos percentuais.</li>
        <li>Dias com aulas contam os dias distintos da grade semanal. A presença efetiva no campus exige registro próprio. Os horários diários vão do início da primeira aula ao fim da última.</li>
        <li>Cada lacuna positiva entre blocos do mesmo dia conta como uma janela, inclusive entre turnos. O tempo ocioso soma essas lacunas em minutos. As pausas internas de um bloco aparecem no indicador de blocos com intervalo.</li>
        <li>Conflitos contam os pares de blocos que compartilham um horário com o mesmo docente ou turma, uma vez por horário e recurso.</li>
      </ul>
    </section>
  </div>
</main>
<script type="application/json" id="dados">__DADOS__</script>
<script>
const el = id => document.getElementById(id);
const {globais, docentes} = JSON.parse(el("dados").textContent);
const numero = new Intl.NumberFormat("pt-BR", {maximumFractionDigits: 2});
const fmt = (valor, unidade = "") => valor == null ? "—" : numero.format(valor) + unidade;
const compararNome = (a, b) => a.localeCompare(b, "pt-BR");

const cards = [
  ["docentes", "Docentes"], ["turmas", "Turmas"], ["ofertas", "Ofertas"],
  ["blocos", "Blocos alocados"], ["horas_aula", "Horas-aula"],
  ["cobertura_pct", "Cobertura da disponibilidade", "%"],
  ["docentes_todas_preferenciais", "Docentes com todas as aulas preferenciais"],
  ["docentes_sem_informacao", "Docentes sem informação"],
  ["satisfacao_media_pct", "Satisfação média", "%"],
  ["satisfacao_mediana_pct", "Satisfação mediana", "%"],
  ["satisfacao_minima_pct", "Satisfação mínima", "%"],
  ["satisfacao_maxima_pct", "Satisfação máxima", "%"],
  ["satisfacao_desvio_padrao_pp", "Desvio padrão", " p.p."],
  ["media_dias_com_aulas", "Média de dias com aulas"],
  ["blocos_com_intervalo", "Blocos que atravessam intervalos"],
  ["conflitos", "Conflitos"], ["conflitos_docentes", "Conflitos de docentes"],
  ["conflitos_turmas", "Conflitos de turmas"]
];
const colunas = [
  ["docente", "Docente"], ["modulo", "Módulo"], ["horas_aula", "Carga (h/a)"],
  ["preferenciais", "Preferenciais"], ["nao_preferenciais", "Não preferenciais"],
  ["sem_informacao", "Sem informação"], ["aulas_com_informacao", "Com informação"],
  ["cobertura_pct", "Cobertura", "%"], ["satisfacao_pct", "Atendimento", "%"],
  ["dias_com_aulas", "Nº de dias"], ["dias", "Dias com aulas"],
  ["janelas", "Janelas"], ["tempo_ocioso_min", "Ócio (min)"],
  ["blocos_com_intervalo", "Blocos com intervalo"], ["horarios_por_dia", "Horários por dia"]
];
let campoOrdenacao = "docente";
let sentidoTabela = 1;
const texto = (tag, valor) => {
  const node = document.createElement(tag);
  node.textContent = valor;
  return node;
};
function barras(id, linhas, maximo) {
  const max = maximo || Math.max(1, ...linhas.map(linha => linha.valor));
  el(id).replaceChildren(...linhas.map(({rotulo, valor, exibir, cor}) => {
    const li = document.createElement("li");
    const barra = document.createElement("meter");
    barra.max = max;
    barra.value = valor;
    barra.dataset.cor = cor || "";
    barra.setAttribute("aria-hidden", "true");
    li.append(texto("span", rotulo), barra, texto("strong", exibir ?? fmt(valor)));
    return li;
  }));
}
function mostrarGlobais() {
  const dados = globais[el("modulo").value];
  el("cards").replaceChildren(...cards.map(([campo, rotulo, unidade]) => {
    const card = document.createElement("div");
    card.className = "card";
    card.append(texto("dt", rotulo), texto("dd", fmt(dados[campo], unidade)));
    return card;
  }));
  barras("aulas", [
    ["preferenciais", "Preferenciais", "pref"],
    ["nao_preferenciais", "Não preferenciais", "nao"],
    ["sem_informacao", "Sem informação", "sem"]
  ].map(([campo, rotulo, cor]) => ({
    rotulo, cor, valor: dados[campo],
    exibir: fmt(dados[campo]) + " h/a · " + fmt(dados[campo + "_pct"], "%")
  })), dados.horas_aula);
}
function valorTabela(docente, campo) {
  if (campo === "dias") return docente.dias.join(", ");
  if (campo === "horarios_por_dia") {
    return Object.entries(docente.horarios_por_dia).map(([dia, faixa]) =>
      dia + " " + faixa.inicio_primeira + "–" + faixa.fim_ultima).join("\n");
  }
  return docente[campo];
}
function comparar(a, b, sentido) {
  if (a == null) return b == null ? 0 : 1;
  if (b == null) return -1;
  return sentido * (typeof a === "number" ? a - b : compararNome(a, b));
}
function mostrarTabela(lista) {
  const ordenados = [...lista].sort((a, b) => comparar(
    valorTabela(a, campoOrdenacao), valorTabela(b, campoOrdenacao), sentidoTabela
  ) || compararNome(a.docente, b.docente));
  el("linhas").replaceChildren(...ordenados.map(docente => {
    const linha = document.createElement("tr");
    linha.append(...colunas.map(([campo, , unidade]) => {
      const valor = valorTabela(docente, campo);
      return texto("td", typeof valor === "string" ? valor : fmt(valor, unidade));
    }));
    return linha;
  }));
  [...el("colunas").children].forEach((th, indice) => {
    const ativo = colunas[indice][0] === campoOrdenacao;
    th.setAttribute("aria-sort", ativo ? (sentidoTabela === 1 ? "ascending" : "descending") : "none");
    th.firstChild.textContent = colunas[indice][1] + (ativo ? (sentidoTabela === 1 ? " ↑" : " ↓") : "");
  });
}
function filtrarModulo() {
  return docentes.filter(d => d.modulo === el("modulo").value);
}
function mostrarDocentes() {
  const lista = filtrarModulo().filter(d => !el("docente").value || d.docente === el("docente").value);
  el("contagem").textContent = fmt(lista.length) + " docente(s) no filtro";
  const conhecidos = lista.filter(d => d.satisfacao_pct != null);
  const sentido = Number(el("ordem").value);
  function ranking(id, base, campo, unidade, maximo) {
    const ordenados = [...base].sort((a, b) => comparar(a[campo], b[campo], sentido)
      || compararNome(a.docente, b.docente));
    barras(id, ordenados.map(d => ({
      rotulo: d.docente, valor: d[campo], exibir: fmt(d[campo], unidade)
    })), maximo);
  }
  ranking("ranking", conhecidos, "satisfacao_pct", "%", 100);
  if (!conhecidos.length) el("ranking").append(texto("li", "Sem índices definidos no filtro."));
  ranking("penalizacoes", lista, "nao_preferenciais");
  ranking("carga", lista, "horas_aula", " h/a");
  barras("dias", [1, 2, 3, 4, 5].map(dias => ({
    rotulo: dias + (dias === 1 ? " dia" : " dias"), valor: lista.filter(d => d.dias_com_aulas === dias).length
  })));
  const limites = [0, 25, 50, 75, 100];
  const distribuicao = limites.map((minimo, i) => ({
    rotulo: minimo === 100 ? "100%" : minimo + "% a < " + limites[i + 1] + "%",
    valor: conhecidos.filter(d => d.satisfacao_pct >= minimo &&
      (minimo === 100 || d.satisfacao_pct < limites[i + 1])).length
  }));
  distribuicao.push({rotulo: "Sem índice", valor: lista.length - conhecidos.length, cor: "sem"});
  barras("distribuicao", distribuicao);
  mostrarTabela(lista);
}
function mudarModulo() {
  const anterior = el("docente").value;
  const nomes = filtrarModulo().map(d => d.docente).sort(compararNome);
  el("docente").replaceChildren(new Option("Todos", ""), ...nomes.map(nome => new Option(nome)));
  if (nomes.includes(anterior)) el("docente").value = anterior;
  mostrarGlobais();
  mostrarDocentes();
}
for (const [campo, rotulo] of colunas) {
  const th = document.createElement("th");
  th.scope = "col";
  const botao = texto("button", rotulo);
  botao.type = "button";
  botao.addEventListener("click", () => {
    sentidoTabela = campo === campoOrdenacao ? -sentidoTabela : 1;
    campoOrdenacao = campo;
    mostrarDocentes();
  });
  th.append(botao);
  el("colunas").append(th);
}
el("modulo").replaceChildren(...Object.keys(globais).sort(compararNome).map(m => new Option(m)));
el("modulo").addEventListener("change", mudarModulo);
el("docente").addEventListener("change", mostrarDocentes);
el("ordem").addEventListener("change", mostrarDocentes);
mudarModulo();
</script>
</body>
</html>
"""



def historico_html(pasta, css):
    def ler(nome):
        return json.loads((pasta / nome).read_text(encoding="utf-8"))

    def fmt(valor):
        if valor is None:
            return "—"
        if isinstance(valor, float):
            return f"{valor:.2f}".replace(".", ",") + "%"
        return escape(str(valor))

    def tabela(colunas, linhas):
        cabecalho = "".join(f"<th scope='col'>{escape(c)}</th>" for c in colunas)
        corpo = "".join("<tr>" + "".join(f"<td>{fmt(v)}</td>" for v in linha) + "</tr>" for linha in linhas)
        return ("<div class='scroll' tabindex='0'><table><thead><tr>" + cabecalho
                + "</tr></thead><tbody>" + corpo + "</tbody></table></div>")

    global_ = ler("metricas_historicas_globais.json")
    resumo = global_["docentes"]
    globais = resumo["metricas"]
    rankings = ler("rankings_historicos.json")
    docentes = ler("metricas_historicas_docentes.json")["docentes"]
    semana = escape(global_["semestre"])
    cards = [
        ("Grades conferidas", resumo["grades_validadas"]), ("Sem aulas", resumo["sem_aulas"]),
        ("Identidades conciliadas", resumo["conciliadas"]), ("Identidades pendentes", resumo["identidades_pendentes"]),
        ("Horas-aula", globais["horas_aula"]), ("Preferenciais", globais["preferenciais"]),
        ("Não preferenciais", globais["nao_preferenciais"]), ("Sem informação", globais["sem_informacao"]),
        ("Atendimento", globais["satisfacao_pct"]), ("Cobertura da disponibilidade", globais["cobertura_pct"]),
        ("Horários críticos", globais["aulas_criticas"]), ("Cobertura do esquema", resumo["cobertura_esquema_pct"]),
    ]
    indicadores = "".join(f"<div class='card'><dt>{escape(k)}</dt><dd>{fmt(v)}</dd></div>" for k, v in cards)
    horas = []
    for d in docentes:
        m = d["metricas"] or {}
        horas.append((d["docente"], "Genérico" if d["generico"] else "Docente",
                      "Conciliada" if d["identidade"] == "conciliada_no_relatorio" else
                      "Excluída" if d["generico"] else "Pendente",
                      m.get("horas_aula"), m.get("preferenciais"), m.get("nao_preferenciais"),
                      m.get("sem_informacao"), m.get("satisfacao_pct"), m.get("cobertura_pct"),
                      ", ".join(m.get("dias", [])), d.get("esquema_semanal"), m.get("aulas_criticas")))
    individual = tabela(("Nome", "Tipo", "Identidade", "Carga", "Preferenciais", "Não preferenciais",
                         "Sem informação", "Atendimento", "Cobertura", "Dias", "Esquema", "Críticos"), horas)
    critica = tabela(("Docente", "Aulas críticas"), (
        (r["docente"], r["quantidade"]) for r in rankings["ocupacao_critica"]
    ))
    preferencias = tabela(("Docente", "Aulas não preferenciais", "Cobertura"), (
        (r["docente"], r["quantidade"], r["cobertura_pct"]) for r in rankings["violacoes_preferencia"]
    ))
    horarios = resumo["criticos"] or {}
    detalhamento = tabela(("Categoria", "h/a"), [
        ("Chegada antecipada", horarios.get("chegada_antecipada")), ("Saída tardia", horarios.get("saida_tardia")),
        ("Saída noturna", horarios.get("saida_noturna")), ("Preferenciais", horarios.get("preferenciais")),
        ("Não preferenciais", horarios.get("nao_preferenciais")), ("Sem informação", horarios.get("sem_informacao")),
    ])
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Histórico docente · {semana} · IFRN</title>
<style>{css}
.scroll {{overflow:auto;max-height:32rem}}
table {{border-collapse:collapse;width:100%}}
th,td {{padding:.45rem .65rem;text-align:left;border-bottom:1px solid var(--line)}}
thead {{position:sticky;top:0;background:#e6efe8}}
</style></head><body>
<header class="site-header"><div class="wrap header-inner">
<span class="brand"><span class="brand-mark">IFRN</span> Campus Ipanguaçu</span></div></header>
<main class="wrap section stack">
<h1>Histórico docente · {semana}</h1>
<p class="notice">Relatório local. Os indicadores agregados e rankings excluem registros genéricos.</p>
<dl class="grid metrics">{indicadores}</dl>
<section class="card"><h2>Horários críticos</h2>
<p>A cobertura do esquema divide as h/a com esquema definido pela carga docente total.
Os horários críticos são apurados apenas dentro dos esquemas definidos.</p>{detalhamento}</section>
<div class="grid">
<section class="card"><h2>Ranking de horários críticos</h2>{critica}</section>
<section class="card"><h2>Ranking de aulas não preferenciais</h2>{preferencias}</section>
</div>
<section class="card"><h2>Métricas individuais</h2>
<p>O atendimento usa as aulas classificadas como denominador. A cobertura usa a carga alocada total.</p>
{individual}</section>
</main></body></html>"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metricas", type=Path, nargs="?", default=Path("dados/avaliacao"),
                        help="Diretório produzido por avaliar_grade.py.")
    parser.add_argument("--historico", action="store_true",
                        help="Lê os relatórios de validar_historico.py.")
    args = parser.parse_args()
    saida = args.metricas / "dashboard_metricas.html"
    try:
        css = CSS_PORTAL.read_text(encoding="utf-8")
        if args.historico:
            saida = args.metricas / "dashboard_historico.html"
            html = historico_html(args.metricas, css)
            with saida.open("x", encoding="utf-8") as arquivo:
                arquivo.write(html)
            print(f"Dashboard gerado em {saida}.")
            return
        global_json, _, docente_json = (args.metricas / nome for nome in SAIDAS)
        globais = json.loads(global_json.read_text(encoding="utf-8"))["por_modulo"]
        docentes = json.loads(docente_json.read_text(encoding="utf-8"))
        dados = json.dumps({"globais": globais, "docentes": docentes}, ensure_ascii=False)
        dados = dados.replace("<", "\\u003c")
        with saida.open("x", encoding="utf-8") as arquivo:
            arquivo.write(PAGINA.replace("__CSS__", css, 1).replace("__DADOS__", dados, 1))
    except (OSError, ValueError, KeyError) as erro:
        parser.error(str(erro))
    print(f"Dashboard gerado em {saida}.")


if __name__ == "__main__":
    main()
