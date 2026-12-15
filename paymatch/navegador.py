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
from .servico import LEITORES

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


def registros_para_json(registros: list) -> str:
    out = []
    for r in registros:
        d = {k: _para_json(v) for k, v in asdict(r).items() if k != "usado"}
        out.append([_SIGLA[type(r)], d])
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def registros_de_json(texto: str) -> list:
    out = []
    for sigla, d in json.loads(texto):
        cls = _CLASSES[sigla]
        kw = {}
        for f in fields(cls):
            if f.name not in d:
                continue
            v = d[f.name]
            tipo = str(f.type)
            if v is not None and "Decimal" in tipo:
                v = Decimal(v)
            elif v is not None and "date" in tipo:
                v = date.fromisoformat(v)
            kw[f.name] = v
        out.append(cls(**kw))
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
            registros = LEITORES[tipo](p)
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
