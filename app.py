
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, jsonify, Response, flash,
    send_file
)
from functools import wraps
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from io import StringIO, BytesIO
import sqlite3
import csv
import statistics
import os
import math
from werkzeug.security import generate_password_hash, check_password_hash

# Excel
from openpyxl import Workbook
from openpyxl.styles import (
    Font, PatternFill, Border, Side, Alignment
)
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.utils import get_column_letter


# =========================================================
# 01. CONFIGURACIÓN GENERAL
# =========================================================

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "thermoguard.db"

DB_PATH.parent.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)

app.secret_key = os.environ.get(
    "THERMOGUARD_SECRET",
    "cambia-esta-clave-en-produccion"
)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("THERMOGUARD_HTTPS", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=64 * 1024
)

API_KEY = os.environ.get(
    "THERMOGUARD_API_KEY",
    "THERMO-ESP32-DEMO-2026"
)

LIMIT_DEFAULT = 25.0

ZONES = [
    "Recepción",
    "Almacenamiento",
    "Despacho"
]

APP_NAME = "THERMOGUARD AI"


# =========================================================
# 02. COLORES PARA LOS INFORMES EXCEL
# =========================================================

COLOR_NAVY = "101D33"
COLOR_BLUE = "356FE0"
COLOR_CYAN = "26B6BD"
COLOR_WHITE = "FFFFFF"
COLOR_LIGHT = "EAF0F8"
COLOR_TEXT = "24344D"
COLOR_MUTED = "64748B"
COLOR_GREEN = "D9F3E8"
COLOR_YELLOW = "FFF0C2"
COLOR_ORANGE = "FCE1D0"
COLOR_RED = "F8DCE1"


# =========================================================
# 03. CONEXIÓN CON SQLITE
# =========================================================

@contextmanager
def db():
    """
    Abre una conexión SQLite y garantiza su cierre.
    """

    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 20000")

    try:
        yield conn
        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# =========================================================
# 04. INICIALIZACIÓN DE LA BASE DE DATOS
# =========================================================

