import flet as ft
import asyncio
import datetime
import re
import urllib.parse

DIAS_SEMANA = ["LUNES", "MARTES", "MIERCOLES", "JUEVES", "VIERNES", "SABADO"]
DIAS_CORTOS = {
    "LUNES": "LUN",
    "MARTES": "MAR",
    "MIERCOLES": "MIE",
    "JUEVES": "JUE",
    "VIERNES": "VIE",
    "SABADO": "SAB",
}


def get_dia_hoy() -> str:
    """Devuelve el día hábil actual (LUNES..SABADO; si es domingo devuelve LUNES)."""
    idx = datetime.date.today().weekday()
    if 0 <= idx < len(DIAS_SEMANA):
        return DIAS_SEMANA[idx]
    return "LUNES"


def format_ars(valor: float) -> str:
    """Formatea montos en pesos sin decimales innecesarios."""
    return f"${float(valor or 0.0):,.0f}"


def show_snack(page: ft.Page, message: str, is_error: bool = False):
    """Muestra un SnackBar compatible con Flet 0.86.5."""
    if not page:
        return
    try:
        sb = ft.SnackBar(
            content=ft.Text(message, color=ft.Colors.WHITE, weight=ft.FontWeight.W_500),
            bgcolor=ft.Colors.RED_700 if is_error else ft.Colors.GREEN_700,
        )
        page.show_dialog(sb)
        page.update()
    except Exception:
        pass


def open_url(page: ft.Page, url: str):
    """Abre una URL externa usando launch_url asíncrono de Flet 0.86.5."""
    if not page or not url:
        return
    try:
        asyncio.create_task(page.launch_url(url))
    except Exception:
        pass


def copy_to_clipboard(page: ft.Page, text: str, feedback: str = "Copiado al portapapeles"):
    """Copia texto al portapapeles en Flet 0.86.5."""
    if not page:
        return
    try:
        asyncio.create_task(page.clipboard.set(text))
        if feedback:
            show_snack(page, feedback)
    except Exception as ex:
        show_snack(page, f"No se pudo copiar: {ex}", is_error=True)


def normalize_phone_ar(telefono: str) -> str:
    digits = re.sub(r"\D", "", telefono or "")
    if not digits:
        return ""
    if digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and not digits.startswith("54"):
        digits = "549" + digits
    return digits


def open_whatsapp(page: ft.Page, telefono: str = "", texto: str = ""):
    digits = normalize_phone_ar(telefono)
    query = f"?text={urllib.parse.quote(texto)}" if texto else ""
    if digits:
        url = f"https://wa.me/{digits}{query}"
    elif texto:
        url = f"https://wa.me/{query}"
    else:
        show_snack(page, "Este cliente no tiene teléfono cargado. Editalo para agregarlo.", is_error=True)
        return
    open_url(page, url)


def open_maps(page: ft.Page, ubicacion: str, nombre_comercio: str = ""):
    query_text = (ubicacion or "").strip() or (nombre_comercio or "").strip()
    if not query_text:
        show_snack(page, "Este cliente no tiene dirección cargada.", is_error=True)
        return
    url = f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(query_text)}"
    open_url(page, url)


def set_active_input(page: ft.Page, control):
    """
    Guarda la referencia del campo de texto activo para poder reenfocarlo
    cuando la app vuelva de segundo plano (ej. al regresar de WhatsApp).
    """
    if not page:
        return
    try:
        if hasattr(page, "session") and page.session:
            if hasattr(page.session, "store"):
                page.session.store.set("active_input", control)
                return
            elif hasattr(page.session, "set"):
                page.session.set("active_input", control)
                return
    except Exception:
        pass

    try:
        if not isinstance(getattr(page, "data", None), dict):
            page.data = {}
        page.data["active_input"] = control
    except Exception:
        pass


def get_active_input(page: ft.Page):
    """Recupera el campo de texto activo previamente guardado."""
    if not page:
        return None
    try:
        if hasattr(page, "session") and page.session:
            if hasattr(page.session, "store"):
                return page.session.store.get("active_input")
            elif hasattr(page.session, "get"):
                return page.session.get("active_input")
    except Exception:
        pass

    try:
        if isinstance(getattr(page, "data", None), dict):
            return page.data.get("active_input")
    except Exception:
        pass

    return None
