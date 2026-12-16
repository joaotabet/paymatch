/* PayMatch — motor de conciliação em JavaScript (porta fiel do pacote Python `paymatch`).
 *
 * Valores em dinheiro são inteiros em milionésimos de real ("micros"), como o banco de dados
 * do Python guarda as vendas. Datas são textos "AAAA-MM-DD". Os nomes dos campos são os mesmos
 * do Python, para o mesmo arquivo de registros servir aos dois.
 */
(function (raiz) {
"use strict";

// ---------------------------------------------------------------- dinheiro
const MICRO = 1000000, CENT = 10000; // 1 real e 1 centavo em micros

function divMeioPar(num, den) { // BigInt: arredonda num/den para o inteiro mais próximo, empate para o par
  if (den < 0n) { num = -num; den = -den; }
  let q = num / den, r = num % den;
  if (r < 0n) { q -= 1n; r += den; }
  const dobro = 2n * r;
  if (dobro > den || (dobro === den && (q % 2n !== 0n))) q += 1n;
  return q;
}
const qc = (m) => Number(divMeioPar(BigInt(m), BigInt(CENT))) * CENT; // quantize(CENTAVO)
const paraCentavos = (m) => Number(divMeioPar(BigInt(m), BigInt(CENT))); // _cent

function dinheiro(valor) {
  if (valor === null || valor === undefined) return 0;
  if (typeof valor === "number") return valor;
  let s = String(valor).trim().replace(/R\$/g, "").replace(/ /g, "").replace(/ /g, "");
  if (!s || s === "-") return 0;
  const negativo = s.startsWith("-") || (s.startsWith("(") && s.endsWith(")"));
  s = s.replace(/^[-()]+|[-()]+$/g, "");
  if (s.includes(",") && s.includes(".")) {
    if (s.lastIndexOf(",") > s.lastIndexOf(".")) s = s.replace(/\./g, "").replace(",", ".");
    else s = s.replace(/,/g, "");
  } else if (s.includes(",")) s = s.replace(/,/g, ".");
  const m = s.match(/^(\d*)(?:\.(\d*))?$/);
  if (!m || (!m[1] && !m[2])) throw new Error("valor monetário inválido: " + valor);
  const dec = (m[2] || "");
  let micros = BigInt(m[1] || "0") * 1000000n;
  if (dec.length <= 6) micros += BigInt((dec + "000000").slice(0, 6));
  else micros += divMeioPar(BigInt(dec), 10n ** BigInt(dec.length - 6));
  const n = Number(micros);
  return negativo ? -n : n;
}

function fmtNum(m, casas = 2) { // micros -> "1,234.56" (como f"{v:,.2f}")
  const fator = 10 ** (6 - casas);
  const q = Number(divMeioPar(BigInt(m), BigInt(fator)));
  const neg = q < 0, a = Math.abs(q);
  const inteiro = Math.floor(a / 10 ** casas), frac = a % 10 ** casas;
  const s = String(inteiro).replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (casas ? "." + String(frac).padStart(casas, "0") : "");
  return (neg ? "-" : "") + s;
}
const brl = (m) => "R$ " + fmtNum(m).replace(/,/g, "X").replace(/\./g, ",").replace(/X/g, ".");
const dec2 = (m) => fmtNum(m).replace(/,/g, "").replace(".", ","); // _dec

// porcentagem guardada como texto (ex. "1.71"); em micro-pontos percentuais para contas exatas
const pctMicros = (t) => dinheiro(String(t));
function taxaSobre(bruto, taxaPct, tarifa) { // (bruto * taxa / 100 + tarifa).quantize(CENTAVO)
  const num = BigInt(bruto) * BigInt(pctMicros(taxaPct)) + BigInt(tarifa || 0) * 100n * 1000000n;
  return Number(divMeioPar(num, 100n * 1000000n * BigInt(CENT))) * CENT;
}
function razao(a, b, casas = 2) { // f"{a / b * 100:.{casas}f}" (texto com ponto)
  const q = divMeioPar(BigInt(a) * 100n * (10n ** BigInt(casas)), BigInt(b));
  const neg = q < 0n, x = neg ? -q : q, p = 10n ** BigInt(casas);
  return (neg ? "-" : "") + String(x / p) + (casas ? "." + String(x % p).padStart(casas, "0") : "");
}
function decStr(m) { // Decimal normalizado, como str(Decimal) de um valor sem zeros à direita
  const neg = m < 0, a = Math.abs(m);
  let s = String(Math.floor(a / MICRO)), f = String(a % MICRO).padStart(6, "0").replace(/0+$/, "");
  return (neg ? "-" : "") + s + (f ? "." + f : "");
}

// ---------------------------------------------------------------- texto
function normalizar(texto) {
  let t = String(texto ?? "").replace(/º/g, "").replace(/°/g, "").replace(/ª/g, "");
  t = t.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase();
  return t.replace(/[^a-z0-9]+/g, " ").trim();
}
const soDigitos = (t) => String(t ?? "").replace(/\D/g, "");

function data(valor) {
  if (valor === null || valor === undefined) return null;
  let s = String(valor).trim();
  if (!s) return null;
  s = s.split(" ")[0].split("T")[0];
  const pad = (n) => String(n).padStart(2, "0");
  const mk = (a, m, d) => {
    a = +a; m = +m; d = +d;
    const dt = new Date(Date.UTC(a, m - 1, d));
    if (dt.getUTCFullYear() !== a || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null;
    return `${String(a).padStart(4, "0")}-${pad(m)}-${pad(d)}`;
  };
  let m, r;
  if ((m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/)) && (r = mk(m[3], m[2], m[1]))) return r;
  if ((m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{2})$/)) && (r = mk((+m[3] < 69 ? 2000 : 1900) + +m[3], m[2], m[1]))) return r;
  if ((m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/)) && (r = mk(m[1], m[2], m[3]))) return r;
  if ((m = s.match(/^(\d{1,2})-(\d{1,2})-(\d{4})$/)) && (r = mk(m[3], m[2], m[1]))) return r;
  if ((m = s.match(/^(\d{4})(\d{2})(\d{2})$/)) && (r = mk(m[1], m[2], m[3]))) return r;
  if ((m = s.match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})$/)) && (r = mk(m[3], m[2], m[1]))) return r;
  throw new Error("data inválida: " + valor);
}
const fmtData = (d) => d ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "";
const fmtDM = (d) => `${d.slice(8, 10)}/${d.slice(5, 7)}`;

