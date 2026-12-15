import json

from paymatch.exemplo import gerar
from paymatch.navegador import Sessao, registros_de_json, registros_para_json, ler_arquivo


def test_registros_ida_e_volta(tmp_path):
    pasta = gerar(tmp_path / "ex")
    for p in sorted(pasta.iterdir()):
        if p.suffix == ".toml":
            continue
        r = ler_arquivo(p.name, p.read_bytes())
        assert r["status"] == "ok", p.name
        assert registros_de_json(registros_para_json(r["registros"])) == r["registros"]


def test_sessao_salva_e_restaura(tmp_path):
    pasta = gerar(tmp_path / "ex")
    cfg = (pasta / "config.toml").read_text()
    s = Sessao(str(tmp_path / "s1"))
    s.iniciar(cfg, "", 180)
    s.abrir()
    salvos = []
    for p in sorted(pasta.iterdir()):
        if p.suffix == ".toml":
            continue
        r = json.loads(s.ler(p.name, p.read_bytes()))
        s.gravar_novo(r["arquivo"], r["tipo"], r["sha"], r["registros_json"], "joao")
        salvos.append(r)
    assert json.loads(s.ler(salvos[0]["arquivo"], (pasta / salvos[0]["arquivo"]).read_bytes()))["status"] == "repetido"
    s.painel_importacao("[]")
    est = {"taxas": None, "excecoes": [], "auditoria": []}
    m = json.loads(s.mudancas())
    est["taxas"] = m["taxas"]
    exc = s.app.banco.excecoes()[0]
    json.loads(s.requisicao("POST", f"/excecoes/{exc['id']}", "{}",
                            json.dumps({"status": "contestacao", "nota": "pedido à adquirente"}), "joao"))
    m2 = json.loads(s.mudancas())
    est["excecoes"] = m2["excecoes"]
    est["auditoria"] = m["auditoria"] + m2["auditoria"]
    assert len(m2["excecoes"]) == 1 and m2["excecoes"][0]["status"] == "contestacao"

    # nova visita: tudo volta dos registros salvos e do estado
    s2 = Sessao(str(tmp_path / "s2"))
    s2.iniciar(cfg, json.dumps(est), 180)
    for r in salvos:
        s2.gravar_salvo(r["arquivo"], r["tipo"], r["sha"], r["registros_json"], "2026-12-01T10:00:00", "joao")
    s2.abrir()
    assert s2.app.banco.excecao(exc["id"])["status"] == "contestacao"
    assert s2.app.res.resumo() == s.app.res.resumo()
    assert json.loads(s2.mudancas())["auditoria"] == []
