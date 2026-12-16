"""Ponte para a versão que roda no navegador (Pyodide).

Na página, os arquivos originais e os registros já lidos de cada arquivo ficam
guardados fora do Python (anexos da página), e o que as pessoas fazem na tela
(taxas, status das exceções, auditoria) fica num banco de documentos. Ao abrir
a página, tudo é recarregado num SQLite em memória. Este módulo faz a
conversão nos dois sentidos, sempre em JSON.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import asdict, fields
from datetime import date
from decimal import Decimal
from pathlib import Path

from .cli import detectar
from .db import Banco
from .models import CreditoBancario, PagamentoAdquirente, Venda
from .servico import LEITORES, completar_estabelecimento

# Muda quando um leitor de arquivo muda: registros salvos com outra versão são relidos do original.
VERSAO_LEITORES = "2026-12-15"

_CLASSES = {"V": Venda, "C": CreditoBancario, "P": PagamentoAdquirente}
_SIGLA = {Venda: "V", CreditoBancario: "C", PagamentoAdquirente: "P"}


def _para_json(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    return v


def _campos(cls):
    return [f.name for f in fields(cls) if f.name != "usado"]


def registros_para_json(registros: list) -> str:
    """Formato compacto: nomes dos campos uma vez por tipo e cada registro como lista."""
    linhas = []
    for r in registros:
        cls = type(r)
        linhas.append([_SIGLA[cls]] + [_para_json(getattr(r, c)) for c in _campos(cls)])
    campos = {s: _campos(c) for s, c in _CLASSES.items()}
    return json.dumps({"v": 1, "campos": campos, "linhas": linhas}, ensure_ascii=False, separators=(",", ":"))


def _conversores(cls, nomes):
    tipos = {f.name: str(f.type) for f in fields(cls)}
    out = []
    for n in nomes:
        t = tipos.get(n, "")
        if "Decimal" in t:
            out.append((n, lambda v: Decimal(v) if v is not None else v))
        elif "date" in t:
            out.append((n, lambda v: date.fromisoformat(v) if v else None))
        elif n in tipos:
            out.append((n, None))
        else:
            out.append((None, None))  # campo que deixou de existir
    return out


def registros_de_json(texto: str) -> list:
    dados = json.loads(texto)
    conv = {s: _conversores(_CLASSES[s], nomes) for s, nomes in dados["campos"].items()}
    out = []
    for linha in dados["linhas"]:
        s = linha[0]
        kw = {}
        for (nome, f), v in zip(conv[s], linha[1:]):
            if nome:
                kw[nome] = f(v) if f else v
        out.append(_CLASSES[s](**kw))
    return out


def ler_arquivo(nome: str, conteudo: bytes) -> dict:
    """Identifica e lê um arquivo, sem gravar nada."""
    nome = Path(nome).name
    sha = hashlib.sha256(conteudo).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / nome
        p.write_bytes(conteudo)
        tipo = detectar(p)
        if tipo is None:
            return {"arquivo": nome, "sha": sha, "status": "erro", "mensagem": "formato não reconhecido"}
        try:
            registros = completar_estabelecimento(LEITORES[tipo](p))
        except Exception as exc:
            return {"arquivo": nome, "sha": sha, "status": "erro", "mensagem": str(exc)}
    return {"arquivo": nome, "sha": sha, "status": "ok", "tipo": tipo, "registros": registros}


def gravar(banco: Banco, nome: str, tipo: str, sha: str, registros_json: str, quando: str | None,
           usuario: str, auditar: bool) -> tuple[int, int]:
    return banco.registrar_arquivo(nome, tipo, b"", registros_de_json(registros_json), usuario, sha=sha,
                                   quando=quando, auditar=auditar)


# ---------------- estado editado pelas pessoas ----------------
_COLS_TAXA = ("id", "adquirente", "produto", "bandeira", "cnpj", "parcelas_min", "parcelas_max", "taxa", "tarifa",
              "prazo", "prazo_tipo", "vigente_de", "vigente_ate", "criada_em", "usuario")
_COLS_EXC = ("id", "chave", "tipo", "adquirente", "cnpj", "data", "descricao", "impacto", "referencia", "status",
             "nota", "recuperado", "criada_em", "atualizada_em", "vista_em")
_COLS_AUD = ("id", "quando", "usuario", "acao", "alvo", "antes", "depois")


def _linhas(banco: Banco, tabela: str, cols, onde: str = "", args=()):
    sql = f"SELECT {','.join(cols)} FROM {tabela} {onde}"
    return [dict(r) for r in banco.con.execute(sql, args)]


def _inserir(banco: Banco, tabela: str, cols, linhas: list[dict]):
    sql = f"INSERT OR REPLACE INTO {tabela}({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
    banco.con.executemany(sql, [tuple(l.get(c) for c in cols) for l in linhas])


def restaurar(banco: Banco, estado_json: str):
    """Antes da primeira conciliação: taxas, exceções tratadas e trilha de auditoria."""
    est = json.loads(estado_json or "{}")
    with banco.con:
        if est.get("taxas") is not None:
            banco.con.execute("DELETE FROM taxas")
            _inserir(banco, "taxas", _COLS_TAXA, est["taxas"])
        _inserir(banco, "excecoes", _COLS_EXC, est.get("excecoes", []))
        _inserir(banco, "auditoria", _COLS_AUD, est.get("auditoria", []))


def marco(banco: Banco) -> int:
    return banco.con.execute("SELECT COALESCE(MAX(id),0) FROM auditoria").fetchone()[0]


def mudancas(banco: Banco, desde: int) -> str:
    """O que precisa ser salvo depois de uma ação: novas linhas da auditoria, exceções que elas
    tocaram e, se as taxas mudaram, a tabela inteira de taxas."""
    aud = _linhas(banco, "auditoria", _COLS_AUD, "WHERE id>? ORDER BY id", (desde,))
    alvos = {int(a["alvo"]) for a in aud
             if a["acao"] in ("status", "desfazer", "resolver_auto", "reabrir") and str(a["alvo"]).isdigit()}
    exc = [l for l in _linhas(banco, "excecoes", _COLS_EXC) if l["id"] in alvos]
    taxas = _linhas(banco, "taxas", _COLS_TAXA, "ORDER BY id") if any(a["acao"] == "taxas" for a in aud) \
        else None
    if taxas is None and desde == 0 and banco.tem_taxas():
        taxas = _linhas(banco, "taxas", _COLS_TAXA, "ORDER BY id")
    return json.dumps({"auditoria": aud, "excecoes": exc, "taxas": taxas}, ensure_ascii=False)


# ---------------- sessão usada pela página ----------------
class Sessao:
    """Estado do Python enquanto a página está aberta."""

    def __init__(self, pasta: str = "/data"):
        Path(pasta).mkdir(parents=True, exist_ok=True)
        self.config = str(Path(pasta) / "config.toml")
        self.caminho_banco = str(Path(pasta) / "paymatch.db")
        for p in (self.caminho_banco,):
            if Path(p).exists():
                Path(p).unlink()
        self.banco: Banco | None = None
        self.app = None
        self.desde = 0

    def iniciar(self, config_toml: str, estado_json: str, fuso_min: int = 180):
        """fuso_min: getTimezoneOffset() do navegador (Brasília = 180). O Pyodide roda em UTC."""
        from datetime import datetime, timedelta, timezone
        from . import db as _db
        fuso = timezone(timedelta(minutes=-int(fuso_min)))
        _db._agora = lambda: datetime.now(fuso).replace(tzinfo=None).isoformat(timespec="seconds")
        Path(self.config).write_text(config_toml or "", encoding="utf-8")
        self.banco = Banco(self.caminho_banco)
        restaurar(self.banco, estado_json)
        self.desde = marco(self.banco)

    def gravar_salvo(self, nome, tipo, sha, registros_json, quando, usuario) -> int:
        lidos, _ = gravar(self.banco, nome, tipo, sha, registros_json, quando, usuario, auditar=False)
        return lidos

    def abrir(self):
        from .web import App
        self.banco.con.close()
        self.app = App(self.config, self.caminho_banco)
        self.banco = self.app.banco

    def ler(self, nome: str, conteudo) -> str:
        if hasattr(conteudo, "to_py"):
            conteudo = conteudo.to_py()
        conteudo = bytes(conteudo)
        sha = hashlib.sha256(conteudo).hexdigest()
        existente = self.banco.con.execute("SELECT importado_em FROM arquivos WHERE sha256=?", (sha,)).fetchone()
        if existente:
            return json.dumps({"arquivo": Path(nome).name, "sha": sha, "status": "repetido",
                               "mensagem": f"já importado em {existente[0][:16].replace('T', ' ')}"})
        r = ler_arquivo(nome, conteudo)
        if r["status"] == "ok":
            r["linhas"] = len(r["registros"])
            r["registros_json"] = registros_para_json(r.pop("registros"))
            r["versao"] = VERSAO_LEITORES
        return json.dumps(r, ensure_ascii=False)

    def gravar_novo(self, nome, tipo, sha, registros_json, usuario) -> str:
        lidos, novos = gravar(self.banco, nome, tipo, sha, registros_json, None, usuario, auditar=True)
        return f"{lidos} registros lidos, {novos} novos"

    def painel_importacao(self, resultados_json: str) -> str:
        import html as _h
        self.app.atualizar()
        resultados = json.loads(resultados_json)
        sync = self.app.ultima_sync
        itens = "".join(f"<li><b>{_h.escape(r['arquivo'])}</b>: {_h.escape(r['mensagem'])}</li>"
                        for r in resultados)
        erro = any(r["status"] == "erro" for r in resultados)
        msg = (f"<div class='msg{' erro' if erro else ''}'><ul>{itens}</ul>Reconciliação: "
               f"{sync.get('novas', 0)} exceções novas, {sync.get('resolvidas_auto', 0)} resolvidas "
               f"automaticamente.</div>")
        return self.app.painel(msg)

    def requisicao(self, metodo, caminho, q_json, form_json, usuario, referer="") -> str:
        from .web import responder
        try:
            r = responder(self.app, metodo, caminho, json.loads(q_json or "{}"), json.loads(form_json or "{}"),
                          [], usuario, referer)
        except Exception as exc:  # mostra o erro na tela em vez de travar a página
            import html as _h
            import traceback
            traceback.print_exc()
            return json.dumps({"status": 500, "tipo": "text/html", "corpo": self.app.pagina(
                "Erro", f"<div class='msg erro'>Algo deu errado: {_h.escape(str(exc))}</div>", "")})
        corpo = r.corpo.decode("utf-8")
        return json.dumps({"status": r.status, "tipo": r.tipo, "corpo": corpo, "redirecionar": r.redirecionar,
                           "baixar": r.baixar})

    def marco(self) -> int:
        return marco(self.banco)

    def mudancas(self) -> str:
        m = mudancas(self.banco, self.desde)
        self.desde = marco(self.banco)
        return m

    def config_atual(self) -> str:
        return Path(self.config).read_text(encoding="utf-8")
