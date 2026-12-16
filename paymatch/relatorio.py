"""Saídas: relatório HTML autocontido e planilhas CSV (abrem no Excel)."""
from __future__ import annotations

import base64
import csv
import html
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from .motor import (ATRASADO, DIVERGENTE, NAO_ENC, OK, PREVISTO, Resultado)
from .util import brl

ORDEM_GRAVIDADE = ["Depósito não encontrado", "Depósito a menor", "Taxa acima da contratada",
                   "Prazo acima do contratado", "Depósito atrasado", "Líquido incoerente",
                   "Depósito a maior", "Crédito sem venda correspondente",
                   "Estabelecimento sem cadastro", "Taxa não cadastrada", "Aluguel de máquina descontado",
                   "Cancelamento ou chargeback"]


def _fmt_cnpj(c: str) -> str:
    if len(c) == 14:
        return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"
    return c or "—"


def _dec(v: Decimal) -> str:
    return f"{v:.2f}".replace(".", ",")


def salvar_csv(res: Resultado, pasta: Path) -> list[Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    arq_oc = pasta / "ocorrencias.csv"
    with arq_oc.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["tipo", "adquirente", "cnpj", "empresa", "data", "impacto_rs", "descricao",
                    "referencia"])
        for o in _ordenar(res.ocorrencias):
            w.writerow([o.tipo, o.adquirente, _fmt_cnpj(o.cnpj), res.nomes.get(o.cnpj, ""),
                        o.data.strftime("%d/%m/%Y") if o.data else "", _dec(o.diferenca),
                        o.descricao, o.referencia])
    arq_rec = pasta / "recebimentos.csv"
    with arq_rec.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["data_prevista", "adquirente", "cnpj", "empresa", "qtd_vendas", "esperado",
                    "depositado", "diferenca", "data_deposito", "status", "creditos"])
        for r in res.recebimentos:
            w.writerow([r.data_prevista.strftime("%d/%m/%Y"), r.adquirente, _fmt_cnpj(r.cnpj),
                        res.nomes.get(r.cnpj, ""), r.qtd_vendas, _dec(r.esperado),
                        _dec(r.depositado), _dec(r.diferenca),
                        r.data_deposito.strftime("%d/%m/%Y") if r.data_deposito else "", r.status,
                        " | ".join(f"{c.banco} {c.conta} {c.fitid}" for c in r.creditos)])
    return [arq_oc, arq_rec]


def _ordenar(ocorrencias):
    def chave(o):
        i = ORDEM_GRAVIDADE.index(o.tipo) if o.tipo in ORDEM_GRAVIDADE else 99
        return (i, -o.diferenca, o.data or 0)
    return sorted(ocorrencias, key=lambda o: (chave(o)[0], -o.diferenca))


def _logo_data_uri() -> str:
    try:
        dados = (Path(__file__).parent / "logo.png").read_bytes()
    except OSError:
        return ""
    return "data:image/png;base64," + base64.b64encode(dados).decode()


LOGO = _logo_data_uri()
LOGO_IMG = f"<img src='{LOGO}' alt='PayMatch'>" if LOGO else ""
FONTES = ("<link rel='preconnect' href='https://fonts.gstatic.com' crossorigin>"
          "<link rel='stylesheet' href='https://fonts.googleapis.com/css2?family=Inter:wght@400;600"
          "&family=Montserrat:wght@600;700&display=swap'>")

