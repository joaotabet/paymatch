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
from .relatorio import CLASSE, CSS, ORDEM_GRAVIDADE, _fmt_cnpj, gerar_html
from .servico import importar, reconciliar
from .util import brl, dinheiro

e = html.escape

CSS_APP = CSS + """
nav{background:#0f2a49;padding:0 32px;display:flex;gap:4px}nav a{color:#cfd9e6;text-decoration:none;
padding:10px 14px;font-size:14px}nav a.on,nav a:hover{color:#fff;background:#ffffff1a}
form.inline{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
input,select,button{font:inherit;font-size:13px;padding:5px 8px;border:1px solid #c9ced8;border-radius:6px}
button{background:#14365d;color:#fff;border-color:#14365d;cursor:pointer}button.sec{background:#fff;color:#14365d}
.box{background:#fff;border-radius:8px;padding:16px;box-shadow:0 1px 2px #0001;margin-bottom:16px}
.msg{padding:10px 14px;border-radius:6px;margin-bottom:12px;background:#e7eefb}
.msg.erro{background:#fde4e1}.filtros{margin-bottom:12px}
"""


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
            self.cfg = carregar_config(self.caminho_config)
            self.res, self.ultima_sync = reconciliar(self.banco, self.cfg)

    # ---------------- páginas ----------------
    def pagina(self, titulo: str, corpo: str, ativo: str) -> str:
        links = [("/", "Painel"), ("/excecoes", "Exceções"), ("/recebimentos", "Recebimentos"),
                 ("/arquivos", "Arquivos"), ("/taxas", "Taxas"), ("/auditoria", "Auditoria"),
                 ("/relatorio", "Relatório")]
        nav = "".join(f"<a href='{u}' class='{'on' if u == ativo else ''}'>{t}</a>" for u, t in links)
        return (f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
                f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>{e(titulo)} · PayMatch</title><style>{CSS_APP}</style></head><body>"
                f"<header><h1>PayMatch</h1><p>Conciliação de cartões × extrato bancário</p></header>"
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
        out = [msg, "<div class='cards'>"]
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

    def taxas(self) -> str:
        out = [f"<p class='muted'>Taxas lidas de <code>{e(self.caminho_config)}</code>. Edite o arquivo e "
               "recarregue a página.</p><h2>Empresas</h2><table><tr><th>Empresa</th><th>CNPJ</th><th>Stone</th>"
               "<th>Cielo</th><th>Contas</th></tr>"]
        for emp in self.cfg.empresas:
            out.append(f"<tr><td>{e(emp.nome)}</td><td>{_fmt_cnpj(emp.cnpj)}</td>"
                       f"<td>{e(', '.join(sorted(emp.estabelecimentos.get('stone', []))))}</td>"
                       f"<td>{e(', '.join(sorted(emp.estabelecimentos.get('cielo', []))))}</td>"
                       f"<td>{e(', '.join(sorted(emp.contas)))}</td></tr>")
        out.append("</table><h2>Taxas contratadas</h2><table><tr><th>Adquirente</th><th>Produto</th><th>Bandeira</th>"
                   "<th>Empresa</th><th>Parcelas</th><th>Taxa</th><th>Tarifa</th><th>Prazo</th><th>Vigência</th></tr>")
        for t in self.cfg.taxas:
            vig = f"{_d(t.vigente_de) or '…'} a {_d(t.vigente_ate) or '…'}"
            out.append(f"<tr><td>{e(t.adquirente)}</td><td>{e(t.produto)}</td><td>{e(t.bandeira)}</td>"
                       f"<td>{e(self.res.nomes.get(t.cnpj, 'todas'))}</td><td>{t.parcelas_min}–{t.parcelas_max}</td>"
                       f"<td class='n'>{t.taxa}%</td><td class='n'>{brl(t.tarifa)}</td>"
                       f"<td>D+{t.prazo} {e(t.prazo_tipo)}</td><td>{vig}</td></tr>")
        out.append("</table>")
        return self.pagina("Taxas", "".join(out), "/taxas")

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

        def _enviar(self, corpo, tipo="text/html; charset=utf-8", status=200, extra=None):
            dados = corpo.encode("utf-8") if isinstance(corpo, str) else corpo
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(dados)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(dados)

        def _redirecionar(self, para: str):
            self.send_response(303)
            self.send_header("Location", para)
            self.end_headers()

        def do_GET(self):
            if self._usuario() is None:
                return self._negar()
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            rotas = {
                "/": lambda: app.painel(),
                "/excecoes": lambda: app.excecoes(q),
                "/recebimentos": app.recebimentos,
                "/arquivos": app.arquivos,
                "/taxas": app.taxas,
                "/auditoria": app.auditoria,
                "/relatorio": lambda: gerar_html(app.res),
            }
            if u.path in rotas:
                return self._enviar(rotas[u.path]())
            if u.path == "/exportar/excecoes.csv":
                return self._enviar(app.csv_excecoes(q), "text/csv; charset=utf-8",
                                    extra={"Content-Disposition": "attachment; filename=excecoes.csv"})
            self._enviar("não encontrado", "text/plain; charset=utf-8", 404)

        def do_POST(self):
            usuario = self._usuario()
            if usuario is None:
                return self._negar()
            u = urlparse(self.path)
            tamanho = int(self.headers.get("Content-Length", 0))
            if tamanho > 200 * 1024 * 1024:
                return self._enviar("arquivo grande demais", "text/plain; charset=utf-8", 413)
            corpo = self.rfile.read(tamanho)
            if u.path == "/importar":
                resultados = []
                for nome, conteudo in _arquivos_multipart(self.headers.get("Content-Type", ""), corpo):
                    resultados.append(importar(app.banco, nome, conteudo, usuario))
                app.atualizar()
                sync = app.ultima_sync
                itens = "".join(f"<li><b>{e(r['arquivo'])}</b>: {e(r['mensagem'])}</li>" for r in resultados)
                erro = any(r["status"] == "erro" for r in resultados)
                msg = (f"<div class='msg{' erro' if erro else ''}'><ul>{itens}</ul>Reconciliação: "
                       f"{sync.get('novas', 0)} exceções novas, {sync.get('resolvidas_auto', 0)} resolvidas "
                       f"automaticamente.</div>")
                return self._enviar(app.painel(msg))
            form = {k: v[0] for k, v in parse_qs(corpo.decode("utf-8"), keep_blank_values=True).items()}
            if u.path.startswith("/excecoes/"):
                rec = None
                if form.get("recuperado", "").strip():
                    try:
                        rec = dinheiro(form["recuperado"])
                    except (ValueError, InvalidOperation):
                        rec = None
                app.banco.mudar_status(int(u.path.rsplit("/", 1)[1]), form.get("status", "aberta"),
                                       form.get("nota", "").strip(), usuario, rec)
                return self._redirecionar(self.headers.get("Referer") or "/excecoes")
            if u.path.startswith("/desfazer/"):
                app.banco.desfazer(int(u.path.rsplit("/", 1)[1]), usuario)
                return self._redirecionar("/auditoria")
            self._enviar("não encontrado", "text/plain; charset=utf-8", 404)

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
