from __future__ import annotations

from pathlib import Path

from ..models import Venda
from ..util import (CENTAVO, normalizar, data, dinheiro, ler_planilha, normalizar_bandeira,
                    normalizar_produto, so_digitos)

OBRIGATORIOS = ["data_venda", "bruto", "liquido"]


def importar_vendas(caminho: Path, adquirente: str, aliases: dict[str, list[str]]) -> list[Venda]:
    vendas: list[Venda] = []
    for n, r in ler_planilha(caminho, aliases, OBRIGATORIOS):
        try:
            dv = data(r.get("data_venda"))
        except ValueError:
            continue  # linha de total/rodapé
        if dv is None or not r.get("bruto"):
            continue
        parcelas = int(so_digitos(r.get("parcelas", "")) or 1)
        parcela = int(so_digitos(r.get("parcela", "")) or 1)
        bruto = dinheiro(r.get("bruto"))
        liquido = dinheiro(r.get("liquido"))
        estorno = bruto < 0 or _eh_estorno(r.get("produto", "") + " " + r.get("status", ""))
        sinal = -1 if estorno else 1
        bruto, liquido = sinal * abs(bruto), sinal * abs(liquido)
        if r.get("taxa"):
            taxa = sinal * abs(dinheiro(r["taxa"]))
        else:
            taxa = (bruto - liquido).quantize(CENTAVO)
        vendas.append(Venda(
            adquirente=adquirente,
            estabelecimento=so_digitos(r.get("estabelecimento", "")) or r.get("estabelecimento", ""),
            data_venda=dv,
            bandeira=normalizar_bandeira(r.get("bandeira", "")),
            produto=normalizar_produto(r.get("produto", ""), parcelas),
            parcelas=parcelas,
            parcela=parcela,
            bruto=bruto,
            taxa_cobrada=taxa,
            liquido=liquido,
            data_prevista=data(r.get("data_prevista")) if r.get("data_prevista") else None,
            nsu=r.get("nsu", ""),
            autorizacao=r.get("autorizacao", ""),
            id_transacao=r.get("id_transacao", ""),
            cartao=mascarar_cartao(r.get("cartao", "")),
            origem=f"{Path(caminho).name}:{n}",
        ))
    return vendas


def _eh_estorno(texto: str) -> bool:
    t = normalizar(texto)
    return any(k in t for k in ("cancel", "estorno", "chargeback", "contestacao"))


def mascarar_cartao(numero: str) -> str:
    """Nunca guardamos o número completo: só BIN (6) e final (4)."""
    d = so_digitos(numero)
    if len(d) >= 13:
        return f"{d[:6]}******{d[-4:]}"
    return numero.strip()
