import flet as ft
from domain.models import Cliente
from typing import Callable

class ClientCard(ft.UserControl):
    def __init__(self, cliente: Cliente, on_status_change: Callable[[Cliente], None] = None, on_edit: Callable[[Cliente], None] = None):
        super().__init__()
        self.cliente = cliente
        self.on_status_change = on_status_change
        self.on_edit = on_edit

    def get_bg_color(self):
        if self.cliente.estado_visita == "COMPRO":
            return ft.colors.GREEN_50
        elif self.cliente.estado_visita == "NO_COMPRO":
            return ft.colors.RED_50
        return ft.colors.WHITE

    def build(self):
        self.tf_importe = ft.TextField(
            label="Importe Venta ($)",
            value=str(self.cliente.importe_venta) if self.cliente.importe_venta > 0 else "",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix_text="$ ",
            expand=True
        )
        
        self.sw_cuenta = ft.Switch(
            label="Cuenta Corriente",
            value=bool(self.cliente.cuenta_corriente)
        )
        
        self.txt_saldo = ft.Text(f"Saldo Deudor: ${self.cliente.saldo_deudor or 0.0}", color=ft.colors.RED_400)
        
        def save_compro(e):
            val = self.tf_importe.value
            if val:
                try:
                    self.cliente.importe_venta = float(val)
                    self.cliente.estado_visita = "COMPRO"
                    self.cliente.cuenta_corriente = 1 if self.sw_cuenta.value else 0
                    if self.on_status_change:
                        self.on_status_change(self.cliente)
                    self.update_visuals()
                except ValueError:
                    self.tf_importe.error_text = "Monto inválido"
                    self.update()

        def save_no_compro(e):
            self.cliente.estado_visita = "NO_COMPRO"
            self.cliente.importe_venta = 0.0
            self.cliente.cuenta_corriente = 1 if self.sw_cuenta.value else 0
            self.tf_importe.value = ""
            if self.on_status_change:
                self.on_status_change(self.cliente)
            self.update_visuals()

        self.btn_compro = ft.ElevatedButton("Compró", on_click=save_compro, bgcolor=ft.colors.GREEN_100, color=ft.colors.GREEN_900)
        self.btn_no_compro = ft.OutlinedButton("No Compró", on_click=save_no_compro, icon=ft.icons.CANCEL, icon_color=ft.colors.RED_500)
        
        self.details_container = ft.Column(
            controls=[
                self.txt_saldo,
                ft.Row([self.tf_importe, self.sw_cuenta]),
                ft.Row([self.btn_compro, self.btn_no_compro], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
            ],
            visible=False
        )

        def toggle_details(e):
            self.details_container.visible = not self.details_container.visible
            self.icon_expand.name = ft.icons.KEYBOARD_ARROW_UP if self.details_container.visible else ft.icons.KEYBOARD_ARROW_DOWN
            self.update()

        def handle_edit(e):
            if self.on_edit:
                self.on_edit(self.cliente)

        self.icon_expand = ft.Icon(ft.icons.KEYBOARD_ARROW_DOWN)
        
        header = ft.ListTile(
            title=ft.Text(self.cliente.nombre_comercio, weight=ft.FontWeight.BOLD),
            subtitle=ft.Text(f"{self.cliente.ubicacion}"),
            leading=ft.Icon(ft.icons.STORE, color=ft.colors.BLUE_GREY_400),
            trailing=ft.Row([
                ft.IconButton(ft.icons.EDIT, on_click=handle_edit, icon_color=ft.colors.BLUE_400),
                self.icon_expand,
                ft.Icon(ft.icons.DRAG_HANDLE, color=ft.colors.GREY_400)
            ], tight=True),
            on_click=toggle_details
        )

        self.card_container = ft.Container(
            content=ft.Column([header, self.details_container]),
            bgcolor=self.get_bg_color(),
            border_radius=10,
            padding=10,
            border=ft.border.all(1, ft.colors.GREY_300),
            margin=ft.margin.only(bottom=5)
        )

        return ft.Draggable(
            group="clientes",
            data=str(self.cliente.id),
            content=self.card_container,
            content_feedback=ft.Container(
                content=ft.Text(self.cliente.nombre_comercio, size=16, weight=ft.FontWeight.BOLD),
                bgcolor=ft.colors.BLUE_200,
                padding=15,
                border_radius=10,
                shadow=ft.BoxShadow(blur_radius=5, color=ft.colors.BLACK26)
            )
        )

    def update_visuals(self):
        self.card_container.bgcolor = self.get_bg_color()
        self.details_container.visible = False
        self.icon_expand.name = ft.icons.KEYBOARD_ARROW_DOWN
        self.update()
