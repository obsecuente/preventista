import flet as ft
from domain.models import Cliente
from data.client_repository import ClientRepository
from presentation.helpers import set_active_input, DIAS_SEMANA, show_snack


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

    _track = lambda e: set_active_input(page, e.control) if page else None

    tf_comercio = ft.TextField(label="Nombre del Comercio *", value=cliente.nombre_comercio or "", on_focus=_track, dense=True)
    tf_nombre = ft.TextField(label="Nombre del Cliente / Encargado", value=cliente.nombre_cliente or "", on_focus=_track, dense=True)
    tf_telefono = ft.TextField(
        label="Teléfono / WhatsApp (ej: 2994123456)",
        value=cliente.telefono or "",
        keyboard_type=ft.KeyboardType.PHONE,
        prefix_icon=ft.Icons.PHONE,
        on_focus=_track,
        dense=True
    )
    tf_codigo = ft.TextField(label="Código Cliente", value=cliente.codigo_cliente or "", on_focus=_track, dense=True)
    tf_ubicacion = ft.TextField(label="Dirección / Ubicación", value=cliente.ubicacion or "", prefix_icon=ft.Icons.LOCATION_ON, on_focus=_track, dense=True)

    tf_apertura = ft.TextField(label="Apertura", value=cliente.hora_apertura or "", hint_text="08:00", expand=True, on_focus=_track, dense=True)
    tf_cierre = ft.TextField(label="Cierre", value=cliente.hora_cierre or "", hint_text="20:00", expand=True, on_focus=_track, dense=True)

    tf_notas = ft.TextField(
        label="Notas del Vendedor (horarios, envases, preferencias)",
        value=cliente.notas or "",
        multiline=True,
        min_lines=2,
        max_lines=3,
        on_focus=_track,
        dense=True
    )

    dd_dia = ft.Dropdown(
        label="Día de Ruta Fija",
        value=cliente.dia_semana if cliente.dia_semana in DIAS_SEMANA else "LUNES",
        options=[ft.dropdown.Option(d) for d in DIAS_SEMANA]
    )

    sw_cc = ft.Switch(label="Habilitar Cuenta Corriente", value=bool(cliente.cuenta_corriente))
    saldo_inicial_val = float(cliente.saldo_deudor or 0.0)
    tf_saldo = ft.TextField(
        label="Saldo Deudor ($)",
        value=str(int(saldo_inicial_val)) if saldo_inicial_val > 0 else "0",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        on_focus=_track,
        dense=True
    )

    def close_dlg(e):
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
            saldo_nuevo = float((tf_saldo.value or "0").replace(",", ".").strip() or 0.0)
            if saldo_nuevo < 0:
                raise ValueError()
        except ValueError:
            tf_saldo.error = "Saldo inválido"
            page.update()
            return
        tf_saldo.error = None

        cliente.nombre_comercio = comercio
        cliente.nombre_cliente = (tf_nombre.value or "").strip()
        cliente.telefono = (tf_telefono.value or "").strip()
        cliente.codigo_cliente = (tf_codigo.value or "").strip()
        cliente.ubicacion = (tf_ubicacion.value or "").strip()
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

        page.pop_dialog()
        page.update()
        show_snack(page, f"Cliente '{comercio}' guardado.")
        if on_saved:
            on_saved()

    dialog = ft.AlertDialog(
        title=ft.Text("Editar Cliente" if is_editing else "Nuevo Cliente", weight=ft.FontWeight.BOLD),
        content=ft.Container(
            width=360,
            content=ft.Column([
                tf_comercio,
                tf_nombre,
                tf_telefono,
                tf_ubicacion,
                ft.Row([tf_apertura, tf_cierre], spacing=8),
                tf_codigo,
                dd_dia,
                tf_notas,
                ft.Divider(height=6),
                sw_cc,
                tf_saldo,
            ], tight=True, scroll=ft.ScrollMode.AUTO, spacing=8)
        ),
        actions=[
            ft.TextButton("Cancelar", on_click=close_dlg),
            ft.ElevatedButton("Guardar", on_click=save_cliente, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE)
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    page.show_dialog(dialog)
    page.update()
