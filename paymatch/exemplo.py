"""Gera um conjunto de dados fictício (3 postos, ~600 vendas/dia) para testar o PayMatch.

Os arquivos seguem os layouts públicos dos portais Stone e Cielo e o OFX de
Itaú/Bradesco, com erros plantados de propósito para o motor encontrar.
"""
from __future__ import annotations

import random
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .calendario import proximo_dia_util, somar_dias_uteis
from .util import CENTAVO

EMPRESAS = [
    # cnpj, nome, stonecode, ec cielo, banco, agencia, conta
    ("11222333000181", "Posto Avenida", "128734561", "1020304050", "itau", "0912", "456781"),
    ("11222333000262", "Posto Rodovia", "128734562", "1020304051", "itau", "0912", "456799"),
    ("44555666000110", "Posto Centro", "209876543", "1098765432", "bradesco", "3321", "0087654"),
]

TAXAS = {  # adquirente, produto, parcelado -> (taxa %, prazo, tipo)
    ("stone", "debito", False): (Decimal("0.99"), 1, "uteis"),
    ("stone", "credito", False): (Decimal("1.99"), 30, "corridos"),
    ("stone", "credito", True): (Decimal("2.49"), 30, "corridos"),
    ("stone", "pix", False): (Decimal("0.50"), 0, "uteis"),
    ("cielo", "debito", False): (Decimal("1.05"), 1, "uteis"),
    ("cielo", "credito", False): (Decimal("2.09"), 30, "corridos"),
    ("cielo", "credito", True): (Decimal("2.59"), 30, "corridos"),
}

CONFIG = """# Cadastro do PayMatch (dados fictícios do exemplo)
[conciliacao]
tolerancia_taxa = 0.01       # R$ de diferença aceita por venda
tolerancia_deposito = 0.05   # R$ de diferença aceita por depósito
dias_busca_deposito = 3      # dias úteis de atraso em que ainda procuramos o crédito
{empresas}
# Taxas contratadas. produto: debito | credito | pix | voucher ; bandeira e cnpj opcionais
# parcelas: "1", "2-6", "7-12" ; prazo_tipo: uteis | corridos (por parcela)
{taxas}"""


