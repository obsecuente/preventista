from typing import List, Optional
from domain.models import Cliente
from data.database import get_connection
import datetime

class ClientRepository:
    def __init__(self):
        pass

    def _now_str(self) -> str:
        return datetime.datetime.now().isoformat()

    def get_clientes_por_dia(self, dia_semana: str) -> List[Cliente]:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM clientes WHERE dia_semana = ? ORDER BY sort_position ASC",
            (dia_semana,)
        )
        rows = cursor.fetchall()
        conn.close()
        
        return [Cliente(**dict(row)) for row in rows]

    def get_all_clientes(self) -> List[Cliente]:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM clientes ORDER BY sort_position ASC")
        rows = cursor.fetchall()
        conn.close()
        return [Cliente(**dict(row)) for row in rows]

    def obtener_ultimo_sort_position(self, dia_semana: str) -> float:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT MAX(sort_position) FROM clientes WHERE dia_semana = ?",
            (dia_semana,)
        )
        row = cursor.fetchone()
        conn.close()
        
        max_pos = row[0]
        if max_pos is None:
            return 0.0
        return max_pos

    def insertar_cliente(self, cliente: Cliente) -> int:
        conn = get_connection()
        cursor = conn.cursor()
        
        # Si no tiene sort_position, calcular el siguiente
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
                sincronizado, ultima_modificacion
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            cliente.dia_semana, cliente.codigo_cliente, cliente.nombre_cliente,
            cliente.nombre_comercio, cliente.ubicacion, cliente.hora_apertura,
            cliente.hora_cierre, cliente.cuenta_corriente, cliente.saldo_deudor,
            cliente.estado_visita, cliente.importe_venta, cliente.sort_position,
            cliente.sincronizado, cliente.ultima_modificacion
        ))
        
        conn.commit()
        last_id = cursor.lastrowid
        conn.close()
        return last_id

    def reordenar_cliente(self, id_cliente: int, nueva_posicion: float):
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE clientes 
            SET sort_position = ?, sincronizado = 0, ultima_modificacion = ?
            WHERE id = ?
        ''', (nueva_posicion, self._now_str(), id_cliente))
        conn.commit()
        conn.close()

    def actualizar_cliente(self, cliente: Cliente):
        conn = get_connection()
        cursor = conn.cursor()
        cliente.ultima_modificacion = self._now_str()
        cliente.sincronizado = 0
        cursor.execute('''
            UPDATE clientes 
            SET importe_venta = ?, estado_visita = ?, sincronizado = ?, ultima_modificacion = ?
            WHERE id = ?
        ''', (cliente.importe_venta, cliente.estado_visita, cliente.sincronizado, cliente.ultima_modificacion, cliente.id))
        conn.commit()
        conn.close()

    def update_full_cliente(self, cliente: Cliente):
        conn = get_connection()
        cursor = conn.cursor()
        cliente.ultima_modificacion = self._now_str()
        cliente.sincronizado = 0
        cursor.execute('''
            UPDATE clientes 
            SET dia_semana=?, codigo_cliente=?, nombre_cliente=?, nombre_comercio=?,
                ubicacion=?, hora_apertura=?, hora_cierre=?, cuenta_corriente=?,
                saldo_deudor=?, estado_visita=?, importe_venta=?, sort_position=?,
                sincronizado=?, ultima_modificacion=?
            WHERE id=?
        ''', (
            cliente.dia_semana, cliente.codigo_cliente, cliente.nombre_cliente, cliente.nombre_comercio,
            cliente.ubicacion, cliente.hora_apertura, cliente.hora_cierre, cliente.cuenta_corriente,
            cliente.saldo_deudor, cliente.estado_visita, cliente.importe_venta, cliente.sort_position,
            cliente.sincronizado, cliente.ultima_modificacion, cliente.id
        ))
        conn.commit()
        conn.close()

    def get_ventas_historicas_mes(self) -> float:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT SUM(total_bruto) FROM cierres_historicos WHERE tipo='SEMANA'")
        res = cursor.fetchone()[0]
        conn.close()
        return res if res else 0.0

    def cerrar_semana(self, total_bruto: float, total_neto: float):
        conn = get_connection()
        cursor = conn.cursor()
        fecha_str = self._now_str()
        cursor.execute("INSERT INTO cierres_historicos (fecha, tipo, total_bruto, total_neto) VALUES (?, 'SEMANA', ?, ?)", (fecha_str, total_bruto, total_neto))
        
        # Reset all clients for the new week
        cursor.execute("UPDATE clientes SET estado_visita='PENDIENTE', importe_venta=0.0, sincronizado=0, ultima_modificacion=?", (fecha_str,))
        conn.commit()
        conn.close()

    def reiniciar_mes(self):
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM cierres_historicos WHERE tipo='SEMANA'")
        fecha_str = self._now_str()
        cursor.execute("UPDATE clientes SET estado_visita='PENDIENTE', importe_venta=0.0, sincronizado=0, ultima_modificacion=?", (fecha_str,))
        conn.commit()
        conn.close()

    def get_configuracion(self, clave: str, default_value: str = "") -> str:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT valor FROM configuraciones WHERE clave = ?", (clave,))
        res = cursor.fetchone()
        conn.close()
        return res[0] if res else default_value
        
    def set_configuracion(self, clave: str, valor: str):
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO configuraciones (clave, valor) VALUES (?, ?)
            ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor
        ''', (clave, valor))
        conn.commit()
        conn.close()