CSS = """
:root{--azul:#022249;--azul2:#0b3a73;--verde:#40af03;--verde-esc:#2b7a00;--fundo:#f4f7fb;--tinta:#13203a;
--linha:#e3e8f0;--suave:#5a6780}
body{font-family:Inter,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:var(--fundo);
color:var(--tinta)}
h1,h2,.card .v,nav a{font-family:Montserrat,Inter,system-ui,sans-serif}
header{background:#fff;color:var(--azul);padding:14px 32px;display:flex;align-items:center;gap:24px;
flex-wrap:wrap;border-bottom:4px solid var(--verde)}
header img{height:52px;width:auto;display:block}header h1{margin:0;font-size:20px;color:var(--azul)}
header p{margin:2px 0 0;color:var(--suave);font-size:14px}header .t{flex:1;min-width:200px}
main{padding:24px 32px;max-width:1280px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-bottom:24px}
.card{background:#fff;border-radius:10px;padding:14px 16px;box-shadow:0 1px 3px #02224914;
border:1px solid var(--linha)}
.card .r{font-size:12px;color:var(--suave)}
.card .v{font-size:20px;font-weight:700;margin-top:4px;color:var(--azul)}.alerta .v{color:#b42318}
h2{font-size:17px;margin:28px 0 10px;color:var(--azul)}table{border-collapse:collapse;width:100%;
background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 1px 3px #02224914;font-size:13px}
th,td{padding:7px 10px;border-bottom:1px solid var(--linha);text-align:left;vertical-align:top}
th{background:var(--azul);color:#fff;font-weight:600}td.n{text-align:right;white-space:nowrap}
a{color:var(--azul2)}
.tag{display:inline-block;padding:2px 8px;border-radius:10px;font-size:12px;white-space:nowrap}
.ok{background:#e4f5d9;color:#256b00}.at{background:#fff4d6;color:#8a5a00}
.dv{background:#fde4e1;color:#b42318}.ne{background:#b42318;color:#fff}.pv{background:#e6edf8;color:var(--azul2)}
details{margin-bottom:10px}summary{cursor:pointer;font-weight:600;padding:8px 0;color:var(--azul)}
.muted{color:var(--suave);font-size:12px}
table.ponte{box-shadow:none;margin-top:8px}table.ponte th{background:transparent;color:var(--tinta)}
table.ponte td{padding:4px 2px;border-bottom:1px solid var(--linha)}
tr.alerta td{color:#b42318;font-weight:600}
@media(max-width:600px){header,main{padding-left:14px;padding-right:14px}header img{height:40px}}
"""

CLASSE = {OK: "ok", ATRASADO: "at", DIVERGENTE: "dv", NAO_ENC: "ne", PREVISTO: "pv"}


