import datetime
import flet as ft
from domain.calculations import (
    calcular_ganancia_neta,
    calcular_neto_sin_iva,
    calcular_progreso_barra,
    calcular_ticket_promedio,
)
from domain.models import ResumenDia, CierreSemanal, CierreMensual
from presentation.helpers import format_ars, format_num_input, parse_monto, show_snack, set_active_input

MESES_ES = {
    1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril",
    5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto",
    9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre",
}


def build_history_view(page: ft.Page, viewmodel):
    dashboard_col = ft.Column(spacing=10)
    content_col = ft.Column(spacing=8)
    state = {"tab": "DIA"}  # "DIA" | "SEMANA"

    def _fmt_signed_ars(v: float) -> str:
        if v < 0:
            return f"-{format_ars(abs(v))}"
        return f"+{format_ars(abs(v))}"

    def _build_metric_badges(bruto: float, porcentaje: float, bolsillo_override: float = None) -> ft.Row:
        sin_iva = calcular_neto_sin_iva(bruto)
        bolsillo = bolsillo_override if bolsillo_override is not None else calcular_ganancia_neta(bruto, porcentaje)
        return ft.Row([
            ft.Text(f"Bruto: {format_ars(bruto)}", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
            ft.Text(f"Sin IVA (÷1.21): {format_ars(sin_iva)}", size=11, color=ft.Colors.BLUE_GREY_700),
            ft.Text(f"Bolsillo ({porcentaje:g}%): {format_ars(bolsillo)}", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_800),
        ], wrap=True, spacing=8)

    def open_facturado_real_dialog(resumen: ResumenDia, on_after=None):
        porc = viewmodel.porcentaje_comision
        tf_real = ft.TextField(
            label="Facturado Real (WhatsApp) ($)",
            value=format_num_input(resumen.facturado_real or 0.0),
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            autofocus=True,
            dense=True,
            on_focus=lambda e: set_active_input(page, e.control),
        )
        txt_preview = ft.Text("", size=11, color=ft.Colors.BLUE_GREY_800)

        def update_preview(e=None):
            raw = (tf_real.value or "").strip()
            try:
                val = parse_monto(raw, allow_zero=True) if raw else 0.0
                if val > 0:
                    diff = val - resumen.total_bruto
                    pct = (diff / resumen.total_bruto * 100.0) if resumen.total_bruto > 0 else 0.0
                    sin_iva_r = calcular_neto_sin_iva(val)
                    bolsillo_r = calcular_ganancia_neta(val, porc)
                    bolsillo_p = calcular_ganancia_neta(resumen.total_bruto, porc)
                    com_diff = bolsillo_r - bolsillo_p
                    txt_preview.value = (
                        f"Diferencia vs Preventa: {_fmt_signed_ars(diff)} ({pct:+.1f}%)\n"
                        f"Sin IVA Real: {format_ars(sin_iva_r)} · Bolsillo Real: {format_ars(bolsillo_r)}\n"
                        f"Impacto en comisión: {_fmt_signed_ars(com_diff)}"
                    )
                    txt_preview.color = ft.Colors.ORANGE_900 if diff < 0 else ft.Colors.GREEN_900
                else:
                    txt_preview.value = "Ingresá el total real facturado que pasaron por WhatsApp."
                    txt_preview.color = ft.Colors.BLUE_GREY_700
            except ValueError:
                txt_preview.value = "Ingresá un monto numérico válido."
                txt_preview.color = ft.Colors.RED_700
            try:
                page.update()
            except Exception:
                pass

        tf_real.on_change = update_preview
        update_preview()

        def guardar(e):
            try:
                val = parse_monto(tf_real.value or "")
            except ValueError:
                tf_real.error = "Ingresá un monto válido mayor a 0"
                page.update()
                return
            tf_real.error = None
            viewmodel.guardar_facturado_real_dia(resumen.fecha, resumen.dia_semana, val)
            set_active_input(page, None)
            page.pop_dialog()
            page.update()
            refresh()
            show_snack(page, f"Facturado real del {resumen.fecha} guardado ({format_ars(val)}).")
            if on_after:
                on_after()

        def quitar(e):
            viewmodel.guardar_facturado_real_dia(resumen.fecha, resumen.dia_semana, None)
            set_active_input(page, None)
            page.pop_dialog()
            page.update()
            refresh()
            show_snack(page, f"Se quitó el ajuste de facturado real del {resumen.fecha}.")
            if on_after:
                on_after()

        actions = []
        if resumen.facturado_real and resumen.facturado_real > 0:
            actions.append(ft.TextButton("Quitar Ajuste", on_click=quitar, style=ft.ButtonStyle(color=ft.Colors.RED_700)))
        actions.extend([
            ft.TextButton("Cancelar", on_click=lambda e: (set_active_input(page, None), page.pop_dialog(), page.update())),
            ft.ElevatedButton("Guardar", on_click=guardar, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
        ])

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Facturado Real · {resumen.dia_semana}", weight=ft.FontWeight.BOLD, size=16),
            content=ft.Container(
                width=350,
                content=ft.Column([
                    ft.Text(
                        f"Fecha: {resumen.fecha} · Preventa en calle: {format_ars(resumen.total_bruto)}",
                        size=12,
                        weight=ft.FontWeight.BOLD,
                        color=ft.Colors.BLUE_900,
                    ),
                    tf_real,
                    ft.Container(
                        bgcolor=ft.Colors.AMBER_50,
                        border=ft.Border.all(1, ft.Colors.AMBER_200),
                        border_radius=8,
                        padding=8,
                        content=txt_preview,
                    ),
                ], tight=True, spacing=8),
            ),
            actions=actions,
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.show_dialog(dlg)
        page.update()

    def open_detalle_dia(resumen: ResumenDia):
        lv_items = ft.Column(spacing=6, scroll=ft.ScrollMode.AUTO)
        txt_resumen = ft.Text(size=12, weight=ft.FontWeight.W_600, color=ft.Colors.BLUE_900)

        def render_detalle():
            ventas = viewmodel.get_detalle_ventas_dia(resumen.fecha, resumen.dia_semana)
            tot_bruto = sum(v.importe_total for v in ventas if v.estado_visita == "COMPRO")
            fact_real = resumen.facturado_real
            efectivo = fact_real if (fact_real and fact_real > 0) else tot_bruto
            tot_sin_iva = calcular_neto_sin_iva(efectivo)
            tot_neto = calcular_ganancia_neta(efectivo, viewmodel.porcentaje_comision)
            tot_contado = sum(v.monto_contado for v in ventas if v.estado_visita == "COMPRO")
            tot_fiado = sum(v.monto_fiado for v in ventas if v.estado_visita == "COMPRO")

            lineas_res = [
                f"Preventa: {format_ars(tot_bruto)}  |  Sin IVA (÷1.21): {format_ars(tot_sin_iva)}",
            ]
            if fact_real and fact_real > 0:
                diff = fact_real - tot_bruto
                lineas_res.append(f"Facturado Real (WPP): {format_ars(fact_real)} ({_fmt_signed_ars(diff)})")
            lineas_res.append(
                f"Bolsillo ({viewmodel.porcentaje_comision:g}%): {format_ars(tot_neto)}  |  Contado: {format_ars(tot_contado)}  |  Fiado: {format_ars(tot_fiado)}"
            )
            txt_resumen.value = "\n".join(lineas_res)

            lv_items.controls.clear()
            if not ventas:
                lv_items.controls.append(ft.Text("No quedan operaciones registradas para este día.", color=ft.Colors.GREY_600))
            else:
                for v in ventas:
                    es_compra = v.estado_visita == "COMPRO"
                    bg = ft.Colors.GREEN_50 if es_compra else ft.Colors.RED_50
                    border_c = ft.Colors.GREEN_200 if es_compra else ft.Colors.RED_200

                    sub_lineas = []
                    if es_compra:
                        sin_iva_v = calcular_neto_sin_iva(v.importe_total)
                        detalle_pago = f"Contado: {format_ars(v.monto_contado)}"
                        if v.monto_fiado > 0:
                            detalle_pago += f" · Fiado: {format_ars(v.monto_fiado)}"
                        sub_lineas.append(f"{detalle_pago}")
                        sub_lineas.append(f"Sin IVA: {format_ars(sin_iva_v)} · Bolsillo: {format_ars(v.comision_neta)}")
                    else:
                        sub_lineas.append(f"No compró ({v.motivo_no_compra or 'Sin motivo'})")

                    if v.es_fuera_de_ruta:
                        sub_lineas.append(f"Pedido fuera de ruta (Origen: {v.dia_origen})")

                    hora_str = v.timestamp[11:16] if len(v.timestamp or "") >= 16 else ""
                    if hora_str:
                        sub_lineas.append(f"Hora: {hora_str}")

                    def on_borrar_venta(ev, venta_id=v.id, comercio=v.nombre_comercio):
                        viewmodel.eliminar_venta_diaria(venta_id)
                        render_detalle()
                        refresh()
                        show_snack(page, f"Registro de '{comercio}' eliminado del historial.")

                    lv_items.controls.append(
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
                                ft.Row([
                                    ft.Text(
                                        format_ars(v.importe_total) if es_compra else "$0",
                                        weight=ft.FontWeight.BOLD,
                                        size=14,
                                        color=ft.Colors.GREEN_900 if es_compra else ft.Colors.RED_700,
                                    ),
                                    ft.IconButton(
                                        ft.Icons.DELETE_OUTLINE,
                                        icon_color=ft.Colors.RED_600,
                                        tooltip="Eliminar este registro del historial",
                                        icon_size=20,
                                        on_click=on_borrar_venta,
                                    ),
                                ], spacing=0, tight=True),
                            ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        )
                    )
            try:
                page.update()
            except Exception:
                pass

        render_detalle()
        dlg = ft.AlertDialog(
            title=ft.Text(f"Detalle {resumen.dia_semana} ({resumen.fecha})", weight=ft.FontWeight.BOLD, size=16),
            content=ft.Container(
                width=370,
                height=400,
                content=ft.Column([
                    ft.Container(
                        bgcolor=ft.Colors.BLUE_50,
                        border_radius=8,
                        padding=8,
                        content=txt_resumen,
                    ),
                    ft.Container(height=280, content=lv_items),
                ], spacing=8),
            ),
            actions=[
                ft.TextButton(
                    "Cargar Fact. Real (WPP)" if not resumen.facturado_real else "Editar Fact. Real",
                    on_click=lambda e: open_facturado_real_dialog(resumen),
                ),
                ft.TextButton("Cerrar", on_click=lambda e: (page.pop_dialog(), page.update())),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    def open_semana_dialog(cierre: CierreSemanal = None):
        is_edit = cierre is not None
        tf_etiqueta = ft.TextField(
            label="Nombre de la Semana (ej: Semana 1 Noviembre)",
            value=cierre.etiqueta if is_edit else f"Semana del {datetime.date.today().strftime('%d/%m')}",
            autofocus=True,
            dense=True,
            on_focus=lambda e: set_active_input(page, e.control),
        )
        tf_fecha = ft.TextField(
            label="Fecha referencia (AAAA-MM-DD)",
            value=cierre.fecha if is_edit else datetime.date.today().isoformat(),
            dense=True,
            on_focus=lambda e: set_active_input(page, e.control),
        )
        tf_bruto = ft.TextField(
            label="Total Vendido Bruto ($)",
            value=format_num_input(cierre.total_bruto) if is_edit else "",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            dense=True,
            on_focus=lambda e: set_active_input(page, e.control),
        )
        txt_preview = ft.Text("", size=12, color=ft.Colors.GREEN_800, weight=ft.FontWeight.W_600)

        def update_preview(e=None):
            raw = (tf_bruto.value or "").strip()
            try:
                val = parse_monto(raw, allow_zero=True) if raw else 0.0
                sin_iva = calcular_neto_sin_iva(val)
                bolsillo = calcular_ganancia_neta(val, viewmodel.porcentaje_comision)
                txt_preview.value = f"Sin IVA (÷1.21): {format_ars(sin_iva)}  ·  Tu {viewmodel.porcentaje_comision:g}%: {format_ars(bolsillo)}"
            except ValueError:
                txt_preview.value = "Ingresá un monto numérico válido."
            try:
                page.update()
            except Exception:
                pass

        tf_bruto.on_change = update_preview
        update_preview()

        def guardar(e):
            etiqueta = (tf_etiqueta.value or "").strip()
            if not etiqueta:
                tf_etiqueta.error = "Ingresá un nombre para la semana"
                page.update()
                return
            tf_etiqueta.error = None

            try:
                bruto = parse_monto(tf_bruto.value or "", allow_zero=True)
            except ValueError:
                tf_bruto.error = "Monto inválido"
                page.update()
                return
            tf_bruto.error = None

            fecha_val = (tf_fecha.value or "").strip() or datetime.date.today().isoformat()
            viewmodel.guardar_cierre_semanal(
                etiqueta=etiqueta,
                total_bruto=bruto,
                cierre_id=cierre.id if is_edit else None,
                fecha_override=fecha_val,
            )
            set_active_input(page, None)
            page.pop_dialog()
            page.update()
            show_snack(page, f"Semana '{etiqueta}' guardada ({format_ars(bruto)}).")

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Editar Semana" if is_edit else "Cargar Semana al Historial", weight=ft.FontWeight.BOLD),
            content=ft.Container(
                width=350,
                content=ft.Column([
                    tf_etiqueta,
                    tf_fecha,
                    tf_bruto,
                    ft.Container(
                        bgcolor=ft.Colors.GREEN_50,
                        border_radius=8,
                        padding=8,
                        content=txt_preview,
                    ),
                ], tight=True, spacing=8),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda e: (set_active_input(page, None), page.pop_dialog(), page.update())),
                ft.ElevatedButton("Guardar Semana", on_click=guardar, bgcolor=ft.Colors.BLUE_700, color=ft.Colors.WHITE),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.show_dialog(dlg)
        page.update()

    def on_cerrar_semana(e):
        def confirmar(ev):
            viewmodel.cerrar_semana()
            page.pop_dialog()
            semanas_rest = viewmodel.get_cierres_semanales()
            hoy_ym_chk = datetime.date.today().strftime("%Y-%m")
            hay_mes_prev = any((s.fecha or "")[:7] < hoy_ym_chk for s in semanas_rest if len(s.fecha or "") >= 7)
            if len(semanas_rest) >= 4 or hay_mes_prev:
                refresh()
                open_cerrar_mes_dialog(None, auto_4_semanas=True)
            else:
                refresh()
                show_snack(page, "Semana cerrada. Quedó guardada en el historial semanal y diario.")

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Confirmar Cierre Semanal", weight=ft.FontWeight.BOLD),
            content=ft.Text(
                "Todo lo vendido esta semana pasará al historial semanal del mes, se conservará tu historial día por día y las tarjetas volverán a Pendiente para arrancar la nueva semana."
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Sí, Cerrar Semana", on_click=confirmar, bgcolor=ft.Colors.ORANGE_600, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    def open_cerrar_mes_dialog(e=None, auto_4_semanas: bool = False):
        semanas_activas = viewmodel.get_cierres_semanales()
        ventas_ruta = viewmodel.get_totales_semana_actual()
        porc = viewmodel.porcentaje_comision

        if not semanas_activas and ventas_ruta <= 0:
            show_snack(page, "No hay semanas cerradas ni ventas actuales para armar un cierre mensual.", is_error=True)
            return

        hoy = datetime.date.today()
        ref_date = hoy
        if semanas_activas:
            try:
                fechas_sem = [datetime.date.fromisoformat((s.fecha or "")[:10]) for s in semanas_activas if s.fecha]
                if fechas_sem:
                    ref_date = min(fechas_sem)
            except Exception:
                pass
        default_periodo = f"{MESES_ES.get(ref_date.month, str(ref_date.month))} {ref_date.year}"

        tf_periodo = ft.TextField(
            label="Nombre del Mes / Período *",
            value=default_periodo,
            dense=True,
            on_focus=lambda ev: set_active_input(page, ev.control),
        )
        sw_incluir_ruta = ft.Switch(
            label=f"Incluir semana actual abierta ({format_ars(ventas_ruta)})",
            value=(ventas_ruta > 0),
            visible=(ventas_ruta > 0),
        )
        tf_ajuste_real = ft.TextField(
            label="Facturado Real del mes ($, opcional)",
            hint_text="Dejalo vacío si usás el estimativo",
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix="$ ",
            dense=True,
            on_focus=lambda ev: set_active_input(page, ev.control),
        )

        selected_ids = {s.id: True for s in semanas_activas if s.id is not None}
        txt_preview = ft.Text(size=12, weight=ft.FontWeight.W_600, color=ft.Colors.BLUE_900)

        def _update_preview(_=None):
            bruto_sel = sum(
                float(s.total_bruto or 0.0)
                for s in semanas_activas
                if selected_ids.get(s.id, False)
            )
            if sw_incluir_ruta.visible and sw_incluir_ruta.value:
                bruto_sel += float(ventas_ruta or 0.0)

            real_val = 0.0
            raw_r = (tf_ajuste_real.value or "").strip()
            if raw_r:
                try:
                    real_val = parse_monto(raw_r, allow_zero=True)
                except ValueError:
                    real_val = 0.0

            base = real_val if real_val > 0 else bruto_sel
            s_iva = calcular_neto_sin_iva(base)
            com = calcular_ganancia_neta(base, porc)
            lines = [f"Preventa seleccionada: {format_ars(bruto_sel)}"]
            if real_val > 0:
                lines.append(f"Facturado real tomado: {format_ars(real_val)}")
            lines.append(f"Sin IVA (÷1.21): {format_ars(s_iva)}")
            lines.append(f"Bolsillo estimado ({porc:g}%): {format_ars(com)}")
            txt_preview.value = "\n".join(lines)
            try:
                txt_preview.update()
            except Exception:
                pass

        week_checks = []
        for s in semanas_activas:
            cb = ft.Checkbox(
                label=f"{s.etiqueta} ({s.fecha}) · {format_ars(s.total_bruto)}",
                value=True,
            )

            def _on_cb(ev, sid=s.id, box=cb):
                selected_ids[sid] = bool(box.value)
                _update_preview()

            cb.on_change = _on_cb
            week_checks.append(cb)

        sw_incluir_ruta.on_change = _update_preview
        tf_ajuste_real.on_change = _update_preview
        _update_preview()

        def confirmar_mes(ev):
            periodo = (tf_periodo.value or "").strip()
            if not periodo:
                tf_periodo.error = "Ingresá un nombre de mes"
                page.update()
                return
            tf_periodo.error = None

            s_ids = [sid for sid, ok in selected_ids.items() if ok]
            incluir_ruta = bool(sw_incluir_ruta.visible and sw_incluir_ruta.value)
            if not s_ids and not incluir_ruta:
                show_snack(page, "Seleccioná al menos una semana o la ruta actual.", is_error=True)
                return

            ajuste_val = 0.0
            raw_r = (tf_ajuste_real.value or "").strip()
            if raw_r:
                try:
                    ajuste_val = parse_monto(raw_r, allow_zero=True)
                except ValueError:
                    tf_ajuste_real.error = "Monto inválido"
                    page.update()
                    return
                tf_ajuste_real.error = None

            cierre_m = viewmodel.cerrar_mes(
                periodo=periodo,
                semana_ids=s_ids,
                incluir_ruta_actual=incluir_ruta,
                ajuste_facturado_real=ajuste_val,
            )
            set_active_input(page, None)
            page.pop_dialog()
            state["tab"] = "MES"
            refresh()
            show_snack(
                page,
                f"Mes '{cierre_m.periodo}' cerrado ({cierre_m.cantidad_semanas} sem. · {format_ars(cierre_m.total_bruto)}).",
            )

        auto_banner = ft.Container(
            visible=bool(auto_4_semanas),
            bgcolor=ft.Colors.ORANGE_50,
            border=ft.Border.all(1, ft.Colors.ORANGE_300),
            border_radius=8,
            padding=8,
            content=ft.Text(
                "Completaste 4 semanas! Revisá tu Ganancia Mensual Estimativa y cerrá el mes para arrancar limpio.",
                size=11,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.ORANGE_900,
            ),
        )

        dlg_mes = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.CALENDAR_MONTH, color=ft.Colors.PURPLE_700, size=22),
                ft.Text("Cerrar Mes (Estimativo)", weight=ft.FontWeight.BOLD, size=16),
            ], spacing=6),
            content=ft.Container(
                width=360,
                content=ft.Column([
                    auto_banner,
                    tf_periodo,
                    ft.Text("Semanas a incluir en este mes:", size=12, weight=ft.FontWeight.BOLD),
                    ft.Column(week_checks, spacing=2) if week_checks else ft.Text("No hay semanas cerradas previas.", size=11, color=ft.Colors.GREY_600),
                    sw_incluir_ruta,
                    tf_ajuste_real,
                    ft.Container(
                        bgcolor=ft.Colors.PURPLE_50,
                        border=ft.Border.all(1, ft.Colors.PURPLE_200),
                        border_radius=8,
                        padding=10,
                        content=ft.Column([
                            txt_preview,
                            ft.Text(
                                "Nota: Este cierre es estimativo hasta contrastar con la facturación real / faltantes de stock.",
                                size=10,
                                color=ft.Colors.PURPLE_900,
                                italic=True,
                            ),
                        ], spacing=4),
                    ),
                ], tight=True, scroll=ft.ScrollMode.AUTO, spacing=8),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (set_active_input(page, None), page.pop_dialog(), page.update())),
                ft.ElevatedButton(
                    "Confirmar Cierre",
                    icon=ft.Icons.CHECK_CIRCLE,
                    bgcolor=ft.Colors.PURPLE_700,
                    color=ft.Colors.WHITE,
                    on_click=confirmar_mes,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.show_dialog(dlg_mes)
        page.update()

    def on_reiniciar_mes(e):
        def confirmar(ev):
            viewmodel.reiniciar_mes()
            page.pop_dialog()
            refresh()
            show_snack(page, "Acumulado mensual reiniciado.")

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Reiniciar Acumulado Mensual", weight=ft.FontWeight.BOLD),
            content=ft.Text(
                "Esto reinicia las semanas cerradas del mes y deja la ruta lista en $0. Tu libro de cuentas corrientes e historial diario no se borran."
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: (page.pop_dialog(), page.update())),
                ft.ElevatedButton("Sí, Reiniciar Mes", on_click=confirmar, bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE),
            ],
        )
        page.show_dialog(dlg)
        page.update()

    def switch_tab(tab_name: str):
        state["tab"] = tab_name
        refresh()

    def refresh():
        dashboard_col.controls.clear()
        content_col.controls.clear()

        porc = viewmodel.porcentaje_comision
        ventas_semana = viewmodel.get_totales_semana_actual()
        semanas_activas_dash = viewmodel.get_cierres_semanales()
        meses_auto = viewmodel.get_resumen_mensual_por_ganancia()

        hoy_ym = datetime.date.today().strftime("%Y-%m")
        mes_actual = next(
            (m for m in meses_auto if m["ym"] == hoy_ym),
            {
                "ym": hoy_ym,
                "periodo": f"{MESES_ES.get(datetime.date.today().month, hoy_ym)} {datetime.date.today().year}",
                "preventa_bruto": 0.0,
                "efectivo_bruto": 0.0,
                "sin_iva": 0.0,
                "ganancia_bolsillo": 0.0,
                "dias_trabajados": 0,
                "dias_con_fact_real": 0,
                "clientes_compraron": 0,
            },
        )
        ventas_mes = float(mes_actual["efectivo_bruto"] or 0.0)
        sin_iva_semana = calcular_neto_sin_iva(ventas_semana)
        neto_semana = calcular_ganancia_neta(ventas_semana, porc)
        sin_iva_mes = float(mes_actual["sin_iva"] or 0.0)
        neto_mes = float(mes_actual["ganancia_bolsillo"] or 0.0)

        obj_semanal = viewmodel.objetivo_diario * 5
        obj_mensual = obj_semanal * 4

        prog_sem = calcular_progreso_barra(ventas_semana, obj_semanal)
        prog_mes = calcular_progreso_barra(ventas_mes, obj_mensual)

        resumenes = viewmodel.get_resumen_por_dias(limit=60)
        dias_con_ventas = [r for r in resumenes if r.total_bruto > 0]
        def _efectivo_dia(r: ResumenDia) -> float:
            return r.facturado_real if (r.facturado_real and r.facturado_real > 0) else r.total_bruto
        mejor_dia = max(dias_con_ventas, key=_efectivo_dia) if dias_con_ventas else None

        tiene_mes_anterior = any((s.fecha or "")[:7] < hoy_ym for s in semanas_activas_dash if len(s.fecha or "") >= 7)
        aviso_mes_txt = ""
        if tiene_mes_anterior:
            aviso_mes_txt = "Tenés semanas cerradas de un mes anterior pendientes de archivar. Tocá 'Cerrar Mes' para ordenar tus cierres."
        elif len(semanas_activas_dash) >= 4:
            aviso_mes_txt = f"Ya acumulaste {len(semanas_activas_dash)} semanas en este período. Podes tocar 'Cerrar Mes' para archivar tu cierre mensual."

        dash_controls = [
            ft.Row([
                ft.Text("Resumen Financiero", weight=ft.FontWeight.BOLD, size=18, color=ft.Colors.BLUE_900),
                ft.IconButton(ft.Icons.DELETE_FOREVER, icon_color=ft.Colors.RED_600, tooltip="Reiniciar Mes", on_click=on_reiniciar_mes),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),

            ft.Text(f"Semana Actual (Bruto): {format_ars(ventas_semana)} / {format_ars(obj_semanal)}", weight=ft.FontWeight.BOLD, size=14),
            ft.Text(f"Sin IVA (÷1.21): {format_ars(sin_iva_semana)}  ·  Bolsillo ({porc:g}%): {format_ars(neto_semana)}", size=12, color=ft.Colors.GREEN_800, weight=ft.FontWeight.W_600),
            ft.ProgressBar(value=prog_sem, height=10, border_radius=5, color=ft.Colors.BLUE_600, bgcolor=ft.Colors.BLUE_100),

            ft.Divider(height=8),

            ft.Text(f"Mes en Curso · {mes_actual['periodo']} (Estimativo): {format_ars(ventas_mes)} / {format_ars(obj_mensual)}", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.PURPLE_900),
            ft.Text(f"Sin IVA (÷1.21): {format_ars(sin_iva_mes)}  ·  Ganancia Bolsillo ({porc:g}%): {format_ars(neto_mes)}", size=12, color=ft.Colors.GREEN_800, weight=ft.FontWeight.W_700),
            ft.Text("Estimativo (sujeto a stock y facturación real de empresa)", size=10, color=ft.Colors.GREY_600, italic=True),
            ft.ProgressBar(value=prog_mes, height=10, border_radius=5, color=ft.Colors.PURPLE_500, bgcolor=ft.Colors.PURPLE_100),
        ]
        if aviso_mes_txt:
            dash_controls.append(
                ft.Container(
                    bgcolor=ft.Colors.ORANGE_50,
                    border=ft.Border.all(1, ft.Colors.ORANGE_300),
                    border_radius=8,
                    padding=8,
                    content=ft.Row([
                        ft.Icon(ft.Icons.EVENT_NOTE, color=ft.Colors.ORANGE_800, size=18),
                        ft.Text(aviso_mes_txt, size=11, color=ft.Colors.ORANGE_900, weight=ft.FontWeight.W_600, expand=True),
                    ], spacing=6),
                )
            )
        dash_controls.extend([
            ft.Container(height=2),
            ft.Row([
                ft.ElevatedButton(
                    "Cerrar Semana",
                    icon=ft.Icons.ARCHIVE,
                    on_click=on_cerrar_semana,
                    bgcolor=ft.Colors.ORANGE_600,
                    color=ft.Colors.WHITE,
                    expand=True,
                ),
                ft.ElevatedButton(
                    "Cerrar Mes",
                    icon=ft.Icons.CALENDAR_MONTH,
                    on_click=open_cerrar_mes_dialog,
                    bgcolor=ft.Colors.PURPLE_700,
                    color=ft.Colors.WHITE,
                    expand=True,
                ),
            ], spacing=8),
        ])

        dash_card = ft.Container(
            bgcolor=ft.Colors.WHITE,
            border_radius=12,
            border=ft.Border.all(1, ft.Colors.GREY_300),
            padding=14,
            content=ft.Column(dash_controls, spacing=6),
        )
        dashboard_col.controls.append(dash_card)

        if dias_con_ventas:
            prom_bruto = sum(_efectivo_dia(r) for r in dias_con_ventas) / len(dias_con_ventas)
            prom_sin_iva = calcular_neto_sin_iva(prom_bruto)
            prom_bolsillo = sum(r.total_neto for r in dias_con_ventas) / len(dias_con_ventas)

            content_col.controls.append(
                ft.Container(
                    bgcolor=ft.Colors.BLUE_50,
                    border=ft.Border.all(1, ft.Colors.BLUE_200),
                    border_radius=10,
                    padding=10,
                    content=ft.Row([
                        ft.Icon(ft.Icons.BAR_CHART, color=ft.Colors.BLUE_800),
                        ft.Column([
                            ft.Text(
                                f"Promedio Diario ({len(dias_con_ventas)} días con ventas): {format_ars(prom_bruto)} / día",
                                weight=ft.FontWeight.BOLD,
                                size=12,
                                color=ft.Colors.BLUE_900,
                            ),
                            ft.Text(
                                f"Sin IVA promedio: {format_ars(prom_sin_iva)} · Bolsillo promedio: {format_ars(prom_bolsillo)}",
                                size=11,
                                color=ft.Colors.BLUE_800,
                            ),
                        ], expand=True, spacing=2),
                    ]),
                )
            )

        if mejor_dia and _efectivo_dia(mejor_dia) > 0:
            mejor_bruto = _efectivo_dia(mejor_dia)
            ticket_prom = calcular_ticket_promedio(mejor_bruto, mejor_dia.clientes_compraron)
            sin_iva_mejor = calcular_neto_sin_iva(mejor_bruto)
            etiqueta_mejor = "Fact. Real" if (mejor_dia.facturado_real and mejor_dia.facturado_real > 0) else "Preventa"
            content_col.controls.append(
                ft.Container(
                    bgcolor=ft.Colors.GREEN_50,
                    border=ft.Border.all(1, ft.Colors.GREEN_300),
                    border_radius=10,
                    padding=10,
                    content=ft.Row([
                        ft.Icon(ft.Icons.TRENDING_UP, color=ft.Colors.GREEN_700),
                        ft.Column([
                            ft.Text(
                                f"Mejor Jornada ({etiqueta_mejor}): {mejor_dia.dia_semana} {mejor_dia.fecha} ({format_ars(mejor_bruto)})",
                                weight=ft.FontWeight.BOLD,
                                size=12,
                                color=ft.Colors.GREEN_900,
                            ),
                            ft.Text(
                                f"Sin IVA: {format_ars(sin_iva_mejor)} · Bolsillo: {format_ars(mejor_dia.total_neto)} · Ticket prom.: {format_ars(ticket_prom)}",
                                size=11,
                                color=ft.Colors.GREEN_800,
                            ),
                        ], expand=True, spacing=2),
                    ]),
                )
            )

        # Selector Por Día / Por Semana / Por Mes
        tab_actual = state["tab"]
        is_dia = tab_actual == "DIA"
        is_sem = tab_actual == "SEMANA"
        is_mes = tab_actual == "MES"
        content_col.controls.append(
            ft.Row([
                ft.ElevatedButton(
                    "Por Día",
                    icon=ft.Icons.CALENDAR_TODAY,
                    expand=True,
                    bgcolor=ft.Colors.BLUE_800 if is_dia else ft.Colors.WHITE,
                    color=ft.Colors.WHITE if is_dia else ft.Colors.BLUE_GREY_800,
                    on_click=lambda e: switch_tab("DIA"),
                ),
                ft.ElevatedButton(
                    "Por Semana",
                    icon=ft.Icons.BAR_CHART,
                    expand=True,
                    bgcolor=ft.Colors.BLUE_800 if is_sem else ft.Colors.WHITE,
                    color=ft.Colors.WHITE if is_sem else ft.Colors.BLUE_GREY_800,
                    on_click=lambda e: switch_tab("SEMANA"),
                ),
                ft.ElevatedButton(
                    "Por Mes",
                    icon=ft.Icons.CALENDAR_MONTH,
                    expand=True,
                    bgcolor=ft.Colors.PURPLE_700 if is_mes else ft.Colors.WHITE,
                    color=ft.Colors.WHITE if is_mes else ft.Colors.BLUE_GREY_800,
                    on_click=lambda e: switch_tab("MES"),
                ),
            ], spacing=6)
        )

        if is_dia:
            content_col.controls.append(
                ft.Text(
                    "Historial de Ventas por Día (tocá un día para ver detalle o cargar Facturado Real)",
                    weight=ft.FontWeight.BOLD,
                    size=13,
                    color=ft.Colors.BLUE_GREY_800,
                )
            )
            if not resumenes:
                content_col.controls.append(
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
                    tiene_real = r.facturado_real is not None and r.facturado_real > 0
                    monto_base = r.facturado_real if tiene_real else r.total_bruto
                    sin_iva_r = calcular_neto_sin_iva(monto_base)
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
                                content=ft.Text(f"{r.pedidos_fuera_ruta} fuera ruta", size=11, color=ft.Colors.INDIGO_900, weight=ft.FontWeight.BOLD),
                            )
                        )

                    banner_faltante = None
                    if tiene_real:
                        diff = r.facturado_real - r.total_bruto
                        pct = (diff / r.total_bruto * 100.0) if r.total_bruto > 0 else 0.0
                        com_prev = calcular_ganancia_neta(r.total_bruto, porc)
                        com_diff = r.total_neto - com_prev
                        es_baja = diff < 0
                        banner_faltante = ft.Container(
                            bgcolor=ft.Colors.ORANGE_50 if es_baja else ft.Colors.GREEN_50,
                            border=ft.Border.all(1, ft.Colors.ORANGE_200 if es_baja else ft.Colors.GREEN_200),
                            border_radius=6,
                            padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                            content=ft.Text(
                                f"Preventa: {format_ars(r.total_bruto)} · Faltantes/Ajuste: {_fmt_signed_ars(diff)} ({pct:+.1f}%) · Comisión: {_fmt_signed_ars(com_diff)}",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=ft.Colors.ORANGE_900 if es_baja else ft.Colors.GREEN_900,
                            ),
                        )

                    btn_fact_real = ft.TextButton(
                        "Editar Fact. Real" if tiene_real else "Cargar Facturado Real (WPP)",
                        icon=ft.Icons.RECEIPT_LONG,
                        on_click=lambda e, res=r: open_facturado_real_dialog(res),
                    )

                    col_card = [
                        ft.Row([
                            ft.Column([
                                ft.Text(f"{r.dia_semana} · {r.fecha}", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.BLUE_900),
                                ft.Text(
                                    f"Sin IVA (÷1.21): {format_ars(sin_iva_r)} · Contado: {format_ars(r.total_contado)} · Fiado: {format_ars(r.total_fiado)}",
                                    size=11,
                                    color=ft.Colors.GREY_700,
                                ),
                            ], expand=True, spacing=2),
                            ft.Column([
                                ft.Text(format_ars(monto_base), weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.BLUE_900),
                                ft.Text(
                                    f"{'Fact. Real · ' if tiene_real else ''}Bolsillo: {format_ars(r.total_neto)}",
                                    size=11,
                                    color=ft.Colors.GREEN_700,
                                    weight=ft.FontWeight.W_600,
                                ),
                            ], horizontal_alignment=ft.CrossAxisAlignment.END, spacing=2),
                        ]),
                    ]
                    if banner_faltante is not None:
                        col_card.append(banner_faltante)
                    col_card.append(ft.Row(badges, wrap=True, spacing=6))
                    col_card.append(ft.Row([btn_fact_real], alignment=ft.MainAxisAlignment.END))

                    card = ft.Container(
                        bgcolor=ft.Colors.WHITE,
                        border=ft.Border.all(1, ft.Colors.GREY_300),
                        border_radius=10,
                        padding=12,
                        on_click=lambda e, res=r: open_detalle_dia(res),
                        content=ft.Column(col_card, spacing=6),
                    )
                    content_col.controls.append(card)
        elif is_sem:
            # Vista Por Semana
            content_col.controls.append(
                ft.Row([
                    ft.Text("Historial Semanal", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.BLUE_GREY_800, expand=True),
                    ft.ElevatedButton(
                        "+ Cargar Semana",
                        icon=ft.Icons.ADD,
                        bgcolor=ft.Colors.BLUE_700,
                        color=ft.Colors.WHITE,
                        on_click=lambda e: open_semana_dialog(),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER)
            )

            # Semana en curso calculada automáticamente desde ventas_diarias + facturacion_diaria
            sem_auto = viewmodel.get_resumen_semana_en_curso()
            auto_sub = (
                f"Del {sem_auto['desde']} al {sem_auto['hasta']} · "
                f"{sem_auto['dias_con_actividad']} días con ventas · {sem_auto['cant_compras']} compras"
            )
            if sem_auto["dias_con_fact_real"] > 0 and abs(sem_auto["efectivo_bruto"] - sem_auto["preventa_bruto"]) > 0.01:
                auto_sub += f"\nPreventa en calle: {format_ars(sem_auto['preventa_bruto'])} (con {sem_auto['dias_con_fact_real']} días ajustados a Facturado Real)"

            content_col.controls.append(
                ft.Container(
                    bgcolor=ft.Colors.BLUE_50,
                    border=ft.Border.all(1, ft.Colors.BLUE_300),
                    border_radius=10,
                    padding=12,
                    content=ft.Column([
                        ft.Text("Semana en Curso (Automática · Lunes a Hoy)", weight=ft.FontWeight.BOLD, size=13, color=ft.Colors.BLUE_900),
                        ft.Text(auto_sub, size=11, color=ft.Colors.BLUE_800),
                        _build_metric_badges(sem_auto["efectivo_bruto"], porc, bolsillo_override=sem_auto["bolsillo_efectivo"]),
                    ], spacing=4),
                )
            )

            semanas = viewmodel.get_cierres_semanales()
            if not semanas:
                content_col.controls.append(
                    ft.Container(
                        padding=20,
                        bgcolor=ft.Colors.WHITE,
                        border_radius=10,
                        border=ft.Border.all(1, ft.Colors.GREY_200),
                        content=ft.Column([
                            ft.Icon(ft.Icons.DATE_RANGE, size=38, color=ft.Colors.GREY_400),
                            ft.Text("Todavía no hay semanas cerradas o cargadas.", color=ft.Colors.GREY_600, weight=ft.FontWeight.W_500),
                            ft.Text(
                                "Tocá '+ Cargar Semana' arriba para anotar tu Semana 1 o Semana 2 directamente sin tocar clientes.",
                                size=12,
                                color=ft.Colors.GREY_500,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
                    )
                )
            else:
                for s in semanas:
                    def on_borrar_semana(ev, cierre_obj=s):
                        viewmodel.eliminar_cierre_semanal(cierre_obj.id)
                        refresh()
                        show_snack(page, f"Semana '{cierre_obj.etiqueta}' eliminada.")

                    content_col.controls.append(
                        ft.Container(
                            bgcolor=ft.Colors.WHITE,
                            border=ft.Border.all(1, ft.Colors.GREY_300),
                            border_radius=10,
                            padding=12,
                            content=ft.Column([
                                ft.Row([
                                    ft.Column([
                                        ft.Text(s.etiqueta, weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.BLUE_900),
                                        ft.Text(f"Fecha: {s.fecha}", size=11, color=ft.Colors.GREY_600),
                                    ], expand=True, spacing=2),
                                    ft.Row([
                                        ft.IconButton(
                                            ft.Icons.EDIT,
                                            icon_color=ft.Colors.BLUE_700,
                                            tooltip="Editar semana",
                                            icon_size=20,
                                            on_click=lambda ev, c_obj=s: open_semana_dialog(c_obj),
                                        ),
                                        ft.IconButton(
                                            ft.Icons.DELETE_OUTLINE,
                                            icon_color=ft.Colors.RED_600,
                                            tooltip="Eliminar semana",
                                            icon_size=20,
                                            on_click=on_borrar_semana,
                                        ),
                                    ], spacing=0, tight=True),
                                ]),
                                _build_metric_badges(s.total_bruto, porc),
                            ], spacing=4),
                        )
                    )
        else:
            # Vista Por Mes: Ganancia Mensual Automática separada por mes + Cierres de 4 Semanas Archivados
            content_col.controls.append(
                ft.Row([
                    ft.Text("Ganancia Mensual por Período", weight=ft.FontWeight.BOLD, size=14, color=ft.Colors.PURPLE_900, expand=True),
                    ft.ElevatedButton(
                        "+ Cerrar Mes (4 Sem.)",
                        icon=ft.Icons.CALENDAR_MONTH,
                        bgcolor=ft.Colors.PURPLE_700,
                        color=ft.Colors.WHITE,
                        on_click=open_cerrar_mes_dialog,
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER)
            )

            for ma in meses_auto:
                es_actual_m = (ma["ym"] == hoy_ym)
                br_prev = float(ma["preventa_bruto"] or 0.0)
                br_efec = float(ma["efectivo_bruto"] or 0.0)
                lineas_m = [
                    f"{ma['dias_trabajados']} días trabajados · {ma['clientes_compraron']} compras",
                    f"Bruto Preventa: {format_ars(br_prev)}",
                ]
                if ma["dias_con_fact_real"] > 0 and abs(br_efec - br_prev) > 0.01:
                    lineas_m.append(f"Con Facturado Real ({ma['dias_con_fact_real']} d.): {format_ars(br_efec)}")
                lineas_m.append(f"Sin IVA (÷1.21): {format_ars(ma['sin_iva'])}")
                lineas_m.append("Estimativo (sujeto a faltantes de stock / facturación real)")

                content_col.controls.append(
                    ft.Container(
                        bgcolor=ft.Colors.PURPLE_50 if es_actual_m else ft.Colors.WHITE,
                        border=ft.Border.all(1.5 if es_actual_m else 1, ft.Colors.PURPLE_400 if es_actual_m else ft.Colors.GREY_300),
                        border_radius=10,
                        padding=12,
                        content=ft.Column([
                            ft.Row([
                                ft.Text(
                                    f"{ma['periodo']}" + (" (En Curso)" if es_actual_m else ""),
                                    weight=ft.FontWeight.BOLD,
                                    size=15,
                                    color=ft.Colors.PURPLE_900,
                                    expand=True,
                                ),
                                ft.Text(
                                    f"Ganancia ({porc:g}%): {format_ars(ma['ganancia_bolsillo'])}",
                                    weight=ft.FontWeight.BOLD,
                                    size=14,
                                    color=ft.Colors.GREEN_800,
                                ),
                            ]),
                            ft.Text("\n".join(lineas_m), size=11, color=ft.Colors.BLUE_GREY_800),
                        ], spacing=4),
                    )
                )

            content_col.controls.append(ft.Divider(height=10))
            content_col.controls.append(
                ft.Text("Cierres de Mes Archivados (4 Semanas)", weight=ft.FontWeight.BOLD, size=13, color=ft.Colors.BLUE_GREY_800)
            )
            meses = viewmodel.get_cierres_mensuales()
            if not meses:
                content_col.controls.append(
                    ft.Container(
                        padding=16,
                        bgcolor=ft.Colors.WHITE,
                        border_radius=10,
                        border=ft.Border.all(1, ft.Colors.GREY_200),
                        content=ft.Column([
                            ft.Icon(ft.Icons.CALENDAR_MONTH, size=32, color=ft.Colors.GREY_400),
                            ft.Text("Todavía no archivaste un cierre manual de 4 semanas.", color=ft.Colors.GREY_600, size=12, weight=ft.FontWeight.W_500),
                            ft.Text(
                                "Cuando completes 4 semanas o cambie el mes, tocá '+ Cerrar Mes (4 Sem.)' arriba para guardar una foto oficial del período.",
                                size=11,
                                color=ft.Colors.GREY_500,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=4),
                    )
                )
            else:
                for m in meses:
                    def on_borrar_mes(ev, mes_obj=m):
                        def confirmar_del(e2):
                            viewmodel.eliminar_cierre_mensual(mes_obj.id)
                            page.pop_dialog()
                            refresh()
                            show_snack(page, f"Cierre mensual '{mes_obj.periodo}' eliminado.")

                        dlg_del_m = ft.AlertDialog(
                            modal=True,
                            title=ft.Text("Eliminar Cierre Mensual", weight=ft.FontWeight.BOLD),
                            content=ft.Text(f"¿Eliminar el registro de cierre '{mes_obj.periodo}'?"),
                            actions=[
                                ft.TextButton("Cancelar", on_click=lambda e2: (page.pop_dialog(), page.update())),
                                ft.ElevatedButton("Eliminar", on_click=confirmar_del, bgcolor=ft.Colors.RED_700, color=ft.Colors.WHITE),
                            ],
                        )
                        page.show_dialog(dlg_del_m)
                        page.update()

                    base_mes = m.total_bruto
                    tiene_real = abs(m.total_bruto - m.total_preventa) > 0.01
                    sub_mes = f"Cerrado el {m.fecha_cierre} · {m.cantidad_semanas} semanas"
                    if tiene_real:
                        sub_mes += f"\nPreventa estimada: {format_ars(m.total_preventa)} | Base liquidada: {format_ars(m.total_bruto)}"
                    if m.detalle:
                        sub_mes += f"\n{m.detalle}"

                    content_col.controls.append(
                        ft.Container(
                            bgcolor=ft.Colors.WHITE,
                            border=ft.Border.all(1, ft.Colors.PURPLE_200),
                            border_radius=10,
                            padding=12,
                            content=ft.Column([
                                ft.Row([
                                    ft.Column([
                                        ft.Text(m.periodo, weight=ft.FontWeight.BOLD, size=15, color=ft.Colors.PURPLE_900),
                                        ft.Text(sub_mes, size=11, color=ft.Colors.BLUE_GREY_700),
                                    ], expand=True, spacing=2),
                                    ft.IconButton(
                                        ft.Icons.DELETE_OUTLINE,
                                        icon_color=ft.Colors.RED_600,
                                        tooltip="Eliminar cierre mensual",
                                        icon_size=20,
                                        on_click=on_borrar_mes,
                                    ),
                                ]),
                                _build_metric_badges(base_mes, porc, bolsillo_override=m.total_neto),
                            ], spacing=4),
                        )
                    )

        try:
            page.update()
        except Exception:
            pass

    root = ft.ListView(
        expand=True,
        spacing=10,
        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
        controls=[dashboard_col, content_col],
    )
    refresh()
    return root, refresh
