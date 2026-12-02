import os
import shutil
import sqlite3
import tempfile
import unittest

from data.database import (
    init_db,
    export_db_to_json,
    import_db_from_json,
)
from data.client_repository import ClientRepository
from domain.models import Cliente
from domain.calculations import (
    calcular_neto_sin_iva,
    calcular_ganancia_neta,
    calcular_efectividad_ruta,
    calcular_ticket_promedio,
    calcular_restante_objetivo,
)
from domain.pdf_parser import parse_pedido_text, parse_pedidos_text
from domain.route_optimizer import (
    parse_coords_from_text,
    optimizar_recorrido_2opt,
    build_google_maps_multi_stop_url,
)
from presentation.helpers import format_ars, format_num_input, parse_monto
from presentation.viewmodel import PreventaViewModel


class TestAppPreventistaV2(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="preventa_test_")
        self.db_path = os.path.join(self.tmpdir, "test_preventa.db")
        init_db(self.db_path)
        self.repo = ClientRepository(db_path=self.db_path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_01_migracion_sin_perdida_de_datos(self):
        """Verifica migración desde una copia exacta del preventa.db real (54 clientes)."""
        prod_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preventa.db")
        if not os.path.exists(prod_db):
            self.skipTest("No existe preventa.db local para prueba de migración")

        migrated_db = os.path.join(self.tmpdir, "migrated.db")
        shutil.copy2(prod_db, migrated_db)

        conn_before = sqlite3.connect(migrated_db)
        count_before = conn_before.execute("SELECT count(*) FROM clientes").fetchone()[0]
        conn_before.close()

        init_db(migrated_db)

        conn_after = sqlite3.connect(migrated_db)
        count_after = conn_after.execute("SELECT count(*) FROM clientes").fetchone()[0]
        cols = {r[1] for r in conn_after.execute("PRAGMA table_info(clientes)").fetchall()}
        tables = {r[0] for r in conn_after.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn_after.close()

        self.assertGreaterEqual(count_after, count_before)
        self.assertEqual(count_after, 102)
        for expected_col in ("telefono", "notas", "motivo_no_compra", "monto_contado_hoy", "monto_fiado_hoy", "es_fuera_de_ruta", "dia_origen", "cliente_maestro_id"):
            self.assertIn(expected_col, cols)
        self.assertIn("ventas_diarias", tables)
        self.assertIn("movimientos_cc", tables)

    def test_02_ventas_contado_cc_parcial_y_cobranza(self):
        c_id = self.repo.insertar_cliente(Cliente(
            id=None,
            dia_semana="MARTES",
            codigo_cliente="T100",
            nombre_cliente="Carlos Gomez",
            nombre_comercio="Despensa Sol",
            ubicacion="Av. Argentina 500",
            hora_apertura="08:00",
            hora_cierre="21:00",
            cuenta_corriente=0,
            saldo_deudor=0.0,
            estado_visita="PENDIENTE",
            importe_venta=0.0,
            sort_position=0.0,
            sincronizado=0,
            ultima_modificacion="",
            telefono="2994555666",
            notas="Tocar timbre",
        ))

        # 1. Venta al contado
        c1 = self.repo.registrar_visita_venta(c_id, 100000.0, "CONTADO", 0.0, 5.0, fecha_override="2026-11-10")
        self.assertEqual(c1.estado_visita, "COMPRO")
        self.assertEqual(c1.importe_venta, 100000.0)
        self.assertEqual(c1.monto_contado_hoy, 100000.0)
        self.assertEqual(c1.monto_fiado_hoy, 0.0)
        self.assertEqual(c1.saldo_deudor, 0.0)

        # 2. Edición en el mismo día a Entrega Parcial ($120.000 total, entrega $40.000, fía $80.000)
        c2 = self.repo.registrar_visita_venta(c_id, 120000.0, "PARCIAL", 40000.0, 5.0, fecha_override="2026-11-10")
        self.assertEqual(c2.monto_contado_hoy, 40000.0)
        self.assertEqual(c2.monto_fiado_hoy, 80000.0)
        self.assertEqual(c2.saldo_deudor, 80000.0)
        self.assertEqual(c2.cuenta_corriente, 1)

        # 3. Agregado extra fiado de $20.000
        c3 = self.repo.sumar_venta_extra(c_id, 20000.0, a_cuenta_corriente=True, porcentaje_comision=5.0, fecha_override="2026-11-10")
        self.assertEqual(c3.importe_venta, 140000.0)
        self.assertEqual(c3.monto_fiado_hoy, 100000.0)
        self.assertEqual(c3.saldo_deudor, 100000.0)

        # 4. Cobranza en cuenta corriente de $35.000
        nuevo_saldo = self.repo.registrar_cobranza(c_id, 35000.0, "Pago efectivo", fecha_override="2026-11-11")
        self.assertEqual(nuevo_saldo, 65000.0)

        movs = self.repo.get_movimientos_cc(c_id)
        self.assertGreaterEqual(len(movs), 3)
        self.assertEqual(movs[0].tipo, "PAGO_COBRANZA")
        self.assertEqual(movs[0].saldo_resultante, 65000.0)

        # 5. Historial por día
        resumenes = self.repo.get_resumen_por_dias()
        self.assertTrue(any(r.fecha == "2026-11-10" and r.total_bruto == 140000.0 and r.total_fiado == 100000.0 for r in resumenes))
        detalle = self.repo.get_detalle_ventas_dia("2026-11-10", "MARTES")
        self.assertEqual(len(detalle), 1)
        self.assertEqual(detalle[0].importe_total, 140000.0)

    def test_03_pedido_fuera_de_ruta_jueves_en_martes_y_cierre_semana(self):
        """Cliente del JUEVES pide un MARTES -> suma al martes, sincroniza deuda y se limpia al cerrar semana."""
        jueves_id = self.repo.insertar_cliente(Cliente(
            id=None,
            dia_semana="JUEVES",
            codigo_cliente="J01",
            nombre_cliente="Laura Diaz",
            nombre_comercio="Kiosco Jueves",
            ubicacion="Belgrano 220",
            hora_apertura="",
            hora_cierre="",
            cuenta_corriente=1,
            saldo_deudor=10000.0,
            estado_visita="PENDIENTE",
            importe_venta=0.0,
            sort_position=100.0,
            sincronizado=0,
            ultima_modificacion="",
        ))

        # Estando en MARTES, carga pedido fuera de ruta para el cliente del JUEVES ($50.000 fiado)
        martes_card = self.repo.registrar_pedido_fuera_de_ruta(
            cliente_origen_id=jueves_id,
            dia_destino="MARTES",
            importe_total=50000.0,
            modalidad_pago="CUENTA_CORRIENTE",
            monto_entregado=0.0,
            porcentaje_comision=5.0,
            fecha_override="2026-11-17",
        )

        self.assertEqual(martes_card.dia_semana, "MARTES")
        self.assertEqual(martes_card.es_fuera_de_ruta, 1)
        self.assertEqual(martes_card.dia_origen, "JUEVES")
        self.assertEqual(martes_card.cliente_maestro_id, jueves_id)
        self.assertEqual(martes_card.importe_venta, 50000.0)
        self.assertEqual(martes_card.saldo_deudor, 60000.0)

        # El cliente original del JUEVES sigue en JUEVES y tiene su saldo sincronizado a $60.000
        jueves_actualizado = self.repo.get_cliente_by_id(jueves_id)
        self.assertEqual(jueves_actualizado.dia_semana, "JUEVES")
        self.assertEqual(jueves_actualizado.saldo_deudor, 60000.0)

        # En resumen del martes figura el pedido fuera de ruta
        resumenes = self.repo.get_resumen_por_dias()
        r_martes = [r for r in resumenes if r.fecha == "2026-11-17" and r.dia_semana == "MARTES"][0]
        self.assertEqual(r_martes.total_bruto, 50000.0)
        self.assertEqual(r_martes.pedidos_fuera_ruta, 1)

        # La vista de deudores NO debe duplicar al cliente
        deudores = self.repo.get_clientes_con_deuda(incluir_habilitados_sin_deuda=False)
        kioscos = [d for d in deudores if d.nombre_comercio == "Kiosco Jueves"]
        self.assertEqual(len(kioscos), 1)
        self.assertEqual(kioscos[0].saldo_deudor, 60000.0)

        # Cerrar semana limpia tarjeta temporal del martes, pero conserva cliente del jueves, deuda y el historial diario
        self.repo.cerrar_semana(total_bruto=50000.0, total_neto=calcular_ganancia_neta(50000.0, 5.0))
        martes_despues = self.repo.get_clientes_por_dia("MARTES")
        self.assertFalse(any(c.nombre_comercio == "Kiosco Jueves" for c in martes_despues))

        jueves_despues = self.repo.get_cliente_by_id(jueves_id)
        self.assertIsNotNone(jueves_despues)
        self.assertEqual(jueves_despues.saldo_deudor, 60000.0)
        self.assertEqual(jueves_despues.estado_visita, "PENDIENTE")

        # Historial diario sigue intacto después de cerrar semana
        detalle_post = self.repo.get_detalle_ventas_dia("2026-11-17", "MARTES")
        self.assertEqual(len(detalle_post), 1)
        self.assertEqual(detalle_post[0].importe_total, 50000.0)

    def test_04_export_import_json_y_calculos(self):
        c_id = self.repo.insertar_cliente(Cliente(
            id=None, dia_semana="VIERNES", codigo_cliente="V1", nombre_cliente="Ana",
            nombre_comercio="Almacen Ana", ubicacion="Mitre 10", hora_apertura="", hora_cierre="",
            cuenta_corriente=1, saldo_deudor=25000.0, estado_visita="PENDIENTE",
            importe_venta=0.0, sort_position=100.0, sincronizado=0, ultima_modificacion="",
        ))
        self.repo.registrar_visita_venta(c_id, 80000.0, "CONTADO", 0.0, 5.0, fecha_override="2026-11-14")

        raw_json = export_db_to_json(self.db_path)

        restored_db = os.path.join(self.tmpdir, "restored.db")
        counts = import_db_from_json(raw_json, restored_db)
        self.assertGreaterEqual(counts["clientes"], 1)
        self.assertEqual(counts["ventas_diarias"], 1)

        repo_restored = ClientRepository(db_path=restored_db)
        viernes = repo_restored.get_clientes_por_dia("VIERNES")
        ana = [c for c in viernes if c.nombre_comercio == "Almacen Ana"][0]
        self.assertEqual(ana.saldo_deudor, 25000.0)
        self.assertEqual(ana.importe_venta, 80000.0)

        self.assertAlmostEqual(calcular_efectividad_ruta(10, 20), 50.0)
        self.assertAlmostEqual(calcular_ticket_promedio(150000.0, 3), 50000.0)
        self.assertAlmostEqual(calcular_restante_objetivo(1200000.0, 1800000.0), 600000.0)

    def test_05_calculos_iva_semanas_y_eliminar_venta_diaria(self):
        # 1. Cálculo exacto (Bruto / 1.21) * 0.05
        bruto = 1210000.0
        sin_iva = calcular_neto_sin_iva(bruto)
        neto = calcular_ganancia_neta(bruto, 5.0)
        self.assertAlmostEqual(sin_iva, 1000000.0)
        self.assertAlmostEqual(neto, 50000.0)

        # 2. Carga manual, edición y eliminación de semanas
        id_s1 = self.repo.guardar_cierre_semanal("Semana 1 Noviembre", 5000000.0, 5.0, fecha_override="2026-11-07")
        id_s2 = self.repo.guardar_cierre_semanal("Semana 2 Noviembre", 6000000.0, 5.0, fecha_override="2026-11-14")
        semanas = self.repo.get_cierres_semanales()
        self.assertEqual(len(semanas), 2)
        self.assertAlmostEqual(self.repo.get_ventas_historicas_mes(), 11000000.0)

        # Editar Semana 1
        self.repo.guardar_cierre_semanal("Semana 1 Noviembre (Aj.)", 5500000.0, 5.0, cierre_id=id_s1, fecha_override="2026-11-07")
        self.assertAlmostEqual(self.repo.get_ventas_historicas_mes(), 11500000.0)

        self.repo.eliminar_cierre_semanal(id_s2)
        self.assertAlmostEqual(self.repo.get_ventas_historicas_mes(), 5500000.0)

        # 3. Eliminar venta diaria anómala (para desbuguear Mejor Jornada)
        lunes_c = self.repo.get_clientes_por_dia("LUNES")[0]
        self.repo.registrar_visita_venta(lunes_c.id, 9999999.0, "CUENTA_CORRIENTE", 0.0, 5.0, fecha_override="2026-11-18")
        detalle = self.repo.get_detalle_ventas_dia("2026-11-18", "LUNES")
        self.assertEqual(len(detalle), 1)

        self.repo.eliminar_venta_diaria(detalle[0].id)
        self.assertEqual(len(self.repo.get_detalle_ventas_dia("2026-11-18", "LUNES")), 0)
        c_post = self.repo.get_cliente_by_id(lunes_c.id)
        self.assertEqual(c_post.estado_visita, "PENDIENTE")
        self.assertEqual(c_post.importe_venta, 0.0)
        self.assertEqual(c_post.saldo_deudor, 0.0)

    def test_06_sync_nuevos_clientes_sin_tocar_existentes(self):
        prod_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "preventa.db")
        if not os.path.exists(prod_db):
            self.skipTest("No existe preventa.db local para prueba de sincronización")

        migrated_db = os.path.join(self.tmpdir, "sync_real.db")
        shutil.copy2(prod_db, migrated_db)

        # Simular ventas y deuda previa en un cliente existente
        conn = sqlite3.connect(migrated_db)
        conn.execute(
            "UPDATE clientes SET estado_visita='COMPRO', importe_venta=12345.67, saldo_deudor=8888.88 WHERE dia_semana='LUNES' AND nombre_comercio='Escuela 229 turno mañana'"
        )
        conn.commit()
        conn.close()

        init_db(migrated_db)
        repo_sync = ClientRepository(db_path=migrated_db)

        lunes = repo_sync.get_clientes_por_dia("LUNES")
        martes = repo_sync.get_clientes_por_dia("MARTES")
        miercoles = repo_sync.get_clientes_por_dia("MIERCOLES")
        jueves = repo_sync.get_clientes_por_dia("JUEVES")
        viernes = repo_sync.get_clientes_por_dia("VIERNES")

        self.assertEqual(len(lunes), 21)
        self.assertEqual(len(martes), 30)
        self.assertEqual(len(miercoles), 27)
        self.assertEqual(len(jueves), 21)
        self.assertEqual(len(viernes), 3)

        # Verificar que el cliente existente no fue modificado ni reseteado
        escuela = [c for c in lunes if c.nombre_comercio == "Escuela 229 turno mañana"][0]
        self.assertAlmostEqual(escuela.importe_venta, 12345.67)
        self.assertAlmostEqual(escuela.saldo_deudor, 8888.88)
        self.assertEqual(escuela.estado_visita, "COMPRO")

    def test_07_centavos_exactos_y_pdf_parser(self):
        # 1. Formato exacto con centavos
        self.assertEqual(format_ars(59099.64), "$59,099.64")
        self.assertEqual(format_num_input(59099.64), "59099.64")
        self.assertEqual(format_num_input(59100.00), "59100")
        self.assertAlmostEqual(parse_monto("$59,099.64"), 59099.64)
        self.assertAlmostEqual(parse_monto("59099,64"), 59099.64)
        self.assertAlmostEqual(parse_monto("59.099,64"), 59099.64)

        # 2. Parser con estructura exacta del PDF CAMBE / Sistemas Ceibo
        pdf_ocr_sample = """Dist.-Centenario
Pedido: 2371
Generado el 23/11/26
Código de Cliente: 46257692
CUIT: MON 46257692
Nombre: MERCADO NMA Lista precios: 0
Comercio: OJEDA AGUSTINA JAEL Tipo: C
Provincia: NEUQUEN - CENTENARIO
Dirección: ANIBAL TROILO 590 Total Pedido: $59,099.64
"""
        parsed = parse_pedido_text(pdf_ocr_sample)
        self.assertEqual(parsed["numero_pedido"], "2371")
        self.assertEqual(parsed["codigo_cliente"], "46257692")
        self.assertEqual(parsed["nombre_comercio"], "MERCADO NMA")
        self.assertEqual(parsed["nombre_cliente"], "OJEDA AGUSTINA JAEL")
        self.assertEqual(parsed["direccion"], "ANIBAL TROILO 590")
        self.assertEqual(parsed["tipo_comprobante"], "C")
        self.assertAlmostEqual(parsed["total_pedido"], 59099.64)

        # 3. Como MERCADO NMA aún no existe, detectarlo como nuevo, crearlo en JUEVES y verificar detector de duplicado
        match_before = self.repo.buscar_cliente_desde_pdf(parsed, dia_preferido="JUEVES")
        self.assertIsNone(match_before)

        from presentation.viewmodel import PreventaViewModel
        vm = PreventaViewModel(self.repo)
        created = vm.cargar_pedido_desde_pdf(
            dia_destino="JUEVES",
            nombre_comercio=parsed["nombre_comercio"],
            nombre_cliente=parsed["nombre_cliente"],
            codigo_cliente=parsed["codigo_cliente"],
            direccion=parsed["direccion"],
            importe_total=parsed["total_pedido"],
            modalidad_pago="CUENTA_CORRIENTE",
            cliente_existente=None,
            numero_pedido=parsed["numero_pedido"],
        )
        self.assertIsNotNone(created)
        self.assertEqual(created.dia_semana, "JUEVES")
        self.assertAlmostEqual(created.importe_venta, 59099.64)
        self.assertAlmostEqual(created.saldo_deudor, 59099.64)

        dup = vm.buscar_pedido_duplicado("2371")
        self.assertIsNotNone(dup)
        self.assertEqual(dup["nombre_comercio"], "MERCADO NMA")

        match_after = self.repo.buscar_cliente_desde_pdf(parsed, dia_preferido="JUEVES")
        self.assertIsNotNone(match_after)
        self.assertEqual(match_after.id, created.id)

    def test_08_fix_numero_pedido_ci_y_homonimos_pdf(self):
        # 1. Nota al pie con "facturación" sin número de pedido NO debe extraer "ci"
        pdf_sin_num = """Dist.-Centenario
Importante: Los precios de los items pueden sufir modificaciones al momento de facturación
Generado el 24/11/26
Código de Cliente: 6714247
Nombre: Supermercado Feva Lista precios: 0
Comercio: Maria Elena Varela Tipo: C
Dirección: MARIANO MORENO 102 Total Pedido: $170,415.84
"""
        p1 = parse_pedido_text(pdf_sin_num)
        self.assertEqual(p1["numero_pedido"], "")
        self.assertAlmostEqual(p1["total_pedido"], 170415.84)

        # 2. Si además trae Pedido numérico, extraerlo correctamente
        pdf_con_num = "Pedido N° 4812\n" + pdf_sin_num
        p2 = parse_pedido_text(pdf_con_num)
        self.assertEqual(p2["numero_pedido"], "4812")

        # 3. Limpieza de registros viejos con numero_pedido = 'ci'
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO ventas_diarias (fecha, dia_semana, cliente_id, nombre_comercio, estado_visita, importe_total, numero_pedido) "
            "VALUES ('2026-11-24', 'MARTES', 1, 'EST. SERVICIO CARGO', 'COMPRO', 319494.54, 'ci')"
        )
        conn.commit()
        conn.close()
        init_db(self.db_path)
        self.assertIsNone(self.repo.buscar_pedido_duplicado("ci"))

        # 4. Desempate de homónimos (Kiosco Laberinto Debora vs Marcos) y guardado permanente de codigo_cliente
        pdf_marcos = {
            "codigo_cliente": "99887766",
            "nombre_comercio": "Kiosco Laberinto",
            "nombre_cliente": "Velazquez Marcos",
            "nombre_raw": "Kiosco Laberinto",
            "comercio_raw": "Velazquez Marcos",
        }
        m_marcos = self.repo.buscar_cliente_desde_pdf(pdf_marcos, dia_preferido="MARTES")
        self.assertIsNotNone(m_marcos)
        self.assertEqual(m_marcos.nombre_cliente, "Velazquez Marcos")

        self.repo.completar_metadata_si_vacia(m_marcos.id, codigo="99887766", ubicacion="Calle Falsa 123")
        m_marcos_post = self.repo.get_cliente_by_id(m_marcos.id)
        self.assertEqual(m_marcos_post.codigo_cliente, "99887766")

    def test_09_fuera_de_ruta_limpieza_diaria_reset_y_facturado_real(self):
        import datetime

        # 1. Tarjeta Fuera de Ruta de un día anterior se limpia automáticamente conservando ventas_diarias y deuda
        jueves_c = self.repo.get_clientes_por_dia("JUEVES")[0]
        fr = self.repo.registrar_pedido_fuera_de_ruta(
            cliente_origen_id=jueves_c.id,
            dia_destino="LUNES",
            importe_total=75000.0,
            modalidad_pago="CUENTA_CORRIENTE",
            fecha_override="2026-11-16",
        )
        self.assertEqual(fr.es_fuera_de_ruta, 1)

        # Simular que fue cargada ayer (2026-11-23)
        ayer = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE clientes SET ultima_modificacion = ? WHERE id = ?", (ayer + "T14:00:00", fr.id))
        conn.commit()
        conn.close()

        removed = self.repo.limpiar_fuera_de_ruta_vencidos()
        self.assertEqual(removed, 1)
        lunes_post = self.repo.get_clientes_por_dia("LUNES")
        self.assertFalse(any(c.id == fr.id for c in lunes_post))
        jueves_post = self.repo.get_cliente_by_id(jueves_c.id)
        self.assertAlmostEqual(jueves_post.saldo_deudor, 75000.0)

        # 2. Volver a Pendiente (resetear_visita_cliente) revierte fiado de hoy y venta del día
        martes_c = self.repo.get_clientes_por_dia("MARTES")[0]
        hoy_str = datetime.date.today().isoformat()
        self.repo.registrar_visita_venta(martes_c.id, 40000.0, "CUENTA_CORRIENTE", 0.0, 5.0)
        self.assertAlmostEqual(self.repo.get_cliente_by_id(martes_c.id).saldo_deudor, 40000.0)

        reset_c = self.repo.resetear_visita_cliente(martes_c.id)
        self.assertEqual(reset_c.estado_visita, "PENDIENTE")
        self.assertAlmostEqual(reset_c.importe_venta, 0.0)
        self.assertAlmostEqual(reset_c.saldo_deudor, 0.0)
        self.assertEqual(len(self.repo.get_detalle_ventas_dia(hoy_str, "MARTES")), 0)

        # 3. Facturado Real (WhatsApp) y comparación vs Preventa + Reiniciar Día
        self.repo.registrar_visita_venta(martes_c.id, 3220000.0, "CONTADO", 0.0, 5.0, fecha_override=hoy_str)
        self.repo.guardar_facturado_real_dia(hoy_str, "MARTES", 2990000.0)

        res_list = self.repo.get_resumen_por_dias(porcentaje_comision=5.0)
        hoy_res = [r for r in res_list if r.fecha == hoy_str][0]
        self.assertAlmostEqual(hoy_res.total_bruto, 3220000.0)
        self.assertAlmostEqual(hoy_res.facturado_real, 2990000.0)
        self.assertAlmostEqual(hoy_res.total_neto, calcular_ganancia_neta(2990000.0, 5.0))

        sem = self.repo.get_resumen_semana_en_curso(porcentaje_comision=5.0)
        self.assertAlmostEqual(sem["efectivo_bruto"], 2990000.0)

        # Reiniciar Día limpia las tarjetas pero deja historial intacto
        self.repo.reiniciar_dia_ruta("MARTES")
        self.assertEqual(self.repo.get_cliente_by_id(martes_c.id).estado_visita, "PENDIENTE")
        self.assertEqual(len(self.repo.get_detalle_ventas_dia(hoy_str, "MARTES")), 1)

    def test_10_pdf_visita_tipo_acr_fuera_ruta_y_lote_masivo(self):
        # 1. VISITA ($0.00, 10000 *******VISITA*******) -> es_visita=True, modalidad_sugerida=NO_COMPRO
        txt_visita = """PEDIDO Nro: 2484 Fecha: 02/12/26
Codigo de cliente: 94156949
Nombre: VERDULERIA CLARA
Comercio: MENDOZA OROPEZA AUGUSTO
Direccion: PERU 415
Provincia: Neuquen - Centenario
Tipo: C
CUIT: RI 94156949
10000 *******VISITA******* 1,00 0,00 0,00
Total: 0,00"""
        p_vis = parse_pedidos_text(txt_visita)[0]
        self.assertTrue(p_vis["es_visita"])
        self.assertEqual(p_vis["modalidad_sugerida"], "NO_COMPRO")
        self.assertAlmostEqual(p_vis["total_pedido"], 0.0)
        self.assertIn("Centenario", p_vis["direccion_completa"])

        # 2. Tipo A -> Fiado CC, Tipo C -> Contado, Tipo R -> Contado
        for tipo, esperado in (("A", "CUENTA_CORRIENTE"), ("C", "CONTADO"), ("R", "CONTADO")):
            sample = f"""PEDIDO Nro: 249{tipo} Fecha: 02/12/26
Codigo de cliente: 12345
Nombre: KIOSCO PRUEBA
Comercio: PEREZ JUAN
Direccion: SAN MARTIN 100
Tipo: {tipo}
Total: 50000,00"""
            parsed = parse_pedidos_text(sample)[0]
            self.assertEqual(parsed["tipo_comprobante"], tipo)
            self.assertEqual(parsed["modalidad_sugerida"], esperado)

        # 3. Listado de pedidos multi-bloque ("Codigo cliente:" + Comercio de 2 líneas)
        listado_txt = """Listado de pedidos
Pedido: 2512
Codigo cliente: 13148382
Comercio: VERDULERIA GENIAL
ALVAREZ LUIS
Direccion: CUBA 1591
Localidad: Centenario
Provincia: Neuquen
Tipo: C
CUIT: MON 13148382
Total: 235567,36

Pedido: 2511
Codigo cliente: 26414363
Comercio: PANADERIA MI SUENO
RODRIGUEZ ROQUE
Direccion: CUBA 51
Tipo: A
Total: 45770,97
"""
        lote = parse_pedidos_text(listado_txt)
        self.assertEqual(len(lote), 2)
        self.assertEqual(lote[0]["numero_pedido"], "2512")
        self.assertEqual(lote[0]["nombre_comercio"], "VERDULERIA GENIAL")
        self.assertEqual(lote[0]["nombre_cliente"], "ALVAREZ LUIS")
        self.assertEqual(lote[1]["modalidad_sugerida"], "CUENTA_CORRIENTE")

        # 4. Cliente de JUEVES cargado por PDF estando hoy en MIERCOLES -> crea Fuera de Ruta en MIERCOLES y no toca JUEVES
        vm = PreventaViewModel(self.repo)
        vm.cambiar_dia("MIERCOLES")
        jueves_c = self.repo.get_clientes_por_dia("JUEVES")[0]
        vm.cargar_pedido_desde_pdf(
            dia_destino="MIERCOLES",
            nombre_comercio=jueves_c.nombre_comercio,
            nombre_cliente=jueves_c.nombre_cliente,
            codigo_cliente=jueves_c.codigo_cliente,
            direccion=jueves_c.ubicacion,
            importe_total=82000.0,
            modalidad_pago="CUENTA_CORRIENTE",
            cliente_existente=jueves_c,
            numero_pedido="9001",
        )
        miercoles_list = self.repo.get_clientes_por_dia("MIERCOLES")
        fr_items = [c for c in miercoles_list if c.es_fuera_de_ruta == 1 and c.dia_origen == "JUEVES"]
        self.assertEqual(len(fr_items), 1)
        self.assertAlmostEqual(fr_items[0].importe_venta, 82000.0)
        jueves_refresh = self.repo.get_cliente_by_id(jueves_c.id)
        self.assertEqual(jueves_refresh.estado_visita, "PENDIENTE")
        self.assertAlmostEqual(jueves_refresh.saldo_deudor, 82000.0)

        # 5. Cargar PDF visita ($0) -> NO_COMPRO y lote mixto
        c_mierc = [c for c in miercoles_list if c.es_fuera_de_ruta == 0][0]
        vm.cargar_pedido_desde_pdf(
            dia_destino="MIERCOLES",
            nombre_comercio=c_mierc.nombre_comercio,
            nombre_cliente=c_mierc.nombre_cliente,
            codigo_cliente=c_mierc.codigo_cliente,
            direccion=c_mierc.ubicacion,
            importe_total=0.0,
            cliente_existente=c_mierc,
            numero_pedido="2484",
            es_visita=True,
            motivo_visita="Visita sin pedido",
        )
        self.assertEqual(self.repo.get_cliente_by_id(c_mierc.id).estado_visita, "NO_COMPRO")
        self.assertAlmostEqual(self.repo.get_cliente_by_id(c_mierc.id).importe_venta, 0.0)

        res_lote = vm.cargar_lote_pedidos_pdf(
            [
                {
                    "seleccionado": True,
                    "nombre_comercio": "Nuevo Lote SA",
                    "nombre_cliente": "Tester",
                    "codigo_cliente": "778899",
                    "direccion": "Belgrano 200",
                    "importe_total": 50000.0,
                    "modalidad_pago": "CONTADO",
                    "numero_pedido": "9901",
                    "es_visita": False,
                },
                {
                    "seleccionado": True,
                    "nombre_comercio": "Nuevo Visita",
                    "nombre_cliente": "Tester 2",
                    "codigo_cliente": "778800",
                    "direccion": "Belgrano 202",
                    "importe_total": 0.0,
                    "modalidad_pago": "NO_COMPRO",
                    "numero_pedido": "9902",
                    "es_visita": True,
                },
            ],
            dia_destino="MIERCOLES",
        )
        self.assertEqual(res_lote["ventas"], 1)
        self.assertEqual(res_lote["visitas"], 1)
        self.assertAlmostEqual(res_lote["total_sumado"], 50000.0)

    def test_11_sucursales_espejo_junior_y_cochi(self):
        # Caso 1: MERCADO EL JUNIOR (44664338) vs MERCADO EL JUNIOR 2 (4338)
        j1_id = self.repo.insertar_cliente(
            Cliente(
                id=None,
                dia_semana="LUNES",
                codigo_cliente="44664338",
                nombre_cliente="MARCHESINI MARCELO JOAQUIN",
                nombre_comercio="MERCADO EL JUNIOR",
                ubicacion="MAMA MARGARITA Y VICENTE CONSOLI",
                hora_apertura="",
                hora_cierre="",
                cuenta_corriente=1,
                saldo_deudor=129664.23,
                estado_visita="PENDIENTE",
                importe_venta=0.0,
                sort_position=999.0,
                sincronizado=0,
                ultima_modificacion="",
                telefono="",
                cuit="MON 44664338",
            )
        )
        pdf_j2 = {
            "codigo_cliente": "4338",
            "cuit": "RI 4338",
            "nombre_comercio": "MERCADO EL JUNIOR 2",
            "nombre_cliente": "MARCHESINI MARCELO JOAQUIN",
            "direccion": "GUATEMALA 630",
        }
        # NO debe pisar al Junior 1
        self.assertIsNone(self.repo.buscar_cliente_desde_pdf(pdf_j2, dia_preferido="LUNES"))
        padre_detectado = self.repo.buscar_sucursal_padre_desde_pdf(pdf_j2)
        self.assertIsNotNone(padre_detectado)
        self.assertEqual(padre_detectado.id, j1_id)

        vm = PreventaViewModel(self.repo)
        vm.cambiar_dia("LUNES")
        j2_cl = vm.cargar_pedido_desde_pdf(
            dia_destino="LUNES",
            nombre_comercio="MERCADO EL JUNIOR 2",
            nombre_cliente="MARCHESINI MARCELO JOAQUIN",
            codigo_cliente="4338",
            direccion="GUATEMALA 630",
            importe_total=100830.18,
            modalidad_pago="CUENTA_CORRIENTE",
            cuit="RI 4338",
            cliente_padre_id=padre_detectado.id,
        )
        grupo = vm.get_sucursales_grupo(j2_cl.id)
        self.assertEqual(len(grupo), 2)
        self.assertAlmostEqual(sum(g.saldo_deudor for g in grupo), 129664.23 + 100830.18, places=2)

        # Caso 2: MERCADO COCHI (43372871) vs MERCADO COCHI 2 (2871)
        cochi1_id = self.repo.insertar_cliente(
            Cliente(
                id=None,
                dia_semana="MARTES",
                codigo_cliente="43372871",
                nombre_cliente="MERCADO COCHI TITULAR",
                nombre_comercio="MERCADO COCHI",
                ubicacion="CENTRO 100",
                hora_apertura="",
                hora_cierre="",
                cuenta_corriente=1,
                saldo_deudor=0.0,
                estado_visita="PENDIENTE",
                importe_venta=0.0,
                sort_position=999.0,
                sincronizado=0,
                ultima_modificacion="",
                telefono="",
                cuit="20-43372871-9",
            )
        )
        pdf_cochi2 = {
            "codigo_cliente": "2871",
            "cuit": "",
            "nombre_comercio": "MERCADO COCHI 2",
            "nombre_cliente": "MERCADO COCHI TITULAR",
            "direccion": "NORTE 200",
        }
        self.assertIsNone(self.repo.buscar_cliente_desde_pdf(pdf_cochi2, dia_preferido="MARTES"))
        padre_cochi = self.repo.buscar_sucursal_padre_desde_pdf(pdf_cochi2)
        self.assertIsNotNone(padre_cochi)
        self.assertEqual(padre_cochi.id, cochi1_id)

    def test_12_cierre_mensual_reorden_filtrado_y_optimizador_2opt(self):
        # 1. Cierre mensual separa semanas de meses anteriores
        s1_id = self.repo.guardar_cierre_semanal("Semana 1 Nov", 1000000.0, 5.0, fecha_override="2026-11-10")
        s2_id = self.repo.guardar_cierre_semanal("Semana 2 Nov", 1500000.0, 5.0, fecha_override="2026-11-17")
        c_lunes = self.repo.get_clientes_por_dia("LUNES")[0]
        self.repo.registrar_visita_venta(c_lunes.id, 500000.0, "CONTADO", 0.0, 5.0)

        vm = PreventaViewModel(self.repo)
        cierre = vm.cerrar_mes(
            periodo="Noviembre 2026",
            semana_ids=[s1_id, s2_id],
            incluir_ruta_actual=True,
            ajuste_facturado_real=0.0,
        )
        self.assertEqual(cierre.periodo, "Noviembre 2026")
        self.assertAlmostEqual(cierre.total_preventa, 3000000.0)
        self.assertAlmostEqual(cierre.total_bruto, 3000000.0)
        self.assertAlmostEqual(cierre.total_sin_iva, calcular_neto_sin_iva(3000000.0))
        self.assertEqual(len(self.repo.get_cierres_semanales()), 0)
        self.assertAlmostEqual(vm.get_historico_mes(), 0.0)
        meses = vm.get_cierres_mensuales()
        self.assertEqual(len(meses), 1)
        self.assertEqual(meses[0].periodo, "Noviembre 2026")

        # 2. Reordenamiento universal bajo filtro activo (PENDIENTES) persiste en BD
        vm.cambiar_dia("MARTES")
        vm.set_filtro("PENDIENTES")
        filtrados_antes = vm.get_clientes_filtrados()
        self.assertGreaterEqual(len(filtrados_antes), 2)
        c0_id, c1_id = filtrados_antes[0].id, filtrados_antes[1].id
        vm.reordenar_clientes("MARTES", 0, 1)
        vm.cargar_clientes_por_dia("MARTES")
        filtrados_despues = vm.get_clientes_filtrados()
        self.assertEqual(filtrados_despues[0].id, c1_id)
        self.assertEqual(filtrados_despues[1].id, c0_id)

        # 3. Parseo GPS, 2-opt más corto y tramos <= 9 paradas en Google Maps
        self.assertEqual(parse_coords_from_text("https://maps.google.com/?q=-38.8295,-68.1321"), (-38.8295, -68.1321))
        mk = lambda idx, lat, lon: Cliente(
            id=idx, dia_semana="LUNES", codigo_cliente="", nombre_cliente="", nombre_comercio=f"C{idx}",
            ubicacion=f"Calle {idx}", hora_apertura="", hora_cierre="", cuenta_corriente=0, saldo_deudor=0.0,
            estado_visita="PENDIENTE", importe_venta=0.0, sort_position=idx * 100.0, sincronizado=0,
            ultima_modificacion="", latitud=lat, longitud=lon,
        )
        desordenados = [
            mk(1, -38.830, -68.130),
            mk(2, -38.850, -68.150),
            mk(3, -38.832, -68.131),
            mk(4, -38.840, -68.140),
        ]
        ordenados, sin_c, dist_km = optimizar_recorrido_2opt(desordenados)
        self.assertEqual(len(sin_c), 0)
        self.assertEqual([c.id for c in ordenados], [1, 3, 4, 2])
        self.assertGreater(dist_km, 0.0)

        muchos = [mk(i, -38.83 - i * 0.001, -68.13) for i in range(1, 13)]
        tramos = build_google_maps_multi_stop_url(muchos, chunk_size=9)
        self.assertEqual(len(tramos), 2)
        self.assertIn("google.com/maps/dir/", tramos[0][1])

    def test_13_lote_12_pdfs_visita_flexible_y_ganancia_mensual_separada(self):
        # 1. PDF con Total 0,00 SIN palabra ***VISITA*** igual debe detectarse como es_visita=True (NO_COMPRO)
        txt_zero_sin_asteriscos = """PEDIDO Nro: 2601 Fecha: 02/12/26
Codigo de cliente: 55112233
Nombre: DESPENSA EL CRUCE
Comercio: GOMEZ ANA
Direccion: SAN MARTIN 450
Provincia: Neuquen - Centenario
Tipo: C
Total: 0,00"""
        p_zero = parse_pedidos_text(txt_zero_sin_asteriscos)[0]
        self.assertTrue(p_zero["es_visita"])
        self.assertEqual(p_zero["modalidad_sugerida"], "NO_COMPRO")
        self.assertAlmostEqual(p_zero["total_pedido"], 0.0)

        # 2. Lote de 12 PDFs variados (Tipo A, Tipo C, Tipo R, visitas $0 y fuera de ruta)
        vm = PreventaViewModel(self.repo)
        vm.cambiar_dia("MIERCOLES")
        items_12 = []
        for idx in range(1, 13):
            es_v = (idx % 4 == 0)  # 3 visitas, 9 ventas
            tipo_mod = "CUENTA_CORRIENTE" if (idx % 3 == 0 and not es_v) else "CONTADO"
            items_12.append({
                "seleccionado": True,
                "nombre_comercio": f"Comercio Lote {idx}",
                "nombre_cliente": f"Titular {idx}",
                "codigo_cliente": f"8800{idx:02d}",
                "direccion": f"Calle {idx}00",
                "direccion_completa": f"Calle {idx}00, Centenario, Neuquen",
                "importe_total": 0.0 if es_v else float(idx * 10000),
                "modalidad_pago": "NO_COMPRO" if es_v else tipo_mod,
                "numero_pedido": f"77{idx:02d}",
                "es_visita": es_v,
                "motivo_visita": "Visita sin pedido",
            })
        res_12 = vm.cargar_lote_pedidos_pdf(items_12, dia_destino="MIERCOLES")
        self.assertEqual(res_12["ventas"], 9)
        self.assertEqual(res_12["visitas"], 3)
        self.assertEqual(res_12["nuevos"], 12)

        # 3. Separación automática Noviembre vs Diciembre en ganancia mensual + cerrar_mes con Facturado Real
        lunes_c = self.repo.get_clientes_por_dia("LUNES")[0]
        martes_c = self.repo.get_clientes_por_dia("MARTES")[0]
        # Noviembre: 2026-11-20 ($1.000.000) y 2026-11-25 ($500.000 preventa, $450.000 real)
        self.repo.registrar_visita_venta(lunes_c.id, 1000000.0, "CONTADO", 0.0, 5.0, fecha_override="2026-11-20")
        self.repo.registrar_visita_venta(martes_c.id, 500000.0, "CONTADO", 0.0, 5.0, fecha_override="2026-11-25")
        self.repo.guardar_facturado_real_dia("2026-11-25", "MARTES", 450000.0)
        # Diciembre: 2026-12-01 ($800.000)
        self.repo.registrar_visita_venta(lunes_c.id, 800000.0, "CONTADO", 0.0, 5.0, fecha_override="2026-12-01")

        mensuales = vm.get_resumen_mensual_por_ganancia()
        por_ym = {m["ym"]: m for m in mensuales}
        self.assertIn("2026-11", por_ym)
        self.assertIn("2026-12", por_ym)
        # Noviembre separado (1.000.000 + 450.000 = 1.450.000) y NO mezclado con Diciembre
        self.assertAlmostEqual(por_ym["2026-11"]["preventa_bruto"], 1500000.0)
        self.assertAlmostEqual(por_ym["2026-11"]["efectivo_bruto"], 1450000.0)
        self.assertAlmostEqual(por_ym["2026-11"]["ganancia_bolsillo"], calcular_ganancia_neta(1450000.0, 5.0))
        # Diciembre suma 800.000 + el lote cargado hoy en MIERCOLES (sin contar noviembre!)
        self.assertLess(por_ym["2026-12"]["efectivo_bruto"], 1500000.0)

        # Verificar que cerrar_mes con ajuste_facturado_real fija total_bruto = real (no suma encima)
        sem_id = self.repo.guardar_cierre_semanal("Semana Test", 2000000.0, 5.0, fecha_override="2026-11-28")
        cierre_nov = vm.cerrar_mes(
            periodo="Noviembre Ajuste Real",
            semana_ids=[sem_id],
            incluir_ruta_actual=False,
            ajuste_facturado_real=1850000.0,
        )
        self.assertAlmostEqual(cierre_nov.total_preventa, 2000000.0)
        self.assertAlmostEqual(cierre_nov.total_bruto, 1850000.0)
        self.assertAlmostEqual(cierre_nov.total_neto, calcular_ganancia_neta(1850000.0, 5.0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
