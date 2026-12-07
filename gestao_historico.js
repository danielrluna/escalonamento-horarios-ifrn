"use strict";
const $ = id => document.getElementById(id);
const somenteLeitura = document.body.dataset.somenteLeitura === "sim";
const token = document.querySelector('meta[name="token-local"]').content;
const fmt = v => v == null ? "—" : typeof v === "number" ? new Intl.NumberFormat("pt-BR", {maximumFractionDigits:2}).format(v) : v;
const normal = v => String(v ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase("pt-BR");
const valor = (form, campo) => String(form.elements.namedItem(campo).value).trim();
let dados, aba = "dashboard", ordem = "nome", sentido = 1, chavePrevia, pedidoPrevia, ocupada = false;
const marcados = new Set(), atribuicoesMarcadas = new Set();
let selecaoExata = [], cadastroDestino = false, selecionarNovoDestino = null;

function no(tag, texto) {
  const n = document.createElement(tag);
  if (texto != null) n.textContent = fmt(texto);
  return n;
}
function botao(texto, fn) {
  const b = no("button", texto);
  b.type = "button";
  b.addEventListener("click", fn);
  return b;
}
function tabelaConsulta(colunas, linhas, ocultas) {
  if (!somenteLeitura) return tabela(colunas, linhas);
  const visiveis = linha => linha.filter((_, i) => !ocultas.includes(i));
  return tabela(visiveis(colunas), linhas.map(visiveis));
}
function tabela(colunas, linhas) {
  const wrap = no("div");
  wrap.className = "scroll";
  const table = no("table");
  const ths = table.createTHead().insertRow();
  for (const coluna of colunas) {
    const th = no("th");
    th.scope = "col";
    th.append(coluna instanceof Node ? coluna : no("span", coluna));
    ths.append(th);
  }
  const corpo = table.createTBody();
  for (const linha of linhas) {
    const tr = corpo.insertRow();
    for (const dado of linha) {
      const td = tr.insertCell();
      td.append(dado instanceof Node ? dado : no("span", dado ?? "—"));
    }
  }
  wrap.append(table);
  return wrap;
}
async function api(path, body) {
  const resposta = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: {"Content-Type":"application/json", "X-Gestao-Local":token}, body:JSON.stringify(body)
  });
  const json = await resposta.json();
  if (!resposta.ok) throw Object.assign(new Error(json.erro || "Falha na operação."), json, {status:resposta.status});
  return json;
}
const menu = $("secoes");
const atalhosValidacao = $("atalhos-validacao");
const categoriasMenu = [...menu.querySelectorAll("details")];
const botoesMenu = [...menu.querySelectorAll("[data-aba]"), ...atalhosValidacao.querySelectorAll("[data-aba]")];
for (const grupo of categoriasMenu) {
  const salvo = sessionStorage.getItem("gestao-menu-" + grupo.id);
  if (salvo !== null) grupo.open = salvo === "aberto";
  grupo.addEventListener("toggle", () => {
    if (grupo.hasAttribute("data-atual") && !grupo.open) grupo.open = true;
    sessionStorage.setItem("gestao-menu-" + grupo.id, grupo.open ? "aberto" : "fechado");
  });
}

function selecionar(secao, forcar = false) {
  if (somenteLeitura && !botoesMenu.some(b => b.dataset.aba === secao && !b.closest("[data-admin]"))) return;
  if (secao === "importacoes" && document.body.dataset.importacoes === "nao") return;
  aba = secao;
  const historico = ["turma","docente"].includes(aba);
  for (const pagina of $("conteudo-gestao").querySelectorAll(":scope > section")) {
    pagina.hidden = pagina.id === "historico-web" ? !historico : pagina.id !== aba;
  }
  const botaoAtual = botoesMenu.find(b => b.dataset.aba === aba);
  const categoria = botaoAtual?.closest("details")?.id || botaoAtual?.closest("[data-categoria-menu]")?.dataset.categoriaMenu;
  for (const grupo of categoriasMenu) {
    grupo.toggleAttribute("data-atual", grupo.id === categoria);
    if (grupo.id === categoria) grupo.open = true;
  }
  for (const b of botoesMenu) {
    if (b.dataset.aba === aba) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  }
  atalhosValidacao.hidden = ![...atalhosValidacao.querySelectorAll("[data-aba]")].some(b => b.dataset.aba === aba);
  if (historico && dados) {
    const url = "/historico?modo=" + aba + (somenteLeitura ? "" : "&revisao=" + dados.revisao);
    if (forcar || $("visualizador").getAttribute("src") !== url) $("visualizador").src = url;
  }
}

const situacoesCadastrais = {
  ativo:"Ativo", afastado:"Afastado", "saiu do campus":"Saiu do campus",
  aposentado:"Aposentado", desconhecido:"Desconhecido"
};
const vinculosCadastrais = {vinculado:"Vinculado", desligado:"Desligado", desconhecido:"Desconhecido"};
const pessoaNoCadastro = d => !["generico","desconhecida"].includes(d.classificacao_efetiva);
function situacaoCadastral(d) {
  const situacao = normal(d.situacao).trim();
  return Object.hasOwn(situacoesCadastrais,situacao) ? situacao : "desconhecido";
}
function vinculoCadastral(d) {
  if (!pessoaNoCadastro(d)) return "desconhecido";
  const situacao = situacaoCadastral(d);
  if (["ativo","afastado"].includes(situacao)) return "vinculado";
  if (["saiu do campus","aposentado"].includes(situacao)) return "desligado";
  return "desconhecido";
}
const participaCadastro = d => d.classificacao_efetiva === "real" && d.participa_alvo;

