"""Interface web local do PayMatch (apenas biblioteca padrão do Python).

    python -m paymatch web -c config.toml [--banco paymatch.db] [--porta 8000]

Para exigir login, defina PAYMATCH_USUARIOS="joao:senha1,ana:senha2".
"""
from __future__ import annotations

import base64
import csv
import hmac
import html
import io
import os
import threading
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from email.parser import BytesParser
from email.policy import default as politica_email
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import motor
from .config import carregar_config
from .db import STATUS_EXCECAO, Banco
from .relatorio import CLASSE, CSS, FONTES, LOGO_IMG, ORDEM_GRAVIDADE, _fmt_cnpj, gerar_html, secao_taxas_html
from .servico import importar, reconciliar, taxas_vigentes
from .util import brl, dinheiro

e = html.escape

CSS_APP = CSS + """
nav{background:var(--azul);padding:0 32px;display:flex;gap:2px;flex-wrap:wrap}
nav a{color:#c9d6ea;text-decoration:none;padding:11px 14px;font-size:14px;font-weight:600;
border-bottom:3px solid transparent}nav a.on{color:#fff;border-bottom-color:var(--verde)}nav a:hover{color:#fff}
form.inline{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
input,select,button{font:inherit;font-size:13px;padding:6px 9px;border:1px solid #c5cedb;border-radius:6px}
button{background:var(--verde-esc);color:#fff;border-color:var(--verde-esc);cursor:pointer;font-weight:600}
button:hover{background:#236500}button.sec{background:#fff;color:var(--azul);border-color:#c5cedb}
.box{background:#fff;border-radius:10px;padding:16px;box-shadow:0 1px 3px #02224914;margin-bottom:16px;
border:1px solid var(--linha)}
.msg{padding:10px 14px;border-radius:8px;margin-bottom:12px;background:#e4f5d9;border-left:4px solid var(--verde)}
table.form input{width:100%;min-width:110px}
.msg.erro{background:#fde4e1;border-left-color:#b42318}.filtros{margin-bottom:12px}
@media(max-width:600px){nav{padding:0 8px}}
"""


ADQUIRENTES = [("stone", "Stone"), ("cielo", "Cielo"), ("rede", "Rede"), ("getnet", "Getnet"),
               ("fitcard", "Fitcard")]
BANDEIRAS = [("visa", "Visa"), ("mastercard", "Mastercard"), ("elo", "Elo"), ("amex", "Amex"),
             ("hipercard", "Hipercard"), ("diners", "Diners"), ("outras", "Outras"), ("pix", "Pix")]
# chave, rótulo, produto, faixa de parcelas, prazo padrão, tipo de prazo padrão
LINHAS = [
    ("deb", "Débito", "debito", (1, 1), 1, "uteis"),
    ("cav", "Crédito à vista", "credito", (1, 1), 30, "corridos"),
    ("c25", "Crédito 2 a 5x", "credito", (2, 5), 30, "corridos"),
    ("c612", "Crédito 6 a 12x", "credito", (6, 12), 30, "corridos"),
    ("cpp", "Crédito pré-pago", "credito_prepago", (1, 1), 2, "uteis"),
    ("pix", "Pix", "pix", (1, 1), 0, "uteis"),
]


def _tipo_ordem(t):
    return ORDEM_GRAVIDADE.index(t) if t in ORDEM_GRAVIDADE else 99


