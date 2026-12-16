"""Monta a versão da plataforma que roda no navegador (motor em JavaScript, sem downloads externos).

    python navegador/build.py [pasta_saida]   # padrão: navegador/dist

Gera index.html (logo e estilos embutidos), os scripts do motor (js/*.js) e o leitor de PDF
(pdf.min.js e pdf.worker.min.js, do pacote pdfjs-dist 3.11.174). O leitor de PDF vem de
navegador/vendor/ ou, se não estiver lá, de PDFJS_DIR (pasta build/ do pdfjs-dist).
"""
import base64
import os
import shutil
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

saida = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "navegador" / "dist"
if saida.exists():
    shutil.rmtree(saida)
saida.mkdir(parents=True)

logo = "data:image/png;base64," + base64.b64encode((RAIZ / "paymatch" / "logo.png").read_bytes()).decode()
html = (RAIZ / "navegador" / "index.html").read_text(encoding="utf-8")
(saida / "index.html").write_text(html.replace("__LOGO__", logo).replace("__CSS__", (RAIZ / "navegador" / "estilo.css").read_text(encoding="utf-8")), encoding="utf-8")
for f in ("nucleo.js", "leitores.js", "plataforma.js"):
    shutil.copy(RAIZ / "navegador" / "js" / f, saida / f)

origens = [RAIZ / "navegador" / "vendor", Path(os.environ.get("PDFJS_DIR", "/tmp/js/node_modules/pdfjs-dist/build"))]
for f in ("pdf.min.js", "pdf.worker.min.js"):
    src = next((o / f for o in origens if (o / f).exists()), None)
    if not src:
        sys.exit(f"faltou {f}: rode `npm i pdfjs-dist@3.11.174` e aponte PDFJS_DIR para node_modules/pdfjs-dist/build")
    shutil.copy(src, saida / f)
for f in sorted(saida.iterdir()):
    print(f.name, f.stat().st_size // 1024, "KB")
