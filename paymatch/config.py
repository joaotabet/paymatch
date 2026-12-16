"""Cadastro de empresas (CNPJ), estabelecimentos e taxas contratadas (arquivo TOML)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .calendario import proximo_dia_util, somar_dias_uteis
from .util import data, normalizar_bandeira, so_digitos


@dataclass
class Empresa:
    cnpj: str
    nome: str
    estabelecimentos: dict[str, set[str]]  # adquirente -> códigos
    contas: set[str] = field(default_factory=set)  # contas bancárias (ACCTID), opcional


# um produto sem regra própria herda a do produto "pai"
PRODUTO_PAI = {"credito_prepago": "credito"}


@dataclass
class Taxa:
    adquirente: str
    produto: str = "*"
    bandeira: str = "*"
    cnpj: str = "*"
    parcelas_min: int = 1
    parcelas_max: int = 99
    taxa: Decimal = Decimal("0")       # % sobre o bruto
    tarifa: Decimal = Decimal("0")     # R$ fixo por transação
    prazo: int = 1
    prazo_tipo: str = "uteis"          # "uteis" ou "corridos"
    vigente_de: date | None = None
    vigente_ate: date | None = None

    def especificidade(self) -> int:
        return sum(x != "*" for x in (self.produto, self.bandeira, self.cnpj)) + \
            (1 if self.produto in PRODUTO_PAI else 0) + \
            (1 if (self.parcelas_min, self.parcelas_max) != (1, 99) else 0)

    def aplica(self, adquirente: str, produto: str, bandeira: str, cnpj: str, parcelas: int,
               quando: date | None = None) -> bool:
        if quando and ((self.vigente_de and quando < self.vigente_de)
                       or (self.vigente_ate and quando > self.vigente_ate)):
            return False
        return (self.adquirente == adquirente
                and self.produto in ("*", produto, PRODUTO_PAI.get(produto))
                and self.bandeira in ("*", bandeira)
                and self.cnpj in ("*", cnpj)
                and self.parcelas_min <= parcelas <= self.parcelas_max)

    def data_pagamento(self, data_venda: date, parcela: int = 1) -> date:
        if self.prazo_tipo == "corridos":
            return proximo_dia_util(data_venda + timedelta(days=self.prazo * parcela))
        return proximo_dia_util(somar_dias_uteis(data_venda, self.prazo * parcela))


@dataclass
class Config:
    empresas: list[Empresa]
    taxas: list[Taxa]
    tolerancia_taxa: Decimal = Decimal("0.01")      # R$ por venda
    tolerancia_deposito: Decimal = Decimal("0.05")  # R$ por depósito
    dias_busca_deposito: int = 3                    # dias úteis de atraso aceitos na busca

    def empresa_do_estabelecimento(self, adquirente: str, codigo: str) -> Empresa | None:
        for e in self.empresas:
            if codigo in e.estabelecimentos.get(adquirente, set()):
                return e
        return None

    def empresa_da_conta(self, conta: str) -> Empresa | None:
        alvo = so_digitos(conta)
        for e in self.empresas:
            if any(so_digitos(c) and alvo.endswith(so_digitos(c)) for c in e.contas):
                return e
        return None

    def taxa_para(self, adquirente, produto, bandeira, cnpj, parcelas, quando=None) -> Taxa | None:
        candidatas = [t for t in self.taxas
                      if t.aplica(adquirente, produto, bandeira, cnpj, parcelas, quando)]
        # a regra mais específica vence; empate: a vigência mais recente
        return max(candidatas, key=lambda t: (t.especificidade(), t.vigente_de or date.min),
                   default=None)


def _parcelas(valor) -> tuple[int, int]:
    if valor in (None, "*"):
        return 1, 99
    s = str(valor)
    if "-" in s:
        a, b = s.split("-", 1)
        return int(a), int(b)
    return int(s), int(s)


def _data(v):
    if v is None or isinstance(v, date):
        return v
    return data(str(v))


def carregar_config(caminho: str | Path) -> Config:
    dados = tomllib.loads(Path(caminho).read_text(encoding="utf-8"))
    empresas = []
    for e in dados.get("empresas", []):
        empresas.append(Empresa(
            cnpj=so_digitos(e["cnpj"]),
            nome=e.get("nome", e["cnpj"]),
            estabelecimentos={adq: {so_digitos(c) for c in e.get(adq, [])}
                              for adq in ("stone", "cielo", "fitcard")},
            contas={str(c) for c in e.get("contas", [])},
        ))
    taxas = []
    for t in dados.get("taxas", []):
        pmin, pmax = _parcelas(t.get("parcelas"))
        taxas.append(Taxa(
            adquirente=t["adquirente"].lower(),
            produto=t.get("produto", "*").lower(),
            bandeira=normalizar_bandeira(t["bandeira"]) if t.get("bandeira", "*") != "*" else "*",
            cnpj=so_digitos(t["cnpj"]) if t.get("cnpj", "*") != "*" else "*",
            parcelas_min=pmin, parcelas_max=pmax,
            taxa=Decimal(str(t.get("taxa", 0))),
            tarifa=Decimal(str(t.get("tarifa", 0))),
            prazo=int(t.get("prazo", 1)),
            prazo_tipo=t.get("prazo_tipo", "uteis"),
            vigente_de=_data(t.get("vigente_de")),
            vigente_ate=_data(t.get("vigente_ate")),
        ))
    c = dados.get("conciliacao", {})
    return Config(
        empresas=empresas,
        taxas=taxas,
        tolerancia_taxa=Decimal(str(c.get("tolerancia_taxa", "0.01"))),
        tolerancia_deposito=Decimal(str(c.get("tolerancia_deposito", "0.05"))),
        dias_busca_deposito=int(c.get("dias_busca_deposito", 3)),
    )


def _lista_toml(itens) -> str:
    return "[" + ", ".join('"' + str(i).replace("\\", "").replace('"', "") + '"' for i in sorted(itens)) + "]"


def config_para_toml(cfg: Config) -> str:
    """Grava o cadastro de empresas e os parâmetros (as taxas ficam no banco de dados)."""
    out = ["# Cadastro do PayMatch", "[conciliacao]",
           f"tolerancia_taxa = {cfg.tolerancia_taxa}", f"tolerancia_deposito = {cfg.tolerancia_deposito}",
           f"dias_busca_deposito = {cfg.dias_busca_deposito}", ""]
    for e in cfg.empresas:
        nome = e.nome.replace("\\", "").replace('"', "")
        out += ["[[empresas]]", f'cnpj = "{e.cnpj}"', f'nome = "{nome}"']
        for adq in ("stone", "cielo", "fitcard"):
            if e.estabelecimentos.get(adq):
                out.append(f"{adq} = {_lista_toml(e.estabelecimentos[adq])}")
        out += [f"contas = {_lista_toml(e.contas)}", ""]
    return "\n".join(out)