class App:
    def __init__(self, config: str, banco: str):
        self.caminho_config = config
        self.cfg = carregar_config(config)
        self.banco = Banco(banco)
        self.trava = threading.Lock()
        self.res = None
        self.ultima_sync: dict = {}
        self.atualizar()

    def atualizar(self):
        with self.trava:
            self.cfg = taxas_vigentes(self.banco, carregar_config(self.caminho_config))
            self.res, self.ultima_sync = reconciliar(self.banco, self.cfg)

    # ---------------- páginas ----------------
    def pagina(self, titulo: str, corpo: str, ativo: str) -> str:
        links = [("/", "Painel"), ("/excecoes", "Exceções"), ("/recebimentos", "Recebimentos"),
                 ("/arquivos", "Arquivos"), ("/taxas", "Taxas"), ("/cadastro", "Empresas"), ("/auditoria", "Auditoria"),
                 ("/relatorio", "Relatório")]
        nav = "".join(f"<a href='{u}' class='{'on' if u == ativo else ''}'>{t}</a>" for u, t in links)
        return (f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
                f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>{e(titulo)} · PayMatch</title>{FONTES}<style>{CSS_APP}</style></head><body>"
                f"<header>{LOGO_IMG}<div class='t'><h1>{e(titulo)}</h1><p>Conciliação de cartões × "
                f"extrato bancário</p></div></header>"
                f"<nav>{nav}</nav><main>{corpo}</main></body></html>")

    def painel(self, msg: str = "") -> str:
        r = self.res
        s = r.resumo()
        p = self.banco.painel()
        vencidos = [x for x in r.recebimentos if x.status != motor.PREVISTO]
        auto = [x for x in vencidos if x.status in (motor.OK, motor.ATRASADO)]
        pct_qtd = (len(auto) / len(vencidos) * 100) if vencidos else 0
        val_venc = sum((x.esperado for x in vencidos), Decimal(0))
        val_auto = sum((x.esperado for x in auto), Decimal(0))
        pct_val = (val_auto / val_venc * 100) if val_venc else 0
        idade = (date.today() - date.fromisoformat(p["mais_antiga"])).days if p["mais_antiga"] else 0
        cards = [
            ("Conciliado automaticamente", f"{pct_qtd:.0f}% dos depósitos · {pct_val:.0f}% do valor", ""),
            ("Exceções pendentes", str(p["pendentes"]), "alerta" if p["pendentes"] else ""),
            ("Valor em divergência", brl(p["valor_pendente"]), "alerta" if p["valor_pendente"] else ""),
            ("Exceção mais antiga", f"{idade} dias" if p["mais_antiga"] else "—", ""),
            ("Recuperado", brl(p["recuperado"]), ""),
            ("Vendas importadas", f"{s['vendas']:,}".replace(",", "."), ""),
            ("Taxas cobradas", brl(s["taxas"]), ""),
            ("A receber (futuro)", brl(s["a_receber"]), ""),
        ]
        faltam = [n for a, n in ADQUIRENTES if a in {v.adquirente for v in r.vendas} and not self.banco.taxas(a)]
        aviso = (f"<div class='msg erro'>Cadastre as taxas contratadas de {e(', '.join(faltam))} para o PayMatch "
                 f"conferir se a cobrança está certa. <a href='/taxas?adquirente="
                 f"{dict((n, a) for a, n in ADQUIRENTES)[faltam[0]]}'>Cadastrar taxas</a></div>") if faltam else ""
        out = [msg, aviso, "<div class='cards'>"]
        for rot, val, cls in cards:
            out.append(f"<div class='card {cls}'><div class='r'>{e(rot)}</div><div class='v'>{e(val)}</div></div>")
        out.append("</div>")
        out.append("<div class='box'><b>Importar arquivos</b><p class='muted'>Relatórios de vendas da Stone "
                   "e da Cielo (CSV), comprovantes de pagamento da Stone, extrato da conta Stone (PDF) e extratos do Itaú e do Bradesco (OFX ou PDF). Pode mandar vários de uma vez; "
                   "arquivos repetidos são ignorados.</p><form class='inline' method='post' "
                   "action='/importar' enctype='multipart/form-data'><input type='file' name='arquivos' "
                   "multiple required><button>Importar e conciliar</button></form></div>")
        out.append("<h2>Exceções pendentes por tipo</h2><table><tr><th>Tipo</th><th>Qtd</th><th>Impacto</th></tr>")
        for tipo in sorted(p["por_tipo"], key=_tipo_ordem):
            n, v = p["por_tipo"][tipo]
            out.append(f"<tr><td><a href='/excecoes?tipo={quote(tipo)}'>{e(tipo)}</a></td>"
                       f"<td class='n'>{n}</td><td class='n'>{brl(v)}</td></tr>")
        if not p["por_tipo"]:
            out.append("<tr><td colspan='3'>Nenhuma exceção pendente.</td></tr>")
        out.append("</table>")
        out.append(secao_taxas_html(r))
        out.append(self._por_empresa())
        return self.pagina("Painel", "".join(out), "/")

    def _por_empresa(self) -> str:
        agg = defaultdict(lambda: [0, Decimal(0), Decimal(0), Decimal(0)])
        for x in self.res.recebimentos:
            a = agg[(x.cnpj, x.adquirente)]
            if x.status == motor.PREVISTO:
                a[3] += x.esperado
            else:
                a[0] += 1
                a[1] += x.esperado
                a[2] += x.depositado
        out = ["<h2>Recebimentos por empresa</h2><table><tr><th>Empresa</th><th>CNPJ</th><th>Adquirente</th>"
               "<th>Esperado (vencido)</th><th>Depositado</th><th>Diferença</th><th>A receber</th></tr>"]
        for (cnpj, adq), (n, esp, dep, fut) in sorted(agg.items()):
            out.append(f"<tr><td>{e(self.res.nomes.get(cnpj, '—'))}</td><td>{_fmt_cnpj(cnpj)}</td>"
                       f"<td>{e(adq)}</td><td class='n'>{brl(esp)}</td><td class='n'>{brl(dep)}</td>"
                       f"<td class='n'>{brl(dep - esp)}</td><td class='n'>{brl(fut)}</td></tr>")
        out.append("</table>")
        return "".join(out)

    def excecoes(self, q: dict) -> str:
        tipo, status, cnpj = q.get("tipo", ""), q.get("status", "pendentes"), q.get("cnpj", "")
        linhas = self.banco.excecoes(tipo, status, cnpj)
        tipos = sorted({r["tipo"] for r in self.banco.excecoes(status="")}, key=_tipo_ordem)
        opt = lambda val, atual, rot: f"<option value='{e(val)}'{' selected' if val == atual else ''}>{e(rot)}</option>"
        filtro = ("<form class='inline filtros' method='get'><select name='tipo'>" + opt("", tipo, "Todos os tipos")
                  + "".join(opt(t, tipo, t) for t in tipos) + "</select><select name='status'>"
                  + opt("pendentes", status, "Pendentes") + opt("", status, "Todos")
                  + "".join(opt(k, status, v) for k, v in STATUS_EXCECAO.items()) + "</select><select name='cnpj'>"
                  + opt("", cnpj, "Todas as empresas")
                  + "".join(opt(c, cnpj, n) for c, n in self.res.nomes.items())
                  + "</select><button>Filtrar</button>"
                  + f"<a href='/exportar/excecoes.csv?tipo={quote(tipo)}&status={quote(status)}&cnpj={quote(cnpj)}'>"
                  "baixar CSV</a></form>")
        out = [filtro, f"<p class='muted'>{len(linhas)} exceção(ões)</p><table><tr><th>Data</th><th>Tipo</th>"
               "<th>Empresa</th><th>Adq.</th><th>Descrição</th><th>Impacto</th><th>Status</th><th>Ação</th></tr>"]
        for r in linhas:
            cls = {"aberta": "dv", "contestacao": "at", "recuperada": "ok", "resolvida": "ok",
                   "ignorada": "pv", "auto": "ok"}.get(r["status"], "")
            acoes = "".join(opt(k, r["status"], v) for k, v in STATUS_EXCECAO.items() if k != "auto")
            nota = f"<div class='muted'>{e(r['nota'])}</div>" if r["nota"] else ""
            out.append(
                f"<tr><td>{_d(r['data'])}</td><td>{e(r['tipo'])}</td><td>{e(self.res.nomes.get(r['cnpj'], '—'))}</td>"
                f"<td>{e(r['adquirente'])}</td><td>{e(r['descricao'])}<div class='muted'>{e(r['referencia'] or '')}"
                f"</div></td><td class='n'>{brl(Decimal(r['impacto']) / 100)}</td><td><span class='tag {cls}'>"
                f"{e(STATUS_EXCECAO.get(r['status'], r['status']))}</span>{nota}</td><td>"
                f"<form class='inline' method='post' action='/excecoes/{r['id']}'><select name='status'>{acoes}"
                f"</select><input name='nota' placeholder='nota / motivo' size='14'>"
                f"<input name='recuperado' placeholder='R$ recuperado' size='8'><button class='sec'>Salvar</button>"
                f"</form></td></tr>")
        out.append("</table>")
        return self.pagina("Exceções", "".join(out), "/excecoes")

    def recebimentos(self) -> str:
        out = ["<table><tr><th>Previsto</th><th>Empresa</th><th>Adquirente</th><th>Vendas</th><th>Esperado</th>"
               "<th>Depositado</th><th>Diferença</th><th>Crédito</th><th>Status</th></tr>"]
        for x in sorted(self.res.recebimentos, key=lambda x: x.data_prevista, reverse=True):
            cred = "<br>".join(f"{e(c.banco)} {e(c.conta)} {c.data:%d/%m} {brl(c.valor)}" for c in x.creditos)
            if x.pagamento is not None:
                p = x.pagamento
                cred = (f"repasse {e(p.produto)} {e(p.bandeira)} <span class='muted'>{e(p.id_pagamento)}</span>"
                        + (f"<br>{cred}" if cred else ""))
            out.append(f"<tr><td>{x.data_prevista:%d/%m/%Y}</td><td>{e(self.res.nomes.get(x.cnpj, '—'))}</td>"
                       f"<td>{e(x.adquirente)}</td><td class='n'>{x.qtd_vendas}</td><td class='n'>{brl(x.esperado)}</td>"
                       f"<td class='n'>{brl(x.depositado)}</td><td class='n'>{brl(x.diferenca)}</td>"
                       f"<td class='muted'>{cred or '—'}</td><td><span class='tag {CLASSE.get(x.status, '')}'>"
                       f"{e(x.status)}</span></td></tr>")
        out.append("</table>")
        return self.pagina("Recebimentos", "".join(out), "/recebimentos")

    def arquivos(self) -> str:
        out = ["<table><tr><th>Importado em</th><th>Arquivo</th><th>Tipo</th><th>Registros</th><th>Novos</th>"
               "<th>Usuário</th><th>SHA-256</th></tr>"]
        for a in self.banco.arquivos():
            out.append(f"<tr><td>{e(a['importado_em'].replace('T', ' '))}</td><td>{e(a['nome'])}</td>"
                       f"<td>{e(a['tipo'])}</td><td class='n'>{a['linhas']}</td><td class='n'>{a['novos']}</td>"
                       f"<td>{e(a['usuario'] or '')}</td><td class='muted'>{a['sha256'][:16]}…</td></tr>")
        out.append("</table>")
        return self.pagina("Arquivos", "".join(out), "/arquivos")

    def taxas(self, q: dict | None = None, msg: str = "") -> str:
        q = q or {}
        adq = q.get("adquirente") or "stone"
        hoje = date.today()
        vigentes = [t for t in self.banco.taxas(adq, hoje)]
        # valor atual de cada célula: regra exata da bandeira, senão a regra "todas"
        def atual(prod, faixa, band):
            alvo = "*" if band in ("outras", "pix") else band
            return next((t for t in vigentes if t.produto == prod and (t.parcelas_min, t.parcelas_max) == faixa
                         and t.bandeira == alvo), None)

        abas = "".join(f"<a href='/taxas?adquirente={a}' class='tag {'ok' if a == adq else 'pv'}' "
                       f"style='text-decoration:none;margin-right:6px'>{n}</a>" for a, n in ADQUIRENTES)
        out = [msg, f"<div class='box'><b>Taxas contratadas</b><p class='muted'>Preencha como está no contrato ou "
               f"no app da adquirente. Deixe em branco o que você não aceita. O PayMatch confere cada venda contra "
               f"estas taxas e aponta qualquer cobrança acima.</p>{abas}</div>"]
        if not vigentes:
            out.append(f"<div class='msg erro'>Ainda não há taxas cadastradas para {e(dict(ADQUIRENTES).get(adq, adq))}. "
                       "Sem elas não dá para saber se a adquirente cobrou certo.</div>")
        out.append(f"<form method='post' action='/taxas'><input type='hidden' name='adquirente' value='{e(adq)}'>"
                   "<table><tr><th>Modalidade</th>" + "".join(f"<th>{n}</th>" for _, n in BANDEIRAS) +
                   "<th>Prazo de pagamento</th></tr>")
        for chave, rotulo, prod, faixa, prazo_pad, tipo_pad in LINHAS:
            out.append(f"<tr><td>{rotulo}</td>")
            prazo, tipo = prazo_pad, tipo_pad
            geral = atual(prod, faixa, "outras")
            for band, _ in BANDEIRAS:
                t = atual(prod, faixa, band)
                if t is not None:
                    prazo, tipo = t.prazo, t.prazo_tipo
                val = f"{t.taxa}".replace(".", ",") if t is not None else ""
                dica = (f"{geral.taxa}".replace(".", ",") + " (outras)") if geral is not None and band not in ("outras", "pix") else "%"
                if prod == "pix" and band != "pix":
                    out.append("<td class='muted'>—</td>")
                    continue
                if prod != "pix" and band == "pix":
                    out.append("<td class='muted'>—</td>")
                    continue
                out.append(f"<td><input name='t_{chave}_{band}' value='{e(val)}' size='9' inputmode='decimal' "
                           f"placeholder='{e(dica)}'></td>")
            sel = "".join(f"<option value='{v}'{' selected' if v == tipo else ''}>{r}</option>"
                          for v, r in (("uteis", "dias úteis"), ("corridos", "dias corridos")))
            out.append(f"<td>D+<input name='p_{chave}' value='{prazo}' size='2'> <select name='pt_{chave}'>{sel}"
                       f"</select></td></tr>")
        out.append("</table><p class='muted'>Taxas em %. A coluna Outras vale para toda bandeira sem taxa própria (o valor aparece em cinza nas outras colunas). "
                   "Prazo do parcelado vale por parcela.</p><div class='box'><label>Vale a partir de "
                   "<input type='date' name='vigente_de'></label> <span class='muted'>Em branco: vale para todas as "
                   "vendas. Com data: as taxas anteriores continuam valendo para as vendas antes dela.</span>"
                   "<br><br><button>Salvar taxas e reconciliar</button></div></form>")
        historico = [t for t in self.banco.taxas(adq) if t.vigente_ate]
        if historico:
            out.append("<h2>Taxas anteriores</h2><table><tr><th>Modalidade</th><th>Bandeira</th><th>Parcelas</th>"
                       "<th>Taxa</th><th>Vigência</th></tr>")
            for t in historico:
                out.append(f"<tr><td>{e(t.produto)}</td><td>{e(t.bandeira)}</td><td>{t.parcelas_min}–{t.parcelas_max}</td>"
                           f"<td class='n'>{t.taxa}%</td><td>{_d(t.vigente_de) or '…'} a {_d(t.vigente_ate)}</td></tr>")
            out.append("</table>")
        out.append("<h2>Empresas</h2><table><tr><th>Empresa</th><th>CNPJ</th><th>Stone</th><th>Cielo</th>"
                   "<th>Contas</th></tr>")
        for emp in self.cfg.empresas:
            out.append(f"<tr><td>{e(emp.nome)}</td><td>{_fmt_cnpj(emp.cnpj)}</td>"
                       f"<td>{e(', '.join(sorted(emp.estabelecimentos.get('stone', []))))}</td>"
                       f"<td>{e(', '.join(sorted(emp.estabelecimentos.get('cielo', []))))}</td>"
                       f"<td>{e(', '.join(sorted(emp.contas)))}</td></tr>")
        out.append(f"</table><p class='muted'>Para incluir ou mudar empresas e contas, use a aba <a href='/cadastro'>Empresas</a>.</p>")
        return self.pagina("Taxas", "".join(out), "/taxas")

    def salvar_taxas(self, form: dict, usuario: str) -> str:
        from .config import Taxa
        adq = form.get("adquirente", "")
        if adq not in dict(ADQUIRENTES):
            raise ValueError("adquirente inválida")
        novas, erros = [], []
        for chave, rotulo, prod, faixa, _, _ in LINHAS:
            try:
                prazo = int(form.get(f"p_{chave}", "0") or 0)
            except ValueError:
                erros.append(f"prazo de {rotulo}")
                continue
            tipo = form.get(f"pt_{chave}", "uteis")
            valores = {}
            for band, _ in BANDEIRAS:
                bruto = form.get(f"t_{chave}_{band}", "").strip().replace("%", "")
                if not bruto:
                    continue
                try:
                    taxa = dinheiro(bruto)
                except (ValueError, InvalidOperation):
                    erros.append(f"{rotulo} {band}: {bruto}")
                    continue
                if not (0 <= taxa < 30):
                    erros.append(f"{rotulo} {band}: {bruto}%")
                    continue
                valores[band] = taxa
            for band, taxa in valores.items():
                novas.append(Taxa(adquirente=adq, produto=prod, bandeira="*" if band in ("outras", "pix") else band,
                                  parcelas_min=faixa[0], parcelas_max=faixa[1], taxa=taxa, prazo=prazo,
                                  prazo_tipo=tipo if tipo in ("uteis", "corridos") else "uteis"))
        if erros:
            return self.taxas({"adquirente": adq}, "<div class='msg erro'>Não salvei. Confira: "
                              + e("; ".join(erros)) + "</div>")
        vig = date.fromisoformat(form["vigente_de"]) if form.get("vigente_de") else None
        self.banco.gravar_taxas(adq, novas, vig, usuario)
        self.atualizar()
        return self.taxas({"adquirente": adq}, f"<div class='msg'>{len(novas)} taxas salvas. Conciliação refeita.</div>")

    def cadastro(self, msg: str = "") -> str:
        linhas = list(self.cfg.empresas) + [None, None]
        out = [msg, "<div class='box'><p class='muted'>Cada empresa (CNPJ) com seus códigos nas adquirentes "
               "(Stonecode, número do estabelecimento na Cielo, Fitcard) e as contas bancárias onde caem os "
               "pagamentos, no formato agência/conta. Separe vários códigos ou contas por vírgula. Para tirar uma "
               "empresa, apague o CNPJ.</p><form method='post' action='/cadastro'><div style='overflow-x:auto'><table class='form'><tr><th>Nome</th>"
               "<th>CNPJ</th><th>Stone</th><th>Cielo</th><th>Fitcard</th><th>Contas bancárias</th></tr>"]
        for i, emp in enumerate(linhas):
            def v(x):
                return e(x) if x else ""
            est = emp.estabelecimentos if emp else {}
            out.append(
                f"<tr><td><input name='nome_{i}' value='{v(emp.nome if emp else '')}' size='22'></td>"
                f"<td><input name='cnpj_{i}' value='{v(_fmt_cnpj(emp.cnpj) if emp else '')}' size='18'></td>"
                + "".join(f"<td><input name='{a}_{i}' value='{v(', '.join(sorted(est.get(a, ()))))}' size='14'></td>"
                          for a in ("stone", "cielo", "fitcard"))
                + f"<td><input name='contas_{i}' value='{v(', '.join(sorted(emp.contas)) if emp else '')}' size='30'>"
                f"</td></tr>")
        out.append(f"</table></div><input type='hidden' name='n' value='{len(linhas)}'><p><button>Salvar empresas"
                   "</button></p></form></div>")
        return self.pagina("Empresas", "".join(out), "/cadastro")

    def salvar_cadastro(self, form: dict, usuario: str) -> str:
        from .config import Empresa, config_para_toml
        from .util import so_digitos
        empresas, erros = [], []
        for i in range(int(form.get("n", "0") or 0)):
            cnpj = so_digitos(form.get(f"cnpj_{i}", ""))
            if not cnpj:
                continue
            if len(cnpj) != 14:
                erros.append(f"CNPJ {form.get(f'cnpj_{i}')}")
                continue
            def lista(campo):
                return {x.strip() for x in form.get(f"{campo}_{i}", "").replace(";", ",").split(",") if x.strip()}
            empresas.append(Empresa(cnpj=cnpj, nome=form.get(f"nome_{i}", "").strip() or cnpj,
                                    estabelecimentos={a: {so_digitos(c) for c in lista(a) if so_digitos(c)}
                                                      for a in ("stone", "cielo", "fitcard")},
                                    contas=lista("contas")))
        if erros:
            return self.cadastro("<div class='msg erro'>Não salvei. Confira: " + e("; ".join(erros)) + "</div>")
        antes = len(self.cfg.empresas)
        self.cfg.empresas = empresas
        Path(self.caminho_config).write_text(config_para_toml(self.cfg), encoding="utf-8")
        self.banco.auditar(usuario, "empresas", "cadastro", f"{antes} empresas", f"{len(empresas)} empresas")
        self.atualizar()
        return self.cadastro(f"<div class='msg'>{len(empresas)} empresas salvas. Conciliação refeita.</div>")

    def auditoria(self) -> str:
        out = ["<table><tr><th>Quando</th><th>Usuário</th><th>Ação</th><th>Alvo</th><th>Antes</th><th>Depois</th>"
               "<th></th></tr>"]
        for a in self.banco.trilha():
            botao = (f"<form method='post' action='/desfazer/{a['id']}'><button class='sec'>Desfazer</button></form>"
                     if a["acao"] in ("status", "resolver_auto") else "")
            alvo = (f"<a href='/excecoes?status='>exceção {e(a['alvo'])}</a>"
                    if a["acao"] in ("status", "resolver_auto", "desfazer", "reabrir") else e(a["alvo"]))
            out.append(f"<tr><td>{e(a['quando'].replace('T', ' '))}</td><td>{e(a['usuario'])}</td>"
                       f"<td>{e(a['acao'])}</td><td>{alvo}</td><td>{e(a['antes'] or '')}</td>"
                       f"<td>{e(a['depois'] or '')}</td><td>{botao}</td></tr>")
        out.append("</table>")
        return self.pagina("Auditoria", "".join(out), "/auditoria")

    def csv_excecoes(self, q: dict) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["id", "data", "tipo", "empresa", "cnpj", "adquirente", "descricao", "impacto", "status",
                    "nota", "referencia"])
        for r in self.banco.excecoes(q.get("tipo", ""), q.get("status", ""), q.get("cnpj", ""), 100000):
            w.writerow([r["id"], _d(r["data"]), r["tipo"], self.res.nomes.get(r["cnpj"], ""), _fmt_cnpj(r["cnpj"]),
                        r["adquirente"], r["descricao"], f"{r['impacto'] / 100:.2f}".replace(".", ","),
                        STATUS_EXCECAO.get(r["status"], r["status"]), r["nota"], r["referencia"]])
        return ("﻿" + buf.getvalue()).encode("utf-8")