const filtrosDocente = {
  "filtro-classificacao": d => d.classificacao_efetiva,
  "filtro-funcional": situacaoCadastral,
  "filtro-vinculo": vinculoCadastral,
  "filtro-cidade": d => d.cidade_id || "sem-cidade",
  "filtro-participacao": d => participaCadastro(d) ? "sim" : "nao"
};
function filtrarDocentes(busca, filtros, prefixo = "") {
  const termo = normal(busca.trim());
  const ativos = Object.entries(filtros).map(([id,obter])=>[$(prefixo+id).value,obter]).filter(([v])=>v);
  return dados.docentes.filter(d=>normal(d.nome).includes(termo) && ativos.every(([v,obter])=>obter(d) === v));
}
function filt() {
  return filtrarDocentes($("pesquisa").value,{...filtrosDocente,situacao:d=>d.situacao_validacao})
    .filter(d=>!$("pendencias").checked || d.situacao_validacao !== "confirmado")
    .sort((a,b) => {
      const obter = d => ordem === "primeiro" ? d.aparece[0] : ordem === "ultimo" ? d.aparece.at(-1)
        : ordem === "situacao" ? situacoesCadastrais[situacaoCadastral(d)] : d[ordem];
      const av = obter(a), bv = obter(b);
      return sentido * (typeof av === "number" ? av - bv : String(av ?? "").localeCompare(String(bv ?? ""), "pt-BR"));
    });
}
function selecaoCadastro(filtrados = filt()) {
  return filtrados.filter(d => marcados.has(d.id)).map(d => d.id);
}
function mostrarResumoCadastro() {
  const registros = dados.docentes;
  const docentes = registros.filter(pessoaNoCadastro);
  const indicadores = [
    ["Registros cadastrados",registros.filter(d=>d.cadastrado).length],
    ["Docentes reais",docentes.filter(d=>d.classificacao_efetiva === "real").length],
    ["Em atividade no campus",docentes.filter(d=>situacaoCadastral(d) === "ativo").length],
    ["Afastados",docentes.filter(d=>situacaoCadastral(d) === "afastado").length],
    ["Históricos desligados",docentes.filter(d=>
      (d.classificacao_efetiva === "historico" || d.aparece.length) && vinculoCadastral(d) === "desligado").length],
    ["Registros genéricos",registros.filter(d=>d.classificacao_efetiva === "generico").length],
    ["Com cidade informada",docentes.filter(d=>d.cidade_id).length],
    ["Sem cidade informada",docentes.filter(d=>!d.cidade_id).length],
    ["Com situação funcional desconhecida",docentes.filter(d=>situacaoCadastral(d) === "desconhecido").length],
    ["Com vínculo desconhecido",docentes.filter(d=>vinculoCadastral(d) === "desconhecido").length]
  ];
  $("contadores-cadastro").replaceChildren(...indicadores.filter((_,i)=>!somenteLeitura || [0,1,5].includes(i)).map(([nome,n])=>{
    const grupo = no("div");
    grupo.append(no("dt",nome),no("dd",n));
    return grupo;
  }));
  $("rotulo-filtro-participacao").textContent = dados.alvo ? "Participação em " + dados.alvo : "Participação no semestre-alvo";
  $("filtro-participacao").disabled = !dados.alvo;
  if (!dados.alvo) $("filtro-participacao").value = "";
}
function mostrarDocentes() {
  if (!dados) return;
  const filtrados = filt();
  const todos = no("input");
  todos.type = "checkbox";
  todos.setAttribute("aria-label","Selecionar todos os registros filtrados");
  const n = selecaoCadastro(filtrados).length;
  todos.checked = n > 0 && n === filtrados.length;
  todos.indeterminate = n > 0 && n < filtrados.length;
  todos.addEventListener("change", () => {
    for (const d of filtrados) todos.checked ? marcados.add(d.id) : marcados.delete(d.id);
    mostrarDocentes();
  });
  const ocultos = marcados.size - n;
  $("selecao-status").textContent = somenteLeitura ? fmt(filtrados.length)+" no filtro." : fmt(filtrados.length) + " no filtro · " + fmt(n) + " selecionado(s) no filtro"
    + (ocultos ? " · " + fmt(ocultos) + " fora do filtro, excluído(s) do lote." : ".");
  for (const id of ["lote","associar-cidade"]) $(id).querySelector("button[type=submit]").disabled = !n;
  for (const b of $("filtros-rapidos").querySelectorAll("[data-filtro]")) {
    const campo = $(b.dataset.filtro);
    b.disabled = campo.disabled;
    b.setAttribute("aria-pressed",String(campo.value === b.dataset.valor));
  }
  const cols = [["nome","Nome"],["classificacao_efetiva","Classificação"],["id","ID interno"],["primeiro","Primeiro registro"],["ultimo","Último registro"],
    ["ingresso","Ingresso"],["situacao","Situação funcional"],
    ["situacao_validacao","Validação temporal"],["inconsistencias_pendentes","Inconsistências pendentes"],
    ["inconsistencias_resolvidas","Inconsistências resolvidas"],["semestres_observados","Semestres observados"],
    ["semestres_validados","Semestres com aulas e atuação confirmada"],["semestres_confirmados","Atuação confirmada"]];
  const cabecalho = cols.map(([k,nome]) => botao(nome + (ordem === k ? (sentido === 1 ? " ↑" : " ↓") : ""), () => {
    sentido = ordem === k ? -sentido : 1;
    ordem = k;
    mostrarDocentes();
  }));
  const linhas = filtrados.map(d => {
    const check = no("input");
    check.type = "checkbox";
    check.checked = marcados.has(d.id);
    check.setAttribute("aria-label","Selecionar " + d.nome);
    check.addEventListener("change", () => {
      if (check.checked) marcados.add(d.id); else marcados.delete(d.id);
      mostrarDocentes();
    });
    const cidade = cidadesPorId.get(d.cidade_id);
    const acoes = no("div");
    acoes.className = "botoes";
    acoes.append(botao("Editar", () => abrirCadastroManual(false,d)));
    const avancado = no("details");
    avancado.append(no("summary","Avançado"),botao("Consultar e editar aliases",()=>abrirAliases(d)));
    if (d.evidencia) avancado.append(no("p","Evidência cadastral registrada"),no("p",d.evidencia));
    acoes.append(avancado);
    return [check,d.nome,classesDoc[d.classificacao_efetiva],d.id,d.aparece[0],d.aparece.at(-1),d.ingresso,
      situacoesCadastrais[situacaoCadastral(d)],d.situacao_validacao,
      d.inconsistencias_pendentes,d.inconsistencias_resolvidas,d.semestres_observados,d.semestres_validados,d.semestres_confirmados,
      vinculosCadastrais[vinculoCadastral(d)],
      dados.alvo ? participaCadastro(d) ? "Sim" : "Não" : null,
      dados.alvo ? d.elegivel_alvo ? "Sim" : "Não" : null,
      rotuloCidade(cidade),distanciaCidade(cidade),acoes];
  });
  $("docentes").replaceChildren(tabelaConsulta([todos,...cabecalho,"Vínculo com o campus","Participa do alvo","Elegível no alvo","Residência fixa","Distância (km)","Cadastro"],linhas,[0,3,6,7,14,17,18,19]));
}
const rotulosTemporais = {
  antes_ingresso:"Anterior ao ingresso", depois_saida:"Posterior à saída", validada:"Atuação validada",
  sem_cadastro:"Sem cadastro", periodo_nao_verificado:"Período sem confirmação",
  autoria_desconhecida:"Autoria desconhecida", identidade_ambigua:"Identidade ambígua",
  fora_atuacao:"Fora do período de atuação", afastamento:"Afastamento", periodo_conflitante:"Período conflitante",
  correcoes_conflitantes:"Correções conflitantes", generico_excluido:"Registro genérico"
};
const diasEmOrdem = ["segunda","terça","quarta","quinta","sexta","sábado","domingo"];
const colunasOc = [
  ["docente_original","Docente no SADHI"],["semestre","Semestre"],["turma","Turma"],
  ["disciplina","Disciplina"],["faixa","Faixa"],["estado_original","Situação original"],
  ["docente_corrigido","Autoria corrigida"],["estado_corrigido","Situação corrigida"]
];
const revisaoOc = {
  categoria:"pendente", pagina:0, coluna:"docente_original", ordem:1,
  filtros:new Map(colunasOc.map(([campo]) => [campo,new Set()])),
  dias:new Set(), desde:"", ate:"", fonte:null
};
const compararTexto = (a,b) => a.localeCompare(b,"pt-BR",{numeric:true,sensitivity:"base"});
const faixaOc = r => r.dia + " " + r.inicio + "–" + r.fim;
const valorOc = (r,campo) => campo === "faixa" ? faixaOc(r) : r[campo] || "";
function labelOc(campo, valor) {
  if (campo.startsWith("estado_")) return rotulosTemporais[valor] || valor || "Sem informação";
  if (campo === "docente_corrigido") return valor || "Autoria desconhecida";
  return valor || "Não informado";
}
function filtrarOcorrencias() {
  const termos = normal($("buscar-ocorrencias").value.trim()).split(/\s+/).filter(Boolean);
  const registros = revisaoOc.categoria === "sem_autoria" ? dados.sem_autoria : dados.inconsistencias;
  return registros.filter(r => {
    if (revisaoOc.categoria !== "todas" && r.revisao_temporal !== revisaoOc.categoria) return false;
    if (revisaoOc.dias.size && !revisaoOc.dias.has(r.dia)) return false;
    if (revisaoOc.desde && r.fim <= revisaoOc.desde || revisaoOc.ate && r.inicio >= revisaoOc.ate) return false;
    if (!colunasOc.every(([k]) => !revisaoOc.filtros.get(k).size ||
        revisaoOc.filtros.get(k).has(valorOc(r,k)))) return false;
    const busca = normal(colunasOc.map(([k]) => labelOc(k,valorOc(r,k))).join(" "));
    return termos.every(t => busca.includes(t));
  }).sort((a,b) => {
    const k = revisaoOc.coluna;
    const diferenca = k === "faixa" ? diasEmOrdem.indexOf(a.dia) - diasEmOrdem.indexOf(b.dia) ||
      compararTexto(a.inicio,b.inicio) || compararTexto(a.fim,b.fim) :
      compararTexto(labelOc(k,valorOc(a,k)),labelOc(k,valorOc(b,k)));
    return revisaoOc.ordem * diferenca;
  });
}
function abrirOcorrencias(categoria, nome = "") {
  $("limpar-filtros-ocorrencias").click();
  revisaoOc.categoria = categoria;
  $("buscar-ocorrencias").value = nome;
  atualizarFiltrosOc();
  selecionar("inconsistencias");
}
function janelaOcorrencias() {
  const linhas = filtrarOcorrencias();
  const tamanho = Number($("tamanho-ocorrencias").value);
  const paginas = Math.max(1,Math.ceil(linhas.length / tamanho));
  revisaoOc.pagina = Math.max(0,Math.min(revisaoOc.pagina,paginas-1));
  const inicio = revisaoOc.pagina * tamanho;
  return {linhas,paginas,exibidas:linhas.slice(inicio,inicio+tamanho)};
}
function atualizarFiltrosOc() {
  revisaoOc.pagina = 0;
  mostrarOcorrencias();
}
function listaFiltro(valores, selecionados, rotulo, nome) {
  const caixa = no("div");
  const busca = no("input");
  busca.type = "search";
  busca.placeholder = "Buscar opções";
  busca.setAttribute("aria-label","Buscar opções de " + nome);
  const itens = no("div");
  itens.className = "itens-filtro";
  caixa.append(busca,itens);
  for (const v of valores) {
    const label = no("label");
    const check = no("input");
    check.type = "checkbox";
    check.checked = selecionados.has(v);
    check.addEventListener("change", () => {
      if (check.checked) selecionados.add(v);
      else selecionados.delete(v);
      atualizarFiltrosOc();
    });
    label.append(check,no("span",rotulo(v)));
    itens.append(label);
  }
  busca.addEventListener("input", () => {
    for (const l of itens.children) l.hidden = !normal(l.textContent).includes(normal(busca.value));
  });
  return caixa;
}
function criarTabelaOcorrencias() {
  const caixa = no("div");
  caixa.className = "scroll";
  caixa.tabIndex = 0;
  const tab = no("table");
  const registros = revisaoOc.categoria === "sem_autoria" ? dados.sem_autoria : dados.inconsistencias;
  tab.setAttribute("aria-label",revisaoOc.categoria === "sem_autoria" ? "Aulas com autoria desconhecida" : "Inconsistências nas atribuições");
  const head = tab.createTHead(), titulos = head.insertRow(), filtros = head.insertRow();
  const th = no("th");
  th.scope = "col";
  const check = no("input");
  check.type = "checkbox";
  check.id = "selecionar-pagina-cabecalho";
  check.setAttribute("aria-label","Selecionar registros da página atual");
  check.addEventListener("change", () => {
    for (const r of janelaOcorrencias().exibidas) {
      if (check.checked) atribuicoesMarcadas.add(r.chave_atribuicao);
      else atribuicoesMarcadas.delete(r.chave_atribuicao);
    }
    mostrarOcorrencias();
  });
  th.append(check);
  titulos.append(th);
  filtros.append(no("td"));
  for (const [campo,nome] of colunasOc) {
    const titulo = no("th");
    titulo.scope = "col";
    titulo.dataset.ordem = campo;
    titulo.append(botao(nome, () => {
      revisaoOc.ordem = revisaoOc.coluna === campo ? -revisaoOc.ordem : 1;
      revisaoOc.coluna = campo;
      atualizarFiltrosOc();
    }));
    titulos.append(titulo);
    const td = filtros.insertCell();
    td.className = "filtro-coluna";
    const painel = no("details");
    const sum = no("summary","Filtrar " + nome);
    sum.dataset.filtro = campo;
    painel.append(sum);
    const valores = [...new Set(registros.map(r => valorOc(r,campo)))].sort(
      (a,b)=>compararTexto(labelOc(campo,a),labelOc(campo,b)));
    const ativos = revisaoOc.filtros.get(campo);
    painel.append(listaFiltro(valores,ativos,v=>labelOc(campo,v),nome));
    if (campo === "faixa") {
      const extra = no("div");
      extra.className = "controles-faixa";
      const dias = diasEmOrdem.filter(d => registros.some(r => r.dia === d));
      extra.append(no("strong","Dia da semana"),listaFiltro(dias,revisaoOc.dias,v=>v,"dia da semana"));
      for (const [k,label] of [["desde","A partir de"],["ate","Até"]]) {
        const l = no("label",label);
        const input = no("input");
        input.type = "time";
        input.value = revisaoOc[k];
        input.addEventListener("input",()=>{
          revisaoOc[k] = input.value;
          atualizarFiltrosOc();
        });
        l.append(input);
        extra.append(l);
      }
      painel.append(extra);
    }
    painel.append(botao("Limpar filtro", () => {
      ativos.clear();
      if (campo === "faixa") {
        revisaoOc.dias.clear();
        revisaoOc.desde = revisaoOc.ate = "";
      }
      painel.querySelectorAll("input").forEach(input => {
        if (input.type === "checkbox") input.checked = false;
        else {
          input.value = "";
          input.dispatchEvent(new Event("input"));
        }
      });
      atualizarFiltrosOc();
    }));
    td.append(painel);
  }
  tab.createTBody().id = "ocorrencias-corpo";
  caixa.append(tab);
  $("ocorrencias").replaceChildren(caixa);
  revisaoOc.fonte = registros;
}
function mostrarOcorrencias() {
  if (!dados) return;
  if (revisaoOc.fonte !== (revisaoOc.categoria === "sem_autoria" ? dados.sem_autoria : dados.inconsistencias)) criarTabelaOcorrencias();
  const {linhas,paginas,exibidas} = janelaOcorrencias();
  const todas = dados.inconsistencias.length;
  const totalCategoria = revisaoOc.categoria === "sem_autoria" ? dados.sem_autoria.length : todas;
  const resolvidas = dados.inconsistencias.filter(r=>r.revisao_temporal==="resolvida").length;
  const textos = {pendente:`Pendentes (${todas-resolvidas})`,resolvida:`Resolvidas (${resolvidas})`,todas:`Todas (${todas})`,sem_autoria:`Aulas sem autoria (${dados.sem_autoria.length})`};
  for (const b of $("categorias-ocorrencias").querySelectorAll("button")) {
    b.textContent = textos[b.dataset.categoria];
    b.setAttribute("aria-current", String(b.dataset.categoria === revisaoOc.categoria));
  }
  for (const th of $("ocorrencias").querySelectorAll("th[data-ordem]")) {
    const ativo = th.dataset.ordem === revisaoOc.coluna;
    const texto = colunasOc.find(([k])=>k===th.dataset.ordem)[1];
    th.setAttribute("aria-sort",ativo ? (revisaoOc.ordem===1 ? "ascending" : "descending") : "none");
    th.firstChild.textContent = texto + (ativo ? (revisaoOc.ordem===1 ? " ↑" : " ↓") : "");
  }
  for (const sum of $("ocorrencias").querySelectorAll("summary[data-filtro]")) {
    const campo = sum.dataset.filtro;
    const nome = colunasOc.find(([k])=>k===campo)[1];
    const n = revisaoOc.filtros.get(campo).size + (campo === "faixa" ?
      revisaoOc.dias.size + Number(Boolean(revisaoOc.desde)) + Number(Boolean(revisaoOc.ate)) : 0);
    sum.textContent = "Filtrar " + nome + (n ? " (" + n + ")" : "");
  }
  const selecionadas = linhas.filter(r=>atribuicoesMarcadas.has(r.chave_atribuicao)).length;
  const naPagina = exibidas.filter(r=>atribuicoesMarcadas.has(r.chave_atribuicao)).length;
  const validas = new Set([...dados.inconsistencias,...dados.sem_autoria].map(r=>r.chave_atribuicao));
  for (const chave of atribuicoesMarcadas) if (!validas.has(chave)) atribuicoesMarcadas.delete(chave);
  const fora = atribuicoesMarcadas.size - selecionadas;
  const check = $("selecionar-pagina-cabecalho");
  check.checked = naPagina > 0 && naPagina === exibidas.length;
  check.indeterminate = naPagina > 0 && naPagina < exibidas.length;
  check.disabled = !exibidas.length;
  $("contagem-ocorrencias").textContent = linhas.length + " de " + totalCategoria + " registros.";
  $("pagina-ocorrencias").textContent = "Página " + (revisaoOc.pagina+1) + " de " + paginas;
  $("ocorrencias-anterior").disabled = !revisaoOc.pagina;
  $("ocorrencias-proxima").disabled = revisaoOc.pagina + 1 >= paginas;
  $("selecionar-pagina-ocorrencias").disabled = !exibidas.length;
  $("selecionar-filtradas").disabled = !linhas.length;
  $("limpar-ocorrencias-selecionadas").disabled = !atribuicoesMarcadas.size;
  $("transferir-selecao").disabled = !selecionadas;
  $("contagem-atribuicoes").textContent = atribuicoesMarcadas.size + " selecionada(s): " + selecionadas +
    " no filtro (" + naPagina + " nesta página e " + (selecionadas-naPagina) + " em outras páginas). " +
    fora + " fora do filtro; não serão transferidas.";
  const corpo = $("ocorrencias-corpo");
  corpo.replaceChildren();
  for (const r of exibidas) {
    const tr = corpo.insertRow();
    const conflito = r.estado_corrigido === "correcoes_conflitantes" || r.estado_corrigido === "identidade_ambigua";
    tr.dataset.revisao = conflito ? "conflito" : r.revisao_temporal;
    const escolha = no("input");
    escolha.type = "checkbox";
    escolha.setAttribute("aria-label","Selecionar atribuição de " + r.docente_original + " em " + r.turma + " " + faixaOc(r));
    escolha.checked = atribuicoesMarcadas.has(r.chave_atribuicao);
    escolha.addEventListener("change", () => {
      if (escolha.checked) atribuicoesMarcadas.add(r.chave_atribuicao);
      else atribuicoesMarcadas.delete(r.chave_atribuicao);
      mostrarOcorrencias();
    });
    tr.insertCell().append(escolha);
    for (const [k] of colunasOc) {
      const td = tr.insertCell();
      td.textContent = labelOc(k,valorOc(r,k));
      if (k === "estado_corrigido") {
        const selo = no("span",conflito ? "Conflitante" : r.revisao_temporal === "resolvida" ? "Resolvida" : "Pendente");
        selo.className = "estado-revisao";
        td.append(selo);
      }
    }
  }
  if (!exibidas.length) {
    const aviso = corpo.insertRow().insertCell();
    aviso.colSpan = 9;
    aviso.textContent = "Nenhum registro corresponde à seleção.";
  }
}
function opcoesTransferencia() {
  const f = $("transferir");
  const escopo = dados.escopos_sadhi[f.elements.origem.value] || {};
  for (const k of ["turmas","disciplinas"]) {
    const antes = new Set([...f.elements[k].selectedOptions].map(o => o.value));
    f.elements[k].replaceChildren(...(escopo[k] || []).map(v => new Option(v,v,false,antes.has(v))));
    f.elements[k].disabled = Boolean(selecaoExata.length);
  }
  for (const k of ["origem","semestre_inicio","semestre_fim","alcance"]) f.elements[k].disabled = Boolean(selecaoExata.length);
  $("transferencia-selecao").textContent = selecaoExata.length ?
    selecaoExata.length + " atribuição(ões) exata(s) selecionada(s) para revisão." :
    "Sem atribuições avulsas selecionadas.";
  $("limpar-atribuicoes").hidden = !selecaoExata.length;
}
function preencherTransferencia() {
  const f = $("transferir");
  const origem = f.elements.origem.value;
  const destino = f.elements.destino.value;
  f.elements.origem.replaceChildren(new Option(selecaoExata.length && !origem ? "Sem autoria no SADHI" : "Selecione",""),...dados.nomes_sadhi.map(n => new Option(n)));
  f.elements.origem.value = origem;
  f.elements.destino.replaceChildren(new Option("Selecione",""),...dados.docentes.map(d => new Option(d.nome,d.id)));
  f.elements.destino.value = selecionarNovoDestino
    ? dados.docentes.find(d => d.nome === selecionarNovoDestino)?.id ?? "" : destino;
  selecionarNovoDestino = null;
  opcoesTransferencia();
}
function resumoTransferencia(r) {
  const bloco = no("div");
  bloco.append(
    tabela(["Indicador","Impacto"],[
      ["Origem",r.origem],["Destino",r.destino],["Aulas afetadas",r.aulas],
      ["Turmas",r.turmas.join(", ")],["Disciplinas",r.disciplinas.join(", ") || "Sem disciplina informada"],
      ["Possíveis conflitos na grade de destino",r.choques.length],
      ["Semestres com incompatibilidade temporal",r.temporais.length]
    ]),
    tabela(["Semestre","Aulas transferidas","Horários distintos"],Object.entries(r.por_semestre)
      .map(([s,n]) => [s,n,r.horas_distintas[s]]))
  );
  if (r.temporais.length) bloco.append(tabela(["Semestre","Aulas","Situação temporal no destino"],
    r.temporais.map(t => [t.semestre,t.aulas,t.estado])));
  if (r.choques.length) bloco.append(tabela(["Semestre","Faixa","Turma transferida","Outra turma","Outra disciplina"],
    r.choques.map(c => [c.semestre,c.dia+" "+c.inicio+"–"+c.fim,c.turma,c.outra_turma,c.outra_disciplina])));
  return bloco;
}
function mostrarRegras() {
  const form = $("regra");
  const original = form.elements.nome_original.value;
  const destino = form.elements.docente_corrigido.value;
  form.elements.nome_original.replaceChildren(new Option("Selecione",""),
    ...dados.nomes_sadhi.map(nome => new Option(nome)));
  form.elements.docente_corrigido.replaceChildren(new Option("Autoria desconhecida",""),
    ...dados.docentes.map(d => new Option(d.nome,d.id)));
  form.elements.nome_original.value = original;
  form.elements.docente_corrigido.value = destino;
  const nomes = new Map(dados.docentes.map(d => [d.id,d.nome]));
  const conflitos = new Set(dados.conflitos_regras.flat());
  $("lista-regras").replaceChildren(tabela(["Origem","Semestres","Turma","Disciplina","Destino","Alterada em","Situação","Ação"],
    dados.regras.map(r => [r.nome_original || r.id_sadhi_original,r.semestre_inicio + " a " + r.semestre_fim,
      r.atribuicoes?.length ? [...new Set(r.atribuicoes.map(a => a.turma))].join(", ")
        : r.turma || r.turmas?.join(", ") || "Todas",
      r.atribuicoes?.length ? r.atribuicoes.length + " atribuição(ões) exata(s)"
        : r.disciplina || r.disciplinas?.join(", ") || "Todas",
      nomes.get(r.docente_corrigido) || "Autoria desconhecida",r.alterada_em,conflitos.has(r.id) ? "Conflito pendente" : "Ativa",
      botao("Remover",() => previsualizar({tipo:"remover_regra",id:r.id}))])));
}
const classesDoc = {real:"Docente real",historico:"Docente histórico",generico:"Registro genérico",
  provisorio:"Identidade provisória",desconhecida:"Autoria desconhecida"};
