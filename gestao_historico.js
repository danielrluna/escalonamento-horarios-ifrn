"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="token-local"]').content;
const fmt = v => v == null ? "—" : typeof v === "number" ? new Intl.NumberFormat("pt-BR", {maximumFractionDigits:2}).format(v) : v;
const normal = v => String(v ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase("pt-BR");
const valor = (form, campo) => String(form.elements.namedItem(campo).value).trim();
let dados, aba = "dashboard", edicao, ordem = "nome", sentido = 1, chavePrevia, pedidoPrevia, ocupada = false;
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
function selecionar(secao, forcar = false) {
  aba = secao;
  for (const id of ["dashboard","cadastro","validacao-historica","regras","transferencias","inconsistencias","pendencias-autoria","prioridades","importacoes","auditoria-pagina","diagnostico"]) $(id).hidden = id !== aba;
  $("historico-web").hidden = !["turma","docente"].includes(aba);
  for (const b of $("secoes").querySelectorAll("button")) b.setAttribute("aria-current", String(b.dataset.aba === aba));
  if (!$("historico-web").hidden && dados) {
    const url = "/historico?modo=" + aba + "&revisao=" + dados.revisao;
    if (forcar || $("visualizador").getAttribute("src") !== url) $("visualizador").src = url;
  }
}
function filt() {
  const termo = normal($("pesquisa").value.trim());
  return dados.docentes.filter(d => normal(d.nome).includes(termo)
    && (!$("situacao").value || d.situacao_validacao === $("situacao").value)
    && (!$("semestre").value || d.aparece.includes($("semestre").value))
    && (!$("pendencias").checked || d.situacao_validacao !== "confirmado"))
    .sort((a,b) => {
      const av = ordem === "primeiro" ? a.aparece[0] : ordem === "ultimo" ? a.aparece.at(-1) : a[ordem];
      const bv = ordem === "primeiro" ? b.aparece[0] : ordem === "ultimo" ? b.aparece.at(-1) : b[ordem];
      return sentido * (typeof av === "number" ? av - bv : String(av ?? "").localeCompare(String(bv ?? ""), "pt-BR"));
    });
}
function mostrarDocentes() {
  const filtrados = filt();
  const todos = no("input");
  todos.type = "checkbox";
  todos.setAttribute("aria-label","Selecionar todos os registros filtrados");
  const n = filtrados.filter(d => marcados.has(d.id)).length;
  todos.checked = n > 0 && n === filtrados.length;
  todos.indeterminate = n > 0 && n < filtrados.length;
  todos.addEventListener("change", () => {
    for (const d of filtrados) todos.checked ? marcados.add(d.id) : marcados.delete(d.id);
    mostrarDocentes();
  });
  $("selecao-status").textContent = filtrados.length + " docente(s) no filtro · " + marcados.size + " selecionado(s).";
  const cols = [["nome","Nome"],["classificacao_efetiva","Classificação"],["id","ID interno"],["primeiro","Primeiro registro"],["ultimo","Último registro"],
    ["ingresso","Ingresso"],["saida","Saída"],["situacao","Situação funcional"],
    ["situacao_validacao","Validação"],["inconsistencias","Inconsistências"],["semestres_observados","Semestres observados"],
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
    let entrada = d.ingresso, saida = d.saida, nome = d.nome, situacao = d.situacao;
    let categoria = classesDoc[d.classificacao_efetiva];
    let acao = botao("Editar", () => {edicao=d.id;mostrarDocentes();});
    if (edicao === d.id) {
      const campo = (v, rotulo) => {
        const c = no("input");
        c.value = v ?? "";
        c.setAttribute("aria-label",rotulo);
        return c;
      };
      nome = campo(d.nome,"Nome do docente");
      entrada = campo(d.ingresso,"Ingresso confirmado");
      saida = campo(d.saida,"Saída confirmada");
      situacao = campo(d.situacao,"Situação funcional");
      categoria = no("select");
      categoria.setAttribute("aria-label","Classificação docente");
      categoria.append(new Option("Automática",""),...Object.entries(classesDoc).map(([k,n])=>new Option(n,k)));
      categoria.value=d.classificacao ?? "";
      const idSADHI = campo(d.id_sadhi,"ID SADHI confirmado");
      const aliases = campo((d.aliases || []).join(", "),"Aliases exatos separados por vírgula");
      const evidencia = campo(d.evidencia,"Evidência cadastral");
      acao = no("div");
      const obs = campo(d.observacoes, "Observações");
      acao.append(idSADHI, aliases, evidencia, obs, botao("Prévia", () => previsualizar({
        tipo:"edicao", ids:[d.id],
        campos:{classificacao:categoria.value || null,nome:nome.value.trim(), ingresso:entrada.value.trim() || null,
          saida:saida.value.trim() || null,situacao:situacao.value.trim() || null,
          id_sadhi:idSADHI.value.trim() || null,aliases:aliases.value.split(",").map(v => v.trim()).filter(Boolean),
          evidencia:evidencia.value.trim() || null,observacoes:obs.value.trim() || null}
      })), botao("Cancelar edição", () => {edicao=undefined;mostrarDocentes();}));
    }
    return [check,nome,categoria,d.id,d.aparece[0],d.aparece.at(-1),entrada,saida,situacao,d.situacao_validacao,
      d.inconsistencias,d.semestres_observados,d.semestres_validados,d.semestres_confirmados,acao];
  });
  $("docentes").replaceChildren(tabela([todos,...cabecalho,"Editar"],linhas));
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
        ...categorias.map(k=>s.criticos?.[k]),s.criticos_total,status[s.situacao]+" · "+s.motivo];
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
  $("pesquisa").value = d.nome;
  $("situacao").value = "";
  $("semestre").value = "";
  $("pendencias").checked = false;
  mostrarDocentes();
  selecionar("cadastro");
}
function mostrarIdentidades(estado, participa) {
  const {form} = estado;
  const linhas = [...dados.docentes.filter(d=>d.identidade_docente.situacao !== "generico"),
    ...dados.genericos_historicos];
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
    const grade = tabela([cabecalhoSelecao(estado,"Marcar todos os docentes filtrados"),"Docente","Situação","Semestres com atuação confirmada",...semestres],
      filtrados.map(({d,status,confirmados,estados})=>[checkboxDoLote(estado,d),d.nome,statusPeriodo[status],
        confirmados,...estados.map(s=>estadosMatriz[s])]));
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
  opcoes(form.elements.fonte,{"":"Selecione",...Object.fromEntries(dados.fontes_validacao)},"");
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
    tabela(["Docente","Semestre","Dias com aulas","Carga por dia (h/a)","Esquema inferido","Esquema utilizado","Situação","Ação"],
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
      })) : no("p","Nenhuma grade corresponde aos filtros."));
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
  opcoes(form.elements.fonte,{"":"Selecione",...Object.fromEntries(dados.fontes_validacao)},"");
  const participante = dados.alvo ? "Participantes de "+dados.alvo : "Participantes atuais";
  opcoes(form.elements.participacao,{"":"Todos",atual:participante,historico:"Somente históricos"},"");
  const busca = normal(form.elements.busca.value.trim()), participacao = form.elements.participacao.value;
  const temHistorico = d=>d.aparece?.length || central.atribuicoes_corrigidas[d.id] || central.destinos_pendentes[d.id];
  const participa = d=>!participacao || (participacao === "atual" ?
    d.participa_alvo : !d.participa_alvo && temHistorico(d));
  const visivel = d=>normal(d.nome).includes(busca) && participa(d);
  if (etapa === "identidade") mostrarIdentidades(estado,participa);
  else {
    const docentes = dados.docentes.filter(d=>!["generico","desconhecida"].includes(d.classificacao_efetiva) &&
      (d.participa_alvo || temHistorico(d)));
    mostrarPeriodos(estado,docentes.filter(visivel),semestres);
    janelaValidacao(estado,semestres);
    form.elements.marcar.disabled = !estado.filtrados.length;
  }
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
  const abrir = secao => ()=>selecionar(secao);
  const validar = etapa => ()=>abrirValidacao(etapa,"");
  const acoes = {identidade:"Revisar identidade",periodos:"Revisar atuação",esquemas:"Revisar esquema",
    diagnostico:"Conferir sobreposições e faixas"};
  $("atalhos-acervo").replaceChildren(...[
    ["Ver grades por turma","turma"],["Ver grades por docente","docente"],
    ["Cadastro de docentes","cadastro"],["Validação histórica","validacao-historica"],
    ["Inconsistências","inconsistencias"]
  ].map(([nome,secao])=>botao(nome,abrir(secao))));
  const base = grupoIndicadores("Acervo",[
    ["Semestres importados",importados.length,null,abrir("importacoes")],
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
      ["Aulas com atribuições incompatíveis com o período de atuação",a.fora_periodo,"Casos ainda incompatíveis na visão corrigida.",()=>abrirOcorrencias("pendente")],
      ["Correções realizadas",a.aulas_corrigidas,"Aulas alcançadas pelas regras de correção vigentes.",abrir("regras")],
      ["Inconsistências identificadas",a.inconsistencias,null,()=>abrirOcorrencias("todas")],
      ["Inconsistências resolvidas",a.resolvidas,null,()=>abrirOcorrencias("resolvida")],
      ["Inconsistências pendentes",a.pendentes,null,()=>abrirOcorrencias("pendente")],
    ]));
  $("fonte-alvo").textContent = dados.alvo ?
    fmt(dados.ofertas_alvo.carga)+" h/a a alocar · "+fmt(dados.ofertas_alvo.ambiguas.length)+" nomes ambíguos nas ofertas." :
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
      for (const etapa of r.acoes) {
        links.append(botao(acoes[etapa],()=>etapa === "diagnostico" ? abrirDiagnostico(r.nome) : abrirValidacao(etapa,r.nome)));
      }
      if (!r.acoes.length && !r.historico) links.append(no("span","Sem registros na janela do acervo"));
      if (r.criticos_total == null) {
        const detalhe = no("details");
        detalhe.append(no("summary","Ver semestres e cobertura"),detalheRanking(r));
        links.append(detalhe);
      }
      return [r.nome,r.pendencia,r.apurados,r.criticos_total,links];
    })) : no("p","Nenhuma pendência ou resultado zero para exibir."));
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
  $("alvo").disabled = !dados.opcoes_alvo.length;
  $("alvo").replaceChildren(...dados.opcoes_alvo.map(s=>new Option(s)));
  $("alvo").value = dados.alvo;
  const semestre = $("semestre").value;
  $("semestre").replaceChildren(new Option("Todos",""),...Object.keys(dados.controle).map(s => new Option(s)));
  $("semestre").value = semestre;
  mostrarDocentes();
  mostrarValidacao();
  mostrarElegibilidade();
  mostrarRegras();
  preencherTransferencia();
  mostrarOcorrencias();
  mostrarPendenciasAutoria();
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
  if (ocupada) return;
  ocupada = true;
  $("estado").textContent = "Calculando prévia…";
  try {
    const r = await api("/api/previa",{...pedido,alvo});
    chavePrevia = r.chave;
    pedidoPrevia = pedido;
    $("conflitos").replaceChildren();
    $("transferencia-avisos").replaceChildren();
    $("confirmar-previa").hidden = false;
    $("impacto").replaceChildren(no("p",r.operacao));
    if (r.lote_validacao) $("impacto").append(resumoLote(r.lote_validacao,r.aulas,false));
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
  if (ocupada) return;
  ocupada = true;
  $("estado").textContent = "Salvando e atualizando o histórico…";
  try {
    await api(path,body);
    edicao = undefined;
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
  const op={tipo:"lote",ids:[...marcados],campos,periodo};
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
function abrirCadastroManual(destino) {
  cadastroDestino = destino;
  $("form-novo-docente").reset();
  $("cadastro-manual").showModal();
}
$("novo-docente").addEventListener("click", () => abrirCadastroManual(false));
$("novo-destino").addEventListener("click", () => abrirCadastroManual(true));
$("cancelar-novo-docente").addEventListener("click", () => $("cadastro-manual").close());
$("form-novo-docente").addEventListener("submit", e => {
  e.preventDefault();
  const f=e.currentTarget;
  const campos=["nome","id_sadhi","ingresso","saida","situacao","observacoes","evidencia"];
  const docente=Object.fromEntries(campos.map(k => [k,valor(f,k) || null]));
  docente.aliases=valor(f,"aliases").split(",").map(v=>v.trim()).filter(Boolean);
  $("cadastro-manual").close();
  previsualizar({tipo:"novo_docente",docente});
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
for (const id of ["pesquisa","situacao","semestre","pendencias"]) $(id).addEventListener("input",mostrarDocentes);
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
for (const b of $("secoes").querySelectorAll("button")) b.addEventListener("click",()=>selecionar(b.dataset.aba));
$("alvo").addEventListener("change",()=>{
  alvo=$("alvo").value;
  sessionStorage.setItem("semestre-alvo-ifrn",alvo);
  carregar().catch(e=>$("estado").textContent=e.message);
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
carregar().catch(e => $("estado").textContent=e.message);
