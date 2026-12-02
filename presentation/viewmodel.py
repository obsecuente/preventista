from typing import List, Callable, Optional
from domain.models import Cliente, ResumenDia, VentaDiaria, MovimientoCC, CierreSemanal, CierreMensual
from domain.calculations import calcular_ganancia_neta
from data.client_repository import ClientRepository
from presentation.helpers import get_dia_hoy


class PreventaViewModel:
    def __init__(self, repository: ClientRepository):
        self.repository = repository
        self.repository.limpiar_fuera_de_ruta_vencidos()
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

        self._pendientes_primero: bool = self.repository.get_configuracion("pendientes_primero", "0") == "1"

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

    @property
    def pendientes_primero(self) -> bool:
        return self._pendientes_primero

    def toggle_pendientes_primero(self):
        self._pendientes_primero = not self._pendientes_primero
        self.repository.set_configuracion("pendientes_primero", "1" if self._pendientes_primero else "0")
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
        if self._pendientes_primero:
            lista = sorted(
                lista,
                key=lambda c: (0 if c.estado_visita == "PENDIENTE" else 1, c.sort_position, c.id or 0),
            )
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

    def resetear_visita(self, cliente_id: int) -> Optional[Cliente]:
        updated = self.repository.resetear_visita_cliente(cliente_id=cliente_id)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return updated

    def reiniciar_dia_actual(self):
        self.repository.reiniciar_dia_ruta(self.dia_actual, porcentaje_comision=self.porcentaje_comision)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()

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

    def buscar_cliente_desde_pdf(self, datos_pdf: dict) -> Optional[Cliente]:
        return self.repository.buscar_cliente_desde_pdf(datos_pdf, dia_preferido=self.dia_actual)

    def buscar_sucursal_padre_desde_pdf(self, datos_pdf: dict) -> Optional[Cliente]:
        return self.repository.buscar_sucursal_padre_desde_pdf(datos_pdf)

    def get_sucursales_grupo(self, cliente_id: int) -> List[Cliente]:
        return self.repository.get_sucursales_grupo(cliente_id)

    def buscar_pedido_duplicado(self, numero_pedido: str) -> Optional[dict]:
        return self.repository.buscar_pedido_duplicado(numero_pedido)

    def guardar_coordenadas_cliente(self, cliente_id: int, latitud: float, longitud: float):
        self.repository.guardar_coordenadas_cliente(cliente_id, latitud, longitud)

    def cargar_pedido_desde_pdf(
        self,
        dia_destino: str,
        nombre_comercio: str,
        nombre_cliente: str,
        codigo_cliente: str,
        direccion: str,
        importe_total: float,
        modalidad_pago: str = "CONTADO",
        monto_entregado: float = 0.0,
        cliente_existente: Optional[Cliente] = None,
        sumar_si_compro: bool = True,
        numero_pedido: str = "",
        es_visita: bool = False,
        motivo_visita: str = "Visita s/compra",
        cuit: str = "",
        telefono: str = "",
        direccion_completa: str = "",
        cliente_padre_id: Optional[int] = None,
        _skip_reload: bool = False,
    ) -> Optional[Cliente]:
        if cliente_existente is not None:
            self.repository.actualizar_metadata_desde_pdf(
                cliente_existente.id,
                codigo=codigo_cliente,
                direccion=direccion,
                direccion_completa=direccion_completa,
                cuit=cuit,
                telefono=telefono,
                cliente_padre_id=cliente_padre_id,
            )
            if es_visita:
                if cliente_existente.dia_semana != dia_destino:
                    updated = self.repository.registrar_no_compra_fuera_de_ruta(
                        cliente_origen_id=cliente_existente.id,
                        dia_destino=dia_destino,
                        motivo=motivo_visita or "Visita s/compra",
                        numero_pedido=numero_pedido,
                    )
                else:
                    updated = self.repository.registrar_no_compra(
                        cliente_id=cliente_existente.id,
                        motivo=motivo_visita or "Visita s/compra",
                        numero_pedido=numero_pedido,
                    )
            elif cliente_existente.dia_semana != dia_destino:
                updated = self.repository.registrar_pedido_fuera_de_ruta(
                    cliente_origen_id=cliente_existente.id,
                    dia_destino=dia_destino,
                    importe_total=importe_total,
                    modalidad_pago=modalidad_pago,
                    monto_entregado=monto_entregado,
                    porcentaje_comision=self.porcentaje_comision,
                    sumar_si_ya_existe=sumar_si_compro,
                    numero_pedido=numero_pedido,
                )
            elif sumar_si_compro and cliente_existente.estado_visita == "COMPRO" and cliente_existente.importe_venta > 0:
                if modalidad_pago == "CUENTA_CORRIENTE":
                    updated = self.repository.sumar_venta_extra(
                        cliente_existente.id, importe_total, True, self.porcentaje_comision, numero_pedido=numero_pedido
                    )
                elif modalidad_pago == "CONTADO":
                    updated = self.repository.sumar_venta_extra(
                        cliente_existente.id, importe_total, False, self.porcentaje_comision, numero_pedido=numero_pedido
                    )
                else:
                    nuevo_tot = round((cliente_existente.importe_venta or 0.0) + importe_total, 2)
                    nuevo_cont = round((cliente_existente.monto_contado_hoy or 0.0) + monto_entregado, 2)
                    updated = self.repository.registrar_visita_venta(
                        cliente_existente.id, nuevo_tot, "PARCIAL", nuevo_cont, self.porcentaje_comision, numero_pedido=numero_pedido
                    )
            else:
                updated = self.repository.registrar_visita_venta(
                    cliente_existente.id, importe_total, modalidad_pago, monto_entregado, self.porcentaje_comision, numero_pedido=numero_pedido
                )
        else:
            nuevo = Cliente(
                id=None,
                dia_semana=dia_destino,
                codigo_cliente=codigo_cliente or "",
                nombre_cliente=nombre_cliente or "",
                nombre_comercio=nombre_comercio,
                ubicacion=direccion_completa or direccion or "",
                hora_apertura="",
                hora_cierre="",
                cuenta_corriente=1 if (not es_visita and modalidad_pago in ("CUENTA_CORRIENTE", "PARCIAL")) else 0,
                saldo_deudor=0.0,
                estado_visita="PENDIENTE",
                importe_venta=0.0,
                sort_position=0.0,
                sincronizado=0,
                ultima_modificacion="",
                telefono=telefono or "",
                cuit=cuit or "",
                cliente_padre_id=cliente_padre_id,
            )
            new_id = self.repository.insertar_cliente(nuevo)
            if es_visita:
                updated = self.repository.registrar_no_compra(
                    new_id, motivo=motivo_visita or "Visita s/compra", numero_pedido=numero_pedido
                )
            else:
                updated = self.repository.registrar_visita_venta(
                    new_id, importe_total, modalidad_pago, monto_entregado, self.porcentaje_comision, numero_pedido=numero_pedido
                )

        if not _skip_reload:
            self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
            self.notificar_cambios()
        return updated

    def cargar_lote_pedidos_pdf(self, items: List[dict], dia_destino: str) -> dict:
        """Carga un lote completo de pedidos PDF refrescando la vista una sola vez al final."""
        stats = {"ventas": 0, "visitas": 0, "nuevos": 0, "fuera_ruta": 0, "sucursales": 0, "total_sumado": 0.0}
        for item in items:
            if not item.get("seleccionado", True):
                continue
            es_visita = bool(item.get("es_visita", False))
            importe = float(item.get("importe_total") or 0.0)
            if not es_visita and importe <= 0:
                continue

            cl_ex = item.get("cliente_existente")
            padre_id = item.get("cliente_padre_id")
            if cl_ex is None:
                stats["nuevos"] += 1
                if padre_id is not None:
                    stats["sucursales"] += 1
            elif cl_ex.dia_semana != dia_destino:
                stats["fuera_ruta"] += 1

            self.cargar_pedido_desde_pdf(
                dia_destino=dia_destino,
                nombre_comercio=item.get("nombre_comercio") or "Sin nombre",
                nombre_cliente=item.get("nombre_cliente") or "",
                codigo_cliente=item.get("codigo_cliente") or "",
                direccion=item.get("direccion") or "",
                importe_total=importe,
                modalidad_pago=item.get("modalidad_pago") or "CONTADO",
                monto_entregado=float(item.get("monto_entregado") or 0.0),
                cliente_existente=cl_ex,
                sumar_si_compro=bool(item.get("sumar_si_compro", True)),
                numero_pedido=item.get("numero_pedido") or "",
                es_visita=es_visita,
                motivo_visita=item.get("motivo_visita") or "Visita s/compra",
                cuit=item.get("cuit") or "",
                telefono=item.get("telefono") or "",
                direccion_completa=item.get("direccion_completa") or "",
                cliente_padre_id=padre_id,
                _skip_reload=True,
            )
            if es_visita:
                stats["visitas"] += 1
            else:
                stats["ventas"] += 1
                stats["total_sumado"] += importe

        stats["total_sumado"] = round(stats["total_sumado"], 2)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return stats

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
        return self.repository.get_resumen_por_dias(limit=limit, porcentaje_comision=self.porcentaje_comision)

    def guardar_facturado_real_dia(self, fecha: str, dia_semana: str = "", facturado_real: Optional[float] = None):
        self.repository.guardar_facturado_real_dia(fecha=fecha, dia_semana=dia_semana, facturado_real=facturado_real)
        self.notificar_cambios()

    def get_resumen_semana_en_curso(self) -> dict:
        return self.repository.get_resumen_semana_en_curso(porcentaje_comision=self.porcentaje_comision)

    def get_detalle_ventas_dia(self, fecha: str, dia_semana: Optional[str] = None) -> List[VentaDiaria]:
        return self.repository.get_detalle_ventas_dia(fecha=fecha, dia_semana=dia_semana)

    def eliminar_venta_diaria(self, venta_id: int):
        self.repository.eliminar_venta_diaria(venta_id)
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()

    def get_cierres_semanales(self) -> List[CierreSemanal]:
        return self.repository.get_cierres_semanales()

    def guardar_cierre_semanal(
        self,
        etiqueta: str,
        total_bruto: float,
        cierre_id: Optional[int] = None,
        fecha_override: Optional[str] = None,
    ) -> int:
        res_id = self.repository.guardar_cierre_semanal(
            etiqueta=etiqueta,
            total_bruto=total_bruto,
            porcentaje_comision=self.porcentaje_comision,
            cierre_id=cierre_id,
            fecha_override=fecha_override,
        )
        self.notificar_cambios()
        return res_id

    def eliminar_cierre_semanal(self, cierre_id: int):
        self.repository.eliminar_cierre_semanal(cierre_id)
        self.notificar_cambios()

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

    def cerrar_mes(
        self,
        periodo: str,
        semana_ids: List[int],
        incluir_ruta_actual: bool = False,
        ajuste_facturado_real: float = 0.0,
    ) -> CierreMensual:
        cierre = self.repository.cerrar_mes(
            periodo=periodo,
            semana_ids=semana_ids,
            incluir_ruta_actual=incluir_ruta_actual,
            porcentaje_comision=self.porcentaje_comision,
            ajuste_facturado_real=ajuste_facturado_real,
        )
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()
        return cierre

    def get_cierres_mensuales(self) -> List[CierreMensual]:
        return self.repository.get_cierres_mensuales()

    def get_resumen_mensual_por_ganancia(self) -> List[dict]:
        return self.repository.get_resumen_mensual_por_ganancia(self.porcentaje_comision)

    def eliminar_cierre_mensual(self, mes_id: int):
        self.repository.eliminar_cierre_mensual(mes_id)
        self.notificar_cambios()

    def reiniciar_mes(self):
        self.repository.reiniciar_mes()
        self.clientes_actuales = self.repository.get_clientes_por_dia(self.dia_actual)
        self.notificar_cambios()

    def reordenar_clientes(self, dia_semana: str, old_index: int, new_index: int):
        if old_index == new_index or not self.clientes_actuales:
            return
        filtrados = list(self.get_clientes_filtrados())
        if not filtrados or old_index < 0 or old_index >= len(filtrados):
            return
        target_idx = max(0, min(int(new_index), len(filtrados) - 1))
        if old_index == target_idx:
            return

        cliente_movido = filtrados.pop(old_index)
        filtrados.insert(target_idx, cliente_movido)

        # Si en TODOS con Pendientes 1ro se cruzó de estado manualmente, respetar el nuevo orden
        if self._pendientes_primero and self.filtro_estado == "TODOS":
            seen_visited = False
            crossed = False
            for item in filtrados:
                if item.estado_visita == "PENDIENTE":
                    if seen_visited:
                        crossed = True
                        break
                else:
                    seen_visited = True
            if crossed:
                self._pendientes_primero = False
                self.repository.set_configuracion("pendientes_primero", "0")

        visibles_ids = {c.id for c in filtrados}
        reemplazo = iter(filtrados)
        nueva_lista: List[Cliente] = []
        for orig in self.clientes_actuales:
            if orig.id in visibles_ids:
                nueva_lista.append(next(reemplazo))
            else:
                nueva_lista.append(orig)
        self.clientes_actuales = nueva_lista

        pares = []
        for idx, c in enumerate(self.clientes_actuales):
            nueva_pos = float((idx + 1) * 100)
            c.sort_position = nueva_pos
            pares.append((nueva_pos, c.id))
        self.repository.reordenar_clientes_lote(pares)
        self.notificar_cambios()

    def eliminar_cliente(self, id_cliente: int, dia_semana: str):
        self.repository.eliminar_cliente(id_cliente)
        self.cargar_clientes_por_dia(dia_semana)
