import sqlite3
import os
import datetime
import shutil
import json
from typing import Dict, Any

def get_db_path():
    """
    Determina la ruta permanente e indestructible de la base de datos.
    En Android, FLET_APP_STORAGE_DATA apunta a <app_support>/data, una carpeta
    protegida que el sistema operativo y Flutter NUNCA borran al actualizar la app.
    """
    flet_storage = os.environ.get("FLET_APP_STORAGE_DATA")
    if flet_storage:
        try:
            os.makedirs(flet_storage, exist_ok=True)
            target = os.path.join(flet_storage, "preventa.db")
            if not os.path.exists(target):
                backup_candidate = target + ".backup"
                if os.path.exists(backup_candidate):
                    try:
                        shutil.copy2(backup_candidate, target)
                    except Exception:
                        pass
                else:
                    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    old_candidate = os.path.join(base_dir, "preventa.db")
                    if os.path.exists(old_candidate) and os.path.abspath(old_candidate) != os.path.abspath(target):
                        try:
                            shutil.copy2(old_candidate, target)
                        except Exception:
                            pass
            return target
        except Exception:
            pass

    # Segunda alternativa en Android: si cwd apunta al directorio data de serious_python
    try:
        cwd = os.getcwd()
        if "data" in cwd.lower() and "serious_python" in cwd.lower():
            return os.path.join(cwd, "preventa.db")
    except Exception:
        pass

    # Modo desarrollo en PC
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, "preventa.db")


def create_auto_backup():
    """Crea una copia de respaldo automática en el almacenamiento permanente."""
    try:
        db_path = get_db_path()
        if os.path.exists(db_path):
            backup_path = db_path + ".backup"
            shutil.copy2(db_path, backup_path)
    except Exception:
        pass


DB_NAME = get_db_path()


CLIENTES_INICIALES = [
    # Lunes (21)
    ("LUNES", "Escuela 229 turno mañana", ""),
    ("LUNES", "Escuela 277", ""),
    ("LUNES", "Mercado 4 esquinas", "Marin Ancavil Gladys Marisol"),
    ("LUNES", "Mercado El Aldo", "Billiet Oscar Ariel Fernando"),
    ("LUNES", "Mercado El Rincon del Gato", "Gonzalez Encina Yanina Paola"),
    ("LUNES", "El bodegon de Leticia", "Avila Rosa Elizabeth"),
    ("LUNES", "Mercado Mia", "Perez Romina"),
    ("LUNES", "Verduleria Manantial", "Molina David"),
    ("LUNES", "Verduleria del Alto", "Rodriguez Gilda Emilce"),
    ("LUNES", "Mercado La Reina", "Castillo Leonor"),
    ("LUNES", "Kiosco Lola", "Flores Cintia Valeria"),
    ("LUNES", "Mercado Aron", "Aspiazu Paola Ernestina"),
    ("LUNES", "Mercado El 11", "Gil Magda Noemí"),
    ("LUNES", "Mercado Los Changos", "Suarez Antonio Javier"),
    ("LUNES", "Mercado JAL", "Rebolledo Jonathan"),
    ("LUNES", "Mercado MK", "Mesa Franco Simon"),
    ("LUNES", "Market Pallares", "Cruz Cayo Rolando"),
    ("LUNES", "Mercado IMA", "Soto Micaela"),
    ("LUNES", "Multiventas lili", "Rivas Alicia Vanina Liseth"),
    ("LUNES", "Mercado Emmanuel", "Cayo Cayo Wilma"),
    ("LUNES", "Mercado La bostera", "Ortega Alicia"),

    # Martes (28)
    ("MARTES", "Estacion de servicio Puma", ""),
    ("MARTES", "Kiosco Laberinto", "Velazquez Debora Esther"),
    ("MARTES", "Kiosco Patagonia", "Arias Antonio Alberto"),
    ("MARTES", "Supermercado Feva", "Maria Elena Varela"),
    ("MARTES", "Mercado P y G", "Nuñez Pablo David"),
    ("MARTES", "Escuela 229", ""),
    ("MARTES", "Kiosco Laberinto", "Velazquez Marcos"),
    ("MARTES", "Mercado Forever", "Nancy Pineda"),
    ("MARTES", "Pollería Los Nenes", "Bosoms Claudia"),
    ("MARTES", "Mini Mercado Goat", "Bunajul Emiliano Miguel"),
    ("MARTES", "Kiosco Sarmiento", "Rioseco Claudia Liliana"),
    ("MARTES", "Panadería Carlitos", "Sepulveda Carlos"),
    ("MARTES", "Fiambrería Lucy", "Gimeno Marcela"),
    ("MARTES", "Verdulería Juan Carlos", "Cinco Sunagua Juan Carlos"),
    ("MARTES", "Fiambrería Lucy", "Oviedo Camila"),
    ("MARTES", "Escuela N°13", ""),
    ("MARTES", "Verdulería Clara", "Mendoza Oropeza Augusto"),
    ("MARTES", "La casa del copetín", "Herrera Carlos"),
    ("MARTES", "Panadería La Americana", "Sanchez Damelio María Monica"),
    ("MARTES", "Kiosco Luna Morena", "Farias Mara Natalia"),
    ("MARTES", "Pallares Noé", ""),
    ("MARTES", "Verdulería Centenario", "Sandoval Dora"),
    ("MARTES", "Verdulería Otoñel", "Porcel Alejandra"),
    ("MARTES", "Verdulería Avenida", "Yalusque Mendoza Wilson"),
    ("MARTES", "Mercado Daniel", ""),
    ("MARTES", "Mercado La familia", "Lagunas Edgardo Francisco"),
    ("MARTES", "Mercado Juanita", "Fernandez Gustavo Ariel"),
    ("MARTES", "Kiosco RPM", "Salgado Paola Andrea"),

    # Miercoles (5)
    ("MIERCOLES", "Kiosco Benja", "Parada Karina Lorena"),
    ("MIERCOLES", "Fiambrería Cuba", "Medele Malvina Yanet"),
    ("MIERCOLES", "Supermercado Kin", "Xie Liqin"),
    ("MIERCOLES", "Mercado Martín", "Zapata Gonzales José Eliaser"),
    ("MIERCOLES", "Panadería Nuevo Milenio", "Castiglia German")
]


