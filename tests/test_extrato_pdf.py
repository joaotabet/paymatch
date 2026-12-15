"""Leitura de extrato em PDF. O texto abaixo imita o que o pypdf extrai dos PDFs de
internet banking (dados fictícios), incluindo as quebras de página que separam o
histórico do lançamento."""
from decimal import Decimal

from paymatch.importers.extrato_pdf import _bradesco, _itau
from paymatch.importers.ofx import identificar_adquirente, pistas

ITAU_P1 = """POSTO EXEMPLO LTDA CNPJ 11.222.333/0001-81                    Agência   1234  Conta   0099999-1

Lançamentos do período: 01/11/2026 até 30/11/2026
Data           Lançamentos                  Razão Social                CNPJ/CPF               Valor (R$)    Saldo (R$)
31/10/2026     SALDO ANTERIOR                                                                                 1.000,00
03/11/2026     RECEBIMENTO STONE MAST       STONE INSTITUICAO DE        16.501.555/0001-57      3.939,35
               DB0587107067                 PAGAMENTO S.A
03/11/2026     PIX ENVIADO                  CARLOS HENRIQUE SALVIANO DO 161.009.757-26          -1.407,60
                                            ROSARIO
03/11/2026     SALDO TOTAL DISPONÍVEL DIA                                                                     3.531,75
04/11/2026     RECEBIMENTO STONE VISA       STONE INSTITUICAO DE        16.501.555/0001-57        100,00
               CD0587107067                 PAGAMENTO S.A
               RECEBIMENTO STONE VISA       STONE INSTITUICAO DE
"""
ITAU_P2 = """04/11/2026      DB0587107067              PAGAMENTO S.A                16.501.555/0001-57         50,00
04/11/2026      SALDO TOTAL DISPONÍVEL DIA                                                                    3.681,75
"""

BRADESCO_P1 = """                                                                  Folha 1/2
 Agência | Conta                      Total Disponível (R$)             Total (R$)
Extrato de: Ag: 459 | CC: 0448001-5 | Entre 01/11/2026 e 30/11/2026
 Data              Lançamento               Dcto.        Crédito (R$)     Débito (R$)     Saldo (R$)
30/10/2026        SALDO ANTERIOR                                                          40.537,38
03/11/2026        TED-TRANSF ELET DISPON   2721774           281,82                       40.819,20
                  REMET.TICKET SOLUCOES HDFG
                  TARIFA BANCARIA          291026                              -0,50      40.818,70
                  TRANSF PGTO PIX
                  TED-TRANSF ELET DISPON
                                                                  Folha 2/2
"""
BRADESCO_P2 = """23/11/2026        REMET.PLUXEE FROTA E COMBU 4353154         85,93                       40.904,63
                  CIELO VDA DEBITO ELO     237408          1.436,42                       42.341,05
                  CIELO S.A - INSTITUICAO DE PAG
Total                                                    1.804,17       -0,50             42.341,05
"""


def test_itau():
    ext = _itau([ITAU_P1, ITAU_P2], ITAU_P1 + ITAU_P2)
    assert ext.avisos == []
    assert (ext.banco, ext.agencia, ext.conta) == ("itau", "1234", "0099999-1")
    valores = [l.valor for l in ext.lancamentos]
    assert valores == [Decimal("3939.35"), Decimal("-1407.60"), Decimal("100.00"), Decimal("50.00")]
    ultimo = ext.lancamentos[-1].descricao
    assert "RECEBIMENTO STONE VISA" in ultimo and "DB0587107067" in ultimo
    assert pistas(ultimo) == ("visa", "debito")
    assert "ROSARIO" in ext.lancamentos[1].descricao


def test_itau_saldo_que_nao_fecha_gera_aviso():
    errado = ITAU_P1.replace("3.531,75", "3.531,76")
    ext = _itau([errado, ITAU_P2], errado + ITAU_P2)
    assert ext.avisos


def test_bradesco():
    ext = _bradesco([BRADESCO_P1, BRADESCO_P2], BRADESCO_P1 + BRADESCO_P2)
    assert ext.avisos == []
    assert (ext.banco, ext.agencia, ext.conta) == ("bradesco", "459", "0448001-5")
    d = [l.descricao for l in ext.lancamentos]
    assert identificar_adquirente(d[0]) == "ticket"
    assert d[2].startswith("TED-TRANSF ELET DISPON") and "PLUXEE" in d[2]
    assert identificar_adquirente(d[2]) == "pluxee"
    assert identificar_adquirente(d[3]) == "cielo" and pistas(d[3]) == ("elo", "debito")
    assert ext.lancamentos[0].documento == "2721774"


def test_pix_de_cadastro_cielo_nao_e_repasse():
    assert identificar_adquirente("PIX RECEBIDO  REM: Cielo Bank - KYC 07/12") == ""
