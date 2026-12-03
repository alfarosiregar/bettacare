"""Utilitas model & preprocessing untuk script audit dan benchmark."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

import cv2
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent
MODEL_PATH = BACKEND_DIR / "betta_model.h5"
DECISION_THRESHOLD_PATH = BACKEND_DIR / "decision_threshold.json"
REFERENCE_EMB_PATH = BACKEND_DIR / "fish_reference_emb.npy"
ANIMAL_MAP_PATH = BACKEND_DIR / "imagenet_animal.json"

GLCM_FEATURE_NAMES = ["contrast", "correlation", "energy", "homogeneity"]


def load_health_threshold(default: float = 0.50) -> float:
    """Ambang SEHAT hasil kalibrasi (dipakai juga oleh main.py)."""
    try:
        with open(DECISION_THRESHOLD_PATH, "r", encoding="utf-8") as handle:
            return float(json.load(handle)["health_threshold"])
    except (OSError, ValueError, KeyError):
        return default


def load_betta_model():
    import tensorflow as tf
    from tensorflow.keras.applications.mobilenet_v2 import preprocess_input

    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"Model tidak ditemukan: {MODEL_PATH}")
    return tf.keras.models.load_model(
        str(MODEL_PATH),
        custom_objects={"preprocess_input": preprocess_input},
        safe_mode=False,
        compile=False,
    )


def load_image_bgr(source: str | Path | bytes) -> np.ndarray:
    """Decode gambar seperti `main._load_image` untuk JPG/PNG/HEIC/DNG."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        suffix = path.suffix.lower()
        if suffix == ".heic" or suffix == ".heif":
            import pillow_heif
            from PIL import Image

            pillow_heif.register_heif_opener()
            pil_img = Image.open(path).convert("RGB")
            return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        if suffix == ".dng":
            import rawpy

            with rawpy.imread(str(path)) as raw:
                return cv2.cvtColor(raw.postprocess(), cv2.COLOR_RGB2BGR)
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"Gambar tidak valid: {path}")
        return image

    nparr = np.frombuffer(source, np.uint8)
    image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Gambar tidak valid atau rusak.")
    return image


def resize_rgb(image_bgr: np.ndarray, size: tuple[int, int] = (224, 224)) -> np.ndarray:
    resized = cv2.resize(image_bgr, size)
    return cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)


def extract_glcm(gray_img: np.ndarray) -> np.ndarray:
    from skimage.feature import graycomatrix, graycoprops

    glcm = graycomatrix(
        gray_img,
        distances=[1],
        angles=[0],
        levels=256,
        symmetric=True,
        normed=True,
    )
    return np.array(
        [
            float(graycoprops(glcm, "contrast")[0, 0]),
            float(graycoprops(glcm, "correlation")[0, 0]),
            float(graycoprops(glcm, "energy")[0, 0]),
            float(graycoprops(glcm, "homogeneity")[0, 0]),
        ],
        dtype=np.float32,
    )


def prepare_model_inputs(image_bgr: np.ndarray) -> dict:
    """Siapkan input model persis seperti serving (tanpa preprocess manual)."""
    resized = cv2.resize(image_bgr, (224, 224))
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    return {
        "image_input": np.expand_dims(rgb.astype(np.float32), axis=0),
        "glcm_input": np.expand_dims(extract_glcm(gray), axis=0),
        "rgb": rgb,
        "gray": gray,
    }


def predict_raw_healthy(model, image_bgr: np.ndarray) -> tuple[float, dict]:
    inputs = prepare_model_inputs(image_bgr)
    prediction = model.predict([inputs["image_input"], inputs["glcm_input"]], verbose=0)
    value = prediction[0]
    prob_healthy = float(value[0] if hasattr(value, "__len__") else value)
    return prob_healthy, inputs


def model_summary_text(model) -> str:
    buffer = io.StringIO()
    model.summary(print_fn=lambda line: buffer.write(line + "\n"))
    return buffer.getvalue()


def find_layer(model, name: str):
    for layer in model.layers:
        if layer.name == name:
            return layer
    return None
