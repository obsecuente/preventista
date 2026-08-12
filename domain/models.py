from dataclasses import dataclass
from typing import Optional

@dataclass
class Cliente:
    id: Optional[int]
    dia_semana: str
    codigo_cliente: str
    nombre_cliente: str
    nombre_comercio: str
    ubicacion: str
    hora_apertura: Optional[str]
    hora_cierre: Optional[str]
    cuenta_corriente: int
    saldo_deudor: Optional[float]
    estado_visita: str
    importe_venta: float
    sort_position: float
    sincronizado: int
    ultima_modificacion: Optional[str]
