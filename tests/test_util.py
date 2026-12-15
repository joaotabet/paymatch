from datetime import date
from decimal import Decimal

from paymatch.calendario import dia_util, somar_dias_uteis
from paymatch.util import data, dinheiro, normalizar


def test_dinheiro_formatos():
    assert dinheiro("1.234,56") == Decimal("1234.56")
    assert dinheiro("R$ -12,30") == Decimal("-12.30")
    assert dinheiro("1234.56") == Decimal("1234.56")
    assert dinheiro("1,234.56") == Decimal("1234.56")
    assert dinheiro("") == 0


def test_datas():
    assert data("30/11/2026 14:05") == date(2026, 11, 30)
    assert data("20261130100000[-03:EST]"[:8]) == date(2026, 11, 30)
    assert data("2026-11-30") == date(2026, 11, 30)


def test_normalizar():
    assert normalizar("Nº CARTÃO") == "n cartao"
    assert normalizar("Taxas/tarifas") == "taxas tarifas"


def test_feriados_e_dias_uteis():
    assert not dia_util(date(2026, 12, 25))          # Natal
    assert not dia_util(date(2026, 4, 3))            # Sexta-feira Santa 2026
    assert not dia_util(date(2026, 2, 17))           # Carnaval 2026
    assert somar_dias_uteis(date(2026, 12, 24), 1) == date(2026, 12, 28)
