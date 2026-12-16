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
    "taxa": ["valor taxa tarifa", "taxas tarifas", "taxa tarifa", "valor descontado", "valor da taxa", "taxas"],
    "data_prevista": ["data prevista do pagamento", "data prevista de pagamento", "previsao de pagamento", "data de pagamento",
                      "data prevista"],
    "nsu": ["nsu doc", "nsu", "doc"],
    "autorizacao": ["codigo de autorizacao", "autorizacao"],
    "id_transacao": ["codigo da venda", "tid"],
    "cartao": ["numero do cartao", "cartao"],
    "status": ["status da venda", "status", "situacao"],
    "cnpj": ["cpf cnpj"],
}


def importar_cielo(caminho: str | Path) -> list[Venda]:
    return importar_vendas(Path(caminho), "cielo", ALIASES)


# ---------------------------------------------------------------------------
# Recebíveis Detalhado - Lançamentos (portal Cielo → Recebíveis → exportar CSV)
# ---------------------------------------------------------------------------
ALIASES_RECEBIVEIS = {
    "data_prevista": ["data de pagamento"],
    "data_lancamento": ["data do lancamento"],
    "estabelecimento": ["estabelecimento"],
    "tipo": ["tipo de lancamento"],
    "produto": ["forma de pagamento"],
    "bandeira": ["bandeira"],
    "bruto": ["valor bruto"],
    "taxa": ["valor taxa tarifa"],
    "liquido": ["valor liquido"],
    "status": ["status de pagamento"],
    "data_venda": ["data da venda"],
    "autorizacao": ["codigo de autorizacao"],
    "nsu": ["nsu doc"],
    "id_transacao": ["codigo da venda"],
    "cartao": ["numero do cartao"],
    "parcela": ["numero da parcela"],
    "parcelas": ["quantidade total de parcelas"],
    "referencia": ["mes de referencia"],
}


def eh_recebiveis_cielo(cabeca_normalizada: str) -> bool:
    return "recebiveis detalhado" in cabeca_normalizada


def importar_recebiveis_cielo(caminho: str | Path) -> list[Venda]:
    from ..util import CENTAVO, data, dinheiro, ler_planilha, normalizar, normalizar_bandeira, normalizar_produto, so_digitos
    from .comum import mascarar_cartao
    caminho = Path(caminho)
    saida = []
    for n, r in ler_planilha(caminho, ALIASES_RECEBIVEIS, ["data_prevista", "tipo", "liquido"]):
        try:
            pago = data(r.get("data_prevista"))
        except ValueError:
            continue
        if pago is None:
            continue
        tipo = normalizar(r.get("tipo", ""))
        bruto, liquido = dinheiro(r.get("bruto")), dinheiro(r.get("liquido"))
        taxa = abs(dinheiro(r.get("taxa"))) if r.get("taxa") else (bruto - liquido).quantize(CENTAVO)
        if "venda" in tipo:
            produto = normalizar_produto(r.get("produto", ""))
        elif "aluguel" in tipo:
            produto = "aluguel"
        elif "cancel" in tipo or "estorno" in tipo or "chargeback" in tipo:
            produto = normalizar_produto(r.get("produto", ""))
            bruto, liquido = -abs(bruto), -abs(liquido)
        else:
            produto = "ajuste"
        dv = data(r["data_venda"]) if r.get("data_venda") else data(r.get("data_lancamento")) or pago
        saida.append(Venda(
            adquirente="cielo", estabelecimento=so_digitos(r.get("estabelecimento", "")),
            data_venda=dv, bandeira=normalizar_bandeira(r.get("bandeira", "")), produto=produto,
            parcelas=max(1, int(so_digitos(r.get("parcelas", "")) or 1)), parcela=max(1, int(so_digitos(r.get("parcela", "")) or 1)),
            bruto=bruto, taxa_cobrada=taxa if bruto >= 0 else -taxa, liquido=liquido, data_prevista=pago,
            nsu=r.get("nsu", ""), autorizacao=r.get("autorizacao", ""), id_transacao=r.get("id_transacao", ""),
            cartao=mascarar_cartao(r.get("cartao", "")), origem=f"{caminho.name}:{n}", fonte="recebivel",
            descricao_extra=r.get("tipo", "") + (f" ref {r['referencia']}" if r.get("referencia") else "")))
    return saida
