"""Relatório de recebimentos da Stone (portal → Financeiro → Recebimentos → exportar).

Uma linha por transação liquidada no período, com a data em que a Stone
realmente paga ("DATA DE VENCIMENTO") e os cancelamentos descontados
(CATEGORIA = Cancelamento, valores negativos). Com ele, cada repasse é a soma
exata das linhas daquela data, bandeira e modalidade.
"""
from __future__ import annotations

from pathlib import Path

from ..models import Venda
from .comum import importar_vendas

ALIASES = {
    "cnpj": ["documento"],
    "estabelecimento": ["stonecode"],
    "categoria": ["categoria"],
    "data_venda": ["data da venda"],
    "data_prevista": ["data de vencimento"],
    "data_original": ["data de vencimento original"],
    "bandeira": ["bandeira"],
    "produto": ["produto"],
    "id_transacao": ["stone id"],
    "parcelas": ["qtd de parcelas"],
    "parcela": ["n da parcela"],
    "bruto": ["valor bruto"],
    "liquido": ["valor liquido"],
    "taxa": ["desconto de mdr"],
    "taxa_antecipacao": ["desconto de antecipacao"],
    "taxa_outros": ["desconto unificado"],
    "status": ["categoria"],  # "Cancelamento" vira estorno
}


def eh_recebimentos_stone(cabeca_normalizada: str) -> bool:
    return "data de vencimento original" in cabeca_normalizada and "stone id" in cabeca_normalizada


def importar_recebimentos_stone(caminho: str | Path) -> list[Venda]:
    regs = importar_vendas(Path(caminho), "stone", ALIASES)
    for r in regs:
        r.fonte = "recebivel"
    return regs
