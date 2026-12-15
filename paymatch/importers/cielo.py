"""Importador do relatório de vendas exportado do portal Cielo (CSV).

O EDI posicional da Cielo (layout v15) pode entrar depois; o relatório do portal
já traz bruto, taxa, líquido e data prevista de pagamento por venda.
"""
from __future__ import annotations

from pathlib import Path

from ..models import Venda
from .comum import importar_vendas

ALIASES = {
    "estabelecimento": ["estabelecimento", "numero do estabelecimento", "ec", "n do estabelecimento",
                        "codigo do estabelecimento"],
    "data_venda": ["data da venda", "data de venda", "data venda"],
    "bandeira": ["bandeira"],
    "produto": ["forma de pagamento", "produto", "tipo de pagamento", "modalidade"],
    "parcelas": ["quantidade de parcelas", "qtd parcelas", "parcelas", "total de parcelas"],
    "parcela": ["parcela", "numero da parcela"],
    "bruto": ["valor bruto", "valor da venda", "valor bruto da venda"],
    "liquido": ["valor liquido", "valor liquido da venda"],
    "taxa": ["taxas tarifas", "taxa tarifa", "valor descontado", "valor da taxa", "taxas"],
    "data_prevista": ["data prevista de pagamento", "previsao de pagamento", "data de pagamento",
                      "data prevista"],
    "nsu": ["nsu doc", "nsu", "doc"],
    "autorizacao": ["codigo de autorizacao", "autorizacao"],
    "id_transacao": ["tid"],
    "cartao": ["numero do cartao", "cartao"],
    "status": ["status", "situacao", "tipo de lancamento"],
}


def importar_cielo(caminho: str | Path) -> list[Venda]:
    return importar_vendas(Path(caminho), "cielo", ALIASES)