let alvo = sessionStorage.getItem("semestre-alvo-ifrn");
const rankingCols = [
  ["nome","Docente","Abra os detalhes para ver cada semestre e os cálculos."],
  ["ativos","Atuação","Semestres de atuação confirmada."],
  ["com_aulas","Com aulas","Semestres com pelo menos uma faixa de aula associada na visão corrigida."],
  ["apurados","Apurados","Semestres cujas aulas têm identidade e atuação confirmadas e horários críticos apuráveis."],
  ["criticos_total","CH crítica","Horas-aula em posições críticas, independentemente da preferência original."],
  ["ch_apurada","CH apurada","Todas as horas-aula dos semestres apurados, incluindo as regulares."],
  ["pct_carga_em_criticos","CH crítica (%)","CH crítica dividida pela CH apurada."],
  ["cobertura_semestres_pct","Cobertura por semestre (%)","Semestres apurados divididos pelos semestres com aulas."],
  ["cobertura_carga_pct","Cobertura por CH (%)","CH apurada dividida pela CH histórica total conhecida."]
];
const rankingAbertos = new Set();
let colunaRanking = "criticos_total", ordemRanking = -1;

function montarRanking() {
  const cabecalho = rankingCols.map(([k,nome,ajuda]) => {
    const controle = botao(nome,()=>{
      ordemRanking = colunaRanking === k ? -ordemRanking : 1;
      colunaRanking = k;
      mostrarRanking();
    });
    controle.title = ajuda;
    return controle;
  });
  $("ranking").replaceChildren(tabela(cabecalho,[]));
  const linha = $("ranking").querySelector("thead").insertRow();
  for (const [k,nome] of rankingCols) {
    const campo = no("input");
    campo.type = "search";
    campo.className = "filtro-ranking";
    campo.dataset.campoRanking = k;
    campo.setAttribute("aria-label","Filtrar ranking por " + nome);
    campo.addEventListener("input",mostrarRanking);
    linha.insertCell().append(campo);
  }
}
function detalheRanking(r) {
  const bloco = no("div");
  bloco.className = "stack";
  const esquemas = Object.fromEntries(dados.opcoes_esquema);
  const categorias = ["chegada_antecipada","saida_tardia","saida_noturna"];
  const status = {apurado:"Apurado",aulas_sem_apuracao:"Com aulas, sem apuração",sem_aulas:"Ausência de aulas comprovada",
    fora_atuacao:"Sem atuação registrada",dados_insuficientes:"Dados insuficientes"};
  bloco.append(no("p",fmt(r.ativos)+" semestres com atuação confirmada · "+fmt(r.sem_aulas)+
    " comprovadamente sem aulas · "+fmt(r.ativos_aulas_nao_verificadas)+" com atuação confirmada e aulas não verificadas."));
  bloco.append(tabela(["Semestre","Atuação confirmada","Esquema","CH conhecida","CH apurada",
    "Chegada antecipada","Saída tardia","Saída noturna","CH crítica","Situação e motivo"],
    r.detalhes_semestres.map(s=>{
      const esquema = s.candidatos.length > 1 || s.status_esquema === "candidato" ?
        s.candidatos.map(k=>esquemas[k]).join(" / ") : esquemas[s.esquema];
      return [s.semestre,s.atuacao?"Sim":"—",esquema,s.carga_conhecida,s.carga_apurada,
        ...categorias.map(k=>s.criticos?.[k]),s.criticos_total,status[s.situacao]+(s.motivo ? " · "+s.motivo : "")];
    })));
  bloco.append(tabela(["Indicador","Numerador","Denominador","Resultado"],[
    ["Média de críticos por semestre apurado",r.criticos_total,r.apurados,r.media_criticos],
    ["CH crítica (%)",r.criticos_total,r.ch_apurada,r.pct_carga_em_criticos == null ? null : fmt(r.pct_carga_em_criticos)+"%"],
    ["Cobertura por semestre (%)",r.apurados,r.com_aulas,r.cobertura_semestres_pct == null ? null : fmt(r.cobertura_semestres_pct)+"%"],
    ["Cobertura por CH (%)",r.ch_apurada,r.ch_historica,r.cobertura_carga_pct == null ? null : fmt(r.cobertura_carga_pct)+"%"],
  ]));
  return bloco;
}
function mostrarRanking() {
  if (!$("ranking").querySelector("table")) montarRanking();
  const filtros = [...$("ranking").querySelectorAll("[data-campo-ranking]")]
    .filter(c=>c.value.trim()).map(c=>[c.dataset.campoRanking,normal(c.value.trim())]);
  const linhas = dados.ranking.filter(r=>filtros.every(([k,v])=>normal(fmt(r[k])).includes(v)));
  linhas.sort((a,b) => ordemRanking * (colunaRanking === "nome" ?
    compararTexto(a.nome,b.nome) : (a[colunaRanking] ?? -1)-(b[colunaRanking] ?? -1)));
  const corpo = $("ranking").querySelector("tbody");
  corpo.replaceChildren();
  const ths = $("ranking").querySelectorAll("th");
  rankingCols.forEach(([k,nome],i) => {
    const ativo = k === colunaRanking;
    ths[i].setAttribute("aria-sort",ativo ? (ordemRanking === 1 ? "ascending" : "descending") : "none");
    ths[i].firstChild.textContent = nome + (ativo ? (ordemRanking === 1 ? " ↑" : " ↓") : "");
  });
  for (const r of linhas) {
    const tr = corpo.insertRow();
    const id = "ranking-detalhe-"+r.id;
    const expandir = botao(r.nome,()=>{
      if (rankingAbertos.has(r.id)) {
        rankingAbertos.delete(r.id);
        $(id).remove();
      } else {
        rankingAbertos.add(r.id);
        mostrarDetalhe();
      }
      expandir.setAttribute("aria-expanded",String(rankingAbertos.has(r.id)));
    });
    expandir.setAttribute("aria-expanded",String(rankingAbertos.has(r.id)));
    expandir.setAttribute("aria-controls",id);
    tr.insertCell().append(expandir);
    for (const [k] of rankingCols.slice(1)) tr.insertCell().textContent = fmt(r[k]);
    function mostrarDetalhe() {
      const detalhe = no("tr");
      detalhe.id = id;
      detalhe.className = "ranking-detalhe";
      const td = detalhe.insertCell();
      td.colSpan = rankingCols.length;
      td.append(detalheRanking(r));
      tr.after(detalhe);
    }
    if (rankingAbertos.has(r.id)) mostrarDetalhe();
  }
  if (!linhas.length) {
    const td = corpo.insertRow().insertCell();
    td.colSpan = rankingCols.length;
    td.textContent = dados.ranking.length ? "Nenhum registro corresponde ao filtro."
      : "Nenhum docente elegível tem histórico apurável neste semestre-alvo.";
  }
}
const estadosMatriz = {atuacao:"Atuação confirmada",fora:"Não atuava no campus",afastamento:"Afastado",
  pendente:"Pendente de confirmação",conflito:"Informação conflitante",antes:"Antes do ingresso",depois:"Após a saída"};
const statusEsquema = {candidato:"Candidato",indefinido:"Indefinido",conflitante:"Conflitante",inferido:"Inferido",confirmado:"Confirmado"};
const statusIdentidade = {confirmada:"Identidade confirmada",candidata:"Alta confiança · aguarda confirmação",
  conflito:"Identidade ambígua",sem_correspondencia:"Sem correspondência",generico:"Registro genérico",
  desconhecida:"Autoria desconhecida"};
const statusPeriodo = {pendente:"Pendentes ou parciais",sem_confirmacao:"Pendentes",parcial:"Parcialmente confirmados",confirmado:"Confirmados"};
const abasValidacao = [...$("etapas-validacao").querySelectorAll("[role=tab]")];
const validacao = Object.fromEntries(["identidade","periodos"].map(etapa=>[etapa,{
  docentes:new Set(), semestres:new Set(), filtrados:[], candidatos:[], celulas:[]
}]));
let etapaValidacao = "identidade";

