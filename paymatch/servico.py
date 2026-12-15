"""Operações de alto nível usadas pela interface web e pela linha de comando."""
from __future__ import annotations

import tempfile
from pathlib import Path

from .cli import detectar
from .config import Config
from .db import Banco
from .importers import importar_cielo, importar_extrato_pdf, importar_ofx, importar_stone
from .motor import Resultado, conciliar

LEITORES = {"stone": importar_stone, "cielo": importar_cielo, "ofx": importar_ofx,
            "pdf": importar_extrato_pdf}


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
            registros = LEITORES[tipo](p)
        except ValueError as exc:
            return {"arquivo": nome, "status": "erro", "mensagem": str(exc)}
    lidos, novos = banco.registrar_arquivo(nome, tipo, conteudo, registros, usuario)
    return {"arquivo": nome, "status": "ok", "tipo": tipo,
            "mensagem": f"{lidos} registros lidos, {novos} novos"}


def reconciliar(banco: Banco, cfg: Config) -> tuple[Resultado, dict]:
    vendas, creditos = banco.carregar()
    res = conciliar(vendas, creditos, cfg)
    return res, banco.sincronizar_excecoes(res.ocorrencias)
