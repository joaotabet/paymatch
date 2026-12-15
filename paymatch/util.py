from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

CENTAVO = Decimal("0.01")


def normalizar(texto: str) -> str:
    """Minúsculas, sem acentos e sem pontuação: 'Nº Cartão' -> 'n cartao'."""
    texto = str(texto).replace("º", "").replace("°", "").replace("ª", "")
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return texto.strip()


def so_digitos(texto: str) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def dinheiro(valor) -> Decimal:
    """Converte '1.234,56', '1234.56', 'R$ -12,30' e similares em Decimal."""
    if valor is None:
        return Decimal("0")
    if isinstance(valor, Decimal):
        return valor
    s = str(valor).strip().replace("R$", "").replace(" ", "").replace(" ", "")
    if not s or s == "-":
        return Decimal("0")
    negativo = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation as exc:
        raise ValueError(f"valor monetário inválido: {valor!r}") from exc
    return -d if negativo else d


def porcentagem(valor) -> Decimal:
    s = str(valor).replace("%", "").strip()
    return dinheiro(s)


_FORMATOS_DATA = ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%Y%m%d", "%d.%m.%Y")


def data(valor) -> date | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor).strip()
    if not s:
        return None
    s = s.split(" ")[0].split("T")[0]
    for fmt in _FORMATOS_DATA:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {valor!r}")


def ler_texto(caminho: Path) -> str:
    bruto = Path(caminho).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return bruto.decode(enc)
        except UnicodeDecodeError:
            continue
    return bruto.decode("latin-1", errors="replace")


def ler_planilha(caminho: Path, aliases: dict[str, list[str]], obrigatorios: list[str]):
    """Lê um CSV exportado de portal e devolve (linha, dict campo->valor).

    Os portais costumam ter linhas de título antes do cabeçalho e mudam o nome
    das colunas de tempos em tempos. Por isso procuramos a primeira linha que
    contém todos os campos obrigatórios e casamos as colunas pelos apelidos.
    """
    texto = ler_texto(caminho)
    amostra = "\n".join(texto.splitlines()[:30])
    delim = ";" if amostra.count(";") >= amostra.count(",") else ","
    linhas = list(csv.reader(io.StringIO(texto), delimiter=delim))

    apelidos = {campo: {normalizar(a) for a in nomes} for campo, nomes in aliases.items()}
    for i, linha in enumerate(linhas):
        cab = [normalizar(c) for c in linha]
        mapa: dict[str, int] = {}
        for campo, nomes in apelidos.items():
            for j, c in enumerate(cab):
                if c in nomes:
                    mapa[campo] = j
                    break
        if all(c in mapa for c in obrigatorios):
            inicio = i + 1
            break
    else:
        faltando = ", ".join(obrigatorios)
        raise ValueError(f"{caminho}: cabeçalho não reconhecido (precisa de: {faltando})")

    for n, linha in enumerate(linhas[inicio:], start=inicio + 1):
        if not any(c.strip() for c in linha):
            continue
        registro = {campo: (linha[j].strip() if j < len(linha) else "") for campo, j in mapa.items()}
        # linhas de total no rodapé não têm data
        yield n, registro


def normalizar_produto(texto: str, parcelas: int = 1) -> str:
    t = normalizar(texto)
    if "pix" in t:
        return "pix"
    if "deb" in t:
        return "debito"
    if "voucher" in t or "alimentacao" in t or "refeicao" in t or "beneficio" in t:
        return "voucher"
    if "cred" in t and ("pre pago" in t or "prepago" in t):
        return "credito_prepago"  # a Stone paga em ~D+2, não em D+30
    if "cred" in t or "parcel" in t or "vista" in t:
        return "credito"
    if "pre pago" in t or "prepago" in t:
        return "debito"
    return "outro"


def normalizar_bandeira(texto: str) -> str:
    t = normalizar(texto)
    for nome, chaves in {
        "mastercard": ["master", "maestro"],
        "visa": ["visa", "electron"],
        "elo": ["elo"],
        "amex": ["amex", "american"],
        "hipercard": ["hiper"],
        "cabal": ["cabal"],
        "diners": ["diners"],
        "pix": ["pix"],
    }.items():
        if any(k in t for k in chaves):
            return nome
    return t or "desconhecida"


def brl(valor: Decimal) -> str:
    s = f"{valor:,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")
