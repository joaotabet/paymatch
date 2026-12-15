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
    usado: bool = field(default=False, compare=False)
    origem: str = ""
