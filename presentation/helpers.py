import flet as ft
import asyncio
import datetime
import os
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
    """Formatea montos en pesos conservando centavos exactos cuando existen."""
    val = round(float(valor or 0.0), 2)
    if abs(val - round(val)) > 0.001:
        return f"${val:,.2f}"
    return f"${val:,.0f}"


def format_num_input(valor: float, zero_as_empty: bool = True) -> str:
    """Formatea un monto numérico para TextField conservando los centavos exactos."""
    val = round(float(valor or 0.0), 2)
    if val <= 0:
        return "" if zero_as_empty else "0"
    if abs(val - round(val)) > 0.001:
        return f"{val:.2f}"
    return str(int(round(val)))


def parse_monto(raw: str, allow_zero: bool = False) -> float:
    """
    Parsea importes escritos con coma o punto decimal y separadores de miles,
    conservando exactamente 2 decimales (centavos).
    """
    cleaned = (raw or "").replace("$", "").replace(" ", "").strip()
    if not cleaned:
        raise ValueError("Monto vacío")
    if "." in cleaned and "," in cleaned:
        if cleaned.rfind(".") > cleaned.rfind(","):
            # Ej: 59,099.64
            cleaned = cleaned.replace(",", "")
        else:
            # Ej: 59.099,64
            cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        if cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    val = round(float(cleaned), 2)
    if val < 0 or (not allow_zero and val <= 0):
        raise ValueError("Monto fuera de rango")
    return val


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


def open_maps(
    page: ft.Page,
    ubicacion: str,
    nombre_comercio: str = "",
    latitud: float = None,
    longitud: float = None,
    mapa_url: str = "",
):
    from domain.route_optimizer import parse_coords_from_text, build_full_address

    if latitud is not None and longitud is not None:
        url = f"https://www.google.com/maps/search/?api=1&query={latitud},{longitud}"
        open_url(page, url)
        return

    url_directa = (mapa_url or "").strip()
    if url_directa.startswith("http"):
        open_url(page, url_directa)
        return

    coords = parse_coords_from_text(ubicacion or "")
    if coords is not None:
        url = f"https://www.google.com/maps/search/?api=1&query={coords[0]},{coords[1]}"
        open_url(page, url)
        return

    full_addr = build_full_address((ubicacion or "").strip())
    query_text = full_addr or (nombre_comercio or "").strip()
    if not query_text:
        show_snack(page, "Este cliente no tiene dirección cargada.", is_error=True)
        return
    url = f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(query_text)}"
    open_url(page, url)


def _flag_file_path(filename: str) -> str:
    from data.database import get_db_path
    return os.path.join(os.path.dirname(get_db_path()), filename)


def has_came_from_share_flag() -> bool:
    """Indica si el usuario llegó a la app compartiendo un PDF desde otra app."""
    try:
        return os.path.exists(_flag_file_path(".came_from_share"))
    except Exception:
        return False


def clear_came_from_share_flag():
    try:
        p = _flag_file_path(".came_from_share")
        if os.path.exists(p):
            os.remove(p)
    except Exception:
        pass


def trigger_return_to_sender_app():
    """
    Limpia banderas de compartir y solicita a MainActivity.kt devolver el foco
    a la app emisora (ej. Patagonia Preventa) ejecutando moveTaskToBack(true).
    """
    clear_came_from_share_flag()
    _set_ime_flag(False)

    async def _signal():
        try:
            await asyncio.sleep(0.35)
            p = _flag_file_path(".return_to_sender")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write("1")
        except Exception:
            pass

    try:
        asyncio.get_running_loop()
        asyncio.create_task(_signal())
    except RuntimeError:
        try:
            p = _flag_file_path(".return_to_sender")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write("1")
        except Exception:
            pass


def _set_ime_flag(active: bool):
    """Crea o elimina la bandera .ime_active para que MainActivity.kt sepa si había escritura activa."""
    try:
        from data.database import get_db_path
        flag_path = os.path.join(os.path.dirname(get_db_path()), ".ime_active")
        if active:
            os.makedirs(os.path.dirname(flag_path), exist_ok=True)
            with open(flag_path, "w", encoding="utf-8") as f:
                f.write("1")
        else:
            if os.path.exists(flag_path):
                os.remove(flag_path)
    except Exception:
        pass


def set_active_input(page: ft.Page, control):
    """
    Guarda la referencia del campo de texto activo para poder reenfocarlo
    cuando la app vuelva de segundo plano (ej. al regresar de WhatsApp).
    """
    _set_ime_flag(control is not None)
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


def unfocus_active_input(page: ft.Page):
    """
    Libera brevemente el FocusNode activo al salir de la app y garantiza que
    can_request_focus vuelva a True automáticamente si no llega resume rápido,
    evitando que el campo quede bloqueado sin responder en pantalla.
    """
    active = get_active_input(page)
    if active is None:
        return
    try:
        if getattr(active, "page", None) is not None:
            active.can_request_focus = False
            active.update()

            async def _safety_restore():
                await asyncio.sleep(0.45)
                try:
                    if getattr(active, "page", None) is not None and not getattr(active, "can_request_focus", True):
                        active.can_request_focus = True
                        active.read_only = False
                        active.update()
                except Exception:
                    pass

            try:
                asyncio.get_running_loop()
                asyncio.create_task(_safety_restore())
            except RuntimeError:
                active.can_request_focus = True
    except Exception:
        pass


def focus_input_async(page: ft.Page, control, force_reopen: bool = False):
    """
    Registra el campo activo y solicita el foco asíncrono en Flet 0.86.5.
    Si force_reopen=True, resetea brevemente can_request_focus y read_only para forzar la
    reapertura del teclado virtual en Android manteniendo el cursor al final.
    """
    if not page or not control:
        return
    set_active_input(page, control)

    async def _do_focus():
        if force_reopen:
            try:
                if getattr(control, "page", None) is not None:
                    control.can_request_focus = False
                    control.read_only = True
                    control.update()
                    await asyncio.sleep(0.06)
                    control.can_request_focus = True
                    control.read_only = False
                    val = str(getattr(control, "value", "") or "")
                    if hasattr(control, "selection"):
                        control.selection = ft.TextSelection(base_offset=len(val), extent_offset=len(val))
                    control.update()
            except Exception:
                try:
                    control.can_request_focus = True
                    control.read_only = False
                except Exception:
                    pass
            delays = (0.05, 0.20, 0.45)
        else:
            try:
                if getattr(control, "page", None) is not None and not getattr(control, "can_request_focus", True):
                    control.can_request_focus = True
                    control.update()
            except Exception:
                pass
            delays = (0.04, 0.22)

        for delay in delays:
            try:
                await asyncio.sleep(delay)
                if getattr(control, "page", None) is None:
                    continue
                if hasattr(control, "visible") and not control.visible:
                    continue
                await control.focus()
            except Exception:
                pass

    try:
        asyncio.get_running_loop()
        asyncio.create_task(_do_focus())
    except RuntimeError:
        pass