def seed_clientes(cursor):
    now_str = datetime.datetime.now().isoformat()
    pos_map = {"LUNES": 100.0, "MARTES": 100.0, "MIERCOLES": 100.0}
    for idx, (dia, comercio, nombre) in enumerate(CLIENTES_INICIALES, start=1):
        pos = pos_map.get(dia, 100.0)
        pos_map[dia] = pos + 100.0
        cursor.execute('''
            INSERT INTO clientes (
                dia_semana, codigo_cliente, nombre_cliente, nombre_comercio,
                ubicacion, hora_apertura, hora_cierre, cuenta_corriente,
                saldo_deudor, estado_visita, importe_venta, sort_position,
                sincronizado, ultima_modificacion, telefono, notas,
                motivo_no_compra, monto_contado_hoy, monto_fiado_hoy,
                es_fuera_de_ruta, dia_origen, cliente_maestro_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            dia, str(idx), nombre, comercio,
            "", "", "", 0,
            0.0, "PENDIENTE", 0.0, pos,
            0, now_str, "", "",
            "", 0.0, 0.0,
            0, "", None
        ))


def get_connection(db_path: str = None):
    """Retorna una conexión a SQLite utilizando la ruta permanente."""
    path = db_path or get_db_path()
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_columns(cursor, table_name: str, columns_def: Dict[str, str]):
    cursor.execute(f"PRAGMA table_info({table_name})")
    existing = {row[1] for row in cursor.fetchall()}
    for col_name, col_sql in columns_def.items():
        if col_name not in existing:
            cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_sql}")


def _run_migrations(cursor):
    _ensure_columns(cursor, "clientes", {
        "telefono": "TEXT DEFAULT ''",
        "notas": "TEXT DEFAULT ''",
        "motivo_no_compra": "TEXT DEFAULT ''",
        "monto_contado_hoy": "REAL DEFAULT 0.0",
        "monto_fiado_hoy": "REAL DEFAULT 0.0",
        "es_fuera_de_ruta": "INTEGER DEFAULT 0",
        "dia_origen": "TEXT DEFAULT ''",
        "cliente_maestro_id": "INTEGER DEFAULT NULL",
    })


def init_db(db_path: str = None):
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS clientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dia_semana TEXT NOT NULL,
            codigo_cliente TEXT NOT NULL,
            nombre_cliente TEXT NOT NULL,
            nombre_comercio TEXT NOT NULL,
            ubicacion TEXT NOT NULL,
            hora_apertura TEXT,
            hora_cierre TEXT,
            cuenta_corriente INTEGER DEFAULT 0,
            saldo_deudor REAL DEFAULT 0.0,
            estado_visita TEXT DEFAULT 'PENDIENTE',
            importe_venta REAL DEFAULT 0.0,
            sort_position REAL NOT NULL,
            sincronizado INTEGER DEFAULT 0,
            ultima_modificacion TEXT,
            telefono TEXT DEFAULT '',
            notas TEXT DEFAULT '',
            motivo_no_compra TEXT DEFAULT '',
            monto_contado_hoy REAL DEFAULT 0.0,
            monto_fiado_hoy REAL DEFAULT 0.0,
            es_fuera_de_ruta INTEGER DEFAULT 0,
            dia_origen TEXT DEFAULT '',
            cliente_maestro_id INTEGER DEFAULT NULL
        )
    ''')

    _run_migrations(cursor)

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS ventas_diarias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT NOT NULL,
            dia_semana TEXT NOT NULL,
            cliente_id INTEGER NOT NULL,
            nombre_comercio TEXT,
            nombre_cliente TEXT,
            estado_visita TEXT,
            motivo_no_compra TEXT DEFAULT '',
            importe_total REAL DEFAULT 0.0,
            monto_contado REAL DEFAULT 0.0,
            monto_fiado REAL DEFAULT 0.0,
            comision_neta REAL DEFAULT 0.0,
            es_fuera_de_ruta INTEGER DEFAULT 0,
            dia_origen TEXT DEFAULT '',
            timestamp TEXT
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS movimientos_cc (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cliente_id INTEGER NOT NULL,
            nombre_comercio TEXT,
            fecha TEXT NOT NULL,
            tipo TEXT NOT NULL,
            monto REAL NOT NULL,
            saldo_resultante REAL NOT NULL,
            nota TEXT DEFAULT '',
            timestamp TEXT
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cierres_historicos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT,
            tipo TEXT,
            total_bruto REAL,
            total_neto REAL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS configuraciones (
            clave TEXT PRIMARY KEY,
            valor TEXT
        )
    ''')

    # Insertar valores por defecto si no existen
    cursor.execute("INSERT OR IGNORE INTO configuraciones (clave, valor) VALUES ('porcentaje_comision', '5.0')")
    cursor.execute("INSERT OR IGNORE INTO configuraciones (clave, valor) VALUES ('objetivo_diario', '1800000.0')")
    cursor.execute("INSERT OR IGNORE INTO configuraciones (clave, valor) VALUES ('schema_version', '2')")
    cursor.execute("INSERT OR REPLACE INTO configuraciones (clave, valor) VALUES ('schema_version', '2')")

    # Solo cargar clientes si la base de datos está totalmente vacía (NUNCA borrar datos existentes)
    cursor.execute("SELECT count(*) FROM clientes")
    count = cursor.fetchone()[0]
    if count == 0:
        seed_clientes(cursor)

    conn.commit()
    conn.close()


def export_db_to_json(db_path: str = None) -> str:
    """Exporta todas las tablas relevantes a un string JSON portable."""
    conn = get_connection(db_path)
    cursor = conn.cursor()

    def _dump_table(table: str):
        cursor.execute(f"SELECT * FROM {table}")
        return [dict(row) for row in cursor.fetchall()]

    payload = {
        "app": "preventista",
        "schema_version": 2,
        "exported_at": datetime.datetime.now().isoformat(),
        "clientes": _dump_table("clientes"),
        "ventas_diarias": _dump_table("ventas_diarias"),
        "movimientos_cc": _dump_table("movimientos_cc"),
        "cierres_historicos": _dump_table("cierres_historicos"),
        "configuraciones": _dump_table("configuraciones"),
    }
    conn.close()
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def import_db_from_json(raw_json: str, db_path: str = None) -> Dict[str, Any]:
    """Restaura de forma transaccional un respaldo JSON completo."""
    data = json.loads(raw_json)
    if not isinstance(data, dict) or "clientes" not in data or not isinstance(data["clientes"], list):
        raise ValueError("El formato del respaldo no es válido (falta la lista de clientes).")

    init_db(db_path)
    conn = get_connection(db_path)
    cursor = conn.cursor()

    counts = {
        "clientes": 0,
        "ventas_diarias": 0,
        "movimientos_cc": 0,
        "cierres_historicos": 0,
    }

    try:
        cursor.execute("BEGIN")
        for table in ["clientes", "ventas_diarias", "movimientos_cc", "cierres_historicos", "configuraciones"]:
            rows = data.get(table, [])
            if table == "configuraciones" and not rows:
                continue
            cursor.execute(f"DELETE FROM {table}")
            if not rows:
                continue
            cursor.execute(f"PRAGMA table_info({table})")
            valid_cols = [r[1] for r in cursor.fetchall()]
            for item in rows:
                cols = [c for c in valid_cols if c in item]
                if not cols:
                    continue
                placeholders = ", ".join(["?"] * len(cols))
                col_list = ", ".join(cols)
                values = [item[c] for c in cols]
                cursor.execute(
                    f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})",
                    values
                )
                if table in counts:
                    counts[table] += 1

        cursor.execute("INSERT OR IGNORE INTO configuraciones (clave, valor) VALUES ('porcentaje_comision', '5.0')")
        cursor.execute("INSERT OR IGNORE INTO configuraciones (clave, valor) VALUES ('objetivo_diario', '1800000.0')")
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        raise

    conn.close()
    create_auto_backup()
    return counts
