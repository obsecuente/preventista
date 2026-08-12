# Constantes de objetivos
OBJETIVO_DIARIO = 1800000.0
OBJETIVO_SEMANAL = 6000000.0
OBJETIVO_MENSUAL = 24000000.0

def calcular_ganancia_neta(importe_venta: float) -> float:
    """Calcula la ganancia del vendedor (5% del monto sin IVA)."""
    if importe_venta <= 0:
        return 0.0
    monto_sin_iva = importe_venta / 1.21
    return monto_sin_iva * 0.05

def calcular_progreso_barra(ventas_acumuladas: float, objetivo: float) -> float:
    """
    Retorna un valor entre 0.0 y 1.0 para llenar la interfaz de progreso.
    """
    if objetivo <= 0:
        return 0.0
    progreso = ventas_acumuladas / objetivo
    return min(progreso, 1.0) # Limitar a 1.0 (100%) para evitar errores en la barra
