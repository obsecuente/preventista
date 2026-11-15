import flet as ft
from domain.calculations import (
    calcular_ganancia_neta,
    calcular_progreso_barra,
    calcular_ticket_promedio,
)
from domain.models import ResumenDia
from presentation.helpers import format_ars, show_snack


def build_history_view(page: ft.Page, viewmodel):
    dashboard_col = ft.Column(spacing=10)
    dias_col = ft.Column(spacing=8)

    def open_detalle_dia(resumen: ResumenDia):
        ventas = viewmodel.get_detalle_ventas_dia(resumen.fecha, resumen.dia_semana)
        items = []
        if not ventas:
            items.append(ft.Text("No hay operaciones detalladas para este día.", color=ft.Colors.GREY_600))
        else:
            for v in ventas:
                es_compra = v.estado_visita == "COMPRO"
                bg = ft.Colors.GREEN_50 if es_compra else ft.Colors.RED_50
                border_c = ft.Colors.GREEN_200 if es_compra else ft.Colors.RED_200

                sub_lineas = []
                if es_compra:
                    detalle_pago = f"Contado: {format_ars(v.monto_contado)}"
                    if v.monto_fiado > 0:
                        detalle_pago += f" · Fiado: {format_ars(v.monto_fiado)}"
                    sub_lineas.append(f"{detalle_pago} · Comisión: {format_ars(v.comision_neta)}")
                else:
                    sub_lineas.append(f"No compró ({v.motivo_no_compra or 'Sin motivo'})")

                if v.es_fuera_de_ruta:
                    sub_lineas.append(f"⚡ Pedido fuera de ruta (Origen: {v.dia_origen})")

                hora_str = v.timestamp[11:16] if len(v.timestamp or "") >= 16 else ""
                if hora_str:
                    sub_lineas.append(f"Hora: {hora_str}")

                items.append(
                    ft.Container(
                        bgcolor=bg,
                        border=ft.Border.all(1, border_c),
                        border_radius=8,
                        padding=8,
                        content=ft.Row([
                            ft.Column([
                                ft.Text(v.nombre_comercio or "Sin comercio", weight=ft.FontWeight.BOLD, size=13),
                                ft.Text("\n".join(sub_lineas), size=11, color=ft.Colors.GREY_800),
                            ], expand=True, spacing=2),
                            ft.Text(
                                format_ars(v.importe_total) if es_compra else "$0",
                                weight=ft.FontWeight.BOLD,
                                size=14,
                                color=ft.Colors.GREEN_900 if es_compra else ft.Colors.RED_700,
                            ),
                        ]),
                    )
                )

        dlg = ft.AlertDialog(
            title=ft.Text(f"Detalle {resumen.dia_semana} ({resumen.fecha})", weight=ft.FontWeight.BOLD, size=16),
            content=ft.Container(
                width=360,
                height=380,
                content=ft.Column([
                    ft.Container(
                        bgcolor=ft.Colors.BLUE_50,
                        border_radius=8,
                        padding=8,
                        content=ft.Text(
                            f"Total: {format_ars(resumen.total_bruto)}  |  Bolsillo: {format_ars(resumen.total_neto)}\n"
                            f"Contado: {format_ars(resumen.total_contado)}  |  Fiado: {format_ars(resumen.total_fiado)}",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=ft.Colors.BLUE_900,
                        ),
                    ),
                    ft.ListView(controls=items, spacing=6, expand=True),
                ], spacing=8),
            ),
            actions=[ft.TextButton("Cerrar", on_click=lambda e: (page.pop_dialog(), page.update()))],
        )
        page.show_dialog(dlg)
        page.update()

    def on_cerrar_semana(e):
        def confirmar(ev):
            viewmodel.cerrar_semana()
            page.pop_dialog()
            refresh()
            show_snack(page, "Semana cerrada. El historial diario se conserva intacto.")

        dlg = ft.AlertDialog(
            title=ft.Text("Confirmar Cierre Semanal", weight=ft.FontWeight.BOLD),
            content=ft.Text(
                "Todo lo vendido esta semana pasará al acumulado mensual, se conservará tu historial día por día y las tarjetas volverán a Pendiente para arrancar la nueva semana."
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Sí, Cerrar Semana", on_click=confirmar, bgcolor=ft.Colors.ORANGE_600, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    def on_reiniciar_mes(e):
        def confirmar(ev):
            viewmodel.reiniciar_mes()
            page.pop_dialog()
            refresh()
            show_snack(page, "Acumulado mensual reiniciado.")

        dlg = ft.AlertDialog(
            title=ft.Text("Reiniciar Acumulado Mensual", weight=ft.FontWeight.BOLD),
            content=ft.Text(
                "Esto reinicia los cierres semanales del mes y deja la ruta lista en $0. Tu libro de cuentas corrientes e historial diario no se borran."
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Sí, Reiniciar Mes", on_click=confirmar, bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    def refresh():
        dashboard_col.controls.clear()
        dias_col.controls.clear()

        ventas_semana = viewmodel.get_totales_semana_actual()
        ventas_historico = viewmodel.get_historico_mes()
        ventas_mes = ventas_semana + ventas_historico

        neto_semana = calcular_ganancia_neta(ventas_semana, viewmodel.porcentaje_comision)
        neto_mes = calcular_ganancia_neta(ventas_mes, viewmodel.porcentaje_comision)

        obj_semanal = viewmodel.objetivo_diario * 5
        obj_mensual = obj_semanal * 4

        prog_sem = calcular_progreso_barra(ventas_semana, obj_semanal)
        prog_mes = calcular_progreso_barra(ventas_mes, obj_mensual)

        resumenes = viewmodel.get_resumen_por_dias(limit=60)
        mejor_dia = max(resumenes, key=lambda r: r.total_bruto) if resumenes else None

        dash_card = ft.Container(
            bgcolor=ft.Colors.WHITE,
            border_radius=12,
            border=ft.Border.all(1, ft.Colors.GREY_300),
            padding=14,
            content=ft.Column([
                ft.Row([
                    ft.Text("Resumen Financiero", weight=ft.FontWeight.BOLD, size=18, color=ft.Colors.BLUE_900),
                    ft.IconButton(ft.Icons.DELETE_FOREVER, icon_color=ft.Colors.RED_600, tooltip="Reiniciar Mes", on_click=on_reiniciar_mes),
                ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),

                ft.Text(f"Semana Actual: {format_ars(ventas_semana)} / {format_ars(obj_semanal)}", weight=ft.FontWeight.BOLD, size=14),
                ft.Text(f"Bolsillo Semana: {format_ars(neto_semana)}", size=12, color=ft.Colors.GREEN_700, weight=ft.FontWeight.W_600),
                ft.ProgressBar(value=prog_sem, height=10, border_radius=5, color=ft.Colors.BLUE_600, bgcolor=ft.Colors.BLUE_100),

                ft.Divider(height=8),

                ft.Text(f"Mes Acumulado: {format_ars(ventas_mes)} / {format_ars(obj_mensual)}", weight=ft.FontWeight.BOLD, size=14),
                ft.Text(f"Bolsillo Mes: {format_ars(neto_mes)}", size=12, color=ft.Colors.GREEN_700, weight=ft.FontWeight.W_600),
                ft.ProgressBar(value=prog_mes, height=10, border_radius=5, color=ft.Colors.PURPLE_500, bgcolor=ft.Colors.PURPLE_100),

                ft.Container(height=4),
                ft.Row([
                    ft.ElevatedButton(
                        "Cerrar Semana",
                        icon=ft.Icons.ARCHIVE,
                        on_click=on_cerrar_semana,
                        bgcolor=ft.Colors.ORANGE_600,
                        color=ft.Colors.WHITE,
                        expand=True,
                    ),
                ]),
            ], spacing=6),
        )
        dashboard_col.controls.append(dash_card)

        if mejor_dia and mejor_dia.total_bruto > 0:
            ticket_prom = calcular_ticket_promedio(mejor_dia.total_bruto, mejor_dia.clientes_compraron)
            dias_col.controls.append(
                ft.Container(
                    bgcolor=ft.Colors.GREEN_50,
                    border=ft.Border.all(1, ft.Colors.GREEN_300),
                    border_radius=10,
                    padding=10,
                    content=ft.Row([
                        ft.Icon(ft.Icons.TRENDING_UP, color=ft.Colors.GREEN_700),
                        ft.Column([
                            ft.Text(
                                f"Mejor Jornada: {mejor_dia.dia_semana} {mejor_dia.fecha} ({format_ars(mejor_dia.total_bruto)})",
                                weight=ft.FontWeight.BOLD,
                                size=12,
                                color=ft.Colors.GREEN_900,
                            ),
                            ft.Text(
                                f"Ticket promedio ese día: {format_ars(ticket_prom)} · {mejor_dia.clientes_compraron} compradores",
                                size=11,
                                color=ft.Colors.GREEN_800,
                            ),
                        ], expand=True, spacing=2),
                    ]),
                )
            )

        dias_col.controls.append(
            ft.Text("Historial de Ventas por Día (tocá un día para ver clientes)", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.BLUE_GREY_800)
        )

        if not resumenes:
            dias_col.controls.append(
                ft.Container(
                    padding=20,
                    bgcolor=ft.Colors.WHITE,
                    border_radius=10,
                    border=ft.Border.all(1, ft.Colors.GREY_200),
                    content=ft.Column([
                        ft.Icon(ft.Icons.HISTORY, size=38, color=ft.Colors.GREY_400),
                        ft.Text("Aún no hay jornadas registradas.", color=ft.Colors.GREY_600, weight=ft.FontWeight.W_500),
                        ft.Text(
                            "Cada venta que confirmes en la ruta quedará guardada automáticamente acá con su fecha exacta.",
                            size=12,
                            color=ft.Colors.GREY_500,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
                )
            )
        else:
            for r in resumenes:
                badges = [
                    ft.Container(
                        bgcolor=ft.Colors.GREEN_100,
                        padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                        border_radius=6,
                        content=ft.Text(f"{r.clientes_compraron} compraron", size=11, color=ft.Colors.GREEN_900, weight=ft.FontWeight.BOLD),
                    ),
                    ft.Container(
                        bgcolor=ft.Colors.RED_100,
                        padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                        border_radius=6,
                        content=ft.Text(f"{r.clientes_no_compraron} no", size=11, color=ft.Colors.RED_900),
                    ),
                ]
                if r.pedidos_fuera_ruta > 0:
                    badges.append(
                        ft.Container(
                            bgcolor=ft.Colors.INDIGO_100,
                            padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                            border_radius=6,
                            content=ft.Text(f"⚡ {r.pedidos_fuera_ruta} fuera ruta", size=11, color=ft.Colors.INDIGO_900, weight=ft.FontWeight.BOLD),
                        )
                    )

                card = ft.Container(
                    bgcolor=ft.Colors.WHITE,
                    border=ft.Border.all(1, ft.Colors.GREY_300),
                    border_radius=10,
                    padding=12,
                    on_click=lambda e, res=r: open_detalle_dia(res),
                    content=ft.Column([
                        ft.Row([
                            ft.Column([
                                ft.Text(f"{r.dia_semana} · {r.fecha}", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.BLUE_900),
                                ft.Text(
                                    f"Contado: {format_ars(r.total_contado)} · Fiado: {format_ars(r.total_fiado)}",
                                    size=11,
                                    color=ft.Colors.GREY_700,
                                ),
                            ], expand=True, spacing=2),
                            ft.Column([
                                ft.Text(format_ars(r.total_bruto), weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.GREEN_800),
                                ft.Text(f"Neto: {format_ars(r.total_neto)}", size=11, color=ft.Colors.GREEN_700),
                            ], horizontal_alignment=ft.CrossAxisAlignment.END, spacing=2),
                        ]),
                        ft.Row(badges, wrap=True, spacing=6),
                    ], spacing=6),
                )
                dias_col.controls.append(card)

        try:
            page.update()
        except Exception:
            pass

    root = ft.ListView(
        expand=True,
        spacing=10,
        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
        controls=[dashboard_col, dias_col],
    )
    refresh()
    return root, refresh