function opcoes(select, entradas, inicial) {
  const anterior = select.value;
  select.replaceChildren(...Object.entries(entradas).map(([v,rotulo])=>new Option(rotulo,v)));
  select.value = Object.hasOwn(entradas,anterior) ? anterior : inicial;
}
function fonteDaInformacao(form) {
  return {fonte:form.elements.fonte.value || null, observacoes:form.elements.observacoes.value.trim()};
}
function selecaoCheck(rotulo, marcado, aoAlterar = null) {
  const check = no("input");
  check.type = "checkbox";
  check.checked = marcado;
  check.setAttribute("aria-label",rotulo);
  if (aoAlterar) check.addEventListener("change",()=>aoAlterar(check.checked));
  return check;
}
function montarValidacao() {
  const modelo = $("form-validacao-template");
  for (const [etapa, estado] of Object.entries(validacao)) {
    const painel = $("validar-"+etapa);
    if (etapa === "periodos") painel.append(modelo.content.cloneNode(true));
    const form = estado.form = painel.querySelector("form");
    opcoes(form.elements.situacao,etapa === "identidade" ? {"":"Todas",...statusIdentidade,
      candidata:"Nome exato e inequívoco",manual:"Cadastro manual"} : {"":"Todos",...statusPeriodo},"");
    const fonte = no("select"), obs = no("textarea");
    fonte.name = "fonte";
    fonte.required = etapa !== "identidade";
    obs.name = "observacoes";
    obs.rows = 2;
    const labelFonte = no("label","Fonte da informação"), labelObs = no("label","Observações complementares (opcional)");
    labelFonte.append(fonte);
    labelObs.append(obs);
    form.querySelector("[data-fonte]").append(labelFonte,labelObs);
    if (etapa === "periodos") {
      form.querySelector("[data-titulo-situacao]").textContent = "3. Definir a situação dos períodos";
      const situacoes = Object.fromEntries(["atuacao","fora","afastamento","pendente"].map(k=>[k,estadosMatriz[k]]));
      opcoes(form.elements.valor,{"":"Selecione",...situacoes},"");
      form.elements.janela_toda.addEventListener("click",()=>{
        estado.semestres = new Set(Object.keys(dados.controle));
        mostrarValidacao();
      });
      form.elements.limpar_janela.addEventListener("click",()=>{
        estado.semestres.clear();
        mostrarValidacao();
      });
    }
    for (const filtro of ["busca","situacao","participacao","confirmados"]) {
      form.elements[filtro]?.addEventListener("input",mostrarValidacao);
    }
    form.elements.marcar.addEventListener("click",()=>{
      if (etapa === "identidade") {
        estado.individual = null;
        estado.docentes = new Set(estado.candidatos);
      } else for (const id of estado.filtrados) estado.docentes.add(id);
      mostrarValidacao();
    });
    form.elements.limpar.addEventListener("click",()=>{
      estado.docentes.clear();
      mostrarValidacao();
    });
    form.addEventListener("submit",e=>{
      e.preventDefault();
      const fonte = fonteDaInformacao(form);
      if (etapa === "identidade") {
        previsualizar({tipo:"confirmar_identidades",ids:[...estado.docentes],...fonte});
      } else {
        previsualizar({tipo:"validar_periodos",
          celulas:estado.celulas,valor:form.elements.valor.value,...fonte});
      }
    });
  }
}
function abrirValidacao(etapa, nome) {
  if (etapa === "elegibilidade") {
    selecionar("prioridades");
    $("revisar-elegibilidade").open = true;
    $("revisar-elegibilidade").querySelector("summary").focus();
    return;
  }
  etapaValidacao = etapa;
  if (nome !== undefined) {
    if (etapa === "esquemas") {
      const filtros = $("filtros-esquemas");
      filtros.reset();
      filtros.elements.busca.value = nome;
      filtros.elements.situacao.value = "";
    } else {
      const estado = validacao[etapa];
      estado.form.elements.busca.value = nome;
      estado.form.elements.situacao.value = "";
      estado.form.elements.participacao.value = "";
      if (estado.form.elements.confirmados) estado.form.elements.confirmados.value = "";
      estado.docentes.clear();
    }
  }
  selecionar("validacao-historica");
  if (dados) mostrarValidacao();
}
function statusMatriz(d, semestre) {
  if (d.ingresso && semestre < d.ingresso) return "antes";
  if (d.saida && semestre > d.saida) return "depois";
  return d.validacao_por_semestre?.[semestre]?.valor ??
    (d.periodos.some(p=>p.inicio <= semestre && (!p.fim || semestre <= p.fim)) ? "atuacao" : "pendente");
}
function progressoValidacao(etapa, linhas, rotulos) {
  const contagem = new Map();
  for (const status of linhas) contagem.set(status,(contagem.get(status) || 0)+1);
  $("progresso-"+etapa).replaceChildren(...Object.entries(rotulos).map(([k,rotulo])=>{
    const item = no("li");
    item.append(no("strong",contagem.get(k) || 0),document.createTextNode(" "+rotulo));
    return item;
  }));
}
function checkboxDoLote(estado, docente) {
  return selecaoCheck("Selecionar "+docente.nome,estado.docentes.has(docente.id),marcado=>{
    if (marcado) estado.docentes.add(docente.id);
    else estado.docentes.delete(docente.id);
    mostrarValidacao();
  });
}
function cabecalhoSelecao(estado, rotulo) {
  const total = estado.filtrados.length;
  const check = selecaoCheck(rotulo,total > 0 && estado.docentes.size === total,marcado=>{
    estado.docentes = new Set(marcado ? estado.filtrados : []);
    mostrarValidacao();
  });
  check.disabled = !total;
  check.indeterminate = estado.docentes.size > 0 && estado.docentes.size < total;
  return check;
}
function ajustarSelecao(estado, ids) {
  estado.filtrados = ids;
  const visiveis = new Set(ids);
  for (const id of estado.docentes) if (!visiveis.has(id)) estado.docentes.delete(id);
}
function consultarCadastro(d) {
  $("filtros-cadastro").reset();
  $("pesquisa").value = d.nome;
  mostrarDocentes();
  selecionar("cadastro");
}
function mostrarIdentidades(estado, participa) {
  const {form} = estado;
  const linhas = [...dados.docentes.filter(d=>d.identidade_docente.situacao !== "generico"),
    ...(dados.genericos_historicos || [])];
  const totais = linhas.flatMap(d=>[d.identidade_docente.situacao,...(d.identidade_docente.manual ? ["manual"] : [])]);
  progressoValidacao("identidade",totais,{
    confirmada:"identidades confirmadas",candidata:"correspondências de alta confiança",
    conflito:"identidades ambíguas",sem_correspondencia:"identidades sem correspondência",
    manual:"cadastros manuais",generico:"registros genéricos",desconhecida:"rótulos sem identificação"
  });
  const busca = normal(form.elements.busca.value.trim()), filtro = form.elements.situacao.value;
  const filtrados = linhas.filter(d=>{
    const identidade = d.identidade_docente, origem = d.origem_identidade;
    const temNome = [d.nome,...(origem?.nomes || []),...(origem?.ofertas || [])].some(n=>normal(n).includes(busca));
    return temNome && participa(d) &&
      (!filtro || filtro === identidade.situacao || filtro === "manual" && identidade.manual);
  });
  if (somenteLeitura) {
    form.querySelector("[data-tabela]").replaceChildren(filtrados.length ?
      tabela(["Docente","Primeiro semestre","Último semestre","Situação da identidade"],
        filtrados.map(d=>[d.nome,d.aparece[0],d.aparece.at(-1),statusIdentidade[d.identidade_docente.situacao]])) :
      no("p","Nenhum docente corresponde aos filtros."));
    return;
  }
  estado.candidatos = filtrados.filter(d=>d.candidato_identidade).map(d=>d.id);
  if (!estado.docentes.size || !filtrados.some(d=>d.id === estado.individual)) estado.individual = null;
  ajustarSelecao(estado,estado.individual ? [estado.individual] : estado.candidatos);
  form.elements.marcar.disabled = !estado.candidatos.length;
  form.elements.fonte.required = Boolean(estado.individual);
  const atual = estado.individual && filtrados.find(d=>d.id === estado.individual);
  if (atual) form.elements.fonte.setAttribute("aria-label","Fonte da informação para "+atual.nome);
  else form.elements.fonte.removeAttribute("aria-label");
  const acoes = {
    confirmada:d=>d.cadastrado ? botao("Consultar cadastro",()=>consultarCadastro(d)) : null,
    candidata:()=>no("span","Conferir e confirmar"),
    conflito:d=>botao("Revisar no cadastro",()=>consultarCadastro(d)),
    sem_correspondencia:d=>botao("Confirmar com fonte",()=>{
      estado.individual = d.id;
      estado.docentes = new Set([d.id]);
      mostrarValidacao();
      form.elements.fonte.focus();
    }),
    desconhecida:()=>botao("Revisar autoria",()=>abrirOcorrencias("sem_autoria")),
    generico:()=>null
  };
  form.querySelector("[data-tabela]").replaceChildren(filtrados.length ? tabela(
    ["Selecionar","Nome apresentado no SADHI","Docente no cadastro","ID SADHI","Primeiro semestre",
      "Último semestre","Aulas na origem","Situação da identidade","Motivo da pendência","Fonte da identificação","Ação recomendada"],
    filtrados.map(d=>{
      const {situacao,motivo,fontes,ids,manual} = d.identidade_docente;
      const origem = d.origem_identidade;
      const nomes = [...new Set([...(origem?.nomes || []),...(origem?.ofertas || [])])];
      const checkbox = d.candidato_identidade ? selecaoCheck("Selecionar "+d.nome,estado.docentes.has(d.id),marcado=>{
        if (estado.individual) {
          estado.docentes.clear();
          estado.individual = null;
        }
        if (marcado) estado.docentes.add(d.id);
        else estado.docentes.delete(d.id);
        mostrarValidacao();
      }) : estado.individual === d.id ? "Selecionado" : null;
      return [checkbox,nomes.join(" / ") || null,d.cadastrado ? d.nome+(manual ? " · Manual" : "") : null,
        ids.join(" / ") || null,d.aparece[0],d.aparece.at(-1),origem?.aulas || 0,statusIdentidade[situacao],
        motivo || null,fontes.join(" · ") || null,acoes[situacao](d)];
    })) : no("p","Nenhum docente corresponde aos filtros."));
}
function janelaValidacao(estado, semestres) {
  const {form} = estado;
  const janela = form.querySelector("[data-janela]");
  if (janela.dataset.semestres !== semestres.join(",")) {
    janela.dataset.semestres = semestres.join(",");
    janela.replaceChildren(...semestres.map(semestre=>{
      const rotulo = no("label",semestre);
      rotulo.className = "check";
      const check = selecaoCheck("Selecionar semestre "+semestre,estado.semestres.has(semestre),marcado=>{
        if (marcado) estado.semestres.add(semestre);
        else estado.semestres.delete(semestre);
        mostrarValidacao();
      });
      check.value = semestre;
      rotulo.prepend(check);
      return rotulo;
    }));
  }
  for (const check of janela.querySelectorAll("input")) check.checked = estado.semestres.has(check.value);
  form.querySelector("[data-resumo-janela]").textContent = fmt(estado.semestres.size)+" de "+fmt(semestres.length)+" semestres selecionados.";
}
function mostrarPeriodos(estado, docentes, semestres) {
  const {form} = estado;
  opcoes(form.elements.confirmados,{"":"Qualquer quantidade",...Object.fromEntries(
    semestres.map((_,i)=>[String(i+1),String(i+1)])),zero:"0"},"");
  const linhas = docentes.map(d=>{
    const estados = semestres.map(s=>statusMatriz(d,s));
    const confirmados = estados.filter(s=>s === "atuacao").length;
    const revisados = estados.filter(s=>!["pendente","conflito"].includes(s)).length;
    return {d,estados,confirmados,status:revisados === semestres.length ? "confirmado" : revisados ? "parcial" : "sem_confirmacao"};
  });
  progressoValidacao("periodos",linhas.map(r=>r.status),{
    sem_confirmacao:"docentes pendentes",parcial:"parcialmente confirmados",confirmado:"com todos os semestres revisados"
  });
  const filtro = form.elements.situacao.value, qtd = form.elements.confirmados.value;
  const filtrados = linhas.filter(r=>(!filtro || r.status === filtro ||
    filtro === "pendente" && r.status !== "confirmado") && (!qtd || r.confirmados === (qtd === "zero" ? 0 : Number(qtd))));
  ajustarSelecao(estado,filtrados.map(r=>r.d.id));
  const painel = form.querySelector("[data-tabela]");
  if (!filtrados.length) painel.replaceChildren(no("p","Nenhum docente corresponde aos filtros."));
  else {
    const grade = tabelaConsulta([cabecalhoSelecao(estado,"Marcar todos os docentes filtrados"),"Docente","Situação","Semestres com atuação confirmada",...semestres],
      filtrados.map(({d,status,confirmados,estados})=>[checkboxDoLote(estado,d),d.nome,statusPeriodo[status],
        confirmados,...estados.map(s=>estadosMatriz[s])]),[0]);
    grade.classList.add("validacao-matriz");
    painel.replaceChildren(grade);
  }
  estado.celulas = [...estado.docentes].flatMap(id=>[...estado.semestres].map(semestre=>({id,semestre})));
}
let esquemaEmEdicao;

function abrirCorrecaoEsquema(grade, tipos) {
  esquemaEmEdicao = grade;
  const form = $("form-corrigir-esquema");
  form.reset();
  opcoes(form.elements.valor,{"":"Selecione",...tipos},"");
  opcoes(form.elements.fonte,{"":"Selecione",...Object.fromEntries(dados.fontes_validacao || [])},"");
  $("dados-esquema-atual").textContent = grade.docente+" · "+grade.semestre+" · "+
    (grade.esquema_registrado ? tipos[grade.esquema_registrado]+" registrado" :
      grade.status_esquema === "inferido" ? tipos[grade.esquema]+" inferido" : "Sem esquema apurável");
  $("corrigir-esquema").showModal();
}
function mostrarEsquemas() {
  const form = $("filtros-esquemas");
  const tipos = Object.fromEntries(dados.opcoes_esquema);
  opcoes(form.elements.esquema,{"":"Todos",...tipos},"");
  opcoes(form.elements.semestre_grade,{"":"Todos",...Object.fromEntries(Object.keys(dados.controle).map(s=>[s,s]))},"");
  const participante = dados.alvo ? "Participantes de "+dados.alvo : "Participantes atuais";
  opcoes(form.elements.participacao,{"":"Todos",atual:participante,historico:"Somente históricos"},"");
  const busca = normal(form.elements.busca.value.trim()), participacao = form.elements.participacao.value;
  const participantes = new Set(dados.docentes.filter(d=>d.participa_alvo).map(d=>d.id));
  const filtroEsquema = form.elements.esquema.value, semestre = form.elements.semestre_grade.value;
  const filtro = form.elements.situacao.value, todos = dados.validacao_historica.esquemas;
  const status = g=>g.id ? g.status_esquema : "conflitante";
  const prioridade = Object.keys(statusEsquema);
  progressoValidacao("esquemas",todos.map(status),statusEsquema);
  const grades = todos.filter(g=>normal(g.docente).includes(busca) &&
    (!participacao || participantes.has(g.id) === (participacao === "atual")) && (!semestre || g.semestre === semestre) &&
    (!filtroEsquema || g.esquema === filtroEsquema ||
      !g.esquema_registrado && g.esquemas_candidatos.includes(filtroEsquema)) &&
    (!filtro || status(g) === filtro || filtro === "revisar" && ["candidato","indefinido","conflitante"].includes(status(g))))
    .sort((a,b)=>prioridade.indexOf(status(a))-prioridade.indexOf(status(b)) ||
      compararTexto(a.docente,b.docente) || compararTexto(a.semestre,b.semestre));
  $("contagem-esquemas").textContent = fmt(grades.length)+" de "+fmt(todos.length)+" grades no filtro.";
  $("tabela-esquemas").replaceChildren(grades.length ?
    tabelaConsulta(["Docente","Semestre","Dias com aulas","Carga por dia (h/a)","Esquema inferido","Esquema utilizado","Situação","Ação"],
      grades.map(g=>{
        const dias = diasEmOrdem.filter(d=>Object.hasOwn(g.carga_por_dia,d));
        const inferido = g.status_inferencia === "candidato" ?
          g.candidatos_inferidos.map(v=>tipos[v]).join(" / ") : tipos[g.esquema_inferido];
        const utilizado = g.esquema_registrado ?
          tipos[g.esquema_registrado]+(g.esquema_confirmado ? " · Operador" : " · CSV") :
          g.status_esquema === "inferido" ? tipos[g.esquema] : null;
        const acao = !g.id ? botao("Revisar identidade",()=>abrirValidacao("identidade",g.docente)) :
          g.bloqueio_esquema ? botao("Revisar atuação",()=>abrirValidacao("periodos",g.docente)) :
          botao("Corrigir esquema",()=>abrirCorrecaoEsquema(g,tipos));
        return [g.docente,g.semestre,dias.join(", "),dias.map(d=>d+" "+g.carga_por_dia[d]).join(" · "),
          inferido,utilizado,statusEsquema[status(g)],acao];
      }),[7]) : no("p","Nenhuma grade corresponde aos filtros."));
}
function mostrarValidacao() {
  if (!dados) return;
  const ativo = document.activeElement;
  const rotuloSelecao = ativo?.matches('#validacao-historica input[type=checkbox]') ? ativo.getAttribute("aria-label") : null;
  for (const b of abasValidacao) {
    const atual = b.dataset.etapa === etapaValidacao;
    b.setAttribute("aria-selected",String(atual));
    b.tabIndex = atual ? 0 : -1;
    $(b.getAttribute("aria-controls")).hidden = !atual;
  }
  $("desfazer-validacao").disabled = !dados.desfazivel;
  if (etapaValidacao === "esquemas") {
    mostrarEsquemas();
    return;
  }
  const etapa = etapaValidacao, estado = validacao[etapa], {form} = estado;
  const semestres = Object.keys(dados.controle), central = dados.validacao_historica;
  opcoes(form.elements.fonte,{"":"Selecione",...Object.fromEntries(dados.fontes_validacao || [])},"");
  const participante = dados.alvo ? "Participantes de "+dados.alvo : "Participantes atuais";
  opcoes(form.elements.participacao,{"":"Todos",atual:participante,historico:"Somente históricos"},"");
  const busca = normal(form.elements.busca.value.trim()), participacao = form.elements.participacao.value;
  const temHistorico = d=>d.aparece?.length || central.atribuicoes_corrigidas?.[d.id] || central.destinos_pendentes?.[d.id];
  const participa = d=>!participacao || (participacao === "atual" ?
    d.participa_alvo : !d.participa_alvo && temHistorico(d));
  const visivel = d=>normal(d.nome).includes(busca) && participa(d);
  if (etapa === "identidade") mostrarIdentidades(estado,participa);
  else {
    const docentes = dados.docentes.filter(d=>!["generico","desconhecida"].includes(d.classificacao_efetiva) &&
      (d.participa_alvo || temHistorico(d)));
    mostrarPeriodos(estado,docentes.filter(visivel),semestres);
    if (!somenteLeitura) janelaValidacao(estado,semestres);
    form.elements.marcar.disabled = !estado.filtrados.length;
  }
  if (somenteLeitura) return;
  const complemento = etapa === "identidade" ? "" : " · "+fmt(estado.celulas.length)+" registros no lote";
  form.querySelector("[data-selecao]").textContent = fmt(estado.docentes.size)+" docentes selecionados"+complemento;
  form.elements.limpar.disabled = !estado.docentes.size;
  form.querySelector("[type=submit]").disabled = etapa === "identidade" ? !estado.docentes.size : !estado.celulas.length;
  if (rotuloSelecao && !ativo.isConnected) {
    [...form.querySelectorAll('input[type=checkbox]')].find(c=>c.getAttribute("aria-label") === rotuloSelecao)?.focus();
  }
}
function mostrarElegibilidade() {
  const form = $("form-elegibilidade");
  const linhas = dados.docentes.filter(d=>d.participa_alvo).map(d=>{
    const check = selecaoCheck("Selecionar "+d.nome,false);
    check.name = "docente";
    check.value = d.id;
    check.disabled = d.classificacao_efetiva !== "real";
    return [check,d.nome,classesDoc[d.classificacao_efetiva],d.carga_alvo,
      d.ajuste_alvo == null ? "Automático" : d.ajuste_alvo ? "Incluir" : "Excluir",d.elegivel_alvo ? "Sim" : "Não"];
  });
  for (const d of dados.ofertas_alvo.ambiguas) linhas.push([null,d.nome,d.motivo,d.horas_aula,null,"Não"]);
  $("tabela-elegibilidade").replaceChildren(linhas.length ? tabela(
    ["Selecionar","Docente","Classificação","Carga (h/a)","Ajuste","Elegível"],linhas) : no("p","Nenhuma oferta disponível."));
  form.querySelector("[type=submit]").disabled = !dados.alvo;
}

