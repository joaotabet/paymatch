/* PayMatch — dados (arquivos, exceções, taxas, auditoria) e telas. Sem dependência do navegador:
 * a mesma classe roda no Node para os testes. Porta de paymatch/db.py, web.py e relatorio.py. */
(function (raiz) {
"use strict";
const nodejs = typeof module !== "undefined" && module.exports;
const PM = nodejs ? require("./nucleo.js") : raiz.PM;
const {brl, fmtData, fmtDM, T, S, dinheiro, decStr, soDigitos, qc, paraCentavos, CENT, Taxa, Config, tupla, soma, minD, maxD, razao} = PM;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;"}[c]));
const STATUS_EXCECAO = {aberta: "Aberta", contestacao: "Em contestação", recuperada: "Valor recuperado", manual: "Conciliado manualmente",
  resolvida: "Resolvida", ignorada: "Justificado (sem ação)", nao_aplica: "Não se aplica", auto: "Resolvida pela reconciliação"};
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


// ================================================================ gráficos (SVG e HTML, sem bibliotecas)
const MODAL = [["credito", "Crédito", "var(--s-credito)"], ["debito", "Débito", "var(--s-debito)"], ["pix", "Pix", "var(--s-pix)"], ["outros", "Voucher e outros", "var(--s-outros)"]];
const grupoModal = (p) => p === "pix" ? "pix" : p === "debito" ? "debito" : (p === "credito" || p === "credito_prepago") ? "credito" : "outros";
const vendasReais = (res) => res.vendas.filter(v => v.fonte !== "recebivel" && v.bruto > 0 && !["aluguel", "ajuste"].includes(v.produto));
const DIAS_SEM = ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"];
const diaSem = (d) => DIAS_SEM[new Date(d + "T12:00").getDay()];
function curto(m) { // R$ 12,3 mil / R$ 1,2 mi (eixos)
  const r = m / 1e6, a = Math.abs(r);
  if (a >= 1e6) return "R$ " + (r / 1e6).toFixed(a >= 1e7 ? 0 : 1).replace(".", ",") + " mi";
  if (a >= 1e3) return "R$ " + (r / 1e3).toFixed(a >= 1e4 ? 0 : 1).replace(".", ",") + " mil";
  return "R$ " + Math.round(r);
}
function tetoBonito(v) { if (v <= 0) return 1; const e = Math.pow(10, Math.floor(Math.log10(v))), f = v / e; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * e; }
function legenda(series, totais) {
  return "<div class='legenda'>" + series.map(([k, n, c]) => `<span><i style='background:${c}'></i>${esc(n)}${totais ? ` <b>${brl(totais[k] || 0)}</b>` : ""}</span>`).join("") + "</div>";
}
// colunas empilhadas por dia: dias = [d...], valor(d, k) em micros
function colunas(dias, series, valor, {altura = 270, largura = 640, rotulo = fmtData} = {}) {
  const W = largura, H = altura, ml = 62, mr = 6, mt = 8, mb = 26, n = Math.max(dias.length, 1);
  const tot = dias.map(d => series.reduce((a, [k]) => a + Math.max(0, valor(d, k)), 0));
  const max = tetoBonito(Math.max(...tot, 1)), ph = H - mt - mb, slot = (W - ml - mr) / n, bw = Math.max(2, Math.min(34, slot * 0.7));
  const y = (v) => mt + ph - v / max * ph, out = [`<svg class='graf' viewBox='0 0 ${W} ${H}' role='img'>`];
  for (let i = 0; i <= 4; i++) { const v = max * i / 4, yy = y(v).toFixed(1);
    out.push(`<line class='${i ? "grade" : "eixo"}' x1='${ml}' x2='${W - mr}' y1='${yy}' y2='${yy}'/><text x='${ml - 8}' y='${(+yy + 4).toFixed(1)}' text-anchor='end'>${curto(v)}</text>`); }
  const passo = Math.ceil(n / (W / 70));
  dias.forEach((d, i) => {
    const x = ml + slot * i + (slot - bw) / 2;
    let base = 0;
    const segs = series.map(([k, , c]) => [c, Math.max(0, valor(d, k))]).filter(([, v]) => v > 0);
    segs.forEach(([c, v], j) => {
      const y0 = y(base), y1 = y(base + v), topo = j === segs.length - 1, h = Math.max(0, y0 - y1 - (j > 0 ? 2 : 0));
      const yb = y0 - (j > 0 ? 2 : 0);
      if (h <= 0) { base += v; return; }
      if (topo) { const r = Math.min(4, bw / 2, h);
        out.push(`<path fill='${c}' d='M${x.toFixed(1)},${yb.toFixed(1)}V${(yb - h + r).toFixed(1)}Q${x.toFixed(1)},${(yb - h).toFixed(1)} ${(x + r).toFixed(1)},${(yb - h).toFixed(1)}H${(x + bw - r).toFixed(1)}Q${(x + bw).toFixed(1)},${(yb - h).toFixed(1)} ${(x + bw).toFixed(1)},${(yb - h + r).toFixed(1)}V${yb.toFixed(1)}Z'/>`);
      } else out.push(`<rect fill='${c}' x='${x.toFixed(1)}' y='${(yb - h).toFixed(1)}' width='${bw.toFixed(1)}' height='${h.toFixed(1)}'/>`);
      base += v;
    });
    if (i % passo === 0) out.push(`<text x='${(ml + slot * i + slot / 2).toFixed(1)}' y='${H - 8}' text-anchor='middle'>${esc(fmtDM(d))}</text>`);
    const dica = `${rotulo(d)} (${diaSem(d)})\n` + series.map(([k, nome]) => `${nome}: ${brl(valor(d, k))}`).join("\n") + (series.length > 1 ? `\nTotal: ${brl(tot[i])}` : "");
    out.push(`<rect class='alvo' x='${(ml + slot * i).toFixed(1)}' y='${mt}' width='${slot.toFixed(1)}' height='${ph}' data-tip='${esc(dica)}'/>`);
  });
  out.push("</svg>");
  return out.join("");
}
// barras horizontais em HTML: itens = [{rot, valor, texto, cor, info}]
function barrasH(itens, max) {
  const m = max || Math.max(...itens.map(i => i.valor), 1);
  return "<div class='barras'>" + itens.map(i => `<div class='barra-l' data-tip='${esc(i.dica || "")}'><div class='top'><span>${esc(i.rot)}</span><b>${esc(i.texto)}</b></div>` +
    `<div class='trilho'><i style='width:${Math.max(1.5, i.valor / m * 100).toFixed(1)}%;background:${i.cor}'></i></div>${i.info ? `<div class='info'>${i.info}</div>` : ""}</div>`).join("") + "</div>";
}
function porModalidade(res) {
  const vs = vendasReais(res), dias = new Map(), tot = {}, linhas = new Map();
  for (const v of vs) {
    const g = grupoModal(v.produto), d = v.data_venda;
    if (!dias.has(d)) dias.set(d, {}); dias.get(d)[g] = (dias.get(d)[g] || 0) + v.bruto; tot[g] = (tot[g] || 0) + v.bruto;
    for (const adq of ["", v.adquirente]) {
      const k = tupla(g, adq);
      if (!linhas.has(k)) linhas.set(k, {g, adq, qtd: 0, bruto: 0, taxa: 0, liq: 0});
      const l = linhas.get(k); l.qtd++; l.bruto += v.bruto; l.taxa += (v._tarifa_conta ?? v.taxa_cobrada); l.liq += v.liquido;
    }
  }
  return {vs, dias, tot, linhas, total: soma(vs, v => v.bruto)};
}
function secaoModalidades(res, titulo = "Vendas por modalidade") {
  const m = porModalidade(res);
  if (!m.vs.length) return "";
  const series = MODAL.filter(([k]) => m.tot[k]), ds = [...m.dias.keys()].sort();
  const graf = colunas(ds, series, (d, k) => (m.dias.get(d) || {})[k] || 0);
  const mix = "<div class='mix'>" + series.map(([k, n, c]) => `<i style='width:${(m.tot[k] / m.total * 100).toFixed(2)}%;background:${c}' data-tip='${esc(`${n}: ${brl(m.tot[k])} (${pct(m.tot[k], m.total)})`)}'></i>`).join("") + "</div>";
  const lado = barrasH(series.map(([k, n, c]) => { const l = m.linhas.get(tupla(k, "")) || {qtd: 0, bruto: 0, taxa: 0};
    return {rot: n, valor: m.tot[k], texto: `${pct(m.tot[k], m.total)}`, cor: c, info: `${brl(m.tot[k])} · ${milhar(l.qtd)} vendas · taxa efetiva ${pct(l.taxa, l.bruto)}`}; }), m.total);
  const out = [`<div class='grade2'><div class='painel'><h3>${esc(titulo)}</h3><p class='sub'>Valor bruto vendido por dia, separado em crédito, débito e Pix. Passe o mouse sobre um dia para ver os valores.</p>` +
    legenda(series, m.tot) + graf + `</div><div class='painel'><h3>Mix de vendas</h3><p class='sub'>${milhar(m.vs.length)} vendas · ${brl(m.total)} no período</p>${mix}${lado}</div></div>`];
  out.push("<div class='painel' style='padding:0;overflow:hidden'><table style='box-shadow:none;border:0;border-radius:0'><tr><th>Modalidade</th><th>Adquirente</th><th class='n'>Vendas</th><th class='n'>Bruto</th><th class='n'>% do total</th><th class='n'>Taxas</th><th class='n'>Taxa efetiva</th><th class='n'>Líquido</th><th class='n'>Ticket médio</th></tr>");
  for (const [k, n, c] of series) {
    const filhos = [...m.linhas.values()].filter(l => l.g === k && l.adq).sort((a, b) => b.bruto - a.bruto), t = m.linhas.get(tupla(k, ""));
    const linha = (l, nome, adq, forte) => `<tr><td>${forte ? `<span style='display:inline-block;width:10px;height:10px;border-radius:3px;background:${c};margin-right:8px'></span><b>${esc(nome)}</b>` : ""}</td><td>${esc(adq)}</td>` +
      `<td class='n'>${milhar(l.qtd)}</td><td class='n'>${forte ? "<b>" + brl(l.bruto) + "</b>" : brl(l.bruto)}</td><td class='n'>${pct(l.bruto, m.total)}</td><td class='n'>${brl(l.taxa)}</td>` +
      `<td class='n'>${pct(l.taxa, l.bruto)}</td><td class='n'>${brl(l.liq)}</td><td class='n'>${brl(Math.round(l.bruto / l.qtd / CENT) * CENT)}</td></tr>`;
    out.push(linha(t, n, filhos.length > 1 ? "Todas" : (filhos[0] ? titulo_(filhos[0].adq) : ""), true));
    if (filhos.length > 1) for (const f of filhos) out.push(linha(f, "", titulo_(f.adq), false));
  }
  const tt = {qtd: m.vs.length, bruto: m.total, taxa: soma([...m.linhas.values()].filter(l => !l.adq), l => l.taxa), liq: soma([...m.linhas.values()].filter(l => !l.adq), l => l.liq)};
  out.push(`<tr><td><b>Total</b></td><td></td><td class='n'><b>${milhar(tt.qtd)}</b></td><td class='n'><b>${brl(tt.bruto)}</b></td><td class='n'>100%</td><td class='n'><b>${brl(tt.taxa)}</b></td><td class='n'><b>${pct(tt.taxa, tt.bruto)}</b></td><td class='n'><b>${brl(tt.liq)}</b></td><td class='n'>${brl(Math.round(tt.bruto / tt.qtd / CENT) * CENT)}</td></tr></table></div>`);
  return out.join("");
}
const titulo_ = (s) => String(s).replace(/\w\S*/g, w => w[0].toUpperCase() + w.slice(1).toLowerCase());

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
    const emps = this.configJSON.empresas || [], r = this.resTodos;
    const ini = (n) => String(n).replace(/\b(LTDA|ME|EPP|S\/?A|DOS|DAS|DE|DA|DO)\b/gi, "").trim().split(/\s+/).slice(0, 2).map(w => w[0] || "").join("").toUpperCase();
    const card = (cnpj, nome, sub, ok, cls = "") => ok
      ? `<form method='post' action='/entrar' style='margin:0'><input type='hidden' name='empresa' value='${esc(cnpj)}'><button class='empresa ${cls}'><div class='ini'>${esc(ini(nome) || "PM")}</div><b>${esc(nome)}</b><span>${sub}</span></button></form>`
      : `<div class='empresa off'><div class='ini'>${esc(ini(nome))}</div><b>${esc(nome)}</b><span>${sub}</span><a href='/cadastro'>Completar cadastro →</a></div>`;
    const itens = emps.map(e => {
      const c = soDigitos(e.cnpj || "");
      if (!c) return card("", e.nome, "CNPJ ainda não cadastrado", false);
      const n = r ? r.vendas.filter(v => v.cnpj === c && v.fonte !== "recebivel").length : 0;
      const pend = this.banco.painel(c).pendentes;
      return card(c, e.nome, `${fmtCnpj(c)}<br>${milhar(n)} vendas · ${pend} exceção(ões) pendente(s)`, true);
    });
    itens.push(card("", "Todas as empresas", "Visão consolidada do grupo, inclui o que ainda não tem empresa", true, "grupo"));
    return `<div class='entrada'><div class='caixa'><div class='cab'><img src='${raiz.PM_LOGO || ""}' alt='PayMatch'><div><h1>Qual empresa vamos conciliar?</h1>` +
      `<p>Escolha o CNPJ. Dá para trocar a qualquer momento pelo topo da página.</p></div></div>${msg}<div class='escolha'>${itens.join("")}</div></div></div>`;
  }
  pagina(tit, corpo, ativo) {
    const grupos = [["Visão geral", [["/", "Painel", "M3 12l9-8 9 8M5 10v10h5v-6h4v6h5V10"], ["/agenda", "Agenda", "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4"],
        ["/meses", "Meses", "M4 19V9M10 19V5M16 19v-7M22 19H2"], ["/relatorio", "Relatório", "M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6"]]],
      ["Conciliação", [["/recebimentos", "Recebimentos", "M3 7h18v10H3zM7 12h.01M17 12h.01M12 9.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5"],
        ["/excecoes", "Exceções", "M12 3l9 16H3zM12 10v4M12 17h.01"], ["/ajustes", "Ajustes", "M4 7h10M18 7h2M4 17h4M12 17h8M14 5v4M8 15v4"],
        ["/busca", "Busca", "M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14M20 20l-4-4"]]],
      ["Configuração", [["/arquivos", "Arquivos", "M4 4h6l2 2h8v14H4zM12 11v6M9 14l3-3 3 3"], ["/taxas", "Taxas", "M19 5L5 19M7 5a2 2 0 1 1 0 4 2 2 0 0 1 0-4M17 15a2 2 0 1 1 0 4 2 2 0 0 1 0-4"],
        ["/cadastro", "Empresas", "M4 21V5h10v16M14 9h6v12M7 9h3M7 13h3M7 17h3"], ["/auditoria", "Auditoria", "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4"]]]];
    const nav = grupos.map(([g, ls]) => `<b>${g}</b>` + ls.map(([u, t, d]) => `<a href='${u}' class='${u === ativo ? "on" : ""}'><svg viewBox='0 0 24 24'><path d='${d}'/></svg>${t}</a>`).join("")).join("");
    const emp = this.empresa === null ? "" : `<div class='rodape'>Empresa<b>${esc(this.nomeEmpresa())}</b>${this.empresa ? fmtCnpj(this.empresa) : "Visão do grupo"}</div>`;
    const topo = `<header class='topo'><div class='tit'><div class='crumb'>${esc(this.empresa === null ? "PayMatch" : this.nomeEmpresa())}<span class='pill'>Conciliação</span></div><h1>${esc(tit)}</h1></div>` +
      "<form method='get' action='/busca' class='busca'><svg viewBox='0 0 24 24'><path d='M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14M20 20l-4-4'/></svg><input name='q' placeholder='NSU, autorização, cartão ou valor'><button>Buscar</button></form>" +
      (this.empresa === null ? "" : "<a class='trocar' href='/entrar'>Trocar empresa</a>") + "</header>";
    return `<div class='shell'><aside class='side'><a class='logo' href='/'><img src='${raiz.PM_LOGO || ""}' alt='PayMatch'></a><nav>${nav}</nav>${emp}</aside>` +
      `<div class='principal'>${topo}<main>${corpo}</main></div></div>`;
  }
  painel(msg = "") {
    const r = this.res, s = PM.resumo(r), p = this.banco.painel(this.cnpjAtual());
    const venc = r.recebimentos.filter(x => x.status !== S.PREVISTO), auto = venc.filter(x => x.status === S.OK || x.status === S.ATRASADO);
    const vv = soma(venc, x => x.esperado), va = soma(auto, x => x.esperado), pv = vv ? Math.round(va / vv * 100) : 0;
    const dep = soma(venc, x => x.depositado) + soma(r.base.filter(([v]) => r.pix_casados.has(v)), ([v]) => v.bruto - (v._tarifa_conta ?? v.taxa_cobrada));
    const idade = p.mais_antiga ? PM.diasEntre(p.mais_antiga, hojeLocal()) : 0;
    const m = porModalidade(r), taxasV = soma(m.vs, v => v._tarifa_conta ?? v.taxa_cobrada), ag = this.agendaDados(hojeLocal(), 30);
    const datas = m.vs.map(v => v.data_venda), periodo = datas.length ? `${fmtData(minD(datas))} a ${fmtData(maxD(datas))}` : "sem vendas";
    const usadas = new Set(r.vendas.map(v => v.adquirente));
    const faltam = ADQUIRENTES.filter(([a]) => usadas.has(a) && !this.banco.taxas(a).length);
    const aviso = faltam.length ? `<div class='msg erro'>Cadastre as taxas contratadas de ${esc(faltam.map(x => x[1]).join(", "))} para o PayMatch conferir se a cobrança está certa. <a href='/taxas?adquirente=${faltam[0][0]}'>Cadastrar taxas</a></div>` : "";
    const semEmpresa = this.cfg.empresas.length ? "" : "<div class='msg erro'>Cadastre as empresas, os códigos nas adquirentes e as contas bancárias na aba <a href='/cadastro'>Empresas</a>.</div>";
    const kpi = (r_, v, s_, cls = "") => `<div class='kpi ${cls}'><div class='r'>${r_}</div><div class='v'>${v}</div><div class='s'>${s_}</div></div>`;
    const out = [msg, semEmpresa, aviso, "<div class='cards'>",
      kpi("Vendido (bruto)", brl(m.total), `${milhar(m.vs.length)} vendas · ${periodo}`, "destaque"),
      kpi("Taxas pagas", brl(taxasV), `taxa efetiva <b>${pct(taxasV, m.total)}</b>`),
      kpi("Depositado e conferido", brl(dep), `<b>${pv}%</b> conciliado automaticamente`),
      kpi("Exceções pendentes", `${p.pendentes} · ${brl(p.valor_pendente)}`, p.mais_antiga ? `a mais antiga tem ${idade} dias` : "nada pendente", p.pendentes ? "alerta" : ""),
      kpi("A receber em 30 dias", brl(ag.total), `<a href='/agenda'>ver agenda</a>`), "</div>", this.recuperometro()];
    out.push(secaoModalidades(r, "Vendas por dia"));
    // taxa efetiva por adquirente e modalidade × contratada
    const d = taxasPraticadas(r), porAm = new Map();
    for (const ln of d.linhas.values()) { const [adq, , prod] = ln.chave, k = tupla(adq, grupoModal(prod)); if (!porAm.has(k)) porAm.set(k, {adq, g: grupoModal(prod), bruto: 0, taxa: 0, contr: 0});
      const a = porAm.get(k); a.bruto += ln.bruto; a.taxa += ln.taxa; a.contr += ln.contratada_rs; }
    const itensT = [...porAm.values()].filter(a => a.bruto > 0).sort((a, b) => b.bruto - a.bruto).map(a => {
      const ef = a.taxa / a.bruto * 100, ct = a.contr ? a.contr / a.bruto * 100 : null, cor = (MODAL.find(x => x[0] === a.g) || MODAL[3])[2];
      return {rot: `${titulo(a.adq)} · ${(MODAL.find(x => x[0] === a.g) || MODAL[3])[1]}`, valor: ef, texto: ef.toFixed(2).replace(".", ",") + "%", cor,
        info: `${brl(a.taxa)} sobre ${brl(a.bruto)}` + (ct !== null ? ` · contratada ${ct.toFixed(2).replace(".", ",")}%` + (a.taxa - a.contr > 5 * CENT ? " <b style='color:var(--vermelho)'>acima do contrato</b>" : " <span style='color:var(--verde-esc)'>✓ dentro do contrato</span>") : "")};
    });
    const prox = [...ag.dias.entries()].sort().slice(0, 7);
    const maxP = Math.max(...prox.map(([, v]) => v), 1);
    out.push(`<div class='grade2i'><div class='painel'><h3>Taxa efetiva por adquirente</h3><p class='sub'>Quanto cada adquirente cobrou de fato, nos pagamentos já conferidos com o extrato.</p>${itensT.length ? barrasH(itensT, Math.max(...itensT.map(i => i.valor)) * 1.1) : "<p class='muted'>Sem pagamentos conferidos ainda.</p>"}</div>` +
      `<div class='painel'><h3>Próximos recebimentos</h3><p class='sub'>O que as adquirentes devem depositar nos próximos dias. <a href='/agenda'>Agenda completa</a></p>` +
      (prox.length ? barrasH(prox.map(([dd, v]) => ({rot: `${fmtData(dd)} · ${diaSem(dd)}`, valor: v, texto: brl(v), cor: "var(--azul3)"})), maxP)
        : `<p class='muted'>Nada previsto para os próximos 30 dias com os arquivos enviados${ag.semExtrato.length ? `. Há ${ag.semExtrato.length} pagamento(s) vencido(s) sem extrato (${brl(soma(ag.semExtrato, x => x.esperado))}).` : "."}</p>`) + "</div></div>");
    out.push("<div class='box'><b>Importar arquivos</b><p class='muted'>Relatórios de vendas e recebíveis da Stone e da Cielo (CSV), comprovantes de pagamento da Stone (.xls), extrato da conta Stone (PDF) e extratos do Itaú e do Bradesco (OFX ou PDF). Pode mandar vários de uma vez e de meses diferentes; arquivos repetidos são ignorados.</p>" +
      "<form class='inline' method='post' action='/importar' enctype='multipart/form-data'><input type='file' name='arquivos' multiple required accept='.csv,.xls,.txt,.ofx,.pdf'><button>Importar e conciliar</button></form></div>");
    out.push("<h2>Exceções pendentes por tipo</h2><table><tr><th>Tipo</th><th class='n'>Qtd</th><th class='n'>Impacto</th></tr>");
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
    const colEmp = !this.empresa;
    const out = [filtro, `<p class='muted'>${linhas.length} exceção(ões)</p><table><tr><th>Data</th><th>Tipo</th>${colEmp ? "<th>Empresa</th>" : ""}<th>Adq.</th><th>Descrição</th><th>Impacto</th><th>Status</th><th>Ação</th></tr>`];
    const cls = {aberta: "dv", contestacao: "at", recuperada: "ok", manual: "ok", resolvida: "ok", ignorada: "pv", nao_aplica: "pv", auto: "ok"};
    for (const r of linhas.slice(0, 1000)) {
      const acoes = Object.entries(STATUS_EXCECAO).filter(([k]) => k !== "auto").map(([k, v]) => opt(k, r.status, v)).join("");
      out.push(`<tr><td>${fmtData(r.data)}</td><td>${esc(r.tipo)}</td>${colEmp ? `<td>${esc(this.res.nomes[r.cnpj] || "—")}</td>` : ""}<td>${esc(titulo(r.adquirente))}</td>` +
        `<td>${esc(r.descricao)}<div class='muted'>${esc(r.referencia || "")}</div></td><td class='n'>${brl(r.impacto * CENT)}</td>` +
        `<td><span class='tag ${cls[r.status] || ""}'>${esc(STATUS_EXCECAO[r.status] || r.status)}</span>${r.nota ? `<div class='muted'>${esc(r.nota)}</div>` : ""}</td>` +
        `<td><form class='acao' method='post' action='/excecoes/${r.id}'><select name='status'>${acoes}</select><input name='nota' placeholder='Nota ou motivo'>` +
        `<input name='recuperado' placeholder='R$ recuperado'><button class='sec' style='grid-column:1/-1'>Salvar</button></form></td></tr>`);
    }
    if (linhas.length > 1000) out.push(`<tr><td colspan='8' class='muted'>… mais ${linhas.length - 1000} no CSV.</td></tr>`);
    out.push("</table>");
    return this.pagina("Exceções", out.join(""), "/excecoes");
  }
  recebimentos() {
    const out = ["<p class='muted'>Clique na data para ver de quais vendas veio cada pagamento.</p><table><tr><th>Previsto</th><th>Empresa</th><th>Adquirente</th><th>Vendas</th><th>Esperado</th><th>Depositado</th><th>Diferença</th><th>Crédito</th><th>Status</th></tr>"];
    const idx = new Map(this.res.recebimentos.map((r, i) => [r, i])), {qtd} = this.indices();
    const l = this.res.recebimentos.slice().sort((a, b) => a.data_prevista < b.data_prevista ? 1 : a.data_prevista > b.data_prevista ? -1 : 0);
    for (const x of l) {
      let cred = x.creditos.map(c => `${esc(c.banco)} ${esc(c.conta)} ${fmtDM(c.data)} ${brl(c.valor)}`).join("<br>");
      if (x.pagamento) { const p = x.pagamento; cred = `repasse ${esc(p.produto)} ${esc(p.bandeira)} <span class='muted'>${esc(p.id_pagamento)}</span>` + (cred ? `<br>${cred}` : ""); }
      out.push(`<tr><td><a href='/deposito?i=${idx.get(x)}'>${fmtData(x.data_prevista)}</a></td><td>${esc(this.res.nomes[x.cnpj] || "—")}</td><td>${esc(x.adquirente)}</td><td class='n'>${qtd.get(idx.get(x)) || x.qtd_vendas || "—"}</td>` +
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
  // ---- recuperômetro: dinheiro que voltou por causa da conciliação
  recuperometro(compacto = false) {
    const ex = this.banco.excecoes.filter(x => !this.empresa || x.cnpj === this.empresa);
    const mes = hojeLocal().slice(0, 7);
    const rec = ex.filter(x => x.status === "recuperada");
    const total = soma(rec, x => x.recuperado * CENT), noMes = soma(rec.filter(x => String(x.atualizada_em || "").slice(0, 7) === mes), x => x.recuperado * CENT);
    const cont = ex.filter(x => x.status === "contestacao"), emCont = soma(cont, x => Math.max(0, x.impacto) * CENT);
    const abertas = soma(ex.filter(x => x.status === "aberta"), x => Math.max(0, x.impacto) * CENT);
    const css = "background:linear-gradient(90deg,var(--azul),#0b3a73);color:#fff;border-radius:12px;padding:16px 20px;margin:0 0 16px;display:flex;flex-wrap:wrap;gap:22px;align-items:center";
    const item = (r, v, sub) => `<div><div style='font-size:12px;color:#c9d6ea'>${r}</div><div style='font:700 22px Montserrat,Inter,sans-serif'>${v}</div>${sub ? `<div style='font-size:12px;color:#c9d6ea'>${sub}</div>` : ""}</div>`;
    return `<div style='${css}'><div style='font:700 15px Montserrat,Inter,sans-serif;color:#9be070;margin-right:6px'>Recuperômetro</div>` +
      item("Recuperado acumulado", brl(total), `${rec.length} caso(s)`) + item("Recuperado neste mês", brl(noMes), "") +
      item("Em contestação", brl(emCont), `${cont.length} caso(s)`) + item("A cobrar (abertas)", brl(abertas), "") +
      (compacto ? "" : "<div style='margin-left:auto;font-size:11.5px;line-height:1.4;color:#c9d6ea;max-width:300px'>Marque a exceção como <b>Valor recuperado</b> e informe o valor quando a adquirente devolver o dinheiro.</div>") + "</div>";
  }
  // ---- ligação venda → depósito, data prevista e conta de destino
  indices() {
    if (this._idx && this._idx.res === this.res) return this._idx;
    const res = this.res, pr = (p) => p === "debito" ? "debito" : "credito";
    const chaveR = new Map();
    res.recebimentos.forEach((r, i) => {
      const k = r.pagamento ? tupla(r.adquirente, r.cnpj, r.data_prevista, r.pagamento.bandeira, pr(r.pagamento.produto)) : tupla(r.adquirente, r.cnpj, r.data_prevista);
      if (!chaveR.has(k)) chaveR.set(k, []); chaveR.get(k).push(i);
    });
    const dp = new Map(), receb = new Map(), gemeas = new Map(), qtd = new Map();
    const chaveV = (v) => tupla(v.adquirente, v.data_venda, v.id_transacao || v.nsu || "", v.parcela || 1, v.bruto);
    const daVenda = new Map(); // linha do relatório de recebíveis -> venda original (tem autorização e cartão)
    for (const [v, d] of res.base) {
      dp.set(v, d); gemeas.set(chaveV(v), v);
      if (v.produto === "pix") continue;
      const ks = [tupla(v.adquirente, v.cnpj, d, v.bandeira, pr(v.produto)), tupla(v.adquirente, v.cnpj, d)];
      for (const k of ks) if (chaveR.has(k)) { receb.set(v, chaveR.get(k)); for (const i of chaveR.get(k)) qtd.set(i, (qtd.get(i) || 0) + 1); break; }
    }
    // a venda do relatório de vendas pode ter sido trocada pela linha do relatório de recebíveis: acha a "gêmea"
    for (const v of res.vendas) if (!dp.has(v)) { const g = gemeas.get(chaveV(v)); if (g) { dp.set(v, dp.get(g)); daVenda.set(g, v); if (receb.has(g)) receb.set(v, receb.get(g)); } }
    const contas = new Map(); // adquirente|cnpj -> conta mais usada
    for (const r of res.recebimentos) for (const c of r.creditos) {
      const k = tupla(r.adquirente, r.cnpj), nome = `${titulo(c.banco || "")} ${c.conta || ""}`.trim();
      if (!contas.has(k)) contas.set(k, new Map());
      contas.get(k).set(nome, (contas.get(k).get(nome) || 0) + 1);
    }
    const contaDe = (adq, cnpj) => { const m = contas.get(tupla(adq, cnpj)); return m ? [...m.entries()].sort((a, b) => b[1] - a[1])[0][0] : "conta não identificada"; };
    this._idx = {res, dp, receb, contaDe, qtd, daVenda};
    return this._idx;
  }
  previsto(v) { // data em que a venda deve ser paga
    const {dp} = this.indices();
    if (dp.has(v)) return dp.get(v);
    if (v.data_prevista) return v.data_prevista;
    const t = this.res.cfg.taxaPara(v.adquirente, v.produto, v.bandeira, v.cnpj, v.parcelas || 1, v.data_venda);
    return t ? t.dataPagamento(v.data_venda, v.parcela || 1) : null;
  }
  // ---- agenda de recebíveis
  agendaDados(de, dias) {
    const ate = PM.somarDias(de, dias - 1), {contaDe} = this.indices(), linhas = new Map(), dias_ = new Map(), bancos = new Map(), porModal = new Map();
    let total = 0, n = 0;
    for (const v of this.res.vendas) {
      if (v.produto === "pix") continue;
      if (v.fonte === "recebivel" && !["aluguel", "ajuste"].includes(v.produto)) continue;
      const d = this.previsto(v);
      if (!d || d < de || d > ate) continue;
      const conta = contaDe(v.adquirente, v.cnpj), k = tupla(d, conta, v.adquirente, v.bandeira, v.produto), g = grupoModal(v.produto);
      if (!linhas.has(k)) linhas.set(k, {d, conta, adq: v.adquirente, band: v.bandeira, prod: v.produto, qtd: 0, bruto: 0, liq: 0});
      const l = linhas.get(k); l.qtd++; l.bruto += v.bruto; l.liq += v.liquido;
      dias_.set(d, (dias_.get(d) || 0) + v.liquido); bancos.set(conta, (bancos.get(conta) || 0) + v.liquido); total += v.liquido; n++;
      const km = tupla(d, ["aluguel", "ajuste"].includes(v.produto) || v.bruto < 0 ? "outros" : g); porModal.set(km, (porModal.get(km) || 0) + v.liquido);
    }
    const semExtrato = this.res.recebimentos.filter(r => r.status === S.PREVISTO && r.data_prevista < de);
    return {de, ate, linhas, dias: dias_, bancos, total, n, semExtrato, porModal};
  }
  agenda(q = {}) {
    const de = PM.data(q.de || "") || hojeLocal(), dias = Math.min(90, Math.max(1, +(q.dias || 30)));
    const A = this.agendaDados(de, dias), {ate, linhas, bancos, total, n, semExtrato} = A, dias_ = A.dias;
    const prox = (k) => soma([...dias_.entries()].filter(([d]) => d <= PM.somarDias(de, k - 1)), ([, x]) => x);
    const out = [`<div class='box'><b>Agenda de recebíveis</b><p class='muted'>O que as adquirentes devem depositar de ${fmtData(de)} a ${fmtData(ate)}, pelos relatórios de vendas e recebíveis enviados. ` +
      "Vendas a crédito sem data informada usam o prazo contratado. Valores líquidos (já sem a taxa).</p>" +
      `<form method='get' action='/agenda' class='inline'>A partir de <input type='date' name='de' value='${de}'> por <select name='dias'>` +
      [7, 15, 30, 60, 90].map(x => `<option value='${x}'${x === dias ? " selected" : ""}>${x} dias</option>`).join("") + "</select><button class='sec'>Ver</button></form></div>"];
    out.push("<div class='cards'>" + [["Próximos 7 dias", brl(prox(7)), "destaque"], ["Próximos 15 dias", brl(prox(15)), ""], [`Total em ${dias} dias`, brl(total), ""], ["Vendas na agenda", milhar(n), ""]]
      .map(([a, b, c]) => `<div class='kpi ${c}'><div class='r'>${a}</div><div class='v'>${b}</div></div>`).join("") + "</div>");
    if (semExtrato.length) out.push(`<div class='msg erro'>${semExtrato.length} pagamento(s) já vencidos (${brl(soma(semExtrato, r => r.esperado))}) ainda não têm extrato bancário que cubra a data. Envie os extratos para conferir. <a href='/recebimentos'>Ver recebimentos</a></div>`);
    if (!n) out.push("<p class='muted'>Nada previsto neste período com os arquivos enviados. Para a agenda ficar completa, envie os relatórios de vendas e recebíveis mais recentes.</p>");
    else {
      const ds = []; for (let d = de; d <= ate; d = PM.somarDias(d, 1)) ds.push(d);
      const series = MODAL.map(x => x[0] === "outros" ? ["outros", "Ajustes e descontos", x[2]] : x).filter(([k]) => ds.some(d => A.porModal.get(tupla(d, k))) && k !== "pix");
      const tot = {}; for (const [k] of series) tot[k] = soma(ds, d => A.porModal.get(tupla(d, k)) || 0);
      out.push(`<div class='painel'><h3>Recebimentos previstos por dia</h3><p class='sub'>Valor líquido que deve cair em conta, por modalidade.</p>${legenda(series, tot)}${colunas(ds, series, (d, k) => A.porModal.get(tupla(d, k)) || 0, {largura: 1000, altura: 280})}</div>`);
      const contas = [...bancos.keys()].sort();
      out.push("<h2>Por dia e conta</h2><div style='overflow-x:auto'><table><tr><th>Data</th>" + contas.map(c => `<th class='n'>${esc(c)}</th>`).join("") + "<th class='n'>Total do dia</th></tr>");
      const porDia = new Map();
      for (const l of linhas.values()) { if (!porDia.has(l.d)) porDia.set(l.d, new Map()); const m = porDia.get(l.d); m.set(l.conta, (m.get(l.conta) || 0) + l.liq); }
      for (const d of [...porDia.keys()].sort()) {
        const m = porDia.get(d);
        out.push(`<tr><td>${fmtData(d)} <span class='muted'>${diaSem(d)}</span></td>` + contas.map(c => `<td class='n'>${m.has(c) ? brl(m.get(c)) : "—"}</td>`).join("") + `<td class='n'><b>${brl(dias_.get(d))}</b></td></tr>`);
      }
      out.push("<tr><td><b>Total</b></td>" + contas.map(c => `<td class='n'><b>${brl(bancos.get(c))}</b></td>`).join("") + `<td class='n'><b>${brl(total)}</b></td></tr></table></div>`);
      out.push("<h2>Detalhe por adquirente e bandeira</h2><table><tr><th>Data</th><th>Conta</th><th>Adquirente</th><th>Bandeira</th><th>Modalidade</th><th class='n'>Vendas</th><th class='n'>Bruto</th><th class='n'>Líquido</th></tr>");
      for (const l of [...linhas.values()].sort((a, b) => PM.cmp([a.d, a.conta, a.adq, a.band], [b.d, b.conta, b.adq, b.band])))
        out.push(`<tr><td>${fmtData(l.d)}</td><td>${esc(l.conta)}</td><td>${esc(titulo(l.adq))}</td><td>${esc(titulo(l.band))}</td><td>${esc(NOME_PRODUTO[l.prod] || l.prod)}</td>` +
          `<td class='n'>${l.qtd}</td><td class='n'>${brl(l.bruto)}</td><td class='n'>${brl(l.liq)}</td></tr>`);
      out.push("</table>");
    }
    return this.pagina("Agenda de recebíveis", out.join(""), "/agenda");
  }
  // ---- detalhe de um depósito
  deposito(q = {}) {
    const i = +q.i, r = this.res.recebimentos[i];
    if (!r) return this.pagina("Depósito", "<p>Depósito não encontrado. <a href='/recebimentos'>Voltar aos recebimentos</a></p>", "/recebimentos");
    const {receb} = this.indices();
    const vendas = this.res.base.map(([v]) => v).filter(v => (receb.get(v) || []).includes(i)).sort((a, b) => PM.cmp([a.data_venda, a.bandeira, a.nsu || ""], [b.data_venda, b.bandeira, b.nsu || ""]));
    const pos = vendas.filter(v => v.bruto > 0 && !["aluguel", "ajuste"].includes(v.produto)), canc = vendas.filter(v => v.bruto < 0 && !["aluguel", "ajuste"].includes(v.produto));
    const alug = vendas.filter(v => v.produto === "aluguel"), ajus = vendas.filter(v => v.produto === "ajuste");
    const bruto = soma(pos, v => v.bruto), taxas = soma(pos, v => v.taxa_cobrada), liq = soma(vendas, v => v.liquido);
    const out = ["<p><a href='/recebimentos'>← recebimentos</a></p>"];
    const p = r.pagamento;
    out.push(`<div class='box'><b>${esc(titulo(r.adquirente))} · previsto para ${fmtData(r.data_prevista)}</b> <span class='tag ${CLASSE[r.status] || ""}'>${esc(r.status)}</span>` +
      `<p class='muted'>${esc(this.res.nomes[r.cnpj] || "—")} · ${fmtCnpj(r.cnpj)}${p ? ` · repasse ${esc(NOME_PRODUTO[p.produto] || p.produto)} ${esc(titulo(p.bandeira))} nº ${esc(p.id_pagamento || "—")}` : ""}</p>`);
    out.push("<table class='ponte'>" + [["Vendas (bruto)", `${brl(bruto)} · ${pos.length} vendas`, ""], ["Taxas", `− ${brl(taxas)} (${pct(taxas, bruto)})`, "alerta"],
      ...(canc.length ? [["Cancelamentos e estornos", `− ${brl(-soma(canc, v => v.liquido))} · ${canc.length}`, "alerta"]] : []),
      ...(alug.length ? [["Aluguel de máquina", `− ${brl(-soma(alug, v => v.liquido))}`, "alerta"]] : []),
      ...(ajus.length ? [["Outros ajustes", brl(soma(ajus, v => v.liquido)), "alerta"]] : []),
      ["Líquido das vendas", brl(liq), ""], ["Esperado pela adquirente", brl(r.esperado), ""], ["Depositado", brl(r.depositado), ""], ["Diferença", brl(r.diferenca), Math.abs(r.diferenca) > 5 * CENT ? "alerta" : ""]]
      .map(([a, b, c]) => `<tr class='${c}'><td>${esc(a)}</td><td class='n'>${esc(b)}</td></tr>`).join("") + "</table>");
    if (r.creditos.length) out.push("<h2>Crédito no extrato</h2><table><tr><th>Data</th><th>Banco</th><th>Conta</th><th>Histórico</th><th>Valor</th></tr>" +
      r.creditos.map(c => `<tr><td>${fmtData(c.data)}</td><td>${esc(titulo(c.banco || ""))}</td><td>${esc(c.conta || "")}</td><td>${esc(c.descricao || "")}</td><td class='n'>${brl(c.valor)}</td></tr>`).join("") + "</table>");
    else out.push(`<p class='muted'>${r.status === S.PREVISTO ? "Ainda não há extrato bancário que cubra esta data." : "Nenhum crédito do extrato foi ligado a este pagamento."}</p>`);
    out.push("</div>");
    if (!vendas.length) out.push("<p class='muted'>As vendas deste pagamento não estão nos relatórios enviados (provavelmente são de um mês anterior). Envie o relatório de vendas do período para ver a composição.</p>");
    else {
      out.push(`<h2>Vendas que formam este pagamento (${vendas.length})</h2>` + this.tabelaVendas(vendas.slice(0, 1500)));
      if (vendas.length > 1500) out.push(`<p class='muted'>… mais ${vendas.length - 1500} vendas.</p>`);
    }
    return this.pagina("Detalhe do depósito", out.join(""), "/recebimentos");
  }
  tabelaVendas(vendas, comDeposito = false) {
    const {receb, daVenda} = this.indices(), res = this.res;
    vendas = vendas.map(v => { const o = daVenda.get(v); return o ? Object.assign({}, v, {autorizacao: v.autorizacao || o.autorizacao, cartao: v.cartao || o.cartao, nsu: v.nsu || o.nsu, _orig: v}) : v; });
    const out = ["<div style='overflow-x:auto'><table><tr><th>Venda</th><th>Bandeira</th><th>Modalidade</th><th>Parc.</th><th>NSU</th><th>Autorização</th><th>Cartão</th><th>Bruto</th><th>Taxa</th><th>%</th><th>Contratada</th><th>Líquido</th>" +
      (comDeposito ? "<th>Pagamento</th>" : "") + "</tr>"];
    for (const v of vendas) {
      const t = ["aluguel", "ajuste"].includes(v.produto) ? null : res.cfg.taxaPara(v.adquirente, v.produto, v.bandeira, v.cnpj, v.parcelas || 1, v.data_venda);
      const efet = v.bruto ? razao(v.taxa_cobrada, v.bruto) : null;
      const acima = t && v.bruto > 0 && v.taxa_cobrada - PM.taxaSobre(v.bruto, t.taxa, t.tarifa) > res.cfg.tolerancia_taxa;
      let dep = "";
      if (comDeposito) {
        const is = receb.get(v._orig || v) || [], d = this.previsto(v._orig || v);
        dep = is.length ? is.map(i => { const r = res.recebimentos[i]; return `<a href='/deposito?i=${i}'>${fmtData(r.data_prevista)}</a> <span class='tag ${CLASSE[r.status] || ""}'>${esc(r.status)}</span>`; }).join("<br>")
          : (v.produto === "pix" ? (res.pix_casados.has(v._orig || v) ? "<span class='tag ok'>Pix na conta</span>" : "<span class='tag dv'>Pix não encontrado</span>") : (d ? `previsto ${fmtData(d)}` : "—"));
      }
      out.push(`<tr${acima ? " class='alerta'" : ""}><td>${fmtData(v.data_venda)}${v.descricao_extra ? `<div class='muted'>${esc(v.descricao_extra)}</div>` : ""}</td><td>${esc(titulo(v.bandeira || ""))}</td>` +
        `<td>${esc(NOME_PRODUTO[v.produto] || titulo(v.produto || ""))}</td><td class='n'>${v.parcelas > 1 ? `${v.parcela}/${v.parcelas}` : "1x"}</td><td>${esc(v.nsu || "")}</td><td>${esc(v.autorizacao || "")}</td>` +
        `<td style='white-space:nowrap'>${esc(v.cartao || "")}</td><td class='n'>${brl(v.bruto)}</td><td class='n'>${brl(v.taxa_cobrada)}</td><td class='n'>${efet !== null ? efet.replace(".", ",") + "%" : "—"}</td>` +
        `<td class='n'>${t ? esc(String(t.taxa).replace(".", ",")) + "%" : "—"}</td><td class='n'>${brl(v.liquido)}</td>${comDeposito ? `<td>${dep}</td>` : ""}</tr>`);
    }
    out.push("</table></div>");
    return out.join("");
  }
  // ---- busca de transação
  busca(q = {}) {
    const termo = String(q.q || "").trim(), dataQ = PM.data(q.data || "") || null;
    const out = [`<div class='box'><b>Buscar venda</b><p class='muted'>Digite o NSU, o código de autorização, os 4 últimos dígitos do cartão ou o valor (ex.: 150,00). Pode limitar pela data da venda.</p>` +
      `<form method='get' action='/busca' class='inline'><input name='q' value='${esc(termo)}' placeholder='NSU, autorização, cartão ou valor' style='min-width:260px'>` +
      `<input type='date' name='data' value='${esc(dataQ || "")}'><button>Buscar</button></form></div>`];
    if (termo || dataQ) {
      const dig = soDigitos(termo), valor = /^\d{1,3}(\.\d{3})*,\d{2}$|^\d+([.,]\d{1,2})?$/.test(termo.replace(/^R\$\s*/, "")) ? (() => { try { return dinheiro(termo.replace(/^R\$\s*/, "")); } catch (e) { return null; } })() : null;
      const achou = this.res.vendas.filter(v => {
        if (dataQ && v.data_venda !== dataQ) return false;
        if (!termo) return true;
        if (dig && (soDigitos(v.nsu || "") === dig || soDigitos(v.id_transacao || "") === dig || String(v.autorizacao || "").toUpperCase() === termo.toUpperCase()
          || (dig.length === 4 && soDigitos(v.cartao || "").endsWith(dig)) || (dig.length >= 6 && soDigitos(v.nsu || "").endsWith(dig)))) return true;
        if (!dig && String(v.autorizacao || "").toUpperCase() === termo.toUpperCase()) return true;
        return valor !== null && (Math.abs(v.bruto) === Math.abs(valor) || Math.abs(v.liquido - valor) < CENT / 2);
      });
      out.push(`<p class='muted'>${achou.length} venda(s) encontrada(s)${achou.length > 300 ? " (mostrando 300; refine pela data)" : ""}.</p>`);
      if (achou.length) out.push(this.tabelaVendas(achou.slice(0, 300), true));
    }
    return this.pagina("Busca", out.join(""), "/busca");
  }
  // ---- ajustes: aluguel, cancelamentos e outros descontos
  ajustes(q = {}) {
    const motivo = (v) => v.produto === "aluguel" ? "Aluguel de máquina" : v.produto === "ajuste" ? "Outros ajustes" : "Cancelamento ou estorno";
    const itens = this.res.vendas.filter(v => ["aluguel", "ajuste"].includes(v.produto) || v.bruto < 0)
      .map(v => ({v, d: this.previsto(v) || v.data_venda, m: motivo(v)})).sort((a, b) => PM.cmp([b.d, a.m], [a.d, b.m]));
    const exc = new Map();
    for (const x of this.banco.excecoes) if ([T.ALUGUEL, T.ESTORNO].includes(x.tipo)) exc.set(`${x.adquirente}|${x.data}`, x);
    const porMes = new Map();
    for (const it of itens) { const k = it.d.slice(0, 7); if (!porMes.has(k)) porMes.set(k, new Map()); const m = porMes.get(k); m.set(it.m, (m.get(it.m) || [0, 0])); m.get(it.m)[0]++; m.get(it.m)[1] += -it.v.liquido; }
    const motivos = ["Aluguel de máquina", "Cancelamento ou estorno", "Outros ajustes"];
    const out = ["<div class='box'><b>Ajustes descontados dos pagamentos</b><p class='muted'>Tudo o que a adquirente descontou além da taxa: aluguel de maquininha, cancelamentos, chargebacks e outros débitos. Confira se cada um tem motivo. Se não tiver, conteste pela tela de Exceções.</p></div>"];
    if (!itens.length) out.push("<p class='muted'>Nenhum ajuste nos arquivos enviados.</p>");
    else {
      out.push("<h2>Por mês</h2><table><tr><th>Mês</th>" + motivos.map(m => `<th>${m}</th>`).join("") + "<th>Total descontado</th></tr>");
      for (const mes of [...porMes.keys()].sort().reverse()) {
        const m = porMes.get(mes), tot = soma([...m.values()], x => x[1]);
        out.push(`<tr><td>${esc(nomeMes(mes))}</td>` + motivos.map(x => `<td class='n'>${m.has(x) ? `${brl(m.get(x)[1])} <span class='muted'>(${m.get(x)[0]})</span>` : "—"}</td>`).join("") + `<td class='n'><b>${brl(tot)}</b></td></tr>`);
      }
      out.push("</table><h2>Lançamentos</h2><div style='overflow-x:auto'><table><tr><th>Descontado em</th><th>Venda</th><th>Adquirente</th><th>Motivo</th><th>Bandeira</th><th>Detalhe</th><th>NSU</th><th>Valor</th><th>Exceção</th></tr>");
      for (const {v, d, m} of itens.slice(0, 1000)) {
        const x = exc.get(`${v.adquirente}|${d}`) || exc.get(`${v.adquirente}|${v.data_venda}`);
        out.push(`<tr><td>${fmtData(d)}</td><td>${fmtData(v.data_venda)}</td><td>${esc(titulo(v.adquirente))}</td><td>${esc(m)}</td><td>${esc(titulo(v.bandeira || ""))}</td>` +
          `<td>${esc(v.descricao_extra || "")}</td><td>${esc(v.nsu || "")}</td><td class='n'>${brl(-v.liquido)}</td>` +
          `<td>${x ? `<a href='/excecoes?status=&tipo=${encodeURIComponent(x.tipo)}'><span class='tag ${x.status === "aberta" ? "dv" : "ok"}'>${esc(STATUS_EXCECAO[x.status] || x.status)}</span></a>` : "—"}</td></tr>`);
      }
      out.push("</table></div>");
    }
    return this.pagina("Ajustes", out.join(""), "/ajustes");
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
    return this.pagina("Conciliação de " + nomeMes(mes), topo.join("") + this.recuperometro(true) + this.relatorio(x.rm, "Vendas pagas no mês"), "/meses");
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
      ...cards.map(([a, b, c]) => `<div class='card ${c}'><div class='r'>${esc(a)}</div><div class='v'>${esc(b)}</div></div>`), "</div>", secaoModalidades(res), secaoTaxas(res)];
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
      const extra = {"/agenda": () => this.agenda(q), "/deposito": () => this.deposito(q), "/busca": () => this.busca(q), "/ajustes": () => this.ajustes(q)};
      if (extra[caminho]) return {corpo: extra[caminho]()};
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
