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
from .models import CreditoBancario, Venda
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


def conciliar(vendas: list[Venda], creditos: list[CreditoBancario], cfg: Config) -> Resultado:
    ocorrencias: list[Ocorrencia] = []
    nomes = {e.cnpj: e.nome for e in cfg.empresas}

    # ---------- Etapa 1: auditoria de taxa, líquido e prazo ----------
    sem_cadastro: set[tuple[str, str]] = set()
    sem_taxa: dict[tuple, list[Venda]] = defaultdict(list)
    datas_pagamento: dict[int, date] = {}
    vistas: dict[tuple, str] = {}
    for v in vendas:
        emp = cfg.empresa_do_estabelecimento(v.adquirente, v.estabelecimento)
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

    # ---------- Etapa 2: recebimentos × extrato ----------
    for c in creditos:
        emp = cfg.empresa_da_conta(c.conta)
        c.cnpj = emp.cnpj if emp else ""
    ultimo_extrato = max((c.data for c in creditos), default=None)

    grupos: dict[tuple[str, str, date], list[Venda]] = defaultdict(list)
    for v in vendas:
        grupos[(v.adquirente, v.cnpj, datas_pagamento[id(v)])].append(v)

    recebimentos: list[Recebimento] = []
    partes: dict[int, dict] = {}
    for (adq, cnpj, dp), lista in sorted(grupos.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1])):
        r = Recebimento(adq, cnpj, dp, sum((v.liquido for v in lista), Decimal("0")), len(lista))
        recebimentos.append(r)
        sub: dict[tuple, Decimal] = defaultdict(Decimal)
        for v in lista:
            sub[(v.bandeira, v.produto)] += v.liquido
        partes[id(r)] = sub
        if ultimo_extrato is None or dp > ultimo_extrato:
            r.status = PREVISTO
    _casar_em_passadas([r for r in recebimentos if r.status != PREVISTO], partes, creditos, cfg,
                       ocorrencias)

    com_vendas = {v.adquirente for v in vendas}
    for c in creditos:
        if c.adquirente in com_vendas and not c.usado:
            ocorrencias.append(Ocorrencia(
                CREDITO_SEM_VENDA, c.adquirente, c.cnpj, c.data,
                f"Crédito de {brl(c.valor)} em {c.banco} {c.conta} ({c.descricao}) sem venda "
                f"correspondente nos arquivos importados (antecipação, ajuste ou venda de outro "
                f"período?).", -c.valor, c.origem))

    return Resultado(vendas, creditos, recebimentos, ocorrencias, nomes)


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

    for dias in (0, cfg.dias_busca_deposito):
        for regra in (exato, separado):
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
