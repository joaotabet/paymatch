"""Armazenamento em SQLite.

- Cada arquivo importado é guardado na íntegra com seu SHA-256: reimportar o
  mesmo arquivo não faz nada, e exportações com períodos sobrepostos não
  duplicam vendas (cada linha tem uma chave própria).
- Valores ficam em centavos inteiros.
- As ocorrências viram uma fila de exceções com status, nota e histórico.
  Nada é dado como resolvido sem uma pessoa confirmar, exceto quando a própria
  reconciliação deixa de encontrar o problema (ex.: o depósito chegou depois).
- Toda ação fica na trilha de auditoria e pode ser desfeita (reabrir).
"""
from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .models import CreditoBancario, PagamentoAdquirente, Venda

ESQUEMA = """
CREATE TABLE IF NOT EXISTS arquivos (
    id INTEGER PRIMARY KEY, nome TEXT NOT NULL, tipo TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
    importado_em TEXT NOT NULL, usuario TEXT, linhas INTEGER, novos INTEGER, conteudo BLOB
);
-- valores de vendas em milionésimos de real; créditos e exceções em centavos
CREATE TABLE IF NOT EXISTS vendas (
    id INTEGER PRIMARY KEY, arquivo_id INTEGER REFERENCES arquivos(id), chave TEXT NOT NULL UNIQUE,
    adquirente TEXT, estabelecimento TEXT, data_venda TEXT, bandeira TEXT, produto TEXT,
    parcelas INTEGER, parcela INTEGER, bruto INTEGER, taxa INTEGER, liquido INTEGER,
    data_prevista TEXT, nsu TEXT, autorizacao TEXT, id_transacao TEXT, cartao TEXT, origem TEXT
);
CREATE INDEX IF NOT EXISTS ix_vendas_data ON vendas(data_venda);
CREATE TABLE IF NOT EXISTS creditos (
    id INTEGER PRIMARY KEY, arquivo_id INTEGER REFERENCES arquivos(id), chave TEXT NOT NULL UNIQUE,
    banco TEXT, conta TEXT, data TEXT, valor INTEGER, descricao TEXT, fitid TEXT, adquirente TEXT,
    origem TEXT, bandeira TEXT DEFAULT '', produto TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS pagamentos (
    id INTEGER PRIMARY KEY, arquivo_id INTEGER REFERENCES arquivos(id), chave TEXT NOT NULL UNIQUE,
    adquirente TEXT, estabelecimento TEXT, cnpj TEXT, data_vencimento TEXT, data_pagamento TEXT,
    valor INTEGER, bandeira TEXT, produto TEXT, banco TEXT, agencia TEXT, conta TEXT,
    id_pagamento TEXT, status TEXT, origem TEXT
);
CREATE TABLE IF NOT EXISTS excecoes (
    id INTEGER PRIMARY KEY, chave TEXT NOT NULL UNIQUE, tipo TEXT, adquirente TEXT, cnpj TEXT,
    data TEXT, descricao TEXT, impacto INTEGER, referencia TEXT,
    status TEXT NOT NULL DEFAULT 'aberta', nota TEXT DEFAULT '', recuperado INTEGER DEFAULT 0,
    criada_em TEXT, atualizada_em TEXT, vista_em TEXT
);
CREATE TABLE IF NOT EXISTS taxas (
    id INTEGER PRIMARY KEY, adquirente TEXT NOT NULL, produto TEXT NOT NULL, bandeira TEXT NOT NULL,
    cnpj TEXT NOT NULL DEFAULT '*', parcelas_min INTEGER NOT NULL, parcelas_max INTEGER NOT NULL,
    taxa TEXT NOT NULL, tarifa TEXT NOT NULL DEFAULT '0', prazo INTEGER NOT NULL, prazo_tipo TEXT NOT NULL,
    vigente_de TEXT, vigente_ate TEXT, criada_em TEXT, usuario TEXT
);
CREATE TABLE IF NOT EXISTS auditoria (
    id INTEGER PRIMARY KEY, quando TEXT, usuario TEXT, acao TEXT, alvo TEXT, antes TEXT, depois TEXT
);
"""

STATUS_EXCECAO = {
    "aberta": "Aberta",
    "contestacao": "Em contestação",
    "resolvida": "Resolvida",
    "recuperada": "Valor recuperado",
    "ignorada": "Sem ação (justificada)",
    "auto": "Resolvida pela reconciliação",
}


def _cent(v: Decimal) -> int:
    return int((v * 100).to_integral_value())