function normalizarProduto(texto) {
  const t = normalizar(texto);
  if (t.includes("pix")) return "pix";
  if (t.includes("deb")) return "debito";
  if (["voucher", "alimentacao", "refeicao", "beneficio"].some(k => t.includes(k))) return "voucher";
  if (t.includes("cred") && (t.includes("pre pago") || t.includes("prepago"))) return "credito_prepago";
  if (t.includes("cred") || t.includes("parcel") || t.includes("vista")) return "credito";
  if (t.includes("pre pago") || t.includes("prepago")) return "debito";
  return "outro";
}
const BANDEIRAS_CHAVES = [["mastercard", ["master", "maestro"]], ["visa", ["visa", "electron"]], ["elo", ["elo"]],
  ["amex", ["amex", "american"]], ["hipercard", ["hiper"]], ["cabal", ["cabal"]], ["diners", ["diners"]], ["pix", ["pix"]]];
function normalizarBandeira(texto) {
  const t = normalizar(texto);
  for (const [nome, ks] of BANDEIRAS_CHAVES) if (ks.some(k => t.includes(k))) return nome;
  return t || "desconhecida";
}

// ---------------------------------------------------------------- calendário
const DIA = 86400000;
const _ms = (d) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10));
const _iso = (ms) => new Date(ms).toISOString().slice(0, 10);
const somarDias = (d, n) => _iso(_ms(d) + n * DIA);
const diasEntre = (a, b) => Math.round((_ms(b) - _ms(a)) / DIA);
function pascoa(ano) {
  const a = ano % 19, b = Math.floor(ano / 100), c = ano % 100, d = Math.floor(b / 4), e = b % 4;
  const f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3), h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  const mes = Math.floor((h + l - 7 * m + 114) / 31), dia = (h + l - 7 * m + 114) % 31 + 1;
  return `${ano}-${String(mes).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
}
const _feriados = {};
function feriados(ano) {
  if (_feriados[ano]) return _feriados[ano];
  const p = pascoa(ano);
  const fixos = [[1, 1], [4, 21], [5, 1], [9, 7], [10, 12], [11, 2], [11, 15], [11, 20], [12, 25]]
    .map(([m, d]) => `${ano}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`);
  return (_feriados[ano] = new Set([...fixos, somarDias(p, -48), somarDias(p, -47), somarDias(p, -2), somarDias(p, 60)]));
}
function diaUtil(d) { const w = new Date(_ms(d)).getUTCDay(); return w >= 1 && w <= 5 && !feriados(+d.slice(0, 4)).has(d); }
function proximoDiaUtil(d) { while (!diaUtil(d)) d = somarDias(d, 1); return d; }
function somarDiasUteis(d, n) { while (n > 0) { d = somarDias(d, 1); if (diaUtil(d)) n--; } return d; }
function diasUteisEntre(ini, fim) {
  if (fim === ini) return 0;
  const sinal = fim > ini ? 1 : -1;
  let [a, b] = [ini, fim].sort(), n = 0, d = a;
  while (d < b) { d = somarDias(d, 1); if (diaUtil(d)) n++; }
  return n * sinal;
}

// ---------------------------------------------------------------- cadastro e taxas
const PRODUTO_PAI = {credito_prepago: "credito"};
class Taxa {
  constructor(o) {
    Object.assign(this, {adquirente: "", produto: "*", bandeira: "*", cnpj: "*", parcelas_min: 1, parcelas_max: 99,
      taxa: "0", tarifa: 0, prazo: 1, prazo_tipo: "uteis", vigente_de: null, vigente_ate: null}, o);
  }
  especificidade() {
    return [this.produto, this.bandeira, this.cnpj].filter(x => x !== "*").length +
      (this.produto in PRODUTO_PAI ? 1 : 0) + ((this.parcelas_min !== 1 || this.parcelas_max !== 99) ? 1 : 0);
  }
  aplica(adq, produto, bandeira, cnpj, parcelas, quando) {
    if (quando && ((this.vigente_de && quando < this.vigente_de) || (this.vigente_ate && quando > this.vigente_ate))) return false;
    return this.adquirente === adq && (this.produto === "*" || this.produto === produto || this.produto === PRODUTO_PAI[produto])
      && (this.bandeira === "*" || this.bandeira === bandeira) && (this.cnpj === "*" || this.cnpj === cnpj)
      && this.parcelas_min <= parcelas && parcelas <= this.parcelas_max;
  }
  dataPagamento(dv, parcela = 1) {
    if (this.prazo_tipo === "corridos") return proximoDiaUtil(somarDias(dv, this.prazo * parcela));
    return proximoDiaUtil(somarDiasUteis(dv, this.prazo * parcela));
  }
}

function taxaDeConfig(t) { // mesmo formato do config.toml: parcelas "2-5", taxa em %, tarifa em R$
  let pmin = t.parcelas_min ?? 1, pmax = t.parcelas_max ?? 99;
  if (t.parcelas != null && t.parcelas !== "*") {
    const s = String(t.parcelas);
    if (s.includes("-")) { const [a, b] = s.split("-"); pmin = +a; pmax = +b; } else pmin = pmax = +s;
  }
  const b = t.bandeira ?? "*", c = t.cnpj ?? "*";
  return new Taxa({adquirente: String(t.adquirente).toLowerCase(), produto: String(t.produto ?? "*").toLowerCase(),
    bandeira: b === "*" ? "*" : normalizarBandeira(b), cnpj: c === "*" ? "*" : soDigitos(c), parcelas_min: pmin, parcelas_max: pmax,
    taxa: String(t.taxa ?? 0), tarifa: dinheiro(String(t.tarifa ?? 0)),
    prazo: +(t.prazo ?? 1), prazo_tipo: t.prazo_tipo || "uteis", vigente_de: t.vigente_de || null, vigente_ate: t.vigente_ate || null});
}
class Config {
  constructor(o = {}) {
    this.empresas = (o.empresas || []).filter(e => soDigitos(e.cnpj || "")).map(e => ({cnpj: soDigitos(e.cnpj), nome: e.nome || soDigitos(e.cnpj),
      estabelecimentos: {stone: new Set((e.stone || []).map(soDigitos)), cielo: new Set((e.cielo || []).map(soDigitos)),
        fitcard: new Set((e.fitcard || []).map(soDigitos))}, contas: new Set((e.contas || []).map(String))}));
    this.taxas = (o.taxas || []).map(t => t instanceof Taxa ? t : taxaDeConfig(t));
    const c = o.conciliacao || {};
    this.tolerancia_taxa = dinheiro(String(c.tolerancia_taxa ?? "0.01"));
    this.tolerancia_deposito = dinheiro(String(c.tolerancia_deposito ?? "0.05"));
    this.dias_busca_deposito = +(c.dias_busca_deposito ?? 3);
  }
  paraJSON() {
    return {conciliacao: {tolerancia_taxa: decStr(this.tolerancia_taxa), tolerancia_deposito: decStr(this.tolerancia_deposito),
      dias_busca_deposito: this.dias_busca_deposito},
      empresas: this.empresas.map(e => ({cnpj: e.cnpj, nome: e.nome, stone: [...e.estabelecimentos.stone].sort(),
        cielo: [...e.estabelecimentos.cielo].sort(), fitcard: [...e.estabelecimentos.fitcard].sort(), contas: [...e.contas].sort()}))};
  }
  empresaDoEstabelecimento(adq, codigo) {
    return this.empresas.find(e => (e.estabelecimentos[adq] || new Set()).has(codigo)) || null;
  }
  empresaDaConta(conta) {
    const alvo = soDigitos(conta);
    return this.empresas.find(e => [...e.contas].some(c => soDigitos(c) && alvo.endsWith(soDigitos(c)))) || null;
  }
  taxaPara(adq, produto, bandeira, cnpj, parcelas, quando) {
    let melhor = null, chave = null;
    for (const t of this.taxas) {
      if (!t.aplica(adq, produto, bandeira, cnpj, parcelas, quando)) continue;
      const k = [t.especificidade(), t.vigente_de || "0000-00-00"];
      if (!melhor || k[0] > chave[0] || (k[0] === chave[0] && k[1] > chave[1])) { melhor = t; chave = k; }
    }
    return melhor;
  }
}

// ---------------------------------------------------------------- motor
const T = {
  TAXA_ACIMA: "Taxa acima da contratada", SEM_TAXA: "Taxa não cadastrada", LIQUIDO_INCOERENTE: "Líquido incoerente",
  PRAZO_ACIMA: "Prazo acima do contratado", SEM_EMPRESA: "Estabelecimento sem cadastro", DEPOSITO_MENOR: "Depósito a menor",
  DEPOSITO_MAIOR: "Depósito a maior", DEPOSITO_ATRASADO: "Depósito atrasado", NAO_ENCONTRADO: "Depósito não encontrado",
  CREDITO_SEM_VENDA: "Crédito sem venda correspondente", ESTORNO: "Cancelamento ou chargeback",
  ALUGUEL: "Aluguel de máquina descontado", REPASSE_DIFERENTE: "Repasse diferente das vendas",
  REPASSE_FALTANDO: "Vendas sem repasse programado", PIX_NAO_ENCONTRADO: "Pix não encontrado na conta", DUPLICADA: "Venda duplicada",
};
const S = {OK: "Conciliado", ATRASADO: "Conciliado com atraso", DIVERGENTE: "Divergente", NAO_ENC: "Não encontrado", PREVISTO: "Previsto"};

function Ocorrencia(tipo, adquirente, cnpj, data, descricao, diferenca = 0, referencia = "") {
  return {tipo, adquirente, cnpj, data, descricao, diferenca, referencia};
}
function chaveOcorrencia(o) {
  let ident;
  if ([T.SEM_EMPRESA, T.CREDITO_SEM_VENDA, T.SEM_TAXA].includes(o.tipo)) {
    if (o.tipo !== T.SEM_TAXA) ident = o.descricao.split(" sem ")[0];
    else { const i = o.descricao.indexOf(" venda(s) "); ident = i >= 0 ? o.descricao.slice(i + 10) : o.descricao; }
  } else ident = o.referencia.split(" · ").filter(p => !/\.(csv|txt|ofx):/i.test(p)).join(" · ");
  return `${o.tipo}|${o.adquirente}|${o.cnpj}|${o.data || ""}|${ident}`;
}
const tupla = (...xs) => xs.map(x => x === null || x === undefined ? "\u0000" : String(x)).join("\u0001");
function agrupar(lista, chave) { const m = new Map(); for (const x of lista) { const k = chave(x); if (!m.has(k)) m.set(k, []); m.get(k).push(x); } return m; }
const minD = (ds) => ds.reduce((a, b) => b < a ? b : a);
const maxD = (ds) => ds.reduce((a, b) => b > a ? b : a);
const soma = (xs, f) => xs.reduce((s, x) => s + f(x), 0);

function _ref(v) {
  return [v.id_transacao && "ID " + v.id_transacao, v.nsu && "NSU " + v.nsu, v.autorizacao && "Aut " + v.autorizacao, v.origem]
    .filter(Boolean).join(" · ");
}

function conciliar(vendasIn, creditos, cfg, pagamentosIn) {
  const oc = [];
  const nomes = Object.fromEntries(cfg.empresas.map(e => [e.cnpj, e.nome]));
  const recebiveis = vendasIn.filter(v => v.fonte === "recebivel");
  let vendas = vendasIn.filter(v => v.fonte !== "recebivel");
  const porId = new Map();
  for (const r of recebiveis) if (r.bruto > 0 && r.id_transacao) porId.set(tupla(r.adquirente, r.id_transacao, r.parcela), r);
  const casados = new Set();
  for (const v of vendas) {
    const r = porId.get(tupla(v.adquirente, v.id_transacao, v.parcela));
    if (r) { casados.add(r); if (v.data_prevista === null) v.data_prevista = r.data_prevista; }
  }
  const todas = vendas;
  vendas = vendas.concat(recebiveis.filter(r => !casados.has(r)));

  // Etapa 1
  const semCadastro = new Set(), semTaxa = new Map(), dp = new Map(), vistas = new Map();
  for (const v of vendas) {
    const emp = cfg.empresaDoEstabelecimento(v.adquirente, v.estabelecimento) || cfg.empresas.find(e => v.cnpj && e.cnpj === v.cnpj) || null;
    if (!emp) {
      const k = tupla(v.adquirente, v.estabelecimento);
      if (!semCadastro.has(k)) {
        semCadastro.add(k);
        oc.push(Ocorrencia(T.SEM_EMPRESA, v.adquirente, "", v.data_venda,
          `Código ${v.estabelecimento || "(vazio)"} da ${v.adquirente} não está no cadastro de empresas.`, 0, v.origem));
      }
    } else v.cnpj = emp.cnpj;
    const ch = tupla(v.adquirente, v.estabelecimento, v.id_transacao || v.nsu, v.autorizacao, v.parcela, v.data_venda, v.bruto);
    if ((v.id_transacao || v.nsu) && vistas.has(ch))
      oc.push(Ocorrencia(T.DUPLICADA, v.adquirente, v.cnpj, v.data_venda,
        `Venda de ${brl(v.bruto)} aparece mais de uma vez (${vistas.get(ch)} e ${v.origem}).`, 0, _ref(v)));
    if (!vistas.has(ch)) vistas.set(ch, v.origem);

    if (v.produto === "aluguel" || v.produto === "ajuste") {
      oc.push(Ocorrencia(v.produto === "aluguel" ? T.ALUGUEL : T.ESTORNO, v.adquirente, v.cnpj, v.data_prevista,
        `${v.descricao_extra || v.produto}: ${brl(-v.liquido)} descontado do repasse de ${fmtData(v.data_prevista)} (${v.bandeira}).`,
        -v.liquido, v.origem));
      dp.set(v, v.data_prevista || v.data_venda);
      continue;
    }
    if (v.bruto < 0) {
      oc.push(Ocorrencia(T.ESTORNO, v.adquirente, v.cnpj, v.data_venda,
        `${v.produto} ${v.bandeira}: estorno de ${brl(-v.bruto)} (líquido ${brl(v.liquido)}) descontado dos repasses. Confira se houve cancelamento autorizado.`,
        -v.liquido, _ref(v)));
      dp.set(v, v.data_prevista || v.data_venda);
      continue;
    }
    if (Math.abs(v.bruto - v.taxa_cobrada - v.liquido) > CENT)
      oc.push(Ocorrencia(T.LIQUIDO_INCOERENTE, v.adquirente, v.cnpj, v.data_venda,
        `Bruto ${brl(v.bruto)} − taxa ${brl(v.taxa_cobrada)} ≠ líquido ${brl(v.liquido)}.`, v.bruto - v.taxa_cobrada - v.liquido, _ref(v)));
    const t = cfg.taxaPara(v.adquirente, v.produto, v.bandeira, v.cnpj, v.parcelas, v.data_venda);
    let contratual = null;
    if (!t) {
      const k = tupla(v.adquirente, v.cnpj, v.produto, v.bandeira, v.parcelas);
      if (!semTaxa.has(k)) semTaxa.set(k, [v.adquirente, v.cnpj, v.produto, v.bandeira, v.parcelas, []]);
      semTaxa.get(k)[5].push(v);
    } else {
      const esperado = taxaSobre(v.bruto, t.taxa, t.tarifa);
      const excesso = v.taxa_cobrada - esperado;
      if (excesso > cfg.tolerancia_taxa) {
        const efetiva = v.bruto ? razao(v.taxa_cobrada, v.bruto) : "0.00";
        oc.push(Ocorrencia(T.TAXA_ACIMA, v.adquirente, v.cnpj, v.data_venda,
          `${v.produto} ${v.bandeira} ${brl(v.bruto)}: cobrado ${efetiva}% (${brl(v.taxa_cobrada)}), contratado ${t.taxa}% (${brl(esperado)}).`,
          excesso, _ref(v)));
      }
      contratual = t.dataPagamento(v.data_venda, v.parcela);
      if (v.data_prevista && v.data_prevista > contratual) {
        const atraso = diasUteisEntre(contratual, v.data_prevista);
        oc.push(Ocorrencia(T.PRAZO_ACIMA, v.adquirente, v.cnpj, v.data_venda,
          `${v.produto} ${v.bandeira} ${brl(v.bruto)}: pagamento previsto para ${fmtData(v.data_prevista)}, contrato prevê ${fmtData(contratual)} (${atraso} dia(s) útil(eis) a mais).`,
          0, _ref(v)));
      }
    }
    dp.set(v, v.data_prevista || contratual || v.data_venda);
  }
  for (const [adq, cnpj, produto, bandeira, parcelas, lista] of semTaxa.values())
    oc.push(Ocorrencia(T.SEM_TAXA, adq, cnpj, minD(lista.map(v => v.data_venda)),
      `${lista.length} venda(s) ${produto} ${bandeira} em ${parcelas}x sem taxa contratada cadastrada; taxa e prazo não foram auditados.`));

  for (const r of recebiveis) if (casados.has(r)) {
    const emp = cfg.empresaDoEstabelecimento(r.adquirente, r.estabelecimento) || cfg.empresas.find(e => r.cnpj && e.cnpj === r.cnpj) || null;
    r.cnpj = emp ? emp.cnpj : r.cnpj;
    dp.set(r, r.data_prevista || r.data_venda);
  }
  const comAgenda = new Set(recebiveis.map(r => tupla(r.adquirente, r.cnpj)));
  _vendasSemAgenda(todas, recebiveis, comAgenda, dp, oc);

  // Etapa 2
  const codigos = [];
  for (const e of cfg.empresas) for (const [adq, cods] of Object.entries(e.estabelecimentos)) for (const c of cods) codigos.push([adq, c]);
  for (const c of creditos) {
    const emp = cfg.empresaDaConta(c.conta);
    c.cnpj = emp ? emp.cnpj : "";
    if (!c.adquirente && c.fitid.length >= 6 && /^\d+$/.test(c.fitid)) {
      const achou = codigos.find(([a, cod]) => cod.endsWith(c.fitid));
      if (achou) {
        const [b, p] = pistas(c.descricao);
        c.adquirente = achou[0]; c.bandeira = c.bandeira || b; c.produto = c.produto || p;
      }
    }
  }
  const cobertura = _cobertura(creditos);
  const pagamentos = (pagamentosIn || []).slice();
  for (const p of pagamentos) {
    const emp = cfg.empresaDoEstabelecimento(p.adquirente, p.estabelecimento) || cfg.empresas.find(e => p.cnpj && e.cnpj === p.cnpj) || null;
    p.cnpj = emp ? emp.cnpj : p.cnpj;
  }
  const pix = vendas.filter(v => v.produto === "pix" && v.bruto > 0);
  _conciliarPix(pix, creditos, cfg, cobertura, oc);
  const cartoes = vendas.concat(recebiveis.filter(r => casados.has(r)))
    .filter(v => v.produto !== "pix" && (!comAgenda.has(tupla(v.adquirente, v.cnpj))) === (v.fonte !== "recebivel"));

  let recebimentos = [];
  const comPag = new Set(pagamentos.map(p => tupla(p.adquirente, p.cnpj)));
  if (pagamentos.length) {
    _vendasXPagamentos(cartoes.filter(v => comPag.has(tupla(v.adquirente, v.cnpj))), pagamentos, dp, cfg, oc, comAgenda);
    recebimentos = recebimentos.concat(_pagamentosXBanco(pagamentos, creditos, cfg, cobertura, oc));
  }
  const grupos = new Map();
  for (const v of cartoes) if (!comPag.has(tupla(v.adquirente, v.cnpj))) {
    const k = tupla(v.adquirente, v.cnpj, dp.get(v));
    if (!grupos.has(k)) grupos.set(k, [v.adquirente, v.cnpj, dp.get(v), []]);
    grupos.get(k)[3].push(v);
  }
  const partes = new Map(), pendentes = [];
  const ordenados = [...grupos.values()].sort((a, b) => cmp([a[2], a[0], a[1]], [b[2], b[0], b[1]]));
  for (const [adq, cnpj, d, lista] of ordenados) {
    const r = Recebimento(adq, cnpj, d, soma(lista, v => v.liquido), lista.length);
    recebimentos.push(r);
    partes.set(r, _partes(lista));
    if (!_coberto(d, cobertura)) r.status = S.PREVISTO; else pendentes.push(r);
  }
  _casarEmPassadas(pendentes, partes, creditos, cfg, oc);
  recebimentos.sort((a, b) => cmp([a.data_prevista, a.adquirente, a.cnpj], [b.data_prevista, b.adquirente, b.cnpj]));

  // créditos que sobraram dentro do período coberto
  const periodo = new Map();
  const add = (k, d) => { if (!periodo.has(k)) periodo.set(k, []); periodo.get(k).push(d); };
  const comAgendaAdq = new Set([...recebiveis.map(r => r.adquirente), ...pagamentos.map(p => p.adquirente)]);
  for (const r of recebiveis) add(r.adquirente, r.data_prevista || r.data_venda);
  for (const p of pagamentos) add(p.adquirente, p.data_pagamento || p.data_vencimento);
  const ultima = new Map();
  for (const v of todas) {
    ultima.set(v.adquirente, ultima.has(v.adquirente) ? maxD([ultima.get(v.adquirente), v.data_venda]) : v.data_venda);
    if (!comAgendaAdq.has(v.adquirente)) add(v.adquirente, dp.get(v));
  }
  for (const [adq, ds] of periodo) if (!comAgendaAdq.has(adq) && ultima.has(adq)) {
    const limite = somarDiasUteis(ultima.get(adq), 1);
    const f = ds.filter(d => d <= limite);
    periodo.set(adq, f.length ? f : ds);
  }
  for (const c of creditos) {
    const ds = periodo.get(c.adquirente);
    if (c.usado || !ds || !ds.length || !(minD(ds) <= c.data && c.data <= maxD(ds))) continue;
    oc.push(Ocorrencia(T.CREDITO_SEM_VENDA, c.adquirente, c.cnpj, c.data,
      `Crédito de ${brl(c.valor)} em ${c.banco} ${c.conta} (${c.descricao.slice(0, 80)}) sem venda correspondente nos arquivos importados (antecipação, ajuste ou venda de outro período?).`,
      -c.valor, c.origem));
  }
  const base = cartoes.concat(pix).map(v => [v, dp.get(v)]);
  return {vendas, creditos, recebimentos, ocorrencias: oc, nomes, pagamentos, cfg, cobertura, base,
    pix_casados: new Set(pix.filter(v => v._pix_casado))};
}

function cmp(a, b) { for (let i = 0; i < a.length; i++) { if (a[i] < b[i]) return -1; if (a[i] > b[i]) return 1; } return 0; }

function Recebimento(adquirente, cnpj, data_prevista, esperado, qtd_vendas) {
  return {adquirente, cnpj, data_prevista, esperado, qtd_vendas, depositado: 0, data_deposito: null, status: S.NAO_ENC,
    creditos: [], pagamento: null, get diferenca() { return this.depositado - this.esperado; }};
}

function resumo(res) {
  const porTipo = {};
  for (const o of res.ocorrencias) { (porTipo[o.tipo] ||= [0, 0]); porTipo[o.tipo][0]++; porTipo[o.tipo][1] += o.diferenca; }
  const venc = res.recebimentos.filter(r => r.status !== S.PREVISTO);
  const status = {};
  for (const r of res.recebimentos) status[r.status] = (status[r.status] || 0) + 1;
  return {vendas: res.vendas.length, bruto: soma(res.vendas, v => v.bruto), taxas: soma(res.vendas, v => v.taxa_cobrada),
    liquido: soma(res.vendas, v => v.liquido), esperado_vencido: soma(venc, r => r.esperado), depositado: soma(venc, r => r.depositado),
    a_receber: soma(res.recebimentos.filter(r => r.status === S.PREVISTO), r => r.esperado), por_tipo: porTipo, status};
}

function _candidatos(r, creditos, dias) {
  const limite = dias ? somarDiasUteis(r.data_prevista, dias) : r.data_prevista;
  return creditos.filter(c => !c.usado && c.adquirente === r.adquirente && (!c.cnpj || !r.cnpj || c.cnpj === r.cnpj)
    && r.data_prevista <= c.data && c.data <= limite).sort((a, b) => a.data < b.data ? -1 : a.data > b.data ? 1 : 0);
}
const _produtoRepasse = (p) => p === "debito" ? "debito" : "credito";
function _partes(lista) {
  const sub = new Map(); // chave -> [bandeira, produto, valor]
  for (const v of lista) {
    const prod = (v.produto === "aluguel" || v.produto === "ajuste") ? "desconto" : _produtoRepasse(v.produto);
    const k = tupla(v.bandeira, prod);
    if (!sub.has(k)) sub.set(k, [v.bandeira, prod, 0]);
    sub.get(k)[2] += v.liquido;
  }
  for (const k of [...sub.keys()].filter(k => sub.get(k)[2] <= 0 || sub.get(k)[1] === "desconto")) {
    const [band, , val] = sub.get(k); sub.delete(k);
    let alvo = [...sub.keys()].filter(x => sub.get(x)[0] === band);
    if (!alvo.length) alvo = [...sub.keys()];
    if (alvo.length) { let m = alvo[0]; for (const x of alvo) if (sub.get(x)[2] > sub.get(m)[2]) m = x; sub.get(m)[2] += val; }
  }
  return [...sub.values()];
}
const _compativel = (c, band, prod) => (!c.bandeira || c.bandeira === band) && (!c.produto || c.produto === prod);
const porValorDesc = (partes) => partes.slice().sort((a, b) => b[2] - a[2]);

function _casarEmPassadas(pendentes, partes, creditos, cfg, oc) {
  const tol = cfg.tolerancia_deposito;
  const exato = (r, dias) => { const c = _candidatos(r, creditos, dias).find(c => Math.abs(c.valor - r.esperado) <= tol); if (c) { _usar(r, [c]); return true; } return false; };
  const separado = (r, dias) => {
    const livres = _candidatos(r, creditos, dias), usados = [];
    for (const [band, prod, valor] of porValorDesc(partes.get(r))) {
      const i = livres.findIndex(c => Math.abs(c.valor - valor) <= tol && _compativel(c, band, prod));
      if (i < 0) return false;
      usados.push(livres[i]); livres.splice(i, 1);
    }
    if (usados.length < 2) return false;
    _usar(r, usados); return true;
  };
  const somaDoDia = (r, dias) => {
    if (dias) return false;
    const cs = _candidatos(r, creditos, 0);
    if (cs.length >= 2 && Math.abs(soma(cs, c => c.valor) - r.esperado) <= tol) { _usar(r, cs); return true; }
    return false;
  };
  for (const dias of [0, cfg.dias_busca_deposito]) for (const regra of [exato, separado, somaDoDia]) for (const r of pendentes) if (!r.creditos.length) regra(r, dias);
  for (const r of pendentes) {
    if (r.creditos.length) { _statusCasado(r, oc); continue; }
    const cands = _candidatos(r, creditos, 0);
    if (cands.length) {
      let usados = [], restante = 0;
      for (const [band, prod, valor] of porValorDesc(partes.get(r))) {
        const c = cands.find(c => !usados.includes(c) && Math.abs(c.valor - valor) <= tol && _compativel(c, band, prod));
        if (c) usados.push(c); else restante += valor;
      }
      let livres = cands.filter(c => !usados.includes(c));
      if (!usados.length) { livres = cands; restante = r.esperado; }
      let maisProximo;
      if (livres.length) {
        maisProximo = livres[0];
        for (const c of livres) if (Math.abs(c.valor - restante) < Math.abs(maisProximo.valor - restante)) maisProximo = c;
        usados = usados.concat([maisProximo]);
      } else maisProximo = usados[0];
      _usar(r, usados);
      if (Math.abs(r.diferenca) <= tol) { _statusCasado(r, oc); continue; }
      r.status = S.DIVERGENTE;
      oc.push(Ocorrencia(r.diferenca < 0 ? T.DEPOSITO_MENOR : T.DEPOSITO_MAIOR, r.adquirente, r.cnpj, r.data_prevista,
        `Esperado ${brl(r.esperado)} (${r.qtd_vendas} vendas), depositado ${brl(r.depositado)} em ${fmtData(r.data_deposito)} (${maisProximo.banco} ${maisProximo.conta}).`,
        -r.diferenca, maisProximo.origem));
    } else {
      r.status = S.NAO_ENC;
      oc.push(Ocorrencia(T.NAO_ENCONTRADO, r.adquirente, r.cnpj, r.data_prevista,
        `Nenhum crédito da ${r.adquirente} encontrado para ${brl(r.esperado)} (${r.qtd_vendas} vendas) previsto em ${fmtData(r.data_prevista)}.`, r.esperado));
    }
  }
}
function _statusCasado(r, oc) {
  if (r.data_deposito && r.data_deposito > r.data_prevista) {
    r.status = S.ATRASADO;
    oc.push(Ocorrencia(T.DEPOSITO_ATRASADO, r.adquirente, r.cnpj, r.data_prevista,
      `${brl(r.esperado)} previsto em ${fmtData(r.data_prevista)} caiu em ${fmtData(r.data_deposito)} (${diasUteisEntre(r.data_prevista, r.data_deposito)} dia(s) útil(eis) de atraso).`,
      0, r.creditos[0].origem));
  } else r.status = S.OK;
}
function _usar(r, cs) { for (const c of cs) c.usado = true; r.creditos = cs; r.depositado = soma(cs, c => c.valor); r.data_deposito = maxD(cs.map(c => c.data)); r.status = S.OK; }

function _cobertura(creditos) {
  const m = new Map();
  for (const c of creditos) { const k = `${c.banco}|${c.conta}`; if (!m.has(k)) m.set(k, []); m.get(k).push(c.data); }
  return [...m].map(([k, ds]) => [k, minD(ds), maxD(ds)]);
}
function _coberto(d, cobertura, banco = "", conta = "") {
  for (const [chave, ini, fim] of cobertura) {
    const i = chave.indexOf("|"), b = chave.slice(0, i), ct = chave.slice(i + 1);
    if (banco && b !== banco) continue;
    if (conta && !soDigitos(ct).endsWith(soDigitos(conta).slice(-6))) continue;
    if (ini <= d && d <= fim) return true;
  }
  return false;
}

function _conciliarPix(pix, creditos, cfg, cobertura, oc) {
  const livres = new Map();
  for (const c of creditos) if (c.produto === "pix" && c.adquirente) {
    const k = tupla(c.adquirente, c.data, qc(c.valor));
    if (!livres.has(k)) livres.set(k, []); livres.get(k).push(c);
  }
  const ord = pix.slice().sort((a, b) => a.data_venda < b.data_venda ? -1 : a.data_venda > b.data_venda ? 1 : 0);
  for (const v of ord) {
    const k = tupla(v.adquirente, v.data_venda, qc(v.bruto));
    if (livres.get(k) && livres.get(k).length) {
      const c = livres.get(k).shift();
      c.usado = true; v._pix_casado = true; v._tarifa_conta = c.tarifa;
      const esperado = qc(v.taxa_cobrada);
      if (c.tarifa - esperado > cfg.tolerancia_taxa)
        oc.push(Ocorrencia(T.TAXA_ACIMA, v.adquirente, v.cnpj, v.data_venda,
          `Pix ${brl(v.bruto)}: tarifa debitada na conta ${brl(c.tarifa)}, relatório de vendas informa ${brl(esperado)}.`, c.tarifa - esperado, _ref(v)));
    } else if (_coberto(v.data_venda, cobertura, v.adquirente === "stone" ? "stone" : "")) {
      oc.push(Ocorrencia(T.PIX_NAO_ENCONTRADO, v.adquirente, v.cnpj, v.data_venda,
        `Pix de ${brl(v.bruto)} em ${fmtData(v.data_venda)} não aparece no extrato da conta.`, v.liquido, _ref(v)));
    }
  }
  const datasVendas = new Set(pix.map(v => v.data_venda));
  for (const c of creditos) {
    if (c.produto !== "pix" || c.usado || !c.adquirente || datasVendas.has(c.data)) continue;
    const t = cfg.taxaPara(c.adquirente, "pix", "pix", c.cnpj, 1, c.data);
    if (!t) continue;
    const maximo = taxaSobre(c.valor, t.taxa, t.tarifa);
    if (c.tarifa - maximo > cfg.tolerancia_taxa)
      oc.push(Ocorrencia(T.TAXA_ACIMA, c.adquirente, c.cnpj, c.data,
        `Pix ${brl(c.valor)}: tarifa ${brl(c.tarifa)} acima de ${t.taxa}% (${brl(maximo)}).`, c.tarifa - maximo, c.origem));
    c.usado = true;
  }
}

function _vendasSemAgenda(vendas, recebiveis, comAgenda, dp, oc) {
  if (!recebiveis.length) return;
  const ids = new Set(recebiveis.map(r => tupla(r.adquirente, r.id_transacao)));
  const faixa = new Map();
  for (const r of recebiveis) {
    const k = tupla(r.adquirente, r.cnpj), d = r.data_prevista || r.data_venda;
    const [a, b] = faixa.get(k) || [d, d];
    faixa.set(k, [a < d ? a : d, b > d ? b : d]);
  }
  for (const v of vendas) {
    const k = tupla(v.adquirente, v.cnpj);
    if (!comAgenda.has(k) || v.produto === "pix" || v.bruto <= 0 || !v.id_transacao) continue;
    const [ini, fim] = faixa.get(k), d = dp.get(v);
    if (d && ini <= d && d <= fim && !ids.has(tupla(v.adquirente, v.id_transacao)))
      oc.push(Ocorrencia(T.REPASSE_FALTANDO, v.adquirente, v.cnpj, d,
        `Venda ${v.produto} ${v.bandeira} de ${brl(v.bruto)} em ${fmtData(v.data_venda)} deveria ser paga em ${fmtData(d)} e não aparece na agenda de recebimentos.`,
        v.liquido, _ref(v)));
  }
}

function _vendasXPagamentos(vendas, pagamentos, dp, cfg, oc, comAgenda) {
  const grupos = new Map(), repasses = new Map(), todas = new Map();
  for (const v of vendas) {
    const kk = [v.adquirente, v.cnpj, dp.get(v), v.bandeira, _produtoRepasse(v.produto)], k = tupla(...kk);
    if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(v); todas.set(k, kk);
  }
  for (const p of pagamentos) {
    const kk = [p.adquirente, p.cnpj, p.data_vencimento, p.bandeira, _produtoRepasse(p.produto)], k = tupla(...kk);
    if (!repasses.has(k)) repasses.set(k, []); repasses.get(k).push(p); todas.set(k, kk);
  }
  const cobV = new Map(), datasRep = new Map(), agenda = new Map();
  for (const v of vendas) { const k = tupla(v.adquirente, v.cnpj); const [a, b] = cobV.get(k) || [v.data_venda, v.data_venda]; cobV.set(k, [a < v.data_venda ? a : v.data_venda, b > v.data_venda ? b : v.data_venda]); }
  for (const p of pagamentos) { const k = tupla(p.adquirente, p.cnpj); if (!datasRep.has(k)) datasRep.set(k, []); datasRep.get(k).push(p.data_vencimento); }
  for (const v of vendas) if (v.fonte === "recebivel") { const k = tupla(v.adquirente, v.cnpj); if (!agenda.has(k)) agenda.set(k, []); agenda.get(k).push(dp.get(v)); }
  const completo = (adq, cnpj, d, band, prod) => {
    const k = tupla(adq, cnpj), cv = cobV.get(k), reps = datasRep.get(k);
    if (!cv || !reps || !reps.length || !(minD(reps) <= d && d <= maxD(reps))) return false;
    if (comAgenda.has(k)) { const ds = agenda.get(k) || []; return ds.length > 0 && minD(ds) <= d && d <= maxD(ds); }
    const t = cfg.taxaPara(adq, prod, band, cnpj, 1, d);
    if (!t) return false;
    for (let x = somarDias(d, -60); x <= d; x = somarDias(x, 1)) if (t.dataPagamento(x) === d && !(cv[0] <= x && x <= cv[1])) return false;
    return true;
  };
  const chaves = [...todas.entries()].sort((a, b) => cmp([a[1][2], a[1][3], a[1][4]], [b[1][2], b[1][3], b[1][4]]));
  for (const [k, [adq, cnpj, d, band, prod]] of chaves) {
    if (!completo(adq, cnpj, d, band, prod)) continue;
    const lista = grupos.get(k) || [], reps = repasses.get(k) || [];
    const esperado = qc(soma(lista, v => v.liquido)), pago = soma(reps, p => p.valor);
    if (!reps.length && lista.length)
      oc.push(Ocorrencia(T.REPASSE_FALTANDO, adq, cnpj, d,
        `${lista.length} vendas ${prod} ${band} (${brl(esperado)} líquido) deveriam ser pagas em ${fmtData(d)} e não há repasse programado nessa data.`, esperado));
    else if (Math.abs(pago - esperado) > cfg.tolerancia_deposito)
      oc.push(Ocorrencia(T.REPASSE_DIFERENTE, adq, cnpj, d,
        `Repasse ${prod} ${band} de ${fmtData(d)}: ${brl(pago)}; vendas somam ${brl(esperado)} (${lista.length} vendas).`, esperado - pago,
        reps.map(p => p.id_pagamento).join(" · ")));
  }
}

function _pagamentosXBanco(pagamentos, creditos, cfg, cobertura, oc) {
  const tol = cfg.tolerancia_deposito, recs = [], pend = [];
  const ord = pagamentos.slice().sort((a, b) => cmp([a.data_vencimento, -a.valor], [b.data_vencimento, -b.valor]));
  for (const p of ord) {
    const r = Recebimento(p.adquirente, p.cnpj, p.data_vencimento, p.valor, 0);
    r.pagamento = p; recs.push(r);
    if (!_coberto(p.data_pagamento || p.data_vencimento, cobertura, p.banco, p.conta)) { r.status = S.PREVISTO; continue; }
    pend.push(r);
  }
  const cands = (r, dias) => {
    const p = r.pagamento, quando = p.data_pagamento || p.data_vencimento, limite = dias ? somarDiasUteis(quando, dias) : quando;
    return creditos.filter(c => !c.usado && c.adquirente === p.adquirente && (!p.banco || c.banco === p.banco)
      && (!p.conta || soDigitos(c.conta).endsWith(soDigitos(p.conta).slice(-6))) && quando <= c.data && c.data <= limite
      && _compativel(c, p.bandeira, _produtoRepasse(p.produto)));
  };
  for (const dias of [0, cfg.dias_busca_deposito]) for (const r of pend) {
    if (r.creditos.length) continue;
    const c = cands(r, dias).find(c => Math.abs(c.valor - r.esperado) <= tol);
    if (c) _usar(r, [c]);
  }
  for (const r of pend) {
    const p = r.pagamento;
    if (r.creditos.length) { _statusCasado(r, oc); continue; }
    const cs = cands(r, 0);
    if (cs.length) {
      let c = cs[0]; for (const x of cs) if (Math.abs(x.valor - r.esperado) < Math.abs(c.valor - r.esperado)) c = x;
      _usar(r, [c]); r.status = S.DIVERGENTE;
      oc.push(Ocorrencia(r.diferenca < 0 ? T.DEPOSITO_MENOR : T.DEPOSITO_MAIOR, r.adquirente, r.cnpj, r.data_prevista,
        `Repasse ${p.produto} ${p.bandeira} ${p.id_pagamento}: programado ${brl(r.esperado)}, caiu ${brl(c.valor)} em ${fmtData(c.data)} (${c.banco} ${c.conta}).`,
        -r.diferenca, p.id_pagamento));
    } else {
      r.status = S.NAO_ENC;
      oc.push(Ocorrencia(T.NAO_ENCONTRADO, r.adquirente, r.cnpj, r.data_prevista,
        `Repasse ${p.produto} ${p.bandeira} de ${brl(r.esperado)} (${p.id_pagamento}, status "${p.status}") não caiu em ${p.banco} ag ${p.agencia} c/c ${p.conta}.`,
        r.esperado, p.id_pagamento));
    }
  }
  return recs;
}

// ---------------------------------------------------------------- pistas do extrato (usadas também pelos leitores)
const PALAVRAS_ADQUIRENTE = [["stone", ["stone", "pagar me", "pagarme"]],
  ["cielo", ["cielo s a", "cielo sa", "cielo vda", "cielo s.a", "cielo instituicao", "cred venda cielo", "cielo antecipacao", "cielo vendas"]],
  ["fitcard", ["fitcard", "fit card"]], ["rede", ["redecard", " rede s a"]], ["getnet", ["getnet"]],
  ["ticket", ["ticket solucoes", "ticket servicos", "edenred"]], ["alelo", ["alelo"]], ["pluxee", ["pluxee", "sodexo"]],
  ["valecard", ["valecard"]], ["vr", ["vr beneficios"]]];
const IGNORAR = ["cielo bank"];
function identificarAdquirente(desc) {
  const t = ` ${normalizar(desc)} `;
  if (IGNORAR.some(k => t.includes(k))) return "";
  for (const [adq, ks] of PALAVRAS_ADQUIRENTE) if (ks.some(k => t.includes(k))) return adq;
  return "";
}
function pistas(desc) {
  const t = ` ${normalizar(desc)} `;
  const bs = [["mastercard", [" mast", "master"]], ["visa", [" visa "]], ["elo", [" elo "]], ["amex", [" amex "]], ["hipercard", [" hiper"]]];
  const b = (bs.find(([, ks]) => ks.some(k => t.includes(k))) || [""])[0];
  if (t.includes(" pix ")) return ["pix", "pix"];
  let p = "";
  if (/ db\d| debito /.test(t)) p = "debito"; else if (/ cd\d| credito /.test(t)) p = "credito";
  return [b, p];
}
function pistasSeAdquirente(desc) {
  if (!identificarAdquirente(desc)) return {bandeira: "", produto: ""};
  const [b, p] = pistas(desc); return {bandeira: b, produto: p};
}

const PM = {MICRO, CENT, qc, paraCentavos, dinheiro, brl, dec2, fmtNum, decStr, taxaSobre, razao, normalizar, soDigitos, data,
  fmtData, fmtDM, normalizarProduto, normalizarBandeira, somarDias, diasEntre, diaUtil, proximoDiaUtil, somarDiasUteis, diasUteisEntre,
  Taxa, Config, PRODUTO_PAI, T, S, conciliar, resumo, chaveOcorrencia, _coberto, identificarAdquirente, pistas, pistasSeAdquirente,
  tupla, cmp, minD, maxD, soma};
if (typeof module !== "undefined" && module.exports) module.exports = PM; else raiz.PM = PM;
})(typeof window !== "undefined" ? window : globalThis);
