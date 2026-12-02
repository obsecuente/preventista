import flet as ft
from domain.models import Cliente
from domain.route_optimizer import parse_coords_from_text
from data.client_repository import ClientRepository
from presentation.helpers import set_active_input, DIAS_SEMANA, show_snack, format_num_input, parse_monto

# Borrador persistente en memoria para que no se pierda un alta si el usuario sale a buscar datos
_NEW_CLIENT_DRAFT: dict = {}


def show_client_form(
    page: ft.Page,
    repository: ClientRepository,
    cliente: Cliente = None,
    default_dia: str = "LUNES",
    on_saved=None
):
    is_editing = cliente.id is not None if cliente else False
    if not cliente:
        cliente = Cliente(
            id=None,
            dia_semana=default_dia,
            codigo_cliente="",
            nombre_cliente="",
            nombre_comercio="",
            ubicacion="",
            hora_apertura="",
            hora_cierre="",
            cuenta_corriente=0,
            saldo_deudor=0.0,
            estado_visita="PENDIENTE",
            importe_venta=0.0,
            sort_position=0.0,
            sincronizado=0,
            ultima_modificacion="",
            telefono="",
            notas=""
        )

    use_draft = not is_editing and bool(_NEW_CLIENT_DRAFT)

    def _val(key: str, fallback: str) -> str:
        if not is_editing and key in _NEW_CLIENT_DRAFT:
            return str(_NEW_CLIENT_DRAFT[key])
        return fallback

    _track = lambda e: set_active_input(page, e.control) if page else None

    tf_comercio = ft.TextField(label="Nombre del Comercio *", value=_val("comercio", cliente.nombre_comercio or ""), on_focus=_track, dense=True)
    tf_nombre = ft.TextField(label="Nombre del Cliente / Encargado", value=_val("nombre", cliente.nombre_cliente or ""), on_focus=_track, dense=True)
    tf_telefono = ft.TextField(
        label="Teléfono / WhatsApp (ej: 2994123456)",
        value=_val("telefono", cliente.telefono or ""),
        keyboard_type=ft.KeyboardType.PHONE,
        prefix_icon=ft.Icons.PHONE,
        on_focus=_track,
        dense=True
    )
    tf_codigo = ft.TextField(label="Código Cliente", value=_val("codigo", cliente.codigo_cliente or ""), expand=True, on_focus=_track, dense=True)
    tf_cuit = ft.TextField(label="CUIT / Condición", value=_val("cuit", cliente.cuit or ""), expand=True, on_focus=_track, dense=True)
    tf_ubicacion = ft.TextField(label="Dirección / Localidad", value=_val("ubicacion", cliente.ubicacion or ""), prefix_icon=ft.Icons.LOCATION_ON, on_focus=_track, dense=True)
    coords_str = f"{cliente.latitud},{cliente.longitud}" if (cliente.latitud is not None and cliente.longitud is not None) else ""
    tf_mapa_url = ft.TextField(
        label="Link Mapa WhatsApp o GPS (lat, lon)",
        value=_val("mapa_url", cliente.mapa_url or coords_str),
        hint_text="Pegá el link de ubicación o lat, lon",
        prefix_icon=ft.Icons.MY_LOCATION if hasattr(ft.Icons, "MY_LOCATION") else ft.Icons.LOCATION_SEARCHING,
        on_focus=_track,
        dense=True,
    )

    tf_apertura = ft.TextField(label="Apertura", value=_val("apertura", cliente.hora_apertura or ""), hint_text="08:00", expand=True, on_focus=_track, dense=True)
    tf_cierre = ft.TextField(label="Cierre", value=_val("cierre", cliente.hora_cierre or ""), hint_text="20:00", expand=True, on_focus=_track, dense=True)

    tf_notas = ft.TextField(
        label="Notas del Vendedor (horarios, envases, preferencias)",
        value=_val("notas", cliente.notas or ""),
        multiline=True,
        min_lines=2,
        max_lines=3,
        on_focus=_track,
        dense=True
    )

    dia_inicial = _val("dia", cliente.dia_semana if cliente.dia_semana in DIAS_SEMANA else "LUNES")
    dd_dia = ft.Dropdown(
        label="Día de Ruta Fija",
        value=dia_inicial if dia_inicial in DIAS_SEMANA else "LUNES",
        options=[ft.dropdown.Option(d) for d in DIAS_SEMANA]
    )

    cc_inicial = bool(_NEW_CLIENT_DRAFT.get("cc", cliente.cuenta_corriente)) if not is_editing else bool(cliente.cuenta_corriente)
    sw_cc = ft.Switch(label="Habilitar Cuenta Corriente", value=cc_inicial)
    saldo_inicial_val = float(cliente.saldo_deudor or 0.0)
    tf_saldo = ft.TextField(
        label="Saldo Deudor ($)",
        value=_val("saldo", format_num_input(saldo_inicial_val, zero_as_empty=False)),
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        on_focus=_track,
        dense=True
    )

    banner_draft = ft.Container(
        visible=use_draft,
        bgcolor=ft.Colors.BLUE_50,
        border=ft.Border.all(1, ft.Colors.BLUE_200),
        border_radius=8,
        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
        content=ft.Text(
            "Borrador recuperado: seguí editando donde dejaste.",
            size=11,
            color=ft.Colors.BLUE_900,
            weight=ft.FontWeight.W_600,
        ),
    )

    def _sync_draft(e=None):
        if is_editing:
            return
        _NEW_CLIENT_DRAFT.update({
            "comercio": tf_comercio.value or "",
            "nombre": tf_nombre.value or "",
            "telefono": tf_telefono.value or "",
            "codigo": tf_codigo.value or "",
            "cuit": tf_cuit.value or "",
            "ubicacion": tf_ubicacion.value or "",
            "mapa_url": tf_mapa_url.value or "",
            "apertura": tf_apertura.value or "",
            "cierre": tf_cierre.value or "",
            "notas": tf_notas.value or "",
            "dia": dd_dia.value or default_dia,
            "cc": bool(sw_cc.value),
            "saldo": tf_saldo.value or "0",
        })

    if not is_editing:
        for tf in (tf_comercio, tf_nombre, tf_telefono, tf_codigo, tf_cuit, tf_ubicacion, tf_mapa_url, tf_apertura, tf_cierre, tf_notas, tf_saldo):
            tf.on_change = _sync_draft
        dd_dia.on_select = _sync_draft
        sw_cc.on_change = _sync_draft

    def clear_draft(e):
        _NEW_CLIENT_DRAFT.clear()
        for tf in (tf_comercio, tf_nombre, tf_telefono, tf_codigo, tf_cuit, tf_ubicacion, tf_mapa_url, tf_apertura, tf_cierre, tf_notas):
            tf.value = ""
            tf.error = None
        tf_saldo.value = "0"
        tf_saldo.error = None
        sw_cc.value = False
        dd_dia.value = default_dia if default_dia in DIAS_SEMANA else "LUNES"
        banner_draft.visible = False
        page.update()

    def close_dlg(e):
        set_active_input(page, None)
        page.pop_dialog()
        page.update()

    def save_cliente(e):
        comercio = (tf_comercio.value or "").strip()
        if not comercio:
            tf_comercio.error = "Ingresá el nombre del comercio"
            page.update()
            return
        tf_comercio.error = None

        try:
            saldo_nuevo = parse_monto(tf_saldo.value or "0", allow_zero=True)
        except ValueError:
            tf_saldo.error = "Saldo inválido"
            page.update()
            return
        tf_saldo.error = None

        cliente.nombre_comercio = comercio
        cliente.nombre_cliente = (tf_nombre.value or "").strip()
        cliente.telefono = (tf_telefono.value or "").strip()
        cliente.codigo_cliente = (tf_codigo.value or "").strip()
        cliente.cuit = (tf_cuit.value or "").strip()
        cliente.ubicacion = (tf_ubicacion.value or "").strip()
        mapa_val = (tf_mapa_url.value or "").strip()
        cliente.mapa_url = mapa_val if mapa_val.startswith("http") else (cliente.mapa_url or "")
        coords = parse_coords_from_text(mapa_val) or parse_coords_from_text(cliente.ubicacion)
        if coords:
            cliente.latitud, cliente.longitud = coords
        elif not mapa_val:
            cliente.latitud, cliente.longitud = None, None
        cliente.hora_apertura = (tf_apertura.value or "").strip()
        cliente.hora_cierre = (tf_cierre.value or "").strip()
        cliente.notas = (tf_notas.value or "").strip()
        cliente.dia_semana = dd_dia.value or default_dia
        cliente.cuenta_corriente = 1 if (sw_cc.value or saldo_nuevo > 0) else 0
        cliente.saldo_deudor = saldo_nuevo

        if is_editing:
            repository.update_full_cliente(cliente)
        else:
            repository.insertar_cliente(cliente)
            _NEW_CLIENT_DRAFT.clear()

        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        show_snack(page, f"Cliente '{comercio}' guardado.")
        if on_saved:
            on_saved()

    actions = []
    if not is_editing:
        actions.append(ft.TextButton("Limpiar", on_click=clear_draft))
    actions.extend([
        ft.TextButton("Cancelar", on_click=close_dlg),
        ft.ElevatedButton("Guardar", on_click=save_cliente, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
    ])

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text("Editar Cliente" if is_editing else "Nuevo Cliente", weight=ft.FontWeight.BOLD),
        content=ft.Container(
            width=360,
            content=ft.Column([
                banner_draft,
                tf_comercio,
                tf_nombre,
                tf_telefono,
                tf_ubicacion,
                tf_mapa_url,
                ft.Row([tf_apertura, tf_cierre], spacing=8),
                ft.Row([tf_codigo, tf_cuit], spacing=8),
                dd_dia,
                tf_notas,
                ft.Divider(height=6),
                sw_cc,
                tf_saldo,
            ], tight=True, scroll=ft.ScrollMode.AUTO, spacing=8)
        ),
        actions=actions,
        actions_alignment=ft.MainAxisAlignment.END,
    )

    page.show_dialog(dialog)
    page.update()