function grupoIndicadores(titulo, itens) {
  const secao = no("section");
  secao.className = "grupo-indicadores";
  const dl = no("dl");
  dl.className = "grid metrics";
  for (const [nome,valor,nota,acao] of itens) {
    const card = no("div");
    card.className = "card";
    const termo = no("dt");
    termo.append(acao ? botao(nome,acao) : no("span",nome));
    card.append(termo,no("dd",valor));
    if (nota) {
      const p = no("dd",nota);
      p.className = "formula";
      card.append(p);
    }
    dl.append(card);
  }
  secao.append(no("h3",titulo),dl);
  return secao;
}
function mostrarProblemasGrade() {
  const busca = normal($("buscar-problemas").value.trim());
  const problemas = dados.problemas_grade.filter(p=>normal([p.docente,p.turma,...(p.turmas || [])].join(" ")).includes(busca));
  $("problemas-grade").replaceChildren(problemas.length ? tabela(["Semestre","Docente ou turma","Ocorrência","Referência"],
    problemas.map(p=>[p.semestre,[p.docente,p.turma,...(p.turmas || [])].filter(Boolean).join(" · "),
      p.codigo,p.detalhe || p.faixas?.map(f=>f.join("–")).join(" / ") ||
      [p.dia,p.inicio,p.fim,p.captura_id && "Captura "+p.captura_id].filter(Boolean).join(" ")])) :
    no("p","Nenhuma divergência encontrada para esta pesquisa."));
}
function abrirDiagnostico(nome) {
  selecionar("diagnostico");
  $("detalhes-grades").open = true;
  $("buscar-problemas").value = nome;
  mostrarProblemasGrade();
}
function mostrarPendenciasAutoria() {
  const destino = $("grupos-pendencias-autoria");
  const abertos = new Set([...destino.querySelectorAll("details[open]")].map(d=>d.dataset.chave));
  const grupos = new Map();
  for (const aula of dados.pendencias_autoria) {
    const chave = JSON.stringify([aula.docente_id || normal(aula.docente),aula.codigo]);
    if (!grupos.has(chave)) grupos.set(chave,[]);
    grupos.get(chave).push(aula);
  }
  const total = dados.pendencias_autoria.length;
  $("contagem-pendencias-autoria").textContent = total ?
    fmt(total)+" aulas em "+fmt(grupos.size)+" grupos." : "Nenhuma aula com autoria pendente.";
  destino.replaceChildren(...[...grupos].sort((a,b)=>b[1].length-a[1].length).map(([chave,aulas])=>{
    const grupo = no("details"), a = aulas[0];
    grupo.className = "card stack";
    grupo.dataset.chave = chave;
    grupo.open = abertos.has(chave);
    grupo.append(no("summary",(a.docente || "Sem autoria identificada")+" · "+a.causa+" · "+fmt(aulas.length)+" aulas"));
    const semestres = new Map();
    for (const aula of aulas) semestres.set(aula.semestre,(semestres.get(aula.semestre) || 0)+1);
    grupo.append(no("p",[...semestres].sort(([s],[t])=>compararTexto(s,t)).map(([s,n])=>s+" ("+fmt(n)+")").join(" · ")));
    const acoes = no("div");
    acoes.className = "botoes";
    const rotulos = {identidade:"Revisar identidade",periodos:"Revisar atuação",regras:"Revisar regras de correção",
      transferencia:"Revisar transferência com evidência"};
    if (a.acao === "identidade" || a.acao === "periodos") {
      acoes.append(botao(rotulos[a.acao],()=>abrirValidacao(a.acao,a.docente || "")));
      const docente = dados.docentes.find(d=>d.id===a.docente_id);
      if (docente) acoes.append(botao("Consultar cadastro",()=>consultarCadastro(docente)));
    } else if (a.acao === "regras") {
      acoes.append(botao(rotulos.regras,()=>selecionar("regras")));
    } else {
      const porOrigem = new Map();
      for (const aula of aulas) {
        const nome = aula.docente_original || "";
        if (!porOrigem.has(nome)) porOrigem.set(nome,[]);
        porOrigem.get(nome).push(aula);
      }
      for (const [nome,itens] of porOrigem) {
        const texto = porOrigem.size === 1 ? rotulos.transferencia :
          rotulos.transferencia+" · "+(nome || "Sem nome na origem");
        acoes.append(botao(texto,()=>abrirTransferenciaSelecionada(itens)));
      }
    }
    grupo.append(acoes,tabela(["Semestre","Turma","Disciplina","Dia e horário","Docente original no SADHI",
      "Autoria corrigida","Motivo da pendência","Ação recomendada"],
      aulas.map(aula=>[aula.semestre,aula.turma,aula.disciplina,faixaOc(aula),aula.docente_original,
        aula.docente_corrigido,aula.motivo,rotulos[aula.acao]])));
    return grupo;
  }));
}
function mostrarPainel() {
  const semestres = Object.entries(dados.controle);
  const importados = semestres.filter(([,c])=>c.paginas_brutas > 0);
  const soma = campo => semestres.reduce((n,[,c])=>n + c[campo],0);
  const a = dados.acervo, e = dados.elegibilidade, q = dados.qualidade;
  const abrir = secao => somenteLeitura && !["turma","docente","cadastro","validacao-historica"].includes(secao) ? null : ()=>selecionar(secao);
  const validar = etapa => somenteLeitura && etapa === "elegibilidade" ? null : ()=>abrirValidacao(etapa,"");
  const acoes = {identidade:"Revisar identidade",periodos:"Revisar atuação",esquemas:"Revisar esquema",
    diagnostico:"Conferir sobreposições e faixas"};
  $("atalhos-acervo").replaceChildren(...[
    ["Ver grades por turma","turma"],["Ver grades por docente","docente"],
    ["Cadastro de docentes","cadastro"],["Validação histórica","validacao-historica"],
    ["Inconsistências","inconsistencias"]
  ].filter(([,secao])=>abrir(secao)).map(([nome,secao])=>botao(nome,abrir(secao))));
  const base = grupoIndicadores("Acervo",[
    ["Semestres importados",importados.length,null,document.body.dataset.importacoes === "sim" ? abrir("importacoes") : null],
    ["Período disponível",importados.length ? importados[0][0]+" a "+importados.at(-1)[0] : "Sem importações"],
    ["Grades de turmas armazenadas",soma("capturadas"),fmt(soma("grades_validadas"))+" com carga alocada conferida.",abrir("turma")],
    ["Aulas preservadas",soma("aulas_validadas"),"Posições de aula preservadas nas grades por turma.",abrir("turma")],
  ]);
  const situacao = tabela(["Semestre","Importação de grades","Conferência das cargas","Atribuições com atuação confirmada"],
    semestres.map(([s,c])=>[
      s,c.paginas_brutas ? fmt(c.capturadas)+" grades armazenadas" : "Sem páginas importadas",
      c.capturadas ? fmt(c.grades_validadas)+" de "+fmt(c.capturadas)+" grades conferidas" : "Sem grades para conferir",
      fmt(c.validacao_temporal?.validada || 0)+" de "+fmt(c.aulas_validadas - (c.validacao_temporal?.generico_excluido || 0)),
    ]));
  situacao.classList.add("tabela-acervo");
  base.append(no("h3","Importação e conferência por semestre"),situacao);
  $("indicadores").replaceChildren(base,
    grupoIndicadores("Qualidade dos dados",[
      ["Docentes com cadastro confirmado",a.docentes_confirmados,"Docentes históricos identificados no acervo.",validar("identidade")],
      ["Docentes com período de atuação confirmado",a.docentes_periodo_confirmado,
        "Pelo menos um semestre de atuação confirmado." + (a.atuacao_sem_identidade ?
          " Identidades ainda por confirmar nesse grupo ("+fmt(a.atuacao_sem_identidade)+")." : ""),validar("periodos")],
      ["Aulas com autoria pendente de confirmação",a.autoria_pendente,"Ver aulas agrupadas por docente e motivo.",abrir("pendencias-autoria")],
      ["Aulas com atribuições incompatíveis com o período de atuação",a.fora_periodo,"Casos ainda incompatíveis na visão corrigida.",somenteLeitura ? null : ()=>abrirOcorrencias("pendente")],
      ["Correções realizadas",a.aulas_corrigidas,"Aulas alcançadas pelas regras de correção vigentes.",abrir("regras")],
      ["Inconsistências identificadas",a.inconsistencias,null,somenteLeitura ? null : ()=>abrirOcorrencias("todas")],
      ["Inconsistências resolvidas",a.resolvidas,null,somenteLeitura ? null : ()=>abrirOcorrencias("resolvida")],
      ["Inconsistências pendentes",a.pendentes,null,somenteLeitura ? null : ()=>abrirOcorrencias("pendente")],
    ]));
  $("fonte-alvo").textContent = dados.alvo ?
    fmt(dados.ofertas_alvo.carga)+" h/a a alocar"+(somenteLeitura ? "." : " · "+fmt(dados.ofertas_alvo.ambiguas.length)+" nomes ambíguos nas ofertas.") :
    "Importe disciplinas com carga a alocar para selecionar um semestre.";
  $("prioridades-indicadores").replaceChildren(grupoIndicadores("Participação e histórico",[
    ["Docentes reais participantes",e.participantes_reais,null,validar("elegibilidade")],
    ["Elegíveis para o escalonamento",e.elegiveis,null,validar("elegibilidade")],
    ["Com identidade histórica conciliada",e.conciliados,null,validar("identidade")],
    ["Com horários críticos apuráveis",e.esquema_apuravel,"Inclui docentes com resultado zero.",validar("esquemas")],
    ["Com pelo menos um horário crítico",e.criticos],
  ]));
  mostrarRanking();
  $("ranking-insuficientes").replaceChildren(dados.insuficientes.length ? tabela(
    ["Docente","Situação","Semestres apurados","Horários críticos apurados","Próximo passo"],
    dados.insuficientes.map(r=>{
      const links = no("div");
      links.className = "botoes";
      for (const etapa of r.acoes || []) {
        links.append(botao(acoes[etapa],()=>etapa === "diagnostico" ? abrirDiagnostico(r.nome) : abrirValidacao(etapa,r.nome)));
      }
      if (!r.acoes?.length && !r.historico) links.append(no("span","Sem registros na janela do acervo"));
      if (r.criticos_total == null) {
        const detalhe = no("details");
        detalhe.append(no("summary","Ver semestres e cobertura"),detalheRanking(r));
        links.append(detalhe);
      }
      return [r.nome,r.pendencia,r.apurados,r.criticos_total,links];
    })) : no("p","Nenhuma pendência ou resultado zero para exibir."));
  if (somenteLeitura) return;
  $("metricas-tecnicas").replaceChildren(tabela(["Indicador","Contagem","Percentual","Cálculo","Interpretação"],
    dados.coberturas.map(c=>[c.nome,fmt(c.numerador)+" / "+fmt(c.denominador),
      c.denominador ? fmt(100*c.numerador/c.denominador)+"%" : null,c.formula,c.descricao])),
    tabela(["Atribuições com identidade confirmada","Atribuições temporalmente validadas","Pendentes de validação temporal",
      "Genéricas","Sem autoria na visão corrigida","Pares de regras conflitantes"],[
      [q.identificadas,q.validadas,q.pendentes,q.genericas,q.desconhecidas,dados.conflitos_regras.length]
    ]));
  mostrarProblemasGrade();
  $("fonte-funil").textContent = dados.alvo ? "Horários distintos por docente ou rótulo antes de "+dados.alvo+
    ". A ocupação inicial considera aulas com autoria e exclui registros genéricos." : "Sem semestre com ofertas disponíveis.";
  $("funil").replaceChildren(tabela(["Etapa","Docentes","h/a distintas","Docentes excluídos na etapa","h/a excluídas na etapa"],
    dados.funil.map(f=>[f.etapa,f.docentes,f.horas,f.docentes_excluidos,f.horas_excluidas])));
  $("controle").replaceChildren(tabela(["Semestre","Páginas arquivadas","Grades armazenadas","Cargas alocadas conferidas",
    "Aulas preservadas","Grades com diferença entre carga nominal e alocada","Páginas ou grades a revisar"],
    semestres.map(([s,c])=>[s,c.paginas_brutas,c.capturadas,c.grades_validadas,c.aulas_validadas,
      c.divergencias.carga_nominal_difere_alocadas || 0,c.pendencias_validacao])));
  $("auditoria").replaceChildren(tabela(["Revisão","Data (UTC)","Operação","Valores gravados"],
    dados.auditoria.map(r=>[r.id,r.criada_em,r.operacao,(() => {
      const link = no("a","Ver JSON");link.href="/api/auditoria/"+r.id;link.target="_blank";link.rel="noopener";return link;
    })()])));
  $("desfazer").disabled = !dados.desfazivel;
}
async function carregar() {
  const caminho = "/api/estado";
  try {
    dados = await api(alvo ? caminho+"?alvo="+encodeURIComponent(alvo) : caminho);
  } catch (erro) {
    if (!alvo || erro.status !== 400) throw erro;
    dados = await api(caminho);
  }
  alvo = dados.alvo;
  if (alvo) sessionStorage.setItem("semestre-alvo-ifrn",alvo);
  else sessionStorage.removeItem("semestre-alvo-ifrn");
  for (const id of ["alvo","alvo-rodizio"]) {
    $(id).disabled = !dados.opcoes_alvo.length;
    $(id).replaceChildren(...dados.opcoes_alvo.map(s=>new Option(s)));
    $(id).value = dados.alvo;
  }
  mostrarResumoCadastro();
  atualizarCadastrosPrioridade();
  mostrarDocentes();
  mostrarValidacao();
  if (!somenteLeitura) {
    mostrarElegibilidade();
    mostrarRegras();
    preencherTransferencia();
    mostrarOcorrencias();
    mostrarPendenciasAutoria();
  }
  mostrarPainel();
  selecionar(aba, true);
}
function mostrarConflito(pedido, erro) {
  const destino = $(pedido.tipo === "transferencia" ? "transferencia-avisos" : "conflitos");
  destino.replaceChildren(no("p", erro.message));
  if (erro.transferencia) destino.append(resumoTransferencia(erro.transferencia));
  if (!erro.anteriores?.length) return;
  const marcadas = [];
  for (const id of erro.anteriores) {
    const r = dados.regras.find(x => x.id === id);
    const label = no("label");
    label.className = "check";
    const check = no("input");
    check.type = "checkbox";
    check.value = id;
    marcadas.push(check);
    label.append(check, (pedido.tipo === "transferencia" ? " Fazer a transferência prevalecer sobre a regra de " : " Substituir regra de ") + (r?.nome_original || id) + ", " +
      (r?.semestre_inicio || "") + " a " + (r?.semestre_fim || "") + " · " + (r?.turma || "todas as turmas"));
    destino.append(label);
  }
  destino.append(botao("Prévia com as substituições selecionadas", () =>
    previsualizar({...pedido, [pedido.tipo === "transferencia" ? "substituir" : "remover"]:
      marcadas.filter(c => c.checked).map(c => c.value)})));
}
function resumoLote(lote, aulas, bloqueado) {
  const secao = no("section");
  secao.className = "stack";
  secao.append(tabela(["Seleção","Quantidade ou alcance"],[
    ["Docentes selecionados",lote.docentes],["Semestres selecionados",lote.semestres.join(", ")],
    ["Períodos selecionados para atualização",lote.registros],
    ...(lote.novas_confirmacoes == null ? [] : [["Períodos que passarão a ter atuação confirmada",lote.novas_confirmacoes]]),
    ["Aulas afetadas",aulas ?? "Aguardando resolução dos conflitos"],
    ["Avisos e conflitos",lote.avisos.length]
  ]));
  if (lote.avisos.length) {
    secao.append(no("p",bloqueado ? "Ajuste a seleção ou revise o vínculo e as correções no cadastro para continuar." :
      "Confira os registros anteriores que serão substituídos antes de confirmar."));
    secao.append(tabela(["Docente","Semestre","Ocorrência","Efeito"],
      lote.avisos.map(a=>[a.docente,a.semestre,a.motivo,a.bloqueante ? "Bloqueia a operação" : "Aviso de substituição"])));
  }
  return secao;
}
async function previsualizar(pedido) {
  if (somenteLeitura) return;
  if (ocupada || !dados) return;
  ocupada = true;
  $("estado").textContent = "Calculando prévia…";
  try {
    const r = await api("/api/previa",{...pedido,alvo:dados.alvo,revisao:dados.revisao});
    chavePrevia = r.chave;
    pedidoPrevia = pedido;
    $("conflitos").replaceChildren();
    $("transferencia-avisos").replaceChildren();
    $("confirmar-previa").hidden = false;
    $("impacto").replaceChildren(no("p",r.operacao));
    if (pedido.escopo_cadastro) {
      const ids = new Set(pedido.ids);
      const nomes = dados.docentes.filter(d=>ids.has(d.id)).map(d=>d.nome);
      $("impacto").append(no("p",fmt(nomes.length)+" registro(s) selecionado(s) no filtro no momento da prévia."));
      if (pedido.tipo === "lote") {
        const escolhas = [];
        if (Object.hasOwn(pedido.campos,"situacao")) {
          escolhas.push("Situação funcional: "+(situacoesCadastrais[pedido.campos.situacao] || "Não informada"));
        }
        if (pedido.campos.classificacao) escolhas.push("Classificação: "+classesDoc[pedido.campos.classificacao]);
        if (escolhas.length) $("impacto").append(no("p",escolhas.join(" · ")));
        const lista = no("details");
        const itens = no("ul");
        itens.append(...nomes.map(nome=>no("li",nome)));
        lista.append(no("summary","Registros incluídos na prévia"),itens);
        $("impacto").append(lista);
      }
    }
    if (r.mudancas) mostrarPreviaPrioridades(pedido,r.mudancas);
    else if (r.lote_validacao) $("impacto").append(resumoLote(r.lote_validacao,r.aulas,false));
    else $("impacto").append(tabela(["Indicador","Impacto"],[
        ["Aulas afetadas",r.aulas],["Semestres com aulas afetadas",r.semestres.join(", ") || "Nenhum nas capturas atuais"],
        ["Atribuições validadas, antes → depois",r.validas_antes + " → " + r.validas_depois],
        ["Críticos apuráveis, antes → depois",fmt(r.criticos_antes) + " → " + fmt(r.criticos_depois)]
      ]),
      no("p","A prévia usa as capturas locais atuais. Regras gravadas também serão aplicadas às capturas futuras."));
    if (pedido.tipo === "corrigir_esquema") {
      const tipos = Object.fromEntries(dados.opcoes_esquema);
      $("impacto").prepend(no("p","Novo esquema: "+tipos[pedido.valor]+". A classificação anterior permanece na auditoria."));
    }
    if (r.cidades_removidas?.length) {
      $("impacto").append(no("p","A restauração remove as cidades abaixo e substitui suas associações."),
        tabela(["Cidade removida","UF","Docentes associados na revisão atual"],
          r.cidades_removidas.map(c=>[c.nome,c.uf,c.associados])));
    }
    if (r.residencia_cadastral) mostrarPreviaPrioridades({tipo:"residencia"},r.residencia_cadastral);
    if (r.validacao) {
      const [antes,depois] = r.validacao;
      $("impacto").append(tabela(["Validação","Antes","Depois"],
        [["Atribuições com identidade confirmada","identificadas"],["Atribuições temporalmente validadas","temporais"],
          ["Cobertura dos esquemas (h/a)","esquemas"],["Docentes no ranking","ranking"]]
          .map(([nome,k])=>[nome,antes[k],depois[k]])));
    }
    if (r.transferencia) $("impacto").append(resumoTransferencia(r.transferencia));
    $("previa").returnValue = "";
    $("previa").showModal();
    $("estado").textContent = "";
  } catch (erro) {
    $("estado").textContent = erro.message;
    if (erro.lote_validacao) {
      $("confirmar-previa").hidden = true;
      $("impacto").replaceChildren(no("p",erro.message),resumoLote(erro.lote_validacao,null,true));
      $("previa").returnValue = "";
      $("previa").showModal();
    }
    if (pedido.tipo === "regra" && erro.conflitos || pedido.tipo === "transferencia" && erro.transferencia) {
      mostrarConflito(pedido,erro);
    }
  } finally {ocupada = false;}
}
async function gravar(path, body) {
  if (somenteLeitura) return;
  if (ocupada) return;
  ocupada = true;
  $("estado").textContent = "Salvando e atualizando o histórico…";
  try {
    await api(path,body);
    if (path === "/api/confirmar" && pedidoPrevia?.tipo === "novo_docente" && cadastroDestino) {
      selecionarNovoDestino = pedidoPrevia.docente.nome;
      cadastroDestino = false;
    }
    if (path === "/api/confirmar" && pedidoPrevia?.tipo === "transferencia") {
      selecaoExata = [];
      atribuicoesMarcadas.clear();
      $("transferir").reset();
    }
    if (aba === "validacao-historica" && etapaValidacao !== "esquemas") {
      const estado = validacao[etapaValidacao];
      estado.docentes.clear();
      estado.form.elements.fonte.value = "";
      estado.form.elements.observacoes.value = "";
    }
    await carregar();
    $("estado").textContent = "Alteração gravada. Grades e indicadores atualizados.";
  } catch (erro) {$("estado").textContent = erro.message;}
  finally {ocupada = false;}
}
$("atualizar-capturas").addEventListener("click", async () => {
  try {await carregar(); $("estado").textContent = "Capturas locais atualizadas.";}
  catch (erro) {$("estado").textContent = erro.message;}
});
$("previa").addEventListener("close", () => {
  if ($("previa").returnValue === "confirmar") gravar("/api/confirmar",{chave:chavePrevia});
});
$("lote").addEventListener("submit", e => {
  e.preventDefault();
  const f=e.currentTarget, campos={};
  for (const k of ["ingresso","saida","situacao"]) if (f.elements["usar_"+k].checked) campos[k]=valor(f,k) || null;
  const evidencia=valor(f,"evidencia"), inicio=valor(f,"inicio"), fim=valor(f,"fim");
  if (evidencia && Object.keys(campos).length) campos.evidencia=evidencia;
  const periodo=inicio || fim ? {inicio,fim,evidencia} : null;
  const classe=valor(f,"classificacao");
  if (classe) campos.classificacao=classe;
  const op={tipo:"lote",ids:selecaoCadastro(),campos,periodo,escopo_cadastro:true};
  previsualizar(op);
});
$("confirmar-2023").addEventListener("click", () => {
  $("lote").elements.inicio.value="2023.1";
  $("lote").elements.fim.value="2023.1";
  $("lote").elements.evidencia.focus();
});
$("regra").addEventListener("submit", e => {
  e.preventDefault();
  const campos=["nome_original","semestre_inicio","semestre_fim","turma","disciplina","docente_corrigido","justificativa","evidencia"];
  previsualizar({tipo:"regra",regra:Object.fromEntries(campos.map(k => [k,valor(e.currentTarget,k) || null]))});
});
let cadastroEmEdicao, aliasesEmEdicao;
const formDocente = $("form-novo-docente");
const camposDocente = ["nome","id_sadhi","ingresso","situacao","observacoes"];

