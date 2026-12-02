import sqlite3
import os
import datetime
import shutil
import json
import threading
import unicodedata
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


_backup_lock = threading.Lock()
_backup_timer: threading.Timer = None


def _do_sqlite_backup():
    """Ejecuta respaldo atómico compatible con WAL usando sqlite3.backup en hilo secundario."""
    with _backup_lock:
        try:
            db_path = get_db_path()
            if not os.path.exists(db_path):
                return
            backup_path = db_path + ".backup"
            tmp_path = backup_path + ".tmp"
            src = sqlite3.connect(db_path, timeout=15.0)
            dst = sqlite3.connect(tmp_path, timeout=15.0)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            os.replace(tmp_path, backup_path)
        except Exception:
            pass


def create_auto_backup():
    """Programa una copia de respaldo automática en segundo plano sin trabar la UI."""
    global _backup_timer
    with _backup_lock:
        try:
            if _backup_timer is not None:
                _backup_timer.cancel()
            t = threading.Timer(1.5, _do_sqlite_backup)
            t.daemon = True
            _backup_timer = t
            t.start()
        except Exception:
            pass


def flush_auto_backup():
    """Cancela el timer pendiente y ejecuta el respaldo inmediatamente (ej. antes de exportar)."""
    global _backup_timer
    with _backup_lock:
        if _backup_timer is not None:
            try:
                _backup_timer.cancel()
            except Exception:
                pass
            _backup_timer = None
    _do_sqlite_backup()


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

    # Martes (30)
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
    ("MARTES", "Kiosco JD", "Quintero Marcelo Damian"),
    ("MARTES", "Escuela 239 T.T", "griselda"),
    ("MARTES", "Kiosco RPM", "Salgado Paola Andrea"),

    # Miercoles (27)
    ("MIERCOLES", "Mercado Luchito", "Reyes Alejandra"),
    ("MIERCOLES", "Kiosco Benja", "Parada Karina Lorena"),
    ("MIERCOLES", "Fiambrería Cuba", "Medele Malvina Yanet"),
    ("MIERCOLES", "Supermercado Kin", "Xie Liqin"),
    ("MIERCOLES", "Mercado Martín", "Zapata Gonzales José Eliaser"),
    ("MIERCOLES", "Panadería Nuevo Milenio", "Castiglia German"),
    ("MIERCOLES", "Autoservicio Gabriel", "Cinco Oylo Elsa Maria"),
    ("MIERCOLES", "Autoservicio Los Increibles", "Alder Astrid Paola"),
    ("MIERCOLES", "Kiosco Gaby", "Olea Cristina"),
    ("MIERCOLES", "Mercado Timon y Pumba", "Derbel Nadia"),
    ("MIERCOLES", "Panadería mi sueño", "Rodriguez Roque Mario"),
    ("MIERCOLES", "Fucha Rayen Margarita", ""),
    ("MIERCOLES", "Verdulería Pallares", "Cinco Oilo Hilda"),
    ("MIERCOLES", "Kiosco Las Flores", "Acuña Azucena Carmen"),
    ("MIERCOLES", "VerduleriaQ Genial", "Alvarez Luis"),
    ("MIERCOLES", "Kiosco Drugstore Vista242", "Calderón Arias Inés"),
    ("MIERCOLES", "Mercado NEME", "San Martín Ana Beatriz"),
    ("MIERCOLES", "Kiosco Todito", "Mendez Nestor Fabian"),
    ("MIERCOLES", "La despensita", "Barrera Sebastian Antonio"),
    ("MIERCOLES", "Mercado Candia", "Candia Rivera Roberto Milquiades"),
    ("MIERCOLES", "Verdulería Ismael 1", "Aquino Colque Carlos"),
    ("MIERCOLES", "Mercado Emanuel", "Alberto Quispe Javier"),
    ("MIERCOLES", "Mercadito Belén", "Acchura Carlos"),
    ("MIERCOLES", "Mercado NZ", "Zurita Cardozo Norma"),
    ("MIERCOLES", "Mercado Emy", "Acchura Cristina Ailén"),
    ("MIERCOLES", "Mercado Sofía", "Acchura Mallon María Isabel"),
    ("MIERCOLES", "Mercado Luz", "Socompi Gustavo Alberto"),

    # Jueves (21)
    ("JUEVES", "Mercado Carlitos", "Sifuentes Carlos"),
    ("JUEVES", "Mercado Mar Azul", "Godoy Viviana"),
    ("JUEVES", "Mercadito Baltazar", "Baltazar Caseres Daniel"),
    ("JUEVES", "Minisuper Guala", "Ormeño Santiago Pablo"),
    ("JUEVES", "Kiosco El Conejo", "Conejero Antonio David"),
    ("JUEVES", "Mercado Lulú", "Jofre Soto Leslie"),
    ("JUEVES", "Mercado Los Hermanos", "Alvarez Nancy Beatriz"),
    ("JUEVES", "Mercadito Luna", "Mendoza Cahuacira Vicenta"),
    ("JUEVES", "Mercado MG", "Haal Roberto Juan Manuel"),
    ("JUEVES", "Mercado La Nona", "Gelvez Esteban Ivan"),
    ("JUEVES", "Mini Mercado Condori 2", "Jancko Condori Laureano"),
    ("JUEVES", "Mercado Ismael 2", "Aquino Colque Carlos"),
    ("JUEVES", "Supermercado Jazmin", "Guan Lingling"),
    ("JUEVES", "Cotillon Acuarela", "Ferreyra Antonella Yanette"),
    ("JUEVES", "Verdulería Las Tres Princesas", "Telao Sandra"),
    ("JUEVES", "Fiambrería Saha", "Oviedo Camila Alejandra"),
    ("JUEVES", "Verdulería Las Mellis", "Flores Franco Sebastián"),
    ("JUEVES", "Carnicería El Santiagueño", "Michia Ciro"),
    ("JUEVES", "Pollería Sol y Cande", "Sambueza Italo Leonardo"),
    ("JUEVES", "Kiosco Flash", "Urra Graciela del Carmen"),
    ("JUEVES", "Los Gemelos", "Telau Eliseo"),

    # Viernes (3)
    ("VIERNES", "Kiosco Amazonas", "Inostroza Grecia"),
    ("VIERNES", "Polleria Cirito", "Vidal Nelson Fernando"),
    ("VIERNES", "Forrajería Centenario", "Cendra Stella Maris"),
]


