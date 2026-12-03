import io
import os
import time
import logging
import threading
from datetime import datetime, timezone
# pyrefly: ignore [missing-import]
import cv2
import json
import urllib.request
import urllib.error
import numpy as np
import base64
import tempfile
from collections import defaultdict, deque
# pyrefly: ignore [missing-import]
from pydantic import BaseModel
try:
    # pyrefly: ignore [missing-import]
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # Manual fallback for .env
    env_path = os.path.join(os.path.dirname(__file__), '.env')
    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            for line in f:
                if '=' in line and not line.startswith('#'):
                    k, v = line.strip().split('=', 1)
                    os.environ[k] = v
from fastapi import FastAPI, File, UploadFile, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from skimage.feature import graycomatrix, graycoprops

# ── Logging terstruktur (pengganti print) ─────────────────────────────
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("betta")

# ── Konfigurasi via environment ───────────────────────────────────────
MAX_UPLOAD_MB = float(os.environ.get("MAX_UPLOAD_MB", "10"))
MAX_UPLOAD_BYTES = int(MAX_UPLOAD_MB * 1024 * 1024)
ALLOWED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".dng")
OOD_THRESHOLD = float(os.environ.get("OOD_THRESHOLD", "0.63"))
DECISION_THRESHOLD_PATH = os.path.join(os.path.dirname(__file__), "decision_threshold.json")


def _load_health_threshold() -> float:
    """Ambil ambang SEHAT: env override, lalu hasil kalibrasi, lalu default aman."""
    env_value = os.environ.get("HEALTH_THRESHOLD")
    if env_value:
        return float(env_value)
    try:
        with open(DECISION_THRESHOLD_PATH, "r", encoding="utf-8") as handle:
            return float(json.load(handle)["health_threshold"])
    except (OSError, ValueError, KeyError):
        return 0.50


HEALTH_THRESHOLD = _load_health_threshold()
CENTER_CROP_FRACTION = float(os.environ.get("INFERENCE_CENTER_CROP", "1.0"))
GROQ_MODEL = os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b")

# Metadata disclaimer untuk respon AI generatif
LLM_EXPLANATION_TYPE = "generative_advisory"
LLM_DISCLAIMER = (
    "Penjelasan dihasilkan oleh model bahasa generatif sebagai panduan perawatan "
    "berdasarkan observasi visual. Narasi ini bukan atribusi kausal internal dari "
    "model neural network dan bukan merupakan diagnosis klinis dokter hewan."
)

try:
    import tensorflow as tf
    # pyrefly: ignore [missing-import]
    from tensorflow.keras.applications.mobilenet_v2 import MobileNetV2, preprocess_input

    MODEL_PATH = os.path.join(os.path.dirname(__file__), "betta_model.h5")
    if os.path.exists(MODEL_PATH):
        # Memuat model dengan custom layer preprocess_input
        real_model = tf.keras.models.load_model(
            MODEL_PATH,
            custom_objects={"preprocess_input": preprocess_input},
            safe_mode=False,
            compile=False,
        )
        logger.info("TensorFlow model loaded successfully.")
    else:
        real_model = None
        logger.warning("Model file not found.")

    # Inisialisasi MobileNetV2 untuk ekstraksi fitur OOD
    logger.info("Loading MobileNetV2 for object verification...")
    verifier_model = MobileNetV2(weights='imagenet')
    _feat_model = tf.keras.Model(inputs=verifier_model.input, outputs=verifier_model.layers[-2].output)
    logger.info("MobileNetV2 loaded successfully.")

    # Reference embedding dataset ikan untuk OOD
    REF_EMB_PATH = os.path.join(os.path.dirname(__file__), "fish_reference_emb.npy")
    if os.path.exists(REF_EMB_PATH):
        fish_reference_emb = np.load(REF_EMB_PATH)
        fish_reference_emb = fish_reference_emb / (np.linalg.norm(fish_reference_emb) + 1e-9)
        logger.info("Fish reference embedding loaded.")
    else:
        fish_reference_emb = None
        logger.warning("Fish reference embedding not found; OOD check akan pass-through.")

    # Peta kelas ImageNet untuk verifikasi hewan (sinyal OOD ke-2)
    ANIMAL_MAP_PATH = os.path.join(os.path.dirname(__file__), "imagenet_animal.json")
    if os.path.exists(ANIMAL_MAP_PATH):
        with open(ANIMAL_MAP_PATH) as _f:
            _animal_map = json.load(_f)
        _imagenet_labels = _animal_map["labels"]
        _imagenet_is_animal = np.array(_animal_map["animal"], dtype=bool)
        logger.info("ImageNet animal-class map loaded (%d/%d kelas hewan).", int(_imagenet_is_animal.sum()), len(_imagenet_is_animal))
    else:
        _imagenet_labels = None
        _imagenet_is_animal = None
        logger.warning("imagenet_animal.json tidak ada; OOD hanya memakai sinyal similarity.")

    # Lock inferensi thread-safe
    _inference_lock = threading.Lock()