def _d(v) -> str:
    if not v:
        return ""
    if isinstance(v, str):
        v = date.fromisoformat(v)
    return f"{v:%d/%m/%Y}"


def _usuarios() -> dict[str, str]:
    bruto = os.environ.get("PAYMATCH_USUARIOS", "")
    return dict(p.split(":", 1) for p in bruto.split(",") if ":" in p)


class Resposta:
    def __init__(self, corpo=b"", tipo="text/html; charset=utf-8", status=200, extra=None, redirecionar=None,
                 baixar=None):
        self.corpo = corpo.encode("utf-8") if isinstance(corpo, str) else corpo
        self.tipo, self.status, self.extra = tipo, status, extra or {}
        self.redirecionar = redirecionar
        self.baixar = baixar  # nome do arquivo, quando a resposta é um download


def responder(app: App, metodo: str, caminho: str, q: dict, form: dict, arquivos: list, usuario: str,
              referer: str = "") -> Resposta:
    """Roteamento sem HTTP: usado pelo servidor local e pela versão que roda no navegador."""
    if metodo == "GET":
        rotas = {
            "/": lambda: app.painel(),
            "/excecoes": lambda: app.excecoes(q),
            "/recebimentos": app.recebimentos,
            "/arquivos": app.arquivos,
            "/taxas": lambda: app.taxas(q),
            "/cadastro": app.cadastro,
            "/auditoria": app.auditoria,
            "/relatorio": lambda: gerar_html(app.res),
        }
        if caminho in rotas:
            return Resposta(rotas[caminho]())
        if caminho == "/exportar/excecoes.csv":
            return Resposta(app.csv_excecoes(q), "text/csv; charset=utf-8", baixar="excecoes.csv",
                            extra={"Content-Disposition": "attachment; filename=excecoes.csv"})
        return Resposta("não encontrado", "text/plain; charset=utf-8", 404)
    if caminho == "/importar":
        resultados = [importar(app.banco, nome, conteudo, usuario) for nome, conteudo in arquivos]
        app.atualizar()
        sync = app.ultima_sync
        itens = "".join(f"<li><b>{e(r['arquivo'])}</b>: {e(r['mensagem'])}</li>" for r in resultados)
        erro = any(r["status"] == "erro" for r in resultados)
        msg = (f"<div class='msg{' erro' if erro else ''}'><ul>{itens}</ul>Reconciliação: "
               f"{sync.get('novas', 0)} exceções novas, {sync.get('resolvidas_auto', 0)} resolvidas "
               f"automaticamente.</div>")
        r = Resposta(app.painel(msg))
        r.resultados = resultados
        return r
    if caminho.startswith("/excecoes/"):
        rec = None
        if form.get("recuperado", "").strip():
            try:
                rec = dinheiro(form["recuperado"])
            except (ValueError, InvalidOperation):
                rec = None
        app.banco.mudar_status(int(caminho.rsplit("/", 1)[1]), form.get("status", "aberta"),
                               form.get("nota", "").strip(), usuario, rec)
        return Resposta(redirecionar=referer or "/excecoes")
    if caminho == "/taxas":
        return Resposta(app.salvar_taxas(form, usuario))
    if caminho == "/cadastro":
        return Resposta(app.salvar_cadastro(form, usuario))
    if caminho.startswith("/desfazer/"):
        app.banco.desfazer(int(caminho.rsplit("/", 1)[1]), usuario)
        return Resposta(redirecionar="/auditoria")
    return Resposta("não encontrado", "text/plain; charset=utf-8", 404)


