# THERMOGUARD AI 2.0 — paquete integrado

Este paquete reúne la aplicación web THERMOGUARD AI PRO y los artefactos del
modelo multiclase 2.0. Se excluyó `.venv/` para evitar incluir un entorno
virtual específico de otra computadora.

## Contenido

- `app.py`: aplicación Flask, panel, monitoreo, alertas, histórico SQLite,
  API para ESP32 y exportación CSV/XLSX.
- `templates/`, `static/`: interfaz web.
- `data/thermoguard.db`: base de datos incluida; si se elimina, la aplicación
  crea una nueva e inserta lecturas demostrativas.
- `modelos/modelo_multiclase.tflite` y `modelos/modelo_multiclase.keras`:
  modelos entrenados.
- `modelos/metadata.json`: clases, orden de características, formas y métricas.
- `data/datos_simulados.csv`: conjunto de datos de entrenamiento simulado.
- `resultados/`: métricas, historial, pruebas y gráficos.
- `ml_inference.py`: adaptador para ejecutar el modelo TFLite.
- `requirements-ml.txt`: dependencia opcional para habilitar la inferencia.

## Instalación y ejecución (Windows)

1. Instala Python 3.10 o superior.
2. Abre PowerShell en esta carpeta.
3. Ejecuta:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
```

4. Abre `http://127.0.0.1:5000`.

Credenciales de demostración:
- Usuario: `admin`
- Contraseña: `thermo2026`

Cambia las credenciales y secretos antes de cualquier uso real.

## Modelo multiclase

El panel web y sus funciones clásicas funcionan sin instalar TensorFlow.
Para activar la inferencia TFLite se requiere un runtime compatible con tu
sistema operativo y versión de Python:

- Linux: instala `tflite-runtime` si existe una wheel compatible, o instala
  TensorFlow compatible.
- Windows: la disponibilidad de `tflite-runtime` es limitada; se recomienda
  configurar un entorno Linux/WSL2 con TensorFlow compatible si la instalación
  nativa no ofrece una versión compatible.

Después de instalar el runtime, reinicia Flask. La aplicación expone:

- `GET /api/ai/status` (requiere sesión): indica si el runtime y el modelo están
  disponibles.
- `POST /api/ai/predict` (requiere sesión): recibe JSON con `zone`,
  `temperature` y `humidity`, y devuelve clase, confianza y probabilidades.

Ejemplo de cuerpo JSON:

```json
{
  "zone": "Almacenamiento",
  "temperature": 27.4,
  "humidity": 61
}
```

El predictor utiliza las 11 características declaradas en `modelos/metadata.json`
y el historial reciente de la zona. La clasificación de alertas existente en el
panel continúa usando el umbral configurable; la nueva predicción multiclase
se ofrece como endpoint separado para no cambiar silenciosamente las reglas
actuales de alertas.

## API ESP32

`POST /api/readings` requiere el encabezado `X-API-Key`.
Clave de demostración: `THERMO-ESP32-DEMO-2026`.

Ejemplo:

```json
{
  "zone": "Almacenamiento",
  "temperature": 24.8,
  "humidity": 58,
  "source": "ESP32"
}
```

Por defecto, Flask escucha en `127.0.0.1`; para conexión desde ESP32 en una
red local hay que configurar conscientemente la interfaz de escucha y el
firewall. No expongas el servidor directamente a Internet.

## Limitaciones importantes

Los metadatos del modelo indican que fue entrenado y evaluado con datos
simulados. Sus métricas no demuestran rendimiento en condiciones reales ni
constituyen validación industrial, sanitaria o farmacéutica. Antes de usarlo
operativamente, recopila mediciones reales etiquetadas y evalúa el modelo.

La aplicación original utiliza credenciales de demostración en texto plano y
un secreto de sesión de respaldo. No es una configuración de producción.
