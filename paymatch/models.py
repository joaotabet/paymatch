from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class Venda:
    """Uma venda (ou parcela a receber) informada pela adquirente."""

    adquirente: str            # "stone" | "cielo"
    estabelecimento: str       # Stonecode ou número do EC na Cielo
    data_venda: date
    bandeira: str
    produto: str               # "credito" | "debito" | "pix" | "voucher" | "outro"
    parcelas: int
    parcela: int
    bruto: Decimal
    taxa_cobrada: Decimal      # valor descontado (MDR + tarifas) informado
    liquido: Decimal
    data_prevista: date | None  # data de pagamento informada pela adquirente
    nsu: str = ""
    autorizacao: str = ""
    id_transacao: str = ""     # Stone ID / TID
    cartao: str = ""
    cnpj: str = ""             # preenchido pelo motor a partir do cadastro
    origem: str = ""           # arquivo:linha
    fonte: str = "venda"       # "venda" (relatório de vendas) | "recebivel" (agenda de recebimentos)
    descricao_extra: str = ""  # ex.: "Aluguel de máquina ref 202610"


@dataclass
class CreditoBancario:
    banco: str
    conta: str
    data: date
    valor: Decimal
    descricao: str
    fitid: str = ""
    adquirente: str = ""       # identificado pela descrição
    cnpj: str = ""
    bandeira: str = ""         # pista tirada da descrição (ex.: "STONE MAST ... DB")
    produto: str = ""
    tarifa: Decimal = Decimal(0)  # tarifa debitada junto (Pix na conta Stone)
    usado: bool = field(default=False, compare=False)
    origem: str = ""


@dataclass
class PagamentoAdquirente:
    """Um repasse programado/pago pela adquirente (ex.: comprovante de pagamento da Stone)."""

    adquirente: str
    estabelecimento: str
    cnpj: str
    data_vencimento: date
    data_pagamento: date | None
    valor: Decimal
    bandeira: str
    produto: str
    banco: str          # nome normalizado do banco de destino ("itau", "bradesco", "stone"...)
    agencia: str
    conta: str
    id_pagamento: str
    status: str
    origem: str = ""
