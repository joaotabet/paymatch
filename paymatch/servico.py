"""Operações de alto nível usadas pela interface web e pela linha de comando."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .cli import detectar
from .config import Config
from .db import Banco
from .importers import importar_cielo, importar_extrato_pdf, importar_ofx, importar_stone
from .importers.conta_stone import importar_conta_stone
from .importers.stone_pagamentos import importar_pagamentos_stone
from .importers.cielo import importar_recebiveis_cielo
from .importers.stone_recebimentos import importar_recebimentos_stone
from .motor import Resultado, conciliar

LEITORES = {"stone": importar_stone, "cielo": importar_cielo, "ofx": importar_ofx,
            "pdf": importar_extrato_pdf, "conta_stone": importar_conta_stone,
            "stone_pagamentos": importar_pagamentos_stone, "stone_recebimentos": importar_recebimentos_stone,
            "cielo_recebiveis": importar_recebiveis_cielo}


def completar_estabelecimento(registros: list) -> list:
    """O Pix da Stone vem sem Stonecode. Se o arquivo inteiro é de um só estabelecimento, usa o dele."""
    codigos = {getattr(r, "estabelecimento", "") for r in registros} - {"", None}
    if len(codigos) == 1:
        (codigo,) = codigos
        for r in registros:
            if hasattr(r, "estabelecimento") and not r.estabelecimento:
                r.estabelecimento = codigo
    return registros


def importar(banco: Banco, nome: str, conteudo: bytes, usuario: str = "") -> dict:
    nome = Path(nome).name
    existente = banco.ja_importado(conteudo)
    if existente:
        return {"arquivo": nome, "status": "repetido",
                "mensagem": f"já importado em {existente['importado_em'][:16].replace('T', ' ')}"}
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / nome
        p.write_bytes(conteudo)
        tipo = detectar(p)
        if tipo is None:
            return {"arquivo": nome, "status": "erro", "mensagem": "formato não reconhecido"}
        try:
            registros = completar_estabelecimento(LEITORES[tipo](p))
        except Exception as exc:  # arquivo corrompido ou layout novo: avisa sem derrubar a importação
            return {"arquivo": nome, "status": "erro", "mensagem": str(exc)}
    lidos, novos = banco.registrar_arquivo(nome, tipo, conteudo, registros, usuario)
    return {"arquivo": nome, "status": "ok", "tipo": tipo,
            "mensagem": f"{lidos} registros lidos, {novos} novos"}


def taxas_vigentes(banco: Banco, cfg: Config) -> Config:
    """As taxas cadastradas na tela (banco de dados) valem sobre as do arquivo. Na primeira vez,
    as do arquivo são copiadas para o banco."""
    if banco.tem_taxas():
        cfg.taxas = banco.taxas()
    elif cfg.taxas:
        banco.importar_taxas(cfg.taxas)
        cfg.taxas = banco.taxas()
    return cfg


def reconciliar(banco: Banco, cfg: Config) -> tuple[Resultado, dict]:
    cfg = taxas_vigentes(banco, cfg)
    vendas, creditos, pagamentos = banco.carregar()
    res = conciliar(vendas, creditos, cfg, pagamentos)
    return res, banco.sincronizar_excecoes(res.ocorrencias)
