import asyncio
import glob
import os
import flet as ft
from data.database import get_db_path
from domain.calculations import (
    calcular_progreso_barra,
    calcular_neto_sin_iva,
    calcular_ganancia_neta,
    calcular_efectividad_ruta,
    calcular_restante_objetivo,
)
from domain.models import Cliente
from domain.pdf_parser import parse_pedido_pdf
from presentation.client_card import ClientCard
from presentation.client_form import show_client_form
from presentation.cc_view import open_cobro_dialog
from presentation.helpers import (
    DIAS_SEMANA,
    DIAS_CORTOS,
    get_dia_hoy,
    set_active_input,
    format_ars,
    format_num_input,
    parse_monto,
    show_snack,
)


FILTROS = [
    ("TODOS", "Todos"),
    ("PENDIENTES", "Pendientes"),
    ("COMPRARON", "Compraron"),
    ("NO_COMPRARON", "No compraron"),
    ("DEUDORES", "Con deuda"),
]


def open_fuera_de_ruta_dialog(page: ft.Page, viewmodel, cliente_preseleccionado: Cliente = None, on_done=None):
    """Modal rápido para sumar un pedido de un cliente de otro día al día actual."""
    dia_destino = viewmodel.dia_actual
    selected = {"cliente": cliente_preseleccionado}

    txt_seleccionado = ft.Text(
        f"{cliente_preseleccionado.nombre_comercio} (Ruta habitual: {cliente_preseleccionado.dia_semana})"
        if cliente_preseleccionado
        else "Ningún cliente seleccionado todavía",
        weight=ft.FontWeight.BOLD,
        size=13,
        color=ft.Colors.INDIGO_900 if cliente_preseleccionado else ft.Colors.GREY_600,
    )

    tf_search = ft.TextField(
        label="Buscar cliente de otro día...",
        prefix_icon=ft.Icons.SEARCH,
        dense=True,
        visible=(cliente_preseleccionado is None),
        autofocus=(cliente_preseleccionado is None),
        on_focus=lambda e: set_active_input(page, e.control),
    )
    lv_clientes = ft.ListView(
        height=170,
        spacing=4,
        visible=(cliente_preseleccionado is None),
    )

    tf_importe = ft.TextField(
        label="Importe del Pedido ($)",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        dense=True,
        autofocus=(cliente_preseleccionado is not None),
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_entregado = ft.TextField(
        label="¿Cuánto entregó hoy? ($)",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        dense=True,
        visible=False,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    rg_modalidad = ft.RadioGroup(
        value="CONTADO",
        content=ft.Row([
            ft.Radio(value="CONTADO", label="Contado"),
            ft.Radio(value="CUENTA_CORRIENTE", label="Fiado CC"),
            ft.Radio(value="PARCIAL", label="Parcial"),
        ], wrap=True, spacing=4),
    )

    def on_mod_change(e):
        tf_entregado.visible = rg_modalidad.value == "PARCIAL"
        page.update()

    rg_modalidad.on_change = on_mod_change

    btn_cambiar = ft.TextButton(
        "Cambiar cliente",
        visible=(cliente_preseleccionado is not None),
    )

    def seleccionar_cliente(c: Cliente):
        selected["cliente"] = c
        txt_seleccionado.value = f"{c.nombre_comercio} (Ruta habitual: {c.dia_semana})"
        txt_seleccionado.color = ft.Colors.INDIGO_900
        tf_search.visible = False
        lv_clientes.visible = False
        btn_cambiar.visible = True
        page.update()

    def volver_a_buscar(e):
        selected["cliente"] = None
        txt_seleccionado.value = "Elegí un cliente de la lista"
        txt_seleccionado.color = ft.Colors.GREY_600
        tf_search.visible = True
        lv_clientes.visible = True
        btn_cambiar.visible = False
        render_otros(tf_search.value or "")
        page.update()

    btn_cambiar.on_click = volver_a_buscar

    def render_otros(q: str = ""):
        lv_clientes.controls.clear()
        candidatos = viewmodel.get_clientes_otros_dias(dia_destino, q)
        if not candidatos:
            lv_clientes.controls.append(ft.Text("No se encontraron clientes en otros días.", size=12, color=ft.Colors.GREY_600))
        else:
            for c in candidatos[:30]:
                deuda_txt = f" · Deuda: {format_ars(c.saldo_deudor)}" if (c.saldo_deudor or 0.0) > 0 else ""
                lv_clientes.controls.append(
                    ft.ListTile(
                        dense=True,
                        title=ft.Text(c.nombre_comercio, weight=ft.FontWeight.BOLD, size=13),
                        subtitle=ft.Text(f"Ruta {c.dia_semana} · {c.nombre_cliente or 'Sin encargado'}{deuda_txt}", size=11),
                        on_click=lambda ev, cl=c: seleccionar_cliente(cl),
                    )
                )
        try:
            lv_clientes.update()
        except Exception:
            pass

    tf_search.on_change = lambda e: render_otros(tf_search.value or "")
    if cliente_preseleccionado is None:
        render_otros()

    def confirmar(e):
        if selected["cliente"] is None:
            show_snack(page, "Seleccioná primero el cliente que te hizo el pedido.", is_error=True)
            return

        try:
            importe = parse_monto(tf_importe.value or "")
        except ValueError:
            tf_importe.error = "Ingresá un importe válido"
            page.update()
            return
        tf_importe.error = None

        modalidad = rg_modalidad.value or "CONTADO"
        entregado = 0.0
        if modalidad == "PARCIAL":
            try:
                entregado = parse_monto(tf_entregado.value or "0", allow_zero=True)
                if entregado < 0 or entregado >= importe:
                    tf_entregado.error = "Debe ser menor al total"
                    page.update()
                    return
            except ValueError:
                tf_entregado.error = "Monto inválido"
                page.update()
                return
            tf_entregado.error = None

        cl = selected["cliente"]
        viewmodel.registrar_pedido_fuera_de_ruta(
            cliente_origen_id=cl.id,
            dia_destino=dia_destino,
            importe_total=importe,
            modalidad_pago=modalidad,
            monto_entregado=entregado,
        )
        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        show_snack(page, f"Pedido de {cl.nombre_comercio} sumado a {dia_destino} ({format_ars(importe)}).")
        if on_done:
            on_done()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.BOLT, color=ft.Colors.INDIGO_700, size=20),
            ft.Text(f"Pedido Fuera de Ruta -> {dia_destino}", weight=ft.FontWeight.BOLD, size=15),
        ], spacing=6),
        content=ft.Container(
            width=360,
            content=ft.Column([
                ft.Container(
                    bgcolor=ft.Colors.INDIGO_50,
                    border=ft.Border.all(1, ft.Colors.INDIGO_200),
                    border_radius=8,
                    padding=8,
                    content=ft.Row([
                        ft.Column([txt_seleccionado], expand=True),
                        btn_cambiar,
                    ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ),
                tf_search,
                lv_clientes,
                ft.Divider(height=4),
                tf_importe,
                rg_modalidad,
                tf_entregado,
            ], tight=True, scroll=ft.ScrollMode.AUTO, spacing=8),
        ),
        actions=[
            ft.TextButton("Cancelar", on_click=lambda e: (page.pop_dialog(), page.update())),
            ft.ElevatedButton(
                f"Sumar a {dia_destino}",
                icon=ft.Icons.BOLT,
                bgcolor=ft.Colors.INDIGO_700,
                color=ft.Colors.WHITE,
                on_click=confirmar,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.show_dialog(dlg)
    page.update()


def open_pdf_confirm_dialog(page: ft.Page, viewmodel, datos_pdf: dict, queue: list = None):
    """Muestra los datos extraídos del PDF de pedido para confirmar y cargar en 1 toque."""
    queue = queue or []
    initial_match = viewmodel.buscar_cliente_desde_pdf(datos_pdf)
    selected_match = {"cliente": initial_match}
    dia_hoy = viewmodel.dia_actual
    dia_inicial = (
        initial_match.dia_semana
        if initial_match is not None and initial_match.dia_semana in DIAS_SEMANA
        else (dia_hoy if dia_hoy in DIAS_SEMANA else "LUNES")
    )

    banner_icon = ft.Icon(ft.Icons.CHECK_CIRCLE, size=18)
    banner_txt = ft.Text(size=12, weight=ft.FontWeight.W_600, expand=True)
    btn_cambiar_vinculo = ft.TextButton("Cambiar cliente")
    banner_container = ft.Container(
        border_radius=8,
        padding=8,
        content=ft.Column([
            ft.Row([banner_icon, banner_txt], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
            ft.Row([btn_cambiar_vinculo], alignment=ft.MainAxisAlignment.END),
        ], tight=True, spacing=2),
    )

    numero_ped = (datos_pdf.get("numero_pedido") or "").strip()
    dup = viewmodel.buscar_pedido_duplicado(numero_ped)
    banner_dup = ft.Container(
        visible=(dup is not None),
        bgcolor=ft.Colors.ORANGE_50,
        border=ft.Border.all(1, ft.Colors.ORANGE_400),
        border_radius=8,
        padding=8,
        content=ft.Row([
            ft.Icon(ft.Icons.WARNING_AMBER, color=ft.Colors.ORANGE_800, size=18),
            ft.Text(
                f"Atención: El Pedido #{numero_ped} ya fue cargado el {dup['fecha']} en {dup['nombre_comercio']} ({format_ars(dup['importe_total'])})."
                if dup else "",
                size=11,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.ORANGE_900,
                expand=True,
            ),
        ], spacing=6),
    )

    encabezado_pdf = []
    if datos_pdf.get("numero_pedido"):
        encabezado_pdf.append(f"Pedido #{datos_pdf['numero_pedido']}")
    if datos_pdf.get("fecha_pdf"):
        encabezado_pdf.append(datos_pdf["fecha_pdf"])
    if datos_pdf.get("tipo_comprobante"):
        encabezado_pdf.append(f"Tipo: {datos_pdf['tipo_comprobante']}")
    info_pdf_line = " · ".join(encabezado_pdf) if encabezado_pdf else "Comprobante PDF leído"

    tf_comercio = ft.TextField(
        label="Comercio *",
        value=(initial_match.nombre_comercio if initial_match else datos_pdf.get("nombre_comercio") or ""),
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_nombre = ft.TextField(
        label="Titular / Cliente",
        value=(initial_match.nombre_cliente if initial_match and initial_match.nombre_cliente else datos_pdf.get("nombre_cliente") or ""),
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_codigo = ft.TextField(
        label="Código Cliente",
        value=datos_pdf.get("codigo_cliente") or (initial_match.codigo_cliente if initial_match else ""),
        dense=True,
        expand=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_direccion = ft.TextField(
        label="Dirección",
        value=datos_pdf.get("direccion") or (initial_match.ubicacion if initial_match else ""),
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    dd_dia = ft.Dropdown(
        label="Día a Cargar",
        value=dia_inicial,
        options=[ft.dropdown.Option(d) for d in DIAS_SEMANA],
        expand=True,
    )
    tf_importe = ft.TextField(
        label="Importe Total ($)",
        value=format_num_input(datos_pdf.get("total_pedido", 0.0)),
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_entregado = ft.TextField(
        label="¿Cuánto entregó hoy? ($)",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        dense=True,
        visible=False,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    rg_modalidad = ft.RadioGroup(
        value=datos_pdf.get("modalidad_sugerida", "CONTADO"),
        content=ft.Row([
            ft.Radio(value="CONTADO", label="Contado"),
            ft.Radio(value="CUENTA_CORRIENTE", label="Fiado CC"),
            ft.Radio(value="PARCIAL", label="Parcial"),
        ], wrap=True, spacing=4),
    )

    sw_sumar = ft.Switch(
        label="Sumar al pedido de hoy si ya compró",
        value=True,
        visible=False,
    )

    def _update_match_ui():
        cl = selected_match["cliente"]
        dia_elegido = dd_dia.value or dia_hoy
        if cl is not None:
            if cl.dia_semana == dia_elegido:
                banner_icon.name = ft.Icons.CHECK_CIRCLE
                banner_icon.color = ft.Colors.GREEN_700
                banner_txt.value = f"Cliente encontrado en {cl.dia_semana}: {cl.nombre_comercio}"
                banner_txt.color = ft.Colors.GREEN_900
                banner_container.bgcolor = ft.Colors.GREEN_50
                banner_container.border = ft.Border.all(1, ft.Colors.GREEN_300)
                sw_sumar.visible = (cl.estado_visita == "COMPRO")
            else:
                banner_icon.name = ft.Icons.BOLT
                banner_icon.color = ft.Colors.INDIGO_700
                banner_txt.value = f"Cliente de {cl.dia_semana}: se cargará en {dia_elegido} (o elegí {cl.dia_semana} abajo)"
                banner_txt.color = ft.Colors.INDIGO_900
                banner_container.bgcolor = ft.Colors.INDIGO_50
                banner_container.border = ft.Border.all(1, ft.Colors.INDIGO_300)
                sw_sumar.visible = False
        else:
            banner_icon.name = ft.Icons.PERSON_ADD
            banner_icon.color = ft.Colors.ORANGE_800
            banner_txt.value = "Cliente nuevo: se creará en el día elegido y se cargará el pedido"
            banner_txt.color = ft.Colors.ORANGE_900
            banner_container.bgcolor = ft.Colors.AMBER_50
            banner_container.border = ft.Border.all(1, ft.Colors.AMBER_300)
            sw_sumar.visible = False

    _update_match_ui()

    # Selector manual en línea para cambiar el cliente vinculado si hace falta
    tf_buscar_vinculo = ft.TextField(
        label="Buscar cliente de tu padrón...",
        prefix_icon=ft.Icons.SEARCH,
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    lv_vinculo = ft.ListView(height=150, spacing=2)
    picker_box = ft.Container(
        visible=False,
        bgcolor=ft.Colors.GREY_50,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        border_radius=8,
        padding=8,
        content=ft.Column([
            ft.Row([
                ft.Text("Elegí el cliente correcto:", size=12, weight=ft.FontWeight.BOLD, expand=True),
                ft.TextButton(
                    "Marcar como Nuevo",
                    on_click=lambda e: _elegir_cliente(None),
                ),
            ]),
            tf_buscar_vinculo,
            lv_vinculo,
        ], tight=True, spacing=6),
    )

    maestros_cache = viewmodel.repository.get_clientes_maestros()

    def _elegir_cliente(cl_pick):
        selected_match["cliente"] = cl_pick
        picker_box.visible = False
        if cl_pick is not None:
            tf_comercio.value = cl_pick.nombre_comercio
            if cl_pick.nombre_cliente:
                tf_nombre.value = cl_pick.nombre_cliente
            if cl_pick.dia_semana in DIAS_SEMANA:
                dd_dia.value = cl_pick.dia_semana
            if not (tf_direccion.value or "").strip() and cl_pick.ubicacion:
                tf_direccion.value = cl_pick.ubicacion
        else:
            tf_comercio.value = datos_pdf.get("nombre_comercio") or ""
            tf_nombre.value = datos_pdf.get("nombre_cliente") or ""
        _update_match_ui()
        page.update()

    def _render_vinculo(q: str = ""):
        lv_vinculo.controls.clear()
        ql = (q or "").lower().strip()
        filtr = [
            c for c in maestros_cache
            if not ql
            or ql in (c.nombre_comercio or "").lower()
            or ql in (c.nombre_cliente or "").lower()
            or ql in (c.dia_semana or "").lower()
        ]
        if not filtr:
            lv_vinculo.controls.append(ft.Text("Sin coincidencias.", size=12, color=ft.Colors.GREY_600))
        else:
            for c in filtr[:25]:
                lv_vinculo.controls.append(
                    ft.ListTile(
                        dense=True,
                        title=ft.Text(c.nombre_comercio, size=12, weight=ft.FontWeight.BOLD),
                        subtitle=ft.Text(f"{c.dia_semana} · {c.nombre_cliente or 'Sin titular'}", size=11),
                        on_click=lambda ev, item=c: _elegir_cliente(item),
                    )
                )
        try:
            lv_vinculo.update()
        except Exception:
            pass

    tf_buscar_vinculo.on_change = lambda e: _render_vinculo(tf_buscar_vinculo.value or "")

    def _toggle_picker(e):
        picker_box.visible = not picker_box.visible
        if picker_box.visible:
            _render_vinculo(tf_buscar_vinculo.value or "")
        page.update()

    btn_cambiar_vinculo.on_click = _toggle_picker

    def on_dia_select(e):
        _update_match_ui()
        page.update()

    dd_dia.on_select = on_dia_select

    def on_mod_change(e):
        tf_entregado.visible = rg_modalidad.value == "PARCIAL"
        page.update()

    rg_modalidad.on_change = on_mod_change

    def _next_in_queue():
        if queue:
            siguiente = queue.pop(0)
            open_pdf_confirm_dialog(page, viewmodel, siguiente, queue)

    def cancelar(e):
        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        _next_in_queue()

    def confirmar(e):
        comercio = (tf_comercio.value or "").strip()
        if not comercio:
            tf_comercio.error = "Ingresá el nombre del comercio"
            page.update()
            return
        tf_comercio.error = None

        try:
            importe = parse_monto(tf_importe.value or "")
        except ValueError:
            tf_importe.error = "Importe inválido"
            page.update()
            return
        tf_importe.error = None

        modalidad = rg_modalidad.value or "CONTADO"
        entregado = 0.0
        if modalidad == "PARCIAL":
            try:
                entregado = parse_monto(tf_entregado.value or "0", allow_zero=True)
                if entregado < 0 or entregado >= importe:
                    tf_entregado.error = "Debe ser menor al total"
                    page.update()
                    return
            except ValueError:
                tf_entregado.error = "Monto inválido"
                page.update()
                return
            tf_entregado.error = None

        dia_dest = dd_dia.value or dia_hoy
        viewmodel.cargar_pedido_desde_pdf(
            dia_destino=dia_dest,
            nombre_comercio=comercio,
            nombre_cliente=(tf_nombre.value or "").strip(),
            codigo_cliente=(tf_codigo.value or "").strip(),
            direccion=(tf_direccion.value or "").strip(),
            importe_total=importe,
            modalidad_pago=modalidad,
            monto_entregado=entregado,
            cliente_existente=selected_match["cliente"],
            sumar_si_compro=bool(sw_sumar.value),
            numero_pedido=numero_ped,
        )
        if dia_dest != viewmodel.dia_actual:
            viewmodel.cambiar_dia(dia_dest)
        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        show_snack(page, f"PDF cargado: {comercio} ({format_ars(importe)}) en {dia_dest}.")
        _next_in_queue()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.PICTURE_AS_PDF, color=ft.Colors.TEAL_700, size=20),
            ft.Text(info_pdf_line, weight=ft.FontWeight.BOLD, size=15),
        ], spacing=6),
        content=ft.Container(
            width=360,
            content=ft.Column([
                banner_container,
                picker_box,
                banner_dup,
                tf_comercio,
                tf_nombre,
                ft.Row([tf_codigo, dd_dia], spacing=8),
                tf_direccion,
                tf_importe,
                rg_modalidad,
                tf_entregado,
                sw_sumar,
            ], tight=True, scroll=ft.ScrollMode.AUTO, spacing=8),
        ),
        actions=[
            ft.TextButton("Omitir" if queue else "Cancelar", on_click=cancelar),
            ft.ElevatedButton(
                "Confirmar y Cargar",
                icon=ft.Icons.CHECK_CIRCLE,
                bgcolor=ft.Colors.TEAL_700,
                color=ft.Colors.WHITE,
                on_click=confirmar,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.show_dialog(dlg)
    page.update()


async def pick_and_import_pdf(page: ft.Page, viewmodel):
    """Abre el selector nativo de archivos para importar 1 o varios PDFs de pedidos."""
    try:
        if not isinstance(getattr(page, "data", None), dict):
            page.data = {}
        picker = page.data.get("pdf_picker")
        if picker is None:
            picker = ft.FilePicker()
            page.data["pdf_picker"] = picker
            if hasattr(page, "services") and picker not in page.services:
                page.services.append(picker)
                page.update()

        files = await picker.pick_files(
            dialog_title="Seleccionar PDF de Pedido",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=["pdf"],
            allow_multiple=True,
            with_data=True,
        )
        if not files:
            return

        parsed_queue = []
        errores = []
        for f in files:
            try:
                raw_bytes = getattr(f, "bytes", None)
                file_path = getattr(f, "path", None)
                if raw_bytes:
                    datos = parse_pedido_pdf(pdf_bytes=raw_bytes)
                elif file_path:
                    datos = parse_pedido_pdf(pdf_path=file_path)
                else:
                    raise ValueError("No se pudo acceder al archivo seleccionado.")
                parsed_queue.append(datos)
            except Exception as ex:
                errores.append(f"{getattr(f, 'name', 'PDF')}: {ex}")

        if errores:
            show_snack(page, "Error al leer PDF: " + " | ".join(errores), is_error=True)

        if parsed_queue:
            primero = parsed_queue.pop(0)
            open_pdf_confirm_dialog(page, viewmodel, primero, parsed_queue)
    except Exception as ex:
        show_snack(page, f"No se pudo abrir el selector de PDF: {ex}", is_error=True)


def get_shared_pdfs_dir() -> str:
    """Bandeja donde MainActivity.kt deposita los PDFs compartidos desde otra app."""
    return os.path.join(os.path.dirname(get_db_path()), "shared_pdfs")


def check_shared_pdfs(page: ft.Page, viewmodel):
    """Revisa si Android depositó PDFs compartidos en la bandeja y abre su confirmación."""
    if not page:
        return
    if not isinstance(getattr(page, "data", None), dict):
        page.data = {}
    if page.data.get("pdf_inbox_busy"):
        return

    shared_dir = get_shared_pdfs_dir()
    if not os.path.isdir(shared_dir):
        return

    pdf_files = sorted(glob.glob(os.path.join(shared_dir, "*.pdf")), key=os.path.getmtime)
    if not pdf_files:
        return

    page.data["pdf_inbox_busy"] = True
    try:
        parsed_queue = []
        errores = []
        for path in pdf_files:
            try:
                with open(path, "rb") as f:
                    raw = f.read()
                try:
                    os.remove(path)
                except Exception:
                    pass
                if raw:
                    parsed_queue.append(parse_pedido_pdf(pdf_bytes=raw))
            except Exception as ex:
                try:
                    os.remove(path)
                except Exception:
                    pass
                errores.append(str(ex))

        if errores:
            show_snack(page, "No se pudo leer un PDF compartido: " + " | ".join(errores), is_error=True)

        if parsed_queue:
            primero = parsed_queue.pop(0)
            open_pdf_confirm_dialog(page, viewmodel, primero, parsed_queue)
    finally:
        page.data["pdf_inbox_busy"] = False


def build_day_view(page: ft.Page, viewmodel):
    dia_hoy_real = get_dia_hoy()

    days_row = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=6)
    chips_row = ft.Row(scroll=ft.ScrollMode.AUTO, spacing=6)

    txt_progreso = ft.Text(weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.BLUE_900)
    txt_neto = ft.Text(size=12, color=ft.Colors.GREEN_800, weight=ft.FontWeight.W_600)
    txt_kpis = ft.Text(size=11, color=ft.Colors.BLUE_GREY_700)
    pb = ft.ProgressBar(height=10, border_radius=6, color=ft.Colors.AMBER_500, bgcolor=ft.Colors.BLUE_GREY_100)

    cross_day_box = ft.Container(
        visible=False,
        bgcolor=ft.Colors.INDIGO_50,
        border=ft.Border.all(1, ft.Colors.INDIGO_200),
        border_radius=10,
        padding=8,
        margin=ft.Margin.symmetric(horizontal=12, vertical=2),
    )

    tf_search = ft.TextField(
        hint_text="Buscar cliente en la ruta (o de otro día)...",
        prefix_icon=ft.Icons.SEARCH,
        dense=True,
        expand=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )

    btn_clear_search = ft.IconButton(
        ft.Icons.CLEAR,
        tooltip="Limpiar búsqueda",
        visible=False,
    )

    clientes_list = ft.ReorderableListView(
        expand=True,
        spacing=0,
        padding=ft.Padding.symmetric(horizontal=12, vertical=4),
        show_default_drag_handles=False,
    )

    def on_edit_goal(e):
        tf_goal = ft.TextField(
            label="Nuevo Objetivo Diario ($)",
            value=format_num_input(viewmodel.objetivo_diario, zero_as_empty=False),
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            autofocus=True,
            on_focus=lambda ev: set_active_input(page, ev.control),
        )

        def save_goal(ev):
            try:
                val = parse_monto(tf_goal.value or "")
                viewmodel.objetivo_diario = val
                set_active_input(page, None)
                page.pop_dialog()
                refresh()
            except ValueError:
                tf_goal.error = "Monto inválido"
                page.update()

        dlg = ft.AlertDialog(
            title=ft.Text("Editar Objetivo Diario"),
            content=tf_goal,
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Guardar", on_click=save_goal, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    def on_reiniciar_dia(e):
        def confirmar_reset(ev):
            page.pop_dialog()
            viewmodel.reiniciar_dia_actual()
            show_snack(page, f"Tarjetas de {viewmodel.dia_actual} reiniciadas a Pendiente.")

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Reiniciar día {viewmodel.dia_actual}", weight=ft.FontWeight.BOLD),
            content=ft.Text(
                "Todas las tarjetas de este día volverán a Pendiente para iniciar una nueva semana y se limpiarán los Fuera de Ruta.\n\n"
                "Tu historial de ventas y las cuentas corrientes quedan intactos."
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Reiniciar Día", on_click=confirmar_reset, bgcolor=ft.Colors.ORANGE_700, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    card_progreso = ft.Container(
        content=ft.Column([
            ft.Row([
                ft.Column([txt_progreso, txt_neto], expand=True, spacing=2),
                ft.Row([
                    ft.IconButton(
                        ft.Icons.RESTART_ALT,
                        on_click=on_reiniciar_dia,
                        icon_color=ft.Colors.ORANGE_800,
                        tooltip="Reiniciar tarjetas del día",
                        icon_size=20,
                    ),
                    ft.IconButton(
                        ft.Icons.EDIT,
                        on_click=on_edit_goal,
                        icon_color=ft.Colors.BLUE_900,
                        tooltip="Editar Objetivo Diario",
                        icon_size=20,
                    ),
                ], spacing=0, tight=True),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            pb,
            txt_kpis,
        ], spacing=6),
        padding=12,
        bgcolor=ft.Colors.BLUE_50,
        border=ft.Border.all(1, ft.Colors.BLUE_200),
        border_radius=12,
        margin=ft.Margin.symmetric(horizontal=12, vertical=6),
    )

    def _on_save_sale(c: Cliente, importe: float, modalidad: str, entregado: float):
        viewmodel.registrar_venta(c.id, importe, modalidad, entregado)
        msg = f"Venta guardada: {c.nombre_comercio} ({format_ars(importe)})"
        if modalidad != "CONTADO":
            msg += " · Cta. Cte. actualizada"
        show_snack(page, msg)

    def _on_add_extra(c: Cliente, monto_extra: float, a_cc: bool):
        viewmodel.sumar_extra(c.id, monto_extra, a_cc)
        show_snack(page, f"Extra de {format_ars(monto_extra)} sumado a {c.nombre_comercio}.")

    def _on_no_compra(c: Cliente, motivo: str):
        viewmodel.registrar_no_compra(c.id, motivo)
        show_snack(page, f"Marcado No Compró ({motivo}) en {c.nombre_comercio}.")

    def _on_reset_visita(c: Cliente):
        viewmodel.resetear_visita(c.id)
        show_snack(page, f"{c.nombre_comercio} volvió a Pendiente.")

    def _on_delete(cliente: Cliente):
        def confirm_delete(ev):
            page.pop_dialog()
            viewmodel.eliminar_cliente(cliente.id, viewmodel.dia_actual)
            show_snack(page, f"Cliente '{cliente.nombre_comercio}' eliminado.")

        dlg_del = ft.AlertDialog(
            title=ft.Text("Eliminar Cliente", weight=ft.FontWeight.BOLD),
            content=ft.Text(f"¿Estás seguro de eliminar a '{cliente.nombre_comercio}' de la ruta {viewmodel.dia_actual}?"),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Eliminar", on_click=confirm_delete, bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg_del)
        page.update()

    def handle_reorder(e: ft.OnReorderEvent):
        if viewmodel.filtro_estado != "TODOS" or viewmodel.search_query:
            return
        viewmodel.reordenar_clientes(viewmodel.dia_actual, e.old_index, e.new_index)

    clientes_list.on_reorder = handle_reorder

    day_buttons = {}
    for dia in DIAS_SEMANA:
        is_today = dia == dia_hoy_real
        label = f"{DIAS_CORTOS[dia]} •" if is_today else DIAS_CORTOS[dia]
        btn = ft.ElevatedButton(
            label,
            height=36,
            on_click=lambda e, d=dia: (set_active_input(page, None), viewmodel.cambiar_dia(d)),
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=ft.Padding.symmetric(horizontal=12, vertical=0),
            ),
        )
        day_buttons[dia] = btn
        days_row.controls.append(btn)

    def render_days_selector():
        for dia, btn in day_buttons.items():
            is_selected = dia == viewmodel.dia_actual
            btn.bgcolor = ft.Colors.BLUE_800 if is_selected else ft.Colors.WHITE
            btn.color = ft.Colors.WHITE if is_selected else ft.Colors.BLUE_GREY_800

    def render_filter_chips():
        chips_row.controls.clear()
        todos = viewmodel.clientes_actuales
        chips_row.controls.append(
            ft.Chip(
                leading=ft.Icon(ft.Icons.LOW_PRIORITY if hasattr(ft.Icons, "LOW_PRIORITY") else ft.Icons.SORT, size=16),
                label=ft.Text("Pendientes 1ro", size=12),
                selected=viewmodel.pendientes_primero,
                selected_color=ft.Colors.AMBER_100,
                on_select=lambda e: viewmodel.toggle_pendientes_primero(),
            )
        )
        counts = {
            "TODOS": len(todos),
            "PENDIENTES": sum(1 for c in todos if c.estado_visita == "PENDIENTE"),
            "COMPRARON": sum(1 for c in todos if c.estado_visita == "COMPRO"),
            "NO_COMPRARON": sum(1 for c in todos if c.estado_visita == "NO_COMPRO"),
            "DEUDORES": sum(1 for c in todos if (c.saldo_deudor or 0.0) > 0),
        }
        for key, label in FILTROS:
            selected = viewmodel.filtro_estado == key
            chips_row.controls.append(
                ft.Chip(
                    label=ft.Text(f"{label} ({counts[key]})", size=12),
                    selected=selected,
                    selected_color=ft.Colors.BLUE_100,
                    on_select=lambda e, k=key: viewmodel.set_filtro(k),
                )
            )

    def render_cross_day_suggestions():
        q = viewmodel.search_query
        if len(q) < 2:
            cross_day_box.visible = False
            cross_day_box.content = None
            return

        otros = viewmodel.get_clientes_otros_dias(viewmodel.dia_actual, q)
        if not otros:
            cross_day_box.visible = False
            cross_day_box.content = None
            return

        rows = [
            ft.Text(
                f"Clientes de otros días que coinciden con '{q}' (sumá su pedido directo a {viewmodel.dia_actual}):",
                size=11,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.INDIGO_900,
            )
        ]
        for c in otros[:3]:
            rows.append(
                ft.Row([
                    ft.Text(f"{c.nombre_comercio} ({c.dia_semana})", size=12, expand=True, weight=ft.FontWeight.W_600),
                    ft.ElevatedButton(
                        f"Sumar a {DIAS_CORTOS.get(viewmodel.dia_actual, viewmodel.dia_actual)}",
                        icon=ft.Icons.BOLT,
                        bgcolor=ft.Colors.INDIGO_700,
                        color=ft.Colors.WHITE,
                        on_click=lambda e, cl=c: open_fuera_de_ruta_dialog(page, viewmodel, cliente_preseleccionado=cl),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER)
            )
        cross_day_box.content = ft.Column(rows, spacing=4)
        cross_day_box.visible = True

    def update_progress():
        todos = viewmodel.clientes_actuales
        ventas_totales = sum(float(c.importe_venta or 0.0) for c in todos if c.estado_visita == "COMPRO")
        compraron = sum(1 for c in todos if c.estado_visita == "COMPRO")
        no_compraron = sum(1 for c in todos if c.estado_visita == "NO_COMPRO")
        pendientes = sum(1 for c in todos if c.estado_visita == "PENDIENTE")

        progreso = calcular_progreso_barra(ventas_totales, viewmodel.objetivo_diario)
        sin_iva = calcular_neto_sin_iva(ventas_totales)
        neto = calcular_ganancia_neta(ventas_totales, viewmodel.porcentaje_comision)
        restante = calcular_restante_objetivo(ventas_totales, viewmodel.objetivo_diario)
        efec = calcular_efectividad_ruta(compraron, len(todos))

        txt_progreso.value = f"{viewmodel.dia_actual} (Bruto): {format_ars(ventas_totales)} / {format_ars(viewmodel.objetivo_diario)}"
        falta_str = "Objetivo cumplido!" if restante <= 0 else f"Falta: {format_ars(restante)}"
        txt_neto.value = f"Sin IVA (÷1.21): {format_ars(sin_iva)} · Bolsillo ({viewmodel.porcentaje_comision:g}%): {format_ars(neto)}\n{falta_str}"
        txt_kpis.value = f"{compraron} compraron · {no_compraron} no · {pendientes} pend. · Efectividad {efec:.0f}%"
        pb.value = progreso
        pb.color = ft.Colors.GREEN_600 if progreso >= 1.0 else ft.Colors.AMBER_500

    def refresh():
        render_days_selector()
        render_filter_chips()
        update_progress()
        render_cross_day_suggestions()

        filtrados = viewmodel.get_clientes_filtrados()
        enable_drag = (viewmodel.filtro_estado == "TODOS" and not viewmodel.search_query and not viewmodel.pendientes_primero)

        clientes_list.controls.clear()
        if not filtrados:
            clientes_list.controls.append(
                ft.Container(
                    padding=24,
                    content=ft.Column([
                        ft.Icon(ft.Icons.STORE_MALL_DIRECTORY if hasattr(ft.Icons, "STORE_MALL_DIRECTORY") else ft.Icons.STORE, size=40, color=ft.Colors.GREY_400),
                        ft.Text("No hay clientes para mostrar en esta vista.", color=ft.Colors.GREY_600, weight=ft.FontWeight.W_500),
                        ft.Text(
                            "Podés agregar un cliente nuevo o cargar un Pedido Fuera de Ruta arriba.",
                            size=12,
                            color=ft.Colors.GREY_500,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
                )
            )
        else:
            for cliente in filtrados:
                card = ClientCard(
                    cliente=cliente,
                    on_save_sale=_on_save_sale,
                    on_add_extra=_on_add_extra,
                    on_no_compra=_on_no_compra,
                    on_cobrar_cc=lambda cl: open_cobro_dialog(page, viewmodel, cl),
                    on_edit=lambda cl: show_client_form(
                        page,
                        viewmodel.repository,
                        cliente=cl,
                        default_dia=viewmodel.dia_actual,
                        on_saved=lambda: viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual),
                    ),
                    on_delete=_on_delete,
                    on_reset_visita=_on_reset_visita,
                    enable_drag=enable_drag,
                )
                clientes_list.controls.append(card)

        btn_clear_search.visible = bool(viewmodel.search_query)
        try:
            page.update()
        except Exception:
            pass

    def on_search_change(e):
        viewmodel.set_search_query(tf_search.value or "")

    def on_clear_search(e):
        tf_search.value = ""
        viewmodel.set_search_query("")

    tf_search.on_change = on_search_change
    btn_clear_search.on_click = on_clear_search

    actions_bar = ft.Container(
        padding=ft.Padding.symmetric(horizontal=12, vertical=2),
        content=ft.Column([
            ft.Row([
                ft.ElevatedButton(
                    "Fuera Ruta",
                    icon=ft.Icons.BOLT,
                    bgcolor=ft.Colors.INDIGO_700,
                    color=ft.Colors.WHITE,
                    expand=True,
                    on_click=lambda e: open_fuera_de_ruta_dialog(page, viewmodel),
                ),
                ft.ElevatedButton(
                    "Subir PDF",
                    icon=ft.Icons.PICTURE_AS_PDF,
                    bgcolor=ft.Colors.TEAL_700,
                    color=ft.Colors.WHITE,
                    expand=True,
                    on_click=lambda e: asyncio.create_task(pick_and_import_pdf(page, viewmodel)),
                ),
                ft.OutlinedButton(
                    "+ Cliente",
                    icon=ft.Icons.PERSON_ADD,
                    on_click=lambda e: show_client_form(
                        page,
                        viewmodel.repository,
                        default_dia=viewmodel.dia_actual,
                        on_saved=lambda: viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual),
                    ),
                ),
            ], spacing=6),
            ft.Row([tf_search, btn_clear_search], vertical_alignment=ft.CrossAxisAlignment.CENTER),
            chips_row,
        ], spacing=6),
    )

    top_days_bar = ft.Container(
        padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        bgcolor=ft.Colors.BLUE_50,
        content=days_row,
    )

    viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual)
    viewmodel.suscribir(refresh)

    root = ft.Column(
        expand=True,
        spacing=2,
        controls=[
            top_days_bar,
            card_progreso,
            actions_bar,
            cross_day_box,
            clientes_list,
        ],
    )
    refresh()
    return root, refresh
