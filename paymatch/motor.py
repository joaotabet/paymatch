"""Motor de conciliação adquirente × banco.

Etapa 1 – auditoria de cada venda: taxa cobrada × taxa contratada, coerência
bruto − taxa = líquido e prazo informado × prazo contratado.
Etapa 2 – recebimentos: soma o líquido esperado por adquirente, CNPJ e data de
pagamento e procura o crédito correspondente no extrato bancário.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .calendario import dias_uteis_entre, somar_dias_uteis
from .config import Config
from .models import CreditoBancario, PagamentoAdquirente, Venda
from .util import CENTAVO, brl

# Tipos de ocorrência
TAXA_ACIMA = "Taxa acima da contratada"
SEM_TAXA = "Taxa não cadastrada"
LIQUIDO_INCOERENTE = "Líquido incoerente"
PRAZO_ACIMA = "Prazo acima do contratado"
SEM_EMPRESA = "Estabelecimento sem cadastro"
DEPOSITO_MENOR = "Depósito a menor"
DEPOSITO_MAIOR = "Depósito a maior"
DEPOSITO_ATRASADO = "Depósito atrasado"
NAO_ENCONTRADO = "Depósito não encontrado"
CREDITO_SEM_VENDA = "Crédito sem venda correspondente"
ESTORNO = "Cancelamento ou chargeback"
ALUGUEL = "Aluguel de máquina descontado"
REPASSE_DIFERENTE = "Repasse diferente das vendas"
REPASSE_FALTANDO = "Vendas sem repasse programado"
PIX_NAO_ENCONTRADO = "Pix não encontrado na conta"
DUPLICADA = "Venda duplicada"

# Status de um recebimento
OK = "Conciliado"
ATRASADO = "Conciliado com atraso"
DIVERGENTE = "Divergente"
NAO_ENC = "Não encontrado"
PREVISTO = "Previsto"


@dataclass
class Ocorrencia:
    tipo: str
    adquirente: str
    cnpj: str
    data: date | None
    descricao: str
    diferenca: Decimal = Decimal("0")   # impacto financeiro (positivo = prejuízo)
    referencia: str = ""

    @property
    def chave(self) -> str:
        """Identidade estável da ocorrência entre reconciliações (para a fila de exceções)."""
        if self.tipo in (SEM_EMPRESA, CREDITO_SEM_VENDA, SEM_TAXA):
            ident = self.descricao.split(" sem ")[0] if self.tipo != SEM_TAXA else \
                self.descricao.split(" venda(s) ", 1)[-1]
        else:
            ident = " · ".join(p for p in self.referencia.split(" · ")
                               if not re.search(r"\.(csv|txt|ofx):", p, re.I))
        d = self.data.isoformat() if self.data else ""
        return f"{self.tipo}|{self.adquirente}|{self.cnpj}|{d}|{ident}"


@dataclass
class Recebimento:
    adquirente: str
    cnpj: str
    data_prevista: date
    esperado: Decimal
    qtd_vendas: int
    depositado: Decimal = Decimal("0")
    data_deposito: date | None = None
    status: str = NAO_ENC
    creditos: list[CreditoBancario] = field(default_factory=list)
    pagamento: PagamentoAdquirente | None = None

    @property
    def diferenca(self) -> Decimal:
        return self.depositado - self.esperado


@dataclass
class Resultado:
    vendas: list[Venda]
    creditos: list[CreditoBancario]
    recebimentos: list[Recebimento]
    ocorrencias: list[Ocorrencia]
    nomes: dict[str, str]

    pagamentos: list = field(default_factory=list)
    cfg: object = None
    cobertura: list = field(default_factory=list)
    base: list = field(default_factory=list)
    pix_casados: set = field(default_factory=set)

    def resumo(self) -> dict:
        por_tipo: dict[str, list] = defaultdict(lambda: [0, Decimal("0")])
        for o in self.ocorrencias:
            por_tipo[o.tipo][0] += 1
            por_tipo[o.tipo][1] += o.diferenca
        vencidos = [r for r in self.recebimentos if r.status != PREVISTO]
        return {
            "vendas": len(self.vendas),
            "bruto": sum((v.bruto for v in self.vendas), Decimal("0")),
            "taxas": sum((v.taxa_cobrada for v in self.vendas), Decimal("0")),
            "liquido": sum((v.liquido for v in self.vendas), Decimal("0")),
            "esperado_vencido": sum((r.esperado for r in vencidos), Decimal("0")),
            "depositado": sum((r.depositado for r in vencidos), Decimal("0")),
            "a_receber": sum((r.esperado for r in self.recebimentos if r.status == PREVISTO),
                             Decimal("0")),
            "por_tipo": dict(por_tipo),
            "status": _contar(r.status for r in self.recebimentos),
        }


def _contar(itens):
    c: dict[str, int] = defaultdict(int)
    for i in itens:
        c[i] += 1
    return dict(c)


def conciliar(vendas: list[Venda], creditos: list[CreditoBancario], cfg: Config,
              pagamentos: list[PagamentoAdquirente] | None = None) -> Resultado:
    ocorrencias: list[Ocorrencia] = []
    nomes = {e.cnpj: e.nome for e in cfg.empresas}

    # agenda de recebimentos (Stone): dá a data real de pagamento de cada venda
    recebiveis = [v for v in vendas if v.fonte == "recebivel"]
    vendas = [v for v in vendas if v.fonte != "recebivel"]
    por_id = {(r.adquirente, r.id_transacao, r.parcela): r for r in recebiveis if r.bruto > 0 and r.id_transacao}
    casados: set[int] = set()
    for v in vendas:
        r = por_id.get((v.adquirente, v.id_transacao, v.parcela))
        if r is not None:
            casados.add(id(r))
            if v.data_prevista is None:
                v.data_prevista = r.data_prevista
    todas = vendas
    vendas = vendas + [r for r in recebiveis if id(r) not in casados]

    # ---------- Etapa 1: auditoria de taxa, líquido e prazo ----------
    sem_cadastro: set[tuple[str, str]] = set()
    sem_taxa: dict[tuple, list[Venda]] = defaultdict(list)
    datas_pagamento: dict[int, date] = {}
    vistas: dict[tuple, str] = {}
    for v in vendas:
        emp = cfg.empresa_do_estabelecimento(v.adquirente, v.estabelecimento) or \
            next((e for e in cfg.empresas if v.cnpj and e.cnpj == v.cnpj), None)
        if emp is None:
            if (v.adquirente, v.estabelecimento) not in sem_cadastro:
                sem_cadastro.add((v.adquirente, v.estabelecimento))
                ocorrencias.append(Ocorrencia(
                    SEM_EMPRESA, v.adquirente, "", v.data_venda,
                    f"Código {v.estabelecimento or '(vazio)'} da {v.adquirente} não está no cadastro "
                    f"de empresas.", referencia=v.origem))
        else:
            v.cnpj = emp.cnpj

        chave = (v.adquirente, v.estabelecimento, v.id_transacao or v.nsu, v.autorizacao, v.parcela,
                 v.data_venda, v.bruto)
        if (v.id_transacao or v.nsu) and chave in vistas:
            ocorrencias.append(Ocorrencia(
                DUPLICADA, v.adquirente, v.cnpj, v.data_venda,
                f"Venda de {brl(v.bruto)} aparece mais de uma vez ({vistas[chave]} e {v.origem}).",
                Decimal("0"), _ref(v)))
        vistas.setdefault(chave, v.origem)

        if v.produto in ("aluguel", "ajuste"):
            ocorrencias.append(Ocorrencia(
                ALUGUEL if v.produto == "aluguel" else ESTORNO, v.adquirente, v.cnpj, v.data_prevista,
                f"{v.descricao_extra or v.produto}: {brl(-v.liquido)} descontado do repasse de "
                f"{v.data_prevista:%d/%m/%Y} ({v.bandeira}).", -v.liquido, v.origem))
            datas_pagamento[id(v)] = v.data_prevista or v.data_venda
            continue
        if v.bruto < 0:
            ocorrencias.append(Ocorrencia(
                ESTORNO, v.adquirente, v.cnpj, v.data_venda,
                f"{v.produto} {v.bandeira}: estorno de {brl(-v.bruto)} (líquido {brl(v.liquido)}) "
                f"descontado dos repasses. Confira se houve cancelamento autorizado.",
                -v.liquido, _ref(v)))
            datas_pagamento[id(v)] = v.data_prevista or v.data_venda
            continue

        if abs(v.bruto - v.taxa_cobrada - v.liquido) > CENTAVO:
            ocorrencias.append(Ocorrencia(
                LIQUIDO_INCOERENTE, v.adquirente, v.cnpj, v.data_venda,
                f"Bruto {brl(v.bruto)} − taxa {brl(v.taxa_cobrada)} ≠ líquido {brl(v.liquido)}.",
                v.bruto - v.taxa_cobrada - v.liquido, _ref(v)))

        t = cfg.taxa_para(v.adquirente, v.produto, v.bandeira, v.cnpj, v.parcelas, v.data_venda)
        contratual = None
        if t is None:
            sem_taxa[(v.adquirente, v.cnpj, v.produto, v.bandeira, v.parcelas)].append(v)
        else:
            esperado = (v.bruto * t.taxa / 100 + t.tarifa).quantize(CENTAVO)
            excesso = v.taxa_cobrada - esperado
            if excesso > cfg.tolerancia_taxa:
                efetiva = (v.taxa_cobrada / v.bruto * 100) if v.bruto else Decimal("0")
                ocorrencias.append(Ocorrencia(
                    TAXA_ACIMA, v.adquirente, v.cnpj, v.data_venda,
                    f"{v.produto} {v.bandeira} {brl(v.bruto)}: cobrado {efetiva:.2f}% "
                    f"({brl(v.taxa_cobrada)}), contratado {t.taxa}% ({brl(esperado)}).",
                    excesso, _ref(v)))
            contratual = t.data_pagamento(v.data_venda, v.parcela)
            if v.data_prevista and v.data_prevista > contratual:
                atraso = dias_uteis_entre(contratual, v.data_prevista)
                ocorrencias.append(Ocorrencia(
                    PRAZO_ACIMA, v.adquirente, v.cnpj, v.data_venda,
                    f"{v.produto} {v.bandeira} {brl(v.bruto)}: pagamento previsto para "
                    f"{v.data_prevista:%d/%m/%Y}, contrato prevê {contratual:%d/%m/%Y} "
                    f"({atraso} dia(s) útil(eis) a mais).", Decimal("0"), _ref(v)))
        datas_pagamento[id(v)] = v.data_prevista or contratual or v.data_venda

    for (adq, cnpj, produto, bandeira, parcelas), lista in sem_taxa.items():
        ocorrencias.append(Ocorrencia(
            SEM_TAXA, adq, cnpj, min(v.data_venda for v in lista),
            f"{len(lista)} venda(s) {produto} {bandeira} em {parcelas}x sem taxa contratada "
            f"cadastrada; taxa e prazo não foram auditados."))

    for r in recebiveis:
        if id(r) in casados:
            emp = cfg.empresa_do_estabelecimento(r.adquirente, r.estabelecimento) or \
                next((e for e in cfg.empresas if r.cnpj and e.cnpj == r.cnpj), None)
            r.cnpj = emp.cnpj if emp else r.cnpj
            datas_pagamento[id(r)] = r.data_prevista or r.data_venda
    com_agenda = {(r.adquirente, r.cnpj) for r in recebiveis}
    _vendas_sem_agenda(todas, recebiveis, com_agenda, datas_pagamento, ocorrencias)

    # ---------- Etapa 2: recebimentos × extrato ----------
    codigos = {(adq, cod) for e in cfg.empresas for adq, cods in e.estabelecimentos.items() for cod in cods}
    for c in creditos:
        emp = cfg.empresa_da_conta(c.conta)
        c.cnpj = emp.cnpj if emp else ""
        # o Bradesco põe o fim do número do estabelecimento da Cielo no "Dcto." (ex.: 1286810)
        if not c.adquirente and len(c.fitid) >= 6 and c.fitid.isdigit():
            adq = next((a for a, cod in codigos if cod.endswith(c.fitid)), "")
            if adq:
                from .importers.ofx import pistas
                c.adquirente = adq
                c.bandeira, c.produto = (c.bandeira or pistas(c.descricao)[0]), (c.produto or pistas(c.descricao)[1])
    cobertura = _cobertura(creditos)
    pagamentos = list(pagamentos or [])
    for p in pagamentos:
        emp = cfg.empresa_do_estabelecimento(p.adquirente, p.estabelecimento) or \
            next((e for e in cfg.empresas if p.cnpj and e.cnpj == p.cnpj), None)
        p.cnpj = emp.cnpj if emp else p.cnpj

    # 2a. Pix: cada venda cai sozinha na conta da adquirente, pelo valor bruto, com tarifa à parte
    pix = [v for v in vendas if v.produto == "pix" and v.bruto > 0]
    _conciliar_pix(pix, creditos, cfg, cobertura, ocorrencias)
    # para repasses de cartão, a agenda de recebimentos (quando existe) substitui as vendas
    cartoes = [v for v in vendas + [r for r in recebiveis if id(r) in casados]
               if v.produto != "pix" and ((v.adquirente, v.cnpj) not in com_agenda) == (v.fonte != "recebivel")]

    recebimentos: list[Recebimento] = []
    com_pagamentos = {(p.adquirente, p.cnpj) for p in pagamentos}

    # 2b. Com o arquivo de pagamentos da adquirente: vendas → repasses → banco
    if pagamentos:
        _vendas_x_pagamentos([v for v in cartoes if (v.adquirente, v.cnpj) in com_pagamentos],
                             pagamentos, datas_pagamento, cfg, ocorrencias, com_agenda)
        recebimentos += _pagamentos_x_banco(pagamentos, creditos, cfg, cobertura, ocorrencias)

    # 2c. Sem arquivo de pagamentos: total do dia por adquirente e CNPJ → banco
    grupos: dict[tuple[str, str, date], list[Venda]] = defaultdict(list)
    for v in cartoes:
        if (v.adquirente, v.cnpj) not in com_pagamentos:
            grupos[(v.adquirente, v.cnpj, datas_pagamento[id(v)])].append(v)
    partes: dict[int, dict] = {}
    pendentes = []
    for (adq, cnpj, dp), lista in sorted(grupos.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1])):
        r = Recebimento(adq, cnpj, dp, sum((v.liquido for v in lista), Decimal("0")), len(lista))
        recebimentos.append(r)
        partes[id(r)] = _partes(lista)
        if not _coberto(dp, cobertura):
            r.status = PREVISTO
        else:
            pendentes.append(r)
    _casar_em_passadas(pendentes, partes, creditos, cfg, ocorrencias)
    recebimentos.sort(key=lambda r: (r.data_prevista, r.adquirente, r.cnpj))

    # créditos da adquirente que sobraram, dentro do período coberto pelos arquivos dela
    # sem agenda/pagamentos, só até o 1º dia útil após a última venda (depois disso faltam vendas)
    periodo: dict[str, list[date]] = defaultdict(list)
    com_agenda_adq = {r.adquirente for r in recebiveis} | {p.adquirente for p in pagamentos}
    for r in recebiveis:
        periodo[r.adquirente] += [r.data_prevista or r.data_venda]
    for p in pagamentos:
        periodo[p.adquirente] += [p.data_pagamento or p.data_vencimento]
    ultima_venda: dict[str, date] = {}
    for v in todas:
        ultima_venda[v.adquirente] = max(ultima_venda.get(v.adquirente, v.data_venda), v.data_venda)
        if v.adquirente not in com_agenda_adq:
            periodo[v.adquirente] += [datas_pagamento[id(v)]]
    for adq, ds in periodo.items():
        if adq not in com_agenda_adq and adq in ultima_venda:
            limite = somar_dias_uteis(ultima_venda[adq], 1)
            periodo[adq] = [d for d in ds if d <= limite] or ds
    for c in creditos:
        datas = periodo.get(c.adquirente)
        if c.usado or not datas or not (min(datas) <= c.data <= max(datas)):
            continue
        ocorrencias.append(Ocorrencia(
            CREDITO_SEM_VENDA, c.adquirente, c.cnpj, c.data,
            f"Crédito de {brl(c.valor)} em {c.banco} {c.conta} ({c.descricao[:80]}) sem venda "
            f"correspondente nos arquivos importados (antecipação, ajuste ou venda de outro "
            f"período?).", -c.valor, c.origem))

    res = Resultado(vendas, creditos, recebimentos, ocorrencias, nomes, pagamentos)
    res.cfg = cfg
    res.cobertura = cobertura
    # o que compõe cada pagamento: base da "ponte" bruto → taxas → descontos → líquido depositado
    res.base = [(v, datas_pagamento[id(v)]) for v in cartoes + pix]
    res.pix_casados = {id(v) for v in pix if getattr(v, "_pix_casado", False)}
    return res


def _ref(v: Venda) -> str:
    partes = [p for p in (v.id_transacao and f"ID {v.id_transacao}", v.nsu and f"NSU {v.nsu}",
                          v.autorizacao and f"Aut {v.autorizacao}", v.origem) if p]
    return " · ".join(partes)


def _candidatos(r: Recebimento, creditos, cfg: Config, dias: int):
    limite = somar_dias_uteis(r.data_prevista, dias) if dias else r.data_prevista
    return sorted((c for c in creditos
                   if not c.usado and c.adquirente == r.adquirente
                   and (not c.cnpj or not r.cnpj or c.cnpj == r.cnpj)
                   and r.data_prevista <= c.data <= limite), key=lambda c: c.data)


def _partes(lista: list[Venda]) -> dict[tuple, Decimal]:
    """Como a adquirente separa o pagamento do dia: por bandeira e modalidade (débito/crédito).
    Descontos (aluguel, cancelamento) saem do maior lote da mesma bandeira."""
    sub: dict[tuple, Decimal] = defaultdict(Decimal)
    for v in lista:
        sub[(v.bandeira, _produto_repasse(v.produto) if v.produto not in ("aluguel", "ajuste") else "desconto")] \
            += v.liquido
    for chave in [k for k, val in sub.items() if val <= 0 or k[1] == "desconto"]:
        val = sub.pop(chave)
        alvo = [k for k in sub if k[0] == chave[0]] or list(sub)
        if alvo:
            sub[max(alvo, key=lambda k: sub[k])] += val
    return sub


def _compativel(c: CreditoBancario, chave: tuple) -> bool:
    bandeira, produto = chave
    return (not c.bandeira or c.bandeira == bandeira) and (not c.produto or c.produto == produto)


def _casar_em_passadas(pendentes: list[Recebimento], partes, creditos, cfg: Config, ocorrencias):
    """Passadas determinísticas, da mais estrita para a mais solta.

    1. total do dia = um crédito na mesma data
    2. pagamento separado por bandeira/produto (N créditos) na mesma data
    3. as mesmas regras aceitando até N dias úteis de atraso
    4. o que sobrou: crédito da adquirente na data com valor diferente (divergência)
    5. nada encontrado
    """
    tol = cfg.tolerancia_deposito

    def exato(r, dias):
        c = next((c for c in _candidatos(r, creditos, cfg, dias)
                  if abs(c.valor - r.esperado) <= tol), None)
        if c:
            _usar(r, [c])
            return True
        return False

    def separado(r, dias):
        livres = _candidatos(r, creditos, cfg, dias)
        usados = []
        for chave, valor in sorted(partes[id(r)].items(), key=lambda kv: -kv[1]):
            c = next((c for c in livres if abs(c.valor - valor) <= tol and _compativel(c, chave)), None)
            if c is None:
                return False
            usados.append(c)
            livres.remove(c)
        if len(usados) < 2:
            return False
        _usar(r, usados)
        return True

    def soma_do_dia(r, dias):
        # todos os créditos da adquirente na data somam o esperado (desconto saiu de outro lote)
        if dias:
            return False
        cs = _candidatos(r, creditos, cfg, 0)
        if len(cs) >= 2 and abs(sum((c.valor for c in cs), Decimal(0)) - r.esperado) <= tol:
            _usar(r, cs)
            return True
        return False

    for dias in (0, cfg.dias_busca_deposito):
        for regra in (exato, separado, soma_do_dia):
            for r in pendentes:
                if not r.creditos:
                    regra(r, dias)

    for r in pendentes:
        if r.creditos:
            _status_casado(r, ocorrencias)
            continue
        cands = _candidatos(r, creditos, cfg, 0)
        if cands:
            # casa as partes que batem e compara o resto com o crédito mais próximo
            usados, restante = [], Decimal("0")
            for chave, valor in sorted(partes[id(r)].items(), key=lambda kv: -kv[1]):
                c = next((c for c in cands if c not in usados and abs(c.valor - valor) <= tol
                          and _compativel(c, chave)), None)
                if c:
                    usados.append(c)
                else:
                    restante += valor
            livres = [c for c in cands if c not in usados]
            if not usados:
                livres, restante = cands, r.esperado
            if livres:
                mais_proximo = min(livres, key=lambda c: abs(c.valor - restante))
                usados = usados + [mais_proximo]
            else:
                mais_proximo = usados[0]  # uma parte do pagamento simplesmente não caiu
            _usar(r, usados)
            if abs(r.diferenca) <= tol:
                _status_casado(r, ocorrencias)
                continue
            r.status = DIVERGENTE
            tipo = DEPOSITO_MENOR if r.diferenca < 0 else DEPOSITO_MAIOR
            ocorrencias.append(Ocorrencia(
                tipo, r.adquirente, r.cnpj, r.data_prevista,
                f"Esperado {brl(r.esperado)} ({r.qtd_vendas} vendas), depositado "
                f"{brl(r.depositado)} em {r.data_deposito:%d/%m/%Y} "
                f"({mais_proximo.banco} {mais_proximo.conta}).",
                -r.diferenca, mais_proximo.origem))
        else:
            r.status = NAO_ENC
            ocorrencias.append(Ocorrencia(
                NAO_ENCONTRADO, r.adquirente, r.cnpj, r.data_prevista,
                f"Nenhum crédito da {r.adquirente} encontrado para {brl(r.esperado)} "
                f"({r.qtd_vendas} vendas) previsto em {r.data_prevista:%d/%m/%Y}.",
                r.esperado))


def _status_casado(r: Recebimento, ocorrencias):
    if r.data_deposito and r.data_deposito > r.data_prevista:
        r.status = ATRASADO
        ocorrencias.append(Ocorrencia(
            DEPOSITO_ATRASADO, r.adquirente, r.cnpj, r.data_prevista,
            f"{brl(r.esperado)} previsto em {r.data_prevista:%d/%m/%Y} caiu em "
            f"{r.data_deposito:%d/%m/%Y} ({dias_uteis_entre(r.data_prevista, r.data_deposito)} "
            f"dia(s) útil(eis) de atraso).", Decimal("0"), r.creditos[0].origem))
    else:
        r.status = OK


def _usar(r: Recebimento, creditos: list[CreditoBancario]):
    for c in creditos:
        c.usado = True
    r.creditos = creditos
    r.depositado = sum((c.valor for c in creditos), Decimal("0"))
    r.data_deposito = max(c.data for c in creditos)
    r.status = OK


# ---------------------------------------------------------------------------
# cobertura dos extratos: só cobramos um depósito se temos extrato daquela data
# ---------------------------------------------------------------------------
def _cobertura(creditos) -> list[tuple[str, date, date]]:
    por_conta: dict[str, list[date]] = defaultdict(list)
    for c in creditos:
        por_conta[f"{c.banco}|{c.conta}"].append(c.data)
    return [(k, min(d), max(d)) for k, d in por_conta.items()]


def _coberto(d: date, cobertura, banco: str = "", conta: str = "") -> bool:
    from .util import so_digitos
    for chave, ini, fim in cobertura:
        b, ct = chave.split("|", 1)
        if banco and b != banco:
            continue
        if conta and not so_digitos(ct).endswith(so_digitos(conta)[-6:]):
            continue
        if ini <= d <= fim:
            return True
    return False


def _conciliar_pix(pix: list[Venda], creditos, cfg: Config, cobertura, ocorrencias):
    """Pix: 1 venda = 1 crédito (valor bruto) na conta da adquirente, tarifa debitada à parte."""
    livres: dict[tuple, list[CreditoBancario]] = defaultdict(list)
    for c in creditos:
        if c.produto == "pix" and c.adquirente:
            livres[(c.adquirente, c.data, c.valor.quantize(CENTAVO))].append(c)
    for v in sorted(pix, key=lambda v: v.data_venda):
        chave = (v.adquirente, v.data_venda, v.bruto.quantize(CENTAVO))
        if livres.get(chave):
            c = livres[chave].pop(0)
            c.usado = True
            v._pix_casado = True
            v._tarifa_conta = c.tarifa
            esperado = v.taxa_cobrada.quantize(CENTAVO)
            if c.tarifa - esperado > cfg.tolerancia_taxa:
                ocorrencias.append(Ocorrencia(
                    TAXA_ACIMA, v.adquirente, v.cnpj, v.data_venda,
                    f"Pix {brl(v.bruto)}: tarifa debitada na conta {brl(c.tarifa)}, relatório de vendas "
                    f"informa {brl(esperado)}.", c.tarifa - esperado, _ref(v)))
        elif _coberto(v.data_venda, cobertura, banco="stone" if v.adquirente == "stone" else ""):
            ocorrencias.append(Ocorrencia(
                PIX_NAO_ENCONTRADO, v.adquirente, v.cnpj, v.data_venda,
                f"Pix de {brl(v.bruto)} em {v.data_venda:%d/%m/%Y} não aparece no extrato da conta.",
                v.liquido, _ref(v)))
    # Pix na conta sem relatório de vendas do período: ainda dá para auditar a tarifa
    datas_vendas = {v.data_venda for v in pix}
    for c in creditos:
        if c.produto != "pix" or c.usado or not c.adquirente or c.data in datas_vendas:
            continue
        t = cfg.taxa_para(c.adquirente, "pix", "pix", c.cnpj, 1, c.data)
        if t is None:
            continue
        maximo = (c.valor * t.taxa / 100 + t.tarifa).quantize(CENTAVO)
        if c.tarifa - maximo > cfg.tolerancia_taxa:
            ocorrencias.append(Ocorrencia(
                TAXA_ACIMA, c.adquirente, c.cnpj, c.data,
                f"Pix {brl(c.valor)}: tarifa {brl(c.tarifa)} acima de {t.taxa}% ({brl(maximo)}).",
                c.tarifa - maximo, c.origem))
        c.usado = True  # sem vendas do período, não cobramos "crédito sem venda"


def _produto_repasse(produto: str) -> str:
    return "debito" if produto == "debito" else "credito"  # crédito pré-pago entra no repasse de crédito


def _vendas_sem_agenda(vendas, recebiveis, com_agenda, datas_pagamento, ocorrencias):
    """Venda aprovada que deveria ser paga dentro do período da agenda e não aparece nela."""
    if not recebiveis:
        return
    ids = {(r.adquirente, r.id_transacao) for r in recebiveis}
    faixa: dict[tuple, tuple[date, date]] = {}
    for r in recebiveis:
        k = (r.adquirente, r.cnpj)
        d = r.data_prevista or r.data_venda
        a, b = faixa.get(k, (d, d))
        faixa[k] = (min(a, d), max(b, d))
    for v in vendas:
        k = (v.adquirente, v.cnpj)
        if k not in com_agenda or v.produto == "pix" or v.bruto <= 0 or not v.id_transacao:
            continue
        ini, fim = faixa[k]
        d = datas_pagamento.get(id(v))
        if d and ini <= d <= fim and (v.adquirente, v.id_transacao) not in ids:
            ocorrencias.append(Ocorrencia(
                REPASSE_FALTANDO, v.adquirente, v.cnpj, d,
                f"Venda {v.produto} {v.bandeira} de {brl(v.bruto)} em {v.data_venda:%d/%m/%Y} deveria ser paga "
                f"em {d:%d/%m/%Y} e não aparece na agenda de recebimentos.", v.liquido, _ref(v)))


def _vendas_x_pagamentos(vendas: list[Venda], pagamentos, datas_pagamento, cfg: Config, ocorrencias,
                         com_agenda=frozenset()):
    """Confere se cada repasse da adquirente bate com a soma das vendas que deveriam compô-lo."""
    from datetime import timedelta
    grupos: dict[tuple, list[Venda]] = defaultdict(list)
    for v in vendas:
        grupos[(v.adquirente, v.cnpj, datas_pagamento[id(v)], v.bandeira,
                _produto_repasse(v.produto))].append(v)
    repasses: dict[tuple, list] = defaultdict(list)
    for p in pagamentos:
        repasses[(p.adquirente, p.cnpj, p.data_vencimento, p.bandeira, _produto_repasse(p.produto))].append(p)

    # só comparamos datas em que TODAS as vendas que compõem o repasse estão nos arquivos
    cobertura_vendas: dict[tuple, tuple[date, date]] = {}
    for v in vendas:
        k = (v.adquirente, v.cnpj)
        a, b = cobertura_vendas.get(k, (v.data_venda, v.data_venda))
        cobertura_vendas[k] = (min(a, v.data_venda), max(b, v.data_venda))
    datas_rep: dict[tuple, list[date]] = defaultdict(list)
    for p in pagamentos:
        datas_rep[(p.adquirente, p.cnpj)].append(p.data_vencimento)

    agenda: dict[tuple, list[date]] = defaultdict(list)
    for v in vendas:
        if v.fonte == "recebivel":
            agenda[(v.adquirente, v.cnpj)].append(datas_pagamento[id(v)])

    def completo(adq, cnpj, d, bandeira, produto) -> bool:
        ini, fim = cobertura_vendas.get((adq, cnpj), (None, None))
        reps = datas_rep.get((adq, cnpj))
        if ini is None or not reps or not (min(reps) <= d <= max(reps)):
            return False
        if (adq, cnpj) in com_agenda:  # agenda traz a data exata: basta a data estar no período dela
            ds = agenda.get((adq, cnpj), [])
            return bool(ds) and min(ds) <= d <= max(ds)
        t = cfg.taxa_para(adq, produto, bandeira, cnpj, 1, d)
        if t is None:
            return False
        x = d - timedelta(days=60)
        while x <= d:
            if t.data_pagamento(x) == d and not (ini <= x <= fim):
                return False
            x += timedelta(days=1)
        return True

    for chave in sorted(set(grupos) | set(repasses), key=lambda k: (k[2], k[3], k[4])):
        adq, cnpj, d, bandeira, produto = chave
        if not completo(adq, cnpj, d, bandeira, produto):
            continue
        lista = grupos.get(chave, [])
        esperado = sum((v.liquido for v in lista), Decimal(0)).quantize(CENTAVO)
        pago = sum((p.valor for p in repasses.get(chave, [])), Decimal(0))
        if not repasses.get(chave) and lista:
            ocorrencias.append(Ocorrencia(
                REPASSE_FALTANDO, adq, cnpj, d,
                f"{len(lista)} vendas {produto} {bandeira} ({brl(esperado)} líquido) deveriam ser pagas em "
                f"{d:%d/%m/%Y} e não há repasse programado nessa data.", esperado))
        elif abs(pago - esperado) > cfg.tolerancia_deposito:
            ocorrencias.append(Ocorrencia(
                REPASSE_DIFERENTE, adq, cnpj, d,
                f"Repasse {produto} {bandeira} de {d:%d/%m/%Y}: {brl(pago)}; vendas somam {brl(esperado)} "
                f"({len(lista)} vendas).", esperado - pago,
                " · ".join(p.id_pagamento for p in repasses.get(chave, []))))


def _pagamentos_x_banco(pagamentos, creditos, cfg: Config, cobertura, ocorrencias) -> list[Recebimento]:
    """Cada repasse programado deve cair, pelo valor exato, na conta informada pela adquirente."""
    from .util import so_digitos
    tol = cfg.tolerancia_deposito
    recebimentos = []
    pend = []
    for p in sorted(pagamentos, key=lambda p: (p.data_vencimento, -p.valor)):
        r = Recebimento(p.adquirente, p.cnpj, p.data_vencimento, p.valor, 0)
        r.pagamento = p
        recebimentos.append(r)
        quando = p.data_pagamento or p.data_vencimento
        if not _coberto(quando, cobertura, p.banco, p.conta):
            r.status = PREVISTO
            continue
        pend.append(r)

    def cands(r, dias):
        p = r.pagamento
        quando = p.data_pagamento or p.data_vencimento
        limite = somar_dias_uteis(quando, dias) if dias else quando
        return [c for c in creditos if not c.usado and c.adquirente == p.adquirente
                and (not p.banco or c.banco == p.banco)
                and (not p.conta or so_digitos(c.conta).endswith(so_digitos(p.conta)[-6:]))
                and quando <= c.data <= limite and _compativel(c, (p.bandeira, _produto_repasse(p.produto)))]

    for dias in (0, cfg.dias_busca_deposito):
        for r in pend:
            if r.creditos:
                continue
            c = next((c for c in cands(r, dias) if abs(c.valor - r.esperado) <= tol), None)
            if c:
                _usar(r, [c])
    for r in pend:
        p = r.pagamento
        if r.creditos:
            _status_casado(r, ocorrencias)
            continue
        cs = cands(r, 0)
        if cs:
            c = min(cs, key=lambda c: abs(c.valor - r.esperado))
            _usar(r, [c])
            r.status = DIVERGENTE
            ocorrencias.append(Ocorrencia(
                DEPOSITO_MENOR if r.diferenca < 0 else DEPOSITO_MAIOR, r.adquirente, r.cnpj, r.data_prevista,
                f"Repasse {p.produto} {p.bandeira} {p.id_pagamento}: programado {brl(r.esperado)}, caiu "
                f"{brl(c.valor)} em {c.data:%d/%m/%Y} ({c.banco} {c.conta}).", -r.diferenca, p.id_pagamento))
        else:
            r.status = NAO_ENC
            ocorrencias.append(Ocorrencia(
                NAO_ENCONTRADO, r.adquirente, r.cnpj, r.data_prevista,
                f"Repasse {p.produto} {p.bandeira} de {brl(r.esperado)} ({p.id_pagamento}, status "
                f"\"{p.status}\") não caiu em {p.banco} ag {p.agencia} c/c {p.conta}.", r.esperado,
                p.id_pagamento))
    return recebimentos
