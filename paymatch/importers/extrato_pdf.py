"""Leitor de extrato bancário em PDF (Itaú e Bradesco, layouts de internet banking PJ).

Os bancos mudam pouco esse layout, mas o PDF não tem estrutura: lemos o texto
com posições preservadas (pypdf, modo "layout") e reconhecemos cada lançamento
pela data e pelos valores. Para não aceitar uma leitura errada em silêncio,
conferimos os saldos: no Bradesco cada linha traz o saldo; no Itaú, o saldo do
dia. Se alguma conta não fechar, o arquivo é recusado com o motivo.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..models import CreditoBancario
from ..util import data, dinheiro
from .ofx import _pistas_se_adquirente, identificar_adquirente

RE_DATA = re.compile(r"^\s*(\d{2}/\d{2}/\d{4})\b")
RE_VALOR = re.compile(r"(?<![\d/.,])-?\d{1,3}(?:\.\d{3})*,\d{2}(?![\d,])")
RE_DOC = re.compile(r"(?<![\d.,/-])\d{4,}(?![\d.,/-])")
RE_CNPJ_CPF = re.compile(r"\d{2,3}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{3}\.\d{3}\.\d{3}-\d{2}")


@dataclass
class Lancamento:
    data: date
    valor: Decimal
    descricao: str
    documento: str = ""
    saldo: Decimal | None = None
    pagina: int = 0


@dataclass
class Extrato:
    banco: str
    agencia: str
    conta: str
    titular: str
    cnpj: str
    lancamentos: list[Lancamento] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


class ExtratoInvalido(ValueError):
    pass


def texto_pdf(caminho: Path, max_paginas: int | None = None) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ExtratoInvalido("para ler PDF instale o pacote pypdf (pip install pypdf)") from exc
    import logging
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    leitor = PdfReader(str(caminho))
    paginas = leitor.pages if max_paginas is None else leitor.pages[:max_paginas]
    return [p.extract_text(extraction_mode="layout") or "" for p in paginas]


def _limpar(texto: str) -> str:
    texto = RE_CNPJ_CPF.sub(" ", texto)
    texto = RE_VALOR.sub(" ", texto)
    texto = RE_DATA.sub(" ", texto)
    return re.sub(r"\s{2,}", "  ", texto).strip()


def ler_extrato_pdf(caminho: str | Path) -> Extrato:
    caminho = Path(caminho)
    paginas = texto_pdf(caminho)
    tudo = "\n".join(paginas)
    if "Razão Social" in tudo and re.search(r"Agência\s+\d+\s+Conta\s+[\d-]+", tudo):
        return _itau(paginas, tudo)
    if re.search(r"Ag:\s*\d+\s*\|\s*CC:", tudo) or "Dcto." in tudo:
        return _bradesco(paginas, tudo)
    raise ExtratoInvalido(f"{caminho.name}: layout de extrato em PDF não reconhecido")


def _continuar(atual, linha: str, pendente: list[str]):
    """Cada lançamento tem no máximo uma linha de complemento logo abaixo. Uma segunda linha
    de texto é o histórico do próximo lançamento (acontece na quebra de página)."""
    if atual is not None and not getattr(atual, "_complemento", False):
        atual.descricao = re.sub(r"\s{2,}", "  ", f"{atual.descricao}  {linha.strip()}").strip()
        atual._complemento = True
    else:
        pendente.append(re.sub(r"\s{2,}", "  ", linha.strip()))
    return atual


def _prefixo(pendente: list[str]) -> str:
    if not pendente:
        return ""
    texto = "  ".join(pendente) + "  "
    pendente.clear()
    return texto


def _cabecalho(tudo: str):
    m = re.search(r"([A-Z][A-Z0-9 .&'-]+?)\s*\|?\s*CNPJ:?\s*([\d./-]{14,20})", tudo)
    titular = m.group(1).strip() if m else ""
    cnpj = re.sub(r"\D", "", m.group(2))[-14:] if m else ""
    return titular, cnpj


def _bradesco(paginas: list[str], tudo: str) -> Extrato:
    m = re.search(r"Ag:\s*(\d+)\s*\|\s*CC:\s*([\d-]+)", tudo)
    titular, cnpj = _cabecalho(tudo)
    ext = Extrato("bradesco", m.group(1).lstrip("0") if m else "", m.group(2) if m else "", titular, cnpj)
    dia = None
    saldo = None
    atual: Lancamento | None = None
    pendente: list[str] = []
    totais = []
    for n, pagina in enumerate(paginas, start=1):
        for linha in pagina.splitlines():
            if "Saldos Invest" in linha:
                break
            if not linha.strip() or re.search(r"Folha \d+/\d+|Extrato de:|Agência \||Total Disponível|"
                                              r"Lançamento\s+Dcto|Nome do usuário|Data da operação|"
                                              r"Extrato Mensal|\| CNPJ|Os dados acima|sujeitos a altera", linha):
                continue
            m_data = RE_DATA.match(linha)
            if m_data:
                dia = data(m_data.group(1))
            valores = RE_VALOR.findall(linha)
            if linha.strip().startswith("Total"):
                if len(valores) >= 2:
                    totais.append((dinheiro(valores[0]), dinheiro(valores[1])))
                continue
            if "SALDO ANTERIOR" in linha and valores:
                saldo = dinheiro(valores[-1])
                atual = None
                continue
            if len(valores) >= 2 and dia:
                valor, novo_saldo = dinheiro(valores[0]), dinheiro(valores[-1])
                doc = RE_DOC.findall(RE_CNPJ_CPF.sub(" ", RE_VALOR.sub(" ", RE_DATA.sub(" ", linha))))
                atual = Lancamento(dia, valor, _prefixo(pendente) + _limpar(RE_DOC.sub(" ", linha)),
                                   doc[0] if doc else "", novo_saldo, n)
                if saldo is not None and saldo + valor != novo_saldo:
                    ext.avisos.append(f"saldo não fecha em {dia:%d/%m/%Y} (doc {atual.documento}): "
                                      f"{saldo} + {valor} ≠ {novo_saldo}")
                saldo = novo_saldo
                ext.lancamentos.append(atual)
            elif not valores:
                atual = _continuar(atual, linha, pendente)
    if totais:
        cred = sum((l.valor for l in ext.lancamentos if l.valor > 0), Decimal(0))
        deb = sum((l.valor for l in ext.lancamentos if l.valor < 0), Decimal(0))
        tc = sum((t[0] for t in totais), Decimal(0))
        td = sum((t[1] for t in totais), Decimal(0))
        if (cred, deb) != (tc, td):
            ext.avisos.append(f"totais do extrato ({tc} / {td}) diferentes do lido ({cred} / {deb})")
    return ext


def _itau(paginas: list[str], tudo: str) -> Extrato:
    m = re.search(r"Agência\s+(\d+)\s+Conta\s+([\d-]+)", tudo)
    titular, cnpj = _cabecalho(tudo)
    ext = Extrato("itau", m.group(1), m.group(2), titular, cnpj)
    saldo = None
    soma_dia = Decimal(0)
    atual: Lancamento | None = None
    pendente: list[str] = []
    for n, pagina in enumerate(paginas, start=1):
        for linha in pagina.splitlines():
            if not linha.strip() or re.search(r"Saldo total\s+Limite|Lançamentos do período|"
                                              r"Data\s+Lançamentos\s+Razão|^\s*R\$ ", linha):
                continue
            m_data = RE_DATA.match(linha)
            valores = RE_VALOR.findall(linha)
            if m_data and "SALDO ANTERIOR" in linha and valores:
                saldo, soma_dia, atual = dinheiro(valores[-1]), Decimal(0), None
                continue
            if m_data and "SALDO" in linha and valores:
                novo = dinheiro(valores[-1])
                dia = data(m_data.group(1))
                if saldo is not None and saldo + soma_dia != novo:
                    ext.avisos.append(f"saldo do dia {dia:%d/%m/%Y} não fecha: {saldo} + {soma_dia} ≠ {novo}")
                saldo, soma_dia, atual = novo, Decimal(0), None
                continue
            if m_data and valores:
                valor = dinheiro(valores[-1])
                atual = Lancamento(data(m_data.group(1)), valor, _prefixo(pendente) + _limpar(linha), "", None, n)
                ext.lancamentos.append(atual)
                soma_dia += valor
            elif not valores and not m_data:
                atual = _continuar(atual, linha, pendente)
    if soma_dia and saldo is not None:
        ext.avisos.append(f"lançamentos após o último saldo do dia somam {soma_dia}")
    return ext


def importar_extrato_pdf(caminho: str | Path, estrito: bool = True) -> list[CreditoBancario]:
    caminho = Path(caminho)
    ext = ler_extrato_pdf(caminho)
    if estrito and ext.avisos:
        raise ExtratoInvalido(f"{caminho.name}: a leitura não confere com os saldos do extrato: "
                              + "; ".join(ext.avisos[:3]))
    conta = f"{ext.agencia}/{ext.conta}"
    creditos = []
    for i, l in enumerate(ext.lancamentos, start=1):
        if l.valor <= 0:
            continue
        creditos.append(CreditoBancario(
            banco=ext.banco, conta=conta, data=l.data, valor=l.valor, descricao=l.descricao,
            fitid=l.documento or f"{l.data:%Y%m%d}-{i}", adquirente=identificar_adquirente(l.descricao),
            **_pistas_se_adquirente(l.descricao),
            origem=f"{caminho.name}:p{l.pagina}"))
    return creditos
