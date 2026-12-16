"""Extrato da conta Stone em PDF (app/portal Stone → Extrato → PDF).

Na conta Stone caem os Pix feitos na maquininha: cada venda Pix vira uma
"Entrada" com o valor bruto e, logo em seguida, uma "Saída" de tarifa. Daqui
também saem as transferências para a conta do banco (ex.: Itaú). O extrato vem
do mais recente para o mais antigo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..models import CreditoBancario
from ..util import data, dinheiro
from .extrato_pdf import ExtratoInvalido, texto_pdf

RE_LINHA = re.compile(r"(\d{2}/\d{2}/\d{2})\s+(Entrada|Saída)\s+")
RE_RS = re.compile(r"(-\s*)?R\$\s*([\d.]+,\d{2})")


@dataclass
class MovimentoStone:
    data: date
    tipo: str          # "entrada" | "saida"
    categoria: str     # "pix_maquininha" | "transferencia_pix" | "tarifa" | "outro"
    valor: Decimal     # com sinal
    saldo: Decimal | None
    descricao: str
    pagina: int
    tarifa: Decimal = Decimal(0)


def eh_conta_stone(texto: str) -> bool:
    return "Stone Instituição de Pagamento" in texto and "Extrato de conta corrente" in texto


def ler_conta_stone(caminho: str | Path, paginas: list[str] | None = None):
    caminho = Path(caminho)
    paginas = paginas if paginas is not None else texto_pdf(caminho)
    tudo = "\n".join(paginas[:1])
    m = re.search(r"Stone Instituição de Pagamento S\.A\.\s+(\d+)\s+([^\n]+)", tudo)
    # o PDF às vezes intercala um glifo invisível no número da conta
    agencia, conta = (m.group(1), re.sub(r"\D", "", m.group(2))) if m else ("", "")
    movs: list[MovimentoStone] = []
    for n, pagina in enumerate(paginas, start=1):
        for bloco in re.split(r"\n\s*\n", pagina):
            m = RE_LINHA.search(bloco)
            if not m:
                continue
            valores = RE_RS.findall(bloco)
            if not valores:
                continue
            sinal, v = valores[0]
            valor = dinheiro(v) * (-1 if sinal else 1)
            saldo = dinheiro(valores[1][1]) * (-1 if valores[1][0] else 1) if len(valores) > 1 else None
            texto = re.sub(r"\s+", " ", bloco).strip()
            if "Pix | Maquininha" in texto:
                cat = "pix_maquininha"
            elif "Transferência | Pix" in texto or "Transferência" in texto:
                cat = "transferencia_pix"
            elif re.search(r"(Entrada|Saída)\s+Tarifa\b", texto):
                cat = "tarifa"
            else:
                cat = "outro"
            movs.append(MovimentoStone(data(m.group(1)), "entrada" if m.group(2) == "Entrada" else "saida",
                                       cat, valor, saldo, texto, n))
    # do mais antigo para o mais recente; a tarifa vem logo depois da entrada que a gerou
    movs.reverse()
    avisos = []
    anterior = None
    for i, mv in enumerate(movs):
        if mv.categoria == "tarifa" and i > 0 and movs[i - 1].categoria == "pix_maquininha" \
                and movs[i - 1].data == mv.data and not movs[i - 1].tarifa:
            movs[i - 1].tarifa = -mv.valor
    # conferência de saldo: o saldo impresso já considera a entrada e a tarifa do mesmo Pix
    for i, mv in enumerate(movs):
        if mv.categoria == "tarifa" and i > 0 and movs[i - 1].tarifa == -mv.valor:
            continue
        delta = mv.valor - mv.tarifa
        if anterior is not None and mv.saldo is not None and anterior + delta != mv.saldo:
            avisos.append(f"{mv.data:%d/%m/%Y} saldo {mv.saldo} ≠ {anterior} + {delta}")
        if mv.saldo is not None:
            anterior = mv.saldo
    return agencia, conta, movs, avisos


def importar_conta_stone(caminho: str | Path, estrito: bool = True) -> list[CreditoBancario]:
    caminho = Path(caminho)
    agencia, conta, movs, avisos = ler_conta_stone(caminho)
    if not movs:
        raise ExtratoInvalido(f"{caminho.name}: nenhum lançamento encontrado no extrato da conta Stone")
    if estrito and len(avisos) > max(3, len(movs) // 200):
        raise ExtratoInvalido(f"{caminho.name}: a leitura não confere com os saldos: " + "; ".join(avisos[:3]))
    creditos = []
    for i, mv in enumerate(movs, start=1):
        if mv.valor <= 0:
            continue
        pix = mv.categoria == "pix_maquininha"
        creditos.append(CreditoBancario(
            banco="stone", conta=f"{agencia}/{conta}", data=mv.data, valor=mv.valor,
            descricao=mv.descricao[:200], fitid=f"{mv.data:%Y%m%d}-{i}",
            adquirente="stone" if pix else "", bandeira="pix" if pix else "",
            produto="pix" if pix else "", tarifa=mv.tarifa, origem=f"{caminho.name}:p{mv.pagina}"))
    return creditos