def init_db():

    with db() as con:

        con.execute("""
            CREATE TABLE IF NOT EXISTS readings(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                zone TEXT NOT NULL,
                temperature REAL NOT NULL,
                humidity REAL DEFAULT 0,
                source TEXT DEFAULT 'Manual',
                created_at TEXT NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS settings(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS users(
                username TEXT PRIMARY KEY,
                password TEXT NOT NULL
            )
        """)

        con.execute("""
            INSERT OR IGNORE INTO settings(key, value)
            VALUES('limit', '25')
        """)

        # Usuario de demostración original.
        # Para producción se debe implementar almacenamiento
        # de contraseñas mediante hash.
        # La contraseña de demostración se almacena con hash seguro.
        con.execute("""
            INSERT OR IGNORE INTO users(username, password)
            VALUES('admin', ?)
        """, (generate_password_hash("thermo2026"),))

        con.execute("CREATE INDEX IF NOT EXISTS idx_readings_created ON readings(created_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_readings_zone_id ON readings(zone, id)")

        count = con.execute(
            "SELECT COUNT(*) FROM readings"
        ).fetchone()[0]

        # Datos iniciales únicamente si la tabla está vacía.
        if count == 0:

            now = datetime.now()

            samples = [
                ("Recepción", 23.2),
                ("Almacenamiento", 24.1),
                ("Despacho", 22.8),
                ("Recepción", 24.7),
                ("Almacenamiento", 25.4),
                ("Despacho", 23.5)
            ]

            for i, (zone, temp) in enumerate(samples):

                stamp = (
                    now - timedelta(minutes=(6 - i) * 12)
                ).isoformat(timespec="seconds")

                con.execute("""
                    INSERT INTO readings(
                        zone,
                        temperature,
                        humidity,
                        source,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    zone,
                    temp,
                    55 + i,
                    "Demo",
                    stamp
                ))


# =========================================================
# 05. CONFIGURACIÓN DEL UMBRAL
# =========================================================

def get_limit():

    with db() as con:

        row = con.execute("""
            SELECT value
            FROM settings
            WHERE key = 'limit'
        """).fetchone()

        return float(row["value"]) if row else LIMIT_DEFAULT


# =========================================================
# 06. CLASIFICACIÓN DE TEMPERATURA
# =========================================================

def classify(temp, limit=None):

    limit = get_limit() if limit is None else float(limit)
    temp = float(temp)

    if temp >= limit + 3:
        return "CRÍTICA"

    if temp >= limit:
        return "ALERTA"

    if temp >= limit - 2:
        return "PRECAUCIÓN"

    return "NORMAL"


# =========================================================
# 07. OBTENER LECTURAS
# =========================================================

def latest_readings(limit=1000):

    with db() as con:

        return con.execute("""
            SELECT *
            FROM readings
            ORDER BY id DESC
            LIMIT ?
        """, (limit,)).fetchall()


def all_readings():

    with db() as con:

        return con.execute("""
            SELECT *
            FROM readings
            ORDER BY id ASC
        """).fetchall()


# =========================================================
# 08. ANÁLISIS ESTADÍSTICO
# =========================================================

def analyze():

    rows = latest_readings(200)

    vals = [
        float(r["temperature"])
        for r in rows
    ]

    if not vals:

        return {
            "average": 0,
            "min": 0,
            "max": 0,
            "trend": 0,
            "anomalies": 0,
            "forecast": 0
        }

    avg = sum(vals) / len(vals)

    chronological = list(reversed(vals))
    n = len(chronological)

    xbar = (n - 1) / 2

    denom = sum(
        (i - xbar) ** 2
        for i in range(n)
    )

    slope = (
        sum(
            (i - xbar) * (v - avg)
            for i, v in enumerate(chronological)
        ) / denom
        if denom else 0
    )

    sd = (
        statistics.pstdev(vals)
        if len(vals) > 1 else 0
    )

    anomalies = sum(
        1 for v in vals
        if sd > 0 and abs(v - avg) > 2 * sd
    )

    return {
        "average": round(avg, 1),
        "min": round(min(vals), 1),
        "max": round(max(vals), 1),
        "trend": round(slope, 3),
        "anomalies": anomalies,
        "forecast": round(
            chronological[-1] + slope * 5,
            1
        )
    }


# =========================================================
# 09. FUNCIONES AUXILIARES PARA EXPORTACIONES
# =========================================================

def parse_datetime(value):
    """
    Convierte una fecha ISO a datetime.
    Si no es posible, devuelve el texto original.
    """

    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return str(value or "")


def format_excel_date(value):
    """
    Fecha legible para CSV.
    """

    date_value = parse_datetime(value)

    if isinstance(date_value, datetime):
        return date_value.strftime("%d/%m/%Y %H:%M:%S")

    return str(date_value)


def format_csv_number(value):
    """
    Número con dos decimales y coma decimal.
    """

    try:
        number = float(value)

        if not math.isfinite(number):
            return "0,00"

        return f"{number:.2f}".replace(".", ",")

    except (TypeError, ValueError):
        return "0,00"


def safe_spreadsheet_text(value):
    """
    Evita que un texto que empieza con caracteres de fórmula
    sea interpretado como una fórmula por hojas de cálculo.
    """

    text = str(value or "").strip()

    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text

    return text


def excel_status_fill(status):

    colors = {
        "NORMAL": COLOR_GREEN,
        "PRECAUCIÓN": COLOR_YELLOW,
        "ALERTA": COLOR_ORANGE,
        "CRÍTICA": COLOR_RED
    }

    return colors.get(status, COLOR_LIGHT)


def style_title(ws, cell_range, title):

    ws.merge_cells(cell_range)

    cell = ws[cell_range.split(":")[0]]
    cell.value = title

    cell.fill = PatternFill(
        "solid",
        fgColor=COLOR_NAVY
    )

    cell.font = Font(
        name="Arial",
        size=16,
        bold=True,
        color=COLOR_WHITE
    )

    cell.alignment = Alignment(
        horizontal="center",
        vertical="center"
    )

    ws.row_dimensions[cell.row].height = 32


def style_headers(ws, row, start_col, end_col):

    for col in range(start_col, end_col + 1):

        cell = ws.cell(row=row, column=col)

        cell.fill = PatternFill(
            "solid",
            fgColor=COLOR_BLUE
        )

        cell.font = Font(
            name="Arial",
            bold=True,
            color=COLOR_WHITE,
            size=10
        )

        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True
        )

        cell.border = Border(
            bottom=Side(
                style="medium",
                color=COLOR_CYAN
            )
        )


def style_data_rows(ws, start_row, end_row, end_col):

    for row in range(start_row, end_row + 1):

        for col in range(1, end_col + 1):

            cell = ws.cell(row=row, column=col)

            cell.font = Font(
                name="Arial",
                size=10,
                color=COLOR_TEXT
            )

            cell.alignment = Alignment(
                vertical="center"
            )

            if row % 2 == 0:
                cell.fill = PatternFill(
                    "solid",
                    fgColor="F3F6FA"
                )

            cell.border = Border(
                bottom=Side(
                    style="hair",
                    color="D9E1EC"
                )
            )

        ws.row_dimensions[row].height = 21


def set_auto_width(ws, minimum=12, maximum=35):

    for column_cells in ws.columns:

        column_letter = get_column_letter(
            column_cells[0].column
        )

        longest = 0

        for cell in column_cells:

            if cell.value is not None:
                longest = max(
                    longest,
                    len(str(cell.value))
                )

        ws.column_dimensions[column_letter].width = min(
            max(longest + 3, minimum),
            maximum
        )


def get_zone_statistics(rows):
    """
    Calcula estadísticas agrupadas por zona.
    """

    result = []

    for zone in ZONES:

        zone_rows = [
            r for r in rows
            if r["zone"] == zone
        ]

        temperatures = [
            float(r["temperature"])
            for r in zone_rows
        ]

        humidities = [
            float(r["humidity"] or 0)
            for r in zone_rows
        ]

        if temperatures:

            result.append({
                "zone": zone,
                "count": len(zone_rows),
                "average": sum(temperatures) / len(temperatures),
                "minimum": min(temperatures),
                "maximum": max(temperatures),
                "humidity_average": (
                    sum(humidities) / len(humidities)
                )
            })

        else:

            result.append({
                "zone": zone,
                "count": 0,
                "average": 0,
                "minimum": 0,
                "maximum": 0,
                "humidity_average": 0
            })

    return result


# =========================================================
# 10. PROTECCIÓN DE RUTAS
# =========================================================

def login_required(fn):

    @wraps(fn)
    def wrapper(*args, **kwargs):

        if not session.get("user"):
            return redirect(url_for("login"))

        return fn(*args, **kwargs)

    return wrapper


# =========================================================
# 11. RUTA PRINCIPAL
# =========================================================

@app.route("/")
def home():

    if session.get("user"):
        return redirect(url_for("dashboard"))

    return redirect(url_for("login"))


# =========================================================
# 12. INICIO DE SESIÓN
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form.get(
            "username", ""
        ).strip()

        password = request.form.get(
            "password", ""
        )

        with db() as con:
            row = con.execute(
                "SELECT username, password FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            valid = False
            if row:
                stored = row["password"] or ""
                if stored.startswith(("pbkdf2:", "scrypt:")):
                    try:
                        valid = check_password_hash(stored, password)
                    except (ValueError, TypeError):
                        valid = False
                else:
                    # Compatibilidad con bases de datos antiguas: valida una vez
                    # y migra inmediatamente la contraseña a un hash.
                    valid = stored == password
                    if valid:
                        con.execute(
                            "UPDATE users SET password = ? WHERE username = ?",
                            (generate_password_hash(password), username)
                        )

        if valid:
            session.clear()
            session.permanent = True
            session["user"] = username
            return redirect(url_for("dashboard"))

        flash(
            "Usuario o contraseña incorrectos.",
            "error"
        )

    return render_template("login.html")


# =========================================================
# 13. CERRAR SESIÓN
# =========================================================

@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))


# =========================================================
# 14. DASHBOARD PRINCIPAL
# =========================================================

@app.route("/dashboard")
@login_required
def dashboard():

    rows = latest_readings(8)
    stats = analyze()
    limit = get_limit()

    latest = rows[0] if rows else None

    return render_template(
        "dashboard.html",
        stats=stats,
        latest=latest,
        rows=rows,
        limit=limit,
        classify=classify
    )


# =========================================================
# 15. MONITOR DE TEMPERATURA
# =========================================================

@app.route("/monitor")
@login_required
def monitor():

    return render_template(
        "monitor.html",
        zones=ZONES,
        limit=get_limit()
    )


# =========================================================
# 16. ANALÍTICAS
# =========================================================

@app.route("/analytics")
@login_required
def analytics():

    return render_template(
        "analytics.html",
        stats=analyze(),
        limit=get_limit()
    )


# =========================================================
# 17. ALERTAS
# =========================================================

@app.route("/alerts")
@login_required
def alerts():

    rows = [
        r for r in latest_readings(500)
        if classify(float(r["temperature"])) != "NORMAL"
    ]

    return render_template(
        "alerts.html",
        rows=rows,
        classify=classify,
        limit=get_limit()
    )


# =========================================================
# 18. CONFIGURACIÓN DEL SISTEMA
# =========================================================

@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():

    if request.method == "POST":

        try:

            value = float(
                request.form.get("limit", "25")
            )

            if not math.isfinite(value) or not -20 <= value <= 80:
                raise ValueError()

            with db() as con:

                con.execute("""
                    INSERT OR REPLACE INTO settings(
                        key,
                        value
                    )
                    VALUES('limit', ?)
                """, (str(value),))

            flash(
                "Umbral actualizado correctamente.",
                "success"
            )

        except ValueError:

            flash(
                "Introduce un umbral válido entre -20 y 80 °C.",
                "error"
            )

        return redirect(url_for("settings"))

    return render_template(
        "settings.html",
        limit=get_limit(),
        api_key=API_KEY
    )


# =========================================================
# 19. API: CONSULTAR LECTURAS
# =========================================================

@app.route("/api/readings", methods=["GET"])
@login_required
def api_readings():

    zone = request.args.get("zone")

    with db() as con:

        if zone:

            rows = con.execute("""
                SELECT *
                FROM readings
                WHERE zone = ?
                ORDER BY id DESC
                LIMIT 100
            """, (zone,)).fetchall()

        else:

            rows = con.execute("""
                SELECT *
                FROM readings
                ORDER BY id DESC
                LIMIT 100
            """).fetchall()

    result = [
        dict(
            r,
            status=classify(float(r["temperature"]))
        )
        for r in rows
    ]

    return jsonify(result[::-1])


# =========================================================
# 20. API: ESTADÍSTICAS
# =========================================================

@app.route("/api/stats")
@login_required
def api_stats():

    return jsonify(
        analyze() | {
            "limit": get_limit()
        }
    )


# =========================================================
# 21. API: REGISTRO DE LECTURAS DEL ESP32
# =========================================================

@app.route("/api/readings", methods=["POST"])
def api_add_reading():

    if request.headers.get("X-API-Key") != API_KEY:

        return jsonify({
            "ok": False,
            "error": "API key no válida."
        }), 401

    data = request.get_json(silent=True) or {}

    try:

        zone = str(
            data.get("zone", "")
        ).strip()

        temp = float(data["temperature"])

        humidity = float(
            data.get("humidity", 0)
        )

        if zone not in ZONES:
            raise ValueError("Zona no válida.")

        if not math.isfinite(temp) or not -50 <= temp <= 100:
            raise ValueError("Temperatura fuera de rango.")

        if not math.isfinite(humidity) or not 0 <= humidity <= 100:
            raise ValueError("Humedad fuera de rango.")

    except (KeyError, TypeError, ValueError):

        return jsonify({
            "ok": False,
            "error": "Verifica la zona, temperatura y humedad."
        }), 400

    stamp = datetime.now().isoformat(
        timespec="seconds"
    )

    try:

        with db() as con:

            cur = con.execute("""
                INSERT INTO readings(
                    zone,
                    temperature,
                    humidity,
                    source,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                zone,
                temp,
                humidity,
                safe_spreadsheet_text(
                    data.get("source", "API")
                )[:30],
                stamp
            ))

            new_id = cur.lastrowid

        return jsonify({
            "ok": True,
            "id": new_id,
            "status": classify(temp),
            "created_at": stamp
        }), 201

    except sqlite3.Error:

        app.logger.exception(
            "Error guardando lectura del dispositivo"
        )

        return jsonify({
            "ok": False,
            "error": "Error al guardar la lectura del dispositivo."
        }), 500


