import flet as ft
from domain.models import Cliente
from data.client_repository import ClientRepository

def show_client_form(page: ft.Page, repository: ClientRepository, cliente: Cliente = None, on_saved=None):
    is_editing = cliente.id is not None if cliente else False
    if not cliente:
        cliente = Cliente(
            id=None, dia_semana="LUNES", codigo_cliente="", nombre_cliente="",
            nombre_comercio="", ubicacion="", hora_apertura="", hora_cierre="",
            cuenta_corriente=0, saldo_deudor=0.0, estado_visita="PENDIENTE",
            importe_venta=0.0, sort_position=0.0, sincronizado=0, ultima_modificacion=""
        )

    tf_comercio = ft.TextField(label="Nombre Comercio", value=cliente.nombre_comercio)
    tf_nombre = ft.TextField(label="Nombre Cliente", value=cliente.nombre_cliente)
    tf_codigo = ft.TextField(label="Código", value=cliente.codigo_cliente)
    tf_ubicacion = ft.TextField(label="Ubicación / Dirección", value=cliente.ubicacion)
    
    dd_dia = ft.Dropdown(
        label="Día de la Semana",
        value=cliente.dia_semana,
        options=[
            ft.dropdown.Option("LUNES"),
            ft.dropdown.Option("MARTES"),
            ft.dropdown.Option("MIERCOLES"),
            ft.dropdown.Option("JUEVES"),
            ft.dropdown.Option("VIERNES"),
            ft.dropdown.Option("SABADO")
        ]
    )

    def close_dlg(e):
        page.dialog.open = False
        page.update()

    def save_cliente(e):
        cliente.nombre_comercio = tf_comercio.value
        cliente.nombre_cliente = tf_nombre.value
        cliente.codigo_cliente = tf_codigo.value
        cliente.ubicacion = tf_ubicacion.value
        cliente.dia_semana = dd_dia.value
        
        if is_editing:
            repository.update_full_cliente(cliente)
        else:
            repository.insertar_cliente(cliente)
            
        page.dialog.open = False
        page.update()
        if on_saved:
            on_saved()

    dialog = ft.AlertDialog(
        title=ft.Text("Editar Cliente" if is_editing else "Nuevo Cliente"),
        content=ft.Column([
            tf_comercio, tf_nombre, tf_codigo, tf_ubicacion, dd_dia
        ], tight=True, scroll=ft.ScrollMode.AUTO),
        actions=[
            ft.TextButton("Cancelar", on_click=close_dlg),
            ft.ElevatedButton("Guardar", on_click=save_cliente)
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    page.dialog = dialog
    dialog.open = True
    page.update()