def _dec(c: int) -> Decimal:
    return Decimal(c) / 100


def _micro(v: Decimal) -> int:
    """Vendas guardam 6 casas (a Stone informa líquido com 6 casas por venda)."""
    return int((v * 1_000_000).to_integral_value())


def _demicro(c: int) -> Decimal:
    return (Decimal(c) / 1_000_000).normalize() if c else Decimal(0)


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Banco:
    def __init__(self, caminho: str | Path):
        self.con = sqlite3.connect(str(caminho), check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        for coluna, tipo in (("bandeira", "TEXT DEFAULT ''"), ("produto", "TEXT DEFAULT ''"),
                             ("tarifa", "INTEGER DEFAULT 0")):  # bancos criados em versões anteriores
            try:
                self.con.execute(f"ALTER TABLE creditos ADD COLUMN {coluna} {tipo}")
            except sqlite3.OperationalError:
                pass
        try:
            self.con.execute("ALTER TABLE vendas ADD COLUMN fonte TEXT DEFAULT 'venda'")
        except sqlite3.OperationalError:
            pass

    # ---------------- importação ----------------
    def ja_importado(self, conteudo: bytes) -> sqlite3.Row | None:
        h = hashlib.sha256(conteudo).hexdigest()
        return self.con.execute("SELECT * FROM arquivos WHERE sha256=?", (h,)).fetchone()

    def registrar_arquivo(self, nome: str, tipo: str, conteudo: bytes, registros: list,
                          usuario: str = "", sha: str | None = None, quando: str | None = None,
                          auditar: bool = True) -> tuple[int, int]:
        """Grava arquivo + registros. Devolve (lidos, novos). Idempotente.
        Na versão do navegador o arquivo original fica guardado fora (conteudo vazio + sha)."""
        sha = sha or hashlib.sha256(conteudo).hexdigest()
        if self.con.execute("SELECT 1 FROM arquivos WHERE sha256=?", (sha,)).fetchone():
            return len(registros), 0
        with self.con:
            cur = self.con.execute(
                "INSERT INTO arquivos(nome,tipo,sha256,importado_em,usuario,linhas,conteudo) "
                "VALUES(?,?,?,?,?,?,?)",
                (nome, tipo, sha, quando or _agora(), usuario, len(registros), conteudo))
            arq = cur.lastrowid
            novos = 0
            vistos: Counter = Counter()
            for r in registros:
                if isinstance(r, Venda):
                    base = "|".join(str(x) for x in (
                        r.adquirente, r.estabelecimento, r.data_venda, r.id_transacao, r.nsu,
                        r.autorizacao, r.parcela, r.bruto, r.liquido)) + ("" if r.fonte == "venda" else f"|{r.fonte}")
                    vistos[base] += 1
                    chave = hashlib.sha1(f"{base}#{vistos[base]}".encode()).hexdigest()
                    cur = self.con.execute(
                        "INSERT OR IGNORE INTO vendas(arquivo_id,chave,adquirente,estabelecimento,"
                        "data_venda,bandeira,produto,parcelas,parcela,bruto,taxa,liquido,data_prevista,"
                        "nsu,autorizacao,id_transacao,cartao,origem,fonte) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (arq, chave, r.adquirente, r.estabelecimento, r.data_venda.isoformat(),
                         r.bandeira, r.produto, r.parcelas, r.parcela, _micro(r.bruto),
                         _micro(r.taxa_cobrada), _micro(r.liquido),
                         r.data_prevista.isoformat() if r.data_prevista else None, r.nsu,
                         r.autorizacao, r.id_transacao, r.cartao, r.origem, r.fonte))
                elif isinstance(r, PagamentoAdquirente):
                    base = f"{r.adquirente}|{r.id_pagamento}|{r.bandeira}|{r.produto}|{r.valor}"
                    vistos[base] += 1
                    chave = hashlib.sha1(f"{base}#{vistos[base]}".encode()).hexdigest()
                    # um repasse pode mudar de status (programado → pago): fica a versão mais nova
                    self.con.execute("DELETE FROM pagamentos WHERE chave=?", (chave,))
                    cur = self.con.execute(
                        "INSERT INTO pagamentos(arquivo_id,chave,adquirente,estabelecimento,cnpj,"
                        "data_vencimento,data_pagamento,valor,bandeira,produto,banco,agencia,conta,"
                        "id_pagamento,status,origem) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (arq, chave, r.adquirente, r.estabelecimento, r.cnpj, r.data_vencimento.isoformat(),
                         r.data_pagamento.isoformat() if r.data_pagamento else None, _cent(r.valor),
                         r.bandeira, r.produto, r.banco, r.agencia, r.conta, r.id_pagamento, r.status,
                         r.origem))
                else:
                    base = "|".join(str(x) for x in (r.banco, r.conta, r.fitid, r.data, r.valor))
                    vistos[base] += 1
                    chave = hashlib.sha1(f"{base}#{vistos[base]}".encode()).hexdigest()
                    cur = self.con.execute(
                        "INSERT OR IGNORE INTO creditos(arquivo_id,chave,banco,conta,data,valor,"
                        "descricao,fitid,adquirente,origem,bandeira,produto,tarifa) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (arq, chave, r.banco, r.conta, r.data.isoformat(), _cent(r.valor),
                         r.descricao, r.fitid, r.adquirente, r.origem, r.bandeira, r.produto,
                         _cent(r.tarifa)))
                novos += cur.rowcount
            self.con.execute("UPDATE arquivos SET novos=? WHERE id=?", (novos, arq))
            if auditar:
                self.auditar(usuario, "importar", nome, "", f"{tipo}: {len(registros)} lidos, {novos} novos")
        return len(registros), novos

    def arquivos(self):
        return self.con.execute(
            "SELECT id,nome,tipo,sha256,importado_em,usuario,linhas,novos FROM arquivos ORDER BY id DESC"
        ).fetchall()

    def carregar(self) -> tuple[list[Venda], list[CreditoBancario], list[PagamentoAdquirente]]:
        vendas = [Venda(
            adquirente=r["adquirente"], estabelecimento=r["estabelecimento"],
            data_venda=date.fromisoformat(r["data_venda"]), bandeira=r["bandeira"],
            produto=r["produto"], parcelas=r["parcelas"], parcela=r["parcela"],
            bruto=_demicro(r["bruto"]), taxa_cobrada=_demicro(r["taxa"]), liquido=_demicro(r["liquido"]),
            data_prevista=date.fromisoformat(r["data_prevista"]) if r["data_prevista"] else None,
            nsu=r["nsu"], autorizacao=r["autorizacao"], id_transacao=r["id_transacao"],
            cartao=r["cartao"], origem=r["origem"], fonte=r["fonte"] or "venda")
            for r in self.con.execute("SELECT * FROM vendas ORDER BY data_venda, id")]
        creditos = [CreditoBancario(
            banco=r["banco"], conta=r["conta"], data=date.fromisoformat(r["data"]),
            valor=_dec(r["valor"]), descricao=r["descricao"], fitid=r["fitid"],
            adquirente=r["adquirente"], origem=r["origem"], bandeira=r["bandeira"] or "",
            produto=r["produto"] or "", tarifa=_dec(r["tarifa"] or 0))
            for r in self.con.execute("SELECT * FROM creditos ORDER BY data, id")]
        pagamentos = [PagamentoAdquirente(
            adquirente=r["adquirente"], estabelecimento=r["estabelecimento"], cnpj=r["cnpj"],
            data_vencimento=date.fromisoformat(r["data_vencimento"]),
            data_pagamento=date.fromisoformat(r["data_pagamento"]) if r["data_pagamento"] else None,
            valor=_dec(r["valor"]), bandeira=r["bandeira"], produto=r["produto"], banco=r["banco"],
            agencia=r["agencia"], conta=r["conta"], id_pagamento=r["id_pagamento"], status=r["status"],
            origem=r["origem"])
            for r in self.con.execute("SELECT * FROM pagamentos ORDER BY data_vencimento, id")]
        return vendas, creditos, pagamentos

    # ---------------- exceções ----------------
    def sincronizar_excecoes(self, ocorrencias) -> dict:
        """Atualiza a fila com o resultado da reconciliação, preservando o trabalho manual."""
        agora = _agora()
        atuais = {o.chave: o for o in ocorrencias}
        existentes = {r["chave"]: r for r in self.con.execute("SELECT * FROM excecoes")}
        novas = reabertas = auto = 0
        with self.con:
            for chave, o in atuais.items():
                vals = (o.tipo, o.adquirente, o.cnpj, o.data.isoformat() if o.data else None,
                        o.descricao, _cent(o.diferenca), o.referencia)
                if chave not in existentes:
                    self.con.execute(
                        "INSERT INTO excecoes(chave,tipo,adquirente,cnpj,data,descricao,impacto,"
                        "referencia,status,criada_em,atualizada_em,vista_em) "
                        "VALUES(?,?,?,?,?,?,?,?,'aberta',?,?,?)", (chave, *vals, agora, agora, agora))
                    novas += 1
                else:
                    ex = existentes[chave]
                    status = ex["status"]
                    if status == "auto":  # voltou a aparecer
                        status = "aberta"
                        reabertas += 1
                        self.auditar("sistema", "reabrir", str(ex["id"]), "auto", "aberta")
                    self.con.execute(
                        "UPDATE excecoes SET tipo=?,adquirente=?,cnpj=?,data=?,descricao=?,impacto=?,"
                        "referencia=?,status=?,vista_em=? WHERE id=?", (*vals, status, agora, ex["id"]))
            for chave, ex in existentes.items():
                if chave not in atuais and ex["status"] == "aberta":
                    self.con.execute("UPDATE excecoes SET status='auto',atualizada_em=?,nota=? WHERE id=?",
                                     (agora, "Não aparece mais na reconciliação de " + agora[:10], ex["id"]))
                    self.auditar("sistema", "resolver_auto", str(ex["id"]), "aberta", "auto")
                    auto += 1
        return {"novas": novas, "reabertas": reabertas, "resolvidas_auto": auto}

    def excecoes(self, tipo: str = "", status: str = "", cnpj: str = "", limite: int = 1000):
        sql, args = "SELECT * FROM excecoes WHERE 1=1", []
        if tipo:
            sql += " AND tipo=?"; args.append(tipo)
        if status == "pendentes":
            sql += " AND status IN ('aberta','contestacao')"
        elif status:
            sql += " AND status=?"; args.append(status)
        if cnpj:
            sql += " AND cnpj=?"; args.append(cnpj)
        sql += " ORDER BY CASE status WHEN 'aberta' THEN 0 WHEN 'contestacao' THEN 1 ELSE 2 END, " \
               "impacto DESC, data LIMIT ?"
        args.append(limite)
        return self.con.execute(sql, args).fetchall()

    def excecao(self, id_: int):
        return self.con.execute("SELECT * FROM excecoes WHERE id=?", (id_,)).fetchone()

    def mudar_status(self, id_: int, status: str, nota: str = "", usuario: str = "",
                     recuperado: Decimal | None = None):
        if status not in STATUS_EXCECAO or status == "auto":
            raise ValueError(f"status inválido: {status}")
        ex = self.excecao(id_)
        if ex is None:
            raise KeyError(id_)
        rec = _cent(recuperado) if recuperado is not None else (
            ex["impacto"] if status == "recuperada" else 0)
        with self.con:
            self.con.execute("UPDATE excecoes SET status=?,nota=?,recuperado=?,atualizada_em=? WHERE id=?",
                             (status, nota, rec, _agora(), id_))
            self.auditar(usuario, "status", str(id_), ex["status"], f"{status} {nota}".strip())

    def desfazer(self, auditoria_id: int, usuario: str = ""):
        """Volta uma exceção ao status anterior registrado na trilha de auditoria."""
        a = self.con.execute("SELECT * FROM auditoria WHERE id=?", (auditoria_id,)).fetchone()
        if a is None or a["acao"] not in ("status", "resolver_auto"):
            raise ValueError("essa ação não pode ser desfeita")
        anterior = a["antes"]
        with self.con:
            self.con.execute("UPDATE excecoes SET status=?,recuperado=0,atualizada_em=? WHERE id=?",
                             (anterior, _agora(), int(a["alvo"])))
            self.auditar(usuario, "desfazer", a["alvo"], a["depois"], anterior)

    def painel(self) -> dict:
        q = self.con.execute
        pend = q("SELECT COUNT(*), COALESCE(SUM(CASE WHEN impacto>0 THEN impacto END),0), MIN(data), "
                 "MIN(criada_em) FROM excecoes WHERE status IN ('aberta','contestacao')").fetchone()
        rec = q("SELECT COALESCE(SUM(recuperado),0) FROM excecoes WHERE status='recuperada'").fetchone()[0]
        por_tipo = q("SELECT tipo, COUNT(*) n, COALESCE(SUM(impacto),0) v FROM excecoes "
                     "WHERE status IN ('aberta','contestacao') GROUP BY tipo").fetchall()
        return {"pendentes": pend[0], "valor_pendente": _dec(pend[1]), "mais_antiga": pend[2],
                "criada_mais_antiga": pend[3], "recuperado": _dec(rec),
                "por_tipo": {r["tipo"]: (r["n"], _dec(r["v"])) for r in por_tipo}}

    # ---------------- taxas contratadas ----------------
    def taxas(self, adquirente: str = "", vigentes_em: date | None = None):
        from .config import Taxa
        sql, args = "SELECT * FROM taxas WHERE 1=1", []
        if adquirente:
            sql += " AND adquirente=?"; args.append(adquirente)
        out = []
        for r in self.con.execute(sql + " ORDER BY adquirente, produto, bandeira, parcelas_min, vigente_de", args):
            t = Taxa(adquirente=r["adquirente"], produto=r["produto"], bandeira=r["bandeira"], cnpj=r["cnpj"],
                     parcelas_min=r["parcelas_min"], parcelas_max=r["parcelas_max"], taxa=Decimal(r["taxa"]),
                     tarifa=Decimal(r["tarifa"]), prazo=r["prazo"], prazo_tipo=r["prazo_tipo"],
                     vigente_de=date.fromisoformat(r["vigente_de"]) if r["vigente_de"] else None,
                     vigente_ate=date.fromisoformat(r["vigente_ate"]) if r["vigente_ate"] else None)
            t.id = r["id"]
            if vigentes_em and not ((t.vigente_de is None or t.vigente_de <= vigentes_em)
                                    and (t.vigente_ate is None or vigentes_em <= t.vigente_ate)):
                continue
            out.append(t)
        return out

    def tem_taxas(self) -> bool:
        return self.con.execute("SELECT 1 FROM taxas LIMIT 1").fetchone() is not None

    def gravar_taxas(self, adquirente: str, novas: list, vigente_de: date | None, usuario: str = "",
                     cnpj: str = "*"):
        """Grava a tabela de taxas de uma adquirente. Com data de vigência, as regras antigas são
        encerradas no dia anterior (o histórico continua valendo para vendas antigas); sem data,
        a tabela é substituída."""
        from datetime import timedelta
        agora = _agora()
        with self.con:
            antes = self.con.execute("SELECT COUNT(*) FROM taxas WHERE adquirente=? AND cnpj=? AND vigente_ate IS NULL",
                                     (adquirente, cnpj)).fetchone()[0]
            if vigente_de:
                self.con.execute("DELETE FROM taxas WHERE adquirente=? AND cnpj=? AND vigente_de>=?",
                                 (adquirente, cnpj, vigente_de.isoformat()))
                self.con.execute("UPDATE taxas SET vigente_ate=? WHERE adquirente=? AND cnpj=? AND vigente_ate IS NULL",
                                 ((vigente_de - timedelta(days=1)).isoformat(), adquirente, cnpj))
            else:
                self.con.execute("DELETE FROM taxas WHERE adquirente=? AND cnpj=?", (adquirente, cnpj))
            for t in novas:
                self.con.execute(
                    "INSERT INTO taxas(adquirente,produto,bandeira,cnpj,parcelas_min,parcelas_max,taxa,tarifa,prazo,"
                    "prazo_tipo,vigente_de,vigente_ate,criada_em,usuario) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (adquirente, t.produto, t.bandeira, cnpj, t.parcelas_min, t.parcelas_max, str(t.taxa),
                     str(t.tarifa), t.prazo, t.prazo_tipo, vigente_de.isoformat() if vigente_de else
                     (t.vigente_de.isoformat() if t.vigente_de else None),
                     t.vigente_ate.isoformat() if t.vigente_ate else None, agora, usuario))
            self.auditar(usuario, "taxas", adquirente, f"{antes} regras",
                         f"{len(novas)} regras" + (f" a partir de {vigente_de:%d/%m/%Y}" if vigente_de else ""))

    def importar_taxas(self, taxas, usuario: str = "sistema"):
        """Primeira carga a partir do arquivo de cadastro."""
        por_adq: dict[tuple, list] = {}
        for t in taxas:
            por_adq.setdefault((t.adquirente, t.cnpj), []).append(t)
        for (adq, cnpj), lista in por_adq.items():
            self.gravar_taxas(adq, lista, None, usuario, cnpj)

    # ---------------- auditoria ----------------
    def auditar(self, usuario, acao, alvo, antes, depois):
        self.con.execute("INSERT INTO auditoria(quando,usuario,acao,alvo,antes,depois) VALUES(?,?,?,?,?,?)",
                         (_agora(), usuario or "", acao, alvo, antes, depois))

    def trilha(self, limite: int = 300):
        return self.con.execute("SELECT * FROM auditoria ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
