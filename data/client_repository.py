from typing import List, Optional, Tuple
import datetime
import re
from domain.models import Cliente, VentaDiaria, MovimientoCC, ResumenDia, CierreSemanal, CierreMensual
from domain.calculations import calcular_ganancia_neta, calcular_neto_sin_iva
from domain.route_optimizer import parse_coords_from_text
from data.database import get_connection, create_auto_backup, _norm_text


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _es_codigo_espejo(cod_a: str, cod_b: str) -> bool:
    """Detecta códigos espejo de sucursal: ej. 44664338 vs 4338 o 43372871 vs 2871."""
    da, db = _digits_only(cod_a), _digits_only(cod_b)
    if not da or not db or da == db:
        return False
    long_c, short_c = (da, db) if len(da) >= len(db) else (db, da)
    return len(long_c) >= 7 and 3 <= len(short_c) <= 6 and long_c.endswith(short_c)


def _split_sucursal_suffix(name: str) -> Tuple[str, Optional[str]]:
    norm = _norm_text(name or "")
    if not norm:
        return "", None
    m = re.match(r"^(.*?)\s+(?:#|n[°ºo.]?|suc(?:ursal)?\s*)?(\d{1,2})$", norm)
    if m and len(m.group(1).strip()) >= 4:
        return m.group(1).strip(), m.group(2)
    return norm, None


