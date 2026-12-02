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
    telefono: Optional[str] = ""
    notas: Optional[str] = ""
    motivo_no_compra: Optional[str] = ""
    monto_contado_hoy: float = 0.0
    monto_fiado_hoy: float = 0.0
    es_fuera_de_ruta: int = 0
    dia_origen: Optional[str] = ""
    cliente_maestro_id: Optional[int] = None
    cliente_padre_id: Optional[int] = None
    cuit: Optional[str] = ""
    latitud: Optional[float] = None
    longitud: Optional[float] = None
    mapa_url: Optional[str] = ""


@dataclass
class VentaDiaria:
    id: Optional[int]
    fecha: str
    dia_semana: str
    cliente_id: int
    nombre_comercio: str
    nombre_cliente: str
    estado_visita: str
    motivo_no_compra: str
    importe_total: float
    monto_contado: float
    monto_fiado: float
    comision_neta: float
    es_fuera_de_ruta: int
    dia_origen: str
    timestamp: str


@dataclass
class MovimientoCC:
    id: Optional[int]
    cliente_id: int
    nombre_comercio: str
    fecha: str
    tipo: str
    monto: float
    saldo_resultante: float
    nota: str
    timestamp: str


@dataclass
class ResumenDia:
    fecha: str
    dia_semana: str
    total_bruto: float
    total_contado: float
    total_fiado: float
    total_neto: float
    clientes_compraron: int
    clientes_no_compraron: int
    pedidos_fuera_ruta: int
    facturado_real: Optional[float] = None


@dataclass
class CierreSemanal:
    id: Optional[int]
    fecha: str
    etiqueta: str
    total_bruto: float
    total_sin_iva: float
    total_neto: float


@dataclass
class CierreMensual:
    id: Optional[int]
    fecha_cierre: str
    periodo: str
    cantidad_semanas: int
    total_preventa: float
    total_bruto: float
    total_sin_iva: float
    total_neto: float
    detalle: str = ""
