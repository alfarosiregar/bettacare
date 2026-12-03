"""TASK-ML-04: Audit preprocessing double scaling & leakage scaler."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from audit_utils import BACKEND_DIR, ensure_report_dir
from model_utils import find_layer, load_betta_model


def source_audit() -> dict:
    train_src = (BACKEND_DIR / "train_model.py").read_text(encoding="utf-8")
    main_src = (BACKEND_DIR / "main.py").read_text(encoding="utf-8")
    return {
        "train_has_lambda_preprocess": "Lambda(preprocess_input" in train_src,
        "train_manual_preprocess_before_fit": bool(
            re.search(r"preprocess_input\s*\(\s*(batch_images|img)\b", train_src)
        ),
        "train_uses_standard_scaler": "StandardScaler" in train_src,
        "train_uses_batchnorm": "BatchNormalization(name='glcm_batchnorm')" in train_src,
        "main_manual_preprocess_on_main_input": bool(
            re.search(r"preprocess_input\s*\(\s*input_tensor", main_src)
        ),
        "main_predicts_with_raw_input": "real_model.predict([input_tensor, glcm_tensor])" in main_src,
        "main_ood_preprocess_present": "preprocess_input(np.expand_dims(rgb_img.astype(np.float32)" in main_src,
    }


def numerical_test(model) -> dict:
    from tensorflow.keras.applications.mobilenet_v2 import preprocess_input

    preprocess_layer = find_layer(model, "mobilenet_preprocess")
    assert preprocess_layer is not None, "Layer mobilenet_preprocess tidak ditemukan"

    rng = np.random.default_rng(42)
    x = rng.integers(0, 256, size=(1, 224, 224, 3), dtype=np.uint8).astype(np.float32)
    manual = preprocess_input(x.copy())
    inside = np.asarray(preprocess_layer(x.copy()))
    once_diff = float(np.max(np.abs(manual - inside)))
    double = preprocess_input(preprocess_input(x.copy()))
    double_diff = float(np.max(np.abs(manual - double)))

    return {
        "input_range": [float(x.min()), float(x.max())],
        "manual_vs_inside_max_abs_diff": once_diff,
        "single_vs_double_max_abs_diff": double_diff,
        "preprocess_output_min": float(inside.min()),
        "preprocess_output_max": float(inside.max()),
        "single_equals_manual": once_diff < 1e-4,
        "double_is_different": double_diff > 1e-2,
    }


def glcm_batchnorm_audit(model) -> dict:
    layer = find_layer(model, "glcm_batchnorm")
    assert layer is not None, "Layer glcm_batchnorm tidak ditemukan"
    assert tuple(layer.moving_mean.shape) == (4,), "BatchNorm GLCM bukan 4 fitur"
    return {
        "layer": layer.name,
        "units": int(layer.moving_mean.shape[0]),
        "moving_mean": [float(v) for v in layer.moving_mean.numpy()],
        "moving_variance": [float(v) for v in layer.moving_variance.numpy()],
        "trainable": bool(layer.trainable),
        "nonzero_variance": bool((layer.moving_variance.numpy() > 0).all()),
    }


def main() -> int:
    model = load_betta_model()
    src = source_audit()
    num = numerical_test(model)
    bn = glcm_batchnorm_audit(model)

    checks = {
        "Lambda preprocess ada di training": src["train_has_lambda_preprocess"],
        "Tidak ada preprocess manual sebelum fit": not src["train_manual_preprocess_before_fit"],
        "Tidak ada StandardScaler eksternal": not src["train_uses_standard_scaler"],
        "BatchNormalization GLCM ada": src["train_uses_batchnorm"],
        "Tidak ada preprocess manual pada input model utama": not src["main_manual_preprocess_on_main_input"],
        "main.predict memakai input 0-255": src["main_predicts_with_raw_input"],
        "preprocess manual == layer internal (sekali)": num["single_equals_manual"],
        "preprocess ganda menghasilkan nilai berbeda": num["double_is_different"],
        "BatchNorm GLCM 4 fitur": bn["units"] == 4,
        "BatchNorm variance nonzero": bn["nonzero_variance"],
    }
    all_pass = all(checks.values())

    lines = [
        "AUDIT INTEGRITAS PREPROCESSING",
        "=" * 78,
        f"Status: {'PASS' if all_pass else 'FAIL'}",
        "",
        "1. INPUT CITRA",
        "   Training : HybridDataGenerator mengembalikan img.astype(np.float32)",
        "              dengan rentang 0-255 (belum dinormalisasi manual).",
        "   Serving  : main._classify membuat",
        "              input_tensor = np.expand_dims(rgb_img.astype(np.float32), axis=0)",
        "              juga pada rentang 0-255.",
        "   Model    : layer Lambda `mobilenet_preprocess` menjalankan",
        "              preprocess_input SEKALI di dalam graph.",
        "",
        "2. BUKTI NUMERIK",
        f"   Rentang input uji                 : {num['input_range']}",
        f"   Max |manual - layer internal|     : {num['manual_vs_inside_max_abs_diff']:.3e}",
        f"   Max |single - double preprocess|  : {num['single_vs_double_max_abs_diff']:.3f}",
        f"   Output preprocess (sekali)        : [{num['preprocess_output_min']:.3f}, {num['preprocess_output_max']:.3f}]",
        f"   Sama dengan manual (sekali)       : {num['single_equals_manual']}",
        f"   Ganda menghasilkan nilai berbeda  : {num['double_is_different']}",
        "",
        "3. CABANG GLCM & SCALER",
        f"   Layer            : {bn['layer']}",
        f"   Units            : {bn['units']}",
        f"   moving_mean      : {[round(v, 6) for v in bn['moving_mean']]}",
        f"   moving_variance  : {[round(v, 6) for v in bn['moving_variance']]}",
        f"   StandardScaler   : {'ADA (PERLU DICEK)' if src['train_uses_standard_scaler'] else 'TIDAK ADA'}",
        "",
        "   BatchNormalization mempelajari moving mean/variance dari batch training.",
        "   Tidak ada StandardScaler yang di-fit pada seluruh dataset (train+test),",
        "   sehingga tidak ada leakage scaler. Saat inference, Keras memakai moving",
        "   statistics yang dipelajari dari training, bukan statistik data uji.",
        "",
        "4. TEMUAN SUMBER KODE",
    ]
    for key, value in src.items():
        lines.append(f"   {key}: {value}")
    lines += [
        "",
        "5. HASIL CHECK",
    ]
    for label, ok in checks.items():
        lines.append(f"   [{'PASS' if ok else 'FAIL'}] {label}")
    lines += [
        "",
        "CATATAN: OOD branch di main.py memang memanggil preprocess_input manual",
        "untuk verifier MobileNetV2 terpisah. Itu BUKAN double scaling pada model",
        "utama; model utama tetap menerima citra 0-255 dan memprosesnya sekali.",
    ]

    out = ensure_report_dir() / "preprocessing_audit.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n[{'OK' if all_pass else 'FAIL'}] Laporan: {out}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
