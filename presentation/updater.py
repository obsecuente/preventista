import json
import os
import shutil
import threading
import urllib.request
import urllib.error
import flet as ft
from data.database import (
    get_db_path,
    export_db_to_json,
    import_db_from_json,
)
from presentation.client_form import show_client_form
from presentation.helpers import (
    copy_to_clipboard,
    format_num_input,
    open_url,
    parse_monto,
    set_active_input,
    show_snack,
)

APP_VERSION = "2.1.1"
APP_BUILD = 211
GITHUB_OWNER = "obsecuente"
GITHUB_REPO = "preventista"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
DIRECT_APK_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest/download/app-release.apk"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"


def _parse_version_tuple(tag: str):
    cleaned = (tag or "").strip().lstrip("vV")
    nums = []
    for part in cleaned.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def _is_tag_newer(tag_name: str) -> bool:
    major, minor, last = _parse_version_tuple(tag_name)
    cur_major, cur_minor, cur_patch = _parse_version_tuple(APP_VERSION)
    if (major, minor) != (cur_major, cur_minor):
        return (major, minor) > (cur_major, cur_minor)
    if last >= 100:
        return last > APP_BUILD
    return last > cur_patch


def fetch_latest_release_info(timeout: int = 6) -> dict:
    """Consulta la API pública de GitHub Releases para verificar actualizaciones."""
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"PreventistaApp/{APP_VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    tag_name = data.get("tag_name") or ""
    release_name = data.get("name") or tag_name or "Última Versión"
    published_at = (data.get("published_at") or "")[:10]
    body = (data.get("body") or "").strip()

    apk_url = DIRECT_APK_URL
    fallback_apk = ""
    for asset in data.get("assets", []):
        name = (asset.get("name") or "").lower()
        dl = asset.get("browser_download_url") or ""
        if not (name.endswith(".apk") and dl):
            continue
        if name.startswith("preventista-v"):
            apk_url = dl
            break
        if not fallback_apk:
            fallback_apk = dl
    else:
        if fallback_apk:
            apk_url = fallback_apk

    is_newer = False
    if tag_name and tag_name.lower() != "latest":
        is_newer = _is_tag_newer(tag_name)

    return {
        "ok": True,
        "tag_name": tag_name,
        "name": release_name,
        "published_at": published_at,
        "body": body,
        "apk_url": apk_url,
        "is_newer": is_newer,
    }


