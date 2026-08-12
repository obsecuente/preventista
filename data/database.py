import sqlite3
import os

DB_NAME = "preventa.db"

def get_connection():
    # Retorna una conexión a SQLite
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS clientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dia_semana TEXT,
            codigo_cliente TEXT,
            nombre_cliente TEXT,
            nombre_comercio TEXT,
            ubicacion TEXT,
            hora_apertura TEXT,
            hora_cierre TEXT,
            cuenta_corriente INTEGER,
            saldo_deudor REAL,
            estado_visita TEXT,
            importe_venta REAL,
            sort_position REAL,
            sincronizado INTEGER DEFAULT 0,
            ultima_modificacion TEXT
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
    )''')
    
    # Insertar valores por defecto si no existen
    cursor.execute("INSERT OR IGNORE INTO configuraciones (clave, valor) VALUES ('porcentaje_comision', '5.0')")
    
    conn.commit()
    conn.close()
