"""Importador do relatório de vendas exportado do portal da Stone (CSV).

Os nomes de coluna abaixo seguem o layout público do portal. Quando chegarem os
arquivos reais, basta acrescentar apelidos aqui se algum nome for diferente.
"""
from __future__ import annotations

from pathlib import Path

from ..models import Venda
from .comum import importar_vendas

ALIASES = {
    "estabelecimento": ["stonecode", "stone code", "codigo do cliente", "estabelecimento"],
    "data_venda": ["data da venda", "data venda", "data da transacao", "data/hora da venda"],
    "bandeira": ["bandeira"],
    "produto": ["produto", "tipo", "forma de pagamento", "tipo de transacao"],
    "id_transacao": ["stone id", "stoneid", "id da transacao"],
    "parcelas": ["n de parcelas", "qtd de parcelas", "quantidade de parcelas", "parcelas", "total de parcelas"],
    "parcela": ["n parcela", "no parcela", "numero da parcela", "parcela"],
    "bruto": ["valor bruto", "valor da venda", "valor bruto da parcela"],
    "liquido": ["valor liquido", "valor liquido da parcela"],
    "taxa": ["desconto de mdr", "desconto mdr", "valor do desconto", "taxas", "mdr"],
    "taxa_antecipacao": ["desconto de antecipacao"],
    "taxa_outros": ["desconto unificado"],
    "cnpj": ["documento", "cnpj"],
    "data_prevista": ["data de vencimento", "data prevista de pagamento", "previsao de pagamento",
                      "data de pagamento", "data prevista"],
    "cartao": ["n do cartao", "n cartao", "numero do cartao", "cartao"],
    "autorizacao": ["codigo de autorizacao", "autorizacao"],
    "nsu": ["nsu"],
    "status": ["ultimo status", "status", "situacao", "tipo de lancamento"],
}


def importar_stone(caminho: str | Path) -> list[Venda]:
    return importar_vendas(Path(caminho), "stone", ALIASES)
