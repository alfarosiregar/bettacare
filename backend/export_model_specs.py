"""Spesifikasi 4 fitur GLCM dan validasi dimensi input model."""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from audit_utils import BACKEND_DIR, ensure_report_dir, load_manifest, manifest_items
from model_utils import (
    GLCM_FEATURE_NAMES,
    extract_glcm,
    find_layer,
    load_betta_model,
    load_image_bgr,
    resize_rgb,
)


def source_feature_check() -> dict:
    result = {}
    for filename in ("train_model.py", "main.py", "test_full_dataset.py"):
        path = BACKEND_DIR / filename
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        result[filename] = {
            "graycoprops_calls": text.count("graycoprops(glcm"),
            "has_contrast": "contrast" in text,
            "has_correlation": "correlation" in text,
            "has_energy": "energy" in text,
            "has_homogeneity": "homogeneity" in text,
            "mentions_7_features": ("7 fitur" in text.lower()),
        }
    return result


def roi_vs_full_experiment(sample_size: int = 20) -> dict:
    items = manifest_items(load_manifest())
    rng = np.random.default_rng(42)
    indices = rng.choice(len(items), size=min(sample_size, len(items)), replace=False)
    full_rows, roi_rows = [], []
    for index in indices:
        item = items[int(index)]
        try:
            image = load_image_bgr(item["file"])
        except Exception:
            continue
        full_rgb = resize_rgb(image)
        full_gray = cv2.cvtColor(full_rgb, cv2.COLOR_RGB2GRAY)
        full_rows.append(extract_glcm(full_gray))

        h, w = image.shape[:2]
        fraction = 0.60
        ch, cw = int(h * fraction), int(w * fraction)
        y0, x0 = (h - ch) // 2, (w - cw) // 2
        roi = image[y0:y0 + ch, x0:x0 + cw]
        roi_gray = cv2.cvtColor(resize_rgb(roi), cv2.COLOR_RGB2GRAY)
        roi_rows.append(extract_glcm(roi_gray))

    full = np.array(full_rows)
    roi = np.array(roi_rows)
    if len(full) == 0:
        return {"n": 0}
    abs_diff = np.abs(full - roi)
    return {
        "n": int(len(full)),
        "full_image": {
            name: {"mean": float(full[:, i].mean()), "std": float(full[:, i].std())}
            for i, name in enumerate(GLCM_FEATURE_NAMES)
        },
        "center_roi_60pct": {
            name: {"mean": float(roi[:, i].mean()), "std": float(roi[:, i].std())}
            for i, name in enumerate(GLCM_FEATURE_NAMES)
        },
        "mean_absolute_difference": {
            name: float(abs_diff[:, i].mean()) for i, name in enumerate(GLCM_FEATURE_NAMES)
        },
    }


def main() -> int:
    model = load_betta_model()
    image_input = model.inputs[0]
    glcm_input = model.inputs[1]
    image_shape = tuple(image_input.shape)
    glcm_shape = tuple(glcm_input.shape)

    assert image_shape[1:] == (224, 224, 3), f"Shape citra tidak sesuai: {image_shape}"
    assert glcm_shape[1:] == (4,), f"Shape GLCM tidak sesuai: {glcm_shape}"

    lam = find_layer(model, "mobilenet_preprocess")
    bn = find_layer(model, "glcm_batchnorm")
    feature_check = source_feature_check()
    roi = roi_vs_full_experiment(sample_size=20)

    lines = [
        "SPESIFIKASI RESMI EKSTRAKSI FITUR GLCM & INPUT MODEL",
        "=" * 78,
        "Model: betta_model.h5",
        f"Citra input  : {image_shape} — RGB float32 rentang 0-255",
        f"GLCM input   : {glcm_shape} — 4 fitur tekstur",
        "",
        "4 FITUR GLCM (TIDAK ADA 7 FITUR):",
        "  1. contrast",
        "  2. correlation",
        "  3. energy",
        "  4. homogeneity",
        "",
        "KONFIGURASI RESMI (identik di training & serving):",
        "  graycomatrix(gray_img, distances=[1], angles=[0], levels=256,",
        "               symmetric=True, normed=True)",
        "  Citra grayscale berasal dari resize 224x224 (BGR -> RGB -> grayscale).",
        "  Jarak=1 piksel, sudut=0 derajat (horizontal), 256 level intensitas.",
        "",
        "VALIDASI INPUT MODEL:",
        f"  image_input : {image_shape}  [OK]",
        f"  glcm_input  : {glcm_shape}  [OK]",
        f"  Layer preprocess_input: {lam.name if lam else 'TIDAK ADA'}",
        f"  Layer normalisasi GLCM: {bn.name if bn else 'TIDAK ADA'}",
        "",
        "AUDIT SUMBER KODE (jumlah pemanggilan graycoprops per fitur):",
    ]
    for filename, info in feature_check.items():
        lines.append(f"  {filename}: {info}")
    # train_model.py & main.py wajib mengekstrak 4 fitur. test_full_dataset.py
    # boleh memakai server (mode lama) atau evaluasi langsung (mode baru);
    # setelah TASK-ML-05 mode langsung juga memakai 4 fitur yang sama.
    for filename in ("train_model.py", "main.py"):
        info = feature_check[filename]
        assert info["graycoprops_calls"] >= 4, f"{filename} tidak mengekstrak 4 fitur"
        assert not info["mentions_7_features"], f"{filename} masih menyebut 7 fitur"

    lines += [
        "",
        "PERTANYAAN No. 9 — GLCM seluruh gambar atau ROI?",
        "Keputusan implementasi: GLCM dihitung pada SELURUH citra 224x224 hasil",
        "resize, BUKAN pada ROI tersegmentasi. Alasannya: (1) pipeline training",
        "dan serving harus identik; (2) segmentasi ikan tidak tersedia saat",
        "inferensi pengguna; (3) latar akuarium ikut memberi konteks tekstur.",
        "Konsekuensinya, fitur GLCM memang mencakup latar. Segmentasi/ROI adalah",
        "future work yang memerlukan model deteksi ikan terpisah.",
        "",
        f"Eksperimen full-image vs center-ROI 60% (n={roi.get('n', 0)}):",
        json.dumps(roi, indent=2, ensure_ascii=False),
        "",
        "Interpretasi: perbedaan fitur antara full-image dan ROI menunjukkan bahwa",
        "pemilihan crop memengaruhi nilai GLCM. Karena training memakai full-image",
        "(setelah resize), serving WAJIB memakai full-image agar tidak terjadi",
        "distribution shift tambahan. Angka di atas bukan klaim bahwa ROI lebih baik.",
    ]
    out = ensure_report_dir() / "glcm_specification.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n[OK] Laporan: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
