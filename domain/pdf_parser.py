import io
import re
import unicodedata
from typing import Optional, Dict, Any

STORE_KEYWORDS = (
    "MERCADO", "MERCADITO", "KIOSCO", "DESPENSA", "DESPENSITA",
    "SUPER", "MINI", "MINISUPER", "VERDULERIA", "PANADERIA",
    "FIAMBRERIA", "POLLERIA", "CARNICERIA", "AUTOSERVICIO",
    "FORRAJERIA", "COTILLON", "ESCUELA", "MULTIVENTAS",
    "BODEGON", "ESTACION", "MARKET", "DRUGSTORE", "COPETIN",
)


def _norm_upper(s: str) -> str:
    txt = unicodedata.normalize("NFD", (s or "").strip().upper())
    return "".join(ch for ch in txt if unicodedata.category(ch) != "Mn")


def _looks_like_store(text: str) -> bool:
    u = _norm_upper(text)
    if not u:
        return False
    return any(kw in u for kw in STORE_KEYWORDS)


def _clean_field(val: str) -> str:
    if not val:
        return ""
    val = re.split(
        r"\s+(?:Lista\s+precios|Tipo|Total\s+Pedido|Total\s+Factura|Total\s+Remito|CUIT|Provincia)\s*:",
        val,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return " ".join(val.strip().split())


def _parse_monto_str(raw: str) -> float:
    cleaned = (raw or "").replace("$", "").replace(" ", "").strip()
    if not cleaned:
        return 0.0
    if "." in cleaned and "," in cleaned:
        if cleaned.rfind(".") > cleaned.rfind(","):
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        if cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return 0.0


def parse_pedido_text(text: str) -> Dict[str, Any]:
    """Extrae cliente, código, dirección, tipo, número y total exacto desde el texto del PDF."""
    text = text or ""

    m_num = re.search(
        r"(?<!Total\s)\b(?:Pedido|Factura|Remito|Comprobante)\b\s*(?:N[°ºo.]?\s*[:#]?|[:#])?\s*(\d[\d-]*)",
        text,
        re.IGNORECASE,
    )
    numero_pedido = m_num.group(1).strip() if m_num else ""

    m_fecha = re.search(r"(?:Generado\s+el|Fecha\s*:?)\s*(\d{2}/\d{2}/\d{2,4})", text, re.IGNORECASE)
    fecha_pdf = m_fecha.group(1).strip() if m_fecha else ""

    m_cod = re.search(r"C[óo]digo\s+de\s+Cliente\s*:\s*([^\n\r]+)", text, re.IGNORECASE)
    codigo_cliente = _clean_field(m_cod.group(1)) if m_cod else ""

    m_cuit = re.search(r"CUIT\s*:\s*([^\n\r]+)", text, re.IGNORECASE)
    cuit = _clean_field(m_cuit.group(1)) if m_cuit else ""

    m_nombre = re.search(r"Nombre\s*:\s*([^\n\r]+)", text, re.IGNORECASE)
    nombre_raw = _clean_field(m_nombre.group(1)) if m_nombre else ""

    m_comercio = re.search(r"Comercio\s*:\s*([^\n\r]+)", text, re.IGNORECASE)
    comercio_raw = _clean_field(m_comercio.group(1)) if m_comercio else ""

    m_dir = re.search(r"Direcci[óo]n\s*:\s*([^\n\r]+)", text, re.IGNORECASE)
    direccion = _clean_field(m_dir.group(1)) if m_dir else ""

    m_tipo = re.search(r"Tipo\s*:\s*([^\n\r]+)", text, re.IGNORECASE)
    tipo_comprobante = _clean_field(m_tipo.group(1)) if m_tipo else ""

    m_total = re.search(
        r"Total(?:\s+(?:Pedido|Factura|Remito|Comprobante|General))?\s*:\s*\$?\s*([\d.,]+)",
        text,
        re.IGNORECASE,
    )
    total_pedido = _parse_monto_str(m_total.group(1)) if m_total else 0.0

    # Normalizar quién es el comercio y quién es el titular
    if _looks_like_store(nombre_raw) and not _looks_like_store(comercio_raw):
        nombre_comercio = nombre_raw
        nombre_cliente = comercio_raw
    elif _looks_like_store(comercio_raw) and not _looks_like_store(nombre_raw):
        nombre_comercio = comercio_raw
        nombre_cliente = nombre_raw
    else:
        nombre_comercio = nombre_raw or comercio_raw
        nombre_cliente = comercio_raw if nombre_raw else ""

    low_text = _norm_upper(text)
    es_cc = (
        "CUENTA CORRIENTE" in low_text
        or "CTA. CTE" in low_text
        or "CTA CTE" in low_text
    )

    return {
        "numero_pedido": numero_pedido,
        "fecha_pdf": fecha_pdf,
        "codigo_cliente": codigo_cliente,
        "cuit": cuit,
        "nombre_raw": nombre_raw,
        "comercio_raw": comercio_raw,
        "nombre_comercio": nombre_comercio,
        "nombre_cliente": nombre_cliente,
        "direccion": direccion,
        "tipo_comprobante": tipo_comprobante,
        "total_pedido": total_pedido,
        "modalidad_sugerida": "CUENTA_CORRIENTE" if es_cc else "CONTADO",
    }


def parse_pedido_pdf(pdf_bytes: Optional[bytes] = None, pdf_path: Optional[str] = None) -> Dict[str, Any]:
    """Lee un archivo PDF de pedido (desde bytes o ruta) y extrae sus datos."""
    from pypdf import PdfReader

    if pdf_bytes is not None:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    elif pdf_path:
        reader = PdfReader(pdf_path)
    else:
        raise ValueError("Debe especificarse pdf_bytes o pdf_path.")

    pages_text = []
    for page in reader.pages:
        pages_text.append(page.extract_text() or "")
    full_text = "\n".join(pages_text)
    if not full_text.strip():
        raise ValueError("El PDF no contiene texto legible (podría ser una imagen escaneada).")
    return parse_pedido_text(full_text)
