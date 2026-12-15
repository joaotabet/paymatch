/* PayMatch — dados (arquivos, exceções, taxas, auditoria) e telas. Sem dependência do navegador:
 * a mesma classe roda no Node para os testes. Porta de paymatch/db.py, web.py e relatorio.py. */
(function (raiz) {
"use strict";
const nodejs = typeof module !== "undefined" && module.exports;
const PM = nodejs ? require("./nucleo.js") : raiz.PM;
const {brl, fmtData, fmtDM, T, S, dinheiro, decStr, soDigitos, qc, paraCentavos, CENT, Taxa, Config, tupla, soma, minD, maxD, razao} = PM;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;"}[c]));
const STATUS_EXCECAO = {aberta: "Aberta", contestacao: "Em contestação", resolvida: "Resolvida", recuperada: "Valor recuperado",
  ignorada: "Sem ação (justificada)", auto: "Resolvida pela reconciliação"};
const ORDEM = ["Depósito não encontrado", "Depósito a menor", "Taxa acima da contratada", "Prazo acima do contratado", "Depósito atrasado",
  "Líquido incoerente", "Depósito a maior", "Crédito sem venda correspondente", "Estabelecimento sem cadastro", "Taxa não cadastrada",
  "Aluguel de máquina descontado", "Cancelamento ou chargeback"];
const ordemTipo = (t) => { const i = ORDEM.indexOf(t); return i < 0 ? 99 : i; };
const CLASSE = {[S.OK]: "ok", [S.ATRASADO]: "at", [S.DIVERGENTE]: "dv", [S.NAO_ENC]: "ne", [S.PREVISTO]: "pv"};
const ADQUIRENTES = [["stone", "Stone"], ["cielo", "Cielo"], ["rede", "Rede"], ["getnet", "Getnet"], ["fitcard", "Fitcard"]];
const BANDEIRAS = [["visa", "Visa"], ["mastercard", "Mastercard"], ["elo", "Elo"], ["amex", "Amex"], ["hipercard", "Hipercard"],
  ["diners", "Diners"], ["outras", "Outras"], ["pix", "Pix"]];
const LINHAS = [["deb", "Débito", "debito", [1, 1], 1, "uteis"], ["cav", "Crédito à vista", "credito", [1, 1], 30, "corridos"],
  ["c25", "Crédito 2 a 5x", "credito", [2, 5], 30, "corridos"], ["c612", "Crédito 6 a 12x", "credito", [6, 12], 30, "corridos"],
  ["cpp", "Crédito pré-pago", "credito_prepago", [1, 1], 2, "uteis"], ["pix", "Pix", "pix", [1, 1], 0, "uteis"]];
const NOME_PRODUTO = {debito: "Débito", credito: "Crédito", credito_prepago: "Crédito pré-pago", pix: "Pix", voucher: "Voucher"};
const MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];
const nomeMes = (m) => { const [a, b] = String(m).split("-"); const n = MESES[+b - 1]; return n ? n[0].toUpperCase() + n.slice(1) + "/" + a : m; };
const fmtCnpj = (c) => c && c.length === 14 ? `${c.slice(0, 2)}.${c.slice(2, 5)}.${c.slice(5, 8)}/${c.slice(8, 12)}-${c.slice(12)}` : (c || "—");
const titulo = (s) => String(s).replace(/\w\S*/g, w => w[0].toUpperCase() + w.slice(1).toLowerCase());
const milhar = (n) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
const pct = (a, b) => b ? razao(a, b).replace(".", ",") + "%" : "—";
const hojeLocal = () => { const d = new Date(), p = n => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; };
const agoraLocal = () => { const d = new Date(), p = n => String(n).padStart(2, "0"); return `${hojeLocal()}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`; };

// ================================================================ dados
class Banco {
  constructor() {
    this.arquivos = []; this.vendas = []; this.creditos = []; this.pagamentos = new Map();
    this.chavesV = new Set(); this.chavesC = new Set();
    this.excecoes = []; this.taxasLinhas = []; this.auditoria = [];
    this.seq = {arq: 0, exc: 0, tax: 0, aud: 0, ord: 0};
    this.agora = agoraLocal;
  }
  temArquivo(sha) { return this.arquivos.find(a => a.sha256 === sha) || null; }
  registrar(nome, tipo, sha, registros, usuario, quando, auditar = true) {
    if (this.temArquivo(sha)) return [registros.length, 0];
    const arq = {id: ++this.seq.arq, nome, tipo, sha256: sha, importado_em: quando || this.agora(), usuario: usuario || "", linhas: registros.length, novos: 0};
    this.arquivos.push(arq);
    let novos = 0; const vistos = new Map();
    const conta = (b) => { const n = (vistos.get(b) || 0) + 1; vistos.set(b, n); return `${b}#${n}`; };
    for (const r of registros) {
      if ("data_venda" in r) {
        const base = [r.adquirente, r.estabelecimento, r.data_venda, r.id_transacao, r.nsu, r.autorizacao, r.parcela, r.bruto, r.liquido].join("|")
          + (r.fonte === "venda" ? "" : "|" + r.fonte);
        const k = conta(base);
        if (this.chavesV.has(k)) continue;
        this.chavesV.add(k);
        this.vendas.push(Object.assign({}, r, {cnpj: "", _ord: ++this.seq.ord}));
        novos++;
      } else if ("id_pagamento" in r) {
        const k = conta([r.adquirente, r.id_pagamento, r.bandeira, r.produto, r.valor].join("|"));
        this.pagamentos.delete(k); // um repasse pode mudar de status: fica a versão mais nova
        this.pagamentos.set(k, Object.assign({}, r, {valor: paraCentavos(r.valor) * CENT, _ord: ++this.seq.ord}));
        novos++;
      } else {
        const k = conta([r.banco, r.conta, r.fitid, r.data, r.valor].join("|"));
        if (this.chavesC.has(k)) continue;
        this.chavesC.add(k);
        this.creditos.push(Object.assign({}, r, {valor: paraCentavos(r.valor) * CENT, tarifa: paraCentavos(r.tarifa || 0) * CENT, _ord: ++this.seq.ord}));
        novos++;
      }
    }
    arq.novos = novos;
    if (auditar) this.auditar(usuario, "importar", nome, "", `${tipo}: ${registros.length} lidos, ${novos} novos`);
    return [registros.length, novos];
  }
  carregar() { // cópias novas a cada conciliação (o motor marca campos nos objetos)
    const porData = (campo) => (a, b) => a[campo] < b[campo] ? -1 : a[campo] > b[campo] ? 1 : a._ord - b._ord;
    const vendas = this.vendas.map(v => Object.assign({}, v)).sort(porData("data_venda"));
    const creditos = this.creditos.map(c => Object.assign({}, c, {usado: false, cnpj: ""})).sort(porData("data"));
    const pagamentos = [...this.pagamentos.values()].map(p => Object.assign({}, p)).sort(porData("data_vencimento"));
    return [vendas, creditos, pagamentos];
  }
  auditar(usuario, acao, alvo, antes, depois) {
    this.auditoria.push({id: ++this.seq.aud, quando: this.agora(), usuario: usuario || "", acao, alvo: String(alvo), antes: antes ?? "", depois: depois ?? ""});
  }
  // ---- exceções
  sincronizar(ocorrencias) {
    const agora = this.agora(), atuais = new Map();
    for (const o of ocorrencias) atuais.set(PM.chaveOcorrencia(o), o);
    const existentes = new Map(this.excecoes.map(x => [x.chave, x]));
    let novas = 0, reabertas = 0, auto = 0;
    for (const [chave, o] of atuais) {
      const vals = {tipo: o.tipo, adquirente: o.adquirente, cnpj: o.cnpj, data: o.data || null, descricao: o.descricao,
        impacto: paraCentavos(o.diferenca), referencia: o.referencia};
      const ex = existentes.get(chave);
      if (!ex) {
        this.excecoes.push(Object.assign({id: ++this.seq.exc, chave, status: "aberta", nota: "", recuperado: 0, criada_em: agora, atualizada_em: agora, vista_em: agora}, vals));
        novas++;
      } else {
        if (ex.status === "auto") { ex.status = "aberta"; reabertas++; this.auditar("sistema", "reabrir", ex.id, "auto", "aberta"); }
        Object.assign(ex, vals, {vista_em: agora});
      }
    }
    for (const [chave, ex] of existentes) if (!atuais.has(chave) && ex.status === "aberta") {
      Object.assign(ex, {status: "auto", atualizada_em: agora, nota: "Não aparece mais na reconciliação de " + agora.slice(0, 10)});
      this.auditar("sistema", "resolver_auto", ex.id, "aberta", "auto"); auto++;
    }
    return {novas, reabertas, resolvidas_auto: auto};
  }
  listaExcecoes(tipo = "", status = "", cnpj = "") {
    let l = this.excecoes.filter(x => (!tipo || x.tipo === tipo) && (!cnpj || x.cnpj === cnpj)
      && (status === "pendentes" ? ["aberta", "contestacao"].includes(x.status) : (!status || x.status === status)));
    const ord = (s) => s === "aberta" ? 0 : s === "contestacao" ? 1 : 2;
    return l.sort((a, b) => ord(a.status) - ord(b.status) || b.impacto - a.impacto || String(a.data || "").localeCompare(String(b.data || "")));
  }
  excecao(id) { return this.excecoes.find(x => x.id === +id) || null; }
  mudarStatus(id, status, nota, usuario, recuperado) {
    if (!(status in STATUS_EXCECAO) || status === "auto") throw new Error("status inválido: " + status);
    const ex = this.excecao(id); if (!ex) throw new Error("exceção não encontrada");
    const rec = recuperado !== null && recuperado !== undefined ? paraCentavos(recuperado) : (status === "recuperada" ? ex.impacto : 0);
    const antes = ex.status;
    Object.assign(ex, {status, nota, recuperado: rec, atualizada_em: this.agora()});
    this.auditar(usuario, "status", id, antes, `${status} ${nota}`.trim());
  }
  desfazer(audId, usuario) {
    const a = this.auditoria.find(x => x.id === +audId);
    if (!a || !["status", "resolver_auto"].includes(a.acao)) throw new Error("essa ação não pode ser desfeita");
    const ex = this.excecao(a.alvo);
    if (ex) Object.assign(ex, {status: a.antes, recuperado: 0, atualizada_em: this.agora()});
    this.auditar(usuario, "desfazer", a.alvo, a.depois, a.antes);
  }
  painel(cnpj = null) {
    const daEmpresa = (x) => cnpj === null || x.cnpj === cnpj;
    const pend = this.excecoes.filter(x => daEmpresa(x) && ["aberta", "contestacao"].includes(x.status));
    const porTipo = {};
    for (const x of pend) { (porTipo[x.tipo] ||= [0, 0]); porTipo[x.tipo][0]++; porTipo[x.tipo][1] += x.impacto * CENT; }
    const datas = pend.map(x => x.data).filter(Boolean);
    return {pendentes: pend.length, valor_pendente: soma(pend.filter(x => x.impacto > 0), x => x.impacto * CENT),
      mais_antiga: datas.length ? minD(datas) : null, recuperado: soma(this.excecoes.filter(x => daEmpresa(x) && x.status === "recuperada"), x => x.recuperado * CENT), por_tipo: porTipo};
  }
  // ---- taxas
  taxas(adq = "", vigentesEm = null) {
    return this.taxasLinhas.filter(r => !adq || r.adquirente === adq)
      .slice().sort((a, b) => PM.cmp([a.adquirente, a.produto, a.bandeira, a.parcelas_min, a.vigente_de || ""], [b.adquirente, b.produto, b.bandeira, b.parcelas_min, b.vigente_de || ""]))
      .map(r => Object.assign(new Taxa(Object.assign({}, r, {tarifa: dinheiro(r.tarifa || "0")})), {id: r.id}))
      .filter(t => !vigentesEm || ((!t.vigente_de || t.vigente_de <= vigentesEm) && (!t.vigente_ate || vigentesEm <= t.vigente_ate)));
  }
  temTaxas() { return this.taxasLinhas.length > 0; }
  gravarTaxas(adq, novas, vigenteDe, usuario, cnpj = "*") {
    const agora = this.agora();
    const antes = this.taxasLinhas.filter(r => r.adquirente === adq && r.cnpj === cnpj && !r.vigente_ate).length;
    if (vigenteDe) {
      this.taxasLinhas = this.taxasLinhas.filter(r => !(r.adquirente === adq && r.cnpj === cnpj && r.vigente_de && r.vigente_de >= vigenteDe));
      const vespera = PM.somarDias(vigenteDe, -1);
      for (const r of this.taxasLinhas) if (r.adquirente === adq && r.cnpj === cnpj && !r.vigente_ate) r.vigente_ate = vespera;
    } else this.taxasLinhas = this.taxasLinhas.filter(r => !(r.adquirente === adq && r.cnpj === cnpj));
    for (const t of novas) this.taxasLinhas.push({id: ++this.seq.tax, adquirente: adq, produto: t.produto, bandeira: t.bandeira, cnpj,
      parcelas_min: t.parcelas_min, parcelas_max: t.parcelas_max, taxa: String(t.taxa), tarifa: decStr(t.tarifa || 0), prazo: t.prazo,
      prazo_tipo: t.prazo_tipo, vigente_de: vigenteDe || t.vigente_de || null, vigente_ate: t.vigente_ate || null, criada_em: agora, usuario: usuario || ""});
    this.auditar(usuario, "taxas", adq, `${antes} regras`, `${novas.length} regras` + (vigenteDe ? ` a partir de ${fmtData(vigenteDe)}` : ""));
  }
  importarTaxas(taxas, usuario = "sistema") {
    const g = new Map();
    for (const t of taxas) { const k = tupla(t.adquirente, t.cnpj); if (!g.has(k)) g.set(k, [t.adquirente, t.cnpj, []]); g.get(k)[2].push(t); }
    for (const [adq, cnpj, lista] of g.values()) this.gravarTaxas(adq, lista, null, usuario, cnpj);
  }
  // ---- estado salvo
  restaurar(est) {
    if (est.taxas) this.taxasLinhas = est.taxas.map(r => Object.assign({}, r));
    this.excecoes = (est.excecoes || []).map(r => Object.assign({}, r));
    this.auditoria = (est.auditoria || []).slice().sort((a, b) => a.id - b.id);
    this.seq.tax = Math.max(0, ...this.taxasLinhas.map(r => r.id));
    this.seq.exc = Math.max(0, ...this.excecoes.map(r => r.id));
    this.seq.aud = Math.max(0, ...this.auditoria.map(r => r.id));
  }
}

// ================================================================ conferência das taxas praticadas
function taxasPraticadas(res) {
  const ponte = new Map(), linhas = new Map(), periodo = new Map();
  const P = (adq) => { if (!ponte.has(adq)) ponte.set(adq, {bruto: 0, taxas: 0, aluguel: 0, outros: 0, cancelamentos: 0, liquido: 0, depositado: 0}); return ponte.get(adq); };
  for (const [v, dp] of res.base) {
    if (v.produto === "pix") { if (!res.pix_casados.has(v)) continue; }
    else if (!PM._coberto(dp, res.cobertura)) continue;
    if (!periodo.has(v.adquirente)) periodo.set(v.adquirente, []);
    periodo.get(v.adquirente).push(dp);
    const p = P(v.adquirente);
    if (v.produto === "aluguel" || v.produto === "ajuste") p[v.produto === "aluguel" ? "aluguel" : "outros"] += -v.liquido;
    else if (v.bruto < 0) p.cancelamentos += -v.liquido;
    else {
      const taxa = v._tarifa_conta !== undefined && v._tarifa_conta !== null ? v._tarifa_conta : v.taxa_cobrada;
      p.bruto += v.bruto; p.taxas += taxa;
      const faixa = v.parcelas <= 1 ? "1x" : (v.parcelas <= 5 ? "2 a 5x" : "6 a 12x");
      const k = tupla(v.adquirente, v.bandeira, v.produto, faixa);
      if (!linhas.has(k)) linhas.set(k, {chave: [v.adquirente, v.bandeira, v.produto, faixa], qtd: 0, bruto: 0, taxa: 0, contratada_rs: 0, contratada: null, sem_contrato: false});
      const ln = linhas.get(k);
      ln.qtd++; ln.bruto += v.bruto; ln.taxa += taxa;
      const t = res.cfg.taxaPara(v.adquirente, v.produto, v.bandeira, v.cnpj, v.parcelas, v.data_venda);
      if (t) { ln.contratada_rs += PM.taxaSobre(v.bruto, t.taxa, t.tarifa); ln.contratada = t.taxa; } else ln.sem_contrato = true;
    }
  }
  for (const p of ponte.values()) p.liquido = p.bruto - p.taxas - p.cancelamentos - p.aluguel - p.outros;
  for (const r of res.recebimentos) if (r.status !== S.PREVISTO && ponte.has(r.adquirente)) ponte.get(r.adquirente).depositado += r.depositado;
  for (const [v] of res.base) if (res.pix_casados.has(v)) ponte.get(v.adquirente).depositado += v.bruto - (v._tarifa_conta || v.taxa_cobrada);
  const acima = new Map();
  for (const o of res.ocorrencias) if (o.tipo === T.TAXA_ACIMA) acima.set(o.adquirente, (acima.get(o.adquirente) || 0) + o.diferenca);
  return {ponte, linhas, periodo, acima};
}

function secaoTaxas(res) {
  const d = taxasPraticadas(res);
  if (!d.ponte.size) return "";
  const out = ["<h2>Pontos de atenção: do valor vendido ao valor depositado</h2><div class='cards'>"];
  for (const adq of [...d.ponte.keys()].sort()) {
    const p = d.ponte.get(adq), ds = d.periodo.get(adq) || [];
    const per = ds.length ? `pagamentos de ${fmtDM(minD(ds))} a ${fmtData(maxD(ds))}` : "";
    const descontos = p.taxas + p.aluguel + p.cancelamentos + p.outros;
    const itens = [["Vendido (bruto)", brl(p.bruto), ""], ["Taxas descontadas", `− ${brl(p.taxas)} (${pct(p.taxas, p.bruto)})`, "alerta"]];
    if (p.aluguel) itens.push(["Aluguel de máquina", `− ${brl(p.aluguel)}`, "alerta"]);
    if (p.cancelamentos) itens.push(["Cancelamentos e estornos", `− ${brl(p.cancelamentos)}`, "alerta"]);
    if (p.outros) itens.push(["Outros descontos", `− ${brl(p.outros)}`, "alerta"]);
    if (d.acima.get(adq)) itens.push(["Cobrado acima do contrato", brl(d.acima.get(adq)), "alerta"]);
    const dif = p.depositado - p.liquido;
    itens.push(["Total descontado", `− ${brl(descontos)} (${pct(descontos, p.bruto)})`, "alerta"], ["Líquido esperado", brl(p.liquido), ""],
      ["Depositado", brl(p.depositado), ""], ["Diferença", brl(dif), Math.abs(dif) > 5 * CENT ? "alerta" : ""]);
    out.push(`<div class='card'><div class='r'>${esc(titulo(adq))} · ${esc(per)}</div><table class='ponte'>` +
      itens.map(([r, v, c]) => `<tr class='${c}'><td>${esc(r)}</td><td class='n'>${esc(v)}</td></tr>`).join("") + "</table></div>");
  }
  out.push("</div><h2>Taxas praticadas pelas adquirentes</h2><table><tr><th>Adquirente</th><th>Bandeira</th><th>Modalidade</th><th>Parcelas</th>" +
    "<th>Vendas</th><th>Bruto</th><th>Taxa cobrada</th><th>Taxa efetiva</th><th>Taxa contratada</th><th>Cobrado a mais</th></tr>");
  const lns = [...d.linhas.values()].sort((a, b) => PM.cmp(a.chave, b.chave));
  for (const ln of lns) {
    const [adq, band, prod, faixa] = ln.chave;
    const contratada = ln.contratada !== null && !ln.sem_contrato ? esc(String(ln.contratada).replace(".", ",") + "%") : "<span class='tag dv'>não cadastrada</span>";
    const amais = ln.sem_contrato ? null : ln.taxa - ln.contratada_rs;
    const cls = amais !== null && amais > Math.max(5 * CENT, ln.qtd * CENT) ? " class='alerta'" : "";
    out.push(`<tr${cls}><td>${esc(titulo(adq))}</td><td>${esc(titulo(band))}</td><td>${esc(NOME_PRODUTO[prod] || prod)}</td><td>${faixa}</td>` +
      `<td class='n'>${ln.qtd}</td><td class='n'>${brl(ln.bruto)}</td><td class='n'>${brl(ln.taxa)}</td><td class='n'>${pct(ln.taxa, ln.bruto)}</td>` +
      `<td class='n'>${contratada}</td><td class='n'>${amais !== null ? brl(amais) : "—"}</td></tr>`);
  }
  out.push("</table><p class='muted'>Taxa efetiva = taxa cobrada ÷ valor bruto. Pix: tarifa debitada na conta da adquirente. Considera os pagamentos do período coberto pelos extratos importados.</p>");
  return out.join("");
}

// ================================================================ aplicação (telas)
class App {
  constructor(configJSON) {
    this.banco = new Banco();
    this.configJSON = configJSON || {};
    this.cfg = new Config(this.configJSON);
    this.res = null; this.resTodos = null; this.ultimaSync = {}; this.fechamentos = new Map(); this.empresa = null; // null = ainda não escolheu; "" = todas
  }
  atualizar() {
    if (!this.banco.temTaxas() && this.cfg.taxas.length) this.banco.importarTaxas(this.cfg.taxas);
    this.cfg = new Config(this.configJSON);
    this.cfg.taxas = this.banco.taxas();
    const [v, c, p] = this.banco.carregar();
    this.resTodos = PM.conciliar(v, c, this.cfg, p);
    this.ultimaSync = this.banco.sincronizar(this.resTodos.ocorrencias);
    this.res = this.filtrar(this.resTodos, this.empresa);
  }
  // ---- empresa escolhida na entrada (todas = visão do grupo, inclui o que ainda não tem empresa)
  filtrar(r, cnpj) {
    if (!cnpj) return r;
    const de = (x) => x.cnpj === cnpj;
    const nomes = {}; if (r.nomes[cnpj]) nomes[cnpj] = r.nomes[cnpj];
    return Object.assign({}, r, {vendas: r.vendas.filter(de), creditos: r.creditos.filter(de), recebimentos: r.recebimentos.filter(de),
      ocorrencias: r.ocorrencias.filter(de), base: r.base.filter(([v]) => de(v)), nomes});
  }
  cnpjAtual() { return this.empresa ? this.empresa : null; }
  nomeEmpresa() {
    if (!this.empresa) return "Todas as empresas";
    const e = (this.configJSON.empresas || []).find(x => soDigitos(x.cnpj || "") === this.empresa);
    return e ? e.nome : fmtCnpj(this.empresa);
  }
  escolher(cnpj) { this.empresa = cnpj || ""; if (this.resTodos) this.res = this.filtrar(this.resTodos, this.empresa); }
  entrar(msg = "") {
    const emps = this.configJSON.empresas || [];
    const r = this.resTodos;
    const card = (cnpj, nome, sub, ok) => ok
      ? `<form method='post' action='/entrar' style='margin:0'><input type='hidden' name='empresa' value='${esc(cnpj)}'><button class='empresa'><b>${esc(nome)}</b><span>${sub}</span></button></form>`
      : `<div class='empresa off'><b>${esc(nome)}</b><span>${sub}</span><a href='/cadastro'>Completar cadastro</a></div>`;
    const itens = emps.map(e => {
      const c = soDigitos(e.cnpj || "");
      if (!c) return card("", e.nome, "CNPJ ainda não cadastrado", false);
      const n = r ? r.vendas.filter(v => v.cnpj === c).length : 0;
      const pend = this.banco.painel(c).pendentes;
      return card(c, e.nome, `${fmtCnpj(c)} · ${milhar(n)} vendas · ${pend} exceção(ões) pendente(s)`, true);
    });
    itens.push(card("", "Todas as empresas", "Visão do grupo, inclui o que ainda não tem empresa", true));
    const css = "<style>.escolha{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;margin-top:14px}" +
      ".empresa{display:flex;flex-direction:column;gap:6px;align-items:flex-start;text-align:left;width:100%;height:100%;padding:18px;border-radius:12px;" +
      "background:#fff;color:var(--azul);border:1px solid #dfe5ee;box-shadow:0 1px 3px #0001;cursor:pointer;font:inherit}" +
      "button.empresa:hover{border-color:var(--verde);box-shadow:0 2px 10px #40af0333}.empresa b{font-size:16px}.empresa span{color:#5a6780;font-size:13px;font-weight:400}" +
      ".empresa.off{background:#f7f9fc;border-style:dashed;cursor:default}.empresa.off a{font-size:13px}</style>";
    return `<header><img src='${raiz.PM_LOGO || ""}' alt='PayMatch'><div class='t'><h1>Qual empresa vamos conciliar?</h1><p>Escolha o CNPJ. Dá para trocar a qualquer momento pelo topo da página.</p></div></header>` +
      `<main>${msg}${css}<div class='escolha'>${itens.join("")}</div></main>`;
  }
  pagina(tit, corpo, ativo) {
    const links = [["/", "Painel"], ["/meses", "Meses"], ["/excecoes", "Exceções"], ["/recebimentos", "Recebimentos"], ["/arquivos", "Arquivos"], ["/taxas", "Taxas"],
      ["/cadastro", "Empresas"], ["/auditoria", "Auditoria"], ["/relatorio", "Relatório"]];
    const nav = links.map(([u, t]) => `<a href='${u}' class='${u === ativo ? "on" : ""}'>${t}</a>`).join("");
    const emp = this.empresa === null ? "" : `<div class='empresa-atual' style='margin-left:auto;text-align:right'><div class='muted' style='font-size:12px'>Empresa</div>` +
      `<b>${esc(this.nomeEmpresa())}</b>${this.empresa ? `<div class='muted' style='font-size:12px'>${fmtCnpj(this.empresa)}</div>` : ""}<div><a href='/entrar' style='font-size:13px'>Trocar empresa</a></div></div>`;
    return `<header><img src='${raiz.PM_LOGO || ""}' alt='PayMatch'><div class='t'><h1>${esc(tit)}</h1><p>Conciliação de cartões × extrato bancário</p></div>${emp}</header>` +
      `<nav>${nav}</nav><main>${corpo}</main>`;
  }
  painel(msg = "") {
    const r = this.res, s = PM.resumo(r), p = this.banco.painel(this.cnpjAtual());
    const venc = r.recebimentos.filter(x => x.status !== S.PREVISTO), auto = venc.filter(x => x.status === S.OK || x.status === S.ATRASADO);
    const pq = venc.length ? Math.round(auto.length / venc.length * 100) : 0;
    const vv = soma(venc, x => x.esperado), va = soma(auto, x => x.esperado), pv = vv ? Math.round(va / vv * 100) : 0;
    const idade = p.mais_antiga ? PM.diasEntre(p.mais_antiga, hojeLocal()) : 0;
    const cards = [["Conciliado automaticamente", `${pq}% dos depósitos · ${pv}% do valor`, ""], ["Exceções pendentes", String(p.pendentes), p.pendentes ? "alerta" : ""],
      ["Valor em divergência", brl(p.valor_pendente), p.valor_pendente ? "alerta" : ""], ["Exceção mais antiga", p.mais_antiga ? `${idade} dias` : "—", ""],
      ["Recuperado", brl(p.recuperado), ""], ["Vendas importadas", milhar(s.vendas), ""], ["Taxas cobradas", brl(s.taxas), ""], ["A receber (futuro)", brl(s.a_receber), ""]];
    const usadas = new Set(r.vendas.map(v => v.adquirente));
    const faltam = ADQUIRENTES.filter(([a]) => usadas.has(a) && !this.banco.taxas(a).length);
    const aviso = faltam.length ? `<div class='msg erro'>Cadastre as taxas contratadas de ${esc(faltam.map(x => x[1]).join(", "))} para o PayMatch conferir se a cobrança está certa. <a href='/taxas?adquirente=${faltam[0][0]}'>Cadastrar taxas</a></div>` : "";
    const semEmpresa = this.cfg.empresas.length ? "" : "<div class='msg erro'>Cadastre as empresas, os códigos nas adquirentes e as contas bancárias na aba <a href='/cadastro'>Empresas</a>.</div>";
    const out = [msg, semEmpresa, aviso, "<div class='cards'>", ...cards.map(([a, b, c]) => `<div class='card ${c}'><div class='r'>${esc(a)}</div><div class='v'>${esc(b)}</div></div>`), "</div>"];
    out.push("<div class='box'><b>Importar arquivos</b><p class='muted'>Relatórios de vendas e recebíveis da Stone e da Cielo (CSV), comprovantes de pagamento da Stone (.xls), extrato da conta Stone (PDF) e extratos do Itaú e do Bradesco (OFX ou PDF). Pode mandar vários de uma vez e de meses diferentes; arquivos repetidos são ignorados.</p>" +
      "<form class='inline' method='post' action='/importar' enctype='multipart/form-data'><input type='file' name='arquivos' multiple required accept='.csv,.xls,.txt,.ofx,.pdf'><button>Importar e conciliar</button></form></div>");
    out.push("<h2>Exceções pendentes por tipo</h2><table><tr><th>Tipo</th><th>Qtd</th><th>Impacto</th></tr>");
    const tipos = Object.keys(p.por_tipo).sort((a, b) => ordemTipo(a) - ordemTipo(b));
    for (const t of tipos) out.push(`<tr><td><a href='/excecoes?tipo=${encodeURIComponent(t)}'>${esc(t)}</a></td><td class='n'>${p.por_tipo[t][0]}</td><td class='n'>${brl(p.por_tipo[t][1])}</td></tr>`);
    if (!tipos.length) out.push("<tr><td colspan='3'>Nenhuma exceção pendente.</td></tr>");
    out.push("</table>", secaoTaxas(r), this.porEmpresa());
    return this.pagina("Painel", out.join(""), "/");
  }
  porEmpresa() {
    const agg = new Map();
    for (const x of this.res.recebimentos) {
      const k = tupla(x.cnpj, x.adquirente);
      if (!agg.has(k)) agg.set(k, [x.cnpj, x.adquirente, 0, 0, 0, 0]);
      const a = agg.get(k);
      if (x.status === S.PREVISTO) a[5] += x.esperado; else { a[2]++; a[3] += x.esperado; a[4] += x.depositado; }
    }
    const out = ["<h2>Recebimentos por empresa</h2><table><tr><th>Empresa</th><th>CNPJ</th><th>Adquirente</th><th>Esperado (vencido)</th><th>Depositado</th><th>Diferença</th><th>A receber</th></tr>"];
    for (const [cnpj, adq, , esp, dep, fut] of [...agg.values()].sort((a, b) => PM.cmp([a[0], a[1]], [b[0], b[1]])))
      out.push(`<tr><td>${esc(this.res.nomes[cnpj] || "—")}</td><td>${fmtCnpj(cnpj)}</td><td>${esc(adq)}</td><td class='n'>${brl(esp)}</td><td class='n'>${brl(dep)}</td><td class='n'>${brl(dep - esp)}</td><td class='n'>${brl(fut)}</td></tr>`);
    out.push("</table>");
    return out.join("");
  }
  excecoes(q) {
    const tipo = q.tipo || "", status = q.status ?? "pendentes", cnpj = this.empresa ? this.empresa : (q.cnpj || "");
    const linhas = this.banco.listaExcecoes(tipo, status, cnpj);
    const tipos = [...new Set(this.banco.excecoes.map(x => x.tipo))].sort((a, b) => ordemTipo(a) - ordemTipo(b));
    const opt = (v, atual, rot) => `<option value='${esc(v)}'${v === atual ? " selected" : ""}>${esc(rot)}</option>`;
    const filtro = "<form class='inline filtros' method='get' action='/excecoes'><select name='tipo'>" + opt("", tipo, "Todos os tipos") + tipos.map(t => opt(t, tipo, t)).join("") +
      "</select><select name='status'>" + opt("pendentes", status, "Pendentes") + opt("", status, "Todos") + Object.entries(STATUS_EXCECAO).map(([k, v]) => opt(k, status, v)).join("") +
      (this.empresa ? "</select>" : "</select><select name='cnpj'>" + opt("", cnpj, "Todas as empresas") + Object.entries(this.res.nomes).map(([c, n]) => opt(c, cnpj, n)).join("") + "</select>") +
      `<button>Filtrar</button><a href='/exportar/excecoes.csv?tipo=${encodeURIComponent(tipo)}&status=${encodeURIComponent(status)}&cnpj=${encodeURIComponent(cnpj)}'>baixar CSV</a></form>`;
    const out = [filtro, `<p class='muted'>${linhas.length} exceção(ões)</p><table><tr><th>Data</th><th>Tipo</th><th>Empresa</th><th>Adq.</th><th>Descrição</th><th>Impacto</th><th>Status</th><th>Ação</th></tr>`];
    const cls = {aberta: "dv", contestacao: "at", recuperada: "ok", resolvida: "ok", ignorada: "pv", auto: "ok"};
    for (const r of linhas.slice(0, 1000)) {
      const acoes = Object.entries(STATUS_EXCECAO).filter(([k]) => k !== "auto").map(([k, v]) => opt(k, r.status, v)).join("");
      out.push(`<tr><td>${fmtData(r.data)}</td><td>${esc(r.tipo)}</td><td>${esc(this.res.nomes[r.cnpj] || "—")}</td><td>${esc(r.adquirente)}</td>` +
        `<td>${esc(r.descricao)}<div class='muted'>${esc(r.referencia || "")}</div></td><td class='n'>${brl(r.impacto * CENT)}</td>` +
        `<td><span class='tag ${cls[r.status] || ""}'>${esc(STATUS_EXCECAO[r.status] || r.status)}</span>${r.nota ? `<div class='muted'>${esc(r.nota)}</div>` : ""}</td>` +
        `<td><form class='inline' method='post' action='/excecoes/${r.id}'><select name='status'>${acoes}</select><input name='nota' placeholder='nota / motivo' size='14'>` +
        `<input name='recuperado' placeholder='R$ recuperado' size='8'><button class='sec'>Salvar</button></form></td></tr>`);
    }
    if (linhas.length > 1000) out.push(`<tr><td colspan='8' class='muted'>… mais ${linhas.length - 1000} no CSV.</td></tr>`);
    out.push("</table>");
    return this.pagina("Exceções", out.join(""), "/excecoes");
  }
  recebimentos() {
    const out = ["<table><tr><th>Previsto</th><th>Empresa</th><th>Adquirente</th><th>Vendas</th><th>Esperado</th><th>Depositado</th><th>Diferença</th><th>Crédito</th><th>Status</th></tr>"];
    const l = this.res.recebimentos.slice().sort((a, b) => a.data_prevista < b.data_prevista ? 1 : a.data_prevista > b.data_prevista ? -1 : 0);
    for (const x of l) {
      let cred = x.creditos.map(c => `${esc(c.banco)} ${esc(c.conta)} ${fmtDM(c.data)} ${brl(c.valor)}`).join("<br>");
      if (x.pagamento) { const p = x.pagamento; cred = `repasse ${esc(p.produto)} ${esc(p.bandeira)} <span class='muted'>${esc(p.id_pagamento)}</span>` + (cred ? `<br>${cred}` : ""); }
      out.push(`<tr><td>${fmtData(x.data_prevista)}</td><td>${esc(this.res.nomes[x.cnpj] || "—")}</td><td>${esc(x.adquirente)}</td><td class='n'>${x.qtd_vendas}</td>` +
        `<td class='n'>${brl(x.esperado)}</td><td class='n'>${brl(x.depositado)}</td><td class='n'>${brl(x.diferenca)}</td><td class='muted'>${cred || "—"}</td>` +
        `<td><span class='tag ${CLASSE[x.status] || ""}'>${esc(x.status)}</span></td></tr>`);
    }
    out.push("</table>");
    return this.pagina("Recebimentos", out.join(""), "/recebimentos");
  }
  arquivos() {
    const out = ["<table><tr><th>Importado em</th><th>Arquivo</th><th>Tipo</th><th>Registros</th><th>Novos</th><th>Usuário</th><th>SHA-256</th></tr>"];
    for (const a of this.banco.arquivos.slice().reverse())
      out.push(`<tr><td>${esc(String(a.importado_em).replace("T", " "))}</td><td>${esc(a.nome)}</td><td>${esc(a.tipo)}</td><td class='n'>${a.linhas}</td><td class='n'>${a.novos}</td><td>${esc(a.usuario)}</td><td class='muted'>${esc(a.sha256.slice(0, 16))}…</td></tr>`);
    if (!this.banco.arquivos.length) out.push("<tr><td colspan='7'>Nenhum arquivo importado ainda. Use o Painel para enviar os relatórios e extratos.</td></tr>");
    out.push("</table>");
    return this.pagina("Arquivos", out.join(""), "/arquivos");
  }
  taxas(q = {}, msg = "") {
    const adq = q.adquirente || "stone", vigentes = this.banco.taxas(adq, hojeLocal());
    const atual = (prod, faixa, band) => { const alvo = (band === "outras" || band === "pix") ? "*" : band;
      return vigentes.find(t => t.produto === prod && t.parcelas_min === faixa[0] && t.parcelas_max === faixa[1] && t.bandeira === alvo) || null; };
    const abas = ADQUIRENTES.map(([a, n]) => `<a href='/taxas?adquirente=${a}' class='tag ${a === adq ? "ok" : "pv"}' style='text-decoration:none;margin-right:6px'>${n}</a>`).join("");
    const out = [msg, `<div class='box'><b>Taxas contratadas</b><p class='muted'>Preencha como está no contrato ou no app da adquirente. Deixe em branco o que você não aceita. O PayMatch confere cada venda contra estas taxas e aponta qualquer cobrança acima.</p>${abas}</div>`];
    if (!vigentes.length) out.push(`<div class='msg erro'>Ainda não há taxas cadastradas para ${esc((ADQUIRENTES.find(x => x[0] === adq) || [, adq])[1])}. Sem elas não dá para saber se a adquirente cobrou certo.</div>`);
    out.push(`<form method='post' action='/taxas'><input type='hidden' name='adquirente' value='${esc(adq)}'><div style='overflow-x:auto'><table><tr><th>Modalidade</th>` +
      BANDEIRAS.map(([, n]) => `<th>${n}</th>`).join("") + "<th>Prazo de pagamento</th></tr>");
    for (const [chave, rotulo, prod, faixa, prazoPad, tipoPad] of LINHAS) {
      out.push(`<tr><td>${rotulo}</td>`);
      let prazo = prazoPad, tipo = tipoPad;
      const geral = atual(prod, faixa, "outras");
      for (const [band] of BANDEIRAS) {
        const t = atual(prod, faixa, band);
        if (t) { prazo = t.prazo; tipo = t.prazo_tipo; }
        if ((prod === "pix") !== (band === "pix")) { out.push("<td class='muted'>—</td>"); continue; }
        const val = t ? String(t.taxa).replace(".", ",") : "";
        const dica = geral && band !== "outras" && band !== "pix" ? String(geral.taxa).replace(".", ",") + " (outras)" : "%";
        out.push(`<td><input name='t_${chave}_${band}' value='${esc(val)}' size='9' inputmode='decimal' placeholder='${esc(dica)}'></td>`);
      }
      const sel = [["uteis", "dias úteis"], ["corridos", "dias corridos"]].map(([v, r]) => `<option value='${v}'${v === tipo ? " selected" : ""}>${r}</option>`).join("");
      out.push(`<td>D+<input name='p_${chave}' value='${prazo}' size='2'> <select name='pt_${chave}'>${sel}</select></td></tr>`);
    }
    out.push("</table></div><p class='muted'>Taxas em %. A coluna Outras vale para toda bandeira sem taxa própria (o valor aparece em cinza nas outras colunas). Prazo do parcelado vale por parcela.</p>" +
      "<div class='box'><label>Vale a partir de <input type='date' name='vigente_de'></label> <span class='muted'>Em branco: vale para todas as vendas. Com data: as taxas anteriores continuam valendo para as vendas antes dela.</span><br><br><button>Salvar taxas e reconciliar</button></div></form>");
    const hist = this.banco.taxas(adq).filter(t => t.vigente_ate);
    if (hist.length) {
      out.push("<h2>Taxas anteriores</h2><table><tr><th>Modalidade</th><th>Bandeira</th><th>Parcelas</th><th>Taxa</th><th>Vigência</th></tr>");
      for (const t of hist) out.push(`<tr><td>${esc(t.produto)}</td><td>${esc(t.bandeira)}</td><td>${t.parcelas_min}–${t.parcelas_max}</td><td class='n'>${esc(t.taxa)}%</td><td>${fmtData(t.vigente_de) || "…"} a ${fmtData(t.vigente_ate)}</td></tr>`);
      out.push("</table>");
    }
    return this.pagina("Taxas", out.join(""), "/taxas");
  }
  salvarTaxas(form, usuario) {
    const adq = form.adquirente || "";
    if (!ADQUIRENTES.some(([a]) => a === adq)) throw new Error("adquirente inválida");
    const novas = [], erros = [];
    for (const [chave, rotulo, prod, faixa] of LINHAS) {
      const pz = (form[`p_${chave}`] || "0").trim();
      if (!/^\d+$/.test(pz || "0")) { erros.push(`prazo de ${rotulo}`); continue; }
      const prazo = +(pz || 0), tipo = form[`pt_${chave}`] === "corridos" ? "corridos" : "uteis";
      for (const [band] of BANDEIRAS) {
        const bruto = (form[`t_${chave}_${band}`] || "").trim().replace("%", "");
        if (!bruto) continue;
        let m;
        try { m = dinheiro(bruto); } catch (e) { erros.push(`${rotulo} ${band}: ${bruto}`); continue; }
        if (!(m >= 0 && m < 30 * 1000000)) { erros.push(`${rotulo} ${band}: ${bruto}%`); continue; }
        novas.push(new Taxa({adquirente: adq, produto: prod, bandeira: (band === "outras" || band === "pix") ? "*" : band, parcelas_min: faixa[0], parcelas_max: faixa[1],
          taxa: decStr(m), prazo, prazo_tipo: tipo}));
      }
    }
    if (erros.length) return this.taxas({adquirente: adq}, `<div class='msg erro'>Não salvei. Confira: ${esc(erros.join("; "))}</div>`);
    this.banco.gravarTaxas(adq, novas, form.vigente_de || null, usuario);
    this.atualizar();
    return this.taxas({adquirente: adq}, `<div class='msg'>${novas.length} taxas salvas. Conciliação refeita.</div>`);
  }
  cadastro(msg = "") {
    const linhas = [...(this.configJSON.empresas || []), null, null];
    const out = [msg, "<div class='box'><p class='muted'>Cada empresa (CNPJ) com seus códigos nas adquirentes (Stonecode, número do estabelecimento na Cielo, Fitcard) e as contas bancárias onde caem os pagamentos, no formato agência/conta. Separe vários códigos ou contas por vírgula. Uma empresa pode ficar só com o nome até você ter o CNPJ e os códigos. Para tirar uma empresa, apague o nome e o CNPJ.</p>" +
      "<form method='post' action='/cadastro'><div style='overflow-x:auto'><table class='form'><tr><th>Nome</th><th>CNPJ</th><th>Stone</th><th>Cielo</th><th>Fitcard</th><th>Contas bancárias</th></tr>"];
    linhas.forEach((emp, i) => {
      const c = emp ? soDigitos(emp.cnpj || "") : "";
      out.push(`<tr><td><input name='nome_${i}' value='${esc(emp ? emp.nome : "")}'></td><td><input name='cnpj_${i}' placeholder='00.000.000/0000-00' value='${esc(c ? fmtCnpj(c) : "")}'></td>` +
        ["stone", "cielo", "fitcard"].map(a => `<td><input name='${a}_${i}' value='${esc(emp && emp[a] ? [...emp[a]].sort().join(", ") : "")}'></td>`).join("") +
        `<td><input name='contas_${i}' value='${esc(emp && emp.contas ? [...emp.contas].sort().join(", ") : "")}'></td></tr>`);
    });
    out.push(`</table></div><input type='hidden' name='n' value='${linhas.length}'><p><button>Salvar empresas</button></p></form></div>`);
    return this.pagina("Empresas", out.join(""), "/cadastro");
  }
  salvarCadastro(form, usuario) {
    const empresas = [], erros = [];
    const lista = (v) => String(v || "").replace(/;/g, ",").split(",").map(x => x.trim()).filter(Boolean);
    for (let i = 0; i < +(form.n || 0); i++) {
      const cnpj = soDigitos(form[`cnpj_${i}`] || ""), nome = (form[`nome_${i}`] || "").trim();
      if (!cnpj && !nome) continue;
      if (!cnpj) { empresas.push({cnpj: "", nome, stone: [], cielo: [], fitcard: [], contas: lista(form[`contas_${i}`])}); continue; }
      if (cnpj.length !== 14) { erros.push(`CNPJ ${form[`cnpj_${i}`]}`); continue; }
      empresas.push({cnpj, nome: (form[`nome_${i}`] || "").trim() || cnpj, stone: lista(form[`stone_${i}`]).map(soDigitos).filter(Boolean),
        cielo: lista(form[`cielo_${i}`]).map(soDigitos).filter(Boolean), fitcard: lista(form[`fitcard_${i}`]).map(soDigitos).filter(Boolean), contas: lista(form[`contas_${i}`])});
    }
    if (erros.length) return this.cadastro(`<div class='msg erro'>Não salvei. Confira: ${esc(erros.join("; "))}</div>`);
    const antes = (this.configJSON.empresas || []).length;
    this.configJSON = Object.assign({}, this.configJSON, {empresas});
    this.banco.auditar(usuario, "empresas", "cadastro", `${antes} empresas`, `${empresas.length} empresas`);
    if (this.empresa && !empresas.some(e => e.cnpj === this.empresa)) this.empresa = null;
    this.atualizar();
    return this.cadastro(`<div class='msg'>${empresas.length} empresas salvas. Conciliação refeita.</div>`);
  }
  auditoria() {
    const out = ["<table><tr><th>Quando</th><th>Usuário</th><th>Ação</th><th>Alvo</th><th>Antes</th><th>Depois</th><th></th></tr>"];
    for (const a of this.banco.auditoria.slice(-300).reverse()) {
      const botao = ["status", "resolver_auto"].includes(a.acao) ? `<form method='post' action='/desfazer/${a.id}'><button class='sec'>Desfazer</button></form>` : "";
      const alvo = ["status", "resolver_auto", "desfazer", "reabrir"].includes(a.acao) ? `<a href='/excecoes?status='>exceção ${esc(a.alvo)}</a>` : esc(a.alvo);
      out.push(`<tr><td>${esc(String(a.quando).replace("T", " "))}</td><td>${esc(a.usuario)}</td><td>${esc(a.acao)}</td><td>${alvo}</td><td>${esc(a.antes)}</td><td>${esc(a.depois)}</td><td>${botao}</td></tr>`);
    }
    out.push("</table>");
    return this.pagina("Auditoria", out.join(""), "/auditoria");
  }
  // ---- histórico mês a mês (mês = mês em que o dinheiro deveria cair na conta)
  chaveFech(mes) { return `${this.empresa || "grupo"}_${mes}`; }
  resMes(mes) {
    const r = this.res, no = (d) => !!d && String(d).slice(0, 7) === mes;
    const base = r.base.filter(([, dp]) => no(dp));
    return Object.assign({}, r, {mes, base, vendas: base.map(([v]) => v), recebimentos: r.recebimentos.filter(x => no(x.data_prevista)),
      creditos: r.creditos.filter(c => no(c.data)), ocorrencias: r.ocorrencias.filter(o => no(o.data))});
  }
  listaMeses() {
    const ms = new Set();
    for (const [, dp] of this.res.base) if (dp) ms.add(String(dp).slice(0, 7));
    for (const r of this.res.recebimentos) ms.add(String(r.data_prevista).slice(0, 7));
    for (const f of this.fechamentos.values()) if (f.empresa === (this.empresa || "grupo")) ms.add(f.mes);
    return [...ms].sort().reverse();
  }
  numerosMes(mes) {
    const rm = this.resMes(mes), s = PM.resumo(rm);
    const rs = rm.recebimentos, n = (st) => rs.filter(x => st.includes(x.status)).length;
    const pend = n([S.PREVISTO]), div = n([S.DIVERGENTE, S.NAO_ENC]);
    const exc = this.banco.excecoes.filter(x => String(x.data || "").slice(0, 7) === mes && (!this.empresa || x.cnpj === this.empresa) && ["aberta", "contestacao"].includes(x.status));
    const situacao = !rs.length && !rm.vendas.length ? "Sem dados" : pend && div ? "Com divergências · faltam extratos" : pend ? "Faltam extratos"
      : div ? "Com divergências" : exc.length ? "Conciliado · com pontos de atenção" : "Conciliado";
    const venc = rs.filter(x => x.status !== S.PREVISTO), esperado = soma(venc, x => x.esperado), depositado = soma(venc, x => x.depositado);
    return {mes, rm, s, pend, div, situacao, vendas: s.vendas, bruto: s.bruto, taxas: s.taxas, esperado, depositado,
      diferenca: depositado - esperado, aReceber: soma(rs.filter(x => x.status === S.PREVISTO), x => x.esperado), excecoes: exc.length, impacto: soma(exc, x => x.impacto * CENT)};
  }
  meses(msg = "") {
    const ms = this.listaMeses();
    const out = [msg, "<div class='box'><b>Histórico mês a mês</b><p class='muted'>Cada mês reúne os pagamentos que deveriam cair na conta naquele mês. " +
      "Envie os arquivos sempre que quiser: os meses se atualizam sozinhos. Quando um mês estiver certo, use <b>Fechar mês</b> para guardar uma cópia do relatório como estava naquele dia.</p></div>"];
    if (!ms.length) out.push("<p class='muted'>Ainda não há dados. Envie os relatórios e extratos pelo Painel.</p>");
    else {
      out.push("<div style='overflow-x:auto'><table><tr><th>Mês</th><th>Vendas pagas</th><th>Bruto</th><th>Taxas</th><th>Taxa efetiva</th><th>Esperado</th><th>Depositado</th><th>Diferença</th><th>Sem extrato ainda</th><th>Exceções</th><th>Situação</th><th>Fechamento</th></tr>");
      for (const m of ms) {
        const x = this.numerosMes(m), f = this.fechamentos.get(this.chaveFech(m));
        const cls = x.situacao.startsWith("Conciliado") ? (x.excecoes ? "at" : "ok") : x.situacao === "Faltam extratos" ? "pv" : "dv";
        out.push(`<tr><td><a href='/meses/${m}'>${esc(nomeMes(m))}</a></td><td class='n'>${milhar(x.vendas)}</td><td class='n'>${brl(x.bruto)}</td><td class='n'>${brl(x.taxas)}</td>` +
          `<td class='n'>${pct(x.taxas, x.bruto)}</td><td class='n'>${brl(x.esperado)}</td><td class='n'>${brl(x.depositado)}</td><td class='n'>${brl(x.diferenca)}</td>` +
          `<td class='n'>${x.aReceber ? brl(x.aReceber) : "—"}</td><td class='n'>${x.excecoes ? `${x.excecoes} (${brl(x.impacto)})` : "—"}</td><td><span class='tag ${cls}'>${esc(x.situacao)}</span></td>` +
          `<td>${f ? `<a href='/meses/${m}/guardado'>fechado em ${fmtData(String(f.quando).slice(0, 10))}</a>` : "<span class='muted'>aberto</span>"}</td></tr>`);
      }
      out.push("</table></div><p class='muted'>Esperado e depositado consideram os pagamentos cobertos pelos extratos enviados. “Sem extrato ainda” é o que a adquirente programou para o mês, mas ainda não há extrato bancário que cubra a data. Taxa efetiva = taxas ÷ bruto.</p>");
    }
    return this.pagina("Meses conciliados", out.join(""), "/meses");
  }
  mesPagina(mes, msg = "") {
    if (!/^\d{4}-\d{2}$/.test(mes)) return this.pagina("Não encontrado", "<p>Mês inválido.</p>", "/meses");
    const x = this.numerosMes(mes), f = this.fechamentos.get(this.chaveFech(mes));
    const topo = [msg, `<p><a href='/meses'>← todos os meses</a></p><div class='box'><b>${esc(nomeMes(mes))}</b> · <span class='muted'>${esc(x.situacao)}</span>`];
    if (f) topo.push(`<p class='muted'>Mês fechado em ${fmtData(String(f.quando).slice(0, 10))} por ${esc(f.usuario || "—")}: depositado ${brl(dinheiro(f.depositado))}, diferença ${brl(dinheiro(f.diferenca))}. <a href='/meses/${mes}/guardado'>Ver o relatório guardado</a>.</p>`);
    if (x.pend) topo.push(`<p class='muted'>Ainda há ${x.pend} pagamento(s) previstos neste mês sem extrato que cubra a data. Envie os extratos para concluir.</p>`);
    topo.push(`<div style='display:flex;gap:10px;flex-wrap:wrap;align-items:center'><form method='post' action='/meses/${mes}/fechar' style='margin:0'><button>${f ? "Fechar de novo (substitui a cópia guardada)" : "Fechar mês e guardar o relatório"}</button></form> ` +
      "<button type='button' id='baixarRel'>Baixar relatório do mês (HTML)</button></div></div>");
    return this.pagina("Conciliação de " + nomeMes(mes), topo.join("") + this.relatorio(x.rm, "Vendas pagas no mês"), "/meses");
  }
  fechar(mes, usuario, assetId) {
    const x = this.numerosMes(mes), antes = this.fechamentos.get(this.chaveFech(mes));
    const doc = {mes, empresa: this.empresa || "grupo", nome_empresa: this.nomeEmpresa(), quando: this.banco.agora(), usuario: usuario || "", relatorio: assetId, situacao: x.situacao, vendas: x.vendas,
      bruto: decStr(x.bruto), taxas: decStr(x.taxas), esperado: decStr(x.esperado), depositado: decStr(x.depositado), diferenca: decStr(x.diferenca),
      excecoes: x.excecoes, impacto: decStr(x.impacto)};
    this.fechamentos.set(this.chaveFech(mes), doc);
    this.banco.auditar(usuario, "fechar_mes", `${mes} · ${this.nomeEmpresa()}`, antes ? "fechado em " + fmtData(String(antes.quando).slice(0, 10)) : "aberto",
      `depositado ${brl(x.depositado)} · diferença ${brl(x.diferenca)}`);
    return doc;
  }
  guardadoPagina(mes, html) {
    const f = this.fechamentos.get(this.chaveFech(mes));
    if (!f) return this.pagina("Não encontrado", "<p>Este mês ainda não foi fechado.</p>", "/meses");
    return this.pagina("Fechamento de " + nomeMes(mes), `<p><a href='/meses/${mes}'>← ver ${esc(nomeMes(mes))} com os dados de hoje</a></p>` +
      `<div class='msg'>Cópia guardada em ${fmtData(String(f.quando).slice(0, 10))} ${esc(String(f.quando).slice(11, 16))} por ${esc(f.usuario || "—")}. ` +
      "Ela não muda, mesmo que depois cheguem arquivos novos ou as taxas sejam alteradas.</div>" + html, "/meses");
  }
  relatorio(res = this.res, rotuloVendas = "Vendas importadas") {
    const s = PM.resumo(res);
    const datas = res.vendas.map(v => v.data_venda);
    const periodo = datas.length ? `${fmtData(minD(datas))} a ${fmtData(maxD(datas))}` : "sem vendas";
    const perda = soma(res.ocorrencias.filter(o => [T.TAXA_ACIMA, T.DEPOSITO_MENOR, T.NAO_ENCONTRADO].includes(o.tipo)), o => o.diferenca);
    const cards = [[rotuloVendas, milhar(s.vendas), ""], ["Valor bruto", brl(s.bruto), ""], ["Taxas cobradas", brl(s.taxas), ""],
      ["Líquido esperado (vencido)", brl(s.esperado_vencido), ""], ["Depositado no banco", brl(s.depositado), ""], ["A receber (futuro)", brl(s.a_receber), ""], ["Valor em risco", brl(perda), "alerta"]];
    const out = [`<p class='muted'>Vendas de ${periodo} · ${res.creditos.length} créditos bancários ${res.mes ? "no mês" : "lidos"}</p><div class='cards'>`,
      ...cards.map(([a, b, c]) => `<div class='card ${c}'><div class='r'>${esc(a)}</div><div class='v'>${esc(b)}</div></div>`), "</div>", secaoTaxas(res)];
    out.push("<h2>Ocorrências por tipo</h2><table><tr><th>Tipo</th><th>Qtd</th><th>Impacto</th></tr>");
    const tipos = Object.keys(s.por_tipo).sort((a, b) => ordemTipo(a) - ordemTipo(b));
    for (const t of tipos) out.push(`<tr><td>${esc(t)}</td><td class='n'>${s.por_tipo[t][0]}</td><td class='n'>${brl(s.por_tipo[t][1])}</td></tr>`);
    if (!tipos.length) out.push("<tr><td colspan='3'>Nenhuma ocorrência. Tudo conciliado.</td></tr>");
    out.push("</table>");
    const agg = new Map();
    for (const r of res.recebimentos) {
      const k = tupla(r.cnpj, r.adquirente);
      if (!agg.has(k)) agg.set(k, [r.cnpj, r.adquirente, 0, 0, 0, 0, 0]);
      const a = agg.get(k); a[2] += r.qtd_vendas;
      if (r.status === S.PREVISTO) a[6] += r.esperado; else { a[3] += r.esperado; a[4] += r.depositado; a[5] += r.diferenca; }
    }
    out.push("<h2>Recebimentos por empresa</h2><table><tr><th>Empresa</th><th>CNPJ</th><th>Adquirente</th><th>Vendas</th><th>Esperado</th><th>Depositado</th><th>Diferença</th><th>A receber</th></tr>");
    for (const [cnpj, adq, q, esp, dep, dif, fut] of [...agg.values()].sort((a, b) => PM.cmp([a[0], a[1]], [b[0], b[1]])))
      out.push(`<tr><td>${esc(res.nomes[cnpj] || "—")}</td><td>${fmtCnpj(cnpj)}</td><td>${esc(adq)}</td><td class='n'>${q}</td><td class='n'>${brl(esp)}</td><td class='n'>${brl(dep)}</td><td class='n'>${brl(dif)}</td><td class='n'>${brl(fut)}</td></tr>`);
    out.push("</table><h2>Recebimentos dia a dia</h2><table><tr><th>Previsto</th><th>Empresa</th><th>Adquirente</th><th>Vendas</th><th>Esperado</th><th>Depositado</th><th>Diferença</th><th>Data crédito</th><th>Status</th></tr>");
    for (const r of res.recebimentos)
      out.push(`<tr><td>${fmtData(r.data_prevista)}</td><td>${esc(res.nomes[r.cnpj] || "—")}</td><td>${esc(r.adquirente)}</td><td class='n'>${r.qtd_vendas}</td><td class='n'>${brl(r.esperado)}</td><td class='n'>${brl(r.depositado)}</td><td class='n'>${brl(r.diferenca)}</td><td>${r.data_deposito ? fmtData(r.data_deposito) : "—"}</td><td><span class='tag ${CLASSE[r.status] || ""}'>${esc(r.status)}</span></td></tr>`);
    out.push("</table><h2>Detalhe das ocorrências</h2>");
    const porTipo = new Map();
    for (const o of res.ocorrencias) { if (!porTipo.has(o.tipo)) porTipo.set(o.tipo, []); porTipo.get(o.tipo).push(o); }
    for (const t of [...porTipo.keys()].sort((a, b) => ordemTipo(a) - ordemTipo(b))) {
      const l = porTipo.get(t).slice().sort((a, b) => b.diferenca - a.diferenca);
      out.push(`<details${l.length <= 20 ? " open" : ""}><summary>${esc(t)} (${l.length})</summary><table><tr><th>Data</th><th>Empresa</th><th>Adquirente</th><th>Descrição</th><th>Impacto</th><th>Referência</th></tr>`);
      for (const o of l.slice(0, 500)) out.push(`<tr><td>${fmtData(o.data)}</td><td>${esc(res.nomes[o.cnpj] || "—")}</td><td>${esc(o.adquirente)}</td><td>${esc(o.descricao)}</td><td class='n'>${brl(o.diferenca)}</td><td class='muted'>${esc(o.referencia)}</td></tr>`);
      if (l.length > 500) out.push(`<tr><td colspan='6' class='muted'>… mais ${l.length - 500} no CSV.</td></tr>`);
      out.push("</table></details>");
    }
    out.push("<p class='muted'>Gerado pelo PayMatch. Valores em risco = taxa cobrada acima do contrato + depósitos a menor + depósitos não encontrados.</p>");
    return out.join("");
  }
  relatorioPagina() {
    return this.pagina("Relatório de conciliação", "<p><button type='button' id='baixarRel'>Baixar relatório (HTML)</button></p>" + this.relatorio(), "/relatorio");
  }
  csvExcecoes(q) {
    const cel = (v) => { const s = String(v ?? ""); return /[;"\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const l = [["id", "data", "tipo", "empresa", "cnpj", "adquirente", "descricao", "impacto", "status", "nota", "referencia"]];
    for (const r of this.banco.listaExcecoes(q.tipo || "", q.status || "", this.empresa || q.cnpj || ""))
      l.push([r.id, fmtData(r.data), r.tipo, this.res.nomes[r.cnpj] || "", fmtCnpj(r.cnpj), r.adquirente, r.descricao, PM.dec2(r.impacto * CENT),
        STATUS_EXCECAO[r.status] || r.status, r.nota, r.referencia]);
    return "﻿" + l.map(x => x.map(cel).join(";")).join("\r\n") + "\r\n";
  }
  responder(metodo, caminho, q, form, usuario, referer) {
    if (metodo === "GET") {
      const rotas = {"/": () => this.painel(), "/excecoes": () => this.excecoes(q), "/recebimentos": () => this.recebimentos(), "/arquivos": () => this.arquivos(),
        "/taxas": () => this.taxas(q), "/cadastro": () => this.cadastro(), "/auditoria": () => this.auditoria(), "/relatorio": () => this.relatorioPagina()};
      if (caminho === "/entrar") return {corpo: this.entrar()};
      if (this.empresa === null && caminho !== "/cadastro") return {corpo: this.entrar()};
      if (rotas[caminho]) return {corpo: rotas[caminho]()};
      if (caminho === "/meses") return {corpo: this.meses()};
      const m = caminho.match(/^\/meses\/(\d{4}-\d{2})$/);
      if (m) return {corpo: this.mesPagina(m[1])};
      if (caminho === "/exportar/excecoes.csv") return {baixar: "excecoes.csv", corpo: this.csvExcecoes(q)};
      return {corpo: this.pagina("Não encontrado", "<p>Página não encontrada.</p>", "")};
    }
    if (caminho === "/entrar") { this.escolher(soDigitos(form.empresa || "")); return {redirecionar: "/"}; }
    if (caminho.startsWith("/excecoes/")) {
      let rec = null;
      if ((form.recuperado || "").trim()) { try { rec = dinheiro(form.recuperado); } catch (e) { rec = null; } }
      this.banco.mudarStatus(+caminho.split("/").pop(), form.status || "aberta", (form.nota || "").trim(), usuario, rec);
      return {redirecionar: referer || "/excecoes"};
    }
    if (caminho === "/taxas") return {corpo: this.salvarTaxas(form, usuario)};
    if (caminho === "/cadastro") return {corpo: this.salvarCadastro(form, usuario)};
    if (caminho.startsWith("/desfazer/")) { this.banco.desfazer(+caminho.split("/").pop(), usuario); return {redirecionar: "/auditoria"}; }
    return {corpo: this.pagina("Não encontrado", "<p>Página não encontrada.</p>", "")};
  }
  painelImportacao(resultados) {
    this.atualizar();
    const s = this.ultimaSync, erro = resultados.some(r => r.status === "erro");
    const itens = resultados.map(r => `<li><b>${esc(r.arquivo)}</b>: ${esc(r.mensagem)}</li>`).join("");
    return this.painel(`<div class='msg${erro ? " erro" : ""}'><ul>${itens}</ul>Reconciliação: ${s.novas || 0} exceções novas, ${s.resolvidas_auto || 0} resolvidas automaticamente.</div>`);
  }
}

// registros guardados por arquivo (formato compacto: nomes dos campos uma vez)
const CAMPOS = {
  V: ["adquirente", "estabelecimento", "data_venda", "bandeira", "produto", "parcelas", "parcela", "bruto", "taxa_cobrada", "liquido", "data_prevista",
    "nsu", "autorizacao", "id_transacao", "cartao", "cnpj", "origem", "fonte", "descricao_extra"],
  C: ["banco", "conta", "data", "valor", "descricao", "fitid", "adquirente", "cnpj", "bandeira", "produto", "tarifa", "origem"],
  P: ["adquirente", "estabelecimento", "cnpj", "data_vencimento", "data_pagamento", "valor", "bandeira", "produto", "banco", "agencia", "conta",
    "id_pagamento", "status", "origem"],
};
function registrosParaJSON(classe, regs) {
  return JSON.stringify({v: "js-1", classe, campos: CAMPOS[classe], linhas: regs.map(r => CAMPOS[classe].map(c => r[c] ?? null))});
}
function registrosDeJSON(texto) {
  const d = JSON.parse(texto);
  return d.linhas.map(l => { const o = {}; d.campos.forEach((c, i) => o[c] = l[i]); if (d.classe === "C") { o.usado = false; o.tarifa = o.tarifa || 0; } return o; });
}

const X = {App, Banco, taxasPraticadas, secaoTaxas, registrosParaJSON, registrosDeJSON, esc, STATUS_EXCECAO};
if (nodejs) module.exports = X; else raiz.PMPlataforma = X;
})(typeof window !== "undefined" ? window : globalThis);
