"""Linha de comando do PayMatch.

    python -m paymatch exemplo dados/                # gera dados fictícios
    python -m paymatch conciliar dados/ -c dados/config.toml -o saida/
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import carregar_config
from .motor import conciliar
from .relatorio import gerar_html, salvar_csv
from .util import brl, ler_texto, normalizar


def detectar(arquivo: Path) -> str | None:
    """Descobre de qual fonte é o arquivo pelo conteúdo (o nome só desempata)."""
    nome = arquivo.name.lower()
    suf = arquivo.suffix.lower()
    if suf == ".ofx":
        return "ofx"
    if suf == ".pdf":
        from .importers.conta_stone import eh_conta_stone
        from .importers.extrato_pdf import texto_pdf
        try:
            primeira = texto_pdf(arquivo, max_paginas=1)[0] if arquivo.stat().st_size else ""
        except Exception:
            return None
        return "conta_stone" if eh_conta_stone(primeira) else "pdf"
    if suf not in (".csv", ".txt", ".xls"):
        return None
    bruto = ler_texto(arquivo)[:3000]
    cabeca = normalizar(bruto)
    if "<ofx>" in bruto.lower():
        return "ofx"
    if "identificador rastreavel do pagamento" in cabeca:
        return "stone_pagamentos"
    if "data de vencimento original" in cabeca and "stone id" in cabeca:
        return "stone_recebimentos"
    if "stonecode" in cabeca or "stone id" in cabeca:
        return "stone"
    if "recebiveis detalhado" in cabeca:
        return "cielo_recebiveis"
    if "cielo" in cabeca or "tid" in cabeca.split():
        return "cielo"
    if "stone" in nome:
        return "stone"
    if "cielo" in nome:
        return "cielo"
    return None


def carregar_pasta(arquivos: list[Path]):
    from .servico import LEITORES, completar_estabelecimento
    vendas, creditos, pagamentos, ignorados = [], [], [], []
    for a in arquivos:
        tipo = detectar(a)
        if tipo is None:
            ignorados.append(a)
            continue
        regs = completar_estabelecimento(LEITORES[tipo](a))
        if tipo in ("stone", "cielo", "stone_recebimentos", "cielo_recebiveis"):
            vendas += regs
        elif tipo == "stone_pagamentos":
            pagamentos += regs
        else:
            creditos += regs
    return vendas, creditos, pagamentos, ignorados


def _arquivos(entradas: list[str]) -> list[Path]:
    saida = []
    for e in entradas:
        p = Path(e)
        if p.is_dir():
            saida += sorted(x for x in p.iterdir() if x.is_file())
        else:
            saida.append(p)
    return saida


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="paymatch", description="Conciliação de cartões × extrato.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("exemplo", help="gera dados fictícios para teste")
    ex.add_argument("pasta")
    co = sub.add_parser("conciliar", help="concilia arquivos de adquirentes com extratos OFX")
    co.add_argument("entradas", nargs="+", help="arquivos ou pastas (Stone/Cielo CSV, OFX)")
    co.add_argument("-c", "--config", required=True, help="cadastro de empresas e taxas (TOML)")
    co.add_argument("-o", "--saida", default="saida", help="pasta do relatório")
    web = sub.add_parser("web", help="abre a interface no navegador")
    web.add_argument("-c", "--config", required=True)
    web.add_argument("--porta", type=int, default=8000)
    web.add_argument("--banco", default="paymatch.db", help="arquivo SQLite")
    web.add_argument("--host", default="127.0.0.1")
    imp = sub.add_parser("importar", help="importa arquivos para o banco e reconcilia")
    imp.add_argument("entradas", nargs="+")
    imp.add_argument("-c", "--config", required=True)
    imp.add_argument("--banco", default="paymatch.db")
    a = ap.parse_args(argv)

    if a.cmd == "exemplo":
        from .exemplo import gerar
        p = gerar(a.pasta)
        print(f"Dados de exemplo gerados em {p}/")
        return 0
    if a.cmd == "web":
        from .web import servir
        servir(a.config, a.porta, a.banco, a.host)
        return 0
    if a.cmd == "importar":
        from .db import Banco
        from .servico import importar, reconciliar
        banco = Banco(a.banco)
        for p in _arquivos(a.entradas):
            if p.resolve() == Path(a.config).resolve():
                continue
            r = importar(banco, p.name, p.read_bytes(), "cli")
            print(f"{r['arquivo']}: {r['mensagem']}")
        _, sync = reconciliar(banco, carregar_config(a.config))
        print(f"exceções: {sync['novas']} novas, {sync['resolvidas_auto']} resolvidas automaticamente")
        return 0

    cfg = carregar_config(a.config)
    vendas, creditos, pagamentos, ignorados = carregar_pasta(
        [p for p in _arquivos(a.entradas) if p.resolve() != Path(a.config).resolve()])
    for i in ignorados:
        print(f"aviso: {i} não reconhecido, ignorado", file=sys.stderr)
    res = conciliar(vendas, creditos, cfg, pagamentos)
    saida = Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "relatorio.html").write_text(gerar_html(res), encoding="utf-8")
    salvar_csv(res, saida)
    s = res.resumo()
    print(f"{s['vendas']} vendas, {len(creditos)} créditos bancários")
    print(f"bruto {brl(s['bruto'])} · taxas {brl(s['taxas'])} · esperado vencido "
          f"{brl(s['esperado_vencido'])} · depositado {brl(s['depositado'])}")
    for tipo, (qtd, imp) in s["por_tipo"].items():
        print(f"  {tipo}: {qtd} ({brl(imp)})")
    print(f"relatório: {saida / 'relatorio.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
