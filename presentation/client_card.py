import flet as ft
from typing import Callable, Optional
from domain.models import Cliente
from presentation.helpers import (
    set_active_input,
    get_active_input,
    format_ars,
    format_num_input,
    parse_monto,
    open_whatsapp,
    open_maps,
)


MOTIVOS_NO_COMPRA = [
    ("Cerrado", ft.Icons.DOOR_BACK_DOOR),
    ("Tiene Stock", ft.Icons.INVENTORY_2),
    ("Sin Dinero", ft.Icons.MONEY_OFF),
    ("No Estaba Encargado", ft.Icons.PERSON_OFF),
    ("Otro", ft.Icons.MORE_HORIZ),
]


class ClientCard(ft.Container):
    def __init__(
        self,
        cliente: Cliente,
        on_save_sale: Callable[[Cliente, float, str, float], None],
        on_add_extra: Callable[[Cliente, float, bool], None],
        on_no_compra: Callable[[Cliente, str], None],
        on_cobrar_cc: Optional[Callable[[Cliente], None]] = None,
        on_edit: Optional[Callable[[Cliente], None]] = None,
        on_delete: Optional[Callable[[Cliente], None]] = None,
        on_reset_visita: Optional[Callable[[Cliente], None]] = None,
        enable_drag: bool = True,
    ):
        self.cliente = cliente
        self.on_save_sale = on_save_sale
        self.on_add_extra = on_add_extra
        self.on_no_compra = on_no_compra
        self.on_cobrar_cc = on_cobrar_cc
        self.on_edit = on_edit
        self.on_delete = on_delete
        self.on_reset_visita = on_reset_visita
        self.enable_drag = enable_drag
        self._details_built = False

        self._build_ui()

        super().__init__(
            content=ft.Column([self.header, self.details_container], spacing=4),
            bgcolor=self.get_bg_color(),
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
            border=ft.Border.all(1, self.get_border_color()),
            margin=ft.Margin.only(bottom=8),
            on_long_press=self._handle_long_press,
        )

    def safe_update(self):
        try:
            if self.page:
                self.update()
        except Exception:
            pass

    def _handle_long_press(self, e):
        if self.on_delete:
            self.on_delete(self.cliente)

    def get_bg_color(self):
        if self.cliente.estado_visita == "COMPRO":
            return ft.Colors.GREEN_50
        elif self.cliente.estado_visita == "NO_COMPRO":
            return ft.Colors.RED_50
        return ft.Colors.WHITE

    def get_border_color(self):
        if self.cliente.estado_visita == "COMPRO":
            return ft.Colors.GREEN_300
        elif self.cliente.estado_visita == "NO_COMPRO":
            return ft.Colors.RED_200
        if int(self.cliente.es_fuera_de_ruta or 0) == 1:
            return ft.Colors.INDIGO_300
        return ft.Colors.GREY_300

    def _build_badge(self, text: str, bg_color, text_color):
        return ft.Container(
            content=ft.Text(text, size=11, weight=ft.FontWeight.BOLD, color=text_color),
            bgcolor=bg_color,
            padding=ft.Padding.symmetric(horizontal=7, vertical=2),
            border_radius=6,
        )

    def _ensure_details_built(self):
        """Construcción diferida (Lazy) de inputs y acciones al expandir la tarjeta."""
        if self._details_built:
            return
        self._details_built = True
        c = self.cliente
        saldo = float(c.saldo_deudor or 0.0)

        def _track_focus(e):
            if self.page:
                set_active_input(self.page, e.control)

        if c.estado_visita == "COMPRO":
            if (c.monto_fiado_hoy or 0.0) > 0 and (c.monto_contado_hoy or 0.0) > 0:
                modalidad_inicial = "PARCIAL"
            elif (c.monto_fiado_hoy or 0.0) > 0:
                modalidad_inicial = "CUENTA_CORRIENTE"
            else:
                modalidad_inicial = "CONTADO"
        else:
            modalidad_inicial = "CONTADO"

        self.tf_importe = ft.TextField(
            label="Importe Venta ($)",
            value=format_num_input(c.importe_venta),
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            expand=True,
            dense=True,
            on_focus=_track_focus,
        )

        self.tf_entregado = ft.TextField(
            label="¿Cuánto entregó hoy? ($)",
            value=format_num_input(c.monto_contado_hoy) if modalidad_inicial == "PARCIAL" else "",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            dense=True,
            visible=(modalidad_inicial == "PARCIAL"),
            on_focus=_track_focus,
        )
        self.txt_fiado_preview = ft.Text(
            "",
            size=11,
            color=ft.Colors.ORANGE_900,
            weight=ft.FontWeight.W_600,
            visible=(modalidad_inicial == "PARCIAL"),
        )

        def update_parcial_preview(e=None):
            es_parcial = self.rg_modalidad.value == "PARCIAL"
            self.tf_entregado.visible = es_parcial
            self.txt_fiado_preview.visible = es_parcial
            if es_parcial:
                try:
                    tot = parse_monto(self.tf_importe.value or "0", allow_zero=True)
                    ent = parse_monto(self.tf_entregado.value or "0", allow_zero=True)
                    resta = round(max(0.0, tot - ent), 2)
                    self.txt_fiado_preview.value = f"Queda fiado en Cta. Cte.: {format_ars(resta)}"
                except ValueError:
                    self.txt_fiado_preview.value = "Ingresá montos válidos para calcular el saldo."
            self.safe_update()

        self.tf_importe.on_change = lambda e: update_parcial_preview() if self.rg_modalidad.value == "PARCIAL" else None
        self.tf_entregado.on_change = update_parcial_preview

        self.rg_modalidad = ft.RadioGroup(
            value=modalidad_inicial,
            on_change=update_parcial_preview,
            content=ft.Row([
                ft.Radio(value="CONTADO", label="Contado / Transf."),
                ft.Radio(value="CUENTA_CORRIENTE", label="Fiado (Cta. Cte.)"),
                ft.Radio(value="PARCIAL", label="Entrega Parcial"),
            ], wrap=True, spacing=4),
        )

        self.banner_deuda = ft.Container(
            visible=(saldo > 0 or bool(c.cuenta_corriente)),
            bgcolor=ft.Colors.AMBER_50 if saldo > 0 else ft.Colors.BLUE_GREY_50,
            border=ft.Border.all(1, ft.Colors.AMBER_300 if saldo > 0 else ft.Colors.BLUE_GREY_200),
            border_radius=8,
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            content=ft.Row([
                ft.Icon(
                    ft.Icons.ACCOUNT_BALANCE_WALLET,
                    color=ft.Colors.ORANGE_800 if saldo > 0 else ft.Colors.BLUE_GREY_600,
                    size=18,
                ),
                ft.Text(
                    f"Saldo Deudor: {format_ars(saldo)}" if saldo > 0 else "Cta. Cte. habilitada (Sin deuda)",
                    color=ft.Colors.ORANGE_900 if saldo > 0 else ft.Colors.BLUE_GREY_800,
                    weight=ft.FontWeight.BOLD,
                    size=12,
                    expand=True,
                ),
                ft.ElevatedButton(
                    "Cobrar",
                    icon=ft.Icons.PAYMENTS,
                    visible=(saldo > 0),
                    bgcolor=ft.Colors.AMBER_700,
                    color=ft.Colors.WHITE,
                    on_click=lambda e: self.on_cobrar_cc(self.cliente) if self.on_cobrar_cc else None,
                ),
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
        )

        has_notas = bool((c.notas or "").strip())
        self.banner_notas = ft.Container(
            visible=has_notas,
            bgcolor=ft.Colors.YELLOW_50,
            border=ft.Border.all(1, ft.Colors.YELLOW_400),
            border_radius=8,
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            content=ft.Row([
                ft.Icon(ft.Icons.EDIT_NOTE if hasattr(ft.Icons, "EDIT_NOTE") else ft.Icons.INFO_OUTLINE, size=16, color=ft.Colors.AMBER_900),
                ft.Text(c.notas or "", size=12, color=ft.Colors.BROWN_800, expand=True),
            ], spacing=6),
        )

        def save_compro(e):
            if not (self.tf_importe.value or "").strip():
                self.tf_importe.error = "Ingresá un importe"
                self.safe_update()
                return
            try:
                importe = parse_monto(self.tf_importe.value)
            except ValueError:
                self.tf_importe.error = "Monto inválido"
                self.safe_update()
                return

            self.tf_importe.error = None
            modalidad = self.rg_modalidad.value or "CONTADO"
            entregado = 0.0
            if modalidad == "PARCIAL":
                try:
                    entregado = parse_monto(self.tf_entregado.value or "0", allow_zero=True)
                    if entregado < 0 or entregado >= importe:
                        self.tf_entregado.error = "Debe ser menor al total (sino elegí Contado)"
                        self.safe_update()
                        return
                except ValueError:
                    self.tf_entregado.error = "Monto inválido"
                    self.safe_update()
                    return
                self.tf_entregado.error = None

            set_active_input(self.page, None)
            self.on_save_sale(self.cliente, importe, modalidad, entregado)

        def open_motivo_no_compra(e):
            if not self.page:
                self.on_no_compra(self.cliente, "Otro")
                return

            def elegir(motivo: str):
                set_active_input(self.page, None)
                self.page.pop_dialog()
                self.page.update()
                self.on_no_compra(self.cliente, motivo)

            botones = [
                ft.ElevatedButton(
                    motivo,
                    icon=icono,
                    on_click=lambda ev, m=motivo: elegir(m),
                    bgcolor=ft.Colors.RED_50,
                    color=ft.Colors.RED_900,
                )
                for motivo, icono in MOTIVOS_NO_COMPRA
            ]
            dlg = ft.AlertDialog(
                title=ft.Text("¿Por qué no compró?", weight=ft.FontWeight.BOLD),
                content=ft.Column(botones, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH, spacing=8),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda ev: (self.page.pop_dialog(), self.page.update()))
                ],
            )
            self.page.show_dialog(dlg)
            self.page.update()

        self.btn_compro = ft.ElevatedButton(
            "Confirmar Venta",
            icon=ft.Icons.CHECK_CIRCLE,
            on_click=save_compro,
            bgcolor=ft.Colors.GREEN_700,
            color=ft.Colors.WHITE,
            expand=True,
        )
        self.btn_no_compro = ft.OutlinedButton(
            "No Compró",
            icon=ft.Icons.CANCEL,
            icon_color=ft.Colors.RED_600,
            on_click=open_motivo_no_compra,
        )
        self.btn_volver_pendiente = ft.TextButton(
            "Volver a Pendiente",
            icon=ft.Icons.UNDO,
            icon_color=ft.Colors.BLUE_GREY_700,
            visible=(c.estado_visita != "PENDIENTE" and self.on_reset_visita is not None),
            on_click=lambda e: (
                set_active_input(self.page, None),
                self.on_reset_visita(self.cliente),
            ) if self.on_reset_visita else None,
        )

        self.tf_extra = ft.TextField(
            label="Sumar monto extra ($)",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            expand=True,
            dense=True,
            on_focus=_track_focus,
        )
        self.sw_extra_cc = ft.Switch(label="A Cta. Cte.", value=False)

        def save_extra(e):
            if not (self.tf_extra.value or "").strip():
                self.tf_extra.error = "Ingresá monto"
                self.safe_update()
                return
            try:
                monto = parse_monto(self.tf_extra.value)
            except ValueError:
                self.tf_extra.error = "Inválido"
                self.safe_update()
                return

            self.tf_extra.error = None
            set_active_input(self.page, None)
            self.on_add_extra(self.cliente, monto, bool(self.sw_extra_cc.value))

        self.row_extra = ft.Container(
            content=ft.Column([
                ft.Text("¿Pidió más mercadería hoy? (+ Agregado Extra)", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
                ft.Row([self.tf_extra, self.sw_extra_cc], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.ElevatedButton(
                    "Sumar al Pedido del Día",
                    icon=ft.Icons.ADD_SHOPPING_CART,
                    on_click=save_extra,
                    bgcolor=ft.Colors.BLUE_700,
                    color=ft.Colors.WHITE,
                ),
            ], spacing=6),
            bgcolor=ft.Colors.BLUE_50,
            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
            border_radius=8,
            visible=(c.estado_visita == "COMPRO"),
        )

        acciones_calle = ft.Row([
            ft.TextButton(
                "WhatsApp",
                icon=ft.Icons.CHAT,
                icon_color=ft.Colors.GREEN_700,
                on_click=lambda e: open_whatsapp(self.page, c.telefono or ""),
            ),
            ft.TextButton(
                "Mapa",
                icon=ft.Icons.MAP,
                icon_color=ft.Colors.BLUE_700,
                on_click=lambda e: open_maps(
                    self.page,
                    c.ubicacion or "",
                    c.nombre_comercio or "",
                    latitud=c.latitud,
                    longitud=c.longitud,
                    mapa_url=c.mapa_url or "",
                ),
            ),
            ft.TextButton(
                "Editar",
                icon=ft.Icons.EDIT,
                on_click=lambda e: self.on_edit(self.cliente) if self.on_edit else None,
            ),
            ft.TextButton(
                "Eliminar",
                icon=ft.Icons.DELETE,
                icon_color=ft.Colors.RED_600,
                on_click=lambda e: self.on_delete(self.cliente) if self.on_delete else None,
            ),
        ], wrap=True, spacing=2)

        self.details_container.controls = [
            ft.Divider(height=6),
            self.banner_notas,
            self.banner_deuda,
            acciones_calle,
            self.tf_importe,
            ft.Text("Modalidad de Pago:", size=12, weight=ft.FontWeight.W_600, color=ft.Colors.GREY_800),
            self.rg_modalidad,
            self.tf_entregado,
            self.txt_fiado_preview,
            ft.Row([self.btn_compro, self.btn_no_compro], spacing=8),
            self.btn_volver_pendiente,
            self.row_extra,
        ]

    def _build_ui(self):
        c = self.cliente

        badges = []
        if int(c.es_fuera_de_ruta or 0) == 1:
            origen = c.dia_origen or "Otro día"
            badges.append(
                self._build_badge(f"Fuera de Ruta ({origen})", ft.Colors.INDIGO_100, ft.Colors.INDIGO_900)
            )
        if c.cliente_padre_id:
            badges.append(
                self._build_badge("Sucursal", ft.Colors.TEAL_100, ft.Colors.TEAL_900)
            )
        if c.estado_visita == "COMPRO":
            msg_venta = f"Compró {format_ars(c.importe_venta)}"
            if (c.monto_fiado_hoy or 0.0) > 0:
                msg_venta += f" (Fiado {format_ars(c.monto_fiado_hoy)})"
            badges.append(self._build_badge(msg_venta, ft.Colors.GREEN_200, ft.Colors.GREEN_900))
        elif c.estado_visita == "NO_COMPRO":
            motivo = c.motivo_no_compra or "Sin motivo"
            badges.append(self._build_badge(f"No compró: {motivo}", ft.Colors.RED_200, ft.Colors.RED_900))

        saldo = float(c.saldo_deudor or 0.0)
        if saldo > 0:
            badges.append(self._build_badge(f"Deuda CC: {format_ars(saldo)}", ft.Colors.AMBER_200, ft.Colors.ORANGE_900))

        self.details_container = ft.Column(spacing=8, visible=False)
        self.icon_expand = ft.Icon(ft.Icons.KEYBOARD_ARROW_DOWN)

        def toggle_details(e):
            for ctrl in [self, self.details_container, self.icon_expand]:
                if hasattr(ctrl, "_frozen"):
                    try:
                        del ctrl._frozen
                    except Exception:
                        pass
            if not self._details_built:
                self._ensure_details_built()
            self.details_container.visible = not self.details_container.visible
            self.icon_expand.name = (
                ft.Icons.KEYBOARD_ARROW_UP if self.details_container.visible else ft.Icons.KEYBOARD_ARROW_DOWN
            )
            self.safe_update()

            active = get_active_input(self.page)
            card_inputs = (
                getattr(self, "tf_importe", None),
                getattr(self, "tf_extra", None),
                getattr(self, "tf_entregado", None),
            )
            if not self.details_container.visible:
                if active in card_inputs and active is not None:
                    set_active_input(self.page, None)
            else:
                if active not in card_inputs:
                    set_active_input(self.page, None)

        leading_icon = ft.Icons.STORE
        leading_color = ft.Colors.BLUE_GREY_500
        if c.estado_visita == "COMPRO":
            leading_icon = ft.Icons.CHECK_CIRCLE
            leading_color = ft.Colors.GREEN_600
        elif c.estado_visita == "NO_COMPRO":
            leading_icon = ft.Icons.CANCEL
            leading_color = ft.Colors.RED_500

        sub_parts = []
        if c.nombre_cliente:
            sub_parts.append(c.nombre_cliente)
        if c.ubicacion:
            sub_parts.append(c.ubicacion)
        if c.hora_apertura or c.hora_cierre:
            sub_parts.append(f"{c.hora_apertura or '?'} - {c.hora_cierre or '?'}")
        sub_text = " · ".join(sub_parts) if sub_parts else "Tocá para cargar venta o ver opciones"

        subtitle_controls = [ft.Text(sub_text, size=12, color=ft.Colors.GREY_700)]
        if badges:
            subtitle_controls.append(ft.Row(badges, wrap=True, spacing=4))

        trailing_controls = [self.icon_expand]
        if self.enable_drag:
            trailing_controls.append(
                ft.ReorderableDragHandle(
                    content=ft.Container(
                        content=ft.Icon(ft.Icons.DRAG_HANDLE, color=ft.Colors.GREY_500, size=24),
                        padding=ft.Padding.symmetric(horizontal=4, vertical=6),
                    )
                )
            )

        self.header = ft.ListTile(
            content_padding=ft.Padding.symmetric(horizontal=4, vertical=0),
            leading=ft.Icon(leading_icon, color=leading_color, size=28),
            title=ft.Text(c.nombre_comercio or "Sin Nombre", weight=ft.FontWeight.BOLD, size=15),
            subtitle=ft.Column(subtitle_controls, spacing=4),
            trailing=ft.Row(trailing_controls, tight=True, spacing=2),
            on_click=toggle_details,
            on_long_press=self._handle_long_press,
        )