def _norm_text(s: str) -> str:
    txt = unicodedata.normalize("NFD", (s or "").strip().lower())
    txt = "".join(ch for ch in txt if unicodedata.category(ch) != "Mn")
    return " ".join(txt.split())


def _unpack_initial_item(item, default_idx: int):
    if len(item) >= 5:
        dia, comercio, nombre, codigo, ubicacion = item[:5]
    else:
        dia, comercio, nombre = item[:3]
        codigo = str(default_idx)
        ubicacion = ""
    return dia, comercio, nombre, codigo, ubicacion


def _insert_initial_row(cursor, dia: str, codigo: str, nombre: str, comercio: str, ubicacion: str, pos: float, now_str: str):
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
        dia, codigo, nombre, comercio,
        ubicacion, "", "", 0,
        0.0, "PENDIENTE", 0.0, pos,
        0, now_str, "", "",
        "", 0.0, 0.0,
        0, "", None
    ))


def seed_clientes(cursor):
    now_str = datetime.datetime.now().isoformat()
    pos_map: Dict[str, float] = {}
    for idx, item in enumerate(CLIENTES_INICIALES, start=1):
        dia, comercio, nombre, codigo, ubicacion = _unpack_initial_item(item, idx)
        pos = pos_map.get(dia, 100.0)
        pos_map[dia] = pos + 100.0
        _insert_initial_row(cursor, dia, codigo, nombre, comercio, ubicacion, pos, now_str)