def gerar_html(res: Resultado, titulo: str = "PayMatch – Conciliação") -> str:
    e = html.escape
    s = res.resumo()
    datas = [v.data_venda for v in res.vendas]
    periodo = (f"{min(datas):%d/%m/%Y} a {max(datas):%d/%m/%Y}" if datas else "sem vendas")
    perda = sum((o.diferenca for o in res.ocorrencias
                 if o.tipo in ("Taxa acima da contratada", "Depósito a menor",
                               "Depósito não encontrado") and o.diferenca > 0), Decimal("0"))
    cards = [
        ("Vendas importadas", f"{s['vendas']:,}".replace(",", "."), ""),
        ("Valor bruto", brl(s["bruto"]), ""),
        ("Taxas cobradas", brl(s["taxas"]), ""),
        ("Líquido esperado (vencido)", brl(s["esperado_vencido"]), ""),
        ("Depositado no banco", brl(s["depositado"]), ""),
        ("A receber (futuro)", brl(s["a_receber"]), ""),
        ("Valor em risco", brl(perda), "alerta"),
    ]
    out = [f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><title>{e(titulo)}</title>"
           f"<meta name='viewport' content='width=device-width,initial-scale=1'>{FONTES}<style>{CSS}</style>"
           f"</head><body><header>{LOGO_IMG}<div class='t'><h1>{e(titulo)}</h1><p>Vendas de {periodo} · "
           f"{len(res.creditos)} créditos bancários lidos</p></div></header><main><div class='cards'>"]
    for rot, val, cls in cards:
        out.append(f"<div class='card {cls}'><div class='r'>{e(rot)}</div><div class='v'>{e(val)}</div></div>")
    out.append("</div>")

    out.append(secao_taxas_html(res))

    # resumo por tipo de ocorrência
    out.append("<h2>Ocorrências por tipo</h2><table><tr><th>Tipo</th><th>Qtd</th><th>Impacto</th></tr>")
    for tipo in sorted(s["por_tipo"], key=lambda t: ORDEM_GRAVIDADE.index(t) if t in ORDEM_GRAVIDADE else 99):
        qtd, imp = s["por_tipo"][tipo]
        out.append(f"<tr><td>{e(tipo)}</td><td class='n'>{qtd}</td><td class='n'>{e(brl(imp))}</td></tr>")
    if not s["por_tipo"]:
        out.append("<tr><td colspan='3'>Nenhuma ocorrência. Tudo conciliado.</td></tr>")
    out.append("</table>")

    # resumo por empresa e adquirente
    agg = defaultdict(lambda: [0, Decimal(0), Decimal(0), Decimal(0), Decimal(0)])
    for r in res.recebimentos:
        a = agg[(r.cnpj, r.adquirente)]
        a[0] += r.qtd_vendas
        if r.status == PREVISTO:
            a[4] += r.esperado
        else:
            a[1] += r.esperado
            a[2] += r.depositado
            a[3] += r.diferenca
    out.append("<h2>Recebimentos por empresa</h2><table><tr><th>Empresa</th><th>CNPJ</th>"
               "<th>Adquirente</th><th>Vendas</th><th>Esperado</th><th>Depositado</th>"
               "<th>Diferença</th><th>A receber</th></tr>")
    for (cnpj, adq), (qtd, esp, dep, dif, fut) in sorted(agg.items()):
        out.append(f"<tr><td>{e(res.nomes.get(cnpj, '—'))}</td><td>{_fmt_cnpj(cnpj)}</td><td>{e(adq)}</td>"
                   f"<td class='n'>{qtd}</td><td class='n'>{brl(esp)}</td><td class='n'>{brl(dep)}</td>"
                   f"<td class='n'>{brl(dif)}</td><td class='n'>{brl(fut)}</td></tr>")
    out.append("</table>")

    # recebimentos dia a dia
    out.append("<h2>Recebimentos dia a dia</h2><table><tr><th>Previsto</th><th>Empresa</th>"
               "<th>Adquirente</th><th>Vendas</th><th>Esperado</th><th>Depositado</th><th>Diferença</th>"
               "<th>Data crédito</th><th>Status</th></tr>")
    for r in res.recebimentos:
        out.append(f"<tr><td>{r.data_prevista:%d/%m/%Y}</td><td>{e(res.nomes.get(r.cnpj, '—'))}</td>"
                   f"<td>{e(r.adquirente)}</td><td class='n'>{r.qtd_vendas}</td>"
                   f"<td class='n'>{brl(r.esperado)}</td><td class='n'>{brl(r.depositado)}</td>"
                   f"<td class='n'>{brl(r.diferenca)}</td>"
                   f"<td>{r.data_deposito.strftime('%d/%m/%Y') if r.data_deposito else '—'}</td>"
                   f"<td><span class='tag {CLASSE.get(r.status, '')}'>{e(r.status)}</span></td></tr>")
    out.append("</table>")

    # detalhes
    out.append("<h2>Detalhe das ocorrências</h2>")
    por_tipo = defaultdict(list)
    for o in res.ocorrencias:
        por_tipo[o.tipo].append(o)
    for tipo in sorted(por_tipo, key=lambda t: ORDEM_GRAVIDADE.index(t) if t in ORDEM_GRAVIDADE else 99):
        lista = sorted(por_tipo[tipo], key=lambda o: -o.diferenca)
        out.append(f"<details{' open' if len(lista) <= 20 else ''}><summary>{e(tipo)} ({len(lista)})"
                   f"</summary><table><tr><th>Data</th><th>Empresa</th><th>Adquirente</th>"
                   f"<th>Descrição</th><th>Impacto</th><th>Referência</th></tr>")
        for o in lista[:500]:
            out.append(f"<tr><td>{o.data.strftime('%d/%m/%Y') if o.data else ''}</td>"
                       f"<td>{e(res.nomes.get(o.cnpj, '—'))}</td><td>{e(o.adquirente)}</td>"
                       f"<td>{e(o.descricao)}</td><td class='n'>{brl(o.diferenca)}</td>"
                       f"<td class='muted'>{e(o.referencia)}</td></tr>")
        if len(lista) > 500:
            out.append(f"<tr><td colspan='6' class='muted'>… mais {len(lista) - 500} no CSV.</td></tr>")
        out.append("</table></details>")
    out.append("<p class='muted'>Gerado pelo PayMatch. Valores em risco = taxa cobrada acima do "
               "contrato + depósitos a menor + depósitos não encontrados.</p></main></body></html>")
    return "".join(out)


