"""Layouts reais do portal Cielo (dados fictícios no mesmo formato, em latin-1)."""
from datetime import date
from decimal import Decimal

from paymatch.cli import detectar
from paymatch.importers import importar_cielo
from paymatch.importers.cielo import importar_recebiveis_cielo

CAB = "Ouvidoria\r\nInformações de acesso\r\nEstabelecimento: 1001234567\r\nCPF/CNPJ: 11.222.333/0001-81\r\n"

VENDAS = CAB + (
    "Detalhado de vendas Cielo\r\nFiltros:\r\nTotalizador\r\nQuantidade de vendas;Valor bruto;Taxa/tarifa;Valor líquido\r\n"
    "2;278,53;-0,86;99,14\r\n"
    "Data da venda;Hora da venda;Estabelecimento;Forma de pagamento;Bandeira;Valor bruto;Valor Taxa/Tarifa;Valor líquido;"
    "Status da venda;Tipo de lançamento;Motivo;Data do lançamento;Data prevista do pagamento;Código de autorização;"
    "NSU/DOC;Código da venda;TID;Origem do cartão;Número do cartão\r\n"
    "30/11/2026;19:43;1001234567;Crédito à vista;Elo;178,53;0,00;0,00;Não aprovada;;;30/11/2026;01/01/1001;000000;"
    "762498;0;;Emitido no Brasil;650032 **** 0671\r\n"
    "30/11/2026;19:59;1001234567;Débito à vista;Elo;100,00;-0,86;99,14;Aprovada;Venda débito;;30/11/2026;01/12/2026;"
    "444550;762502;2611300247555380;;Emitido no Brasil;509000 **** 1207\r\n")

RECEBIVEIS = CAB + (
    "Recebíveis Detalhado - Lançamentos\r\nFiltros:\r\n"
    "Data de pagamento;Data do lançamento;Estabelecimento;Tipo de lançamento;Forma de pagamento;Bandeira;Valor bruto;"
    "Valor Taxa/Tarifa;Valor líquido;Status de pagamento;Descrição;Data da venda;Hora da venda;Data prevista do pagamento;"
    "Código de autorização;NSU/DOC;Código da venda;Número do cartão;Número da parcela;Quantidade total de parcelas;"
    "Mês de referência;Banco;Agência;Conta\r\n"
    "01/12/2026;30/11/2026;1001234567;Venda débito;Débito à vista;Elo;100,00;-0,86;99,14;Pago;;30/11/2026;19:59;"
    "01/12/2026;444550;762502;2611300247555380;509000 **** 1207;00;;000000;0237;459;36638-2\r\n"
    "05/11/2026;05/11/2026;1001234567;Aluguel de máquina;;Elo;-31,06;0,00;-31,06;Pago;;;;05/11/2026;;;;;;;202610;"
    "0237;459;36638-2\r\n")


def test_vendas_cielo(tmp_path):
    p = tmp_path / "Vendas_cielo_historico_detalhe.csv"
    p.write_bytes(VENDAS.encode("latin-1"))
    assert detectar(p) == "cielo"
    (v,) = importar_cielo(p)  # a "Não aprovada" fica de fora
    assert (v.produto, v.bandeira, v.liquido, v.data_prevista) == ("debito", "elo", Decimal("99.14"), date(2026, 12, 1))
    assert v.id_transacao == "2611300247555380" and v.parcela == 1


def test_recebiveis_cielo(tmp_path):
    p = tmp_path / "Recebiveis_cielo_detalhe.csv"
    p.write_bytes(RECEBIVEIS.encode("latin-1"))
    assert detectar(p) == "cielo_recebiveis"
    venda, aluguel = importar_recebiveis_cielo(p)
    assert venda.parcela == 1 and venda.data_prevista == date(2026, 12, 1) and venda.fonte == "recebivel"
    assert aluguel.produto == "aluguel" and aluguel.liquido == Decimal("-31.06")
    assert "202610" in aluguel.descricao_extra
