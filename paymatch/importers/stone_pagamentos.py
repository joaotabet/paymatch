"""Comprovante de pagamento da Stone (portal → Financeiro → Comprovantes).

Apesar da extensão .xls, o portal entrega um CSV com ';'. Cada linha é um
repasse para o banco, com o "Identificador Rastreável do Pagamento", a
bandeira, a modalidade (Débito/Crédito) e a conta de destino. É esse arquivo
que permite montar cada depósito como um lote (modelo de payout).
"""
from __future__ import annotations

from pathlib import Path

from ..models import PagamentoAdquirente
from ..util import data, dinheiro, ler_planilha, normalizar, normalizar_bandeira, normalizar_produto, so_digitos

ALIASES = {
    "valor": ["valor", "valor pago", "valor liquido"],
    "bandeira": ["bandeira"],
    "modalidade": ["modalidade", "produto"],
    "digito_conta": ["digito da conta"],
    "conta": ["numero da conta", "conta"],
    "agencia": ["agencia"],
    "ispb": ["identificador do banco"],
    "nome_banco": ["nome do banco", "banco"],
    "cnpj": ["documento", "cnpj"],
    "estabelecimento": ["stonecode", "stone code"],
    "id_pagamento": ["identificador rastreavel do pagamento", "id do pagamento"],
    "vencimento": ["data de vencimento", "data prevista"],
    "pagamento": ["data de pagamento"],
    "status": ["status do pagamento", "status"],
}
OBRIGATORIOS = ["valor", "id_pagamento", "vencimento"]

ISPB = {"60701190": "itau", "60746948": "bradesco", "00000000": "bb", "90400888": "santander",
        "00360305": "caixa", "16501555": "stone"}


def _banco(ispb: str, nome: str) -> str:
    if ispb in ISPB:
        return ISPB[ispb]
    t = normalizar(nome)
    for chave, b in (("itau", "itau"), ("bradesco", "bradesco"), ("stone", "stone"), ("santander", "santander"),
                     ("brasil", "bb"), ("caixa", "caixa")):
        if chave in t:
            return b
    return t


def eh_pagamentos_stone(cabeca: str) -> bool:
    return "identificador rastreavel do pagamento" in normalizar(cabeca)


def importar_pagamentos_stone(caminho: str | Path) -> list[PagamentoAdquirente]:
    caminho = Path(caminho)
    saida = []
    for n, r in ler_planilha(caminho, ALIASES, OBRIGATORIOS):
        if not r.get("valor"):
            continue
        conta = so_digitos(r.get("conta", "")) + (f"-{r['digito_conta']}" if r.get("digito_conta") else "")
        saida.append(PagamentoAdquirente(
            adquirente="stone",
            estabelecimento=so_digitos(r.get("estabelecimento", "")),
            cnpj=so_digitos(r.get("cnpj", "")),
            data_vencimento=data(r["vencimento"]),
            data_pagamento=data(r["pagamento"]) if r.get("pagamento") else None,
            valor=dinheiro(r["valor"]),
            bandeira=normalizar_bandeira(r.get("bandeira", "")),
            produto=normalizar_produto(r.get("modalidade", "")),
            banco=_banco(so_digitos(r.get("ispb", "")), r.get("nome_banco", "")),
            agencia=so_digitos(r.get("agencia", "")),
            conta=conta,
            id_pagamento=r["id_pagamento"],
            status=r.get("status", ""),
            origem=f"{caminho.name}:{n}",
        ))
    return saida