def _q(v: Decimal) -> Decimal:
    return v.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _br(v: Decimal) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def gerar(pasta: str | Path, inicio: date = date(2026, 11, 30), dias: int = 7,
          vendas_dia: int = 600, semente: int = 42) -> Path:
    rnd = random.Random(semente)
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)

    emp_txt = "".join(
        f'\n[[empresas]]\ncnpj = "{c}"\nnome = "{n}"\nstone = ["{s}"]\ncielo = ["{ec}"]\n'
        f'contas = ["{ag}/{ct}"]   # {b}\n' for c, n, s, ec, b, ag, ct in EMPRESAS)
    tax_txt = "".join(
        f'\n[[taxas]]\nadquirente = "{a}"\nproduto = "{p}"\nparcelas = "{"2-6" if parc else "1"}"\n'
        f'taxa = {t}\nprazo = {pr}\nprazo_tipo = "{tp}"\n'
        for (a, p, parc), (t, pr, tp) in TAXAS.items())
    (pasta / "config.toml").write_text(CONFIG.format(empresas=emp_txt, taxas=tax_txt), encoding="utf-8")

    stone_rows, cielo_rows = [], []
    # pagamentos esperados: (banco, conta, adquirente, data, chave_separacao) -> valor
    pagamentos: dict[tuple, Decimal] = defaultdict(Decimal)
    nsu = 100000
    ultimo_dia = inicio + timedelta(days=dias - 1)

    for d in range(dias):
        dia = inicio + timedelta(days=d)
        for i in range(vendas_dia):
            cnpj, nome, sc, ec, banco, ag, ct = EMPRESAS[i % 3]
            adq = "stone" if rnd.random() < 0.6 else "cielo"
            # Pix da maquininha cai venda a venda na conta Stone (não no banco); o exemplo
            # fica só com cartões, e o Pix tem teste próprio
            produto = rnd.choices(["debito", "credito"], [50, 50])[0]
            parcelas = 3 if produto == "credito" and rnd.random() < 0.03 else 1
            bandeira = "Pix" if produto == "pix" else rnd.choices(
                ["Mastercard", "Visa", "Elo"], [45, 40, 15])[0]
            bruto = _q(Decimal(rnd.randint(3000, 40000)) / 100)
            taxa, prazo, tipo = TAXAS[(adq, produto, parcelas > 1)]

            # ERRO PLANTADO: Stone cobrando taxa de crédito maior no Posto Rodovia nos 2 primeiros dias
            if adq == "stone" and cnpj == EMPRESAS[1][0] and produto == "credito" and d < 2 and i % 7 == 1:
                taxa = Decimal("2.39")
            # ERRO PLANTADO: Cielo débito com D+2 no Posto Centro em um dia
            if adq == "cielo" and cnpj == EMPRESAS[2][0] and produto == "debito" and d == 3:
                prazo = 2

            nsu += 1
            hora = f"{6 + i * 16 // vendas_dia:02d}:{rnd.randint(0, 59):02d}"
            for p in range(1, parcelas + 1):
                b_parc = _q(bruto / parcelas) if p < parcelas else bruto - _q(bruto / parcelas) * (parcelas - 1)
                desc = _q(b_parc * taxa / 100)
                liq = b_parc - desc
                if tipo == "corridos":
                    dp = proximo_dia_util(dia + timedelta(days=prazo * p))
                else:
                    dp = somar_dias_uteis(dia, prazo * p) if prazo else proximo_dia_util(dia)
                card = f"{rnd.choice(['5162', '4984', '6363'])}********{rnd.randint(1000, 9999)}"
                aut = f"{rnd.randint(0, 999999):06d}"
                if adq == "stone":
                    stone_rows.append([sc, f"{dia:%d/%m/%Y} {hora}", bandeira,
                                       {"debito": "Débito", "credito": "Crédito", "pix": "Pix"}[produto] +
                                       (" Parcelado" if parcelas > 1 else ""),
                                       f"{nsu:010d}{p}", str(parcelas), str(p), _br(b_parc), _br(liq),
                                       _br(desc), f"{dp:%d/%m/%Y}", card, aut])
                    # Stone paga um crédito por bandeira e produto (visto no extrato real do Itaú)
                    pagamentos[(banco, f"{ag}/{ct}", "stone", dp, f"{bandeira}-{produto}")] += liq
                else:
                    forma = {"debito": "Débito à vista", "credito": "Crédito à vista"}[produto]
                    if parcelas > 1:
                        forma = "Crédito parcelado loja"
                    cielo_rows.append([ec, f"{dia:%d/%m/%Y}", f"{dp:%d/%m/%Y}", bandeira, forma,
                                       str(parcelas), str(p), _br(b_parc), _br(desc), _br(liq),
                                       f"{nsu:06d}", aut, f"TID{nsu:014d}", card])
                    # Cielo paga separado por bandeira e produto
                    pagamentos[(banco, f"{ag}/{ct}", "cielo", dp, f"{bandeira}-{produto}")] += liq

    with (pasta / "stone_vendas.csv").open("w", encoding="utf-8-sig") as f:
        f.write(f"Relatório de Vendas;Período: {inicio:%d/%m/%Y} a {ultimo_dia:%d/%m/%Y}\n\n")
        f.write("STONECODE;DATA DA VENDA;BANDEIRA;PRODUTO;STONE ID;QTD DE PARCELAS;Nº PARCELA;"
                "VALOR BRUTO;VALOR LÍQUIDO;DESCONTO DE MDR;DATA DE VENCIMENTO;Nº CARTÃO;"
                "CÓDIGO DE AUTORIZAÇÃO\n")
        for r in stone_rows:
            f.write(";".join(r) + "\n")
    with (pasta / "cielo_vendas.csv").open("w", encoding="cp1252") as f:
        f.write("Cielo - Relatório de vendas\n")
        f.write("Estabelecimento;Data da venda;Data prevista de pagamento;Bandeira;Forma de pagamento;"
                "Quantidade de parcelas;Parcela;Valor bruto;Taxas/tarifas;Valor líquido;NSU/DOC;"
                "Código de autorização;TID;Número do cartão\n")
        for r in cielo_rows:
            f.write(";".join(r) + "\n")

    # extratos: só até 6 dias úteis depois do último dia de vendas
    fim_extrato = somar_dias_uteis(ultimo_dia, 4)
    lancamentos: dict[tuple[str, str], list] = defaultdict(list)
    itens = sorted(pagamentos.items(), key=lambda kv: (kv[0][3], kv[0][2], kv[0][1], kv[0][4]))
    cont = 0
    for (banco, conta, adq, dp, chave), valor in itens:
        if dp > fim_extrato:
            continue
        cont += 1
        emp = next(e for e in EMPRESAS if f"{e[5]}/{e[6]}" == conta)
        # ERRO PLANTADO: depósito da Stone do Posto Avenida some em um dia
        if adq == "stone" and emp[0] == EMPRESAS[0][0] and dp == somar_dias_uteis(inicio, 2) \
                and chave == "Mastercard-debito":
            continue
        # ERRO PLANTADO: Cielo desconta aluguel de POS sem aviso
        if adq == "cielo" and emp[0] == EMPRESAS[1][0] and dp == somar_dias_uteis(inicio, 3) \
                and chave == "Mastercard-debito":
            valor -= Decimal("89.90")
        # ERRO PLANTADO: depósito Cielo chega 1 dia útil depois
        if adq == "cielo" and emp[0] == EMPRESAS[0][0] and dp == somar_dias_uteis(inicio, 4) \
                and chave == "Visa-debito":
            dp = somar_dias_uteis(dp, 1)
        band, prod = chave.split("-")
        abrev = {"Mastercard": "MAST", "Visa": "VISA", "Elo": "ELO", "Pix": "PIX"}.get(band, band.upper())
        memo = {("itau", "stone"): f"RECEBIMENTO STONE {abrev} {'CD' if prod == 'credito' else 'DB' if prod == 'debito' else ''}0587107067",
                ("itau", "cielo"): "CIELO S A VENDAS CARTAO",
                ("bradesco", "stone"): f"TRANSF CC STONE PAGAMENTOS {abrev}",
                ("bradesco", "cielo"): "CRED VENDA CIELO"}[(banco, adq)]
        lancamentos[(banco, conta)].append((dp, valor, memo, f"{dp:%Y%m%d}{cont:05d}"))

    # ruído realista: despesas e um crédito de antecipação sem venda
    for (banco, conta) in list(lancamentos):
        for k in range(dias):
            d = proximo_dia_util(inicio + timedelta(days=k))
            lancamentos[(banco, conta)].append(
                (d, -_q(Decimal(rnd.randint(50000, 900000)) / 100), "PAGTO FORNECEDOR", f"D{d:%Y%m%d}{k}"))
    banco_c, conta_c = "itau", f"{EMPRESAS[0][5]}/{EMPRESAS[0][6]}"
    d_ant = somar_dias_uteis(inicio, 3)
    lancamentos[(banco_c, conta_c)].append((d_ant, Decimal("5230.00"), "CIELO ANTECIPACAO",
                                            f"A{d_ant:%Y%m%d}"))

    for (banco, conta), itens_conta in lancamentos.items():
        ag, ct = conta.split("/")
        _escrever_ofx(pasta / f"extrato_{banco}_{ct}.ofx", "0341" if banco == "itau" else "0237",
                      ag, ct, inicio, fim_extrato, sorted(itens_conta))
    return pasta