# ---------------------------------------------------------------------------
# Do bruto ao líquido: taxas praticadas e descontos (pontos de atenção)
# ---------------------------------------------------------------------------
NOME_PRODUTO = {"debito": "Débito", "credito": "Crédito", "credito_prepago": "Crédito pré-pago", "pix": "Pix",
                "voucher": "Voucher"}


def taxas_praticadas(res) -> dict:
    """Agrupa o que compôs os pagamentos do período coberto pelos extratos."""
    from .motor import _coberto
    from .util import CENTAVO
    ponte: dict[str, dict] = defaultdict(lambda: defaultdict(Decimal))
    linhas: dict[tuple, dict] = defaultdict(lambda: defaultdict(Decimal))
    periodo: dict[str, list] = defaultdict(list)
    for v, dp in res.base:
        if v.produto == "pix":
            if id(v) not in res.pix_casados:
                continue
        elif not _coberto(dp, res.cobertura):
            continue
        periodo[v.adquirente].append(dp)
        p = ponte[v.adquirente]
        if v.produto in ("aluguel", "ajuste"):
            p["aluguel" if v.produto == "aluguel" else "outros"] += -v.liquido
        elif v.bruto < 0:
            p["cancelamentos"] += -v.liquido
        else:
            taxa = getattr(v, "_tarifa_conta", None)
            taxa = v.taxa_cobrada if taxa is None else taxa
            p["bruto"] += v.bruto
            p["taxas"] += taxa
            faixa = "1x" if v.parcelas <= 1 else ("2 a 5x" if v.parcelas <= 5 else "6 a 12x")
            k = (v.adquirente, v.bandeira, v.produto, faixa)
            ln = linhas[k]
            ln["qtd"] += 1
            ln["bruto"] += v.bruto
            ln["taxa"] += taxa
            t = res.cfg.taxa_para(v.adquirente, v.produto, v.bandeira, v.cnpj, v.parcelas, v.data_venda) \
                if res.cfg else None
            if t is not None:
                ln["contratada_rs"] += (v.bruto * t.taxa / 100 + t.tarifa).quantize(CENTAVO)
                ln["contratada"] = t.taxa
            else:
                ln["sem_contrato"] = Decimal(1)
    for adq, p in ponte.items():
        p["liquido"] = p["bruto"] - p["taxas"] - p["cancelamentos"] - p["aluguel"] - p["outros"]
    for r in res.recebimentos:
        if r.status != "Previsto" and r.adquirente in ponte:
            ponte[r.adquirente]["depositado"] += r.depositado
    for v, _ in res.base:
        if id(v) in res.pix_casados:
            ponte[v.adquirente]["depositado"] += v.bruto - (getattr(v, "_tarifa_conta", None) or v.taxa_cobrada)
    acima = defaultdict(Decimal)
    for o in res.ocorrencias:
        if o.tipo == "Taxa acima da contratada":
            acima[o.adquirente] += o.diferenca
    return {"ponte": ponte, "linhas": linhas, "periodo": periodo, "acima": acima}


def _pct(a: Decimal, b: Decimal) -> str:
    return f"{(a / b * 100):.2f}%".replace(".", ",") if b else "—"


