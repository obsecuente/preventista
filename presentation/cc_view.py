import datetime
import flet as ft
from domain.models import Cliente
from presentation.helpers import (
    format_ars,
    format_num_input,
    parse_monto,
    open_whatsapp,
    set_active_input,
    show_snack,
)


def open_cobro_dialog(page: ft.Page, viewmodel, cliente: Cliente, on_done=None):
    saldo_actual = float(cliente.saldo_deudor or 0.0)
    tf_monto = ft.TextField(
        label="Monto Entregado ($)",
        value=format_num_input(saldo_actual),
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        autofocus=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_nota = ft.TextField(
        label="Nota / Medio de pago (opcional)",
        hint_text="Ej: Efectivo, Transferencia",
        on_focus=lambda e: set_active_input(page, e.control),
    )

    def pagar_todo(e):
        tf_monto.value = format_num_input(saldo_actual, zero_as_empty=False)
        tf_monto.error = None
        page.update()

    def confirmar(e):
        try:
            monto = parse_monto(tf_monto.value or "")
        except ValueError:
            tf_monto.error = "Ingresá un monto válido mayor a 0"
            page.update()
            return

        nuevo_saldo = viewmodel.registrar_cobranza(
            cliente.id,
            monto,
            (tf_nota.value or "").strip() or "Cobro en cuenta corriente"
        )
        page.pop_dialog()
        page.update()
        show_snack(page, f"Cobro de {format_ars(monto)} registrado. Saldo restante: {format_ars(nuevo_saldo)}")
        if on_done:
            on_done()

    dlg = ft.AlertDialog(
        title=ft.Text(f"Cobrar a {cliente.nombre_comercio}", weight=ft.FontWeight.BOLD),
        content=ft.Column([
            ft.Container(
                bgcolor=ft.Colors.AMBER_50,
                padding=10,
                border_radius=8,
                content=ft.Text(
                    f"Deuda actual: {format_ars(saldo_actual)}",
                    weight=ft.FontWeight.BOLD,
                    color=ft.Colors.ORANGE_900,
                    size=15,
                ),
            ),
            tf_monto,
            ft.TextButton("Saldar deuda completa", on_click=pagar_todo),
            tf_nota,
        ], tight=True, spacing=10, width=330),
        actions=[
            ft.TextButton("Cancelar", on_click=lambda e: (page.pop_dialog(), page.update())),
            ft.ElevatedButton("Registrar Cobro", on_click=confirmar, bgcolor=ft.Colors.GREEN_700, color=ft.Colors.WHITE),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.show_dialog(dlg)
    page.update()


def open_ajuste_saldo_dialog(page: ft.Page, viewmodel, cliente: Cliente, on_done=None):
    saldo_actual = float(cliente.saldo_deudor or 0.0)
    tf_saldo = ft.TextField(
        label="Nuevo Saldo Total ($)",
        value=format_num_input(saldo_actual, zero_as_empty=False),
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="$ ",
        autofocus=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    tf_nota = ft.TextField(
        label="Motivo del ajuste",
        value="Carga / Ajuste de saldo",
        on_focus=lambda e: set_active_input(page, e.control),
    )

    def guardar(e):
        try:
            nuevo = parse_monto(tf_saldo.value or "0", allow_zero=True)
        except ValueError:
            tf_saldo.error = "Monto inválido"
            page.update()
            return

        viewmodel.ajustar_saldo_manual(cliente.id, nuevo, (tf_nota.value or "").strip() or "Ajuste manual")
        page.pop_dialog()
        page.update()
        show_snack(page, f"Saldo actualizado a {format_ars(nuevo)}")
        if on_done:
            on_done()

    dlg = ft.AlertDialog(
        title=ft.Text(f"Ajustar Saldo: {cliente.nombre_comercio}", weight=ft.FontWeight.BOLD),
        content=ft.Column([
            ft.Text(f"Saldo anterior: {format_ars(saldo_actual)}", size=13, color=ft.Colors.GREY_700),
            tf_saldo,
            tf_nota,
        ], tight=True, spacing=10, width=330),
        actions=[
            ft.TextButton("Cancelar", on_click=lambda e: (page.pop_dialog(), page.update())),
            ft.ElevatedButton("Guardar Saldo", on_click=guardar, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
        ],
    )
    page.show_dialog(dlg)
    page.update()


def open_movimientos_dialog(page: ft.Page, viewmodel, cliente: Cliente):
    movs = viewmodel.get_movimientos_cc(cliente_id=cliente.id, limit=50)
    items = []
    if not movs:
        items.append(ft.Text("No hay movimientos registrados todavía en el libro de cuenta corriente.", color=ft.Colors.GREY_600))
    else:
        for m in movs:
            if m.tipo == "PAGO_COBRANZA":
                color = ft.Colors.GREEN_700
                signo = "-"
                etiqueta = "Pago / Cobro"
            elif m.tipo == "CARGO_FIADO":
                color = ft.Colors.RED_700
                signo = "+"
                etiqueta = "Compra Fiada"
            else:
                color = ft.Colors.BLUE_700
                signo = "+" if m.monto >= 0 else ""
                etiqueta = "Ajuste"

            items.append(
                ft.Container(
                    padding=8,
                    border=ft.Border.all(1, ft.Colors.GREY_200),
                    border_radius=8,
                    content=ft.Row([
                        ft.Column([
                            ft.Text(f"{m.fecha} · {etiqueta}", weight=ft.FontWeight.BOLD, size=12),
                            ft.Text(m.nota or "", size=11, color=ft.Colors.GREY_700),
                        ], expand=True, spacing=2),
                        ft.Column([
                            ft.Text(f"{signo}{format_ars(m.monto)}", weight=ft.FontWeight.BOLD, color=color, size=13),
                            ft.Text(f"Saldo: {format_ars(m.saldo_resultante)}", size=11, color=ft.Colors.GREY_600),
                        ], horizontal_alignment=ft.CrossAxisAlignment.END, spacing=2),
                    ]),
                )
            )

    dlg = ft.AlertDialog(
        title=ft.Text(f"Estado de Cuenta: {cliente.nombre_comercio}", weight=ft.FontWeight.BOLD, size=16),
        content=ft.Container(
            width=360,
            height=360,
            content=ft.Column(controls=items, spacing=6, scroll=ft.ScrollMode.AUTO),
        ),
        actions=[
            ft.TextButton("Cerrar", on_click=lambda e: (page.pop_dialog(), page.update()))
        ],
    )
    page.show_dialog(dlg)
    page.update()


def build_cc_view(page: ft.Page, viewmodel):
    txt_total_calle = ft.Text("$0", size=24, weight=ft.FontWeight.BOLD, color=ft.Colors.ORANGE_900)
    txt_cant_deudores = ft.Text("0 comercios con deuda activa", size=12, color=ft.Colors.GREY_700)

    state = {"query": "", "solo_con_deuda": True}

    tf_search = ft.TextField(
        label="Buscar comercio o cliente...",
        prefix_icon=ft.Icons.SEARCH,
        dense=True,
        on_focus=lambda e: set_active_input(page, e.control),
    )
    sw_solo_deuda = ft.Switch(label="Solo con deuda", value=True)
    list_cc = ft.ListView(expand=True, spacing=8, padding=ft.Padding.symmetric(horizontal=12, vertical=6))

    def enviar_whatsapp_cc(cliente: Cliente):
        movs = viewmodel.get_movimientos_cc(cliente_id=cliente.id, limit=5)
        hoy = datetime.date.today().strftime("%d/%m/%Y")
        lineas = [
            f"Hola *{cliente.nombre_cliente or cliente.nombre_comercio}*, te comparto el resumen de Cuenta Corriente de *{cliente.nombre_comercio}* al {hoy}:",
            f"• *Saldo pendiente actual:* {format_ars(cliente.saldo_deudor)}",
        ]
        if movs:
            lineas.append("\nÚltimos movimientos:")
            for m in movs[:4]:
                pref = "Pago" if m.tipo == "PAGO_COBRANZA" else ("Compra" if m.tipo == "CARGO_FIADO" else "Ajuste")
                lineas.append(f"- {m.fecha} ({pref}): {format_ars(abs(m.monto))} → Saldo {format_ars(m.saldo_resultante)}")
        open_whatsapp(page, cliente.telefono or "", "\n".join(lineas))

    def open_cargar_deuda_existente(e):
        maestros = viewmodel.repository.get_clientes_maestros()
        lv = ft.Column(spacing=5, scroll=ft.ScrollMode.AUTO)
        tf_q = ft.TextField(
            label="Buscar cliente de tu padrón...",
            prefix_icon=ft.Icons.SEARCH,
            autofocus=True,
            dense=True,
        )

        def render(q=""):
            lv.controls.clear()
            ql = (q or "").lower().strip()
            for c in maestros:
                if not ql or ql in (c.nombre_comercio or "").lower() or ql in (c.nombre_cliente or "").lower():
                    lv.controls.append(
                        ft.ListTile(
                            title=ft.Text(c.nombre_comercio, weight=ft.FontWeight.BOLD),
                            subtitle=ft.Text(f"Ruta {c.dia_semana} · Saldo actual: {format_ars(c.saldo_deudor)}"),
                            on_click=lambda ev, cl=c: (
                                page.pop_dialog(),
                                page.update(),
                                open_ajuste_saldo_dialog(page, viewmodel, cl, on_done=refresh),
                            ),
                        )
                    )
            try:
                lv.update()
            except Exception:
                pass

        tf_q.on_change = lambda ev: render(tf_q.value)
        render()

        dlg = ft.AlertDialog(
            title=ft.Text("Asignar / Ajustar Deuda a Cliente"),
            content=ft.Column([tf_q, ft.Container(height=280, content=lv)], width=340, tight=True),
            actions=[ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update()))],
        )
        page.show_dialog(dlg)
        page.update()

    def refresh():
        todos_cc = viewmodel.get_clientes_con_deuda(incluir_habilitados_sin_deuda=not state["solo_con_deuda"])
        total_calle = viewmodel.get_total_deuda_calle()
        con_deuda_count = sum(1 for c in todos_cc if (c.saldo_deudor or 0.0) > 0)

        txt_total_calle.value = format_ars(total_calle)
        txt_cant_deudores.value = f"{con_deuda_count} comercios con deuda activa"

        q = state["query"].lower().strip()
        filtrados = [
            c for c in todos_cc
            if not q
            or q in (c.nombre_comercio or "").lower()
            or q in (c.nombre_cliente or "").lower()
            or q in (c.dia_semana or "").lower()
        ]

        maestros_todos = viewmodel.repository.get_clientes_maestros()
        grupos = {}
        for mc in maestros_todos:
            root_g = mc.cliente_padre_id or mc.id
            grupos.setdefault(root_g, []).append(mc)

        list_cc.controls.clear()
        if not filtrados:
            list_cc.controls.append(
                ft.Container(
                    padding=24,
                    alignment=ft.Alignment(0, 0) if hasattr(ft, "Alignment") else None,
                    content=ft.Column([
                        ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET, size=42, color=ft.Colors.GREY_400),
                        ft.Text("No hay cuentas corrientes para mostrar.", color=ft.Colors.GREY_600, weight=ft.FontWeight.W_500),
                        ft.Text(
                            "Cuando vendas con modalidad 'Fiado' o 'Entrega Parcial', o cargues un saldo inicial, aparecerá acá.",
                            size=12,
                            color=ft.Colors.GREY_500,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
                )
            )
        else:
            for c in filtrados:
                saldo = float(c.saldo_deudor or 0.0)
                root_g = c.cliente_padre_id or c.id
                sucursales_g = grupos.get(root_g, [])
                badge_grupo = None
                if len(sucursales_g) > 1:
                    total_grupo = sum(float(s.saldo_deudor or 0.0) for s in sucursales_g)
                    badge_grupo = ft.Container(
                        bgcolor=ft.Colors.TEAL_50,
                        border=ft.Border.all(1, ft.Colors.TEAL_200),
                        border_radius=6,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                        content=ft.Text(
                            f"Sucursales vinculadas ({len(sucursales_g)}) · Deuda total grupo: {format_ars(total_grupo)}",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=ft.Colors.TEAL_900,
                        ),
                    )

                card_rows = [
                    ft.Row([
                        ft.Column([
                            ft.Text(c.nombre_comercio, weight=ft.FontWeight.BOLD, size=15),
                            ft.Text(
                                f"{c.nombre_cliente or 'Sin encargado'} · Ruta {c.dia_semana}",
                                size=12,
                                color=ft.Colors.GREY_700,
                            ),
                        ], expand=True, spacing=2),
                        ft.Container(
                            bgcolor=ft.Colors.AMBER_100 if saldo > 0 else ft.Colors.GREEN_100,
                            padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                            border_radius=8,
                            content=ft.Text(
                                format_ars(saldo),
                                weight=ft.FontWeight.BOLD,
                                size=15,
                                color=ft.Colors.ORANGE_900 if saldo > 0 else ft.Colors.GREEN_900,
                            ),
                        ),
                    ]),
                ]
                if badge_grupo is not None:
                    card_rows.append(badge_grupo)
                card_rows.append(
                    ft.Row([
                        ft.ElevatedButton(
                            "Cobrar",
                            icon=ft.Icons.PAYMENTS,
                            bgcolor=ft.Colors.GREEN_700,
                            color=ft.Colors.WHITE,
                            disabled=(saldo <= 0),
                            on_click=lambda e, cl=c: open_cobro_dialog(page, viewmodel, cl, on_done=refresh),
                        ),
                        ft.OutlinedButton(
                            "Movimientos",
                            icon=ft.Icons.RECEIPT_LONG,
                            on_click=lambda e, cl=c: open_movimientos_dialog(page, viewmodel, cl),
                        ),
                        ft.IconButton(
                            ft.Icons.CHAT,
                            icon_color=ft.Colors.GREEN_700,
                            tooltip="Enviar estado por WhatsApp",
                            on_click=lambda e, cl=c: enviar_whatsapp_cc(cl),
                        ),
                        ft.IconButton(
                            ft.Icons.EDIT,
                            icon_color=ft.Colors.BLUE_700,
                            tooltip="Ajustar saldo manualmente",
                            on_click=lambda e, cl=c: open_ajuste_saldo_dialog(page, viewmodel, cl, on_done=refresh),
                        ),
                    ], wrap=True, spacing=4)
                )

                card = ft.Container(
                    bgcolor=ft.Colors.WHITE,
                    border=ft.Border.all(1, ft.Colors.AMBER_300 if saldo > 0 else ft.Colors.GREY_300),
                    border_radius=12,
                    padding=12,
                    content=ft.Column(card_rows, spacing=8),
                )
                list_cc.controls.append(card)

        try:
            page.update()
        except Exception:
            pass

    def on_search(e):
        state["query"] = tf_search.value or ""
        refresh()

    def on_toggle(e):
        state["solo_con_deuda"] = bool(sw_solo_deuda.value)
        refresh()

    tf_search.on_change = on_search
    sw_solo_deuda.on_change = on_toggle

    kpi_card = ft.Container(
        bgcolor=ft.Colors.AMBER_50,
        border=ft.Border.all(1, ft.Colors.AMBER_300),
        border_radius=12,
        padding=14,
        margin=ft.Margin.symmetric(horizontal=12, vertical=8),
        content=ft.Column([
            ft.Row([
                ft.Column([
                    ft.Text("Total en la Calle (Cta. Cte.)", size=12, weight=ft.FontWeight.W_600, color=ft.Colors.BROWN_700),
                    txt_total_calle,
                    txt_cant_deudores,
                ], expand=True, spacing=2),
                ft.ElevatedButton(
                    "+ Cargar Deuda",
                    icon=ft.Icons.ADD,
                    bgcolor=ft.Colors.AMBER_800,
                    color=ft.Colors.WHITE,
                    on_click=open_cargar_deuda_existente,
                ),
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ]),
    )

    filtros_bar = ft.Container(
        padding=ft.Padding.symmetric(horizontal=12, vertical=2),
        content=ft.Column([
            tf_search,
            ft.Row([sw_solo_deuda], alignment=ft.MainAxisAlignment.END),
        ], spacing=4),
    )

    root = ft.Column(
        expand=True,
        spacing=2,
        controls=[kpi_card, filtros_bar, list_cc],
    )
    refresh()
    return root, refresh
