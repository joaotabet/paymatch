"""Layouts reais da Stone (dados fictícios no mesmo formato)."""
from datetime import date
from decimal import Decimal

from paymatch.cli import detectar
from paymatch.importers import importar_stone
from paymatch.importers.conta_stone import ler_conta_stone
from paymatch.importers.stone_pagamentos import importar_pagamentos_stone

VENDAS = (
    "﻿DOCUMENTO;STONECODE;DATA DA VENDA;BANDEIRA;PRODUTO;STONE ID;N DE PARCELAS;VALOR BRUTO;VALOR LIQUIDO;"
    "DESCONTO DE MDR;DESCONTO DE ANTECIPACAO;DESCONTO UNIFICADO;N DO CARTAO;MEIO DE CAPTURA;N DE SERIE;"
    "ULTIMO STATUS;DATA DO ULTIMO STATUS;CÓDIGO DE AUTORIZAÇÃO\n"
    "11222333000181;123456789;31/10/2026 23:58;Visa;Debito;1001;1;20,000000;19,864000;-0,136000;0,000000;"
    "0,000000;489389******5979;POS;PB1;Aprovada;31/10/2026 23:58;584092\n"
    "11222333000181;123456789;31/10/2026 22:00;MasterCard;Credito Pre-pago;1002;1;30,000000;29,487000;"
    "-0,513000;0,000000;0,000000;515498******9872;POS;PB1;Aprovada;31/10/2026 22:00;1\n"
    "11222333000181;123456789;31/10/2026 21:00;;Pix QRcode;1003;;1.000,000000;998,000000;-2,000000;"
    "0,000000;0,000000;;;PB1;Aprovada;31/10/2026 21:00;\n"
    "11222333000181;123456789;31/10/2026 20:00;Visa;Debito;1004;1;50,000000;0,000000;0,000000;0,000000;"
    "0,000000;489389******1111;POS;PB1;Falha na transacao;31/10/2026 20:00;\n"
)

PAGAMENTOS = (
    "Valor;Bandeira;Modalidade;Dígito da Conta;Número da Conta;Tipo de conta;Agência;Dígito Verificador da "
    "Agência;Identificador do Banco;Nome do Banco;Documento;StoneCode;Razão Social;Identificador Rastreável do "
    "Pagamento;Resposta do Banco;Origem da Conta;Data de Vencimento;Data de Pagamento;Status do Pagamento\r\n"
    "8904,02;Maestro;Débito;8;99758;Conta corrente;8265;;60701190;ITAÚ UNIBANCO S.A.;11222333000181;123456789;"
    "POSTO;202610010000800260187;00;Cadastro;01/10/2026;01/10/2026;Pago\r\n"
)

CONTA = [
    """             Extrato de conta corrente
   Instituição                                                    Agência      Conta
   Stone Instituição de Pagamento S.A.                            0001         61340681

 DATA       TIPO       DESCRIÇÃO                         VALOR           SALDO            CONTRAPARTE

 15/11/26   Saída      POSTO EXEMPLO LTDA               - R$ 100,00      R$ 49,74         ITAÚ UNIBANCO S.A.
                       Transferência | Pix

 15/11/26   Saída      Tarifa                            - R$ 0,06       R$ 149,74        ITAÚ UNIBANCO S.A.

 15/11/26   Entrada    FULANO DE TAL                     R$ 30,00        R$ 149,74        ITAÚ UNIBANCO S.A.
                       Pix | Maquininha

 15/11/26   Saída      Tarifa                            - R$ 0,24       R$ 119,80        NU PAGAMENTOS S.A.

                       BELTRANO
 15/11/26   Entrada    Pix | Maquininha                  R$ 120,00       R$ 119,80        NU PAGAMENTOS S.A.
"""]


def test_vendas_stone_layout_real(tmp_path):
    p = tmp_path / "vendas_2026-10-01_2026-10-31_x.csv"
    p.write_text(VENDAS, encoding="utf-8")
    assert detectar(p) == "stone"
    vendas = importar_stone(p)
    assert len(vendas) == 3  # a "Falha na transacao" não gera recebível
    deb, pre, pix = vendas
    assert deb.liquido == Decimal("19.864") and deb.cnpj == "11222333000181"
    assert pre.produto == "credito_prepago"   # pago em ~D+2 e no repasse de crédito
    assert (pix.produto, pix.bandeira, pix.bruto) == ("pix", "pix", Decimal("1000"))


def test_comprovante_de_pagamento_stone(tmp_path):
    p = tmp_path / "comprovante-de-pagamento-1_out_2026.xls"
    p.write_text(PAGAMENTOS, encoding="utf-8")
    assert detectar(p) == "stone_pagamentos"
    (pg,) = importar_pagamentos_stone(p)
    assert (pg.bandeira, pg.produto, pg.banco, pg.agencia, pg.conta) == ("mastercard", "debito", "itau", "8265", "99758-8")
    assert pg.valor == Decimal("8904.02") and pg.data_pagamento == date(2026, 10, 1)


def test_extrato_conta_stone():
    ag, conta, movs, avisos = ler_conta_stone("x.pdf", paginas=CONTA)
    assert (ag, conta) == ("0001", "61340681")
    pix = [m for m in movs if m.categoria == "pix_maquininha"]
    assert [(m.valor, m.tarifa) for m in pix] == [(Decimal("120.00"), Decimal("0.24")), (Decimal("30.00"), Decimal("0.06"))]
    assert [m.valor for m in movs if m.categoria == "transferencia_pix"] == [Decimal("-100.00")]
    assert avisos == []


RECEBIMENTOS = (
    "﻿DOCUMENTO;STONECODE;CATEGORIA;DATA DA VENDA;DATA DE VENCIMENTO;DATA DE VENCIMENTO ORIGINAL;BANDEIRA;"
    "PRODUTO;STONE ID;QTD DE PARCELAS;Nº DA PARCELA;VALOR BRUTO;VALOR LÍQUIDO;DESCONTO DE MDR;DESCONTO DE "
    "ANTECIPAÇÃO;DESCONTO UNIFICADO;ÚLTIMO STATUS;DATA DO ÚLTIMO STATUS;ENTRADAS BRUTAS;SAÍDAS BRUTAS\n"
    "11.222.333/0001-81;123456789;Venda;27/11/2026 22:31:35;30/11/2026;30/11/2026;Visa;Credito Pre-pago;2001;1;1;"
    "30,000000;29,487000;-0,513000;0,000000;0,000000;Pago;30/11/2026 00:00:00;30,000000;0,000000\n"
    "11.222.333/0001-81;123456789;Cancelamento;26/11/2026 12:01:49;27/11/2026;27/11/2026;MasterCard;Debito;2002;1;1;"
    "-50,000000;-49,660000;0,340000;0,000000;0,000000;Pago;27/11/2026 00:00:00;0,000000;-50,000000\n"
)


def test_agenda_de_recebimentos_stone(tmp_path):
    from paymatch.importers.stone_recebimentos import importar_recebimentos_stone
    p = tmp_path / "recebimentos_2026-11-01_2026-11-30_x.csv"
    p.write_text(RECEBIMENTOS, encoding="utf-8")
    assert detectar(p) == "stone_recebimentos"
    pre, canc = importar_recebimentos_stone(p)
    assert pre.fonte == "recebivel" and pre.data_prevista == date(2026, 11, 30) and pre.produto == "credito_prepago"
    assert canc.bruto == Decimal("-50") and canc.liquido == Decimal("-49.66") and canc.data_prevista == date(2026, 11, 27)