def criar_handler(app: App):
    usuarios = _usuarios()

    class Handler(BaseHTTPRequestHandler):
        server_version = "PayMatch"

        def log_message(self, fmt, *args):
            pass

        def _usuario(self) -> str | None:
            if not usuarios:
                return "local"
            cab = self.headers.get("Authorization", "")
            if cab.startswith("Basic "):
                try:
                    u, s = base64.b64decode(cab[6:]).decode().split(":", 1)
                except Exception:
                    return None
                if u in usuarios and hmac.compare_digest(usuarios[u], s):
                    return u
            return None

        def _negar(self):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="PayMatch"')
            self.end_headers()

        def _enviar(self, r: Resposta):
            if r.redirecionar:
                self.send_response(303)
                self.send_header("Location", r.redirecionar)
                self.end_headers()
                return
            self.send_response(r.status)
            self.send_header("Content-Type", r.tipo)
            self.send_header("Content-Length", str(len(r.corpo)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in r.extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(r.corpo)

        def do_GET(self):
            usuario = self._usuario()
            if usuario is None:
                return self._negar()
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            self._enviar(responder(app, "GET", u.path, q, {}, [], usuario))

        def do_POST(self):
            usuario = self._usuario()
            if usuario is None:
                return self._negar()
            u = urlparse(self.path)
            tamanho = int(self.headers.get("Content-Length", 0))
            if tamanho > 200 * 1024 * 1024:
                return self._enviar(Resposta("arquivo grande demais", "text/plain; charset=utf-8", 413))
            corpo = self.rfile.read(tamanho)
            tipo = self.headers.get("Content-Type", "")
            arquivos, form = [], {}
            if tipo.startswith("multipart/"):
                arquivos = list(_arquivos_multipart(tipo, corpo))
            else:
                form = {k: v[0] for k, v in parse_qs(corpo.decode("utf-8"), keep_blank_values=True).items()}
            self._enviar(responder(app, "POST", u.path, {}, form, arquivos, usuario,
                                   self.headers.get("Referer") or ""))

    return Handler


def _arquivos_multipart(content_type: str, corpo: bytes):
    msg = BytesParser(policy=politica_email).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + corpo)
    for parte in msg.iter_parts():
        nome = parte.get_filename()
        if nome:
            yield nome, parte.get_payload(decode=True) or b""


def servir(config: str, porta: int = 8000, banco: str = "paymatch.db", host: str = "127.0.0.1"):
    app = App(config, banco)
    srv = ThreadingHTTPServer((host, porta), criar_handler(app))
    print(f"PayMatch em http://{host}:{porta}  (banco: {Path(banco).resolve()})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
