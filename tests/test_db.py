import threading
import urllib.request
from decimal import Decimal
from http.server import ThreadingHTTPServer

import pytest

from paymatch.config import carregar_config
from paymatch.db import Banco
from paymatch.exemplo import gerar
from paymatch.servico import importar, reconciliar


@pytest.fixture(scope="module")
def pasta(tmp_path_factory):
    return gerar(tmp_path_factory.mktemp("ex"))


def _importar_tudo(banco, pasta):
    for p in sorted(pasta.iterdir()):
        if p.suffix != ".toml":
            importar(banco, p.name, p.read_bytes(), "teste")


def test_importacao_idempotente(tmp_path, pasta):
    banco = Banco(tmp_path / "a.db")
    _importar_tudo(banco, pasta)
    n = banco.con.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
    r = importar(banco, "stone_vendas.csv", (pasta / "stone_vendas.csv").read_bytes())
    assert r["status"] == "repetido"
    # mesmo conteúdo com cabeçalho diferente (exportação sobreposta) não duplica vendas
    sobreposto = (pasta / "stone_vendas.csv").read_bytes().replace(b"Relat", b"Relat.", 1)
    r = importar(banco, "stone_de_novo.csv", sobreposto)
    assert r["status"] == "ok" and r["mensagem"].endswith(" 0 novos")
    assert banco.con.execute("SELECT COUNT(*) FROM vendas").fetchone()[0] == n


def test_fila_de_excecoes_preserva_trabalho_manual(tmp_path, pasta):
    banco = Banco(tmp_path / "b.db")
    _importar_tudo(banco, pasta)
    cfg = carregar_config(pasta / "config.toml")
    _, sync = reconciliar(banco, cfg)
    assert sync["novas"] > 0
    (menor,) = [x for x in banco.excecoes(tipo="Depósito a menor") if x["adquirente"] == "cielo"]
    banco.mudar_status(menor["id"], "recuperada", "aluguel POS estornado", "joao")
    assert banco.painel()["recuperado"] == Decimal("89.90")

    _, sync = reconciliar(banco, cfg)
    assert sync == {"novas": 0, "reabertas": 0, "resolvidas_auto": 0}
    assert banco.excecao(menor["id"])["status"] == "recuperada"

    ultima = banco.trilha()[0]
    assert ultima["acao"] == "status" and ultima["usuario"] == "joao"
    banco.desfazer(ultima["id"], "joao")
    assert banco.excecao(menor["id"])["status"] == "aberta"


def test_excecao_some_quando_deposito_chega(tmp_path, pasta):
    banco = Banco(tmp_path / "c.db")
    _importar_tudo(banco, pasta)
    cfg = carregar_config(pasta / "config.toml")
    _, _ = reconciliar(banco, cfg)
    (nao,) = [x for x in banco.excecoes(tipo="Depósito a menor") if x["adquirente"] == "stone"]
    valor = Decimal(nao["impacto"]) / 100
    ofx = (
        "OFXHEADER:100\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKACCTFROM><BANKID>0341\n"
        "<BRANCHID>0912\n<ACCTID>456781\n</BANKACCTFROM><BANKTRANLIST>\n<STMTTRN>\n<TRNTYPE>CREDIT\n"
        f"<DTPOSTED>{nao['data'].replace('-', '')}\n<TRNAMT>{valor}\n<FITID>X1\n<MEMO>RECEBIMENTO STONE MAST DB0587107067\n"
        "</STMTTRN>\n</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n")
    importar(banco, "extra.ofx", ofx.encode())
    _, sync = reconciliar(banco, cfg)
    assert sync["resolvidas_auto"] == 1
    assert banco.excecao(nao["id"])["status"] == "auto"


def test_web_responde(tmp_path, pasta):
    from paymatch.web import App, criar_handler
    app = App(str(pasta / "config.toml"), str(tmp_path / "w.db"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), criar_handler(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        for rota in ("/", "/excecoes", "/recebimentos", "/arquivos", "/taxas", "/auditoria", "/relatorio"):
            with urllib.request.urlopen(base + rota) as r:
                assert r.status == 200
        limite = b"----pm"
        corpo = (b"------pm\r\nContent-Disposition: form-data; name=\"arquivos\"; filename=\"stone_vendas.csv\"\r\n"
                 b"Content-Type: text/csv\r\n\r\n" + (pasta / "stone_vendas.csv").read_bytes() +
                 b"\r\n------pm--\r\n")
        req = urllib.request.Request(base + "/importar", data=corpo, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={limite.decode()}"})
        with urllib.request.urlopen(req) as r:
            assert "registros lidos" in r.read().decode()
    finally:
        srv.shutdown()
