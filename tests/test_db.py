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
        for rota in ("/", "/excecoes", "/recebimentos", "/arquivos", "/taxas", "/cadastro", "/auditoria", "/relatorio"):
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


def test_taxas_com_vigencia_e_tela(tmp_path, pasta):
    from datetime import date
    from paymatch.web import App
    app = App(str(pasta / "config.toml"), str(tmp_path / "t.db"))
    banco = app.banco
    assert banco.tem_taxas()  # copiadas do arquivo na primeira conciliação
    antes = len(banco.taxas("stone"))
    form = {"adquirente": "stone", "vigente_de": "2026-12-01", "p_deb": "1", "pt_deb": "uteis",
            "t_deb_visa": "0,68", "t_deb_mastercard": "0,68", "t_deb_elo": "1,69",
            "p_cav": "30", "pt_cav": "corridos", "t_cav_visa": "1,71", "t_cav_mastercard": "1,71"}
    html_ = app.salvar_taxas(form, "joao")
    assert "5 taxas salvas" in html_
    novas = banco.taxas("stone", vigentes_em=date(2026, 12, 10))
    assert len(novas) == 5
    velhas = banco.taxas("stone", vigentes_em=date(2026, 11, 10))
    assert len(velhas) == antes and all(t.vigente_ate == date(2026, 11, 30) for t in velhas)
    assert banco.trilha()[0]["acao"] == "taxas"
    erro = app.salvar_taxas({"adquirente": "stone", "t_deb_visa": "45"}, "joao")
    assert "Não salvei" in erro and len(banco.taxas("stone", vigentes_em=date(2026, 12, 10))) == 5


def test_ponte_do_bruto_ao_depositado(tmp_path, pasta):
    from paymatch.relatorio import secao_taxas_html, taxas_praticadas
    banco = Banco(tmp_path / "p.db")
    _importar_tudo(banco, pasta)
    res, _ = reconciliar(banco, carregar_config(pasta / "config.toml"))
    d = taxas_praticadas(res)
    for adq, p in d["ponte"].items():
        assert p["liquido"] == p["bruto"] - p["taxas"] - p["cancelamentos"] - p["aluguel"] - p["outros"]
        assert p["taxas"] > 0
    html_ = secao_taxas_html(res)
    assert "Pontos de atenção" in html_ and "Taxas praticadas" in html_


def test_cadastro_de_empresas_pela_tela(tmp_path, pasta):
    import shutil
    from paymatch.config import carregar_config
    from paymatch.web import App
    cfg = tmp_path / "c.toml"
    shutil.copy(pasta / "config.toml", cfg)
    app = App(str(cfg), str(tmp_path / "e.db"))
    n = len(app.cfg.empresas)
    form = {"n": str(n + 1), f"cnpj_{n}": "29.051.570/0001-92", f"nome_{n}": 'Posto "Novo"',
            f"stone_{n}": "587107067", f"contas_{n}": "8265/0099758-8, 0001/613406891"}
    for i, emp in enumerate(app.cfg.empresas):
        form.update({f"cnpj_{i}": emp.cnpj, f"nome_{i}": emp.nome, f"stone_{i}": ",".join(emp.estabelecimentos["stone"]),
                     f"cielo_{i}": ",".join(emp.estabelecimentos["cielo"]), f"contas_{i}": ",".join(emp.contas)})
    assert "salvas" in app.salvar_cadastro(form, "joao")
    novo = carregar_config(cfg)
    assert len(novo.empresas) == n + 1
    assert novo.empresa_da_conta("0001/613406891").nome == "Posto Novo"
    assert app.banco.tem_taxas()  # taxas continuam no banco
    assert "Não salvei" in app.salvar_cadastro({"n": "1", "cnpj_0": "123"}, "joao")