def _escrever_ofx(caminho: Path, banco: str, agencia: str, conta: str, ini: date, fim: date, itens):
    trn = "".join(
        f"<STMTTRN>\n<TRNTYPE>{'CREDIT' if v > 0 else 'DEBIT'}\n<DTPOSTED>{d:%Y%m%d}100000[-03:EST]\n"
        f"<TRNAMT>{v:.2f}\n<FITID>{fid}\n<CHECKNUM>{fid[-6:]}\n<MEMO>{memo}\n</STMTTRN>\n"
        for d, v, memo, fid in itens)
    caminho.write_text(
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\nCHARSET:1252\n"
        "COMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n<OFX>\n<SIGNONMSGSRSV1>\n<SONRS>\n"
        "<STATUS>\n<CODE>0\n<SEVERITY>INFO\n</STATUS>\n<DTSERVER>20261215\n<LANGUAGE>POR\n</SONRS>\n"
        "</SIGNONMSGSRSV1>\n<BANKMSGSRSV1>\n<STMTTRNRS>\n<TRNUID>1001\n<STATUS>\n<CODE>0\n"
        "<SEVERITY>INFO\n</STATUS>\n<STMTRS>\n<CURDEF>BRL\n<BANKACCTFROM>\n"
        f"<BANKID>{banco}\n<BRANCHID>{agencia}\n<ACCTID>{conta}\n<ACCTTYPE>CHECKING\n</BANKACCTFROM>\n"
        f"<BANKTRANLIST>\n<DTSTART>{ini:%Y%m%d}\n<DTEND>{fim:%Y%m%d}\n{trn}</BANKTRANLIST>\n"
        "<LEDGERBAL>\n<BALAMT>0.00\n<DTASOF>20261215\n</LEDGERBAL>\n</STMTRS>\n</STMTTRNRS>\n"
        "</BANKMSGSRSV1>\n</OFX>\n", encoding="cp1252")
