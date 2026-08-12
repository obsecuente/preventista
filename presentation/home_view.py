import flet as ft
from domain.calculations import calcular_ganancia_neta, calcular_progreso_barra

def get_home_view(page: ft.Page, viewmodel):
    dias = ["LUNES", "MARTES", "MIERCOLES", "JUEVES", "VIERNES"]
    
    def on_cerrar_semana(e):
        def confirmar(e):
            viewmodel.cerrar_semana()
            page.dialog.open = False
            update_dashboard()
            page.update()

        def cancelar(e):
            page.dialog.open = False
            page.update()

        page.dialog = ft.AlertDialog(
            title=ft.Text("Confirmar Cierre"),
            content=ft.Text("¿Estás seguro de cerrar la semana? Todo lo vendido se guardará en el histórico del mes y las tarjetas se reiniciarán a $0 para arrancar limpios el lunes."),
            actions=[
                ft.TextButton("Cancelar", on_click=cancelar),
                ft.ElevatedButton("Sí, Cerrar Semana", on_click=confirmar, bgcolor=ft.colors.RED_400, color=ft.colors.WHITE)
            ]
        )
        page.dialog.open = True
        page.update()
        
    dashboard_container = ft.Column()

    def update_dashboard():
        dashboard_container.controls.clear()
        
        ventas_semana = viewmodel.get_totales_semana_actual()
        ventas_historico = viewmodel.get_historico_mes()
        ventas_mes = ventas_semana + ventas_historico
        
        neto_semana = calcular_ganancia_neta(ventas_semana)
        neto_mes = calcular_ganancia_neta(ventas_mes)
        
        obj_semanal = viewmodel.objetivo_diario * 5
        obj_mensual = obj_semanal * 4
        
        prog_sem = calcular_progreso_barra(ventas_semana, obj_semanal)
        prog_mes = calcular_progreso_barra(ventas_mes, obj_mensual)
        
        card = ft.Container(
            content=ft.Column([
                ft.Text("Dashboard Financiero", weight=ft.FontWeight.BOLD, size=20, color=ft.colors.BLUE_900),
                
                # Semanal
                ft.Text(f"Semana: ${ventas_semana:,.0f} / ${obj_semanal:,.0f}", weight=ft.FontWeight.BOLD),
                ft.Text(f"Ganancia Neta (Bolsillo): ${neto_semana:,.0f}", size=12, color=ft.colors.GREEN_700),
                ft.ProgressBar(value=prog_sem, color=ft.colors.BLUE_400, bgcolor=ft.colors.BLUE_100),
                
                ft.Divider(),
                
                # Mensual
                ft.Text(f"Mes: ${ventas_mes:,.0f} / ${obj_mensual:,.0f}", weight=ft.FontWeight.BOLD),
                ft.Text(f"Ganancia Neta (Bolsillo): ${neto_mes:,.0f}", size=12, color=ft.colors.GREEN_700),
                ft.ProgressBar(value=prog_mes, color=ft.colors.PURPLE_400, bgcolor=ft.colors.PURPLE_100),
                
                ft.Container(height=10),
                ft.ElevatedButton("Cerrar Semana", icon=ft.icons.ARCHIVE, on_click=on_cerrar_semana, bgcolor=ft.colors.ORANGE_400, color=ft.colors.WHITE)
            ]),
            padding=20,
            bgcolor=ft.colors.WHITE,
            border_radius=10,
            border=ft.border.all(1, ft.colors.GREY_300),
            margin=ft.margin.only(bottom=20)
        )
        dashboard_container.controls.append(card)

    update_dashboard()

    # Suscribirse para cuando vuelvas a esta vista
    viewmodel.suscribir(update_dashboard)

    botones_dias = [
        ft.ElevatedButton(
            text=dia,
            width=300,
            height=60,
            on_click=lambda e, d=dia: page.go(f"/day/{d}"),
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=10),
                bgcolor=ft.colors.BLUE_600,
                color=ft.colors.WHITE,
            )
        ) for dia in dias
    ]

    # Añadir Sábado
    btn_sabado = ft.ElevatedButton(
        text="SABADO",
        width=300,
        height=60,
        on_click=lambda e: page.go(f"/day/SABADO"),
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=10),
            bgcolor=ft.colors.BLUE_GREY_500,
            color=ft.colors.WHITE,
        )
    )
    botones_dias.append(btn_sabado)

    return ft.View(
        "/",
        [
            ft.AppBar(title=ft.Text("Menú Principal"), bgcolor=ft.colors.BLUE_800, color=ft.colors.WHITE),
            dashboard_container,
            ft.Column(
                controls=botones_dias,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=25
            )
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        scroll=ft.ScrollMode.AUTO
    )
