from typing import List, Callable
from domain.models import Cliente
from data.client_repository import ClientRepository

class PreventaViewModel:
    def __init__(self, repository: ClientRepository):
        self.repository = repository
        self.clientes_actuales: List[Cliente] = []
        self._listeners: List[Callable] = []
        
        # Cargar objetivo diario
        obj_str = self.repository.get_configuracion('objetivo_diario', '1800000.0')
        try:
            self._objetivo_diario = float(obj_str)
        except ValueError:
            self._objetivo_diario = 1800000.0

        # Cargar porcentaje de comisión
        porc_str = self.repository.get_configuracion('porcentaje_comision', '5.0')
        try:
            self._porcentaje_comision = float(porc_str)
        except ValueError:
            self._porcentaje_comision = 5.0
        
    def suscribir(self, callback: Callable):
        """Añade un listener que será notificado de los cambios en el estado."""
        self._listeners.append(callback)
        
    def notificar_cambios(self):
        """Llama a todos los listeners para que la UI se actualice."""
        for listener in self._listeners:
            listener()

    def get_totales_semana_actual(self):
        todos = self.repository.get_all_clientes()
        return sum(c.importe_venta for c in todos if c.estado_visita == "COMPRO")

    def get_historico_mes(self):
        return self.repository.get_ventas_historicas_mes()

    def cerrar_semana(self):
        total_bruto = self.get_totales_semana_actual()
        from domain.calculations import calcular_ganancia_neta
        total_neto = calcular_ganancia_neta(total_bruto, self.porcentaje_comision)
        self.repository.cerrar_semana(total_bruto, total_neto)
        self.clientes_actuales = []
        self.notificar_cambios()

    def reiniciar_mes(self):
        self.repository.reiniciar_mes()
        self.clientes_actuales = []
        self.notificar_cambios()
            
    def cargar_clientes_por_dia(self, dia_semana: str):
        """Carga los clientes y notifica a la vista."""
        self.clientes_actuales = self.repository.get_clientes_por_dia(dia_semana)
        self.notificar_cambios()

    @property
    def objetivo_diario(self) -> float:
        return self._objetivo_diario

    @objetivo_diario.setter
    def objetivo_diario(self, valor: float):
        self._objetivo_diario = valor
        self.repository.set_configuracion('objetivo_diario', str(valor))
        self.notificar_cambios()

    @property
    def porcentaje_comision(self) -> float:
        return self._porcentaje_comision

    @porcentaje_comision.setter
    def porcentaje_comision(self, valor: float):
        self._porcentaje_comision = valor
        self.repository.set_configuracion('porcentaje_comision', str(valor))
        self.notificar_cambios()

    def mover_cliente(self, id_cliente_movido: int, pos_anterior: float, pos_siguiente: float, dia_semana: str):
        """
        Calcula la nueva posición matemática y actualiza la BD.
        Luego recarga la lista del día.
        """
        # Calcular el punto medio (Drag and drop)
        nueva_posicion = (pos_anterior + pos_siguiente) / 2.0
        
        self.repository.reordenar_cliente(id_cliente_movido, nueva_posicion)
        
        # Recargar para refrescar la UI
        self.cargar_clientes_por_dia(dia_semana)
