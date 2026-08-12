from typing import List, Callable
from domain.models import Cliente
from data.client_repository import ClientRepository

class PreventaViewModel:
    def __init__(self, repository: ClientRepository):
        self.repository = repository
        self.clientes_actuales: List[Cliente] = []
        self._listeners: List[Callable] = []
        from domain.calculations import OBJETIVO_DIARIO
        self.objetivo_diario = OBJETIVO_DIARIO
        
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
        total_neto = calcular_ganancia_neta(total_bruto)
        self.repository.cerrar_semana(total_bruto, total_neto)
        self.clientes_actuales = []
        self.notificar_cambios()
            
    def cargar_clientes_por_dia(self, dia_semana: str):
        """Carga los clientes y notifica a la vista."""
        self.clientes_actuales = self.repository.get_clientes_por_dia(dia_semana)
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
