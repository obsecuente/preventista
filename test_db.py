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
    calcular_ganancia_neta,
    calcular_efectividad_ruta,
    calcular_ticket_promedio,
    calcular_restante_objetivo,
)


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

        self.assertEqual(count_before, count_after)
        self.assertGreaterEqual(count_after, 54)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
