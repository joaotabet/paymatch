/* PayMatch — leitores dos arquivos das adquirentes e dos bancos (porta do pacote Python). */
(function (raiz) {
"use strict";
const PM = (typeof module !== "undefined" && module.exports) ? require("./nucleo.js") : raiz.PM;
const {dinheiro, data, normalizar, soDigitos, normalizarProduto, normalizarBandeira, qc, identificarAdquirente, pistasSeAdquirente} = PM;

// ---------------------------------------------------------------- texto e planilhas
function lerTexto(bytes) {
  let t;
  try { t = new TextDecoder("utf-8", {fatal: true}).decode(bytes); }
  catch (e) { t = new TextDecoder("windows-1252").decode(bytes); }
  return t.replace(/^﻿/, "");
}
const linhasTexto = (t) => t.split(/\r\n|\r|\n/);

function csvLinhas(texto, delim) { // como csv.reader do Python (dialeto excel)
  const out = []; let campo = "", linha = [], aspas = false, i = 0, inicio = true;
  const n = texto.length;
  while (i < n) {
    const ch = texto[i];
    if (aspas) {
      if (ch === '"') { if (texto[i + 1] === '"') { campo += '"'; i += 2; continue; } aspas = false; i++; continue; }
      campo += ch; i++; continue;
    }
    if (ch === '"' && inicio) { aspas = true; inicio = false; i++; continue; }
    if (ch === delim) { linha.push(campo); campo = ""; inicio = true; i++; continue; }
    if (ch === "\r" || ch === "\n") {
      linha.push(campo); out.push(linha); campo = ""; linha = []; inicio = true;
      if (ch === "\r" && texto[i + 1] === "\n") i++;
      i++; continue;
    }
    campo += ch; inicio = false; i++;
  }
  if (campo !== "" || linha.length) { linha.push(campo); out.push(linha); }
  return out;
}

function lerPlanilha(texto, nome, aliases, obrigatorios) {
  const amostra = linhasTexto(texto).slice(0, 30).join("\n");
  const delim = (amostra.split(";").length - 1) >= (amostra.split(",").length - 1) ? ";" : ",";
  const linhas = csvLinhas(texto, delim);
  const apelidos = Object.entries(aliases).map(([campo, nomes]) => [campo, new Set(nomes.map(normalizar))]);
  let mapa = null, inicio = 0;
  for (let i = 0; i < linhas.length; i++) {
    const cab = linhas[i].map(normalizar), m = {};
    for (const [campo, nomes] of apelidos) { const j = cab.findIndex(c => nomes.has(c)); if (j >= 0) m[campo] = j; }
    if (obrigatorios.every(c => c in m)) { mapa = m; inicio = i + 1; break; }
  }
  if (!mapa) throw new Error(`${nome}: cabeçalho não reconhecido (precisa de: ${obrigatorios.join(", ")})`);
  const out = [];
  for (let k = inicio; k < linhas.length; k++) {
    const linha = linhas[k];
    if (!linha.some(c => c.trim())) continue;
    const r = {};
    for (const [campo, j] of Object.entries(mapa)) r[campo] = j < linha.length ? linha[j].trim() : "";
    out.push([k + 1, r]);
  }
  return out;
}

const int1 = (s) => Math.max(1, parseInt(soDigitos(s || ""), 10) || 1);
function mascararCartao(numero) {
  const d = soDigitos(numero);
  return d.length >= 13 ? `${d.slice(0, 6)}******${d.slice(-4)}` : String(numero || "").trim();
}
const naoAprovada = (s) => { const t = normalizar(s); return ["falha", "negad", "nao aprovad", "recusad", "pendente"].some(k => t.includes(k)); };
const ehEstorno = (s) => { const t = normalizar(s); return ["cancel", "estorno", "chargeback", "contestacao"].some(k => t.includes(k)); };

function Venda(o) {
  return Object.assign({adquirente: "", estabelecimento: "", data_venda: null, bandeira: "", produto: "", parcelas: 1, parcela: 1,
    bruto: 0, taxa_cobrada: 0, liquido: 0, data_prevista: null, nsu: "", autorizacao: "", id_transacao: "", cartao: "", cnpj: "",
    origem: "", fonte: "venda", descricao_extra: ""}, o);
}
function Credito(o) {
  return Object.assign({banco: "", conta: "", data: null, valor: 0, descricao: "", fitid: "", adquirente: "", cnpj: "", bandeira: "",
    produto: "", tarifa: 0, usado: false, origem: ""}, o);
}

function importarVendas(texto, nome, adquirente, aliases) {
  const vendas = [];
  for (const [n, r] of lerPlanilha(texto, nome, aliases, ["data_venda", "bruto", "liquido"])) {
    let dv;
    try { dv = data(r.data_venda); } catch (e) { continue; }
    if (!dv || !r.bruto) continue;
    if (naoAprovada(r.status || "")) continue;
    const parcelas = int1(r.parcelas), parcela = int1(r.parcela);
    let bruto = dinheiro(r.bruto), liquido = dinheiro(r.liquido);
    const estorno = bruto < 0 || ehEstorno((r.produto || "") + " " + (r.status || ""));
    const sinal = estorno ? -1 : 1;
    bruto = sinal * Math.abs(bruto); liquido = sinal * Math.abs(liquido);
    let taxa;
    if (r.taxa) taxa = sinal * ["taxa", "taxa_antecipacao", "taxa_outros"].filter(c => r[c]).reduce((s, c) => s + Math.abs(dinheiro(r[c])), 0);
    else taxa = qc(bruto - liquido);
    const produto = normalizarProduto(r.produto || "");
    const bandeira = produto === "pix" ? "pix" : normalizarBandeira(r.bandeira || "");
    vendas.push(Venda({adquirente, estabelecimento: soDigitos(r.estabelecimento || "") || (r.estabelecimento || ""), data_venda: dv,
      bandeira, produto, parcelas, parcela, bruto, taxa_cobrada: taxa, liquido,
      data_prevista: r.data_prevista ? data(r.data_prevista) : null, nsu: r.nsu || "", autorizacao: r.autorizacao || "",
      id_transacao: r.id_transacao || "", cartao: mascararCartao(r.cartao || ""), origem: `${nome}:${n}`, cnpj: soDigitos(r.cnpj || "")}));
  }
  return vendas;
}

const ALIASES_STONE = {
  estabelecimento: ["stonecode", "stone code", "codigo do cliente", "estabelecimento"],
  data_venda: ["data da venda", "data venda", "data da transacao", "data/hora da venda"], bandeira: ["bandeira"],
  produto: ["produto", "tipo", "forma de pagamento", "tipo de transacao"], id_transacao: ["stone id", "stoneid", "id da transacao"],
  parcelas: ["n de parcelas", "qtd de parcelas", "quantidade de parcelas", "parcelas", "total de parcelas"],
  parcela: ["n parcela", "no parcela", "numero da parcela", "parcela"], bruto: ["valor bruto", "valor da venda", "valor bruto da parcela"],
  liquido: ["valor liquido", "valor liquido da parcela"], taxa: ["desconto de mdr", "desconto mdr", "valor do desconto", "taxas", "mdr"],
  taxa_antecipacao: ["desconto de antecipacao"], taxa_outros: ["desconto unificado"], cnpj: ["documento", "cnpj"],
  data_prevista: ["data de vencimento", "data prevista de pagamento", "previsao de pagamento", "data de pagamento", "data prevista"],
  cartao: ["n do cartao", "n cartao", "numero do cartao", "cartao"], autorizacao: ["codigo de autorizacao", "autorizacao"], nsu: ["nsu"],
  status: ["ultimo status", "status", "situacao", "tipo de lancamento"],
};
const ALIASES_CIELO = {
  estabelecimento: ["estabelecimento", "numero do estabelecimento", "ec", "n do estabelecimento", "codigo do estabelecimento"],
  data_venda: ["data da venda", "data de venda", "data venda"], bandeira: ["bandeira"],
  produto: ["forma de pagamento", "produto", "tipo de pagamento", "modalidade"],
  parcelas: ["quantidade de parcelas", "qtd parcelas", "parcelas", "total de parcelas"], parcela: ["parcela", "numero da parcela"],
  bruto: ["valor bruto", "valor da venda", "valor bruto da venda"], liquido: ["valor liquido", "valor liquido da venda"],
  taxa: ["valor taxa tarifa", "taxas tarifas", "taxa tarifa", "valor descontado", "valor da taxa", "taxas"],
  data_prevista: ["data prevista do pagamento", "data prevista de pagamento", "previsao de pagamento", "data de pagamento", "data prevista"],
  nsu: ["nsu doc", "nsu", "doc"], autorizacao: ["codigo de autorizacao", "autorizacao"], id_transacao: ["codigo da venda", "tid"],
  cartao: ["numero do cartao", "cartao"], status: ["status da venda", "status", "situacao"], cnpj: ["cpf cnpj"],
};
const ALIASES_REC_CIELO = {
  data_prevista: ["data de pagamento"], data_lancamento: ["data do lancamento"], estabelecimento: ["estabelecimento"],
  tipo: ["tipo de lancamento"], produto: ["forma de pagamento"], bandeira: ["bandeira"], bruto: ["valor bruto"], taxa: ["valor taxa tarifa"],
  liquido: ["valor liquido"], status: ["status de pagamento"], data_venda: ["data da venda"], autorizacao: ["codigo de autorizacao"],
  nsu: ["nsu doc"], id_transacao: ["codigo da venda"], cartao: ["numero do cartao"], parcela: ["numero da parcela"],
  parcelas: ["quantidade total de parcelas"], referencia: ["mes de referencia"],
};
const ALIASES_REC_STONE = {
  cnpj: ["documento"], estabelecimento: ["stonecode"], categoria: ["categoria"], data_venda: ["data da venda"],
  data_prevista: ["data de vencimento"], data_original: ["data de vencimento original"], bandeira: ["bandeira"], produto: ["produto"],
  id_transacao: ["stone id"], parcelas: ["qtd de parcelas"], parcela: ["n da parcela"], bruto: ["valor bruto"], liquido: ["valor liquido"],
  taxa: ["desconto de mdr"], taxa_antecipacao: ["desconto de antecipacao"], taxa_outros: ["desconto unificado"], status: ["categoria"],
};
const ALIASES_PAG_STONE = {
  valor: ["valor", "valor pago", "valor liquido"], bandeira: ["bandeira"], modalidade: ["modalidade", "produto"],
  digito_conta: ["digito da conta"], conta: ["numero da conta", "conta"], agencia: ["agencia"], ispb: ["identificador do banco"],
  nome_banco: ["nome do banco", "banco"], cnpj: ["documento", "cnpj"], estabelecimento: ["stonecode", "stone code"],
  id_pagamento: ["identificador rastreavel do pagamento", "id do pagamento"], vencimento: ["data de vencimento", "data prevista"],
  pagamento: ["data de pagamento"], status: ["status do pagamento", "status"],
};
const ISPB = {"60701190": "itau", "60746948": "bradesco", "00000000": "bb", "90400888": "santander", "00360305": "caixa", "16501555": "stone"};

function recebiveisCielo(texto, nome) {
  const out = [];
  for (const [n, r] of lerPlanilha(texto, nome, ALIASES_REC_CIELO, ["data_prevista", "tipo", "liquido"])) {
    let pago;
    try { pago = data(r.data_prevista); } catch (e) { continue; }
    if (!pago) continue;
    const tipo = normalizar(r.tipo || "");
    let bruto = dinheiro(r.bruto), liquido = dinheiro(r.liquido);
    const taxa = r.taxa ? Math.abs(dinheiro(r.taxa)) : qc(bruto - liquido);
    let produto;
    if (tipo.includes("venda")) produto = normalizarProduto(r.produto || "");
    else if (tipo.includes("aluguel")) produto = "aluguel";
    else if (tipo.includes("cancel") || tipo.includes("estorno") || tipo.includes("chargeback")) {
      produto = normalizarProduto(r.produto || ""); bruto = -Math.abs(bruto); liquido = -Math.abs(liquido);
    } else produto = "ajuste";
    const dv = r.data_venda ? data(r.data_venda) : (data(r.data_lancamento) || pago);
    out.push(Venda({adquirente: "cielo", estabelecimento: soDigitos(r.estabelecimento || ""), data_venda: dv,
      bandeira: normalizarBandeira(r.bandeira || ""), produto, parcelas: int1(r.parcelas), parcela: int1(r.parcela), bruto,
      taxa_cobrada: bruto >= 0 ? taxa : -taxa, liquido, data_prevista: pago, nsu: r.nsu || "", autorizacao: r.autorizacao || "",
      id_transacao: r.id_transacao || "", cartao: mascararCartao(r.cartao || ""), origem: `${nome}:${n}`, fonte: "recebivel",
      descricao_extra: (r.tipo || "") + (r.referencia ? ` ref ${r.referencia}` : "")}));
  }
  return out;
}

function pagamentosStone(texto, nome) {
  const banco = (ispb, nomeBanco) => {
    if (ISPB[ispb]) return ISPB[ispb];
    const t = normalizar(nomeBanco);
    for (const [k, b] of [["itau", "itau"], ["bradesco", "bradesco"], ["stone", "stone"], ["santander", "santander"], ["brasil", "bb"], ["caixa", "caixa"]])
      if (t.includes(k)) return b;
    return t;
  };
  const out = [];
  for (const [n, r] of lerPlanilha(texto, nome, ALIASES_PAG_STONE, ["valor", "id_pagamento", "vencimento"])) {
    if (!r.valor) continue;
    out.push({adquirente: "stone", estabelecimento: soDigitos(r.estabelecimento || ""), cnpj: soDigitos(r.cnpj || ""),
      data_vencimento: data(r.vencimento), data_pagamento: r.pagamento ? data(r.pagamento) : null, valor: dinheiro(r.valor),
      bandeira: normalizarBandeira(r.bandeira || ""), produto: normalizarProduto(r.modalidade || ""),
      banco: banco(soDigitos(r.ispb || ""), r.nome_banco || ""), agencia: soDigitos(r.agencia || ""),
      conta: soDigitos(r.conta || "") + (r.digito_conta ? `-${r.digito_conta}` : ""), id_pagamento: r.id_pagamento,
      status: r.status || "", origem: `${nome}:${n}`});
  }
  return out;
}

function ofx(texto, nome) {
  const tag = (b, t) => { const m = b.match(new RegExp(`<${t}>([^<\\r\\n]*)`, "i")); return m ? m[1].trim() : ""; };
  const BANCOS = {"341": "itau", "237": "bradesco", "001": "bb", "033": "santander", "104": "caixa"};
  const cod = tag(texto, "BANKID").replace(/^0+/, "").padStart(3, "0");
  const banco = BANCOS[cod] || cod || "banco";
  const ag = tag(texto, "BRANCHID"), ct = tag(texto, "ACCTID"), conta = ag ? `${ag}/${ct}` : ct;
  const out = [];
  const re = /<STMTTRN>([\s\S]*?)(?=<\/STMTTRN>|<STMTTRN>|<\/BANKTRANLIST>)/gi;
  let m, n = 0;
  while ((m = re.exec(texto))) {
    n++;
    const b = m[1], valor = dinheiro(tag(b, "TRNAMT"));
    if (valor <= 0) continue;
    const descricao = [tag(b, "NAME"), tag(b, "MEMO")].filter(Boolean).join(" ");
    out.push(Credito(Object.assign({banco, conta, data: data(tag(b, "DTPOSTED").slice(0, 8)), valor, descricao, fitid: tag(b, "FITID"),
      adquirente: identificarAdquirente(descricao), origem: `${nome}:#${n}`}, pistasSeAdquirente(descricao))));
  }
  return out;
}

// ---------------------------------------------------------------- PDF
// Remonta as linhas de cada página a partir das posições do texto (como o modo "layout" do pypdf):
// itens na mesma altura formam uma linha, a distância horizontal vira espaços e um salto vertical
// maior que o normal vira uma linha em branco.
async function textoPdf(pdfjs, bytes, maxPaginas) {
  const doc = await pdfjs.getDocument({data: bytes, isEvalSupported: false, disableFontFace: true, useSystemFonts: false}).promise;
  const n = maxPaginas ? Math.min(maxPaginas, doc.numPages) : doc.numPages, paginas = [];
  for (let p = 1; p <= n; p++) {
    const pg = await doc.getPage(p);
    const tc = await pg.getTextContent();
    paginas.push(layout(tc.items));
    pg.cleanup();
  }
  await doc.destroy();
  return paginas;
}
function layout(items) {
  const its = items.filter(it => it.str && it.str.trim()).map(it => ({s: it.str, x: it.transform[4], y: it.transform[5],
    w: it.width, h: Math.abs(it.transform[3]) || Math.abs(it.transform[0]) || 9}));
  its.sort((a, b) => b.y - a.y || a.x - b.x);
  const linhas = [];
  for (const it of its) {
    const l = linhas.length ? linhas[linhas.length - 1] : null;
    if (l && Math.abs(l.y - it.y) <= Math.max(1.5, it.h * 0.7)) l.its.push(it);
    else linhas.push({y: it.y, h: it.h, its: [it]});
  }
  const CH = 4.5; // largura de um caractere de 9 pt
  const out = [];
  let yAnt = null, hAnt = 9;
  for (const l of linhas) {
    if (yAnt !== null && yAnt - l.y > Math.max(hAnt, l.h) * 1.9) out.push("");
    l.its.sort((a, b) => a.x - b.x);
    let s = "", fim = null, col = 0;
    for (const it of l.its) {
      const alvo = Math.round(it.x / CH);
      if (fim === null) s = " ".repeat(Math.max(0, alvo));
      else {
        const gap = it.x - fim;
        if (gap > 0.6) s += " ".repeat(Math.max(1, Math.max(alvo - col, gap > it.h * 0.9 ? 2 : 1)));
      }
      s += it.s; col = s.length; fim = it.x + it.w;
    }
    out.push(s.replace(/\s+$/, ""));
    yAnt = l.y; hAnt = l.h;
  }
  return out.join("\n");
}

const RE_DATA = /^\s*(\d{2}\/\d{2}\/\d{4})\b/;
const RE_VALOR = /(?<![\d/.,])-?\d{1,3}(?:\.\d{3})*,\d{2}(?![\d,])/g;
const RE_DOC = /(?<![\d.,/-])\d{4,}(?![\d.,/-])/g;
const RE_CNPJ_CPF = /\d{2,3}\.\d{3}\.\d{3}\/\d{4}-\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}/g;
const espacos2 = (t) => t.replace(/\s{2,}/g, "  ").trim();
const limpar = (t) => espacos2(t.replace(RE_CNPJ_CPF, " ").replace(RE_VALOR, " ").replace(RE_DATA, " "));
const valoresDe = (l) => l.match(RE_VALOR) || [];

function continuar(atual, linha, pendente) {
  if (atual && !atual._complemento) { atual.descricao = espacos2(`${atual.descricao}  ${linha.trim()}`); atual._complemento = true; }
  else pendente.push(espacos2(linha));
  return atual;
}
function prefixo(pendente) { if (!pendente.length) return ""; const t = pendente.join("  ") + "  "; pendente.length = 0; return t; }
function cabecalho(tudo) {
  const m = tudo.match(/([A-Z][A-Z0-9 .&'-]+?)\s*\|?\s*CNPJ:?\s*([\d./-]{14,20})/);
  return [m ? m[1].trim() : "", m ? soDigitos(m[2]).slice(-14) : ""];
}

function bradesco(paginas, tudo) {
  const m = tudo.match(/Ag:\s*(\d+)\s*\|\s*CC:\s*([\d-]+)/);
  const [titular, cnpj] = cabecalho(tudo);
  const ext = {banco: "bradesco", agencia: m ? m[1].replace(/^0+/, "") : "", conta: m ? m[2] : "", titular, cnpj, lancamentos: [], avisos: []};
  let dia = null, saldo = null, atual = null; const pendente = [], totais = [];
  paginas.forEach((pagina, idx) => {
    for (const linha of pagina.split("\n")) {
      if (linha.includes("Saldos Invest")) break;
      if (!linha.trim() || /Folha \d+\/\d+|Extrato de:|Agência \||Total Disponível|Lançamento\s+Dcto|Nome do usuário|Data da operação|Extrato Mensal|\| CNPJ|Os dados acima|sujeitos a altera/.test(linha)) continue;
      const md = linha.match(RE_DATA);
      if (md) dia = data(md[1]);
      const valores = valoresDe(linha);
      if (linha.trim().startsWith("Total")) { if (valores.length >= 2) totais.push([dinheiro(valores[0]), dinheiro(valores[1])]); continue; }
      if (linha.includes("SALDO ANTERIOR") && valores.length) { saldo = dinheiro(valores[valores.length - 1]); atual = null; continue; }
      if (valores.length >= 2 && dia) {
        const valor = dinheiro(valores[0]), novo = dinheiro(valores[valores.length - 1]);
        const doc = linha.replace(RE_DATA, " ").replace(RE_VALOR, " ").replace(RE_CNPJ_CPF, " ").match(RE_DOC) || [];
        atual = {data: dia, valor, descricao: prefixo(pendente) + limpar(linha.replace(RE_DOC, " ")), documento: doc[0] || "", saldo: novo, pagina: idx + 1};
        if (saldo !== null && saldo + valor !== novo) ext.avisos.push(`saldo não fecha em ${PM.fmtData(dia)} (doc ${atual.documento})`);
        saldo = novo;
        ext.lancamentos.push(atual);
      } else if (!valores.length) atual = continuar(atual, linha, pendente);
    }
  });
  if (totais.length) {
    const cred = PM.soma(ext.lancamentos.filter(l => l.valor > 0), l => l.valor), deb = PM.soma(ext.lancamentos.filter(l => l.valor < 0), l => l.valor);
    const tc = PM.soma(totais, t => t[0]), td = PM.soma(totais, t => t[1]);
    if (cred !== tc || deb !== td) ext.avisos.push(`totais do extrato (${PM.brl(tc)} / ${PM.brl(td)}) diferentes do lido (${PM.brl(cred)} / ${PM.brl(deb)})`);
  }
  return ext;
}

function itau(paginas, tudo) {
  const m = tudo.match(/Agência\s+(\d+)\s+Conta\s+([\d-]+)/);
  const [titular, cnpj] = cabecalho(tudo);
  const ext = {banco: "itau", agencia: m[1], conta: m[2], titular, cnpj, lancamentos: [], avisos: []};
  let saldo = null, somaDia = 0, atual = null; const pendente = [];
  paginas.forEach((pagina, idx) => {
    for (const linha of pagina.split("\n")) {
      if (!linha.trim() || /Saldo total\s+Limite|Lançamentos do período|Data\s+Lançamentos\s+Razão|^\s*R\$ /.test(linha)) continue;
      const md = linha.match(RE_DATA), valores = valoresDe(linha);
      if (md && linha.includes("SALDO ANTERIOR") && valores.length) { saldo = dinheiro(valores[valores.length - 1]); somaDia = 0; atual = null; continue; }
      if (md && linha.includes("SALDO") && valores.length) {
        const novo = dinheiro(valores[valores.length - 1]), dia = data(md[1]);
        if (saldo !== null && saldo + somaDia !== novo) ext.avisos.push(`saldo do dia ${PM.fmtData(dia)} não fecha`);
        saldo = novo; somaDia = 0; atual = null; continue;
      }
      if (md && valores.length) {
        const valor = dinheiro(valores[valores.length - 1]);
        atual = {data: data(md[1]), valor, descricao: prefixo(pendente) + limpar(linha), documento: "", saldo: null, pagina: idx + 1};
        ext.lancamentos.push(atual); somaDia += valor;
      } else if (!valores.length && !md) atual = continuar(atual, linha, pendente);
    }
  });
  if (somaDia && saldo !== null) ext.avisos.push(`lançamentos após o último saldo do dia somam ${PM.brl(somaDia)}`);
  return ext;
}

function extratoPdf(paginas, nome) {
  const tudo = paginas.join("\n");
  let ext;
  if (tudo.includes("Razão Social") && /Agência\s+\d+\s+Conta\s+[\d-]+/.test(tudo)) ext = itau(paginas, tudo);
  else if (/Ag:\s*\d+\s*\|\s*CC:/.test(tudo) || tudo.includes("Dcto.")) ext = bradesco(paginas, tudo);
  else throw new Error(`${nome}: layout de extrato em PDF não reconhecido`);
  if (ext.avisos.length) throw new Error(`${nome}: a leitura não confere com os saldos do extrato: ${ext.avisos.slice(0, 3).join("; ")}`);
  const conta = `${ext.agencia}/${ext.conta}`, out = [];
  ext.lancamentos.forEach((l, i) => {
    if (l.valor <= 0) return;
    out.push(Credito(Object.assign({banco: ext.banco, conta, data: l.data, valor: l.valor, descricao: l.descricao,
      fitid: l.documento || `${l.data.replace(/-/g, "")}-${i + 1}`, adquirente: identificarAdquirente(l.descricao), origem: `${nome}:p${l.pagina}`},
      pistasSeAdquirente(l.descricao))));
  });
  return out;
}

const ehContaStone = (t) => t.includes("Stone Instituição de Pagamento") && t.includes("Extrato de conta corrente");
function contaStone(paginas, nome) {
  const tudo = paginas.slice(0, 1).join("\n");
  const m = tudo.match(/Stone Instituição de Pagamento S\.A\.\s+(\d+)\s+([^\n]+)/);
  const agencia = m ? m[1] : "", conta = m ? soDigitos(m[2]) : "";
  const movs = [];
  paginas.forEach((pagina, idx) => {
    for (const bloco of pagina.split(/\n\s*\n/)) {
      const ml = bloco.match(/(\d{2}\/\d{2}\/\d{2})\s+(Entrada|Saída)\s+/);
      if (!ml) continue;
      const vals = [...bloco.matchAll(/(-\s*)?R\$\s*([\d.]+,\d{2})/g)];
      if (!vals.length) continue;
      const valor = dinheiro(vals[0][2]) * (vals[0][1] ? -1 : 1);
      const saldo = vals.length > 1 ? dinheiro(vals[1][2]) * (vals[1][1] ? -1 : 1) : null;
      const texto = bloco.replace(/\s+/g, " ").trim();
      let cat = "outro";
      if (texto.includes("Pix | Maquininha")) cat = "pix_maquininha";
      else if (texto.includes("Transferência")) cat = "transferencia_pix";
      else if (/(Entrada|Saída)\s+Tarifa\b/.test(texto)) cat = "tarifa";
      movs.push({data: data(ml[1]), tipo: ml[2] === "Entrada" ? "entrada" : "saida", categoria: cat, valor, saldo, descricao: texto, pagina: idx + 1, tarifa: 0});
    }
  });
  movs.reverse();
  movs.forEach((mv, i) => {
    if (mv.categoria === "tarifa" && i > 0 && movs[i - 1].categoria === "pix_maquininha" && movs[i - 1].data === mv.data && !movs[i - 1].tarifa)
      movs[i - 1].tarifa = -mv.valor;
  });
  const avisos = []; let anterior = null;
  movs.forEach((mv, i) => {
    if (mv.categoria === "tarifa" && i > 0 && movs[i - 1].tarifa === -mv.valor) return;
    const delta = mv.valor - mv.tarifa;
    if (anterior !== null && mv.saldo !== null && anterior + delta !== mv.saldo) avisos.push(`${PM.fmtData(mv.data)} saldo ${PM.brl(mv.saldo)}`);
    if (mv.saldo !== null) anterior = mv.saldo;
  });
  if (!movs.length) throw new Error(`${nome}: nenhum lançamento encontrado no extrato da conta Stone`);
  if (avisos.length > Math.max(3, Math.floor(movs.length / 200))) throw new Error(`${nome}: a leitura não confere com os saldos: ${avisos.slice(0, 3).join("; ")}`);
  const out = [];
  movs.forEach((mv, i) => {
    if (mv.valor <= 0) return;
    const pix = mv.categoria === "pix_maquininha";
    out.push(Credito({banco: "stone", conta: `${agencia}/${conta}`, data: mv.data, valor: mv.valor, descricao: mv.descricao.slice(0, 200),
      fitid: `${mv.data.replace(/-/g, "")}-${i + 1}`, adquirente: pix ? "stone" : "", bandeira: pix ? "pix" : "", produto: pix ? "pix" : "",
      tarifa: mv.tarifa, origem: `${nome}:p${mv.pagina}`}));
  });
  return out;
}

// ---------------------------------------------------------------- identificar e ler
const TIPOS_VENDA = new Set(["stone", "cielo", "stone_recebimentos", "cielo_recebiveis"]);
async function detectar(nome, bytes, pdfjs) {
  const n = nome.toLowerCase(), suf = (n.match(/\.[^.]+$/) || [""])[0];
  if (suf === ".ofx") return {tipo: "ofx"};
  if (suf === ".pdf") {
    if (!pdfjs) throw new Error("o leitor de PDF não carregou");
    const paginas = await textoPdf(pdfjs, bytes.slice(), 1);
    return {tipo: ehContaStone(paginas[0] || "") ? "conta_stone" : "pdf"};
  }
  if (![".csv", ".txt", ".xls"].includes(suf)) return {tipo: null};
  const texto = lerTexto(bytes), bruto = texto.slice(0, 3000), cab = normalizar(bruto);
  let tipo = null;
  if (bruto.toLowerCase().includes("<ofx>")) tipo = "ofx";
  else if (cab.includes("identificador rastreavel do pagamento")) tipo = "stone_pagamentos";
  else if (cab.includes("data de vencimento original") && cab.includes("stone id")) tipo = "stone_recebimentos";
  else if (cab.includes("stonecode") || cab.includes("stone id")) tipo = "stone";
  else if (cab.includes("recebiveis detalhado")) tipo = "cielo_recebiveis";
  else if (cab.includes("cielo") || cab.split(" ").includes("tid")) tipo = "cielo";
  else if (n.includes("stone")) tipo = "stone";
  else if (n.includes("cielo")) tipo = "cielo";
  return {tipo, texto};
}

async function lerArquivo(nome, bytes, pdfjs) {
  nome = nome.split(/[\\/]/).pop();
  const {tipo, texto} = await detectar(nome, bytes, pdfjs);
  if (!tipo) return {arquivo: nome, status: "erro", mensagem: "formato não reconhecido"};
  try {
    let regs;
    if (tipo === "pdf" || tipo === "conta_stone") {
      const paginas = await textoPdf(pdfjs, bytes.slice());
      regs = tipo === "pdf" ? extratoPdf(paginas, nome) : contaStone(paginas, nome);
    } else {
      const t = texto ?? lerTexto(bytes);
      regs = {stone: () => importarVendas(t, nome, "stone", ALIASES_STONE), cielo: () => importarVendas(t, nome, "cielo", ALIASES_CIELO),
        ofx: () => ofx(t, nome), stone_pagamentos: () => pagamentosStone(t, nome),
        stone_recebimentos: () => importarVendas(t, nome, "stone", ALIASES_REC_STONE).map(r => Object.assign(r, {fonte: "recebivel"})),
        cielo_recebiveis: () => recebiveisCielo(t, nome)}[tipo]();
    }
    const classe = TIPOS_VENDA.has(tipo) ? "V" : (tipo === "stone_pagamentos" ? "P" : "C");
    if (classe !== "C") { // Pix da Stone vem sem Stonecode: se o arquivo inteiro é de um só estabelecimento, usa o dele
      const codigos = new Set(regs.map(r => r.estabelecimento).filter(Boolean));
      if (codigos.size === 1) { const [c] = codigos; for (const r of regs) if (!r.estabelecimento) r.estabelecimento = c; }
    }
    return {arquivo: nome, status: "ok", tipo, classe, registros: regs};
  } catch (e) {
    return {arquivo: nome, status: "erro", mensagem: e.message || String(e)};
  }
}

const L = {lerArquivo, detectar, textoPdf, layout, lerTexto, csvLinhas, lerPlanilha, Venda, Credito};
if (typeof module !== "undefined" && module.exports) module.exports = L; else raiz.PMLeitores = L;
})(typeof window !== "undefined" ? window : globalThis);
