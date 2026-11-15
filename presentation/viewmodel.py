from typing import List, Callable, Optional
from domain.models import Cliente, ResumenDia, VentaDiaria, MovimientoCC
from domain.calculations import calcular_ganancia_neta
from data.client_repository import ClientRepository
from presentation.helpers import get_dia_hoy


class PreventaViewModel:
    def __init__(self, repository: ClientRepository):
        self.repository = repository
        self.dia_actual: str = get_dia_hoy()
        self.clientes_actuales: List[Cliente] = []
        self.filtro_estado: str = "TODOS"
        self.search_query: str = ""
        self._listeners: List[Callable] = []

        obj_str = self.repository.get_configuracion("objetivo_diario", "1800000.0")
        try:
            self._objetivo_diario = float(obj_str)
        except ValueError:
            self._objetivo_diario = 1800000.0

        porc_str = self.repository.get_configuracion("porcentaje_comision", "5.0")
        try:
            self._porcentaje_comision = float(porc_str)
        except ValueError:
            self._porcentaje_comision = 5.0

    def suscribir(self, callback: Callable):
        if callback not in self._listeners:
            self._listeners.append(callback)

    def notificar_cambios(self):
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                pass

    @property
    def objetivo_diario(self) -> float:
        return self._objetivo_diario

    @objetivo_diario.setter
    def objetivo_diario(self, valor: float):
        self._objetivo_diario = float(valor)
        self.repository.set_configuracion("objetivo_diario", str(self._objetivo_diario))
        self.notificar_cambios()

    @property
    def porcentaje_comision(self) -> float:
        return self._porcentaje_comision

    @porcentaje_comision.setter
    def porcentaje_comision(self, valor: float):
        self._porcentaje_comision = float(valor)
        self.repository.set_configuracion("porcentaje_comision", str(self._porcentaje_comision))
        self.notificar_cambios()

    def cambiar_dia(self, dia_semana: str):
        self.dia_actual = dia_semana
        self.cargar_clientes_por_dia(dia_semana)

    def cargar_clientes_por_dia(self, dia_semana: Optional[str] = None):
        target = dia_semana or self.dia_actual
        self.dia_actual = target
        self.clientes_actuales = self.repository.get_clientes_por_dia(target)
        self.notificar_cambios()

    def set_filtro(self, filtro: str):
        self.filtro_estado = filtro
        self.notificar_cambios()

    def set_search_query(self, query: str):
        self.search_query = (query or "").strip()
        self.notificar_cambios()

    def get_clientes_filtrados(self) -> List[Cliente]:
        lista = self.clientes_actuales
        if self.filtro_estado == "PENDIENTES":
            lista = [c for c in lista if c.estado_visita == "PENDIENTE"]
        elif self.filtro_estado == "COMPRARON":
            lista = [c for c in lista if c.estado_visita == "COMPRO"]
        elif self.filtro_estado == "NO_COMPRARON":
            lista = [c for c in lista if c.estado_visita == "NO_COMPRO"]
        elif self.filtro_estado == "DEUDORES":
            lista = [c for c in lista if (c.saldo_deudor or 0.0) > 0]
        elif self.filtro_estado == "FUERA_RUTA":
            lista = [c for c in lista if int(c.es_fuera_de_ruta or 0) == 1]

        q = self.search_query.lower()
        if q:
            lista = [
                c for c in lista
                if q in (c.nombre_comercio or "").lower()
                or q in (c.nombre_cliente or "").lower()
                or q in (c.ubicacion or "").lower()
                or q in (c.codigo_cliente or "").lower()
            ]
        return lista

    def get_clientes_otros_dias(self, dia_actual: str, query: str = "") -> List[Cliente]:
        maestros = self.repository.get_clientes_maestros()
        otros = [c for c in maestros if c.dia_semana != dia_actual]
        q = (query or "").strip().lower()
        if not q:
            return otros
        return [
            c for c in otros
            if q in (c.nombre_comercio or "").lower()
            or q in (c.nombre_cliente or "").lower()
            or q in (c.ubicacion or "").lower()
            or q in (c.codigo_cliente or "").lower()
            or q in (c.dia_semana or "").lower()
        ]

    def registrar_venta(
        self,
        cliente_id: int,
        importe_total: float,
        modalidad_pago: str = "CONTADO",
        monto_entregado: float = 0.0,
    ) -> Optional[Cliente]:
        updated = self.repository.registrar_visita_venta(
            cliente_id=cliente_id,
            importe_total=importe_total,
            modalidad_pago=modalidad_pago,
            monto_entregado=monto_entregado,
            porcentaje_comision=self.porcentaje_comision,
        )
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return updated

    def sumar_extra(
        self,
        cliente_id: int,
        monto_extra: float,
        a_cuenta_corriente: bool = False,
    ) -> Optional[Cliente]:
        updated = self.repository.sumar_venta_extra(
            cliente_id=cliente_id,
            monto_extra=monto_extra,
            a_cuenta_corriente=a_cuenta_corriente,
            porcentaje_comision=self.porcentaje_comision,
        )
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return updated

    def registrar_no_compra(self, cliente_id: int, motivo: str = "Otro") -> Optional[Cliente]:
        updated = self.repository.registrar_no_compra(cliente_id=cliente_id, motivo=motivo)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return updated

    def registrar_pedido_fuera_de_ruta(
        self,
        cliente_origen_id: int,
        dia_destino: str,
        importe_total: float,
        modalidad_pago: str = "CONTADO",
        monto_entregado: float = 0.0,
    ) -> Optional[Cliente]:
        updated = self.repository.registrar_pedido_fuera_de_ruta(
            cliente_origen_id=cliente_origen_id,
            dia_destino=dia_destino,
            importe_total=importe_total,
            modalidad_pago=modalidad_pago,
            monto_entregado=monto_entregado,
            porcentaje_comision=self.porcentaje_comision,
        )
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return updated

    def registrar_cobranza(self, cliente_id: int, monto: float, nota: str = "Cobro en ruta") -> float:
        nuevo_saldo = self.repository.registrar_cobranza(cliente_id, monto, nota)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return nuevo_saldo

    def ajustar_saldo_manual(self, cliente_id: int, nuevo_saldo: float, nota: str = "Ajuste manual") -> float:
        res = self.repository.ajustar_saldo_manual(cliente_id, nuevo_saldo, nota)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return res

    def get_totales_semana_actual(self) -> float:
        todos = self.repository.get_all_clientes()
        return sum(float(c.importe_venta or 0.0) for c in todos if c.estado_visita == "COMPRO")

    def get_historico_mes(self) -> float:
        return self.repository.get_ventas_historicas_mes()

    def get_resumen_por_dias(self, limit: int = 60) -> List[ResumenDia]:
        return self.repository.get_resumen_por_dias(limit=limit)

    def get_detalle_ventas_dia(self, fecha: str, dia_semana: Optional[str] = None) -> List[VentaDiaria]:
        return self.repository.get_detalle_ventas_dia(fecha=fecha, dia_semana=dia_semana)

    def get_clientes_con_deuda(self, incluir_habilitados_sin_deuda: bool = True) -> List[Cliente]:
        return self.repository.get_clientes_con_deuda(incluir_habilitados_sin_deuda=incluir_habilitados_sin_deuda)

    def get_total_deuda_calle(self) -> float:
        return self.repository.get_total_deuda_calle()

    def get_movimientos_cc(self, cliente_id: Optional[int] = None, limit: int = 100) -> List[MovimientoCC]:
        return self.repository.get_movimientos_cc(cliente_id=cliente_id, limit=limit)

    def cerrar_semana(self):
        total_bruto = self.get_totales_semana_actual()
        total_neto = calcular_ganancia_neta(total_bruto, self.porcentaje_comision)
        self.repository.cerrar_semana(total_bruto, total_neto, self.porcentaje_comision)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()

    def reiniciar_mes(self):
        self.repository.reiniciar_mes()
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()

    def reordenar_clientes(self, dia_semana: str, old_index: int, new_index: int):
        if old_index == new_index or not self.clientes_actuales:
            return
        if old_index < 0 or old_index >= len(self.clientes_actuales):
            return
        if new_index < 0 or new_index >= len(self.clientes_actuales):
            return
        cliente_movido = self.clientes_actuales.pop(old_index)
        self.clientes_actuales.insert(new_index, cliente_movido)
        for idx, c in enumerate(self.clientes_actuales):
            nueva_pos = float((idx + 1) * 100)
            c.sort_position = nueva_pos
            self.repository.reordenar_cliente(c.id, nueva_pos)
        self.notificar_cambios()

    def eliminar_cliente(self, id_cliente: int, dia_semana: str):
        self.repository.eliminar_cliente(id_cliente)
        self.cargar_clientes_por_dia(dia_semana)
