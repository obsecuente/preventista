from data.database import init_db
from data.client_repository import ClientRepository
from domain.models import Cliente

print("Inicializando DB...")
init_db()

repo = ClientRepository()
print("Insertando cliente de prueba...")
cliente = Cliente(
    id=None,
    dia_semana="LUNES",
    codigo_cliente="C001",
    nombre_cliente="Juan Perez",
    nombre_comercio="Kiosco Juan",
    ubicacion="Calle 123",
    hora_apertura=None,
    hora_cierre=None,
    cuenta_corriente=0,
    saldo_deudor=0.0,
    estado_visita="PENDIENTE",
    importe_venta=0.0,
    sort_position=0.0, # se debería recalcular a 100.0
    sincronizado=0,
    ultima_modificacion=None
)
repo.insertar_cliente(cliente)

clientes = repo.get_clientes_por_dia("LUNES")
print(f"Clientes en Lunes: {len(clientes)}")
for c in clientes:
    print(f"- {c.nombre_comercio} (Pos: {c.sort_position}, Sync: {c.sincronizado}, Mod: {c.ultima_modificacion})")