def _sync_missing_initial_clients(cursor):
    """
    Agrega únicamente clientes nuevos del padrón sin modificar ni borrar
    ningún cliente existente (preserva ventas, orden, notas y cuentas corrientes).
    """
    now_str = datetime.datetime.now().isoformat()
    cursor.execute("SELECT dia_semana, nombre_comercio, nombre_cliente, codigo_cliente, sort_position FROM clientes")
    existing_rows = cursor.fetchall()

    by_day: Dict[str, list] = {}
    max_pos_by_day: Dict[str, float] = {}
    existing_codes = set()
    for r in existing_rows:
        d = r["dia_semana"] or "LUNES"
        nc = _norm_text(r["nombre_comercio"])
        nn = _norm_text(r["nombre_cliente"])
        by_day.setdefault(d, []).append((nc, nn))
        pos = float(r["sort_position"] or 0.0)
        if pos > max_pos_by_day.get(d, 0.0):
            max_pos_by_day[d] = pos
        cod = (r["codigo_cliente"] or "").strip()
        if len(cod) >= 4:
            existing_codes.add(cod)

    for idx, item in enumerate(CLIENTES_INICIALES, start=1):
        dia, comercio, nombre, codigo, ubicacion = _unpack_initial_item(item, idx)
        nc = _norm_text(comercio)
        nn = _norm_text(nombre)

        if len(codigo) >= 4 and codigo in existing_codes:
            continue

        day_list = by_day.get(dia, [])
        ya_existe = False
        for ex_c, ex_n in day_list:
            if ex_c == nc and ex_n == nn:
                ya_existe = True
                break
            if ex_c == nn and ex_n == nc and nn != "":
                ya_existe = True
                break
            if not nn and ex_c == nc:
                ya_existe = True
                break
            if nn and ex_n == nn and (ex_c in nc or nc in ex_c):
                ya_existe = True
                break

        if ya_existe:
            continue

        new_pos = max_pos_by_day.get(dia, 0.0) + 100.0
        max_pos_by_day[dia] = new_pos
        by_day.setdefault(dia, []).append((nc, nn))
        _insert_initial_row(cursor, dia, codigo, nombre, comercio, ubicacion, new_pos, now_str)


def get_connection(db_path: str = None):
    """Retorna una conexión a SQLite utilizando WAL y la ruta permanente."""
    path = db_path or get_db_path()
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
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
        "cliente_padre_id": "INTEGER DEFAULT NULL",
        "cuit": "TEXT DEFAULT ''",
        "latitud": "REAL DEFAULT NULL",
        "longitud": "REAL DEFAULT NULL",
        "mapa_url": "TEXT DEFAULT ''",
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
            numero_pedido TEXT DEFAULT '',
            timestamp TEXT
        )
    ''')
    _ensure_columns(cursor, "ventas_diarias", {
        "numero_pedido": "TEXT DEFAULT ''",
    })
    cursor.execute(
        "UPDATE ventas_diarias SET numero_pedido = '' WHERE LOWER(TRIM(COALESCE(numero_pedido, ''))) = 'ci'"
    )

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS facturacion_diaria (
            fecha TEXT PRIMARY KEY,
            dia_semana TEXT,
            facturado_real REAL NOT NULL,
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
            total_neto REAL,
            etiqueta TEXT DEFAULT '',
            total_preventa REAL DEFAULT 0.0,
            cantidad_semanas INTEGER DEFAULT 0,
            detalle TEXT DEFAULT ''
        )
    ''')
    _ensure_columns(cursor, "cierres_historicos", {
        "etiqueta": "TEXT DEFAULT ''",
        "total_preventa": "REAL DEFAULT 0.0",
        "cantidad_semanas": "INTEGER DEFAULT 0",
        "detalle": "TEXT DEFAULT ''",
    })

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

    # Cargar clientes si está vacía, o agregar únicamente los faltantes sin tocar los existentes
    cursor.execute("SELECT count(*) FROM clientes")
    count = cursor.fetchone()[0]
    if count == 0:
        seed_clientes(cursor)
        cursor.execute("INSERT OR REPLACE INTO configuraciones (clave, valor) VALUES ('seed_sync_version', '3')")
    else:
        cursor.execute("SELECT valor FROM configuraciones WHERE clave = 'seed_sync_version'")
        sync_row = cursor.fetchone()
        if not sync_row or sync_row[0] != "3":
            _sync_missing_initial_clients(cursor)
            cursor.execute("INSERT OR REPLACE INTO configuraciones (clave, valor) VALUES ('seed_sync_version', '3')")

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
        "facturacion_diaria": _dump_table("facturacion_diaria"),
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
        for table in ["clientes", "ventas_diarias", "movimientos_cc", "cierres_historicos", "facturacion_diaria", "configuraciones"]:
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
