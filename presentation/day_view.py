import flet as ft
from domain.calculations import (
    calcular_progreso_barra,
    calcular_ganancia_neta,
    calcular_efectividad_ruta,
    calcular_restante_objetivo,
)
from domain.models import Cliente
from presentation.client_card import ClientCard
from presentation.client_form import show_client_form
from presentation.cc_view import open_cobro_dialog
from presentation.helpers import (
    DIAS_SEMANA,
    DIAS_CORTOS,
    get_dia_hoy,
    set_active_input,
    format_ars,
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
        txt_seleccionado.value = f"⚡ {c.nombre_comercio} (Ruta habitual: {c.dia_semana})"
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

        raw = (tf_importe.value or "").replace(",", ".").strip()
        try:
            importe = float(raw)
            if importe <= 0:
                raise ValueError()
        except ValueError:
            tf_importe.error = "Ingresá un importe válido"
            page.update()
            return
        tf_importe.error = None

        modalidad = rg_modalidad.value or "CONTADO"
        entregado = 0.0
        if modalidad == "PARCIAL":
            try:
                entregado = float((tf_entregado.value or "0").replace(",", ".").strip() or 0.0)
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
        page.pop_dialog()
        page.update()
        show_snack(page, f"Pedido de {cl.nombre_comercio} sumado a {dia_destino} ({format_ars(importe)}).")
        if on_done:
            on_done()

    dlg = ft.AlertDialog(
        title=ft.Text(f"⚡ Pedido Fuera de Ruta → {dia_destino}", weight=ft.FontWeight.BOLD, size=16),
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
            value=str(int(viewmodel.objetivo_diario)),
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            autofocus=True,
            on_focus=lambda ev: set_active_input(page, ev.control),
        )

        def save_goal(ev):
            raw = (tf_goal.value or "").replace(",", ".").strip()
            try:
                val = float(raw)
                if val <= 0:
                    raise ValueError()
                viewmodel.objetivo_diario = val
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

    card_progreso = ft.Container(
        content=ft.Column([
            ft.Row([
                ft.Column([txt_progreso, txt_neto], expand=True, spacing=2),
                ft.IconButton(
                    ft.Icons.EDIT,
                    on_click=on_edit_goal,
                    icon_color=ft.Colors.BLUE_900,
                    tooltip="Editar Objetivo Diario",
                    icon_size=20,
                ),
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

    def render_days_selector():
        days_row.controls.clear()
        for dia in DIAS_SEMANA:
            is_selected = dia == viewmodel.dia_actual
            is_today = dia == dia_hoy_real
            label = f"{DIAS_CORTOS[dia]} •" if is_today else DIAS_CORTOS[dia]
            days_row.controls.append(
                ft.ElevatedButton(
                    label,
                    height=36,
                    bgcolor=ft.Colors.BLUE_800 if is_selected else ft.Colors.WHITE,
                    color=ft.Colors.WHITE if is_selected else ft.Colors.BLUE_GREY_800,
                    on_click=lambda e, d=dia: viewmodel.cambiar_dia(d),
                    style=ft.ButtonStyle(
                        shape=ft.RoundedRectangleBorder(radius=8),
                        padding=ft.Padding.symmetric(horizontal=12, vertical=0),
                    ),
                )
            )

    def render_filter_chips():
        chips_row.controls.clear()
        todos = viewmodel.clientes_actuales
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
                f"⚡ Clientes de otros días que coinciden con '{q}' (sumá su pedido directo a {viewmodel.dia_actual}):",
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
        neto = calcular_ganancia_neta(ventas_totales, viewmodel.porcentaje_comision)
        restante = calcular_restante_objetivo(ventas_totales, viewmodel.objetivo_diario)
        efec = calcular_efectividad_ruta(compraron, len(todos))

        txt_progreso.value = f"{viewmodel.dia_actual}: {format_ars(ventas_totales)} / {format_ars(viewmodel.objetivo_diario)}"
        falta_str = "🎉 ¡Objetivo cumplido!" if restante <= 0 else f"Falta: {format_ars(restante)}"
        txt_neto.value = f"Bolsillo hoy: {format_ars(neto)} · {falta_str}"
        txt_kpis.value = f"{compraron} compraron · {no_compraron} no · {pendientes} pend. · Efectividad {efec:.0f}%"
        pb.value = progreso
        pb.color = ft.Colors.GREEN_600 if progreso >= 1.0 else ft.Colors.AMBER_500

    def refresh():
        render_days_selector()
        render_filter_chips()
        update_progress()
        render_cross_day_suggestions()

        filtrados = viewmodel.get_clientes_filtrados()
        enable_drag = (viewmodel.filtro_estado == "TODOS" and not viewmodel.search_query)

        clientes_list.controls.clear()
        if not filtrados:
            clientes_list.controls.append(
                ft.Container(
                    padding=24,
                    content=ft.Column([
                        ft.Icon(ft.Icons.STORE_MALL_DIRECTORY if hasattr(ft.Icons, "STORE_MALL_DIRECTORY") else ft.Icons.STORE, size=40, color=ft.Colors.GREY_400),
                        ft.Text("No hay clientes para mostrar en esta vista.", color=ft.Colors.GREY_600, weight=ft.FontWeight.W_500),
                        ft.Text(
                            "Podés agregar un cliente nuevo o cargar un ⚡ Pedido Fuera de Ruta arriba.",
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
                    "⚡ Pedido Fuera de Ruta",
                    bgcolor=ft.Colors.INDIGO_700,
                    color=ft.Colors.WHITE,
                    expand=True,
                    on_click=lambda e: open_fuera_de_ruta_dialog(page, viewmodel),
                ),
                ft.OutlinedButton(
                    "+ Nuevo Cliente",
                    icon=ft.Icons.PERSON_ADD,
                    on_click=lambda e: show_client_form(
                        page,
                        viewmodel.repository,
                        default_dia=viewmodel.dia_actual,
                        on_saved=lambda: viewmodel.cargar_clientes_por_dia(viewmodel.dia_actual),
                    ),
                ),
            ], spacing=8),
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
