import io
import re
import unicodedata
from typing import Optional, Dict, Any, List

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


def _parse_single_order_chunk(chunk: str, fecha_global: str = "") -> Dict[str, Any]:
    chunk = chunk or ""

    m_num = re.search(
        r"(?<!Total\s)\b(?:Pedido|Factura|Remito|Comprobante)\b\s*(?:N[°ºo.]?\s*[:#]?|[:#])?\s*(\d[\d-]*)",
        chunk,
        re.IGNORECASE,
    )
    numero_pedido = m_num.group(1).strip() if m_num else ""

    m_fecha = re.search(r"(?:Generado\s+el|Fecha\s*:?)\s*(\d{2}/\d{2}/\d{2,4})", chunk, re.IGNORECASE)
    fecha_pdf = m_fecha.group(1).strip() if m_fecha else fecha_global

    m_total = re.search(
        r"Total(?:\s+(?:Pedido|Factura|Remito|Comprobante|General))?\s*:\s*\$?\s*([\d.,]+)",
        chunk,
        re.IGNORECASE,
    )
    total_pedido = _parse_monto_str(m_total.group(1)) if m_total else 0.0

    # Tomar la cabecera antes de Total Pedido para no capturar texto de renglones de artículos
    header_area = chunk[:m_total.end()] if m_total else chunk
    tabla_propia = chunk[m_total.end():] if m_total else chunk

    m_cod = re.search(r"C[óo]digo\s+(?:de\s+)?Cliente\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    codigo_cliente = _clean_field(m_cod.group(1)) if m_cod else ""

    m_cuit = re.search(r"CUIT\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    cuit = _clean_field(m_cuit.group(1)) if m_cuit else ""

    m_nombre = re.search(r"Nombre\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    nombre_raw = _clean_field(m_nombre.group(1)) if m_nombre else ""

    m_comercio = re.search(r"Comercio\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    comercio_raw = _clean_field(m_comercio.group(1)) if m_comercio else ""

    vino_de_dos_lineas = False
    if not nombre_raw and m_comercio:
        tail = header_area[m_comercio.end():]
        lines = tail.splitlines()
        for ln in lines[1:]:
            cand = ln.strip()
            if not cand:
                continue
            if ":" not in cand and not re.match(r"^(?:Provincia|Direcci[óo]n|Lista\s+precios|Tipo|CUIT|Total)\b", cand, re.IGNORECASE):
                nombre_raw = _clean_field(cand)
                vino_de_dos_lineas = True
            break

    m_prov = re.search(r"Provincia\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    provincia_raw = _clean_field(m_prov.group(1)) if m_prov else ""
    provincia = ""
    localidad = ""
    if provincia_raw:
        if " - " in provincia_raw:
            p_part, l_part = provincia_raw.split(" - ", 1)
            provincia = p_part.strip()
            localidad = l_part.strip()
        else:
            provincia = provincia_raw

    m_dir = re.search(r"Direcci[óo]n\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    direccion = _clean_field(m_dir.group(1)) if m_dir else ""
    direccion_completa = direccion
    if direccion and (localidad or provincia):
        dir_up = _norm_upper(direccion)
        extra_parts = []
        if localidad and _norm_upper(localidad) not in dir_up:
            extra_parts.append(localidad.title())
        if provincia and _norm_upper(provincia) not in dir_up:
            extra_parts.append(provincia.title())
        if extra_parts:
            direccion_completa = f"{direccion}, {', '.join(extra_parts)}"

    m_tipo = re.search(r"(?:^|\s)Tipo\s*:\s*([^\n\r]+)", header_area, re.IGNORECASE)
    tipo_comprobante = _clean_field(m_tipo.group(1)) if m_tipo else ""

    # Buscar teléfono del cliente excluyendo el pie de página de Sistemas Ceibo
    sin_footer = re.split(r"PDF\s+creado\s+por\s*:", chunk, maxsplit=1, flags=re.IGNORECASE)[0]
    m_tel = re.search(
        r"(?:Tel[ée]fono|Cel(?:ular)?|WhatsApp|Contacto)\s*:\s*([+\d][\d\s()-]{6,})",
        sin_footer,
        re.IGNORECASE,
    )
    telefono_pdf = m_tel.group(1).strip() if m_tel else ""

    # Normalizar quién es el comercio y quién es el titular
    if vino_de_dos_lineas:
        nombre_comercio = comercio_raw
        nombre_cliente = nombre_raw
    elif _looks_like_store(nombre_raw) and not _looks_like_store(comercio_raw):
        nombre_comercio = nombre_raw
        nombre_cliente = comercio_raw
    elif _looks_like_store(comercio_raw) and not _looks_like_store(nombre_raw):
        nombre_comercio = comercio_raw
        nombre_cliente = nombre_raw
    else:
        nombre_comercio = nombre_raw or comercio_raw
        nombre_cliente = comercio_raw if nombre_raw else ""

    # Detección automática de comprobante VISITA (no compró):
    # Cubre "10000 *******VISITA*******", palabra VISITA / SIN COMPRA, o cualquier comprobante en $0,00 con pedido/cliente
    tiene_palabra_visita = bool(
        re.search(r"\bVISITA\b|\*{2,}\s*VISITA\s*\*{2,}|\bSIN\s+COMPRA\b", sin_footer, re.IGNORECASE)
    )
    es_visita = bool(
        total_pedido <= 0.01
        and (tiene_palabra_visita or bool(numero_pedido or codigo_cliente or nombre_comercio or nombre_cliente))
    )

    # Clasificación según Tipo de comprobante en Sistemas Ceibo:
    # Tipo A = A Cuenta Corriente; Tipo C = Contado (Facturación); Tipo R = Remito (Contado)
    low_header = _norm_upper(header_area)
    tipo_u = _norm_upper(tipo_comprobante)
    if es_visita:
        modalidad_sugerida = "NO_COMPRO"
        etiqueta_tipo = "Visita sin compra"
    elif tipo_u == "A" or "CUENTA CORRIENTE" in low_header or "CTA. CTE" in low_header or "CTA CTE" in low_header:
        modalidad_sugerida = "CUENTA_CORRIENTE"
        etiqueta_tipo = "Tipo A (Cta. Cte.)"
    elif tipo_u == "R":
        modalidad_sugerida = "CONTADO"
        etiqueta_tipo = "Tipo R (Remito · Contado)"
    elif tipo_u == "C":
        modalidad_sugerida = "CONTADO"
        etiqueta_tipo = "Tipo C (Facturación · Contado)"
    else:
        modalidad_sugerida = "CONTADO"
        etiqueta_tipo = f"Tipo {tipo_u}" if tipo_u else "Contado"

    return {
        "numero_pedido": numero_pedido,
        "fecha_pdf": fecha_pdf,
        "codigo_cliente": codigo_cliente,
        "cuit": cuit,
        "nombre_raw": nombre_raw,
        "comercio_raw": comercio_raw,
        "nombre_comercio": nombre_comercio,
        "nombre_cliente": nombre_cliente,
        "provincia": provincia,
        "localidad": localidad,
        "direccion": direccion,
        "direccion_completa": direccion_completa,
        "telefono_pdf": telefono_pdf,
        "tipo_comprobante": tipo_comprobante,
        "etiqueta_tipo": etiqueta_tipo,
        "total_pedido": total_pedido,
        "es_visita": es_visita,
        "modalidad_sugerida": modalidad_sugerida,
    }


def parse_pedidos_text(text: str) -> List[Dict[str, Any]]:
    """
    Extrae 1 o múltiples pedidos desde un texto PDF (incluyendo reportes 'Listado de pedidos').
    """
    text = text or ""
    m_fecha_global = re.search(r"(?:Generado\s+el|Fecha\s*:?)\s*(\d{2}/\d{2}/\d{2,4})", text, re.IGNORECASE)
    fecha_global = m_fecha_global.group(1).strip() if m_fecha_global else ""

    matches = list(
        re.finditer(
            r"(?<!Total\s)\b(?:Pedido|Factura|Remito|Comprobante)\b\s*(?:N[°ºo.]?\s*[:#]?|[:#])?\s*(\d[\d-]*)",
            text,
            re.IGNORECASE,
        )
    )

    if len(matches) >= 2:
        orders: List[Dict[str, Any]] = []
        for idx, m in enumerate(matches):
            start = m.start()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            chunk = text[start:end]
            parsed = _parse_single_order_chunk(chunk, fecha_global=fecha_global)
            if (
                parsed.get("codigo_cliente")
                or parsed.get("nombre_comercio")
                or parsed.get("total_pedido", 0.0) > 0
                or parsed.get("es_visita")
            ):
                orders.append(parsed)
        if orders:
            return orders

    return [_parse_single_order_chunk(text, fecha_global=fecha_global)]


def parse_pedido_text(text: str) -> Dict[str, Any]:
    """Extrae los datos del primer pedido presente en el texto."""
    return parse_pedidos_text(text)[0]


def _extract_pdf_text(pdf_bytes: Optional[bytes] = None, pdf_path: Optional[str] = None) -> str:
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
    return full_text


def parse_pedidos_pdf(pdf_bytes: Optional[bytes] = None, pdf_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Lee un archivo PDF (individual o listado de varios clientes) y retorna la lista de pedidos."""
    return parse_pedidos_text(_extract_pdf_text(pdf_bytes=pdf_bytes, pdf_path=pdf_path))


def parse_pedido_pdf(pdf_bytes: Optional[bytes] = None, pdf_path: Optional[str] = None) -> Dict[str, Any]:
    """Lee un archivo PDF de pedido (desde bytes o ruta) y extrae el primer pedido."""
    return parse_pedidos_pdf(pdf_bytes=pdf_bytes, pdf_path=pdf_path)[0]
