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
  if (!resposta.ok) throw Object.assign(new Error(json.erro || "Falha na operação."), json);
  return json;
}
function selecionar(secao, forcar = false) {
  aba = secao;
  for (const id of ["dashboard","cadastro","validacao-historica","regras","transferencias","inconsistencias","importacoes","auditoria-pagina"]) $(id).hidden = id !== aba;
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
  const cols = [["nome","Nome"],["categoria_alvo","Classificação"],["carga_alvo","h/a no alvo"],["elegivel_alvo","Elegível no alvo"],["id","ID interno"],["primeiro","Primeiro registro"],["ultimo","Último registro"],
    ["ingresso","Ingresso"],["saida","Saída"],["situacao","Situação funcional"],
    ["situacao_validacao","Validação"],["inconsistencias","Inconsistências"],["semestres_observados","Semestres observados"],
    ["semestres_validados","Semestres validados"],["semestres_confirmados","Atuação confirmada"]];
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
    let categoria = categoriasDoc[d.categoria_alvo], elegibilidade = d.elegivel_alvo ? "Sim" : "Não";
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
      elegibilidade=no("select");
      elegibilidade.setAttribute("aria-label","Elegibilidade neste alvo");
      elegibilidade.append(new Option("Automática","auto"),new Option("Incluir","sim"),new Option("Excluir","nao"));
      elegibilidade.value=d.ajuste_alvo == null ? "auto" : d.ajuste_alvo ? "sim" : "nao";
      const idSADHI = campo(d.id_sadhi,"ID SADHI confirmado");
      const aliases = campo((d.aliases || []).join(", "),"Aliases exatos separados por vírgula");
      const evidencia = campo(d.evidencia,"Evidência cadastral");
      acao = no("div");
      const obs = campo(d.observacoes, "Observações");
      const elegivel = no("select");
      elegivel.setAttribute("aria-label", "Elegível ao escalonamento atual");
      elegivel.append(new Option("Elegibilidade desconhecida",""),new Option("Elegível","sim"),
        new Option("Não elegível","nao"));
      elegivel.value = d.elegivel_escalonamento == null ? "" : d.elegivel_escalonamento ? "sim" : "nao";
      acao.append(idSADHI, aliases, evidencia, obs, elegivel, botao("Prévia", () => previsualizar({
        tipo:"edicao", ids:[d.id], ajuste_alvo:elegibilidade.value === "auto" ? null : elegibilidade.value === "sim",
        campos:{classificacao:categoria.value || null,nome:nome.value.trim(), ingresso:entrada.value.trim() || null,
          saida:saida.value.trim() || null,situacao:situacao.value.trim() || null,
          id_sadhi:idSADHI.value.trim() || null,aliases:aliases.value.split(",").map(v => v.trim()).filter(Boolean),
          evidencia:evidencia.value.trim() || null,observacoes:obs.value.trim() || null,
          elegivel_escalonamento:elegivel.value ? elegivel.value==="sim" : null}
      })), botao("Cancelar edição", () => {edicao=undefined;mostrarDocentes();}));
    }
    return [check,nome,categoria,d.carga_alvo,elegibilidade,d.id,d.aparece[0],d.aparece.at(-1),entrada,saida,situacao,d.situacao_validacao,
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
  return dados.inconsistencias.filter(r => {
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
  tab.setAttribute("aria-label","Atribuições com inconsistências temporais");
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
    const valores = [...new Set(dados.inconsistencias.map(r => valorOc(r,campo)))].sort(
      (a,b)=>compararTexto(labelOc(campo,a),labelOc(campo,b)));
    const ativos = revisaoOc.filtros.get(campo);
    painel.append(listaFiltro(valores,ativos,v=>labelOc(campo,v),nome));
    if (campo === "faixa") {
      const extra = no("div");
      extra.className = "controles-faixa";
      const dias = diasEmOrdem.filter(d => dados.inconsistencias.some(r => r.dia === d));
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
  revisaoOc.fonte = dados.inconsistencias;
}
function mostrarOcorrencias() {
  if (!dados) return;
  if (revisaoOc.fonte !== dados.inconsistencias) criarTabelaOcorrencias();
  const {linhas,paginas,exibidas} = janelaOcorrencias();
  const todas = dados.inconsistencias.length;
  const resolvidas = dados.inconsistencias.filter(r=>r.revisao_temporal==="resolvida").length;
  const textos = {pendente:`Pendentes (${todas-resolvidas})`,resolvida:`Resolvidas (${resolvidas})`,todas:`Todas (${todas})`};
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
  const validas = new Set(dados.inconsistencias.map(r=>r.chave_atribuicao));
  for (const chave of atribuicoesMarcadas) if (!validas.has(chave)) atribuicoesMarcadas.delete(chave);
  const fora = atribuicoesMarcadas.size - selecionadas;
  const check = $("selecionar-pagina-cabecalho");
  check.checked = naPagina > 0 && naPagina === exibidas.length;
  check.indeterminate = naPagina > 0 && naPagina < exibidas.length;
  check.disabled = !exibidas.length;
  $("contagem-ocorrencias").textContent = linhas.length + " de " + todas + " registros.";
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
    aviso.textContent = "Nenhuma inconsistência corresponde à seleção.";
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
    selecaoExata.length + " atribuição(ões) exata(s) selecionada(s) na tabela de inconsistências." :
    "Sem atribuições avulsas selecionadas.";
  $("limpar-atribuicoes").hidden = !selecaoExata.length;
}
function preencherTransferencia() {
  const f = $("transferir");
  const origem = f.elements.origem.value;
  const destino = f.elements.destino.value;
  f.elements.origem.replaceChildren(new Option("Selecione",""),...dados.nomes_sadhi.map(n => new Option(n)));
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
const categoriasDoc = {...classesDoc,real_com_participacao:"Real com participação",real_sem_participacao:"Real sem participação"};
let alvo = sessionStorage.getItem("semestre-alvo-ifrn") || "2027.1";
const candidatosMarcados = new Set();
const rankingCols = [
  ["nome","Nome"],["ativos","Semestres ativos"],["apurados","Semestres apurados"],
  ["chegada_antecipada","Chegadas antecipadas"],["saida_tardia","Saídas tardias"],["saida_noturna","Saídas noturnas"],
  ["criticos_total","Total crítico"],["media_criticos","Média por semestre"],
  ["pct_carga_em_criticos","Carga em horários críticos (%)"],["cobertura_pct","Cobertura histórica (%)"]
];
let colunaRanking = "criticos_total", ordemRanking = -1;

function montarRanking() {
  const cabecalho = rankingCols.map(([k,nome]) => botao(nome, () => {
    ordemRanking = colunaRanking === k ? -ordemRanking : 1;
    colunaRanking = k;
    mostrarRanking();
  }));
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
    for (const [k] of rankingCols) tr.insertCell().textContent = fmt(r[k]);
  }
  if (!linhas.length) {
    const td = corpo.insertRow().insertCell();
    td.colSpan = rankingCols.length;
    td.textContent = dados.ranking.length ? "Nenhum registro corresponde ao filtro."
      : "Nenhum docente elegível possui horários críticos apuráveis neste alvo.";
  }
}
function mostrarCandidatos() {
  const ids = new Set(candidatosExibidos.map(d=>d.id));
  for (const id of candidatosMarcados) if (!ids.has(id)) candidatosMarcados.delete(id);
  $("confirmar-candidatos").disabled = !candidatosMarcados.size;
  $("confirmar-candidatos").textContent = "Prévia da confirmação ("+candidatosMarcados.size+")";
  $("selecionar-candidatos").disabled = !candidatosExibidos.length;
  $("candidatos").replaceChildren(tabela(["Selecionar","Nome exato","ID SADHI candidato","Evidência"],
    candidatosExibidos.map(d=>{
      const check = no("input");
      check.type="checkbox";
      check.checked=candidatosMarcados.has(d.id);
      check.setAttribute("aria-label","Confirmar identidade de "+d.nome);
      check.addEventListener("change",()=>{
        if (check.checked) candidatosMarcados.add(d.id); else candidatosMarcados.delete(d.id);
        mostrarCandidatos();
      });
      return [check,d.nome,d.id_sadhi,d.fontes.join(" · ")];
    })));
}
const estadosMatriz = {atuacao:"Atuação confirmada",fora:"Fora do período de atuação",
  afastamento:"Afastamento",pendente:"Pendente de validação",conflito:"Informação conflitante"};
const esquemasConfirmaveis = {"segunda-quarta":"Segunda–quarta","quarta-sexta":"Quarta–sexta",
  outro:"Outro esquema",indefinido:"Indefinido"};
const situacoesCentral = {confirmado:"Confirmado",pendente:"Pendente",conflito:"Conflitante"};
let etapaValidacao = "identidade";
const selecaoValidacao = new Map();
let registrosValidacao = [];
let candidatosExibidos = [];

function abrirValidacao(etapa) {
  if (etapa !== etapaValidacao) {
    selecaoValidacao.clear();
    candidatosMarcados.clear();
    $("situacao-central").value = "";
    $("validar-lote").elements.evidencia.value = "";
  }
  etapaValidacao = etapa;
  selecionar("validacao-historica");
  if (dados) mostrarValidacao();
}
function statusMatriz(d, s) {
  if ((d.ingresso && s < d.ingresso) || (d.saida && s > d.saida)) return "fora";
  return d.validacao_por_semestre?.[s]?.valor ??
    (d.periodos.some(p=>p.inicio <= s && (!p.fim || s <= p.fim)) ? "atuacao" : "pendente");
}
function checkboxValidacao(chave, descricao, bloqueado = false) {
  const check = no("input");
  check.type = "checkbox";
  check.checked = selecaoValidacao.has(chave);
  check.disabled = bloqueado;
  check.setAttribute("aria-label",descricao);
  check.addEventListener("change",()=>{
    if (check.checked) selecaoValidacao.set(chave,true);
    else selecaoValidacao.delete(chave);
    atualizarSelecaoValidacao();
  });
  return check;
}
function atualizarSelecaoValidacao() {
  $("selecao-validacao").textContent = fmt(selecaoValidacao.size)+" selecionados";
}
function mostrarValidacao() {
  const etapa = etapaValidacao;
  const s = Object.keys(dados.controle);
  const form = $("validar-lote");
  const busca = normal($("buscar-validacao").value.trim());
  const filtro = $("situacao-central").value;
  const visivel = (nome, estado) => normal(nome).includes(busca) && (!filtro || filtro === estado);
  const central = dados.validacao_historica;
  const historicos = dados.docentes.filter(d=>(d.aparece.length || central.atribuicoes_corrigidas[d.id]) &&
    !["generico","desconhecida"].includes(d.classificacao_efetiva));
  const contagem = {confirmado:0,pendente:0,conflito:0};
  const conta = k => {contagem[k]++; return k;};
  $("validar-identidade").hidden = etapa !== "identidade";
  form.hidden = etapa === "identidade";
  for (const b of $("etapas-validacao").querySelectorAll("button")) {
    b.setAttribute("aria-current",String(b.dataset.etapa === etapa));
  }
  registrosValidacao = [];
  if (etapa === "identidade") {
    const escopoIdentidades = new Set(historicos.map(d=>d.id));
    const estados = dados.docentes.filter(d=>escopoIdentidades.has(d.id) || d.candidato_identidade || d.conflito_identidade || d.confirmacao_identidade)
      .map(d=>[d,conta(d.conflito_identidade ? "conflito" :
      d.id_sadhi || d.confirmacao_identidade ? "confirmado" : "pendente")]);
    const exibidos = estados.filter(([d,estado])=>visivel(d.nome,estado));
    candidatosExibidos = exibidos.filter(([d])=>d.candidato_identidade).map(([d])=>d.candidato_identidade);
    mostrarCandidatos();
    $("identidades-status").replaceChildren(tabela(["Docente","Situação","Evidência ou pendência","Cadastro"],
      exibidos.filter(([d])=>!d.candidato_identidade).map(([d,estado])=>[d.nome,situacoesCentral[estado],
        d.conflito_identidade || d.confirmacao_identidade?.fontes.join(" · ") || d.id_sadhi || "Sem candidato inequívoco",
        botao("Consultar cadastro",()=>{
          $("pesquisa").value=d.nome;mostrarDocentes();selecionar("cadastro");
        })])));
  } else {
    const opcoes = etapa === "periodos" ? estadosMatriz : etapa === "esquemas" ? esquemasConfirmaveis :
      {auto:"Confirmar critério automático",sim:"Manter participante elegível",nao:"Excluir do semestre-alvo"};
    const ultimoValor = form.elements.valor.value;
    form.elements.valor.replaceChildren(...Object.entries(opcoes).map(([k,n])=>new Option(n,k)));
    if (ultimoValor in opcoes) form.elements.valor.value = ultimoValor;
    const temporal = etapa === "periodos", elegibilidade = etapa === "elegibilidade";
    $("intervalo-validacao").hidden = !temporal;
    $("campo-evidencia-validacao").hidden = elegibilidade;
    form.elements.evidencia.required = !elegibilidade;
    $("orientacao-validacao").textContent = temporal ?
      "Marque docentes para aplicar o intervalo ou marque células específicas. Os contadores referem-se às células da matriz." :
      elegibilidade ? "A revisão se aplica a "+dados.alvo+". A inclusão exige participação nas disciplinas do semestre." :
      "Confira a carga por dia. A grade permite inferir um esquema de aulas; ela não registra preferências declaradas.";
    for (const [campo,padrao] of [["desde",s[0]],["ate",s.at(-1)]]) {
      const anterior = form.elements[campo].value;
      form.elements[campo].replaceChildren(...s.map(v=>new Option(v)));
      form.elements[campo].value = s.includes(anterior) ? anterior : padrao;
    }
    let colunas, linhas;
    if (temporal) {
      colunas = ["Selecionar docente","Docente","Primeira aparição","Última aparição","Atuação confirmada",
        "Atribuições de origem","Recebidas por correção","Inconsistências","Situação","Elegível no alvo",...s];
      linhas = historicos.flatMap(d=>{
        const estados = s.map(v=>statusMatriz(d,v));
        const tipos = estados.map(v=>conta(v === "conflito" ? "conflito" : v === "pendente" ? "pendente" : "confirmado"));
        if (!normal(d.nome).includes(busca) || filtro && !tipos.includes(filtro)) return [];
        registrosValidacao.push(d.id,...s.filter((_,i)=>!filtro || tipos[i] === filtro).map(v=>d.id+"|"+v));
        const celulas = s.map((v,i)=>{
          const rotulo = estadosMatriz[estados[i]], label = no("label",rotulo);
          label.prepend(checkboxValidacao(d.id+"|"+v,d.nome+" · "+v+" · "+rotulo,Boolean(filtro && tipos[i] !== filtro)));
          return label;
        });
        return [[checkboxValidacao(d.id,d.nome+" no intervalo",Boolean(filtro)),d.nome,d.aparece[0],d.aparece.at(-1),
          s.filter((_,i)=>estados[i]==="atuacao").join(", "),central.atribuicoes[d.id] || 0,
          central.atribuicoes_corrigidas[d.id] || 0, central.inconsistencias[d.id] || 0, tipos.includes("conflito") ? "Conflitante" :
            tipos.includes("pendente") ? "Com pendências" : "Revisado",d.elegivel_alvo?"Sim":"Não",...celulas]];
      });
    } else if (elegibilidade) {
      colunas = ["Selecionar","Docente","Classificação","Carga do alvo (h/a)","Ajuste","Elegível","Situação"];
      linhas = dados.docentes.filter(d=>d.participa_alvo || d.aparece.length).flatMap(d=>{
        const estado = conta(d.participa_alvo && d.classificacao_efetiva !== "real" ? "conflito" :
          !d.participa_alvo || Object.hasOwn(d.elegibilidade_por_semestre || {},dados.alvo) ? "confirmado" : "pendente");
        if (!visivel(d.nome,estado)) return [];
        const bloqueado = !d.participa_alvo || d.classificacao_efetiva !== "real";
        if (!bloqueado) registrosValidacao.push(d.id);
        return [[checkboxValidacao(d.id,d.nome,bloqueado),d.nome,classesDoc[d.classificacao_efetiva],d.carga_alvo,
          d.ajuste_alvo == null?"Automático":d.ajuste_alvo?"Incluir":"Excluir",d.elegivel_alvo?"Sim":"Não",situacoesCentral[estado]]];
      });
      for (const d of dados.ofertas_alvo.ambiguas) {
        conta("conflito");
        if (visivel(d.nome,"conflito")) linhas.push(["—",d.nome,d.motivo,d.horas_aula,"—","Não","Conflitante"]);
      }
    } else {
      colunas = ["Selecionar","Docente","Semestre","Carga por dia (h/a)","Esquema","Origem da classificação"];
      linhas = central.esquemas.flatMap(g=>{
        const estado = conta(!g.id ? "conflito" : g.status_esquema==="confirmado" ? "confirmado" : "pendente");
        if (!visivel(g.docente,estado)) return [];
        const chave = g.id+"|"+g.semestre;
        if (g.id) registrosValidacao.push(chave);
        const dias = Object.entries(g.carga_por_dia).sort(([a],[b])=>diasEmOrdem.indexOf(a)-diasEmOrdem.indexOf(b));
        return [[checkboxValidacao(chave,g.docente+" · "+g.semestre,!g.id),g.docente,g.semestre,
          dias.map(([d,c])=>d+": "+c).join(" · "),esquemasConfirmaveis[g.esquema] || "Indefinido",
          !g.id ? "Identidade conflitante" : g.status_esquema==="candidato" ?
            "Candidato: "+g.esquemas_candidatos.map(v=>esquemasConfirmaveis[v]).join(" / ") :
            {confirmado:"Confirmado",inferido:"Inferido",indefinido:"Indefinido"}[g.status_esquema]]];
      });
    }
    $("tabela-validacao").replaceChildren(tabela(colunas,linhas));
    const disponiveis = new Set(registrosValidacao.filter(k=>!temporal || !filtro || k.includes("|")));
    for (const k of selecaoValidacao.keys()) if (!disponiveis.has(k)) selecaoValidacao.delete(k);
    atualizarSelecaoValidacao();
  }
  $("resumo-validacao").textContent = Object.entries(contagem)
    .map(([k,v])=>situacoesCentral[k]+": "+fmt(v)).join(" · ");
  $("desfazer-validacao").disabled = !dados.desfazivel;
}

function grupoIndicadores(titulo, itens) {
  const secao = no("section");
  secao.className = "grupo-indicadores";
  const dl = no("dl");
  dl.className = "grid metrics";
  for (const [nome,valor,nota,denom,etapa] of itens) {
    const card=no("div");
    card.className="card";
    const titulo = no("dt");
    titulo.append(etapa ? botao(nome,()=>etapa === "inconsistencias" ? selecionar(etapa) : abrirValidacao(etapa)) : no("span",nome));
    card.append(titulo,no("dd",valor));
    if (denom) {
      const barra = no("meter");
      barra.max = denom;
      barra.value = valor;
      barra.setAttribute("aria-label",nome + ": " + fmt(valor) + " de " + fmt(denom));
      const espaco = no("dd");
      espaco.className="formula";
      espaco.append(barra);
      card.append(espaco);
    }
    if (nota) {
      const p=no("dd",nota); p.className="formula"; card.append(p);
    }
    dl.append(card);
  }
  secao.append(no("h3",titulo),dl);
  return secao;
}
function mostrarPainel() {
  const semestres = Object.entries(dados.controle);
  const soma = (campo) => semestres.reduce((n,[,c]) => n + (c[campo] || 0),0);
  const total = soma("aulas_validadas");
  const q = dados.qualidade, e = dados.elegibilidade;
  const ic = dados.coberturas[3], res = dados.coberturas[4];
  const validadas = soma("grades_validadas"), identificadas = soma("capturadas");
  const pct = (n,d) => d ? fmt(100*n/d)+"%" : "—";
  $("fonte-alvo").textContent = dados.ofertas_alvo.docentes ?
    fmt(dados.ofertas_alvo.docentes)+" docentes nas disciplinas já importadas · "+fmt(dados.ofertas_alvo.carga)+
      " h/a a alocar · "+fmt(dados.ofertas_alvo.ambiguas.length)+" nomes ambíguos." :
    "O semestre selecionado não tem disciplinas importadas no banco de ofertas.";
  const base = grupoIndicadores("Base histórica",[
    ["Semestres coletados",semestres.filter(([,c])=>c.paginas_brutas>0).length,"Páginas oficiais arquivadas.",semestres.length],
    ["Semestres com validação",semestres.filter(([,c])=>c.grades_validadas>0).length,
      "Com pelo menos uma turma validada.",semestres.length],
    ["Semestres validados no acervo",semestres.filter(([,c])=>c.capturadas>0 && c.grades_validadas===c.capturadas
        && !c.pendencias_validacao).length,
      "Todas as turmas identificadas foram validadas. A coleta ainda pode ter turmas faltantes.",semestres.length],
    ["Aulas oficiais preservadas",total,"Posições alocadas por turma."],
    ["Completude das grades importadas",validadas,fmt(validadas)+" de "+fmt(identificadas)+" turmas identificadas e validadas.",identificadas],
  ]);
  base.append(tabela(["Semestre","Turmas identificadas","Turmas validadas","Carga oficial (h/a)"],
    semestres.map(([s,c])=>[s,c.capturadas,c.grades_validadas,c.aulas_validadas])));
  $("indicadores").replaceChildren(base,
    grupoIndicadores("Qualidade dos dados",[
      ["Atribuições com identidade confirmada",q.identificadas,"Evidência de identidade; rótulos e IDs internos isolados não bastam.",total-q.genericas,"identidade"],
      ["Atribuições temporalmente validadas",q.validadas,"Período de atuação confirmado, sem exigir esquema apurável.",total-q.genericas,"periodos"],
      ["Atribuições pendentes de validação",q.pendentes,"Não classificadas como válidas; podem incluir autoria desconhecida.",total-q.genericas,"periodos"],
      ["Cobertura dos esquemas semanais",dados.cobertura_esquemas.numerador,
        "Horários distintos apuráveis entre os temporalmente validados.",dados.cobertura_esquemas.denominador,"esquemas"],
      ["Atribuições genéricas",q.genericas,"Preservadas nas turmas e excluídas da elegibilidade."],
      ["Autoria desconhecida",q.desconhecidas,"Atribuições sem autoria na visão corrigida."],
    ]),
    grupoIndicadores("Inconsistências e correções",[
      ["Inconsistências temporais conhecidas",ic.numerador,fmt(ic.numerador)+"/"+fmt(total)+" da base oficial ("+
        pct(ic.numerador,total)+"); "+fmt(ic.numerador)+"/"+fmt(ic.denominador)+" das originais classificadas ("+
        pct(ic.numerador,ic.denominador)+")."],
      ["Inconsistências resolvidas",res.numerador,"Destino temporalmente validado.",res.denominador],
      ["Inconsistências pendentes",res.denominador-res.numerador,"Inconsistências temporais conhecidas ainda sem resolução.",null,"inconsistencias"],
      ["Pares de regras conflitantes",dados.conflitos_regras.length,"Contagem de pares de regras, em vez de aulas."],
      ["Taxa de resolução",pct(res.numerador,res.denominador),fmt(res.numerador)+"/"+fmt(res.denominador)+" inconsistências conhecidas."],
    ]),
    grupoIndicadores("Elegibilidade ao escalonamento · "+dados.alvo,[
      ["Participantes nas disciplinas",e.participantes,"Docentes com carga positiva no banco do semestre-alvo."],
      ["Elegíveis após ajustes",e.elegiveis,"Docentes reais participantes após revisão da elegibilidade.",null,"elegibilidade"],
      ["Com histórico disponível",e.com_historico,"Entre os elegíveis, antes do semestre-alvo.",e.elegiveis],
      ["Com histórico validado",e.validados,"Entre os elegíveis, com atuação confirmada.",e.elegiveis,"periodos"],
      ["Com esquema apurável",e.esquema_apuravel,"Entre os elegíveis, com carga crítica calculável.",e.elegiveis,"esquemas"],
      ["Com horários críticos",e.criticos,"Pelo menos uma ocorrência apurada.",e.esquema_apuravel],
      ["Com histórico insuficiente",e.insuficientes,"Sem índice crítico calculável.",e.elegiveis,"periodos"],
    ]));
  mostrarRanking();
  $("ranking-insuficientes").replaceChildren(tabela(
    ["Docente","Semestres com histórico","Semestres validados","Esquemas na carga validada","Pendência"],
    dados.insuficientes.map(r=>[r.nome,r.historico,r.validados,Object.entries(r.status_esquemas)
      .map(([k,v])=>k+": "+v).join(", ")||"—",r.pendencia])));
  $("funil").replaceChildren(tabela(["Etapa","Docentes","h/a distintas","Docentes excluídos na etapa","h/a excluídas na etapa"],
    dados.funil.map(f=>[f.etapa,f.docentes,f.horas,f.docentes_excluidos,f.horas_excluidas])));
  $("controle").replaceChildren(tabela(["Semestre","Páginas brutas","Turmas validadas","Aulas","Com temporalidade validada","Pendências"],
    semestres.map(([s,c])=>[s,c.paginas_brutas,c.grades_validadas,c.aulas_validadas,c.validacao_temporal?.validada ?? 0,c.pendencias_validacao])));
  $("auditoria").replaceChildren(tabela(["Revisão","Data (UTC)","Operação","Valores gravados"],
    dados.auditoria.map(r=>[r.id,r.criada_em,r.operacao,(() => {
      const link = no("a","Ver JSON");link.href="/api/auditoria/"+r.id;link.target="_blank";link.rel="noopener";return link;
    })()])));
  $("desfazer").disabled = !dados.desfazivel;
}
async function carregar() {
  dados = await api("/api/estado?alvo="+encodeURIComponent(alvo));
  $("alvo").replaceChildren(...dados.opcoes_alvo.map(s=>new Option(s)));
  $("alvo").value = dados.alvo;
  const semestre = $("semestre").value;
  $("semestre").replaceChildren(new Option("Todos",""),...Object.keys(dados.controle).map(s => new Option(s)));
  $("semestre").value = semestre;
  mostrarDocentes();
  mostrarValidacao();
  mostrarRegras();
  preencherTransferencia();
  mostrarOcorrencias();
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
    $("impacto").replaceChildren(no("p",r.operacao),
      tabela(["Indicador","Impacto"],[
        ["Aulas afetadas",r.aulas],["Semestres com aulas afetadas",r.semestres.join(", ") || "Nenhum nas capturas atuais"],
        ["Atribuições validadas, antes → depois",r.validas_antes + " → " + r.validas_depois],
        ["Críticos apuráveis, antes → depois",fmt(r.criticos_antes) + " → " + fmt(r.criticos_depois)]
      ]),
      no("p","A prévia usa as capturas locais atuais. Regras gravadas também serão aplicadas às capturas futuras."));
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
    if (aba === "validacao-historica") {
      selecaoValidacao.clear();
      candidatosMarcados.clear();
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
  const classe=valor(f,"classificacao"), ajuste=valor(f,"ajuste_alvo");
  if (classe) campos.classificacao=classe;
  const op={tipo:"lote",ids:[...marcados],campos,periodo};
  if (ajuste) op.ajuste_alvo=ajuste==="auto" ? null : ajuste==="sim";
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
  const elegivel=valor(f,"elegivel_escalonamento");
  docente.elegivel_escalonamento=elegivel ? elegivel==="sim" : null;
  $("cadastro-manual").close();
  previsualizar({tipo:"novo_docente",docente});
});
$("transferir-selecao").addEventListener("click", () => {
  const linhas=filtrarOcorrencias().filter(r=>atribuicoesMarcadas.has(r.chave_atribuicao));
  const origens=new Set(linhas.map(r=>r.docente_original));
  if (origens.size!==1) {
    $("estado").textContent="Selecione atribuições de um único docente de origem.";
    return;
  }
  selecaoExata=linhas.map(r=>r.chave_atribuicao);
  const f=$("transferir"), semestres=linhas.map(r=>r.semestre).sort();
  f.elements.origem.value=linhas[0].docente_original;
  f.elements.semestre_inicio.value=semestres[0];
  f.elements.semestre_fim.value=semestres.at(-1);
  opcoesTransferencia();
  selecionar("transferencias");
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
$("selecionar-candidatos").addEventListener("click",()=>{
  candidatosExibidos.forEach(c=>candidatosMarcados.add(c.id));
  mostrarCandidatos();
});
$("confirmar-candidatos").addEventListener("click",()=>{
  previsualizar({tipo:"confirmar_identidades",ids:[...candidatosMarcados]});
});
for (const b of $("etapas-validacao").querySelectorAll("button")) {
  b.addEventListener("click",()=>abrirValidacao(b.dataset.etapa));
}
for (const [id,evento] of [["buscar-validacao","input"],["situacao-central","change"]]) {
  $(id).addEventListener(evento,()=>{selecaoValidacao.clear(); candidatosMarcados.clear(); mostrarValidacao();});
}
$("desfazer-validacao").addEventListener("click",()=>$("desfazer").click());
$("selecionar-validacao").addEventListener("click",()=>{
  const soCelulas = etapaValidacao === "periodos" && $("situacao-central").value;
  for (const k of registrosValidacao) {
    if (etapaValidacao !== "periodos" || k.includes("|") === Boolean(soCelulas)) selecaoValidacao.set(k,true);
  }
  mostrarValidacao();
});
$("limpar-validacao").addEventListener("click",()=>{selecaoValidacao.clear(); mostrarValidacao();});
$("janela-validacao").addEventListener("click",()=>{
  const f = $("validar-lote");
  f.elements.desde.selectedIndex = 0;
  f.elements.ate.selectedIndex = f.elements.ate.length - 1;
});
$("validar-lote").addEventListener("submit",e=>{
  e.preventDefault();
  const f = e.currentTarget, chaves = [...selecaoValidacao.keys()], escolha = valor(f,"valor");
  if (etapaValidacao === "elegibilidade") {
    previsualizar({tipo:"lote",ids:chaves,ajuste_alvo:escolha === "auto" ? null : escolha === "sim"});
    return;
  }
  const inicio = valor(f,"desde"), fim = valor(f,"ate");
  if (etapaValidacao === "periodos" && inicio > fim && chaves.some(k=>!k.includes("|"))) {
    $("estado").textContent = "O semestre inicial excede o final.";
    return;
  }
  const intervalo = Object.keys(dados.controle).filter(s=>inicio <= s && s <= fim);
  const celulas = chaves.flatMap(k=>{
    const [id,semestre] = k.split("|");
    return (semestre ? [semestre] : intervalo).map(s=>({id,semestre:s}));
  });
  previsualizar({tipo:etapaValidacao === "periodos" ? "validar_periodos" : "validar_esquemas",
    celulas,valor:escolha,evidencia:valor(f,"evidencia")});
});
$("lote").elements.classificacao.append(...Object.entries(classesDoc).map(([k,n])=>new Option(n,k)));
carregar().catch(e => $("estado").textContent=e.message);
