# Constantes de objetivos
OBJETIVO_DIARIO = 1800000.0
OBJETIVO_SEMANAL = 6000000.0
OBJETIVO_MENSUAL = 24000000.0

def calcular_neto_sin_iva(importe_venta: float) -> float:
    """Descuenta el IVA del precio final dividiendo por 1.21."""
    if not importe_venta or importe_venta <= 0:
        return 0.0
    return importe_venta / 1.21

def calcular_ganancia_neta(importe_venta: float, porcentaje: float = 5.0) -> float:
    if not importe_venta or importe_venta <= 0:
        return 0.0
    # Dividimos por 1.21 (neto sin IVA) y multiplicamos por el porcentaje (ej: 0.05)
    monto_sin_iva = calcular_neto_sin_iva(importe_venta)
    return monto_sin_iva * (porcentaje / 100.0)

def calcular_progreso_barra(ventas_acumuladas: float, objetivo: float) -> float:
    """
    Retorna un valor entre 0.0 y 1.0 para llenar la interfaz de progreso.
    """
    if objetivo <= 0:
        return 0.0
    progreso = ventas_acumuladas / objetivo
    return min(progreso, 1.0) # Limitar a 1.0 (100%) para evitar errores en la barra

def calcular_efectividad_ruta(compraron: int, total_ruta: int) -> float:
    """Retorna el porcentaje de efectividad de compra sobre el total de la ruta."""
    if total_ruta <= 0 or compraron <= 0:
        return 0.0
    return min((compraron / total_ruta) * 100.0, 100.0)

def calcular_ticket_promedio(ventas_totales: float, compraron: int) -> float:
    """Retorna el ticket promedio por cliente comprador."""
    if compraron <= 0 or ventas_totales <= 0:
        return 0.0
    return ventas_totales / compraron

def calcular_restante_objetivo(ventas_totales: float, objetivo: float) -> float:
    """Retorna cuánto falta vender para alcanzar el objetivo (0 si ya se superó)."""
    if objetivo <= 0:
        return 0.0
    return max(0.0, objetivo - max(0.0, ventas_totales))