def build_system_view(page: ft.Page, viewmodel):
    ota_state = {"apk_url": DIRECT_APK_URL, "checking": False}
    txt_ota_status = ft.Text(
        f"Versión instalada: v{APP_VERSION} (Build #{APP_BUILD})\nTocá 'Buscar Actualización' para descargar directo sin LocalSend.",
        size=12,
        color=ft.Colors.BLUE_GREY_800,
    )
    btn_download_apk = ft.ElevatedButton(
        "Descargar e Instalar APK Directo",
        icon=ft.Icons.CLOUD_DOWNLOAD,
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
        on_click=lambda e: open_url(page, ota_state["apk_url"]),
    )

    tf_comision = ft.TextField(
        label="Porcentaje de Comisión (%)",
        value=str(viewmodel.porcentaje_comision),
        keyboard_type=ft.KeyboardType.NUMBER,
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_objetivo = ft.TextField(
        label="Objetivo Diario ($)",
        value=format_num_input(viewmodel.objetivo_diario, zero_as_empty=False),
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    txt_padron = ft.Text("", size=12, color=ft.Colors.GREY_700)

    def refresh():
        tf_comision.value = str(viewmodel.porcentaje_comision)
        tf_objetivo.value = format_num_input(viewmodel.objetivo_diario, zero_as_empty=False)
        maestros = viewmodel.repository.get_clientes_maestros()
        txt_padron.value = f"Total de comercios activos en padrón: {len(maestros)} clientes fijos."
        try:
            page.update()
        except Exception:
            pass

    def on_check_updates(e):
        if ota_state["checking"]:
            return
        ota_state["checking"] = True
        txt_ota_status.value = "Consultando GitHub Releases..."
        txt_ota_status.color = ft.Colors.BLUE_700
        page.update()

        def worker():
            try:
                info = fetch_latest_release_info()
                ota_state["apk_url"] = info["apk_url"]
                if info["is_newer"]:
                    txt_ota_status.value = (
                        f"Nueva versión disponible: {info['name']} ({info['published_at']})\n"
                        f"Tocá el botón verde abajo para actualizar encima SIN perder tus datos."
                    )
                    txt_ota_status.color = ft.Colors.GREEN_800
                else:
                    txt_ota_status.value = (
                        f"Último compilado en GitHub: {info['name']} ({info['published_at']})\n"
                        f"Podés re-descargar el APK directo cuando subas cambios."
                    )
                    txt_ota_status.color = ft.Colors.BLUE_900
            except urllib.error.HTTPError as ex:
                if ex.code == 404:
                    txt_ota_status.value = (
                        "Todavía no hay un GitHub Release publicado en el repositorio.\n"
                        "Hacé push a 'main' para que GitHub Actions compile y publique el primer APK directo."
                    )
                else:
                    txt_ota_status.value = f"Error al consultar GitHub (HTTP {ex.code})."
                txt_ota_status.color = ft.Colors.ORANGE_800
            except Exception:
                txt_ota_status.value = (
                    "Sin conexión a internet o GitHub no accesible ahora.\n"
                    "Tu app sigue funcionando 100% offline."
                )
                txt_ota_status.color = ft.Colors.GREY_700
            finally:
                ota_state["checking"] = False
                try:
                    page.update()
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def on_save_settings(e):
        try:
            porc = parse_monto(tf_comision.value or "", allow_zero=True)
            if porc > 100:
                raise ValueError()
        except ValueError:
            tf_comision.error = "Porcentaje inválido"
            page.update()
            return
        tf_comision.error = None

        try:
            obj = parse_monto(tf_objetivo.value or "")
        except ValueError:
            tf_objetivo.error = "Objetivo inválido"
            page.update()
            return
        tf_objetivo.error = None

        viewmodel.porcentaje_comision = porc
        viewmodel.objetivo_diario = obj
        show_snack(page, "Configuración guardada.")

    def on_export_backup(e):
        try:
            json_str = export_db_to_json()
            db_path = get_db_path()
            backup_path = db_path + ".backup"
            shutil.copy2(db_path, backup_path)

            json_file = os.path.join(os.path.dirname(db_path), "preventa_backup.json")
            with open(json_file, "w", encoding="utf-8") as f:
                f.write(json_str)

            # Intentar guardar copia adicional en Descargas de Android si existe y es escribible
            extra_msg = ""
            android_dl = "/storage/emulated/0/Download"
            if os.path.isdir(android_dl) and os.access(android_dl, os.W_OK):
                try:
                    dl_path = os.path.join(android_dl, "preventa_backup.json")
                    with open(dl_path, "w", encoding="utf-8") as f:
                        f.write(json_str)
                    extra_msg = f"\nTambién guardado en Descargas: {dl_path}"
                except Exception:
                    pass

            copy_to_clipboard(page, json_str, feedback="")
            dlg = ft.AlertDialog(
                title=ft.Text("Respaldo Copiado y Guardado", weight=ft.FontWeight.BOLD),
                content=ft.Text(
                    "Se copió TODO tu respaldo (clientes, ventas diarias y cuentas corrientes) al portapapeles.\n\n"
                    "Tip: Pegalo en un chat de WhatsApp contigo mismo para tenerlo 100% seguro en la nube."
                    + extra_msg
                ),
                actions=[ft.TextButton("Entendido", on_click=lambda ev: (page.pop_dialog(), page.update()))],
            )
            page.show_dialog(dlg)
            page.update()
        except Exception as ex:
            show_snack(page, f"Error al exportar respaldo: {ex}", is_error=True)

    def on_restore_backup(e):
        tf_json = ft.TextField(
            label="Pegá acá el código JSON de respaldo",
            multiline=True,
            min_lines=5,
            max_lines=8,
            on_focus=lambda ev: set_active_input(page, ev.control),
        )

        def confirmar_restore(ev):
            raw = (tf_json.value or "").strip()
            if not raw:
                tf_json.error = "Pegá el texto JSON primero"
                page.update()
                return
            try:
                counts = import_db_from_json(raw)
                page.pop_dialog()
                viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual)
                refresh()
                show_snack(
                    page,
                    f"Restaurado: {counts['clientes']} clientes, {counts['ventas_diarias']} ventas, {counts['movimientos_cc']} mov. CC."
                )
            except Exception as ex:
                tf_json.error = f"JSON inválido: {ex}"
                page.update()

        dlg = ft.AlertDialog(
            title=ft.Text("Restaurar Respaldo", weight=ft.FontWeight.BOLD),
            content=ft.Container(
                width=350,
                content=ft.Column([
                    ft.Row([
                        ft.Icon(ft.Icons.WARNING_AMBER, color=ft.Colors.ORANGE_800, size=18),
                        ft.Text(
                            "Esto reemplazará los datos actuales del teléfono con los del respaldo pegado.",
                            size=12,
                            color=ft.Colors.ORANGE_900,
                            expand=True,
                        ),
                    ], spacing=6),
                    tf_json,
                ], tight=True, spacing=8),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (set_active_input(page, None), page.pop_dialog(), page.update())),
                ft.ElevatedButton("Restaurar Ahora", on_click=confirmar_restore, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    ota_card = ft.Container(
        bgcolor=ft.Colors.BLUE_50,
        border=ft.Border.all(1, ft.Colors.BLUE_200),
        border_radius=12,
        padding=14,
        content=ft.Column([
            ft.Row([
                ft.Icon(ft.Icons.CLOUD_DOWNLOAD, color=ft.Colors.BLUE_800),
                ft.Text("Actualización Directa (Adiós LocalSend)", weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.BLUE_900),
            ], spacing=8),
            txt_ota_status,
            ft.Row([
                ft.OutlinedButton("Buscar Actualización", icon=ft.Icons.REFRESH, on_click=on_check_updates),
                ft.TextButton("Ver Releases", on_click=lambda e: open_url(page, RELEASES_PAGE_URL)),
            ], wrap=True, spacing=6),
            btn_download_apk,
        ], spacing=8),
    )

    backup_card = ft.Container(
        bgcolor=ft.Colors.WHITE,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        border_radius=12,
        padding=14,
        content=ft.Column([
            ft.Row([
                ft.Icon(ft.Icons.BACKUP, color=ft.Colors.GREEN_700),
                ft.Text("Copia de Seguridad Blindada", weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.BLUE_GREY_900),
            ], spacing=8),
            ft.Text(
                "Exportá toda tu base de datos en un clic y guardala en tu WhatsApp para no perder nunca clientes, ventas ni cuentas corrientes.",
                size=12,
                color=ft.Colors.GREY_700,
            ),
            ft.Row([
                ft.ElevatedButton(
                    "Copiar Respaldo JSON",
                    icon=ft.Icons.CONTENT_COPY,
                    bgcolor=ft.Colors.GREEN_700,
                    color=ft.Colors.WHITE,
                    on_click=on_export_backup,
                ),
                ft.OutlinedButton(
                    "Restaurar JSON",
                    icon=ft.Icons.RESTORE,
                    on_click=on_restore_backup,
                ),
            ], wrap=True, spacing=8),
        ], spacing=8),
    )

    settings_card = ft.Container(
        bgcolor=ft.Colors.WHITE,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        border_radius=12,
        padding=14,
        content=ft.Column([
            ft.Row([
                ft.Icon(ft.Icons.SETTINGS, color=ft.Colors.BLUE_800),
                ft.Text("Reglas de Negocio y Padrón", weight=ft.FontWeight.BOLD, size=15),
            ], spacing=8),
            tf_comision,
            tf_objetivo,
            ft.ElevatedButton(
                "Guardar Configuración",
                bgcolor=ft.Colors.BLUE_700,
                color=ft.Colors.WHITE,
                on_click=on_save_settings,
            ),
            ft.Divider(height=6),
            txt_padron,
            ft.OutlinedButton(
                "+ Agregar Nuevo Cliente al Padrón",
                icon=ft.Icons.PERSON_ADD,
                on_click=lambda e: show_client_form(
                    page,
                    viewmodel.repository,
                    default_dia=viewmodel.dia_actual,
                    on_saved=lambda: (viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual), refresh()),
                ),
            ),
        ], spacing=8),
    )

    root = ft.ListView(
        expand=True,
        spacing=12,
        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
        controls=[ota_card, backup_card, settings_card],
    )
    refresh()
    return root, refresh