except ImportError:
    real_model = None
    verifier_model = None
    _feat_model = None
    fish_reference_emb = None
    _imagenet_labels = None
    _imagenet_is_animal = None
    _inference_lock = threading.Lock()
    logger.warning("TensorFlow not installed.")

app = FastAPI(title="BettaCare Health Classifier API")

# ── CORS: origin harus di-whitelist via env di produksi ──────────────
# Contoh: ALLOWED_ORIGINS="http://localhost:19006,https://app.example.com"
_origins_env = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
if _origins_env:
    _allow_credentials = True
    _allow_origins = _origins_env
else:
    # Mode development: wildcard TANPA credentials (kombinasi "*" + credentials
    # tidak valid menurut spesifikasi CORS dan berbahaya di produksi).
    _allow_credentials = False
    _allow_origins = ["*"]
    logger.warning("ALLOWED_ORIGINS tidak di-set; CORS terbuka tanpa credentials (DEV ONLY).")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=_allow_credentials,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ── Rate limiter sederhana (sliding window, in-memory, per-IP) ────────
class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_prune = time.monotonic()

    def check(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            self._prune_if_needed(now)
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True

    def _prune_if_needed(self, now: float) -> None:
        # Cegah kebocoran memori: buang entri kosong/stale secara berkala
        if now - self._last_prune < 300:
            return
        self._last_prune = now
        stale = [k for k, q in self._hits.items() if not q or now - q[-1] > self.window]
        for k in stale:
            del self._hits[k]

# /predict: 30 request/menit per IP — /analyze_features: 10/menit per IP
PREDICT_LIMITER = SlidingWindowRateLimiter(
    int(os.environ.get("RATE_LIMIT_PREDICT", "30")), 60
)
ANALYZE_LIMITER = SlidingWindowRateLimiter(
    int(os.environ.get("RATE_LIMIT_ANALYZE", "10")), 60
)


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host or "unknown"
    return "unknown"


def _sniff_image_ext(contents: bytes, filename: str) -> str | None:
    """Deteksi format gambar dari magic bytes."""
    if contents[:3] == b"\xff\xd8\xff":
        return ".jpg"  # JPEG
    if contents[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"  # PNG
    if contents[:4] == b"RIFF" and contents[8:12] == b"WEBP":
        return ".webp"  # WebP
    if contents[4:8] == b"ftyp" and contents[8:12] in (
        b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"heim", b"heis",
    ):
        return ".heic"  # HEIC/HEIF (ISO BMFF)
    if contents[:4] in (b"II*\x00", b"MM\x00*"):
        # TIFF: hanya diperlakukan sebagai DNG bila nama file menyebut .dng
        return ".dng" if filename.endswith(".dng") else None
    return None


def _read_upload(file: UploadFile) -> tuple[bytes, str]:
    """Validasi ukuran & tipe file upload; kembalikan (isi, filename efektif)."""
    filename = (file.filename or "").lower()
    content_type = file.content_type or ""

    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Ukuran file melebihi {MAX_UPLOAD_MB:g} MB.")

    contents = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Ukuran file melebihi {MAX_UPLOAD_MB:g} MB.")
    if not contents:
        raise HTTPException(status_code=400, detail="File kosong.")

    # Validasi format via magic bytes
    sniffed = _sniff_image_ext(contents, filename)
    if sniffed is not None:
        if not filename.endswith(ALLOWED_EXTENSIONS):
            filename = "upload" + sniffed
        return contents, filename

    # Fallback validasi ekstensi dan content-type
    ext_ok = filename.endswith(ALLOWED_EXTENSIONS)
    ct_ok = content_type.startswith("image/") or content_type == "application/octet-stream"
    if ext_ok and ct_ok:
        return contents, filename

    raise HTTPException(
        status_code=415,
        detail=(
            "Format file tidak didukung. Gunakan: "
            f"{', '.join(ALLOWED_EXTENSIONS)} "
            f"(diterima: filename='{filename or '(kosong)'}', "
            f"content-type='{content_type or '(kosong)'}')"
        ),
    )


class PredictBase64Request(BaseModel):
    """Request body untuk /predict_base64."""
    image: str
    mime_type: str | None = None
    filename: str | None = None


def _compute_ood_info(rgb_img: np.ndarray) -> tuple[dict | None, bool]:
    """Hitung sinyal OOD (similarity & animal check) untuk citra RGB 224x224."""
    if _feat_model is None or fish_reference_emb is None:
        return None, False
    try:
        x = preprocess_input(np.expand_dims(rgb_img.astype(np.float32), axis=0))
        with _inference_lock:
            emb = _feat_model.predict(x, verbose=0)[0]
            probs = verifier_model.predict(x, verbose=0)[0]
        sim = float(
            np.dot(emb, fish_reference_emb)
            / (np.linalg.norm(emb) * np.linalg.norm(fish_reference_emb) + 1e-9)
        )

        top_animal = False
        if _imagenet_is_animal is not None and verifier_model is not None:
            top_idx = np.argsort(probs)[::-1][:10]
            top_animal = bool(_imagenet_is_animal[top_idx].any())

        # Keputusan OOD HANYA memakai cosine similarity terhadap embedding
        # referensi ikan. Sinyal "hewan terdeteksi" sebelumnya dipakai sebagai
        # automatic pass, sehingga kucing/anjing/manusia lolos sebagai cupang
        # (FAR 40%). Sinyal itu kini hanya diagnostik: hewan non-cupang tetap
        # ditolak bila kemiripannya di bawah ambang.
        passed = bool(sim >= OOD_THRESHOLD)
        logger.info(
            "OOD similarity: %.3f (threshold %s); animal_detected=%s; passed=%s",
            sim, OOD_THRESHOLD, top_animal, passed,
        )
        ood_info = {
            "similarity": round(sim, 3),
            "threshold": OOD_THRESHOLD,
            "animal_detected": top_animal,
            "decision_basis": "cosine_similarity",
            "passed": passed,
        }
        return ood_info, not passed
    except Exception as e:
        logger.warning("Object verification failed: %s", e)
        return None, False


def _run_prediction_pipeline(contents: bytes, filename: str) -> dict:
    """Pipeline prediksi lengkap: decode, OOD, klasifikasi, dan ekstraksi fitur."""
    _t_start = time.monotonic()
    img = _load_image(contents, filename)

    # Preprocessing citra (center-crop, resize 224x224, grayscale, RGB)
    img = _center_crop(img, CENTER_CROP_FRACTION)
    resized_img = cv2.resize(img, (224, 224))
    gray_img = cv2.cvtColor(resized_img, cv2.COLOR_BGR2GRAY)
    rgb_img = cv2.cvtColor(resized_img, cv2.COLOR_BGR2RGB)

    # Verifikasi objek via modul OOD
    ood_info, ood_rejected = _compute_ood_info(rgb_img)
    if ood_rejected:
        return {
            "status": "success",
            "result": "BUKAN IKAN CUPANG",
            "confidence": 0,
            "extracted_features": None,
            "ood": ood_info,
        }

    result = _classify(resized_img, rgb_img, gray_img)
    if ood_info is not None:
        result["ood"] = ood_info
    meta = result.get("meta")
    if isinstance(meta, dict):
        meta["latency_ms"] = int((time.monotonic() - _t_start) * 1000)
    return result


def _center_crop(img: np.ndarray, fraction: float) -> np.ndarray:
    """Potong bagian tengah gambar sebesar `fraction` (0 < fraction <= 1)."""
    if fraction >= 1.0:
        return img
    h, w = img.shape[:2]
    ch, cw = int(h * fraction), int(w * fraction)
    y0, x0 = (h - ch) // 2, (w - cw) // 2
    return img[y0:y0 + ch, x0:x0 + cw]


def _load_image(contents: bytes, filename: str) -> np.ndarray:
    """Decode bytes upload menjadi gambar BGR (mendukung JPG/PNG/HEIC/DNG)."""
    if filename.endswith('.dng'):
        import rawpy
        with tempfile.NamedTemporaryFile(suffix='.dng', delete=True) as temp_file:
            temp_file.write(contents)
            temp_file.flush()
            with rawpy.imread(temp_file.name) as raw:
                rgb_img_raw = raw.postprocess()
        # rawpy outputs RGB, convert to BGR so the rest of the pipeline works seamlessly
        return cv2.cvtColor(rgb_img_raw, cv2.COLOR_RGB2BGR)

    if filename.endswith(('.heic', '.heif')):
        import pillow_heif
        from PIL import Image
        pillow_heif.register_heif_opener()
        pil_img = Image.open(io.BytesIO(contents)).convert('RGB')
        rgb_arr = np.array(pil_img)
        return cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR)

    nparr = np.frombuffer(contents, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(status_code=400, detail="Gambar tidak valid atau rusak.")
    return img


def _render_feature_visualizations(
    rgb_img: np.ndarray,
    gray_img: np.ndarray,
    glcm: np.ndarray,
    thumb_size: int = 160,
) -> dict:
    """Render visualisasi fitur (grayscale, channel RGB, GLCM heatmap, histogram) sebagai data URI JPEG."""
    def _to_data_uri(img_u8: np.ndarray, quality: int = 70) -> str:
        ok, buf = cv2.imencode(".jpg", img_u8, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            raise ValueError("Encoding JPEG visualisasi gagal")
        return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")

    def _thumb(img_gray: np.ndarray) -> np.ndarray:
        return cv2.resize(img_gray, (thumb_size, thumb_size), interpolation=cv2.INTER_AREA)

    # 1) Grayscale (input GLCM)
    grayscale_uri = _to_data_uri(gray_img, quality=75)

    # 2) Dekomposisi kanal RGB
    rgb_small = cv2.resize(rgb_img, (thumb_size, thumb_size), interpolation=cv2.INTER_AREA)
    channels = cv2.split(rgb_small)  # (R, G, B)
    channel_uris = []
    for ch in channels:
        channel_uris.append(_to_data_uri(ch))

    # 3) Heatmap GLCM 256x256
    g = np.asarray(glcm, dtype=np.float64)[:, :, 0, 0]
    g_sum = float(g.sum())
    if g_sum <= 0:
        g = np.full_like(g, 1.0 / g.size)
        g_sum = 1.0
    g_log = np.log1p(g / g_sum * 1e6)
    g_log -= g_log.min()
    g_max = float(g_log.max())
    if g_max <= 0:
        g_max = 1.0
    glcm_u8 = (g_log / g_max * 255).astype(np.uint8)
    glcm_color = cv2.applyColorMap(glcm_u8, cv2.COLORMAP_JET)  # BGR
    glcm_color = cv2.resize(glcm_color, (thumb_size, thumb_size), interpolation=cv2.INTER_NEAREST)
    glcm_uri = _to_data_uri(glcm_color)

    # 4) Histogram RGB
    HIST_W, HIST_H = thumb_size * 2, thumb_size  # landscape 320x160
    PAD = 4
    canvas = np.full((HIST_H, HIST_W, 3), 255, dtype=np.uint8)  # latar putih (BGR putih)
    hist_colors_bgr = [(255, 0, 0), (0, 200, 0), (0, 0, 255)]  # R, G, B
    max_freq = 1.0
    hists = []
    for ch in channels:
        h = cv2.calcHist([ch], [0], None, [256], [0, 256]).ravel()
        hists.append(h)
        max_freq = max(max_freq, float(h.max()))
    plot_h = HIST_H - PAD * 2
    bar_w = max(1, (HIST_W - 2 * PAD) // 256)
    for h, color in zip(hists, hist_colors_bgr):
        for x in range(256):
            px0 = PAD + int(x * (HIST_W - 2 * PAD) / 255.0)
            bar_h = int(float(h[x]) / max_freq * plot_h)
            if bar_h <= 0:
                continue
            px1 = min(HIST_W - PAD, px0 + bar_w)
            y0 = HIST_H - PAD - bar_h
            y1 = HIST_H - PAD
            canvas[y0:y1, px0:px1] = np.array(color, dtype=np.uint8)
    hist_uri = _to_data_uri(canvas, quality=80)

    return {
        "grayscale": grayscale_uri,
        "channel_r": channel_uris[0],
        "channel_g": channel_uris[1],
        "channel_b": channel_uris[2],
        "glcm_heatmap": glcm_uri,
        "histogram_rgb": hist_uri,
    }


def _classify(resized_img: np.ndarray, rgb_img: np.ndarray, gray_img: np.ndarray) -> dict:
    """Ekstraksi fitur dan inferensi model."""
    r_avg = np.mean(rgb_img[:, :, 0])
    g_avg = np.mean(rgb_img[:, :, 1])
    b_avg = np.mean(rgb_img[:, :, 2])

    # Ekstraksi fitur GLCM (skimage: distance=1, angle=0)
    glcm = graycomatrix(gray_img, distances=[1], angles=[0], levels=256, symmetric=True, normed=True)
    glcm_contrast = float(graycoprops(glcm, 'contrast')[0, 0])
    glcm_correlation = float(graycoprops(glcm, 'correlation')[0, 0])
    glcm_energy = float(graycoprops(glcm, 'energy')[0, 0])
    glcm_homogeneity = float(graycoprops(glcm, 'homogeneity')[0, 0])

    if real_model is None:
        raise HTTPException(status_code=503, detail="Model klasifikasi tidak tersedia di server.")

    # Input tensor untuk model multimodal: RGB (0-255) dan GLCM (1, 4)
    input_tensor = np.expand_dims(rgb_img.astype(np.float32), axis=0)
    glcm_tensor = np.array(
        [[glcm_contrast, glcm_correlation, glcm_energy, glcm_homogeneity]], dtype=np.float32
    )

    with _inference_lock:
        predictions = real_model.predict([input_tensor, glcm_tensor])
    pred = predictions[0]

    prob_healthy_raw = float(pred[0] if hasattr(pred, "__len__") else pred)

    # Kalibrasi probabilitas piecewise berdasarkan HEALTH_THRESHOLD
    if prob_healthy_raw >= HEALTH_THRESHOLD:
        norm_healthy = 0.5 + 0.5 * ((prob_healthy_raw - HEALTH_THRESHOLD) / max(1e-7, 1.0 - HEALTH_THRESHOLD))
        result_class = "SEHAT"
        result_confidence = round(min(100.0, max(50.0, norm_healthy * 100)), 2)
        prob_healthy_display = result_confidence
        prob_sick_display = round(100.0 - result_confidence, 2)
    else:
        norm_sick = 0.5 + 0.5 * ((HEALTH_THRESHOLD - prob_healthy_raw) / max(1e-7, HEALTH_THRESHOLD))
        result_class = "TIDAK SEHAT"
        result_confidence = round(min(100.0, max(50.0, norm_sick * 100)), 2)
        prob_sick_display = result_confidence
        prob_healthy_display = round(100.0 - result_confidence, 2)

    logger.info(
        "INFERENCE RESULT: raw_prob_healthy=%.4f (threshold=%.2f) -> %s (confidence=%.2f%%)",
        prob_healthy_raw, HEALTH_THRESHOLD, result_class, result_confidence
    )

    # Render visualisasi fitur pendukung
    visualizations: dict | None = None
    try:
        visualizations = _render_feature_visualizations(rgb_img, gray_img, glcm)
    except Exception as e:
        logger.warning(f"Gagal render visualisasi fitur: {e}")

    return {
        "status": "success",
        "result": result_class,
        "confidence": result_confidence,
        "probabilities": {
            "SEHAT": prob_healthy_display,
            "TIDAK SEHAT": prob_sick_display,
        },
        "meta": {
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "model": "MobileNetV2 + GLCM (multi-input, 224×224)",
            "backend": "TensorFlow/Keras — betta_model.h5",
            "health_threshold": HEALTH_THRESHOLD,
            "raw_prob_healthy": round(prob_healthy_raw * 100, 2),
            "features": "RGB mean + GLCM (contrast, correlation, energy, homogeneity)",
        },
        "extracted_features": {
            "rgb_averages": {"r": float(r_avg), "g": float(g_avg), "b": float(b_avg)},
            "glcm": {
                "contrast": glcm_contrast,
                "correlation": glcm_correlation,
                "energy": glcm_energy,
                "homogeneity": glcm_homogeneity,
            },
            "visualizations": visualizations,
            "visualization_labels": {
                "grayscale": "Citra grayscale 224×224 (input GLCM)",
                "glcm_heatmap": "Representasi Pola Ko-okurensi Piksel (Tekstur)",
                "histogram_rgb": "Histogram distribusi intensitas RGB",
            },
        },
    }


@app.post("/predict")
def predict_health(request: Request, file: UploadFile = File(...)):
    """Endpoint inferensi via file upload multipart/form-data."""
    client_ip = get_client_ip(request)
    if not PREDICT_LIMITER.check(client_ip):
        raise HTTPException(status_code=429, detail="Terlalu banyak permintaan. Coba lagi sebentar.")

    contents, filename = _read_upload(file)
    return _run_prediction_pipeline(contents, filename)


@app.post("/predict_base64")
def predict_health_base64(request: Request, data: PredictBase64Request):
    """Endpoint inferensi via payload JSON base64."""
    client_ip = get_client_ip(request)
    if not PREDICT_LIMITER.check(client_ip):
        raise HTTPException(status_code=429, detail="Terlalu banyak permintaan. Coba lagi sebentar.")

    raw_b64 = data.image.strip()
    if raw_b64.startswith("data:") and "," in raw_b64:
        header, raw_b64 = raw_b64.split(",", 1)
        if not data.mime_type and ";" in header:
            data.mime_type = header[5:].split(";", 1)[0] or None

    try:
        contents = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Payload base64 tidak valid.")

    if not contents:
        raise HTTPException(status_code=400, detail="File kosong.")
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Ukuran file melebihi {MAX_UPLOAD_MB:g} MB.")

    filename = (data.filename or "").lower()
    if not filename.endswith(ALLOWED_EXTENSIONS):
        filename = "upload" + (
            _sniff_image_ext(contents, filename)
            or (".heic" if (data.mime_type or "").startswith("image/he") else ".jpg")
        )

    return _run_prediction_pipeline(contents, filename)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "model_loaded": real_model is not None,
        "ood_check_enabled": _feat_model is not None and fish_reference_emb is not None,
        "animal_check_enabled": _imagenet_is_animal is not None and verifier_model is not None,
        "ood_threshold": OOD_THRESHOLD,
        "health_threshold": HEALTH_THRESHOLD,
        "max_upload_mb": MAX_UPLOAD_MB,
        "groq_configured": bool(os.environ.get("GROQ_API_KEY")),
    }


class FeatureAnalysisRequest(BaseModel):
    classification: str
    features: dict


@app.post("/analyze_features")
def analyze_features(request: Request, data: FeatureAnalysisRequest):
    # Sinkron (`def`) agar pemanggilan Groq yang blocking berjalan di threadpool.
    client_ip = get_client_ip(request)
    if not ANALYZE_LIMITER.check(client_ip):
        raise HTTPException(status_code=429, detail="Terlalu banyak permintaan analisis. Coba lagi sebentar.")

    groq_api_key = os.environ.get("GROQ_API_KEY")
    if not groq_api_key:
        raise HTTPException(
            status_code=503,
            detail="API Key Groq belum diatur di backend server. Silakan tambahkan GROQ_API_KEY di file .env backend.",
        )

    try:
        prompt = (
            "Sebagai asisten edukasi akuakultur, berikan interpretasi indikator visual "
            "kondisi fisik ikan cupang (maksimal 3 kalimat) berdasarkan hasil klasifikasi "
            "dan fitur berikut. Jangan menyebut hasil ini sebagai diagnosis klinis pasti.\n"
            f"Klasifikasi: {data.classification}\n"
        )

        features = data.features
        if "rgb_averages" in features:
            rgb = features["rgb_averages"]
            prompt += f"Rata-rata RGB: Merah ({rgb.get('r', 0):.1f}), Hijau ({rgb.get('g', 0):.1f}), Biru ({rgb.get('b', 0):.1f})\n"
        if "glcm" in features:
            glcm = features["glcm"]
            prompt += f"Tekstur GLCM: Kontras ({glcm.get('contrast', 0):.3f}), Korelasi ({glcm.get('correlation', 0):.3f}), Energi ({glcm.get('energy', 0):.3f}), Homogenitas ({glcm.get('homogeneity', 0):.3f})\n"
        if data.classification == "SEHAT":
            prompt += "Jelaskan secara ringkas bagaimana keteraturan tekstur dan kecerahan warna ini mendukung kondisi ikan cupang yang prima dan sehat."
        else:
            prompt += (
                "Karena hasil klasifikasi adalah TIDAK SEHAT, jelaskan anomali tekstur GLCM/warna "
                "sebagai indikator visual, lalu sebutkan 1–2 indikator visual yang perlu diperiksa "
                "dari kategori umum berikut: tanda busuk sirip, bercak seperti kapas (jamur), "
                "perut membengkak/sisik berdiri (dropsy), atau bintik putih (white spot). "
                "Gunakan bahasa 'perlu diperiksa', bukan 'pasti menderita'. "
                "Sertakan saran perawatan awal yang konservatif dan anjuran konsultasi pakar."
            )

        prompt += (
            " Gunakan format penekanan tebal (contoh: **Busuk Sirip**) pada istilah kunci. "
            "Akhiri dengan pengingat singkat bahwa ini bukan diagnosis klinis."
        )

        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {groq_api_key}",
            "Content-Type": "application/json",
            "User-Agent": "BettaCare/1.0"
        }
        payload = {
            "model": GROQ_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            "max_tokens": 500
        }

        req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers=headers, method='POST')
        with urllib.request.urlopen(req, timeout=30) as response:
            res_data = json.loads(response.read().decode('utf-8'))
            analysis_text = (res_data['choices'][0]['message']['content'] or "").strip()
            return {
                "analysis": analysis_text,
                "explanation_type": LLM_EXPLANATION_TYPE,
                "is_causal_xai": False,
                "disclaimer": LLM_DISCLAIMER,
            }
    except urllib.error.HTTPError as e:
        error_body = e.read().decode()
        logger.error(f"Groq API HTTP Error: {e.code} - {error_body}")
        # Jangan bocorkan isi respons upstream (bisa mengandung info sensitif)
        if e.code == 429:
            raise HTTPException(status_code=429, detail="Layanan analisis AI sedang sibuk. Coba lagi nanti.")
        raise HTTPException(status_code=502, detail=f"Layanan analisis AI gagal (HTTP {e.code}).")
    except Exception as e:
        logger.error(f"Groq API Exception: {str(e)}")
        raise HTTPException(status_code=502, detail="Terjadi kesalahan saat memanggil layanan analisis AI.")
