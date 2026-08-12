import flet as ft
from presentation.client_card import ClientCard
from presentation.client_form import show_client_form
from domain.calculations import calcular_progreso_barra, calcular_ganancia_neta

def get_day_view(page: ft.Page, dia_semana: str, viewmodel):
    clientes_list = ft.ListView(expand=1, spacing=5, padding=10)
    
    txt_progreso = ft.Text(weight=ft.FontWeight.BOLD, size=16, color=ft.colors.BLUE_900)
    txt_neto = ft.Text(size=12, color=ft.colors.GREEN_700)
    pb = ft.ProgressBar(height=12, border_radius=6, color=ft.colors.AMBER_400, bgcolor=ft.colors.BLUE_GREY_100)

    def update_progress():
        ventas_totales = sum(c.importe_venta for c in viewmodel.clientes_actuales if c.estado_visita == "COMPRO")
        progreso = calcular_progreso_barra(ventas_totales, viewmodel.objetivo_diario)
        neto = calcular_ganancia_neta(ventas_totales, viewmodel.porcentaje_comision)
        
        txt_progreso.value = f"Ventas: ${ventas_totales:,.0f} / Objetivo: ${viewmodel.objetivo_diario:,.0f}"
        txt_neto.value = f"Ganancia Neta (Bolsillo): ${neto:,.0f}"
        pb.value = progreso
        pb.color = ft.colors.GREEN_500 if progreso >= 1.0 else ft.colors.AMBER_500
        
        try:
            txt_progreso.update()
            txt_neto.update()
            pb.update()
        except Exception:
            pass 

    def on_edit_goal(e):
        tf_goal = ft.TextField(
            label="Nuevo Objetivo Diario ($)", 
            value=str(int(viewmodel.objetivo_diario)), 
            keyboard_type=ft.KeyboardType.NUMBER
        )
        
        def save_goal(e):
            try:
                viewmodel.objetivo_diario = float(tf_goal.value)
                update_progress()
                page.dialog.open = False
                page.update()
            except ValueError:
                tf_goal.error_text = "Monto inválido"
                page.update()

        def close_dlg(e):
            page.dialog.open = False
            page.update()

        page.dialog = ft.AlertDialog(
            title=ft.Text("Editar Objetivo Diario"),
            content=tf_goal,
            actions=[
                ft.TextButton("Cancelar", on_click=close_dlg),
                ft.ElevatedButton("Guardar", on_click=save_goal)
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.dialog.open = True
        page.update()

    card_progreso = ft.Container(
        content=ft.Column([
            ft.Row([
                ft.Column([txt_progreso, txt_neto]),
                ft.IconButton(ft.icons.EDIT, on_click=on_edit_goal, icon_color=ft.colors.BLUE_900, tooltip="Editar Objetivo", icon_size=20)
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            pb
        ]),
        padding=15,
        bgcolor=ft.colors.BLUE_50,
        border_radius=10,
        margin=ft.margin.all(10)
    )

    def _handle_status_change(c):
        viewmodel.repository.actualizar_cliente(c)
        update_progress()

    def refresh_list():
        viewmodel.cargar_clientes_por_dia(dia_semana)
        clientes_list.controls.clear()
        
        clientes = viewmodel.clientes_actuales
        
        def on_accept(e):
            src_control = page.get_control(e.src_id)
            id_cliente_movido = int(src_control.data)
            
            pos_anterior = e.control.data["pos_anterior"]
            pos_siguiente = e.control.data["pos_siguiente"]
            
            viewmodel.mover_cliente(id_cliente_movido, pos_anterior, pos_siguiente, dia_semana)
            refresh_list()
            
        def on_will_accept(e):
            e.control.content.border = ft.border.all(2, ft.colors.BLUE_200)
            e.control.content.bgcolor = ft.colors.BLUE_50
            e.control.update()
            
        def on_leave(e):
            e.control.content.border = None
            e.control.content.bgcolor = None
            e.control.update()

        def create_target(pos_ant, pos_sig):
            return ft.DragTarget(
                group="clientes",
                content=ft.Container(height=15, border_radius=5),
                data={"pos_anterior": pos_ant, "pos_siguiente": pos_sig},
                on_accept=on_accept,
                on_will_accept=on_will_accept,
                on_leave=on_leave
            )

        if len(clientes) > 0:
            clientes_list.controls.append(create_target(0.0, clientes[0].sort_position))
        
        for i, cliente in enumerate(clientes):
            card = ClientCard(
                cliente=cliente,
                on_status_change=_handle_status_change,
                on_edit=lambda c: show_client_form(page, viewmodel.repository, cliente=c, on_saved=refresh_list)
            )
            clientes_list.controls.append(card)
            
            pos_ant = cliente.sort_position
            pos_sig = clientes[i+1].sort_position if i < len(clientes) - 1 else pos_ant + 100.0
            clientes_list.controls.append(create_target(pos_ant, pos_sig))
        
        update_progress()
        page.update()

    refresh_list()
    
    def on_add_click(e):
        def open_new_client(e):
            if page.dialog:
                page.dialog.open = False
                page.update()
            from domain.models import Cliente
            nuevo_cliente = Cliente(
                id=None, dia_semana=dia_semana, codigo_cliente="", nombre_cliente="",
                nombre_comercio="", ubicacion="", hora_apertura="", hora_cierre="",
                cuenta_corriente=0, saldo_deudor=0.0, estado_visita="PENDIENTE",
                importe_venta=0.0, sort_position=0.0, sincronizado=0, ultima_modificacion=""
            )
            show_client_form(page, viewmodel.repository, cliente=nuevo_cliente, on_saved=refresh_list)

        if dia_semana == "SABADO":
            def open_search_existing(e):
                page.dialog.open = False
                page.update()
                
                todos = viewmodel.repository.get_all_clientes()
                clientes_busqueda = [c for c in todos if c.dia_semana != "SABADO"]
                
                lv_results = ft.ListView(height=300, spacing=5)
                tf_search = ft.TextField(
                    label="Buscar cliente...", 
                    prefix_icon=ft.icons.SEARCH,
                    autofocus=True
                )
                
                def render_results(query=""):
                    lv_results.controls.clear()
                    q = query.lower()
                    for c in clientes_busqueda:
                        match = False
                        if q in (c.nombre_cliente or "").lower(): match = True
                        if q in (c.nombre_comercio or "").lower(): match = True
                        if q in (c.codigo_cliente or "").lower(): match = True
                        
                        if match or not q:
                            def make_on_click(client_obj):
                                return lambda e: duplicate_for_saturday(client_obj)
                            
                            lv_results.controls.append(
                                ft.ListTile(
                                    title=ft.Text(f"{c.nombre_comercio or 'Sin comercio'}"),
                                    subtitle=ft.Text(f"{c.nombre_cliente} | Ruta: {c.dia_semana}"),
                                    on_click=make_on_click(c)
                                )
                            )
                    try:
                        lv_results.update()
                    except Exception:
                        pass

                def on_search_change(e):
                    render_results(tf_search.value)

                tf_search.on_change = on_search_change
                
                def duplicate_for_saturday(c_obj):
                    from domain.models import Cliente
                    nuevo_c = Cliente(
                        id=None, dia_semana="SABADO", codigo_cliente=c_obj.codigo_cliente,
                        nombre_cliente=c_obj.nombre_cliente, nombre_comercio=c_obj.nombre_comercio,
                        ubicacion=c_obj.ubicacion, hora_apertura=c_obj.hora_apertura, hora_cierre=c_obj.hora_cierre,
                        cuenta_corriente=c_obj.cuenta_corriente, saldo_deudor=c_obj.saldo_deudor,
                        estado_visita="PENDIENTE", importe_venta=0.0, sort_position=0.0,
                        sincronizado=0, ultima_modificacion=""
                    )
                    viewmodel.repository.insertar_cliente(nuevo_c)
                    page.dialog.open = False
                    refresh_list()
                    page.update()
                
                render_results()

                def close_dlg(e):
                    page.dialog.open = False
                    page.update()

                dlg = ft.AlertDialog(
                    title=ft.Text("Buscar Cliente Existente"),
                    content=ft.Column([tf_search, lv_results], width=350, tight=True),
                    actions=[ft.TextButton("Cancelar", on_click=close_dlg)]
                )
                page.dialog = dlg
                dlg.open = True
                page.update()
                
            page.dialog = ft.AlertDialog(
                title=ft.Text("Agregar Visita"),
                actions=[
                    ft.ElevatedButton("Cliente Nuevo", on_click=open_new_client),
                    ft.ElevatedButton("Cliente Existente", on_click=open_search_existing)
                ]
            )
            page.dialog.open = True
            page.update()
        else:
            open_new_client(None)

    return ft.View(
        f"/day/{dia_semana}",
        [
            ft.AppBar(
                title=ft.Text(f"Ruta: {dia_semana}"), 
                bgcolor=ft.colors.BLUE_800, 
                color=ft.colors.WHITE,
                actions=[
                    ft.IconButton(ft.icons.ADD, on_click=on_add_click, icon_color=ft.colors.WHITE)
                ]
            ),
            card_progreso,
            clientes_list
        ]
    )
