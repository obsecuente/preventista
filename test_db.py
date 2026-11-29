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
from domain.pdf_parser import parse_pedido_text
from presentation.helpers import format_ars, format_num_input, parse_monto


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