def _son_distinta_sucursal_por_nombre(name_a: str, name_b: str) -> bool:
    base_a, suf_a = _split_sucursal_suffix(name_a)
    base_b, suf_b = _split_sucursal_suffix(name_b)
    if not base_a or not base_b:
        return False
    if suf_a == suf_b:
        return False
    if suf_a is None and suf_b is None:
        return False
    return base_a == base_b or (len(base_a) >= 6 and len(base_b) >= 6 and (base_a in base_b or base_b in base_a))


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
            cliente_padre_id=d.get("cliente_padre_id"),
            cuit=d.get("cuit") or "",
            latitud=float(d["latitud"]) if d.get("latitud") is not None else None,
            longitud=float(d["longitud"]) if d.get("longitud") is not None else None,
            mapa_url=d.get("mapa_url") or "",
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
        if cliente.latitud is None or cliente.longitud is None:
            coords = parse_coords_from_text(cliente.mapa_url or "") or parse_coords_from_text(cliente.ubicacion or "")
            if coords:
                cliente.latitud, cliente.longitud = coords

        cursor.execute('''
            INSERT INTO clientes (
                dia_semana, codigo_cliente, nombre_cliente, nombre_comercio,
                ubicacion, hora_apertura, hora_cierre, cuenta_corriente,
                saldo_deudor, estado_visita, importe_venta, sort_position,
                sincronizado, ultima_modificacion, telefono, notas,
                motivo_no_compra, monto_contado_hoy, monto_fiado_hoy,
                es_fuera_de_ruta, dia_origen, cliente_maestro_id,
                cliente_padre_id, cuit, latitud, longitud, mapa_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            cliente.cliente_padre_id,
            cliente.cuit or "",
            cliente.latitud,
            cliente.longitud,
            cliente.mapa_url or "",
        ))

        conn.commit()
        last_id = cursor.lastrowid
        conn.close()
        self._backup_if_prod()
        return last_id

    def _es_otra_sucursal_de(self, datos_pdf: dict, c: Cliente) -> bool:
        """Evita pisar una sucursal con otra distinta (ej. Junior 44664338 vs Junior 2 4338)."""
        cod_pdf = _digits_only(datos_pdf.get("codigo_cliente") or "")
        cod_c = _digits_only(c.codigo_cliente or "")
        if _es_codigo_espejo(cod_pdf, cod_c):
            return True
        if len(cod_pdf) >= 4 and len(cod_c) >= 4 and cod_pdf != cod_c:
            return True

        cand_com = _norm_text(datos_pdf.get("nombre_comercio") or "")
        cand_raw = _norm_text(datos_pdf.get("nombre_raw") or "")
        for cand in (cand_com, cand_raw):
            if cand and _son_distinta_sucursal_por_nombre(cand, c.nombre_comercio or ""):
                return True
        return False

    def buscar_cliente_desde_pdf(
        self,
        datos_pdf: dict,
        dia_preferido: Optional[str] = None,
    ) -> Optional[Cliente]:
        """Busca un cliente existente por código, nombre de comercio o titular respetando sucursales."""
        maestros = self.get_clientes_maestros()
        if dia_preferido:
            maestros.sort(key=lambda c: 0 if c.dia_semana == dia_preferido else 1)

        codigo_pdf = _digits_only(datos_pdf.get("codigo_cliente") or "") or (datos_pdf.get("codigo_cliente") or "").strip()
        if len(codigo_pdf) >= 4:
            for c in maestros:
                cod_c = _digits_only(c.codigo_cliente or "") or (c.codigo_cliente or "").strip()
                if cod_c == codigo_pdf:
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
            if self._es_otra_sucursal_de(datos_pdf, c):
                continue
            nc = _norm_text(c.nombre_comercio or "")
            nn = _norm_text(c.nombre_cliente or "")
            if nc and nn and nc in candidatos_comercio and nn in candidatos_titular:
                return c

        # 3. Coincidencia exacta de comercio + titular con palabras coincidentes
        for c in maestros:
            if self._es_otra_sucursal_de(datos_pdf, c):
                continue
            nc = _norm_text(c.nombre_comercio or "")
            nn = _norm_text(c.nombre_cliente or "")
            if nc and nc in candidatos_comercio and nn:
                nn_words = [w for w in nn.split() if len(w) >= 3]
                if nn_words and any(all(w in cand for w in nn_words[:2]) for cand in candidatos_titular):
                    return c

        # 4. Coincidencia exacta por comercio o por titular completo (2+ palabras)
        for c in maestros:
            if self._es_otra_sucursal_de(datos_pdf, c):
                continue
            nc = _norm_text(c.nombre_comercio or "")
            if nc and nc in candidatos_comercio:
                return c
        for c in maestros:
            if self._es_otra_sucursal_de(datos_pdf, c):
                continue
            nn = _norm_text(c.nombre_cliente or "")
            if nn and len(nn.split()) >= 2 and nn in candidatos_titular:
                return c

        # 5. Coincidencia parcial segura (contención)
        for c in maestros:
            if self._es_otra_sucursal_de(datos_pdf, c):
                continue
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

    def buscar_sucursal_padre_desde_pdf(self, datos_pdf: dict) -> Optional[Cliente]:
        """Si un PDF corresponde a una sucursal nueva/espejo, retorna el cliente matriz."""
        maestros = self.get_clientes_maestros()
        cod_pdf = _digits_only(datos_pdf.get("codigo_cliente") or "")
        tit_pdf = _norm_text(datos_pdf.get("nombre_cliente") or "")
        com_pdf = _norm_text(datos_pdf.get("nombre_comercio") or "")

        by_id = {c.id: c for c in maestros}

        def _root(cli: Cliente) -> Cliente:
            if cli.cliente_padre_id and cli.cliente_padre_id in by_id:
                return by_id[cli.cliente_padre_id]
            return cli

        # 1. Por código espejo (44664338 vs 4338 o 43372871 vs 2871)
        if len(cod_pdf) >= 3:
            for c in maestros:
                if _es_codigo_espejo(cod_pdf, c.codigo_cliente or ""):
                    return _root(c)

        # 2. Por mismo titular y distinta sucursal/código/dirección
        if tit_pdf and len(tit_pdf.split()) >= 2:
            tit_words = [w for w in tit_pdf.split() if len(w) >= 3]
            for c in maestros:
                nn_c = _norm_text(c.nombre_cliente or "")
                if nn_c and (nn_c == tit_pdf or (len(tit_words) >= 2 and all(w in nn_c for w in tit_words[:2]))):
                    return _root(c)

        # 3. Por nombre base compartido con distinto sufijo (Junior vs Junior 2)
        if com_pdf:
            for c in maestros:
                if _son_distinta_sucursal_por_nombre(com_pdf, c.nombre_comercio or ""):
                    return _root(c)

        return None

    def get_sucursales_grupo(self, cliente_id: int) -> List[Cliente]:
        """Retorna todas las sucursales vinculadas (matriz + espejos) de un mismo dueño."""
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT id, cliente_maestro_id, cliente_padre_id FROM clientes WHERE id = ?", (cliente_id,))
        ref = cursor.fetchone()
        if not ref:
            conn.close()
            return []
        maestro_id = ref["cliente_maestro_id"] or ref["id"]
        if maestro_id != cliente_id:
            cursor.execute("SELECT id, cliente_padre_id FROM clientes WHERE id = ?", (maestro_id,))
            mref = cursor.fetchone()
            root_id = (mref["cliente_padre_id"] or mref["id"]) if mref else maestro_id
        else:
            root_id = ref["cliente_padre_id"] or ref["id"]

        cursor.execute(
            "SELECT * FROM clientes WHERE COALESCE(es_fuera_de_ruta, 0) = 0 AND (id = ? OR cliente_padre_id = ?) ORDER BY id ASC",
            (root_id, root_id),
        )
        rows = cursor.fetchall()
        conn.close()
        return [self._row_to_cliente(r) for r in rows]

    def completar_metadata_si_vacia(self, cliente_id: int, codigo: str = "", ubicacion: str = ""):
        return self.actualizar_metadata_desde_pdf(
            cliente_id=cliente_id,
            codigo=codigo,
            direccion=ubicacion,
        )

    def actualizar_metadata_desde_pdf(
        self,
        cliente_id: int,
        codigo: str = "",
        direccion: str = "",
        direccion_completa: str = "",
        cuit: str = "",
        telefono: str = "",
        cliente_padre_id: Optional[int] = None,
    ):
        """
        Actualiza inteligentemente código real de Sistemas Ceibo, CUIT, dirección completa
        y teléfono desde el PDF sin destruir datos manuales ni coordenadas GPS fijadas.
        """
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT codigo_cliente, ubicacion, cuit, telefono, cliente_padre_id, mapa_url, latitud, longitud FROM clientes WHERE id = ?",
            (cliente_id,),
        )
        row = cursor.fetchone()
        if not row:
            conn.close()
            return

        cur_cod = (row["codigo_cliente"] or "").strip()
        cur_ubi = (row["ubicacion"] or "").strip()
        cur_cuit = (row["cuit"] or "").strip()
        cur_tel = (row["telefono"] or "").strip()
        cur_padre = row["cliente_padre_id"]
        cur_lat = row["latitud"]
        cur_lon = row["longitud"]
        cur_mapa = (row["mapa_url"] or "").strip()

        cod_clean = (codigo or "").strip()
        dir_pref = (direccion_completa or direccion or "").strip()
        cuit_clean = (cuit or "").strip()
        tel_clean = (telefono or "").strip()

        new_cod = cur_cod
        if len(_digits_only(cod_clean)) >= 4 and len(_digits_only(cur_cod)) < 4:
            new_cod = cod_clean
        elif not cur_cod and cod_clean:
            new_cod = cod_clean

        new_ubi = cur_ubi
        new_lat, new_lon = cur_lat, cur_lon
        if dir_pref:
            if not cur_ubi:
                new_ubi = dir_pref
            elif parse_coords_from_text(cur_ubi) is None:
                if _norm_text(cur_ubi) in _norm_text(dir_pref) and len(dir_pref) > len(cur_ubi):
                    new_ubi = dir_pref
                elif _norm_text(direccion or dir_pref) != _norm_text(cur_ubi.split(",")[0]):
                    new_ubi = dir_pref
                    if not cur_mapa:
                        new_lat, new_lon = None, None

        new_cuit = cuit_clean if cuit_clean and not cur_cuit else cur_cuit
        new_tel = tel_clean if tel_clean and not cur_tel else cur_tel
        new_padre = (
            cliente_padre_id
            if (cur_padre is None and cliente_padre_id is not None and cliente_padre_id != cliente_id)
            else cur_padre
        )

        if (
            new_cod != cur_cod
            or new_ubi != cur_ubi
            or new_cuit != cur_cuit
            or new_tel != cur_tel
            or new_padre != cur_padre
            or new_lat != cur_lat
            or new_lon != cur_lon
        ):
            cursor.execute(
                '''
                UPDATE clientes
                SET codigo_cliente = ?, ubicacion = ?, cuit = ?, telefono = ?,
                    cliente_padre_id = ?, latitud = ?, longitud = ?, ultima_modificacion = ?
                WHERE id = ?
                ''',
                (new_cod, new_ubi, new_cuit, new_tel, new_padre, new_lat, new_lon, self._now_str(), cliente_id),
            )
            conn.commit()
        conn.close()

    def guardar_coordenadas_cliente(self, cliente_id: int, latitud: float, longitud: float):
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE clientes SET latitud = ?, longitud = ? WHERE id = ?",
            (float(latitud), float(longitud), cliente_id),
        )
        conn.commit()
        conn.close()

    def reordenar_clientes_lote(self, pares_posicion_id: List[Tuple[float, int]]):
        """Reordena múltiples clientes en una sola transacción SQLite y backup diferido."""
        if not pares_posicion_id:
            return
        now_str = self._now_str()
        conn = self._conn()
        cursor = conn.cursor()
        cursor.executemany(
            "UPDATE clientes SET sort_position = ?, sincronizado = 0, ultima_modificacion = ? WHERE id = ?",
            [(float(pos), now_str, cid) for pos, cid in pares_posicion_id],
        )
        conn.commit()
        conn.close()
        self._backup_if_prod()

    def reordenar_cliente(self, id_cliente: int, nueva_posicion: float):
        self.reordenar_clientes_lote([(nueva_posicion, id_cliente)])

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
        fecha_override: Optional[str] = None,
        numero_pedido: str = "",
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
            now_str=now_str,
            numero_pedido=numero_pedido,
        )

        conn.commit()
        cursor.execute("SELECT * FROM clientes WHERE id = ?", (cliente_id,))
        updated = self._row_to_cliente(cursor.fetchone())
        conn.close()
        self._backup_if_prod()
        return updated

    def registrar_no_compra_fuera_de_ruta(
        self,
        cliente_origen_id: int,
        dia_destino: str,
        motivo: str = "Visita s/compra",
        fecha_override: Optional[str] = None,
        numero_pedido: str = "",
    ) -> Optional[Cliente]:
        """Marca una VISITA sin compra para un cliente de otro día dentro de dia_destino."""
        origen = self.get_cliente_by_id(cliente_origen_id)
        if not origen:
            return None
        if origen.dia_semana == dia_destino:
            return self.registrar_no_compra(origen.id, motivo, fecha_override, numero_pedido=numero_pedido)

        root_id = origen.cliente_maestro_id or origen.id
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM clientes WHERE dia_semana = ? AND (id = ? OR cliente_maestro_id = ?) LIMIT 1",
            (dia_destino, root_id, root_id),
        )
        existing_row = cursor.fetchone()
        conn.close()

        if existing_row:
            return self.registrar_no_compra(existing_row["id"], motivo, fecha_override, numero_pedido=numero_pedido)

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
            cliente_maestro_id=root_id,
            cliente_padre_id=origen.cliente_padre_id,
            cuit=origen.cuit or "",
            latitud=origen.latitud,
            longitud=origen.longitud,
            mapa_url=origen.mapa_url or "",
        )
        new_id = self.insertar_cliente(nuevo)
        return self.registrar_no_compra(new_id, motivo, fecha_override, numero_pedido=numero_pedido)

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
            cliente_maestro_id=root_id,
            cliente_padre_id=origen.cliente_padre_id,
            cuit=origen.cuit or "",
            latitud=origen.latitud,
            longitud=origen.longitud,
            mapa_url=origen.mapa_url or "",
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
        if cliente.latitud is None or cliente.longitud is None:
            coords = parse_coords_from_text(cliente.mapa_url or "") or parse_coords_from_text(cliente.ubicacion or "")
            if coords:
                cliente.latitud, cliente.longitud = coords
        cursor.execute('''
            UPDATE clientes
            SET dia_semana=?, codigo_cliente=?, nombre_cliente=?, nombre_comercio=?,
                ubicacion=?, hora_apertura=?, hora_cierre=?, cuenta_corriente=?,
                saldo_deudor=?, estado_visita=?, importe_venta=?, sort_position=?,
                sincronizado=?, ultima_modificacion=?, telefono=?, notas=?,
                cliente_padre_id=?, cuit=?, latitud=?, longitud=?, mapa_url=?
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
            cliente.cliente_padre_id,
            cliente.cuit or "",
            cliente.latitud,
            cliente.longitud,
            cliente.mapa_url or "",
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

    def cerrar_mes(
        self,
        periodo: str,
        semana_ids: List[int],
        incluir_ruta_actual: bool = False,
        porcentaje_comision: float = 5.0,
        ajuste_facturado_real: float = 0.0,
    ) -> CierreMensual:
        """
        Cierra un ciclo mensual archivando las semanas seleccionadas (de tipo 'SEMANA' a
        'SEMANA_ARCHIVADA') para separar cleanly cada mes (ej. Noviembre vs Diciembre).
        """
        conn = self._conn()
        cursor = conn.cursor()
        now_str = self._now_str()
        today = self._today_str()

        sum_semanas = 0.0
        cant_semanas = 0
        etiquetas_semanas = []

        clean_ids = [int(i) for i in (semana_ids or []) if i is not None]
        if clean_ids:
            placeholders = ", ".join(["?"] * len(clean_ids))
            cursor.execute(
                f"SELECT * FROM cierres_historicos WHERE tipo='SEMANA' AND id IN ({placeholders}) ORDER BY id ASC",
                clean_ids,
            )
            sel_rows = cursor.fetchall()
            for r in sel_rows:
                sum_semanas += float(r["total_bruto"] or 0.0)
                cant_semanas += 1
                raw_f = r["fecha"] or ""
                if " | " in raw_f:
                    etiquetas_semanas.append(raw_f.split(" | ", 1)[1].strip())
                else:
                    etiquetas_semanas.append(raw_f[:10] or f"Semana #{r['id']}")

            cursor.execute(
                f"UPDATE cierres_historicos SET tipo='SEMANA_ARCHIVADA' WHERE tipo='SEMANA' AND id IN ({placeholders})",
                clean_ids,
            )

        sum_ruta = 0.0
        if incluir_ruta_actual:
            cursor.execute("SELECT * FROM clientes WHERE estado_visita = 'COMPRO' AND importe_venta > 0")
            activos = cursor.fetchall()
            for row in activos:
                imp = float(row["importe_venta"] or 0.0)
                sum_ruta += imp
                cursor.execute(
                    "SELECT id FROM ventas_diarias WHERE cliente_id = ? AND dia_semana = ? AND fecha >= date('now', '-7 days')",
                    (row["id"], row["dia_semana"]),
                )
                if not cursor.fetchone():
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
                        now_str=now_str,
                    )
            if sum_ruta > 0:
                cant_semanas += 1
                etiquetas_semanas.append("Semana en curso")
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

        total_preventa = round(sum_semanas + sum_ruta, 2)
        real_clean = round(float(ajuste_facturado_real or 0.0), 2)
        total_bruto_est = real_clean if real_clean > 0 else total_preventa
        total_neto_est = calcular_ganancia_neta(total_bruto_est, porcentaje_comision)
        total_sin_iva = calcular_neto_sin_iva(total_bruto_est)
        periodo_clean = (periodo or "").strip() or f"Mes cerrado {today[:7]}"
        detalle_str = " · ".join(etiquetas_semanas) if etiquetas_semanas else "Cierre mensual"

        cursor.execute('''
            INSERT INTO cierres_historicos (
                fecha, tipo, total_bruto, total_neto, etiqueta, total_preventa, cantidad_semanas, detalle
            ) VALUES (?, 'MES', ?, ?, ?, ?, ?, ?)
        ''', (today, total_bruto_est, total_neto_est, periodo_clean, total_preventa, cant_semanas, detalle_str))
        new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        self._backup_if_prod()

        return CierreMensual(
            id=new_id,
            fecha_cierre=today,
            periodo=periodo_clean,
            cantidad_semanas=cant_semanas,
            total_preventa=total_preventa,
            total_bruto=total_bruto_est,
            total_sin_iva=total_sin_iva,
            total_neto=total_neto_est,
            detalle=detalle_str,
        )

    def get_resumen_mensual_por_ganancia(self, porcentaje_comision: float = 5.0) -> List[dict]:
        """
        Calcula la ganancia estimada y ventas separadas por mes calendario (YYYY-MM),
        evitando que se mezclen las ventas de un mes (ej. Noviembre) con otro (ej. Diciembre).
        """
        meses_es = {
            1: "Enero", 2: "Febrero", 3: "Marzo", 4: "Abril",
            5: "Mayo", 6: "Junio", 7: "Julio", 8: "Agosto",
            9: "Septiembre", 10: "Octubre", 11: "Noviembre", 12: "Diciembre",
        }
        hoy_str = self._today_str()
        hoy_ym = hoy_str[:7]

        resumenes_dia = self.get_resumen_por_dias(limit=400, porcentaje_comision=porcentaje_comision)
        por_mes_fecha: dict = {}
        for r in resumenes_dia:
            f = (r.fecha or "")[:10]
            if len(f) < 7:
                continue
            ym = f[:7]
            d_map = por_mes_fecha.setdefault(ym, {})
            d_rec = d_map.setdefault(
                f,
                {"prev": 0.0, "fact_real": 0.0, "compras": 0, "no_comp": 0},
            )
            d_rec["prev"] += float(r.total_bruto or 0.0)
            d_rec["compras"] += int(r.clientes_compraron or 0)
            d_rec["no_comp"] += int(r.clientes_no_compraron or 0)
            if r.facturado_real is not None and float(r.facturado_real) > 0:
                d_rec["fact_real"] = float(r.facturado_real)

        conn = self._conn()
        cursor = conn.cursor()

        # Incluir cualquier facturacion_diaria sin fila en ventas_diarias
        cursor.execute("SELECT fecha, facturado_real FROM facturacion_diaria WHERE COALESCE(facturado_real, 0) > 0")
        for r in cursor.fetchall():
            f = (r["fecha"] or "")[:10]
            if len(f) < 7:
                continue
            ym = f[:7]
            d_map = por_mes_fecha.setdefault(ym, {})
            d_rec = d_map.setdefault(f, {"prev": 0.0, "fact_real": 0.0, "compras": 0, "no_comp": 0})
            if d_rec["fact_real"] <= 0:
                d_rec["fact_real"] = float(r["facturado_real"] or 0.0)

        # Incluir ventas en tarjetas activas de hoy solo si aún no figuran en ventas_diarias
        cursor.execute("SELECT id, dia_semana, importe_venta FROM clientes WHERE estado_visita = 'COMPRO' AND importe_venta > 0")
        for row in cursor.fetchall():
            cursor.execute(
                "SELECT id FROM ventas_diarias WHERE cliente_id = ? AND dia_semana = ? AND fecha >= date('now', '-7 days')",
                (row["id"], row["dia_semana"]),
            )
            if not cursor.fetchone():
                d_map = por_mes_fecha.setdefault(hoy_ym, {})
                d_rec = d_map.setdefault(hoy_str, {"prev": 0.0, "fact_real": 0.0, "compras": 0, "no_comp": 0})
                d_rec["prev"] += float(row["importe_venta"] or 0.0)
                d_rec["compras"] += 1

        # Incluir semanas cargadas manualmente ("YYYY-MM-DD | Semana X") en meses sin registros diarios
        cursor.execute(
            "SELECT fecha, total_bruto FROM cierres_historicos WHERE tipo IN ('SEMANA', 'SEMANA_ARCHIVADA') AND fecha LIKE '% | %'"
        )
        manual_por_ym: dict = {}
        for r in cursor.fetchall():
            f_str = (r["fecha"] or "").strip()
            if len(f_str) >= 7 and f_str[4] == "-":
                ym = f_str[:7]
                manual_por_ym[ym] = manual_por_ym.get(ym, 0.0) + float(r["total_bruto"] or 0.0)

        conn.close()

        yms = sorted(set(por_mes_fecha.keys()) | set(manual_por_ym.keys()) | {hoy_ym}, reverse=True)
        resultado: List[dict] = []
        for ym in yms:
            d_map = por_mes_fecha.get(ym, {})
            prev_mes = 0.0
            efec_mes = 0.0
            dias_trab = 0
            dias_real = 0
            compras_mes = 0
            for d_rec in d_map.values():
                p_dia = d_rec["prev"]
                fr_dia = d_rec["fact_real"]
                ef_dia = fr_dia if fr_dia > 0 else p_dia
                prev_mes += p_dia
                efec_mes += ef_dia
                compras_mes += d_rec["compras"]
                if fr_dia > 0:
                    dias_real += 1
                if p_dia > 0 or fr_dia > 0 or d_rec["no_comp"] > 0:
                    dias_trab += 1

            manual_extra = manual_por_ym.get(ym, 0.0)
            if prev_mes <= 0 and efec_mes <= 0 and manual_extra > 0:
                prev_mes = manual_extra
                efec_mes = manual_extra

            prev_mes = round(prev_mes, 2)
            efec_mes = round(efec_mes, 2)
            sin_iva = calcular_neto_sin_iva(efec_mes)
            ganancia = calcular_ganancia_neta(efec_mes, porcentaje_comision)

            try:
                yr_s, mo_s = ym.split("-")
                periodo_lbl = f"{meses_es.get(int(mo_s), mo_s)} {yr_s}"
            except Exception:
                periodo_lbl = ym

            resultado.append({
                "ym": ym,
                "periodo": periodo_lbl,
                "preventa_bruto": prev_mes,
                "efectivo_bruto": efec_mes,
                "sin_iva": sin_iva,
                "ganancia_bolsillo": ganancia,
                "dias_trabajados": dias_trab,
                "dias_con_fact_real": dias_real,
                "clientes_compraron": compras_mes,
            })

        return resultado

    def get_cierres_mensuales(self) -> List[CierreMensual]:
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM cierres_historicos WHERE tipo='MES' ORDER BY id DESC")
        rows = cursor.fetchall()
        conn.close()
        resultado: List[CierreMensual] = []
        for r in rows:
            bruto = float(r["total_bruto"] or 0.0)
            prev = float(r["total_preventa"] or bruto)
            resultado.append(
                CierreMensual(
                    id=r["id"],
                    fecha_cierre=(r["fecha"] or "")[:10],
                    periodo=(r["etiqueta"] or "").strip() or f"Mes {(r['fecha'] or '')[:7]}",
                    cantidad_semanas=int(r["cantidad_semanas"] or 0),
                    total_preventa=prev,
                    total_bruto=bruto,
                    total_sin_iva=calcular_neto_sin_iva(bruto),
                    total_neto=float(r["total_neto"] or 0.0),
                    detalle=r["detalle"] or "",
                )
            )
        return resultado

    def eliminar_cierre_mensual(self, mes_id: int):
        conn = self._conn()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM cierres_historicos WHERE id = ? AND tipo='MES'", (mes_id,))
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