function atualizarFormDocente() {
  const campo = $("campo-ultimo-semestre");
  campo.hidden = !["saiu do campus","aposentado"].includes(valor(formDocente,"situacao"));
  formDocente.elements.saida.disabled = campo.hidden;
  const cidade = cidadesPorId.get(valor(formDocente,"cidade_id"));
  $("distancia-docente").textContent = cidade ? fmt(cidade.distancia_km)+" km até o campus" : "";
}

function abrirCadastroManual(destino, docente = null) {
  if (!dados) return;
  cadastroDestino = destino;
  cadastroEmEdicao = docente;
  formDocente.reset();
  const classificacao = $("classificacao-novo");
  classificacao.hidden = !!docente || destino;
  classificacao.open = false;
  $("titulo-cadastro-manual").textContent = docente ? "Editar docente" : "Novo docente";
  preencherCidades(formDocente.elements.cidade_id,[new Option("Sem cidade informada","")],docente?.cidade_id || "");
  formDocente.elements.situacao.querySelector("[data-legado]")?.remove();
  if (docente) {
    for (const campo of [...camposDocente,"saida"]) formDocente.elements[campo].value = docente[campo] ?? "";
    const situacao = formDocente.elements.situacao;
    if (docente.situacao && ![...situacao.options].some(o=>o.value === docente.situacao)) {
      const anterior = new Option(docente.situacao,docente.situacao);
      anterior.dataset.legado = "";
      situacao.append(anterior);
    }
    situacao.value = docente.situacao || "desconhecido";
  }
  atualizarFormDocente();
  $("cadastro-manual").showModal();
}
$("novo-docente").addEventListener("click", () => abrirCadastroManual(false));
$("novo-destino").addEventListener("click", () => abrirCadastroManual(true));
$("cancelar-novo-docente").addEventListener("click", () => $("cadastro-manual").close());
formDocente.addEventListener("change",atualizarFormDocente);
formDocente.addEventListener("submit", e => {
  e.preventDefault();
  const f=e.currentTarget;
  const campos=Object.fromEntries(camposDocente.map(k => [k,valor(f,k) || null]));
  if (!f.elements.saida.disabled) campos.saida = valor(f,"saida") || null;
  const cidade_id = valor(f,"cidade_id") || null;
  $("cadastro-manual").close();
  if (cadastroEmEdicao) {
    previsualizar({tipo:"editar_cadastro",ids:[cadastroEmEdicao.id],campos,cidade_id});
  } else {
    if (valor(f,"classificacao")) campos.classificacao = valor(f,"classificacao");
    previsualizar({tipo:"novo_docente",docente:campos,cidade_id});
  }
});
function abrirAliases(docente) {
  aliasesEmEdicao = docente.id;
  $("nome-aliases").textContent = docente.nome;
  $("form-aliases").elements.aliases.value = (docente.aliases || []).join("\n");
  $("editar-aliases").showModal();
}
$("form-aliases").addEventListener("submit", e => {
  e.preventDefault();
  const aliases = [...new Set(valor(e.currentTarget,"aliases").split("\n").map(a=>a.trim()).filter(Boolean))];
  $("editar-aliases").close();
  previsualizar({tipo:"edicao",ids:[aliasesEmEdicao],campos:{aliases}});
});
function abrirTransferenciaSelecionada(linhas) {
  const origens=new Set(linhas.map(r=>r.docente_original || ""));
  if (origens.size!==1) {
    $("estado").textContent="Selecione aulas de um único docente ou somente aulas sem autoria.";
    return;
  }
  selecaoExata=linhas.map(r=>r.chave_atribuicao);
  const f=$("transferir"), semestres=linhas.map(r=>r.semestre).sort();
  f.elements.origem.value=linhas[0].docente_original || "";
  f.elements.semestre_inicio.value=semestres[0];
  f.elements.semestre_fim.value=semestres.at(-1);
  preencherTransferencia();
  selecionar("transferencias");
}
$("transferir-selecao").addEventListener("click",()=>{
  abrirTransferenciaSelecionada(filtrarOcorrencias().filter(r=>atribuicoesMarcadas.has(r.chave_atribuicao)));
});
$("limpar-atribuicoes").addEventListener("click", () => {
  selecaoExata=[];
  opcoesTransferencia();
});
$("transferir").elements.origem.addEventListener("change", opcoesTransferencia);
$("transferir").addEventListener("submit", e => {
  e.preventDefault();
  const f=e.currentTarget, atua=valor(f,"atuacao_inicio") || valor(f,"atuacao_fim") || valor(f,"atuacao_evidencia");
  previsualizar({
    tipo:"transferencia", nome_original:valor(f,"origem"), destino:valor(f,"destino"),
    semestre_inicio:valor(f,"semestre_inicio"), semestre_fim:valor(f,"semestre_fim"),
    turmas:selecaoExata.length ? [] : [...f.elements.turmas.selectedOptions].map(o=>o.value),
    disciplinas:selecaoExata.length ? [] : [...f.elements.disciplinas.selectedOptions].map(o=>o.value),
    somente_inconsistentes:!selecaoExata.length && valor(f,"alcance")==="inconsistentes",
    selecionadas:[...selecaoExata], justificativa:valor(f,"justificativa"), evidencia:valor(f,"evidencia"),
    periodo_destino:atua ? {inicio:valor(f,"atuacao_inicio"),fim:valor(f,"atuacao_fim"),
      evidencia:valor(f,"atuacao_evidencia")} : null
  });
});
$("importar").addEventListener("submit", async e => {
  e.preventDefault();
  const f=e.currentTarget;
  await previsualizar({tipo:valor(f,"tipo"),conteudo:await f.elements.arquivo.files[0].text()});
});
$("desfazer").addEventListener("click", () => {
  if (dados?.desfazivel && confirm("Desfazer a última operação efetiva do cadastro?")) gravar("/api/desfazer",{revisao:dados.revisao});
});
$("filtros-cadastro").addEventListener("input",mostrarDocentes);
$("pesquisa").addEventListener("input",mostrarDocentes);
$("filtros-cadastro").addEventListener("submit",e=>e.preventDefault());
$("filtros-cadastro").addEventListener("reset",()=>setTimeout(mostrarDocentes,0));
for (const b of $("filtros-rapidos").querySelectorAll("[data-filtro]")) {
  b.addEventListener("click",()=>{
    const campo = $(b.dataset.filtro);
    campo.value = campo.value === b.dataset.valor ? "" : b.dataset.valor;
    mostrarDocentes();
  });
}
$("revisar-sem-autoria").addEventListener("click",()=>abrirOcorrencias("sem_autoria"));
$("buscar-problemas").addEventListener("input",mostrarProblemasGrade);
$("buscar-ocorrencias").addEventListener("input",atualizarFiltrosOc);
$("tamanho-ocorrencias").addEventListener("change",atualizarFiltrosOc);
for (const b of $("categorias-ocorrencias").querySelectorAll("button")) {
  b.addEventListener("click",()=>{revisaoOc.categoria=b.dataset.categoria;atualizarFiltrosOc();});
}
$("ocorrencias-anterior").addEventListener("click",()=>{revisaoOc.pagina--;mostrarOcorrencias();});
$("ocorrencias-proxima").addEventListener("click",()=>{revisaoOc.pagina++;mostrarOcorrencias();});
$("selecionar-pagina-ocorrencias").addEventListener("click",()=>{
  janelaOcorrencias().exibidas.forEach(r=>atribuicoesMarcadas.add(r.chave_atribuicao));
  mostrarOcorrencias();
});
$("selecionar-filtradas").addEventListener("click",()=>{
  filtrarOcorrencias().forEach(r=>atribuicoesMarcadas.add(r.chave_atribuicao));
  mostrarOcorrencias();
});
$("limpar-ocorrencias-selecionadas").addEventListener("click",()=>{atribuicoesMarcadas.clear();mostrarOcorrencias();});
$("limpar-filtros-ocorrencias").addEventListener("click",()=>{
  for (const ativos of revisaoOc.filtros.values()) ativos.clear();
  revisaoOc.dias.clear();
  revisaoOc.desde=revisaoOc.ate="";
  $("buscar-ocorrencias").value="";
  revisaoOc.fonte=null;
  atualizarFiltrosOc();
});
for (const b of botoesMenu) b.addEventListener("click",()=>selecionar(b.dataset.aba));
selecionar(aba);
for (const id of ["alvo","alvo-rodizio"]) $(id).addEventListener("change", async e=>{
  alvo=e.currentTarget.value;
  marcadosPrioridade.clear();
  marcadosRodizio.clear();
  for (const seletor of ["alvo","alvo-rodizio"]) $(seletor).disabled = true;
  mostrarDocentesRodizio();
  try {
    await carregar();
  } catch (erro) {
    alvo = dados.alvo;
    for (const seletor of ["alvo","alvo-rodizio"]) {
      $(seletor).value = alvo;
      $(seletor).disabled = !dados.opcoes_alvo.length;
    }
    mostrarDocentesRodizio();
    $("estado").textContent = erro.message;
  }
});
const filtrosEsquemas = $("filtros-esquemas");
opcoes(filtrosEsquemas.elements.situacao,{"":"Todas",revisar:"A revisar",...statusEsquema},"revisar");
filtrosEsquemas.elements.situacao.value = "revisar";
filtrosEsquemas.addEventListener("submit",e=>e.preventDefault());
filtrosEsquemas.addEventListener("input",()=>{if (dados) mostrarEsquemas();});
$("cancelar-esquema").addEventListener("click",()=>$("corrigir-esquema").close());
$("form-corrigir-esquema").addEventListener("submit",e=>{
  e.preventDefault();
  const form = e.currentTarget;
  $("corrigir-esquema").close();
  previsualizar({tipo:"corrigir_esquema",id:esquemaEmEdicao.id,semestre:esquemaEmEdicao.semestre,
    valor:form.elements.valor.value,...fonteDaInformacao(form)});
});
montarValidacao();
for (const [i, b] of abasValidacao.entries()) {
  b.addEventListener("click",()=>abrirValidacao(b.dataset.etapa));
  b.addEventListener("keydown",e=>{
    const n = abasValidacao.length;
    const teclas = {ArrowLeft:(i+n-1)%n,ArrowRight:(i+1)%n,Home:0,End:n-1};
    if (!Object.hasOwn(teclas,e.key)) return;
    e.preventDefault();
    const destino = abasValidacao[teclas[e.key]];
    abrirValidacao(destino.dataset.etapa);
    destino.focus();
  });
}
$("desfazer-validacao").addEventListener("click",()=>$("desfazer").click());
$("form-elegibilidade").addEventListener("submit",e=>{
  e.preventDefault();
  const escolha = valor(e.currentTarget,"valor");
  const ids = new FormData(e.currentTarget).getAll("docente");
  previsualizar({tipo:"lote",ids,ajuste_alvo:escolha === "auto" ? null : escolha === "sim"});
});
$("lote").elements.classificacao.append(...Object.entries(classesDoc).map(([k,n])=>new Option(n,k)));
let cidadesPorId = new Map(), cidadeEmEdicao, grupoEmEdicao, idsEmEdicao;
let ordemCidades = "nome", sentidoCidades = 1;
const marcadosPrioridade = new Set();
const rotuloCidade = cidade => cidade ? cidade.nome + " / " + cidade.uf : null;
const distanciaCidade = cidade => cidade?.distancia_km ?? null;
const rotuloReducao = valor => valor === true ? "Sim" : valor === false ? "Não" : "Não informado";
const rotuloGrupo = id => dados.grupos_rodizio[id]?.nome;
const grupoDoDocente = d => dados.grupos_por_docente[d.id];
const marcadosRodizio = new Set();
let idsAssociacao = [];
const opcoesGrupos = () => Object.entries(dados.grupos_rodizio)
  .sort(([,a],[,b])=>compararTexto(a.nome,b.nome)).map(([id,g])=>new Option(g.nome,id));

