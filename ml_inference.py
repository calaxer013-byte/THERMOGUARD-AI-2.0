"""Inferencia opcional del modelo multiclase THERMOGUARD AI 2.0."""
from __future__ import annotations

import json
import math
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "modelos" / "modelo_multiclase.tflite"
METADATA_PATH = BASE_DIR / "modelos" / "metadata.json"

_CLASSES_FALLBACK = ["NORMAL", "PRECAUCIÓN", "ALERTA", "CRÍTICA"]


def _load_interpreter():
    """Carga TFLite desde TensorFlow o tflite-runtime, sin exigirlo al panel."""
    try:
        from tflite_runtime.interpreter import Interpreter
    except ImportError:
        try:
            from tensorflow.lite import Interpreter
        except ImportError as exc:
            raise RuntimeError(
                "No hay runtime TFLite instalado. Consulta README.md "
                "y requirements-ml.txt para habilitar el modelo."
            ) from exc
    if not MODEL_PATH.is_file():
        raise RuntimeError(f"No se encontró el modelo: {MODEL_PATH}")
    interpreter = Interpreter(model_path=str(MODEL_PATH))
    interpreter.allocate_tensors()
    return interpreter


def model_status():
    metadata = {}
    if METADATA_PATH.is_file():
        try:
            metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metadata = {}
    try:
        _load_interpreter()
        available, reason = True, None
    except Exception as exc:
        available, reason = False, str(exc)
    return {
        "available": available,
        "model_file": MODEL_PATH.name,
        "classes": metadata.get("classes", _CLASSES_FALLBACK),
        "metadata": metadata,
        "reason": reason,
    }


def predict_multiclass(*, zone, temperature, humidity, created_at, history):
    """
    history: lecturas recientes de esa zona en orden DESC, cada fila con
    temperature y created_at. Las 11 características siguen metadata.json.
    """
    import numpy as np

    zones = ["Recepción", "Almacenamiento", "Despacho"]
    if zone not in zones:
        raise ValueError("Zona no válida.")
    temp, hum = float(temperature), float(humidity)
    if not math.isfinite(temp) or not -50 <= temp <= 100:
        raise ValueError("Temperatura fuera de rango.")
    if not math.isfinite(hum) or not 0 <= hum <= 100:
        raise ValueError("Humedad fuera de rango.")

    previous = float(history[0]["temperature"]) if history else temp
    recent = [float(r["temperature"]) for r in history[:3]]
    recent = [temp] + recent
    mean3 = float(np.mean(recent))
    std3 = float(np.std(recent))
    hour = created_at.hour

    features = [
        temp, hum,
        1.0 if zone == zones[0] else 0.0,
        1.0 if zone == zones[1] else 0.0,
        1.0 if zone == zones[2] else 0.0,
        math.sin(2 * math.pi * hour / 24),
        math.cos(2 * math.pi * hour / 24),
        previous,
        temp - previous,
        mean3,
        std3,
    ]
    x = np.asarray([features], dtype=np.float32)

    interpreter = _load_interpreter()
    input_details = interpreter.get_input_details()
    output_details = interpreter.get_output_details()
    if tuple(input_details[0]["shape"]) != (1, 11):
        raise RuntimeError(
            f"Forma de entrada inesperada: {input_details[0]['shape']}; se esperaba (1, 11)."
        )
    interpreter.set_tensor(input_details[0]["index"], x)
    interpreter.invoke()
    scores = interpreter.get_tensor(output_details[0]["index"])[0].astype(float)

    metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    classes = metadata.get("classes", _CLASSES_FALLBACK)
    if len(scores) != len(classes):
        raise RuntimeError("La salida del modelo no coincide con las clases de metadata.json.")
    probabilities = {
        label: round(float(score), 6)
        for label, score in zip(classes, scores)
    }
    best_index = int(np.argmax(scores))
    return {
        "prediction": classes[best_index],
        "confidence": round(float(scores[best_index]), 6),
        "probabilities": probabilities,
        "model_version": metadata.get("model_version", "unknown"),
        "data_origin": metadata.get("data_origin", "unknown"),
        "features": features,
    }
