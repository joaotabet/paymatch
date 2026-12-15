"""Monta a versão da plataforma que roda no navegador (Pyodide).

    python navegador/build.py [pasta_saida]   # padrão: navegador/dist

Gera index.html (com a logo embutida) e paymatch.json (pacote paymatch + pypdf).
"""
import base64
import sys
import json
from pathlib import Path

import pypdf

RAIZ = Path(__file__).resolve().parent.parent
saida = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "navegador" / "dist"
saida.mkdir(parents=True, exist_ok=True)

logo = base64.b64encode((RAIZ / "paymatch" / "logo.png").read_bytes()).decode()
html = (RAIZ / "navegador" / "index.html").read_text(encoding="utf-8")
(saida / "index.html").write_text(html.replace("__LOGO__", "data:image/png;base64," + logo), encoding="utf-8")

# pacote como JSON {caminho: texto}; arquivos binários (a logo) vão em base64 com prefixo "b64:"
pacote = {}
for base, pasta in ((RAIZ, RAIZ / "paymatch"), (Path(pypdf.__file__).parent.parent, Path(pypdf.__file__).parent)):
    for f in sorted(pasta.rglob("*")):
        if f.is_file() and f.suffix in (".py", ".png", ".typed") and "__pycache__" not in f.parts:
            chave = f.relative_to(base).as_posix()
            pacote[chave] = ("b64:" + base64.b64encode(f.read_bytes()).decode()) if f.suffix == ".png" \
                else f.read_text(encoding="utf-8")
(saida / "paymatch.json").write_text(json.dumps(pacote, ensure_ascii=False), encoding="utf-8")
print(saida / "index.html", (saida / "paymatch.json").stat().st_size // 1024, "KB")