function preencherCidades(campo, iniciais, atual = campo.value) {
  const cidades = [...cidadesPorId.values()].sort((a,b)=>compararTexto(rotuloCidade(a),rotuloCidade(b)));
  campo.replaceChildren(...iniciais,...cidades.map(c=>new Option(rotuloCidade(c),c.id)));
  campo.value = [...campo.options].some(o=>o.value === atual) ? atual : campo.options[0].value;
}

function atualizarCadastrosPrioridade() {
  cidadesPorId = new Map(dados.cidades.map(c=>[c.id,c]));
  preencherCidades($("filtro-cidade"),[new Option("Todas",""),new Option("Cidade não informada","sem-cidade")]);
  preencherCidades($("associar-cidade").elements.cidade_id,
    [new Option("Escolha uma opção",""),new Option("Remover associação","sem-cidade")]);
  const ids = new Set(dados.docentes.map(d=>d.id));
  for (const id of marcados) if (!ids.has(id)) marcados.delete(id);
  const elegiveis = new Set(dados.atributos_prioridade.map(d=>d.id));
  for (const id of marcadosPrioridade) if (!elegiveis.has(id)) marcadosPrioridade.delete(id);
  $("desfazer-residencia").hidden = !dados.auditoria?.[0]?.operacao.startsWith("Associação de cidade de residência");
  mostrarCidades();
  mostrarAtributos();
  atualizarRodizio();
}

function mostrarCidades() {
  const busca = normal($("buscar-cidade").value.trim());
  const cidades = dados.cidades.filter(c=>normal(rotuloCidade(c)).includes(busca));
  const valorOrdenacao = c => ordemCidades === "docentes" ? c.docentes?.length : c[ordemCidades];
  cidades.sort((a,b)=>{
    const x = valorOrdenacao(a), y = valorOrdenacao(b);
    return sentidoCidades * (typeof x === "number" ? x-y : compararTexto(x,y));
  });
  const colunas = [["nome","Cidade"],["uf","UF"],["distancia_km","Distância (km)"],["docentes","Docentes associados"]];
  const cabecalho = colunas.map(([k,nome])=>botao(nome + (ordemCidades === k ? (sentidoCidades > 0 ? " ↑" : " ↓") : ""),()=>{
    sentidoCidades = ordemCidades === k ? -sentidoCidades : 1;
    ordemCidades = k;
    mostrarCidades();
  }));
  cabecalho.splice(3,0,"Fonte ou método");
  $("tabela-cidades").replaceChildren(cidades.length ? tabelaConsulta([...cabecalho,"Cadastro"],cidades.map(c=>[
    c.nome,c.uf,c.distancia_km,c.fonte,somenteLeitura ? null : botao(fmt(c.docentes.length),()=>consultarCidade(c)),
    botao("Editar",()=>abrirCidade(c))
  ]),[3,4,5]) : no("p",busca ? "Nenhuma cidade corresponde à pesquisa." : "Nenhuma cidade cadastrada."));
}

function consultarCidade(cidade) {
  $("titulo-consultar-cidade").textContent = rotuloCidade(cidade);
  const lista = no("ul");
  for (const d of cidade.docentes) lista.append(no("li",d.nome));
  $("associados-cidade").replaceChildren(cidade.docentes.length ? lista : no("p","Nenhum docente associado."));
  $("consultar-cidade").showModal();
}
function abrirCidade(cidade) {
  if (!dados) return;
  cidadeEmEdicao = cidade?.id;
  const f = $("form-cidade");
  f.reset();
  f.elements.uf.replaceChildren(new Option("Selecione",""),...dados.ufs.map(uf=>new Option(uf)));
  for (const k of ["nome","uf","distancia_km","fonte"]) f.elements[k].value = cidade?.[k] ?? "";
  $("titulo-cidade").textContent = cidade ? "Editar cidade" : "Nova cidade";
  $("editar-cidade").showModal();
}
$("nova-cidade").addEventListener("click",()=>abrirCidade());
$("buscar-cidade").addEventListener("input",()=>{if (dados) mostrarCidades();});
$("form-cidade").addEventListener("submit",e=>{
  e.preventDefault();
  const f = e.currentTarget;
  const campos = {nome:valor(f,"nome"),uf:valor(f,"uf"),distancia_km:f.elements.distancia_km.valueAsNumber,fonte:valor(f,"fonte") || null};
  $("editar-cidade").close();
  previsualizar({tipo:"cidade",id:cidadeEmEdicao,campos});
});
$("associar-cidade").addEventListener("submit",e=>{
  e.preventDefault();
  const cidade = valor(e.currentTarget,"cidade_id");
  previsualizar({tipo:"residencia",ids:selecaoCadastro(),cidade_id:cidade === "sem-cidade" ? null : cidade,escopo_cadastro:true});
});
$("limpar-selecao-cidade").addEventListener("click",()=>{marcados.clear();mostrarDocentes();});
$("desfazer-residencia").addEventListener("click",()=>$("desfazer").click());

