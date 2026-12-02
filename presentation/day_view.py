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
from domain.pdf_parser import parse_pedido_pdf, parse_pedidos_pdf
from domain.route_optimizer import (
    parse_coords_from_text,
    build_full_address,
    geocode_address_nominatim,
    optimizar_recorrido_2opt,
    build_google_maps_multi_stop_url,
)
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
    open_maps,
    open_whatsapp,
    open_url,
    has_came_from_share_flag,
    clear_came_from_share_flag,
    trigger_return_to_sender_app,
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
    lv_clientes = ft.Column(
        spacing=4,
        scroll=ft.ScrollMode.AUTO,
    )
    lv_clientes_box = ft.Container(
        height=170,
        visible=(cliente_preseleccionado is None),
        content=lv_clientes,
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
        lv_clientes_box.visible = False
        btn_cambiar.visible = True
        page.update()

    def volver_a_buscar(e):
        selected["cliente"] = None
        txt_seleccionado.value = "Elegí un cliente de la lista"
        txt_seleccionado.color = ft.Colors.GREY_600
        tf_search.visible = True
        lv_clientes_box.visible = True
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
                lv_clientes_box,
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


def open_pdf_confirm_dialog(page: ft.Page, viewmodel, datos_pdf: dict, queue: list = None, came_from_share: bool = False):
    """Muestra los datos extraídos del PDF de pedido para confirmar y cargar en 1 toque."""
    queue = queue or []
    initial_match = viewmodel.buscar_cliente_desde_pdf(datos_pdf)
    branch_parent = viewmodel.buscar_sucursal_padre_desde_pdf(datos_pdf) if initial_match is None else None
    selected_match = {"cliente": initial_match}
    selected_parent = {"cliente": branch_parent}

    dia_hoy = viewmodel.dia_actual if viewmodel.dia_actual in DIAS_SEMANA else "LUNES"
    # Siempre cargamos en el día actual de pantalla: si el cliente pertenece a otro día, sale como Fuera de Ruta hoy.
    dia_inicial = dia_hoy

    banner_icon = ft.Icon(ft.Icons.CHECK_CIRCLE, size=18)
    banner_txt = ft.Text(size=12, weight=ft.FontWeight.W_600, expand=True)
    btn_cambiar_vinculo = ft.TextButton("Cambiar cliente")
    sw_vincular_sucursal = ft.Switch(
        label=(f"Vincular como sucursal de {branch_parent.nombre_comercio}" if branch_parent else "Vincular como sucursal"),
        value=(branch_parent is not None),
        visible=(initial_match is None and branch_parent is not None),
    )
    banner_container = ft.Container(
        border_radius=8,
        padding=8,
        content=ft.Column([
            ft.Row([banner_icon, banner_txt], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
            sw_vincular_sucursal,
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

    es_visita_init = bool(datos_pdf.get("es_visita"))
    etiqueta_tipo = (datos_pdf.get("etiqueta_tipo") or "").strip()
    banner_tipo = ft.Container(
        visible=bool(etiqueta_tipo) or es_visita_init,
        bgcolor=ft.Colors.GREY_100 if not es_visita_init else ft.Colors.RED_50,
        border=ft.Border.all(1, ft.Colors.RED_200 if es_visita_init else ft.Colors.BLUE_GREY_200),
        border_radius=8,
        padding=ft.Padding.symmetric(horizontal=8, vertical=6),
        content=ft.Row([
            ft.Icon(
                ft.Icons.EVENT_BUSY if es_visita_init else ft.Icons.INFO_OUTLINE,
                size=16,
                color=ft.Colors.RED_700 if es_visita_init else ft.Colors.BLUE_800,
            ),
            ft.Text(
                "VISITA detectada ($0.00): se marcará como No compró (podes cambiarlo abajo)."
                if es_visita_init
                else f"Sugerido por PDF: {etiqueta_tipo} (podes cambiarlo manualmente).",
                size=11,
                weight=ft.FontWeight.W_600,
                color=ft.Colors.RED_900 if es_visita_init else ft.Colors.BLUE_900,
                expand=True,
            ),
        ], spacing=6),
    )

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
    tf_cuit = ft.TextField(
        label="CUIT",
        value=datos_pdf.get("cuit") or (initial_match.cuit if initial_match else ""),
        dense=True,
        expand=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    dir_inicial = (
        datos_pdf.get("direccion_completa")
        or datos_pdf.get("direccion")
        or (initial_match.ubicacion if initial_match else "")
    )
    tf_direccion = ft.TextField(
        label="Dirección completa",
        value=dir_inicial,
        dense=True,
        expand=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tel_inicial = datos_pdf.get("telefono_pdf") or (initial_match.telefono if initial_match else "")
    tf_telefono = ft.TextField(
        label="WhatsApp / Teléfono",
        value=tel_inicial,
        keyboard_type=ft.KeyboardType.PHONE,
        dense=True,
        expand=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    mapa_inicial = ""
    if initial_match:
        if initial_match.mapa_url:
            mapa_inicial = initial_match.mapa_url
        elif initial_match.latitud is not None and initial_match.longitud is not None:
            mapa_inicial = f"{initial_match.latitud:.6f}, {initial_match.longitud:.6f}"
    tf_mapa_coords = ft.TextField(
        label="Ubicación GPS / Link WhatsApp (opcional)",
        hint_text="Pegá coords (-38.9, -68.0) o link de Maps",
        value=mapa_inicial,
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )

    dd_dia = ft.Dropdown(
        label="Día a Cargar",
        value=dia_inicial,
        options=[ft.dropdown.Option(d) for d in DIAS_SEMANA],
        expand=True,
    )

    sw_visita = ft.Switch(
        label="Es Visita / No compró ($0)",
        value=es_visita_init,
    )
    tf_motivo_visita = ft.TextField(
        label="Motivo de no compra",
        value="Visita sin pedido",
        dense=True,
        visible=es_visita_init,
        on_focus=lambda e: set_active_input(page, e.control),
    )

    tf_importe = ft.TextField(
        label="Importe Total ($)",
        value=format_num_input(datos_pdf.get("total_pedido", 0.0)),
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        dense=True,
        visible=not es_visita_init,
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
    rg_container = ft.Container(visible=not es_visita_init, content=rg_modalidad)

    sw_sumar = ft.Switch(
        label="Sumar al pedido de hoy si ya compró",
        value=True,
        visible=False,
    )
    sw_auto_return = ft.Switch(
        label="Volver a Patagonia Preventa al terminar",
        value=True,
        visible=bool(came_from_share),
    )

    def _update_match_ui():
        cl = selected_match["cliente"]
        padre = selected_parent["cliente"]
        dia_elegido = dd_dia.value or dia_hoy
        if cl is not None:
            sw_vincular_sucursal.visible = False
            if cl.dia_semana == dia_elegido:
                banner_icon.name = ft.Icons.CHECK_CIRCLE
                banner_icon.color = ft.Colors.GREEN_700
                banner_txt.value = f"Cliente de {cl.dia_semana}: {cl.nombre_comercio}"
                banner_txt.color = ft.Colors.GREEN_900
                banner_container.bgcolor = ft.Colors.GREEN_50
                banner_container.border = ft.Border.all(1, ft.Colors.GREEN_300)
                sw_sumar.visible = (cl.estado_visita == "COMPRO") and (not sw_visita.value)
            else:
                banner_icon.name = ft.Icons.BOLT
                banner_icon.color = ft.Colors.INDIGO_700
                banner_txt.value = f"Cliente de {cl.dia_semana}: se cargará como Fuera de Ruta en {dia_elegido}"
                banner_txt.color = ft.Colors.INDIGO_900
                banner_container.bgcolor = ft.Colors.INDIGO_50
                banner_container.border = ft.Border.all(1, ft.Colors.INDIGO_300)
                sw_sumar.visible = False
        elif padre is not None:
            sw_vincular_sucursal.label = f"Vincular como sucursal de {padre.nombre_comercio}"
            sw_vincular_sucursal.visible = True
            banner_icon.name = ft.Icons.CALL_SPLIT
            banner_icon.color = ft.Colors.TEAL_700
            banner_txt.value = f"Posible sucursal detectada de {padre.nombre_comercio} (Cód. {padre.codigo_cliente or '-'})"
            banner_txt.color = ft.Colors.TEAL_900
            banner_container.bgcolor = ft.Colors.TEAL_50
            banner_container.border = ft.Border.all(1, ft.Colors.TEAL_300)
            sw_sumar.visible = False
        else:
            sw_vincular_sucursal.visible = False
            banner_icon.name = ft.Icons.PERSON_ADD
            banner_icon.color = ft.Colors.ORANGE_800
            banner_txt.value = f"Cliente nuevo: se creará en {dia_elegido} y se cargará el pedido"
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
    lv_vinculo = ft.Column(spacing=2, scroll=ft.ScrollMode.AUTO)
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
            ft.Container(height=150, content=lv_vinculo),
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
            if cl_pick.cuit and not (tf_cuit.value or "").strip():
                tf_cuit.value = cl_pick.cuit
            if cl_pick.telefono and not (tf_telefono.value or "").strip():
                tf_telefono.value = cl_pick.telefono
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
            or ql in (c.codigo_cliente or "").lower()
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

    def on_visita_toggle(e):
        is_v = bool(sw_visita.value)
        tf_motivo_visita.visible = is_v
        tf_importe.visible = not is_v
        rg_container.visible = not is_v
        tf_entregado.visible = (not is_v) and (rg_modalidad.value == "PARCIAL")
        _update_match_ui()
        page.update()

    sw_visita.on_change = on_visita_toggle

    def on_mod_change(e):
        tf_entregado.visible = (not sw_visita.value) and (rg_modalidad.value == "PARCIAL")
        page.update()

    rg_modalidad.on_change = on_mod_change

    def _finish_share_flow():
        if came_from_share:
            want_return = bool(sw_auto_return.value)
            clear_came_from_share_flag()
            if want_return:
                trigger_return_to_sender_app()

    def _next_in_queue():
        if queue:
            siguiente = queue.pop(0)
            open_pdf_confirm_dialog(page, viewmodel, siguiente, queue, came_from_share=came_from_share)
        else:
            _finish_share_flow()

    def cancelar(e):
        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        if not queue and came_from_share:
            clear_came_from_share_flag()
        elif queue:
            _next_in_queue()

    def confirmar(e):
        comercio = (tf_comercio.value or "").strip()
        if not comercio:
            tf_comercio.error = "Ingresá el nombre del comercio"
            page.update()
            return
        tf_comercio.error = None

        es_visita = bool(sw_visita.value)
        importe = 0.0
        modalidad = rg_modalidad.value or "CONTADO"
        entregado = 0.0

        if not es_visita:
            raw_imp = (tf_importe.value or "").strip()
            if (not raw_imp or raw_imp in ("0", "0.0", "0,00")) and float(datos_pdf.get("total_pedido") or 0.0) <= 0.01:
                es_visita = True
            else:
                try:
                    importe = parse_monto(raw_imp)
                except ValueError:
                    tf_importe.error = "Ingresá el importe o activá 'Es Visita ($0)'"
                    page.update()
                    return
                tf_importe.error = None

            if not es_visita and modalidad == "PARCIAL":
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
        padre_id = (
            selected_parent["cliente"].id
            if (selected_match["cliente"] is None and selected_parent["cliente"] is not None and sw_vincular_sucursal.value)
            else None
        )
        res_cliente = viewmodel.cargar_pedido_desde_pdf(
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
            es_visita=es_visita,
            motivo_visita=(tf_motivo_visita.value or "Visita sin pedido").strip(),
            cuit=(tf_cuit.value or "").strip(),
            telefono=(tf_telefono.value or "").strip(),
            direccion_completa=(tf_direccion.value or "").strip(),
            cliente_padre_id=padre_id,
        )

        # Guardar coordenadas GPS si se pegaron coords o link
        mapa_raw = (tf_mapa_coords.value or "").strip()
        if mapa_raw:
            coords = parse_coords_from_text(mapa_raw)
            target_cl = res_cliente if getattr(res_cliente, "id", None) else selected_match["cliente"]
            if coords and target_cl and target_cl.id:
                viewmodel.guardar_coordenadas_cliente(target_cl.id, coords[0], coords[1])

        if dia_dest != viewmodel.dia_actual:
            viewmodel.cambiar_dia(dia_dest)
        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        if es_visita:
            show_snack(page, f"Visita registrada (No compró): {comercio} en {dia_dest}.")
        else:
            show_snack(page, f"PDF cargado: {comercio} ({format_ars(importe)}) en {dia_dest}.")
        _next_in_queue()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.PICTURE_AS_PDF, color=ft.Colors.TEAL_700, size=20),
            ft.Text(info_pdf_line, weight=ft.FontWeight.BOLD, size=14, expand=True),
        ], spacing=6),
        content=ft.Container(
            width=360,
            content=ft.Column([
                banner_container,
                picker_box,
                banner_dup,
                banner_tipo,
                tf_comercio,
                tf_nombre,
                ft.Row([tf_codigo, tf_cuit], spacing=8),
                ft.Row([
                    tf_telefono,
                    ft.IconButton(
                        ft.Icons.CHAT,
                        icon_color=ft.Colors.GREEN_700,
                        tooltip="Abrir WhatsApp",
                        on_click=lambda ev: open_whatsapp(page, tf_telefono.value or "") if (tf_telefono.value or "").strip() else show_snack(page, "Sin teléfono para WhatsApp.", is_error=True),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
                ft.Row([
                    tf_direccion,
                    ft.IconButton(
                        ft.Icons.MAP,
                        icon_color=ft.Colors.BLUE_700,
                        tooltip="Ver en Maps",
                        on_click=lambda ev: open_maps(
                            page,
                            tf_direccion.value or comercio,
                            latitud=(selected_match["cliente"].latitud if selected_match["cliente"] else None),
                            longitud=(selected_match["cliente"].longitud if selected_match["cliente"] else None),
                            mapa_url=tf_mapa_coords.value or (selected_match["cliente"].mapa_url if selected_match["cliente"] else ""),
                        ),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
                tf_mapa_coords,
                dd_dia,
                sw_visita,
                tf_motivo_visita,
                tf_importe,
                rg_container,
                tf_entregado,
                sw_sumar,
                sw_auto_return,
            ], tight=True, scroll=ft.ScrollMode.AUTO, spacing=7),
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


def open_pdf_batch_dialog(page: ft.Page, viewmodel, pedidos_list: list, came_from_share: bool = False):
    """Muestra y permite cargar en lote múltiples pedidos extraídos de un Listado PDF o varios PDFs."""
    dia_hoy = viewmodel.dia_actual if viewmodel.dia_actual in DIAS_SEMANA else "LUNES"
    dd_dia_lote = ft.Dropdown(
        label="Día de Carga",
        value=dia_hoy,
        options=[ft.dropdown.Option(d) for d in DIAS_SEMANA],
        dense=True,
    )
    sw_auto_return = ft.Switch(
        label="Volver a Patagonia Preventa al terminar",
        value=True,
        visible=bool(came_from_share),
    )

    row_states = []
    list_controls = []

    for d in pedidos_list:
        numero_ped = (d.get("numero_pedido") or "").strip()
        dup = viewmodel.buscar_pedido_duplicado(numero_ped)
        match = viewmodel.buscar_cliente_desde_pdf(d)
        padre = viewmodel.buscar_sucursal_padre_desde_pdf(d) if match is None else None
        es_visita = bool(d.get("es_visita"))
        modalidad_def = d.get("modalidad_sugerida", "CONTADO")

        st = {
            "datos": d,
            "selected": (dup is None),
            "match": match,
            "padre": padre,
            "modalidad": modalidad_def,
            "es_visita": es_visita,
            "dup": dup,
        }
        row_states.append(st)

        comercio_lbl = (match.nombre_comercio if match else (d.get("nombre_comercio") or d.get("nombre_cliente") or "Sin nombre"))
        total_val = float(d.get("total_pedido") or 0.0)

        badges = []
        if numero_ped:
            badges.append(f"#{numero_ped}")
        if dup:
            badges.append(f"YA CARGADO ({dup['fecha']})")
        if es_visita:
            badges.append("VISITA -> No compró")
        elif d.get("tipo_comprobante"):
            badges.append(d.get("etiqueta_tipo") or f"Tipo {d['tipo_comprobante']}")
        if match and match.dia_semana != dia_hoy:
            badges.append(f"De {match.dia_semana} -> Fuera Ruta")
        elif match is None and padre is not None:
            badges.append(f"Sucursal de {padre.nombre_comercio}")
        elif match is None:
            badges.append("Cliente nuevo")

        btn_mod = ft.OutlinedButton(
            "Fiado CC" if st["modalidad"] == "CUENTA_CORRIENTE" else "Contado",
            height=30,
            visible=not es_visita,
            style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=8, vertical=0)),
        )

        def _toggle_mod(ev, item_st=st, b=btn_mod):
            item_st["modalidad"] = "CONTADO" if item_st["modalidad"] == "CUENTA_CORRIENTE" else "CUENTA_CORRIENTE"
            b.content = "Fiado CC" if item_st["modalidad"] == "CUENTA_CORRIENTE" else "Contado"
            page.update()

        btn_mod.on_click = _toggle_mod

        cb = ft.Checkbox(value=st["selected"])

        def _toggle_cb(ev, item_st=st, cbox=cb):
            item_st["selected"] = bool(cbox.value)

        cb.on_change = _toggle_cb

        row_box = ft.Container(
            bgcolor=ft.Colors.ORANGE_50 if dup else (ft.Colors.RED_50 if es_visita else ft.Colors.WHITE),
            border=ft.Border.all(1, ft.Colors.ORANGE_300 if dup else ft.Colors.GREY_300),
            border_radius=8,
            padding=8,
            content=ft.Row([
                cb,
                ft.Column([
                    ft.Text(comercio_lbl, size=12, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(
                        f"{format_ars(total_val)} · " + " | ".join(badges),
                        size=11,
                        color=ft.Colors.RED_800 if es_visita else (ft.Colors.ORANGE_900 if dup else ft.Colors.BLUE_GREY_700),
                    ),
                ], expand=True, spacing=2),
                btn_mod,
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=4),
        )
        list_controls.append(row_box)

    visitas_cnt = sum(1 for r in row_states if r["es_visita"])
    dup_cnt = sum(1 for r in row_states if r["dup"])
    resumen_lote = f"{len(row_states)} pedidos detectados · {visitas_cnt} visitas"
    if dup_cnt:
        resumen_lote += f" · {dup_cnt} ya cargados (destildados)"

    def cancelar_lote(e):
        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        if came_from_share:
            clear_came_from_share_flag()

    def confirmar_lote(e):
        seleccionados = []
        for st in row_states:
            if not st["selected"]:
                continue
            d = st["datos"]
            match = st["match"]
            comercio_val = match.nombre_comercio if match else (d.get("nombre_comercio") or d.get("nombre_cliente") or "Sin nombre")
            nombre_val = (match.nombre_cliente if match and match.nombre_cliente else d.get("nombre_cliente") or "")
            codigo_val = d.get("codigo_cliente") or (match.codigo_cliente if match else "")
            seleccionados.append({
                "seleccionado": True,
                "nombre_comercio": comercio_val,
                "nombre_cliente": nombre_val,
                "codigo_cliente": codigo_val,
                "direccion": d.get("direccion") or "",
                "direccion_completa": d.get("direccion_completa") or d.get("direccion") or "",
                "importe_total": float(d.get("total_pedido") or 0.0),
                "modalidad_pago": st["modalidad"],
                "cliente_existente": match,
                "sumar_si_compro": True,
                "numero_pedido": (d.get("numero_pedido") or "").strip(),
                "es_visita": st["es_visita"],
                "motivo_visita": "Visita sin pedido",
                "cuit": d.get("cuit") or "",
                "telefono": d.get("telefono_pdf") or "",
                "cliente_padre_id": st["padre"].id if (match is None and st["padre"] is not None) else None,
            })

        if not seleccionados:
            show_snack(page, "Seleccioná al menos un pedido para cargar.", is_error=True)
            return

        dia_dest = dd_dia_lote.value or dia_hoy
        res = viewmodel.cargar_lote_pedidos_pdf(seleccionados, dia_destino=dia_dest)
        if dia_dest != viewmodel.dia_actual:
            viewmodel.cambiar_dia(dia_dest)

        want_return = came_from_share and bool(sw_auto_return.value)
        if came_from_share:
            clear_came_from_share_flag()

        set_active_input(page, None)
        page.pop_dialog()
        page.update()
        show_snack(
            page,
            f"Lote cargado en {dia_dest}: {res['ventas']} ventas ({format_ars(res['total_sumado'])}), {res['visitas']} visitas, {res['fuera_ruta']} fuera de ruta.",
        )
        if want_return:
            trigger_return_to_sender_app()

    dlg_lote = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.PLAYLIST_ADD_CHECK, color=ft.Colors.TEAL_700, size=22),
            ft.Text("Listado de Pedidos PDF", weight=ft.FontWeight.BOLD, size=15, expand=True),
        ], spacing=6),
        content=ft.Container(
            width=370,
            content=ft.Column([
                ft.Text(resumen_lote, size=12, weight=ft.FontWeight.W_600, color=ft.Colors.TEAL_900),
                dd_dia_lote,
                ft.Container(
                    height=290,
                    content=ft.Column(controls=list_controls, spacing=6, scroll=ft.ScrollMode.AUTO),
                ),
                sw_auto_return,
            ], tight=True, spacing=8),
        ),
        actions=[
            ft.TextButton("Cancelar", on_click=cancelar_lote),
            ft.ElevatedButton(
                "Confirmar y Cargar Lote",
                icon=ft.Icons.CHECK_CIRCLE,
                bgcolor=ft.Colors.TEAL_700,
                color=ft.Colors.WHITE,
                on_click=confirmar_lote,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.show_dialog(dlg_lote)
    page.update()


def open_ruta_mapa_dialog(page: ft.Page, viewmodel):
    """Abre el armador y optimizador de ruta de pendientes en Google Maps."""
    todos = viewmodel.clientes_actuales or []
    pendientes = [c for c in todos if c.estado_visita == "PENDIENTE"]
    if not pendientes:
        show_snack(page, f"No quedan clientes pendientes en {viewmodel.dia_actual}.")
        return

    status_txt = ft.Text(
        f"{len(pendientes)} clientes pendientes en {viewmodel.dia_actual}. Elegí cómo armar el recorrido en Google Maps.",
        size=12,
        color=ft.Colors.BLUE_GREY_800,
    )
    progress_ring = ft.ProgressBar(visible=False, height=6, border_radius=4)
    result_col = ft.Column(spacing=6, scroll=ft.ScrollMode.AUTO, expand=True)
    opt_state = {"ordenados": list(pendientes), "busy": False}

    def _render_tramos(clientes_lista):
        tramos = build_google_maps_multi_stop_url(clientes_lista)
        btns = []
        for idx, (label, url) in enumerate(tramos):
            btns.append(
                ft.ElevatedButton(
                    f"Abrir {label} en Maps" if len(tramos) > 1 else "Abrir Recorrido en Google Maps",
                    icon=ft.Icons.MAP,
                    bgcolor=ft.Colors.BLUE_700 if idx == 0 else ft.Colors.INDIGO_700,
                    color=ft.Colors.WHITE,
                    on_click=lambda ev, u=url: open_url(page, u),
                )
            )
        return btns

    def on_orden_actual(e):
        result_col.controls.clear()
        for b in _render_tramos(pendientes):
            result_col.controls.append(b)
        for i, cl in enumerate(pendientes, start=1):
            result_col.controls.append(
                ft.Text(f"{i}. {cl.nombre_comercio} ({cl.ubicacion or 'Sin dirección'})", size=11, color=ft.Colors.BLUE_GREY_700)
            )
        page.update()

    async def _run_2opt_async():
        if opt_state["busy"]:
            return
        opt_state["busy"] = True
        progress_ring.visible = True
        result_col.controls.clear()
        status_txt.value = "Ubicando locales por dirección / GPS (1 por segundo)..."
        page.update()

        try:
            por_id = {}
            sin_ubicacion = []
            for cl in pendientes:
                if cl.latitud is not None and cl.longitud is not None:
                    por_id[cl.id] = (cl.latitud, cl.longitud)
                    continue
                if cl.mapa_url:
                    coords_url = parse_coords_from_text(cl.mapa_url)
                    if coords_url:
                        viewmodel.guardar_coordenadas_cliente(cl.id, coords_url[0], coords_url[1])
                        por_id[cl.id] = coords_url
                        continue
                addr = build_full_address(cl.ubicacion or "")
                if addr:
                    coords = await asyncio.to_thread(geocode_address_nominatim, addr)
                    if coords:
                        viewmodel.guardar_coordenadas_cliente(cl.id, coords[0], coords[1])
                        por_id[cl.id] = coords
                        await asyncio.sleep(1.05)
                        continue
                    await asyncio.sleep(1.05)
                sin_ubicacion.append(cl)

            # Recargar referencias frescas desde viewmodel
            pendientes_frescos = [c for c in viewmodel.clientes_actuales if c.estado_visita == "PENDIENTE"]
            con_coords, sin_coords, dist_km = optimizar_recorrido_2opt(pendientes_frescos)
            con_coords_cnt = len(con_coords)
            ordenados = list(con_coords) + list(sin_coords)
            opt_state["ordenados"] = ordenados

            status_txt.value = (
                f"Camino más corto calculado: {con_coords_cnt} locales georreferenciados (~{dist_km:.1f} km)."
                if con_coords_cnt >= 2
                else "No hubo suficientes coordenadas GPS exactas; podes igual abrir los destinos por dirección."
            )
            progress_ring.visible = False

            result_col.controls.clear()
            for b in _render_tramos(ordenados):
                result_col.controls.append(b)

            if con_coords_cnt >= 2:
                def aplicar_a_lista(ev):
                    done_items = [c for c in viewmodel.clientes_actuales if c.estado_visita != "PENDIENTE"]
                    nueva_secuencia = [c for c in opt_state["ordenados"] if c.id is not None] + [c for c in done_items if c.id is not None]
                    pares = [(float((idx + 1) * 100), c.id) for idx, c in enumerate(nueva_secuencia)]
                    viewmodel.repository.reordenar_clientes_lote(pares)
                    viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual)
                    show_snack(page, "Orden óptimo aplicado a la lista del día.")

                result_col.controls.append(
                    ft.OutlinedButton(
                        "Aplicar este orden a mi lista",
                        icon=ft.Icons.REORDER,
                        on_click=aplicar_a_lista,
                    )
                )

            if sin_coords:
                result_col.controls.append(
                    ft.Text(
                        "Sin GPS exacto (quedan al final, editá para pegar link de Maps): "
                        + ", ".join(c.nombre_comercio for c in sin_coords),
                        size=11,
                        color=ft.Colors.ORANGE_900,
                    )
                )

            for i, cl in enumerate(ordenados, start=1):
                tag = "[GPS]" if (cl.latitud is not None and cl.longitud is not None) else "[Dir]"
                result_col.controls.append(
                    ft.Text(f"{i}. {tag} {cl.nombre_comercio} - {cl.ubicacion or 'Sin dirección'}", size=11, color=ft.Colors.BLUE_GREY_800)
                )
        except Exception as ex:
            progress_ring.visible = False
            status_txt.value = f"Error al optimizar ruta: {ex}"
        finally:
            opt_state["busy"] = False
            try:
                page.update()
            except Exception:
                pass

    dlg_ruta = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.ALT_ROUTE if hasattr(ft.Icons, "ALT_ROUTE") else ft.Icons.MAP, color=ft.Colors.BLUE_800, size=22),
            ft.Text(f"Mapa Pendientes · {viewmodel.dia_actual}", weight=ft.FontWeight.BOLD, size=15, expand=True),
        ], spacing=6),
        content=ft.Container(
            width=360,
            height=410,
            content=ft.Column([
                status_txt,
                ft.Row([
                    ft.OutlinedButton(
                        "Orden de Lista",
                        icon=ft.Icons.FORMAT_LIST_NUMBERED,
                        expand=True,
                        on_click=on_orden_actual,
                    ),
                    ft.ElevatedButton(
                        "Camino Más Corto",
                        icon=ft.Icons.GPS_FIXED,
                        bgcolor=ft.Colors.BLUE_800,
                        color=ft.Colors.WHITE,
                        expand=True,
                        on_click=lambda ev: asyncio.create_task(_run_2opt_async()),
                    ),
                ], spacing=6),
                progress_ring,
                result_col,
            ], spacing=8),
        ),
        actions=[
            ft.TextButton("Cerrar", on_click=lambda ev: (page.pop_dialog(), page.update())),
        ],
    )
    on_orden_actual(None)
    page.show_dialog(dlg_ruta)
    page.update()


async def pick_and_import_pdf(page: ft.Page, viewmodel):
    """Abre el selector nativo de archivos para importar 1 o varios PDFs (o listados masivos)."""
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
            with_data=False,
        )
        if not files:
            return

        all_orders = []
        errores = []
        for f in files:
            try:
                file_path = getattr(f, "path", None)
                raw_bytes = getattr(f, "bytes", None)
                if file_path and os.path.exists(file_path):
                    lista = parse_pedidos_pdf(pdf_path=file_path)
                elif raw_bytes:
                    lista = parse_pedidos_pdf(pdf_bytes=raw_bytes)
                else:
                    raise ValueError("No se pudo acceder al archivo seleccionado.")
                all_orders.extend(lista)
            except Exception as ex:
                errores.append(f"{getattr(f, 'name', 'PDF')}: {ex}")

        if errores:
            show_snack(page, "Error al leer PDF: " + " | ".join(errores), is_error=True)

        if len(all_orders) == 1:
            open_pdf_confirm_dialog(page, viewmodel, all_orders[0], [], came_from_share=False)
        elif len(all_orders) >= 2:
            open_pdf_batch_dialog(page, viewmodel, all_orders, came_from_share=False)
        elif not errores:
            show_snack(page, "No se detectaron pedidos válidos dentro de los PDFs seleccionados.", is_error=True)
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
        came_from_share = has_came_from_share_flag() or True
        all_orders = []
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
                    all_orders.extend(parse_pedidos_pdf(pdf_bytes=raw))
            except Exception as ex:
                try:
                    os.remove(path)
                except Exception:
                    pass
                errores.append(str(ex))

        if errores:
            show_snack(page, "No se pudo leer un PDF compartido: " + " | ".join(errores), is_error=True)

        try:
            if len(all_orders) == 1:
                open_pdf_confirm_dialog(page, viewmodel, all_orders[0], [], came_from_share=came_from_share)
            elif len(all_orders) >= 2:
                open_pdf_batch_dialog(page, viewmodel, all_orders, came_from_share=came_from_share)
            elif came_from_share:
                clear_came_from_share_flag()
                if not errores:
                    show_snack(page, "No se encontraron pedidos legibles en los PDFs compartidos.", is_error=True)
        except Exception as ex:
            clear_came_from_share_flag()
            show_snack(page, f"Error al mostrar PDFs: {ex}", is_error=True)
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
        viewmodel.reordenar_clientes(viewmodel.dia_actual, e.old_index, e.new_index)

    clientes_list.on_reorder = handle_reorder

    day_buttons = {}
    for dia in DIAS_SEMANA:
        is_today = dia == dia_hoy_real
        label = f"{DIAS_CORTOS[dia]} ·" if is_today else DIAS_CORTOS[dia]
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

    # Pills de filtro persistentes (evitan trabas/parpadeos al tocar rápido en Android)
    txt_pend_primero = ft.Text("Pendientes 1ro", size=12, weight=ft.FontWeight.W_600)
    ico_pend_primero = ft.Icon(
        ft.Icons.LOW_PRIORITY if hasattr(ft.Icons, "LOW_PRIORITY") else ft.Icons.SORT,
        size=15,
    )
    pill_pend_primero = ft.Container(
        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
        border_radius=16,
        border=ft.Border.all(1, ft.Colors.GREY_300),
        on_click=lambda e: viewmodel.toggle_pendientes_primero(),
        content=ft.Row([ico_pend_primero, txt_pend_primero], spacing=4, tight=True),
    )
    chips_row.controls.append(pill_pend_primero)

    filter_pills = {}
    for key, label in FILTROS:
        pill_txt = ft.Text(label, size=12)

        def _on_filter_tap(ev, k=key):
            if viewmodel.filtro_estado == k and k != "TODOS":
                viewmodel.set_filtro("TODOS")
            else:
                viewmodel.set_filtro(k)

        pill_btn = ft.Container(
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            border_radius=16,
            border=ft.Border.all(1, ft.Colors.GREY_300),
            on_click=_on_filter_tap,
            content=pill_txt,
        )
        filter_pills[key] = (pill_btn, pill_txt, label)
        chips_row.controls.append(pill_btn)

    def render_filter_chips():
        todos = viewmodel.clientes_actuales
        pend_on = bool(viewmodel.pendientes_primero)
        pill_pend_primero.bgcolor = ft.Colors.AMBER_100 if pend_on else ft.Colors.WHITE
        pill_pend_primero.border = ft.Border.all(1, ft.Colors.AMBER_400 if pend_on else ft.Colors.GREY_300)
        ico_pend_primero.color = ft.Colors.AMBER_900 if pend_on else ft.Colors.BLUE_GREY_700
        txt_pend_primero.color = ft.Colors.AMBER_900 if pend_on else ft.Colors.BLUE_GREY_800

        counts = {
            "TODOS": len(todos),
            "PENDIENTES": sum(1 for c in todos if c.estado_visita == "PENDIENTE"),
            "COMPRARON": sum(1 for c in todos if c.estado_visita == "COMPRO"),
            "NO_COMPRARON": sum(1 for c in todos if c.estado_visita == "NO_COMPRO"),
            "DEUDORES": sum(1 for c in todos if (c.saldo_deudor or 0.0) > 0),
        }
        for key, (pill_btn, pill_txt, base_label) in filter_pills.items():
            selected = (viewmodel.filtro_estado == key)
            pill_txt.value = f"{base_label} ({counts[key]})"
            pill_txt.weight = ft.FontWeight.BOLD if selected else ft.FontWeight.W_500
            pill_txt.color = ft.Colors.BLUE_900 if selected else ft.Colors.BLUE_GREY_800
            pill_btn.bgcolor = ft.Colors.BLUE_100 if selected else ft.Colors.WHITE
            pill_btn.border = ft.Border.all(1.5 if selected else 1, ft.Colors.BLUE_600 if selected else ft.Colors.GREY_300)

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
        enable_drag = len(filtrados) > 1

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

    search_seq = {"id": 0}

    async def _debounced_search(seq_id: int, q_val: str):
        await asyncio.sleep(0.18)
        if search_seq["id"] == seq_id:
            viewmodel.set_search_query(q_val)

    def on_search_change(e):
        search_seq["id"] += 1
        seq = search_seq["id"]
        q_val = tf_search.value or ""
        try:
            asyncio.create_task(_debounced_search(seq, q_val))
        except RuntimeError:
            viewmodel.set_search_query(q_val)

    def on_clear_search(e):
        search_seq["id"] += 1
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
            ], spacing=6),
            ft.Row([
                ft.OutlinedButton(
                    "Mapa Pendientes",
                    icon=ft.Icons.MAP,
                    expand=True,
                    on_click=lambda e: open_ruta_mapa_dialog(page, viewmodel),
                ),
                ft.OutlinedButton(
                    "+ Cliente",
                    icon=ft.Icons.PERSON_ADD,
                    expand=True,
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
