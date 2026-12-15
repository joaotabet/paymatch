"""Leitor de extrato OFX (1.x SGML e 2.x XML), como os exportados por Itaú e Bradesco."""
from __future__ import annotations

import re
from pathlib import Path

from ..models import CreditoBancario
from ..util import data, dinheiro, ler_texto, normalizar

BANCOS = {"341": "itau", "237": "bradesco", "001": "bb", "033": "santander", "104": "caixa"}


def _tag(bloco: str, nome: str) -> str:
    m = re.search(rf"<{nome}>([^<\r\n]*)", bloco, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def importar_ofx(caminho: str | Path, banco: str | None = None) -> list[CreditoBancario]:
    caminho = Path(caminho)
    texto = ler_texto(caminho)
    codigo = _tag(texto, "BANKID").lstrip("0").zfill(3)
    banco = banco or BANCOS.get(codigo, codigo or "banco")
    agencia = _tag(texto, "BRANCHID")
    conta = _tag(texto, "ACCTID")
    conta_id = f"{agencia}/{conta}" if agencia else conta

    creditos: list[CreditoBancario] = []
    for n, bloco in enumerate(re.findall(r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)",
                                         texto, re.IGNORECASE | re.DOTALL), start=1):
        valor = dinheiro(_tag(bloco, "TRNAMT"))
        if valor <= 0:
            continue  # só créditos interessam para a conciliação de recebíveis
        descricao = " ".join(x for x in (_tag(bloco, "NAME"), _tag(bloco, "MEMO")) if x)
        creditos.append(CreditoBancario(
            banco=banco,
            conta=conta_id,
            data=data(_tag(bloco, "DTPOSTED")[:8]),
            valor=valor,
            descricao=descricao,
            fitid=_tag(bloco, "FITID"),
            adquirente=identificar_adquirente(descricao),
            **_pistas_se_adquirente(descricao),
            origem=f"{caminho.name}:#{n}",
        ))
    return creditos


PALAVRAS_ADQUIRENTE = {
    "stone": ["stone", "pagar me", "pagarme"],
    "cielo": ["cielo s a", "cielo sa", "cielo vda", "cielo s.a", "cielo instituicao", "cred venda cielo",
              "cielo antecipacao", "cielo vendas"],
    "fitcard": ["fitcard", "fit card"],
    "rede": ["redecard", " rede s a"],
    "getnet": ["getnet"],
    # cartões frota / benefício (ainda sem importador de vendas)
    "ticket": ["ticket solucoes", "ticket servicos", "edenred"],
    "alelo": ["alelo"],
    "pluxee": ["pluxee", "sodexo"],
    "valecard": ["valecard"],
    "vr": ["vr beneficios"],
}

# Pix de teste de cadastro (ex.: "Cielo Bank - KYC", R$ 0,01) não é repasse
IGNORAR = ["cielo bank"]


def identificar_adquirente(descricao: str) -> str:
    t = f" {normalizar(descricao)} "
    if any(k in t for k in IGNORAR):
        return ""
    for adq, chaves in PALAVRAS_ADQUIRENTE.items():
        if any(k in t for k in chaves):
            return adq
    return ""


def pistas(descricao: str) -> tuple[str, str]:
    """Bandeira e produto quando o banco os informa (Itaú: "RECEBIMENTO STONE MAST ... DB0587...")."""
    t = f" {normalizar(descricao)} "
    bandeira = next((b for b, ks in {"mastercard": [" mast", "master"], "visa": [" visa "],
                                     "elo": [" elo "], "amex": [" amex "], "hipercard": [" hiper"]}.items()
                     if any(k in t for k in ks)), "")
    if " pix " in t:
        return "pix", "pix"
    produto = ""
    if re.search(r" db\d| debito ", t):
        produto = "debito"
    elif re.search(r" cd\d| credito ", t):
        produto = "credito"
    return bandeira, produto


def _pistas_se_adquirente(descricao: str) -> dict:
    if not identificar_adquirente(descricao):
        return {"bandeira": "", "produto": ""}
    b, prod = pistas(descricao)
    return {"bandeira": b, "produto": prod}