function atualizarRodizio() {
  preencherCidades($("rodizio-filtro-cidade"),[new Option("Todas",""),new Option("Cidade não informada","sem-cidade")]);
  for (const id of Object.keys(filtrosDocente).filter(id=>id !== "filtro-cidade")) {
    const filtro = $("rodizio-"+id);
    const valorAnterior = filtro.value;
    filtro.replaceChildren(...Array.from($(id).options,o=>new Option(o.text,o.value)));
    filtro.value = valorAnterior;
    filtro.disabled = $(id).disabled;
    if (filtro.disabled) filtro.value = "";
  }
  const filtroGrupo = $("rodizio-filtro-grupo");
  const valorAnterior = filtroGrupo.value;
  filtroGrupo.replaceChildren(new Option("Todos",""),new Option("Sem grupo associado","sem-grupo"),...opcoesGrupos());
  filtroGrupo.value = [...filtroGrupo.options].some(o=>o.value === valorAnterior) ? valorAnterior : "";
  const disponiveis = new Set(dados.docentes.filter(podeEditarRodizio).map(d=>d.id));
  for (const id of marcadosRodizio) if (!disponiveis.has(id)) marcadosRodizio.delete(id);
  const operacao = dados.auditoria?.[0]?.operacao ?? "";
  $("desfazer-associacao-rodizio").hidden = !/^(Associação|Remoção de associação) de rodízio/.test(operacao);
  mostrarGrupos();
  mostrarDocentesRodizio();
}
function abrirGrupo(id, sugestao = "") {
  if (!dados) return;
  grupoEmEdicao = id;
  const grupo = dados.grupos_rodizio[id];
  $("titulo-grupo").textContent = id ? "Editar grupo de rodízio" : "Novo grupo de rodízio";
  $("form-grupo").elements.nome.value = grupo?.nome || sugestao;
  $("form-grupo").elements.observacoes.value = grupo?.observacoes ?? "";
  $("editar-grupo").showModal();
}
function consultarGrupo(id) {
  $("filtros-rodizio").reset();
  $("rodizio-filtro-grupo").value = id;
  mostrarDocentesRodizio();
  $("pesquisa-rodizio").focus();
}
function mostrarGrupos() {
  const grupos = Object.entries(dados.grupos_rodizio).sort(([,a],[,b])=>compararTexto(a.nome,b.nome));
  const contagens = new Map();
  for (const id of Object.values(dados.grupos_por_docente)) contagens.set(id,(contagens.get(id) || 0)+1);
  $("grupos-rodizio").replaceChildren(grupos.length ? tabelaConsulta(["Grupo","Observações","Associados no semestre","Cadastro"],grupos.map(([id,g])=>{
    const total = contagens.get(id) || 0;
    const consultar = botao(fmt(total),()=>consultarGrupo(id));
    consultar.setAttribute("aria-label","Consultar associados de "+g.nome+" ("+total+")");
    consultar.disabled = !dados.alvo;
    return [g.nome,g.observacoes,consultar,botao("Editar",()=>abrirGrupo(id))];
  }),[1,3]) : no("p","Nenhum grupo cadastrado."));
  const porCidade = new Map();
  for (const d of dados.atributos_prioridade) {
    if (!d.cidade_id) continue;
    if (!porCidade.has(d.cidade_id)) porCidade.set(d.cidade_id,[]);
    porCidade.get(d.cidade_id).push(d.nome);
  }
  const sugestoes = [...porCidade].filter(([,nomes])=>nomes.length > 1).map(([id,nomes])=>{
    const cidade = rotuloCidade(cidadesPorId.get(id));
    return [cidade,nomes.join(", "),botao("Usar sugestão",()=>abrirGrupo(undefined,cidade))];
  });
  $("sugestoes-rodizio").hidden = !sugestoes.length;
  $("tabela-sugestoes-rodizio").replaceChildren(...(sugestoes.length ? [tabela(["Cidade sugerida","Docentes elegíveis","Grupo"],sugestoes)] : []));
}
const podeEditarRodizio = d => d.elegivel_alvo || !!grupoDoDocente(d);
function filtrarRodizio() {
  return filtrarDocentes($("pesquisa-rodizio").value,{
    ...filtrosDocente,"filtro-grupo":d=>grupoDoDocente(d) || "sem-grupo"
  },"rodizio-");
}
function mostrarDocentesRodizio() {
  if (!dados) return;
  const filtrados = filtrarRodizio();
  const habilitado = !!dados.alvo && dados.alvo === alvo;
  const selecionaveis = habilitado ? filtrados.filter(podeEditarRodizio) : [];
  const n = selecionaveis.filter(d=>marcadosRodizio.has(d.id)).length;
  const fora = marcadosRodizio.size - n;
  const todos = selecaoCheck("Selecionar todos os docentes disponíveis no filtro",n > 0 && n === selecionaveis.length,marcar=>{
    for (const d of selecionaveis) marcar ? marcadosRodizio.add(d.id) : marcadosRodizio.delete(d.id);
    mostrarDocentesRodizio();
  });
  todos.disabled = !selecionaveis.length;
  todos.indeterminate = n > 0 && n < selecionaveis.length;
  $("selecao-rodizio").textContent = somenteLeitura ? fmt(filtrados.length)+" no filtro." : fmt(filtrados.length)+" no filtro · "+fmt(n)+" selecionado(s) no filtro"
    +(fora ? " · "+fmt(fora)+" fora do filtro, excluído(s) do lote." : ".");
  $("gerenciar-rodizio-lote").disabled = !n;
  const colunas = [todos,"Docente","Cidade de residência","Distância até o campus (km)","CH do semestre-alvo (h/a)",
    "Redução de CH","Grupo atual","Classificação","Situação funcional","Vínculo com o campus",
    "Participa do alvo","Elegível no alvo","Associação"];
  const linhas = filtrados.map(d=>{
    const check = selecaoCheck("Selecionar "+d.nome,marcadosRodizio.has(d.id),marcar=>{
      if (marcar) marcadosRodizio.add(d.id); else marcadosRodizio.delete(d.id);
      mostrarDocentesRodizio();
    });
    const acao = botao("Editar associação",()=>abrirAssociacaoRodizio([d]));
    check.disabled = acao.disabled = !habilitado || !podeEditarRodizio(d);
    const cidade = cidadesPorId.get(d.cidade_id);
    return [check,d.nome,rotuloCidade(cidade),distanciaCidade(cidade),dados.alvo ? d.carga_alvo : null,
      rotuloReducao(dados.reducoes_por_docente?.[d.id]),rotuloGrupo(grupoDoDocente(d)),
      classesDoc[d.classificacao_efetiva],situacoesCadastrais[situacaoCadastral(d)],vinculosCadastrais[vinculoCadastral(d)],
      dados.alvo ? participaCadastro(d) ? "Sim" : "Não" : null,
      dados.alvo ? d.elegivel_alvo ? "Sim" : "Não" : null,acao];
  });
  $("docentes-rodizio").replaceChildren(linhas.length ? tabelaConsulta(colunas,linhas,[0,2,3,5,8,9,12]) : no("p","Nenhum docente corresponde aos filtros."));
}
function abrirAssociacaoRodizio(docentes) {
  if (!docentes.length || !dados.alvo || dados.alvo !== alvo) return;
  const campo = $("form-associacao-rodizio").elements.grupo_id;
  campo.replaceChildren(new Option("Escolha uma opção",""));
  if (docentes.some(grupoDoDocente)) campo.append(new Option("Remover associação","sem-grupo"));
  if (docentes.every(d=>d.elegivel_alvo)) campo.append(...opcoesGrupos());
  if (docentes.length === 1) campo.value = grupoDoDocente(docentes[0]) && docentes[0].elegivel_alvo ? grupoDoDocente(docentes[0]) : "";
  idsAssociacao = docentes.map(d=>d.id);
  $("escopo-associacao-rodizio").textContent = dados.alvo+" · "+(docentes.length === 1 ? docentes[0].nome : docentes.length+" docentes");
  $("editar-associacao-rodizio").showModal();
}
$("novo-grupo").addEventListener("click",()=>abrirGrupo());
$("form-grupo").addEventListener("submit",e=>{
  e.preventDefault();
  $("editar-grupo").close();
  previsualizar({tipo:"grupo_rodizio",id:grupoEmEdicao,
    campos:{nome:valor(e.currentTarget,"nome"),observacoes:valor(e.currentTarget,"observacoes") || null}});
});
$("form-associacao-rodizio").addEventListener("submit",e=>{
  e.preventDefault();
  const grupo = valor(e.currentTarget,"grupo_id");
  $("editar-associacao-rodizio").close();
  previsualizar({tipo:"atributos_prioridade",ids:idsAssociacao,campos:{grupo_id:grupo === "sem-grupo" ? null : grupo}});
});
$("gerenciar-rodizio-lote").addEventListener("click",()=>abrirAssociacaoRodizio(
  filtrarRodizio().filter(d=>marcadosRodizio.has(d.id) && podeEditarRodizio(d))
));
$("limpar-selecao-rodizio").addEventListener("click",()=>{marcadosRodizio.clear();mostrarDocentesRodizio();});
$("desfazer-associacao-rodizio").addEventListener("click",()=>$("desfazer").click());
$("pesquisa-rodizio").addEventListener("input",mostrarDocentesRodizio);
$("filtros-rodizio").addEventListener("input",mostrarDocentesRodizio);
$("filtros-rodizio").addEventListener("submit",e=>e.preventDefault());
$("filtros-rodizio").addEventListener("reset",()=>setTimeout(mostrarDocentesRodizio,0));

function mostrarAtributos() {
  const registros = dados.atributos_prioridade;
  const pendentes = $("somente-atributos-pendentes");
  const contagens = [
    ["Docentes participantes elegíveis",registros.length],
    ["Com cidade informada",registros.filter(r=>r.cidade_id).length],
    ["Com distância disponível",registros.filter(r=>r.distancia_km != null).length],
    ["Com situação de redução informada",registros.filter(r=>r.atributos.reducao != null).length],
    ["Com histórico apurável",registros.filter(r=>r.apurados > 0).length],
    ["Com atributos pendentes",botao(fmt(registros.filter(r=>r.pendencias.length).length),()=>{
      pendentes.checked = true;
      $("buscar-atributos").value = "";
      mostrarAtributos();
      $("titulo-atributos").focus();
    })]
  ];
  $("preenchimento-prioridades").replaceChildren(tabelaConsulta(contagens.map(([nome])=>nome),[contagens.map(([,n])=>n)],[1,2,3]));
  const busca = normal($("buscar-atributos").value.trim());
  const filtrados = registros.filter(r=>normal(r.nome).includes(busca) && (!pendentes.checked || r.pendencias.length));
  const totalMarcados = filtrados.filter(r=>marcadosPrioridade.has(r.id)).length;
  const todos = no("input");
  todos.type = "checkbox";
  todos.setAttribute("aria-label","Selecionar todos os docentes filtrados");
  todos.checked = totalMarcados > 0 && totalMarcados === filtrados.length;
  todos.indeterminate = totalMarcados > 0 && totalMarcados < filtrados.length;
  todos.addEventListener("change",()=>{
    for (const r of filtrados) todos.checked ? marcadosPrioridade.add(r.id) : marcadosPrioridade.delete(r.id);
    mostrarAtributos();
  });
  $("selecao-atributos").textContent = filtrados.length+" no filtro · "+marcadosPrioridade.size+" selecionado(s).";
  $("editar-atributos-lote").disabled = !marcadosPrioridade.size;
  const esquemas = Object.fromEntries(dados.opcoes_esquema);
  const colunas = [todos,"Docente","Residência fixa","Distância (km)","Redução de CH","Horas de redução","Grupo de rodízio",
    "CH a escalonar (h/a)","Semestres com aulas","Semestres apurados","CH crítica acumulada","CH total apurada","CH crítica (%)",
    "Média crítica por semestre apurado","Cobertura por semestre (%)","Cobertura por CH (%)","Último esquema semanal conhecido","Pendências"];
  const linhas = filtrados.map(r=>{
    const check = selecaoCheck("Selecionar "+r.nome,marcadosPrioridade.has(r.id),marcado=>{
      if (marcado) marcadosPrioridade.add(r.id); else marcadosPrioridade.delete(r.id);
      mostrarAtributos();
    });
    const acoes = no("div");
    acoes.append(no("div",r.nome));
    if (!somenteLeitura) acoes.append(botao("Editar",()=>abrirAtributos([r.id],r)));
    const cidade = cidadesPorId.get(r.cidade_id);
    const residencia = cidade ? rotuloCidade(cidade) : botao("Associar cidade",()=>{
      const d = dados.docentes.find(d=>d.id === r.id);
      abrirCadastroManual(false,d);
    });
    const esquema = r.ultimo_esquema;
    return [check,acoes,residencia,r.distancia_km,rotuloReducao(r.atributos.reducao),r.atributos.horas_reducao,
      rotuloGrupo(r.atributos.grupo_id),r.carga_alvo,r.com_aulas,r.apurados,r.criticos_total,r.ch_apurada,
      r.pct_carga_em_criticos,r.media_criticos,r.cobertura_semestres_pct,r.cobertura_carga_pct,
      esquema ? esquemas[esquema.esquema]+" ("+esquema.semestre+")" : null,r.pendencias.join(", ") || null];
  });
  $("tabela-atributos").replaceChildren(linhas.length ? tabelaConsulta(colunas,linhas,[0,2,3,4,5]) : no("p","Nenhum docente elegível corresponde aos filtros."));
}

function abrirAtributos(ids, registro) {
  idsEmEdicao = ids;
  const f = $("form-atributos");
  f.reset();
  $("escopo-atributos").textContent = dados.alvo+" · "+(registro?.nome || ids.length+" docente(s)");
  if (registro) {
    const a = registro.atributos;
    f.elements.reducao.value = a.reducao === true ? "sim" : a.reducao === false ? "nao" : "desconhecida";
    f.elements.horas_reducao.value = a.horas_reducao ?? "";
  }
  $("editar-atributos").showModal();
}
$("editar-atributos-lote").addEventListener("click",()=>abrirAtributos([...marcadosPrioridade]));
$("form-atributos").elements.horas_reducao.addEventListener("input",()=>{
  $("form-atributos").elements.usar_horas.checked = true;
});
$("form-atributos").addEventListener("submit",e=>{
  e.preventDefault();
  const f = e.currentTarget;
  const reducao = valor(f,"reducao");
  const campos = {};
  if (reducao) campos.reducao = reducao === "desconhecida" ? null : reducao === "sim";
  if (f.elements.usar_horas.checked) campos.horas_reducao = valor(f,"horas_reducao") ? f.elements.horas_reducao.valueAsNumber : null;
  $("editar-atributos").close();
  previsualizar({tipo:"atributos_prioridade",ids:idsEmEdicao,campos});
});
for (const id of ["buscar-atributos","somente-atributos-pendentes"]) {
  $(id).addEventListener("input",()=>{if (dados) mostrarAtributos();});
}
for (const b of document.querySelectorAll("[data-fechar]")) {
  b.addEventListener("click",()=>$(b.dataset.fechar).close());
}
function mostrarPreviaPrioridades(pedido,mudancas) {
  if (pedido.tipo === "atributos_prioridade" && Object.hasOwn(pedido.campos,"grupo_id")) {
    $("impacto").append(tabela(["Docente","Alteração","Grupo atual","Grupo de destino"],mudancas.map(m=>{
      const atual = m.antes?.grupo_id, destino = m.depois?.grupo_id;
      const acao = atual && destino ? "Transferência" : destino ? "Associação" : "Remoção";
      return [m.nome,acao,rotuloGrupo(atual) || "Sem grupo",rotuloGrupo(destino) || "Sem grupo"];
    })));
    return;
  }
  const rotular = registro => {
    if (!registro) return null;
    if (pedido.tipo === "grupo_rodizio") return [registro.nome,registro.observacoes].filter(Boolean).join(" · ");
    if (pedido.tipo === "atributos_prioridade") {
      return [ "Redução: "+rotuloReducao(registro.reducao),
        "Horas: "+fmt(registro.horas_reducao),"Grupo: "+fmt(rotuloGrupo(registro.grupo_id)) ].join(" · ");
    }
    return rotuloCidade(registro)+" · "+fmt(registro.distancia_km)+" km"+(registro.fonte ? " · "+registro.fonte : "");
  };
  $("impacto").append(tabela(["Registro","Antes","Depois"],mudancas.map(m=>[m.nome,rotular(m.antes),rotular(m.depois)])));
  const associados = mudancas[0]?.associados;
  if (associados?.length) $("impacto").append(no("p",associados.length+" docente(s) associado(s): "+associados.join(", ")));
}

carregar().catch(e => $("estado").textContent=e.message);