# =========================================================
# 22. API: REGISTRO MANUAL DE TEMPERATURA
# =========================================================

@app.route("/api/manual", methods=["POST"])
@login_required
def api_manual():

    data = request.get_json(silent=True) or {}

    try:

        zone = str(
            data.get("zone", "")
        ).strip()

        temp = float(data.get("temperature"))

        humidity = float(
            data.get("humidity", 0)
        )

        if zone not in ZONES:
            raise ValueError("Zona no válida.")

        if not math.isfinite(temp) or not -50 <= temp <= 100:
            raise ValueError("Temperatura fuera de rango.")

        if not math.isfinite(humidity) or not 0 <= humidity <= 100:
            raise ValueError("Humedad fuera de rango.")

    except (TypeError, ValueError):

        return jsonify({
            "ok": False,
            "error": "Verifica la zona, temperatura y humedad."
        }), 400

    stamp = datetime.now().isoformat(
        timespec="seconds"
    )

    try:

        with db() as con:

            cur = con.execute("""
                INSERT INTO readings(
                    zone,
                    temperature,
                    humidity,
                    source,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                zone,
                temp,
                humidity,
                "Manual",
                stamp
            ))

            new_id = cur.lastrowid

        flash(
            "¡Lectura guardada correctamente!",
            "success"
        )

        return jsonify({
            "ok": True,
            "id": new_id,
            "zone": zone,
            "temperature": temp,
            "humidity": humidity,
            "status": classify(temp),
            "created_at": stamp,
            "message": "¡Lectura guardada correctamente!",
            "redirect": url_for("dashboard")
        }), 200

    except sqlite3.Error:

        app.logger.exception(
            "Error guardando lectura manual"
        )

        return jsonify({
            "ok": False,
            "error": "No se pudo guardar la lectura en la base de datos."
        }), 500


# =========================================================
# 23. EXPORTACIÓN CSV COMPATIBLE CON EXCEL
# =========================================================

@app.route("/export/csv")
@login_required
def export_csv():

    try:

        rows = all_readings()
        limit = get_limit()

        output = StringIO(newline="")

        writer = csv.writer(
            output,
            delimiter=";",
            quotechar='"',
            quoting=csv.QUOTE_MINIMAL,
            lineterminator="\r\n"
        )

        # Instrucción reconocida por Excel para el separador.
        writer.writerow(["sep=;"])

        writer.writerow([
            "ID",
            "Fecha y hora",
            "Zona de monitoreo",
            "Temperatura (°C)",
            "Humedad (%)",
            "Estado de temperatura",
            "Origen del registro"
        ])

        for row in rows:

            temperature = float(row["temperature"])
            humidity = float(row["humidity"] or 0)

            writer.writerow([
                row["id"],
                format_excel_date(row["created_at"]),
                safe_spreadsheet_text(row["zone"]),
                format_csv_number(temperature),
                format_csv_number(humidity),
                safe_spreadsheet_text(
                    classify(temperature, limit)
                ),
                safe_spreadsheet_text(row["source"])
            ])

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S"
        )

        filename = (
            f"THERMOGUARD_AI_INFORME_{timestamp}.csv"
        )

        content = "\ufeff" + output.getvalue()

        return Response(
            content,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition":
                    f'attachment; filename="{filename}"',
                "Cache-Control": "no-store"
            }
        )

    except (sqlite3.Error, OSError, ValueError):

        app.logger.exception(
            "Error durante la exportación CSV"
        )

        flash(
            "No se pudo generar el archivo CSV.",
            "error"
        )

        return redirect(url_for("dashboard"))


# =========================================================
# 24. EXPORTACIÓN EXCEL XLSX
# INFORME GENERAL + HISTORIAL + ALERTAS + ESTADÍSTICAS
# =========================================================

@app.route("/export/excel")
@login_required
def export_excel():
    """Genera un libro ejecutivo, con historial, alertas y análisis por zona."""
    try:
        rows = all_readings()
        limit = get_limit()
        stats = analyze()
        zone_stats = get_zone_statistics(rows)
        now = datetime.now()
        wb = Workbook()
        wb.properties.title = "THERMOGUARD AI - Informe de monitoreo"
        wb.properties.subject = "Temperatura y humedad por zona"
        wb.properties.creator = "THERMOGUARD AI"
        wb.properties.description = "Informe automático generado desde la base de datos"

        navy, blue, cyan = COLOR_NAVY, COLOR_BLUE, COLOR_CYAN
        white, textc, pale = COLOR_WHITE, COLOR_TEXT, "F3F6FA"
        thin = Side(style="thin", color="DCE4EF")

        def title(sheet, cell_range, value, subtitle=None):
            sheet.merge_cells(cell_range)
            c = sheet[cell_range.split(":")[0]]
            c.value = value
            c.fill = PatternFill("solid", fgColor=navy)
            c.font = Font(name="Aptos Display", size=18, bold=True, color=white)
            c.alignment = Alignment(horizontal="left", vertical="center")
            sheet.row_dimensions[c.row].height = 34
            if subtitle:
                rownum = c.row + 1
                last_col = sheet[cell_range.split(":")[1]].column
                sheet.merge_cells(start_row=rownum, start_column=1, end_row=rownum, end_column=last_col)
                sub = sheet.cell(rownum, 1, subtitle)
                sub.font = Font(name="Aptos", size=10, italic=True, color="64748B")
                sub.alignment = Alignment(vertical="center")
                sheet.row_dimensions[rownum].height = 22

        def header(sheet, rownum, first, last):
            for col in range(first, last + 1):
                c = sheet.cell(rownum, col)
                c.fill = PatternFill("solid", fgColor=blue)
                c.font = Font(name="Aptos", size=10, bold=True, color=white)
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                c.border = Border(bottom=Side(style="medium", color=cyan))
            sheet.row_dimensions[rownum].height = 30

        def body(sheet, first_row, last_row, last_col):
            if last_row < first_row:
                return
            for r in range(first_row, last_row + 1):
                sheet.row_dimensions[r].height = 22
                for col in range(1, last_col + 1):
                    c = sheet.cell(r, col)
                    c.font = Font(name="Aptos", size=10, color=textc)
                    c.alignment = Alignment(vertical="center")
                    c.border = Border(bottom=thin)
                    if r % 2 == 0:
                        c.fill = PatternFill("solid", fgColor=pale)

        def widths(sheet, mapping):
            for col, width in mapping.items():
                sheet.column_dimensions[col].width = width

        def write_reading(sheet, excel_row, record, include_status=True):
            temp = float(record["temperature"])
            hum = float(record["humidity"] or 0)
            status = classify(temp, limit)
            date_value = parse_datetime(record["created_at"])
            sheet.cell(excel_row, 1, record["id"])
            d = sheet.cell(excel_row, 2)
            if isinstance(date_value, datetime):
                d.value = date_value
                d.number_format = "dd/mm/yyyy hh:mm:ss"
            else:
                d.value = str(date_value)
            sheet.cell(excel_row, 3, safe_spreadsheet_text(record["zone"]))
            sheet.cell(excel_row, 4, temp).number_format = '0.00 "°C"'
            sheet.cell(excel_row, 5, hum).number_format = '0.00 " %"'
            sheet.cell(excel_row, 6, status)
            sheet.cell(excel_row, 7, safe_spreadsheet_text(record["source"]))
            sheet.cell(excel_row, 6).fill = PatternFill("solid", fgColor=excel_status_fill(status))
            sheet.cell(excel_row, 6).font = Font(name="Aptos", size=10, bold=True, color=textc)

        # 1. RESUMEN EJECUTIVO
        ws = wb.active
        ws.title = "Resumen ejecutivo"
        ws.sheet_view.showGridLines = False
        title(ws, "A1:H1", "THERMOGUARD AI | INFORME EJECUTIVO", f"Generado: {now:%d/%m/%Y %H:%M:%S}  •  Monitoreo de temperatura y humedad")
        ws["A4"] = "INDICADORES PRINCIPALES"
        ws.merge_cells("A4:H4")
        ws["A4"].fill = PatternFill("solid", fgColor=blue)
        ws["A4"].font = Font(bold=True, color=white, size=11)
        ws["A4"].alignment = Alignment(vertical="center")
        kpis = [
            ("A5:B5", "LECTURAS REGISTRADAS", len(rows)),
            ("C5:D5", "TEMPERATURA PROMEDIO", stats["average"], '0.0 "°C"'),
            ("E5:F5", "TEMPERATURA MÁXIMA", stats["max"], '0.0 "°C"'),
            ("G5:H5", "UMBRAL CONFIGURADO", limit, '0.0 "°C"')
        ]
        for item in kpis:
            rng, label, value, *fmt = item
            ws.merge_cells(rng)
            cell = ws[rng.split(":")[0]]
            cell.value = f"{label}\n{value}"
            cell.fill = PatternFill("solid", fgColor="EAF0F8")
            cell.font = Font(name="Aptos", size=13, bold=True, color=navy)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(left=Side(style="medium", color=cyan), right=thin, top=thin, bottom=thin)
            if fmt:
                cell.number_format = fmt[0]
        ws.row_dimensions[5].height = 54

        ws["A8"] = "RESUMEN ESTADÍSTICO"
        ws.merge_cells("A8:D8")
        ws["A8"].fill = PatternFill("solid", fgColor=blue)
        ws["A8"].font = Font(bold=True, color=white)
        metric_rows = [
            ("Mínimo registrado (°C)", stats["min"]),
            ("Máximo registrado (°C)", stats["max"]),
            ("Anomalías estadísticas", stats["anomalies"]),
            ("Tendencia por lectura", stats["trend"]),
            ("Proyección a 5 lecturas", stats["forecast"]),
            ("Lecturas analizadas para tendencia", min(200, len(rows)))
        ]
        for r, (label, value) in enumerate(metric_rows, 9):
            ws.cell(r, 1, label)
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
            ws.cell(r, 2, value)
            ws.cell(r, 1).font = Font(bold=True, color=textc)
            ws.cell(r, 1).fill = PatternFill("solid", fgColor="EAF0F8")
            ws.cell(r, 2).font = Font(color=textc)
            if isinstance(value, float):
                ws.cell(r, 2).number_format = "0.000"
        ws["F8"] = "DISTRIBUCIÓN POR ESTADO"
        ws.merge_cells("F8:H8")
        ws["F8"].fill = PatternFill("solid", fgColor=blue)
        ws["F8"].font = Font(bold=True, color=white)
        statuses = ["NORMAL", "PRECAUCIÓN", "ALERTA", "CRÍTICA"]
        for r, status in enumerate(statuses, 9):
            count = sum(1 for x in rows if classify(float(x["temperature"]), limit) == status)
            ws.cell(r, 6, status)
            ws.cell(r, 7, count)
            ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=8)
            ws.cell(r, 6).fill = PatternFill("solid", fgColor=excel_status_fill(status))
            ws.cell(r, 6).font = Font(bold=True, color=textc)
            ws.cell(r, 7).alignment = Alignment(horizontal="center")
        ws["A17"] = "COMPARATIVO POR ZONA"
        ws.merge_cells("A17:E17")
        ws["A17"].fill = PatternFill("solid", fgColor=blue)
        ws["A17"].font = Font(bold=True, color=white)
        zone_headers = ["Zona", "Lecturas", "Promedio °C", "Mínimo °C", "Máximo °C"]
        for col, value in enumerate(zone_headers, 1):
            ws.cell(18, col, value)
        header(ws, 18, 1, 5)
        for r, item in enumerate(zone_stats, 19):
            values = [item["zone"], item["count"], item["average"], item["minimum"], item["maximum"]]
            for col, value in enumerate(values, 1):
                ws.cell(r, col, value)
                if col >= 3:
                    ws.cell(r, col).number_format = '0.00 "°C"'
        body(ws, 19, 18 + len(zone_stats), 5)

        # Gráfico de promedios por zona
        if zone_stats:
            chart = BarChart()
            chart.type = "col"
            chart.style = 10
            chart.title = "Temperatura promedio por zona"
            chart.y_axis.title = "Temperatura (°C)"
            chart.x_axis.title = "Zona"
            chart.height, chart.width = 8, 15
            chart.add_data(Reference(ws, min_col=3, min_row=18, max_row=18 + len(zone_stats)), titles_from_data=True)
            chart.set_categories(Reference(ws, min_col=1, min_row=19, max_row=18 + len(zone_stats)))
            chart.legend = None
            ws.add_chart(chart, "F17")
        widths(ws, {"A": 27, "B": 15, "C": 16, "D": 16, "E": 16, "F": 20, "G": 14, "H": 14})
        ws.freeze_panes = "A4"
        ws.print_area = "A1:H26"

        # 2. HISTORIAL COMPLETO
        hist = wb.create_sheet("Historial")
        hist.sheet_view.showGridLines = False
        title(hist, "A1:G1", "HISTORIAL COMPLETO DE LECTURAS", f"Registros: {len(rows)}  •  Orden cronológico ascendente")
        headers = ["ID", "Fecha y hora", "Zona", "Temperatura (°C)", "Humedad (%)", "Estado", "Origen"]
        for col, value in enumerate(headers, 1):
            hist.cell(3, col, value)
        header(hist, 3, 1, 7)
        for r, record in enumerate(rows, 4):
            write_reading(hist, r, record)
        last = max(3, len(rows) + 3)
        body(hist, 4, last, 7)
        for r in range(4, last + 1):
            status_cell = hist.cell(r, 6)
            status_cell.fill = PatternFill("solid", fgColor=excel_status_fill(status_cell.value))
            status_cell.font = Font(bold=True, color=textc)
        if rows:
            hist.auto_filter.ref = f"A3:G{last}"
        hist.freeze_panes = "A4"
        widths(hist, {"A": 10, "B": 23, "C": 22, "D": 20, "E": 16, "F": 18, "G": 20})
        if len(rows) >= 2:
            line = LineChart()
            line.title = "Evolución de temperatura"
            line.style = 13
            line.y_axis.title = "Temperatura (°C)"
            line.x_axis.title = "Fecha y hora"
            line.height, line.width = 8, 18
            line.add_data(Reference(hist, min_col=4, min_row=3, max_row=last), titles_from_data=True)
            line.set_categories(Reference(hist, min_col=2, min_row=4, max_row=last))
            line.legend = None
            hist.add_chart(line, "I3")

        # 3. ALERTAS
        alerts_ws = wb.create_sheet("Alertas")
        alerts_ws.sheet_view.showGridLines = False
        alert_rows = [r for r in rows if classify(float(r["temperature"]), limit) != "NORMAL"]
        title(alerts_ws, "A1:G1", "REGISTRO DE ALERTAS", f"Eventos que requieren atención: {len(alert_rows)}")
        for col, value in enumerate(headers, 1):
            alerts_ws.cell(3, col, value)
        header(alerts_ws, 3, 1, 7)
        for r, record in enumerate(alert_rows, 4):
            write_reading(alerts_ws, r, record)
        alert_last = max(3, len(alert_rows) + 3)
        body(alerts_ws, 4, alert_last, 7)
        for r in range(4, alert_last + 1):
            c = alerts_ws.cell(r, 6)
            c.fill = PatternFill("solid", fgColor=excel_status_fill(c.value))
            c.font = Font(bold=True, color=textc)
        if alert_rows:
            alerts_ws.auto_filter.ref = f"A3:G{alert_last}"
        else:
            alerts_ws.merge_cells("A4:G4")
            alerts_ws["A4"] = "No se registraron alertas con el umbral actual."
            alerts_ws["A4"].font = Font(italic=True, color="64748B")
            alerts_ws["A4"].alignment = Alignment(horizontal="center")
        alerts_ws.freeze_panes = "A4"
        widths(alerts_ws, {"A": 10, "B": 23, "C": 22, "D": 20, "E": 16, "F": 18, "G": 20})

        # 4. ANÁLISIS POR ZONA
        zone_ws = wb.create_sheet("Análisis por zona")
        zone_ws.sheet_view.showGridLines = False
        title(zone_ws, "A1:G1", "ANÁLISIS DETALLADO POR ZONA", "Indicadores agregados de todas las lecturas almacenadas")
        zh = ["Zona", "N.º lecturas", "Promedio °C", "Mínimo °C", "Máximo °C", "Humedad promedio %", "Umbral °C"]
        for col, value in enumerate(zh, 1):
            zone_ws.cell(3, col, value)
        header(zone_ws, 3, 1, 7)
        for r, item in enumerate(zone_stats, 4):
            vals = [item["zone"], item["count"], item["average"], item["minimum"], item["maximum"], item["humidity_average"], limit]
            for col, value in enumerate(vals, 1):
                zone_ws.cell(r, col, value)
                if col >= 3:
                    zone_ws.cell(r, col).number_format = "0.00"
        body(zone_ws, 4, 3 + len(zone_stats), 7)
        zone_ws.auto_filter.ref = f"A3:G{3 + len(zone_stats)}"
        zone_ws.freeze_panes = "A4"
        widths(zone_ws, {"A": 22, "B": 16, "C": 20, "D": 18, "E": 18, "F": 22, "G": 16})

        # Presentación e impresión uniforme
        for sheet in wb.worksheets:
            sheet.sheet_properties.pageSetUpPr.fitToPage = True
            sheet.page_setup.fitToWidth = 1
            sheet.page_setup.fitToHeight = 0
            sheet.page_setup.orientation = "landscape"
            sheet.page_margins.left = 0.25
            sheet.page_margins.right = 0.25
            sheet.page_margins.top = 0.5
            sheet.page_margins.bottom = 0.5
            sheet.oddHeader.center.text = "&BTHERMOGUARD AI"
            sheet.oddFooter.left.text = "Informe de monitoreo"
            sheet.oddFooter.right.text = "Página &P de &N"

        output = BytesIO()
        wb.save(output)
        output.seek(0)
        filename = f"THERMOGUARD_AI_INFORME_{now:%Y%m%d_%H%M%S}.xlsx"
        return send_file(
            output,
            as_attachment=True,
            download_name=filename,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            max_age=0
        )
    except Exception:
        app.logger.exception("Error generando el informe Excel")
        flash("No se pudo generar el informe Excel. Revisa el registro del servidor.", "error")
        return redirect(url_for("dashboard"))


# =========================================================
# 25. API DE MODELO MULTICLASE TFLITE (OPCIONAL)
# =========================================================

@app.route("/api/ai/status")
@login_required
def api_ai_status():
    from ml_inference import model_status
    return jsonify(model_status())


@app.route("/api/ai/predict", methods=["POST"])
@login_required
def api_ai_predict():
    from ml_inference import predict_multiclass

    data = request.get_json(silent=True) or {}
    try:
        zone = str(data.get("zone", "")).strip()
        temp = float(data.get("temperature"))
        humidity = float(data.get("humidity", 0))
        now = datetime.now()

        with db() as con:
            history = con.execute("""
                SELECT temperature, created_at
                FROM readings
                WHERE zone = ?
                ORDER BY id DESC
                LIMIT 3
            """, (zone,)).fetchall()

        result = predict_multiclass(
            zone=zone,
            temperature=temp,
            humidity=humidity,
            created_at=now,
            history=history
        )
        return jsonify({"ok": True, **result})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 503
    except Exception:
        app.logger.exception("Error en inferencia multiclase")
        return jsonify({
            "ok": False,
            "error": "No se pudo ejecutar la inferencia multiclase."
        }), 500


# =========================================================
# 27. COMPROBACIÓN DEL ESTADO DEL SISTEMA
# =========================================================

@app.route("/health")
def health():

    return jsonify({
        "status": "ok",
        "application": APP_NAME,
        "timestamp": datetime.now().isoformat(
            timespec="seconds"
        )
    })


# =========================================================
# 26. INICIAR BASE DE DATOS Y APLICACIÓN
# =========================================================

init_db()


if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=os.environ.get("THERMOGUARD_DEBUG", "0") == "1"
    )
