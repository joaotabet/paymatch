from datetime import date
from decimal import Decimal

import pytest

from paymatch import motor
from paymatch.cli import carregar_pasta
from paymatch.config import carregar_config
from paymatch.exemplo import gerar
from paymatch.importers import importar_cielo, importar_ofx, importar_stone
from paymatch.motor import conciliar


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return gerar(tmp_path_factory.mktemp("ex"))


@pytest.fixture(scope="module")
def resultado(pasta):
    cfg = carregar_config(pasta / "config.toml")
    vendas, creditos, _ = carregar_pasta(sorted(pasta.iterdir()))
    return conciliar(vendas, creditos, cfg)


def tipos(res):
    out = {}
    for o in res.ocorrencias:
        out.setdefault(o.tipo, []).append(o)
    return out


def test_importadores(pasta):
    stone = importar_stone(pasta / "stone_vendas.csv")
    cielo = importar_cielo(pasta / "cielo_vendas.csv")
    assert len(stone) > 2000 and len(cielo) > 1500
    v = stone[0]
    assert v.adquirente == "stone" and v.estabelecimento in {"128734561", "128734562", "209876543"}
    assert v.bruto - v.taxa_cobrada == v.liquido
    assert "*" in v.cartao
    creditos = importar_ofx(pasta / "extrato_bradesco_0087654.ofx")
    assert creditos and all(c.valor > 0 for c in creditos)
    assert {c.banco for c in creditos} == {"bradesco"}
    assert {c.adquirente for c in creditos} == {"stone", "cielo"}


def test_erros_plantados_sao_encontrados(resultado):
    t = tipos(resultado)
    # Stone cobrou 2,39% em vez de 1,99% no Posto Rodovia
    assert t[motor.TAXA_ACIMA] and all(o.adquirente == "stone" for o in t[motor.TAXA_ACIMA])
    assert {o.cnpj for o in t[motor.TAXA_ACIMA]} == {"11222333000262"}
    # crédito Stone (Mastercard débito) que não caiu: o resto do dia casou, a diferença é a parte
    # que faltou; e a Cielo descontou aluguel de POS
    menores = {o.adquirente: o for o in t[motor.DEPOSITO_MENOR]}
    assert set(menores) == {"stone", "cielo"} and len(t[motor.DEPOSITO_MENOR]) == 2
    assert menores["stone"].cnpj == "11222333000181" and menores["stone"].diferenca > 1000
    assert menores["cielo"].diferenca == Decimal("89.90")
    # depósito Cielo com atraso de 1 dia útil
    (atr,) = t[motor.DEPOSITO_ATRASADO]
    assert atr.adquirente == "cielo" and atr.cnpj == "11222333000181"
    # Cielo débito com prazo D+2 no Posto Centro
    assert {o.cnpj for o in t[motor.PRAZO_ACIMA]} == {"44555666000110"}
    # crédito de antecipação sem venda
    (sem,) = t[motor.CREDITO_SEM_VENDA]
    assert sem.diferenca == Decimal("-5230.00")
    assert motor.DEPOSITO_MAIOR not in t


def test_maioria_conciliada(resultado):
    vencidos = [r for r in resultado.recebimentos if r.status != motor.PREVISTO]
    ok = [r for r in vencidos if r.status in (motor.OK, motor.ATRASADO)]
    assert len(ok) / len(vencidos) > 0.9


def _cfg(tmp_path, extra=""):
    p = tmp_path / "c.toml"
    p.write_text('''
[[empresas]]
cnpj = "11.222.333/0001-81"
nome = "Posto"
stone = ["1"]
contas = ["0001/123"]
[[taxas]]
adquirente = "stone"
produto = "debito"
taxa = 1.00
prazo = 1
vigente_ate = 2026-11-30
[[taxas]]
adquirente = "stone"
produto = "debito"
taxa = 0.80
prazo = 1
vigente_de = 2026-12-01
''' + extra, encoding="utf-8")
    return carregar_config(p)


def test_vigencia_de_taxa(tmp_path):
    cfg = _cfg(tmp_path)
    assert cfg.taxa_para("stone", "debito", "visa", "11222333000181", 1, date(2026, 11, 30)).taxa == 1
    assert cfg.taxa_para("stone", "debito", "visa", "11222333000181", 1, date(2026, 12, 1)).taxa == Decimal("0.80")


def test_estorno_e_duplicidade(tmp_path):
    csv = tmp_path / "stone.csv"
    csv.write_text(
        "STONECODE;DATA DA VENDA;BANDEIRA;PRODUTO;STONE ID;VALOR BRUTO;VALOR LÍQUIDO;"
        "DESCONTO DE MDR;DATA DE VENCIMENTO\n"
        "1;01/12/2026;Visa;Débito;A1;100,00;99,20;0,80;02/12/2026\n"
        "1;01/12/2026;Visa;Débito;A1;100,00;99,20;0,80;02/12/2026\n"
        "1;01/12/2026;Visa;Débito;A2;-50,00;-49,60;0,40;02/12/2026\n", encoding="utf-8")
    vendas = importar_stone(csv)
    assert vendas[2].bruto == Decimal("-50.00") and vendas[2].liquido == Decimal("-49.60")
    res = conciliar(vendas, [], _cfg(tmp_path))
    t = tipos(res)
    assert len(t[motor.DUPLICADA]) == 1
    assert len(t[motor.ESTORNO]) == 1
    assert res.recebimentos[0].esperado == Decimal("148.80")