def secao_taxas_html(res) -> str:
    e = html.escape
    d = taxas_praticadas(res)
    if not d["ponte"]:
        return ""
    out = ["<h2>Pontos de atenção: do valor vendido ao valor depositado</h2>"]
    out.append("<div class='cards'>")
    for adq, p in sorted(d["ponte"].items()):
        ds = d["periodo"][adq]
        per = f"pagamentos de {min(ds):%d/%m} a {max(ds):%d/%m/%Y}" if ds else ""
        descontos = p["taxas"] + p["aluguel"] + p["cancelamentos"] + p["outros"]
        itens = [("Vendido (bruto)", brl(p["bruto"]), ""),
                 ("Taxas descontadas", f"− {brl(p['taxas'])} ({_pct(p['taxas'], p['bruto'])})", "alerta")]
        if p["aluguel"]:
            itens.append(("Aluguel de máquina", f"− {brl(p['aluguel'])}", "alerta"))
        if p["cancelamentos"]:
            itens.append(("Cancelamentos e estornos", f"− {brl(p['cancelamentos'])}", "alerta"))
        if p["outros"]:
            itens.append(("Outros descontos", f"− {brl(p['outros'])}", "alerta"))
        if d["acima"].get(adq):
            itens.append(("Cobrado acima do contrato", brl(d["acima"][adq]), "alerta"))
        itens += [("Total descontado", f"− {brl(descontos)} ({_pct(descontos, p['bruto'])})", "alerta"),
                  ("Líquido esperado", brl(p["liquido"]), ""),
                  ("Depositado", brl(p["depositado"]), ""),
                  ("Diferença", brl(p["depositado"] - p["liquido"]),
                   "alerta" if abs(p["depositado"] - p["liquido"]) > Decimal("0.05") else "")]
        linhas = "".join(f"<tr class='{c}'><td>{e(r)}</td><td class='n'>{e(v)}</td></tr>" for r, v, c in itens)
        out.append(f"<div class='card'><div class='r'>{e(adq.title())} · {e(per)}</div>"
                   f"<table class='ponte'>{linhas}</table></div>")
    out.append("</div>")
    out.append("<h2>Taxas praticadas pelas adquirentes</h2><table><tr><th>Adquirente</th><th>Bandeira</th>"
               "<th>Modalidade</th><th>Parcelas</th><th>Vendas</th><th>Bruto</th><th>Taxa cobrada</th>"
               "<th>Taxa efetiva</th><th>Taxa contratada</th><th>Cobrado a mais</th></tr>")
    for (adq, band, prod, faixa), ln in sorted(d["linhas"].items()):
        contratada = f"{ln['contratada']}%".replace(".", ",") if ln.get("contratada") is not None and not ln.get("sem_contrato") \
            else "<span class='tag dv'>não cadastrada</span>"
        amais = ln["taxa"] - ln["contratada_rs"] if not ln.get("sem_contrato") else None
        # arredondamento por venda pode somar até ~1 centavo por transação
        cls = " class='alerta'" if amais is not None and amais > max(Decimal("0.05"), ln["qtd"] / 100) else ""
        out.append(f"<tr{cls}><td>{e(adq.title())}</td><td>{e(band.title())}</td><td>{e(NOME_PRODUTO.get(prod, prod))}</td>"
                   f"<td>{faixa}</td><td class='n'>{int(ln['qtd'])}</td><td class='n'>{brl(ln['bruto'])}</td>"
                   f"<td class='n'>{brl(ln['taxa'])}</td><td class='n'>{_pct(ln['taxa'], ln['bruto'])}</td>"
                   f"<td class='n'>{contratada}</td><td class='n'>{brl(amais) if amais is not None else '—'}</td></tr>")
    out.append("</table><p class='muted'>Taxa efetiva = taxa cobrada ÷ valor bruto. Pix: tarifa debitada na conta "
               "da adquirente. Considera os pagamentos do período coberto pelos extratos importados.</p>")
    return "".join(out)
