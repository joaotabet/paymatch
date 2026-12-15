"""Monta a versão da plataforma que roda no navegador (Pyodide).

    python navegador/build.py [pasta_saida]   # padrão: navegador/dist

Gera index.html (com a logo embutida) e paymatch.zip (pacote paymatch + pypdf).
"""
import base64
import sys
import zipfile
from pathlib import Path

import pypdf

RAIZ = Path(__file__).resolve().parent.parent
saida = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "navegador" / "dist"
saida.mkdir(parents=True, exist_ok=True)

logo = base64.b64encode((RAIZ / "paymatch" / "logo.png").read_bytes()).decode()
html = (RAIZ / "navegador" / "index.html").read_text(encoding="utf-8")
(saida / "index.html").write_text(html.replace("__LOGO__", "data:image/png;base64," + logo), encoding="utf-8")

with zipfile.ZipFile(saida / "paymatch.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for base, pasta in ((RAIZ, RAIZ / "paymatch"), (Path(pypdf.__file__).parent.parent, Path(pypdf.__file__).parent)):
        for f in sorted(pasta.rglob("*")):
            if f.is_file() and f.suffix in (".py", ".png", ".typed") and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(base).as_posix())
print(saida / "index.html", (saida / "paymatch.zip").stat().st_size // 1024, "KB")
