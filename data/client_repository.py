from typing import List, Optional
import datetime
from domain.models import Cliente, VentaDiaria, MovimientoCC, ResumenDia, CierreSemanal
from domain.calculations import calcular_ganancia_neta, calcular_neto_sin_iva
from data.database import get_connection, create_auto_backup, _norm_text


class ClientRepository:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path

    def _conn(self):
        return get_connection(self.db_path)

    def _now_str(self) -> str:
        return datetime.datetime.now().isoformat()

    def _today_str(self, fecha_override: Optional[str] = None) -> str:
        return fecha_override or datetime.date.today().isoformat()

    def _backup_if_prod(self):
        if self.db_path is None:
            create_auto_backup()

    def _row_to_cliente(self, row) -> Cliente:
        d = dict(row)
        return Cliente(
            id=d.get("id"),
            dia_semana=d.get("dia_semana") or "LUNES",
            codigo_cliente=d.get("codigo_cliente") or "",
            nombre_cliente=d.get("nombre_cliente") or "",
            nombre_comercio=d.get("nombre_comercio") or "",
            ubicacion=d.get("ubicacion") or "",
            hora_apertura=d.get("hora_apertura") or "",
            hora_cierre=d.get("hora_cierre") or "",
            cuenta_corriente=int(d.get("cuenta_corriente") or 0),
            saldo_deudor=float(d.get("saldo_deudor") or 0.0),
            estado_visita=d.get("estado_visita") or "PENDIENTE",
            importe_venta=float(d.get("importe_venta") or 0.0),
            sort_position=float(d.get("sort_position") or 100.0),
            sincronizado=int(d.get("sincronizado") or 0),
            ultima_modificacion=d.get("ultima_modificacion") or "",
            telefono=d.get("telefono") or "",
            notas=d.get("notas") or "",
            motivo_no_compra=d.get("motivo_no_compra") or "",
            monto_contado_hoy=float(d.get("monto_contado_hoy") or 0.0),
            monto_fiado_hoy=float(d.get("monto_fiado_hoy") or 0.0),
            es_fuera_de_ruta=int(d.get("es_fuera_de_ruta") or 0),
            dia_origen=d.get("dia_origen") or "",
            cliente_maestro_id=d.get("cliente_maestro_id"),
        )

    def get_cliente_by_id(self, cliente_id: int) -> Optional[Cliente]:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        conn.close()
        return self._row_to_cliente(row) if row else None

    def get_clientes_por_dia(self, dia_semana: str) -> List[Cliente]:
        self.limpiar_fuera_de_ruta_vencidos()
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM clientes WHERE dia_semana = ? ORDER BY sort_position ASC, id ASC",
            (dia_semana,)
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._row_to_cliente(row) for row in rows]

    def limpiar_fuera_de_ruta_vencidos(self, fecha_hoy: Optional[str] = None) -> int:
        """
        Elimina automáticamente del día las tarjetas temporales 'Fuera de Ruta'
        cuyo día ya terminó (fecha < hoy), preservando su venta en ventas_diarias
        y su deuda en el cliente maestro.
        """
        today = self._today_str(fecha_hoy)
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM clientes WHERE COALESCE(es_fuera_de_ruta, 0) = 1"
        )
        rows = cursor.fetchall()
        if not rows:
            conn.close()
            return 0

        now_str = self._now_str()
        removed = 0
        for row in rows:
            fecha_mod = (row["ultima_modificacion"] or "")[:10]
            if not fecha_mod or fecha_mod < today:
                if row["estado_visita"] == "COMPRO" and float(row["importe_venta"] or 0.0) > 0:
                    fecha_hist = fecha_mod if len(fecha_mod) == 10 else today
                    cursor.execute(
                        "SELECT id FROM ventas_diarias WHERE cliente_id = ? AND dia_semana = ?",
                        (row["id"], row["dia_semana"])
                    )
                    if not cursor.fetchone():
                        imp = float(row["importe_venta"] or 0.0)
                        cont = float(row["monto_contado_hoy"] or imp)
                        fiad = float(row["monto_fiado_hoy"] or 0.0)
                        self._upsert_venta_diaria(
                            cursor,
                            fecha=fecha_hist,
                            row_cliente=row,
                            estado_visita="COMPRO",
                            motivo_no_compra="",
                            importe_total=imp,
                            monto_contado=cont,
                            monto_fiado=fiad,
                            comision_neta=calcular_ganancia_neta(imp, 5.0),
                            now_str=now_str,
                        )
                cursor.execute("DELETE FROM clientes WHERE id = ?", (row["id"],))
                removed += 1

        if removed > 0:
            conn.commit()
        conn.close()
        if removed > 0:
            self._backup_if_prod()
        return removed

    def get_all_clientes(self) -> List[Cliente]:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes ORDER BY dia_semana ASC, sort_position ASC, id ASC")
        rows = cursor.fetchall()
        conn.close()
        return [self._row_to_cliente(row) for row in rows]

    def get_clientes_maestros(self) -> List[Cliente]:
        """Retorna los clientes fijos (excluyendo copias temporales fuera de ruta)."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM clientes WHERE COALESCE(es_fuera_de_ruta, 0) = 0 ORDER BY dia_semana ASC, sort_position ASC, id ASC"
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._row_to_cliente(row) for row in rows]

    def obtener_ultimo_sort_position(self, dia_semana: str) -> float:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT MAX(sort_position) FROM clientes WHERE dia_semana = ?",
            (dia_semana,)
        )
        row = cursor.fetchone()
        conn.close()
        max_pos = row[0]
        return float(max_pos) if max_pos is not None else 0.0

    def insertar_cliente(self, cliente: Cliente) -> int:
        conn = self._conn()
        cursor = conn.cursor()

        if not cliente.sort_position:
            ultimo_sort = self.obtener_ultimo_sort_position(cliente.dia_semana)
            cliente.sort_position = ultimo_sort + 100.0

        cliente.ultima_modificacion = self._now_str()
        cliente.sincronizado = 0

        cursor.execute('''
            INSERT INTO clientes (
                dia_semana, codigo_cliente, nombre_cliente, nombre_comercio,
                ubicacion, hora_apertura, hora_cierre, cuenta_corriente,
                saldo_deudor, estado_visita, importe_venta, sort_position,
                sincronizado, ultima_modificacion, telefono, notas,
                motivo_no_compra, monto_contado_hoy, monto_fiado_hoy,
                es_fuera_de_ruta, dia_origen, cliente_maestro_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            cliente.dia_semana,
            cliente.codigo_cliente or "",
            cliente.nombre_cliente or "",
            cliente.nombre_comercio or "",
            cliente.ubicacion or "",
            cliente.hora_apertura or "",
            cliente.hora_cierre or "",
            int(cliente.cuenta_corriente or 0),
            float(cliente.saldo_deudor or 0.0),
            cliente.estado_visita or "PENDIENTE",
            float(cliente.importe_venta or 0.0),
            float(cliente.sort_position),
            cliente.sincronizado,
            cliente.ultima_modificacion,
            cliente.telefono or "",
            cliente.notas or "",
            cliente.motivo_no_compra or "",
            float(cliente.monto_contado_hoy or 0.0),
            float(cliente.monto_fiado_hoy or 0.0),
            int(cliente.es_fuera_de_ruta or 0),
            cliente.dia_origen or "",
            cliente.cliente_maestro_id,
        ))

        conn.commit()
        last_id = cursor.lastrowid
        conn.close()
        self._backup_if_prod()
        return last_id

    def buscar_cliente_desde_pdf(
        self,
        datos_pdf: dict,
        dia_preferido: Optional[str] = None,
    ) -> Optional[Cliente]:
        """Busca un cliente existente por código, nombre de comercio o titular leído de un PDF."""
        maestros = self.get_clientes_maestros()
        if dia_preferido:
            maestros.sort(key=lambda c: 0 if c.dia_semana == dia_preferido else 1)

        codigo_pdf = (datos_pdf.get("codigo_cliente") or "").strip()
        if len(codigo_pdf) >= 4:
            for c in maestros:
                if (c.codigo_cliente or "").strip() == codigo_pdf:
                    return c

        candidatos_comercio = {
            _norm_text(datos_pdf.get("nombre_comercio") or ""),
            _norm_text(datos_pdf.get("nombre_raw") or ""),
            _norm_text(datos_pdf.get("comercio_raw") or ""),
        } - {""}
        candidatos_titular = {
            _norm_text(datos_pdf.get("nombre_cliente") or ""),
            _norm_text(datos_pdf.get("comercio_raw") or ""),
            _norm_text(datos_pdf.get("nombre_raw") or ""),
        } - {""}

        # 2. Coincidencia exacta donde AMBOS comercio y titular coinciden (desempata homónimos)
        for c in maestros:
            nc = _norm_text(c.nombre_comercio or "")
            nn = _norm_text(c.nombre_cliente or "")
            if nc and nn and nc in candidatos_comercio and nn in candidatos_titular:
                return c

        # 3. Coincidencia exacta de comercio + titular con palabras coincidentes
        for c in maestros:
            nc = _norm_text(c.nombre_comercio or "")
            nn = _norm_text(c.nombre_cliente or "")
            if nc and nc in candidatos_comercio and nn:
                nn_words = [w for w in nn.split() if len(w) >= 3]
                if nn_words and any(all(w in cand for w in nn_words[:2]) for cand in candidatos_titular):
                    return c

        # 4. Coincidencia exacta por comercio o por titular completo (2+ palabras)
        for c in maestros:
            nc = _norm_text(c.nombre_comercio or "")
            if nc and nc in candidatos_comercio:
                return c
        for c in maestros:
            nn = _norm_text(c.nombre_cliente or "")
            if nn and len(nn.split()) >= 2 and nn in candidatos_titular:
                return c

        # 5. Coincidencia parcial segura (contención)
        for c in maestros:
            nc = _norm_text(c.nombre_comercio or "")
            nn = _norm_text(c.nombre_cliente or "")
            if nc and len(nc) >= 5:
                for cand in candidatos_comercio:
                    if len(cand) >= 5 and (nc in cand or cand in nc):
                        return c
            if nn and len(nn.split()) >= 2:
                for cand in candidatos_titular:
                    cand_words = cand.split()
                    nn_words = nn.split()
                    if len(cand_words) >= 2 and (
                        nn in cand or cand in nn or set(nn_words[:2]).issubset(set(cand_words))
                    ):
                        return c

        return None

    def completar_metadata_si_vacia(self, cliente_id: int, codigo: str = "", ubicacion: str = ""):
        """
        Guarda siempre el código real del PDF (>= 4 caracteres) para garantizar
        coincidencias exactas futuras, y completa la dirección si está vacía.
        """
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT codigo_cliente, ubicacion FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return
        cur_cod = (row["codigo_cliente"] or "").strip()
        cur_ubi = (row["ubicacion"] or "").strip()
        cod_clean = (codigo or "").strip()
        ubi_clean = (ubicacion or "").strip()

        if len(cod_clean) >= 4:
            new_cod = cod_clean
        elif not cur_cod and cod_clean:
            new_cod = cod_clean
        else:
            new_cod = row["codigo_cliente"]

        new_ubi = ubi_clean if not cur_ubi and ubi_clean else row["ubicacion"]
        if new_cod != row["codigo_cliente"] or new_ubi != row["ubicacion"]:
            cursor.execute(
                "UPDATE clientes SET codigo_cliente = ?, ubicacion = ?, ultima_modificacion = ? WHERE id = ?",
                (new_cod, new_ubi, self._now_str(), cliente_id)
            )
            conn.commit()
        conn.close()

    def reordenar_cliente(self, id_cliente: int, nueva_posicion: float):
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE clientes
            SET sort_position = ?, sincronizado = 0, ultima_modificacion = ?
            WHERE id = ?
        ''', (nueva_posicion, self._now_str(), id_cliente))
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def _sync_saldo_cliente(
        self,
        cursor,
        cliente_id: int,
        nuevo_saldo: float,
        cuenta_corriente: int,
        now_str: str
    ) -> int:
        """Sincroniza saldo_deudor y cuenta_corriente en el registro maestro y cualquier copia/fuera de ruta."""
        cursor.execute(
            "SELECT id, cliente_maestro_id, nombre_comercio, nombre_cliente FROM clientes WHERE id = ?",
            (cliente_id,)
        )
        ref = cursor.fetchone()
        if not ref:
            return cliente_id

        root_id = ref["cliente_maestro_id"] or ref["id"]
        comercio = (ref["nombre_comercio"] or "").strip()
        nombre = (ref["nombre_cliente"] or "").strip()

        cursor.execute('''
            UPDATE clientes
            SET saldo_deudor = ?, cuenta_corriente = ?, sincronizado = 0, ultima_modificacion = ?
            WHERE id = ? OR cliente_maestro_id = ?
        ''', (nuevo_saldo, cuenta_corriente, now_str, root_id, root_id))

        if comercio:
            cursor.execute('''
                UPDATE clientes
                SET saldo_deudor = ?, cuenta_corriente = ?, sincronizado = 0, ultima_modificacion = ?
                WHERE LOWER(TRIM(nombre_comercio)) = LOWER(?)
                  AND LOWER(TRIM(COALESCE(nombre_cliente, ''))) = LOWER(?)
            ''', (nuevo_saldo, cuenta_corriente, now_str, comercio, nombre))

        return root_id

    def _upsert_venta_diaria(
        self,
        cursor,
        fecha: str,
        row_cliente,
        estado_visita: str,
        motivo_no_compra: str,
        importe_total: float,
        monto_contado: float,
        monto_fiado: float,
        comision_neta: float,
        now_str: str,
        numero_pedido: str = ""
    ):
        cursor.execute('''
            SELECT id, numero_pedido FROM ventas_diarias
            WHERE fecha = ? AND dia_semana = ? AND cliente_id = ?
        ''', (fecha, row_cliente["dia_semana"], row_cliente["id"]))
        existing = cursor.fetchone()

        if existing:
            prev_num = (existing["numero_pedido"] or "").strip()
            new_num = (numero_pedido or "").strip()
            if new_num and prev_num and new_num not in prev_num.split(","):
                merged_num = f"{prev_num},{new_num}"
            else:
                merged_num = new_num or prev_num
            cursor.execute('''
                UPDATE ventas_diarias
                SET nombre_comercio = ?, nombre_cliente = ?, estado_visita = ?,
                    motivo_no_compra = ?, importe_total = ?, monto_contado = ?,
                    monto_fiado = ?, comision_neta = ?, es_fuera_de_ruta = ?,
                    dia_origen = ?, numero_pedido = ?, timestamp = ?
                WHERE id = ?
            ''', (
                row_cliente["nombre_comercio"],
                row_cliente["nombre_cliente"],
                estado_visita,
                motivo_no_compra,
                importe_total,
                monto_contado,
                monto_fiado,
                comision_neta,
                int(row_cliente["es_fuera_de_ruta"] or 0),
                row_cliente["dia_origen"] or "",
                merged_num,
                now_str,
                existing["id"]
            ))
        else:
            cursor.execute('''
                INSERT INTO ventas_diarias (
                    fecha, dia_semana, cliente_id, nombre_comercio, nombre_cliente,
                    estado_visita, motivo_no_compra, importe_total, monto_contado,
                    monto_fiado, comision_neta, es_fuera_de_ruta, dia_origen,
                    numero_pedido, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                fecha,
                row_cliente["dia_semana"],
                row_cliente["id"],
                row_cliente["nombre_comercio"],
                row_cliente["nombre_cliente"],
                estado_visita,
                motivo_no_compra,
                importe_total,
                monto_contado,
                monto_fiado,
                comision_neta,
                int(row_cliente["es_fuera_de_ruta"] or 0),
                row_cliente["dia_origen"] or "",
                (numero_pedido or "").strip(),
                now_str
            ))

    def buscar_pedido_duplicado(self, numero_pedido: str) -> Optional[dict]:
        num = (numero_pedido or "").strip()
        if not num:
            return None
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT fecha, dia_semana, nombre_comercio, importe_total, numero_pedido
            FROM ventas_diarias
            WHERE COALESCE(numero_pedido, '') != ''
              AND (numero_pedido = ? OR ',' || numero_pedido || ',' LIKE ?)
            ORDER BY id DESC LIMIT 1
        ''', (num, f"%,{num},%"))
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    def registrar_visita_venta(
        self,
        cliente_id: int,
        importe_total: float,
        modalidad_pago: str = "CONTADO",
        monto_entregado: float = 0.0,
        porcentaje_comision: float = 5.0,
        fecha_override: Optional[str] = None,
        numero_pedido: str = ""
    ) -> Optional[Cliente]:
        """
        Registra una venta en el día del cliente, impacta en ventas_diarias y
        actualiza cuenta corriente / movimientos_cc si corresponde.
        """
        if importe_total <= 0:
            raise ValueError("El importe de venta debe ser mayor a 0.")

        modalidad = (modalidad_pago or "CONTADO").upper()
        if modalidad == "CUENTA_CORRIENTE":
            monto_contado = 0.0
            monto_fiado = float(importe_total)
        elif modalidad == "PARCIAL":
            entregado = max(0.0, min(float(monto_entregado or 0.0), float(importe_total)))
            monto_contado = entregado
            monto_fiado = max(0.0, float(importe_total) - entregado)
        else:
            monto_contado = float(importe_total)
            monto_fiado = 0.0

        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return None

        now_str = self._now_str()
        fecha = self._today_str(fecha_override)

        prev_fiado_hoy = float(row["monto_fiado_hoy"] or 0.0)
        delta_fiado = monto_fiado - prev_fiado_hoy
        saldo_actual = float(row["saldo_deudor"] or 0.0)

        if abs(delta_fiado) > 0.001:
            nuevo_saldo = max(0.0, saldo_actual + delta_fiado)
            cc_flag = 1 if (nuevo_saldo > 0 or row["cuenta_corriente"] or monto_fiado > 0) else 0
            root_id = self._sync_saldo_cliente(cursor, cliente_id, nuevo_saldo, cc_flag, now_str)
            tipo_mov = "CARGO_FIADO" if delta_fiado > 0 else "AJUSTE_VENTA"
            nota_mov = (
                f"Venta en ruta ({row['dia_semana']})"
                if delta_fiado > 0
                else f"Ajuste por edición de venta ({row['dia_semana']})"
            )
            cursor.execute('''
                INSERT INTO movimientos_cc (
                    cliente_id, nombre_comercio, fecha, tipo, monto, saldo_resultante, nota, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                root_id,
                row["nombre_comercio"],
                fecha,
                tipo_mov,
                delta_fiado if delta_fiado > 0 else delta_fiado,
                nuevo_saldo,
                nota_mov,
                now_str
            ))
        elif monto_fiado > 0 and not row["cuenta_corriente"]:
            self._sync_saldo_cliente(cursor, cliente_id, saldo_actual, 1, now_str)

        cursor.execute('''
            UPDATE clientes
            SET estado_visita = 'COMPRO',
                importe_venta = ?,
                monto_contado_hoy = ?,
                monto_fiado_hoy = ?,
                motivo_no_compra = '',
                sincronizado = 0,
                ultima_modificacion = ?
            WHERE id = ?
        ''', (float(importe_total), monto_contado, monto_fiado, now_str, cliente_id))

        comision_neta = calcular_ganancia_neta(float(importe_total), porcentaje_comision)
        self._upsert_venta_diaria(
            cursor,
            fecha=fecha,
            row_cliente=row,
            estado_visita="COMPRO",
            motivo_no_compra="",
            importe_total=float(importe_total),
            monto_contado=monto_contado,
            monto_fiado=monto_fiado,
            comision_neta=comision_neta,
            now_str=now_str,
            numero_pedido=numero_pedido
        )

        conn.commit()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        updated = self._row_to_cliente(cursor.fetchone())
        conn.close()
        self._backup_if_prod()
        return updated

    def sumar_venta_extra(
        self,
        cliente_id: int,
        monto_extra: float,
        a_cuenta_corriente: bool = False,
        porcentaje_comision: float = 5.0,
        fecha_override: Optional[str] = None,
        numero_pedido: str = ""
    ) -> Optional[Cliente]:
        """Suma mercadería extra al pedido del día actual."""
        if monto_extra <= 0:
            raise ValueError("El monto extra debe ser mayor a 0.")

        cliente = self.get_cliente_by_id(cliente_id)
        if not cliente:
            return None

        prev_total = float(cliente.importe_venta or 0.0) if cliente.estado_visita == "COMPRO" else 0.0
        prev_contado = float(cliente.monto_contado_hoy or 0.0) if cliente.estado_visita == "COMPRO" else 0.0
        prev_fiado = float(cliente.monto_fiado_hoy or 0.0) if cliente.estado_visita == "COMPRO" else 0.0

        # Si venía de datos heredados antes de la migración
        if prev_total > 0 and prev_contado == 0 and prev_fiado == 0:
            prev_contado = prev_total

        nuevo_total = prev_total + float(monto_extra)
        if a_cuenta_corriente:
            nuevo_contado = prev_contado
            modalidad = "PARCIAL" if nuevo_contado > 0 else "CUENTA_CORRIENTE"
        else:
            nuevo_contado = prev_contado + float(monto_extra)
            modalidad = "PARCIAL" if prev_fiado > 0 else "CONTADO"

        return self.registrar_visita_venta(
            cliente_id=cliente_id,
            importe_total=nuevo_total,
            modalidad_pago=modalidad,
            monto_entregado=nuevo_contado,
            porcentaje_comision=porcentaje_comision,
            fecha_override=fecha_override,
            numero_pedido=numero_pedido
        )

    def registrar_no_compra(
        self,
        cliente_id: int,
        motivo: str = "Otro",
        fecha_override: Optional[str] = None
    ) -> Optional[Cliente]:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return None

        now_str = self._now_str()
        fecha = self._today_str(fecha_override)

        prev_fiado_hoy = float(row["monto_fiado_hoy"] or 0.0)
        if prev_fiado_hoy > 0:
            saldo_actual = float(row["saldo_deudor"] or 0.0)
            nuevo_saldo = max(0.0, saldo_actual - prev_fiado_hoy)
            root_id = self._sync_saldo_cliente(
                cursor, cliente_id, nuevo_saldo, int(row["cuenta_corriente"] or 0), now_str
            )
            cursor.execute('''
                INSERT INTO movimientos_cc (
                    cliente_id, nombre_comercio, fecha, tipo, monto, saldo_resultante, nota, timestamp
                ) VALUES (?, ?, ?, 'AJUSTE_VENTA', ?, ?, ?, ?)
            ''', (
                root_id,
                row["nombre_comercio"],
                fecha,
                -prev_fiado_hoy,
                nuevo_saldo,
                f"Reversión por cambio a No Compró ({row['dia_semana']})",
                now_str
            ))

        cursor.execute('''
            UPDATE clientes
            SET estado_visita = 'NO_COMPRO',
                motivo_no_compra = ?,
                importe_venta = 0.0,
                monto_contado_hoy = 0.0,
                monto_fiado_hoy = 0.0,
                sincronizado = 0,
                ultima_modificacion = ?
            WHERE id = ?
        ''', (motivo or "Otro", now_str, cliente_id))

        self._upsert_venta_diaria(
            cursor,
            fecha=fecha,
            row_cliente=row,
            estado_visita="NO_COMPRO",
            motivo_no_compra=motivo or "Otro",
            importe_total=0.0,
            monto_contado=0.0,
            monto_fiado=0.0,
            comision_neta=0.0,
            now_str=now_str
        )

        conn.commit()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        updated = self._row_to_cliente(cursor.fetchone())
        conn.close()
        self._backup_if_prod()
        return updated

    def registrar_pedido_fuera_de_ruta(
        self,
        cliente_origen_id: int,
        dia_destino: str,
        importe_total: float,
        modalidad_pago: str = "CONTADO",
        monto_entregado: float = 0.0,
        porcentaje_comision: float = 5.0,
        sumar_si_ya_existe: bool = True,
        fecha_override: Optional[str] = None,
        numero_pedido: str = ""
    ) -> Optional[Cliente]:
        """
        Carga un pedido de un cliente cuya ruta habitual es otro día (ej. Jueves)
        directamente dentro del día actual (ej. Martes), sin sacarlo de su día original
        y sincronizando su cuenta corriente e historial diario.
        """
        origen = self.get_cliente_by_id(cliente_origen_id)
        if not origen:
            return None

        root_id = origen.cliente_maestro_id or origen.id

        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT * FROM clientes
            WHERE dia_semana = ?
              AND (id = ? OR cliente_maestro_id = ?
                   OR (TRIM(nombre_comercio) != ''
                       AND LOWER(TRIM(nombre_comercio)) = LOWER(TRIM(?))
                       AND LOWER(TRIM(COALESCE(nombre_cliente, ''))) = LOWER(TRIM(?))))
            LIMIT 1
        ''', (
            dia_destino,
            root_id,
            root_id,
            origen.nombre_comercio or "",
            origen.nombre_cliente or ""
        ))
        existing_row = cursor.fetchone()
        conn.close()

        if existing_row:
            target = self._row_to_cliente(existing_row)
            if sumar_si_ya_existe and target.estado_visita == "COMPRO" and target.importe_venta > 0:
                if modalidad_pago.upper() == "CUENTA_CORRIENTE":
                    return self.sumar_venta_extra(
                        target.id, importe_total, True, porcentaje_comision, fecha_override, numero_pedido
                    )
                elif modalidad_pago.upper() == "CONTADO":
                    return self.sumar_venta_extra(
                        target.id, importe_total, False, porcentaje_comision, fecha_override, numero_pedido
                    )
                else:
                    # Mixto sobre pedido ya existente en el mismo día
                    nuevo_total = target.importe_venta + importe_total
                    nuevo_contado = (target.monto_contado_hoy or 0.0) + max(0.0, min(monto_entregado, importe_total))
                    return self.registrar_visita_venta(
                        target.id, nuevo_total, "PARCIAL", nuevo_contado, porcentaje_comision, fecha_override, numero_pedido
                    )
            return self.registrar_visita_venta(
                target.id, importe_total, modalidad_pago, monto_entregado, porcentaje_comision, fecha_override, numero_pedido
            )

        # Crear tarjeta temporal Fuera de Ruta en dia_destino
        nuevo = Cliente(
            id=None,
            dia_semana=dia_destino,
            codigo_cliente=origen.codigo_cliente,
            nombre_cliente=origen.nombre_cliente,
            nombre_comercio=origen.nombre_comercio,
            ubicacion=origen.ubicacion,
            hora_apertura=origen.hora_apertura,
            hora_cierre=origen.hora_cierre,
            cuenta_corriente=origen.cuenta_corriente,
            saldo_deudor=origen.saldo_deudor,
            estado_visita="PENDIENTE",
            importe_venta=0.0,
            sort_position=0.0,
            sincronizado=0,
            ultima_modificacion="",
            telefono=origen.telefono,
            notas=origen.notas,
            es_fuera_de_ruta=1,
            dia_origen=origen.dia_semana,
            cliente_maestro_id=root_id
        )
        new_id = self.insertar_cliente(nuevo)
        return self.registrar_visita_venta(
            new_id, importe_total, modalidad_pago, monto_entregado, porcentaje_comision, fecha_override, numero_pedido
        )

    def registrar_cobranza(
        self,
        cliente_id: int,
        monto: float,
        nota: str = "Cobro en ruta",
        fecha_override: Optional[str] = None
    ) -> float:
        if monto <= 0:
            raise ValueError("El monto cobrado debe ser mayor a 0.")

        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise ValueError("Cliente no encontrado.")

        now_str = self._now_str()
        fecha = self._today_str(fecha_override)
        saldo_actual = float(row["saldo_deudor"] or 0.0)
        nuevo_saldo = max(0.0, saldo_actual - float(monto))
        cc_flag = 1 if (nuevo_saldo > 0 or row["cuenta_corriente"]) else 0
        root_id = self._sync_saldo_cliente(cursor, cliente_id, nuevo_saldo, cc_flag, now_str)

        cursor.execute('''
            INSERT INTO movimientos_cc (
                cliente_id, nombre_comercio, fecha, tipo, monto, saldo_resultante, nota, timestamp
            ) VALUES (?, ?, ?, 'PAGO_COBRANZA', ?, ?, ?, ?)
        ''', (
            root_id,
            row["nombre_comercio"],
            fecha,
            float(monto),
            nuevo_saldo,
            nota or "Cobro en ruta",
            now_str
        ))

        conn.commit()
        conn.close()
        self._backup_if_prod()
        return nuevo_saldo

    def ajustar_saldo_manual(
        self,
        cliente_id: int,
        nuevo_saldo: float,
        nota: str = "Ajuste manual",
        fecha_override: Optional[str] = None
    ) -> float:
        nuevo_saldo = max(0.0, float(nuevo_saldo))
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise ValueError("Cliente no encontrado.")

        now_str = self._now_str()
        fecha = self._today_str(fecha_override)
        saldo_anterior = float(row["saldo_deudor"] or 0.0)
        delta = nuevo_saldo - saldo_anterior
        root_id = self._sync_saldo_cliente(cursor, cliente_id, nuevo_saldo, 1, now_str)

        cursor.execute('''
            INSERT INTO movimientos_cc (
                cliente_id, nombre_comercio, fecha, tipo, monto, saldo_resultante, nota, timestamp
            ) VALUES (?, ?, ?, 'AJUSTE_MANUAL', ?, ?, ?, ?)
        ''', (
            root_id,
            row["nombre_comercio"],
            fecha,
            delta,
            nuevo_saldo,
            nota or "Ajuste manual",
            now_str
        ))

        conn.commit()
        conn.close()
        self._backup_if_prod()
        return nuevo_saldo

    def get_clientes_con_deuda(self, incluir_habilitados_sin_deuda: bool = True) -> List[Cliente]:
        conn = self._conn()
        cursor = conn.cursor()
        if incluir_habilitados_sin_deuda:
            cursor.execute('''
                SELECT * FROM clientes
                WHERE COALESCE(saldo_deudor, 0) > 0 OR COALESCE(cuenta_corriente, 0) = 1
                ORDER BY COALESCE(es_fuera_de_ruta, 0) ASC, COALESCE(saldo_deudor, 0) DESC, nombre_comercio ASC
            ''')
        else:
            cursor.execute('''
                SELECT * FROM clientes
                WHERE COALESCE(saldo_deudor, 0) > 0
                ORDER BY COALESCE(es_fuera_de_ruta, 0) ASC, COALESCE(saldo_deudor, 0) DESC, nombre_comercio ASC
            ''')
        rows = cursor.fetchall()
        conn.close()

        # Deduplicar por cliente maestro para no mostrar duplicado el mismo deudor
        vistos = set()
        resultado: List[Cliente] = []
        for r in rows:
            c = self._row_to_cliente(r)
            root_key = c.cliente_maestro_id or c.id
            identity_key = (
                root_key,
                (c.nombre_comercio or "").strip().lower(),
                (c.nombre_cliente or "").strip().lower()
            )
            if root_key in vistos or identity_key[1:] in vistos:
                continue
            vistos.add(root_key)
            if identity_key[1]:
                vistos.add(identity_key[1:])
            resultado.append(c)

        resultado.sort(key=lambda x: (-(x.saldo_deudor or 0.0), (x.nombre_comercio or "").lower()))
        return resultado

    def get_total_deuda_calle(self) -> float:
        clientes = self.get_clientes_con_deuda(incluir_habilitados_sin_deuda=False)
        return sum(float(c.saldo_deudor or 0.0) for c in clientes)

    def get_movimientos_cc(self, cliente_id: Optional[int] = None, limit: int = 100) -> List[MovimientoCC]:
        conn = self._conn()
        cursor = conn.cursor()
        if cliente_id is not None:
            cursor.execute("SELECT id, cliente_maestro_id FROM clientes WHERE id = ?", (cliente_id,))
            ref = cursor.fetchone()
            root_id = (ref["cliente_maestro_id"] or ref["id"]) if ref else cliente_id
            cursor.execute('''
                SELECT * FROM movimientos_cc
                WHERE cliente_id = ? OR cliente_id = ?
                ORDER BY id DESC LIMIT ?
            ''', (root_id, cliente_id, limit))
        else:
            cursor.execute('''
                SELECT * FROM movimientos_cc
                ORDER BY id DESC LIMIT ?
            ''', (limit,))
        rows = cursor.fetchall()
        conn.close()
        return [
            MovimientoCC(
                id=r["id"],
                cliente_id=r["cliente_id"],
                nombre_comercio=r["nombre_comercio"] or "",
                fecha=r["fecha"],
                tipo=r["tipo"],
                monto=float(r["monto"] or 0.0),
                saldo_resultante=float(r["saldo_resultante"] or 0.0),
                nota=r["nota"] or "",
                timestamp=r["timestamp"] or ""
            )
            for r in rows
        ]

    def get_resumen_por_dias(self, limit: int = 60, porcentaje_comision: float = 5.0) -> List[ResumenDia]:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT
                fecha,
                dia_semana,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN importe_total ELSE 0 END), 0) AS total_bruto,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN monto_contado ELSE 0 END), 0) AS total_contado,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN monto_fiado ELSE 0 END), 0) AS total_fiado,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN comision_neta ELSE 0 END), 0) AS total_neto,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN 1 ELSE 0 END), 0) AS clientes_compraron,
                COALESCE(SUM(CASE WHEN estado_visita = 'NO_COMPRO' THEN 1 ELSE 0 END), 0) AS clientes_no_compraron,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' AND COALESCE(es_fuera_de_ruta, 0) = 1 THEN 1 ELSE 0 END), 0) AS pedidos_fuera_ruta
            FROM ventas_diarias
            GROUP BY fecha, dia_semana
            ORDER BY fecha DESC, total_bruto DESC, MAX(id) DESC
            LIMIT ?
        ''', (limit,))
        rows = cursor.fetchall()

        cursor.execute("SELECT fecha, facturado_real FROM facturacion_diaria")
        fact_map = {
            r["fecha"]: float(r["facturado_real"])
            for r in cursor.fetchall()
            if r["facturado_real"] is not None and float(r["facturado_real"]) > 0
        }
        conn.close()

        fechas_asignadas = set()
        resultado: List[ResumenDia] = []
        for r in rows:
            fecha_r = r["fecha"]
            total_bruto = float(r["total_bruto"] or 0.0)
            total_neto = float(r["total_neto"] or 0.0)
            fact_real = None
            if fecha_r in fact_map and fecha_r not in fechas_asignadas:
                fact_real = fact_map[fecha_r]
                fechas_asignadas.add(fecha_r)
                total_neto = calcular_ganancia_neta(fact_real, porcentaje_comision)

            resultado.append(
                ResumenDia(
                    fecha=fecha_r,
                    dia_semana=r["dia_semana"],
                    total_bruto=total_bruto,
                    total_contado=float(r["total_contado"] or 0.0),
                    total_fiado=float(r["total_fiado"] or 0.0),
                    total_neto=total_neto,
                    clientes_compraron=int(r["clientes_compraron"] or 0),
                    clientes_no_compraron=int(r["clientes_no_compraron"] or 0),
                    pedidos_fuera_ruta=int(r["pedidos_fuera_ruta"] or 0),
                    facturado_real=fact_real,
                )
            )
        return resultado

    def guardar_facturado_real_dia(
        self,
        fecha: str,
        dia_semana: str = "",
        facturado_real: Optional[float] = None,
    ):
        """Guarda o limpia el monto real facturado (informado en WhatsApp) para comparar vs preventa."""
        conn = self._conn()
        cursor = conn.cursor()
        if facturado_real is None or float(facturado_real) <= 0:
            cursor.execute("DELETE FROM facturacion_diaria WHERE fecha = ?", (fecha,))
        else:
            cursor.execute('''
                INSERT INTO facturacion_diaria (fecha, dia_semana, facturado_real, timestamp)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(fecha) DO UPDATE SET
                    dia_semana = COALESCE(NULLIF(excluded.dia_semana, ''), facturacion_diaria.dia_semana),
                    facturado_real = excluded.facturado_real,
                    timestamp = excluded.timestamp
            ''', (fecha, dia_semana or "", round(float(facturado_real), 2), self._now_str()))
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def get_resumen_semana_en_curso(self, porcentaje_comision: float = 5.0) -> dict:
        """Suma automáticamente las ventas de la semana calendario actual desde el lunes."""
        hoy = datetime.date.today()
        lunes_semana = hoy - datetime.timedelta(days=hoy.weekday())
        domingo_semana = lunes_semana + datetime.timedelta(days=6)
        ini_str = lunes_semana.isoformat()
        fin_str = domingo_semana.isoformat()

        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT
                fecha,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN importe_total ELSE 0 END), 0) AS total_bruto,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN comision_neta ELSE 0 END), 0) AS total_neto,
                COALESCE(SUM(CASE WHEN estado_visita = 'COMPRO' THEN 1 ELSE 0 END), 0) AS cant_compras
            FROM ventas_diarias
            WHERE fecha >= ? AND fecha <= ?
            GROUP BY fecha
        ''', (ini_str, fin_str))
        por_fecha = cursor.fetchall()

        cursor.execute(
            "SELECT fecha, facturado_real FROM facturacion_diaria WHERE fecha >= ? AND fecha <= ?",
            (ini_str, fin_str),
        )
        fact_map = {
            r["fecha"]: float(r["facturado_real"])
            for r in cursor.fetchall()
            if r["facturado_real"] is not None and float(r["facturado_real"]) > 0
        }
        conn.close()

        preventa_bruto = 0.0
        efectivo_bruto = 0.0
        neto_total = 0.0
        dias_con_actividad = 0
        dias_con_fact_real = 0
        total_compras = 0

        fechas_vistas = set()
        for r in por_fecha:
            f = r["fecha"]
            fechas_vistas.add(f)
            br = float(r["total_bruto"] or 0.0)
            cc = int(r["cant_compras"] or 0)
            preventa_bruto += br
            total_compras += cc
            if br > 0:
                dias_con_actividad += 1
            if f in fact_map:
                fr = fact_map[f]
                efectivo_bruto += fr
                neto_total += calcular_ganancia_neta(fr, porcentaje_comision)
                dias_con_fact_real += 1
            else:
                efectivo_bruto += br
                neto_total += float(r["total_neto"] or 0.0)

        for f, fr in fact_map.items():
            if f not in fechas_vistas:
                efectivo_bruto += fr
                neto_total += calcular_ganancia_neta(fr, porcentaje_comision)
                dias_con_fact_real += 1

        return {
            "desde": ini_str,
            "hasta": fin_str,
            "preventa_bruto": round(preventa_bruto, 2),
            "efectivo_bruto": round(efectivo_bruto, 2),
            "sin_iva_efectivo": calcular_neto_sin_iva(efectivo_bruto),
            "bolsillo_efectivo": round(neto_total, 2),
            "dias_con_actividad": dias_con_actividad,
            "dias_con_fact_real": dias_con_fact_real,
            "cant_compras": total_compras,
        }

    def get_detalle_ventas_dia(self, fecha: str, dia_semana: Optional[str] = None) -> List[VentaDiaria]:
        conn = self._conn()
        cursor = conn.cursor()
        if dia_semana:
            cursor.execute('''
                SELECT * FROM ventas_diarias
                WHERE fecha = ? AND dia_semana = ?
                ORDER BY CASE WHEN estado_visita = 'COMPRO' THEN 0 ELSE 1 END, importe_total DESC, id DESC
            ''', (fecha, dia_semana))
        else:
            cursor.execute('''
                SELECT * FROM ventas_diarias
                WHERE fecha = ?
                ORDER BY CASE WHEN estado_visita = 'COMPRO' THEN 0 ELSE 1 END, importe_total DESC, id DESC
            ''', (fecha,))
        rows = cursor.fetchall()
        conn.close()
        return [
            VentaDiaria(
                id=r["id"],
                fecha=r["fecha"],
                dia_semana=r["dia_semana"],
                cliente_id=r["cliente_id"],
                nombre_comercio=r["nombre_comercio"] or "",
                nombre_cliente=r["nombre_cliente"] or "",
                estado_visita=r["estado_visita"] or "COMPRO",
                motivo_no_compra=r["motivo_no_compra"] or "",
                importe_total=float(r["importe_total"] or 0.0),
                monto_contado=float(r["monto_contado"] or 0.0),
                monto_fiado=float(r["monto_fiado"] or 0.0),
                comision_neta=float(r["comision_neta"] or 0.0),
                es_fuera_de_ruta=int(r["es_fuera_de_ruta"] or 0),
                dia_origen=r["dia_origen"] or "",
                timestamp=r["timestamp"] or ""
            )
            for r in rows
        ]

    def actualizar_cliente(self, cliente: Cliente):
        """Compatibilidad: actualiza venta/estado/cuenta corriente básica."""
        conn = self._conn()
        cursor = conn.cursor()
        cliente.ultima_modificacion = self._now_str()
        cliente.sincronizado = 0
        cursor.execute('''
            UPDATE clientes
            SET importe_venta = ?, estado_visita = ?, cuenta_corriente = ?,
                saldo_deudor = ?, sincronizado = ?, ultima_modificacion = ?
            WHERE id = ?
        ''', (
            float(cliente.importe_venta or 0.0),
            cliente.estado_visita,
            int(cliente.cuenta_corriente or 0),
            float(cliente.saldo_deudor or 0.0),
            cliente.sincronizado,
            cliente.ultima_modificacion,
            cliente.id
        ))
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def update_full_cliente(self, cliente: Cliente):
        conn = self._conn()
        cursor = conn.cursor()
        now_str = self._now_str()
        cliente.ultima_modificacion = now_str
        cliente.sincronizado = 0
        cursor.execute('''
            UPDATE clientes
            SET dia_semana=?, codigo_cliente=?, nombre_cliente=?, nombre_comercio=?,
                ubicacion=?, hora_apertura=?, hora_cierre=?, cuenta_corriente=?,
                saldo_deudor=?, estado_visita=?, importe_venta=?, sort_position=?,
                sincronizado=?, ultima_modificacion=?, telefono=?, notas=?
            WHERE id=?
        ''', (
            cliente.dia_semana,
            cliente.codigo_cliente or "",
            cliente.nombre_cliente or "",
            cliente.nombre_comercio or "",
            cliente.ubicacion or "",
            cliente.hora_apertura or "",
            cliente.hora_cierre or "",
            int(cliente.cuenta_corriente or 0),
            float(cliente.saldo_deudor or 0.0),
            cliente.estado_visita or "PENDIENTE",
            float(cliente.importe_venta or 0.0),
            float(cliente.sort_position or 100.0),
            cliente.sincronizado,
            cliente.ultima_modificacion,
            cliente.telefono or "",
            cliente.notas or "",
            cliente.id
        ))
        self._sync_saldo_cliente(
            cursor,
            cliente.id,
            float(cliente.saldo_deudor or 0.0),
            int(cliente.cuenta_corriente or 0),
            now_str
        )
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def eliminar_cliente(self, id_cliente: int):
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM clientes WHERE id = ?", (id_cliente,))
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def get_ventas_historicas_mes(self) -> float:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT SUM(total_bruto) FROM cierres_historicos WHERE tipo='SEMANA'")
        res = cursor.fetchone()[0]
        conn.close()
        return float(res) if res else 0.0

    def get_cierres_semanales(self) -> List[CierreSemanal]:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cierres_historicos WHERE tipo='SEMANA' ORDER BY id DESC")
        rows = cursor.fetchall()
        conn.close()
        resultado: List[CierreSemanal] = []
        for r in rows:
            raw_fecha = r["fecha"] or ""
            if " | " in raw_fecha:
                fecha_part, etiqueta_part = raw_fecha.split(" | ", 1)
                fecha_limpia = fecha_part.strip()[:10]
                etiqueta = etiqueta_part.strip() or f"Semana ({fecha_limpia})"
            else:
                fecha_limpia = raw_fecha[:10] if len(raw_fecha) >= 10 else raw_fecha
                etiqueta = f"Semana del {fecha_limpia}" if fecha_limpia else f"Semana #{r['id']}"
            bruto = float(r["total_bruto"] or 0.0)
            resultado.append(
                CierreSemanal(
                    id=r["id"],
                    fecha=fecha_limpia,
                    etiqueta=etiqueta,
                    total_bruto=bruto,
                    total_sin_iva=calcular_neto_sin_iva(bruto),
                    total_neto=float(r["total_neto"] or 0.0),
                )
            )
        return resultado

    def guardar_cierre_semanal(
        self,
        etiqueta: str,
        total_bruto: float,
        porcentaje_comision: float = 5.0,
        cierre_id: Optional[int] = None,
        fecha_override: Optional[str] = None,
    ) -> int:
        if total_bruto < 0:
            raise ValueError("El monto de la semana no puede ser negativo.")
        conn = self._conn()
        cursor = conn.cursor()
        fecha_base = self._today_str(fecha_override)
        etq = (etiqueta or "").strip() or f"Semana ({fecha_base})"
        fecha_campo = f"{fecha_base} | {etq}"
        total_neto = calcular_ganancia_neta(float(total_bruto), porcentaje_comision)

        if cierre_id is not None:
            cursor.execute(
                "UPDATE cierres_historicos SET fecha = ?, total_bruto = ?, total_neto = ? WHERE id = ?",
                (fecha_campo, float(total_bruto), total_neto, cierre_id)
            )
            saved_id = cierre_id
        else:
            cursor.execute(
                "INSERT INTO cierres_historicos (fecha, tipo, total_bruto, total_neto) VALUES (?, 'SEMANA', ?, ?)",
                (fecha_campo, float(total_bruto), total_neto)
            )
            saved_id = cursor.lastrowid
        conn.commit()
        conn.close()
        self._backup_if_prod()
        return saved_id

    def eliminar_cierre_semanal(self, cierre_id: int):
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM cierres_historicos WHERE id = ?", (cierre_id,))
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def eliminar_venta_diaria(self, venta_id: int):
        """Elimina un registro puntual de ventas_diarias y limpia la tarjeta si corresponde."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM ventas_diarias WHERE id = ?", (venta_id,))
        v = cursor.fetchone()
        if not v:
            conn.close()
            return

        now_str = self._now_str()
        today = self._today_str()
        cliente_id = v["cliente_id"]
        monto_fiado = float(v["monto_fiado"] or 0.0)
        importe_total = float(v["importe_total"] or 0.0)

        cursor.execute("DELETE FROM ventas_diarias WHERE id = ?", (venta_id,))

        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        cl = cursor.fetchone()
        if cl:
            mismo_dia = (v["fecha"] == today)
            mismo_importe = abs(float(cl["importe_venta"] or 0.0) - importe_total) < 0.01
            if mismo_dia or (mismo_importe and cl["estado_visita"] == v["estado_visita"]):
                if monto_fiado > 0 and float(cl["monto_fiado_hoy"] or 0.0) > 0:
                    revertir = min(float(cl["monto_fiado_hoy"] or 0.0), monto_fiado)
                    nuevo_saldo = max(0.0, float(cl["saldo_deudor"] or 0.0) - revertir)
                    root_id = self._sync_saldo_cliente(
                        cursor, cliente_id, nuevo_saldo, int(cl["cuenta_corriente"] or 0), now_str
                    )
                    cursor.execute('''
                        INSERT INTO movimientos_cc (
                            cliente_id, nombre_comercio, fecha, tipo, monto, saldo_resultante, nota, timestamp
                        ) VALUES (?, ?, ?, 'AJUSTE_VENTA', ?, ?, ?, ?)
                    ''', (
                        root_id,
                        cl["nombre_comercio"],
                        today,
                        -revertir,
                        nuevo_saldo,
                        "Anulación de registro de venta",
                        now_str,
                    ))

                if int(cl["es_fuera_de_ruta"] or 0) == 1:
                    cursor.execute("DELETE FROM clientes WHERE id = ?", (cliente_id,))
                else:
                    cursor.execute('''
                        UPDATE clientes
                        SET estado_visita = 'PENDIENTE',
                            importe_venta = 0.0,
                            monto_contado_hoy = 0.0,
                            monto_fiado_hoy = 0.0,
                            motivo_no_compra = '',
                            sincronizado = 0,
                            ultima_modificacion = ?
                        WHERE id = ?
                    ''', (now_str, cliente_id))

        conn.commit()
        conn.close()
        self._backup_if_prod()

    def resetear_visita_cliente(self, cliente_id: int, fecha_override: Optional[str] = None) -> Optional[Cliente]:
        """
        Vuelve una tarjeta a PENDIENTE deshaciendo la visita de hoy (revierte fiado del día
        y elimina el registro diario correspondiente, o borra la tarjeta si era Fuera de Ruta).
        """
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        row = cursor.fetchone()
        if not row:
            conn.close()
            return None

        now_str = self._now_str()
        today = self._today_str(fecha_override)

        prev_fiado_hoy = float(row["monto_fiado_hoy"] or 0.0)
        if prev_fiado_hoy > 0:
            saldo_actual = float(row["saldo_deudor"] or 0.0)
            nuevo_saldo = max(0.0, saldo_actual - prev_fiado_hoy)
            root_id = self._sync_saldo_cliente(
                cursor, cliente_id, nuevo_saldo, int(row["cuenta_corriente"] or 0), now_str
            )
            cursor.execute('''
                INSERT INTO movimientos_cc (
                    cliente_id, nombre_comercio, fecha, tipo, monto, saldo_resultante, nota, timestamp
                ) VALUES (?, ?, ?, 'AJUSTE_VENTA', ?, ?, ?, ?)
            ''', (
                root_id,
                row["nombre_comercio"],
                today,
                -prev_fiado_hoy,
                nuevo_saldo,
                f"Vuelto a Pendiente ({row['dia_semana']})",
                now_str,
            ))

        cursor.execute(
            "DELETE FROM ventas_diarias WHERE fecha = ? AND dia_semana = ? AND cliente_id = ?",
            (today, row["dia_semana"], cliente_id),
        )

        if int(row["es_fuera_de_ruta"] or 0) == 1:
            cursor.execute("DELETE FROM clientes WHERE id = ?", (cliente_id,))
            conn.commit()
            conn.close()
            self._backup_if_prod()
            return None

        cursor.execute('''
            UPDATE clientes
            SET estado_visita = 'PENDIENTE',
                importe_venta = 0.0,
                monto_contado_hoy = 0.0,
                monto_fiado_hoy = 0.0,
                motivo_no_compra = '',
                sincronizado = 0,
                ultima_modificacion = ?
            WHERE id = ?
        ''', (now_str, cliente_id))

        conn.commit()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        updated = self._row_to_cliente(cursor.fetchone())
        conn.close()
        self._backup_if_prod()
        return updated

    def reiniciar_dia_ruta(self, dia_semana: str, porcentaje_comision: float = 5.0):
        """
        Reinicia las tarjetas del día indicado a PENDIENTE para comenzar una nueva semana,
        eliminando los Fuera de Ruta temporales de ese día pero conservando intactos
        el historial (ventas_diarias) y las cuentas corrientes (saldo_deudor).
        """
        conn = self._conn()
        cursor = conn.cursor()
        now_str = self._now_str()
        today = self._today_str()

        cursor.execute(
            "SELECT * FROM clientes WHERE dia_semana = ? AND estado_visita = 'COMPRO' AND importe_venta > 0",
            (dia_semana,),
        )
        for row in cursor.fetchall():
            fecha_mod = (row["ultima_modificacion"] or "")[:10]
            fecha_hist = fecha_mod if len(fecha_mod) == 10 else today
            cursor.execute(
                "SELECT id FROM ventas_diarias WHERE cliente_id = ? AND dia_semana = ? AND fecha = ?",
                (row["id"], row["dia_semana"], fecha_hist),
            )
            if not cursor.fetchone():
                imp = float(row["importe_venta"] or 0.0)
                cont = float(row["monto_contado_hoy"] or imp)
                fiad = float(row["monto_fiado_hoy"] or 0.0)
                self._upsert_venta_diaria(
                    cursor,
                    fecha=fecha_hist,
                    row_cliente=row,
                    estado_visita="COMPRO",
                    motivo_no_compra="",
                    importe_total=imp,
                    monto_contado=cont,
                    monto_fiado=fiad,
                    comision_neta=calcular_ganancia_neta(imp, porcentaje_comision),
                    now_str=now_str,
                )

        cursor.execute(
            "DELETE FROM clientes WHERE dia_semana = ? AND COALESCE(es_fuera_de_ruta, 0) = 1",
            (dia_semana,),
        )
        cursor.execute('''
            UPDATE clientes
            SET estado_visita = 'PENDIENTE',
                importe_venta = 0.0,
                monto_contado_hoy = 0.0,
                monto_fiado_hoy = 0.0,
                motivo_no_compra = '',
                sincronizado = 0,
                ultima_modificacion = ?
            WHERE dia_semana = ?
        ''', (now_str, dia_semana))

        conn.commit()
        conn.close()
        self._backup_if_prod()

    def cerrar_semana(self, total_bruto: float, total_neto: float, porcentaje_comision: float = 5.0):
        conn = self._conn()
        cursor = conn.cursor()
        now_str = self._now_str()
        today = self._today_str()

        # Respaldar en ventas_diarias cualquier venta de la semana aún no registrada allí
        cursor.execute("SELECT * FROM clientes WHERE estado_visita = 'COMPRO' AND importe_venta > 0")
        activos = cursor.fetchall()
        for row in activos:
            cursor.execute(
                "SELECT id FROM ventas_diarias WHERE cliente_id = ? AND dia_semana = ? AND fecha >= date('now', '-7 days')",
                (row["id"], row["dia_semana"])
            )
            if not cursor.fetchone():
                imp = float(row["importe_venta"] or 0.0)
                cont = float(row["monto_contado_hoy"] or imp)
                fiad = float(row["monto_fiado_hoy"] or 0.0)
                self._upsert_venta_diaria(
                    cursor,
                    fecha=today,
                    row_cliente=row,
                    estado_visita="COMPRO",
                    motivo_no_compra="",
                    importe_total=imp,
                    monto_contado=cont,
                    monto_fiado=fiad,
                    comision_neta=calcular_ganancia_neta(imp, porcentaje_comision),
                    now_str=now_str
                )

        cursor.execute(
            "INSERT INTO cierres_historicos (fecha, tipo, total_bruto, total_neto) VALUES (?, 'SEMANA', ?, ?)",
            (now_str, total_bruto, total_neto)
        )

        # Limpiar tarjetas temporales de pedidos fuera de ruta sin afectar el padrón fijo
        cursor.execute("DELETE FROM clientes WHERE COALESCE(es_fuera_de_ruta, 0) = 1")

        # Reiniciar estados de ruta fija para la nueva semana (conservando saldo_deudor y cuenta_corriente)
        cursor.execute('''
            UPDATE clientes
            SET estado_visita = 'PENDIENTE',
                importe_venta = 0.0,
                monto_contado_hoy = 0.0,
                monto_fiado_hoy = 0.0,
                motivo_no_compra = '',
                sincronizado = 0,
                ultima_modificacion = ?
        ''', (now_str,))

        conn.commit()
        conn.close()
        self._backup_if_prod()

    def reiniciar_mes(self):
        conn = self._conn()
        cursor = conn.cursor()
        now_str = self._now_str()
        cursor.execute("DELETE FROM cierres_historicos WHERE tipo='SEMANA'")
        cursor.execute("DELETE FROM clientes WHERE COALESCE(es_fuera_de_ruta, 0) = 1")
        cursor.execute('''
            UPDATE clientes
            SET estado_visita = 'PENDIENTE',
                importe_venta = 0.0,
                monto_contado_hoy = 0.0,
                monto_fiado_hoy = 0.0,
                motivo_no_compra = '',
                sincronizado = 0,
                ultima_modificacion = ?
        ''', (now_str,))
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def get_configuracion(self, clave: str, default_value: str = "") -> str:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT valor FROM configuraciones WHERE clave = ?", (clave,))
        res = cursor.fetchone()
        conn.close()
        return res[0] if res else default_value

    def set_configuracion(self, clave: str, valor: str):
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO configuraciones (clave, valor) VALUES (?, ?)
            ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor
        ''', (clave, valor))
        conn.commit()
        conn.close()
        self._backup_if_prod()
