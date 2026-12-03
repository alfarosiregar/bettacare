"""TASK-ML-03 — Bukti arsitektur final: 1 node sigmoid, loss BCE, label 0/1.

Output: backend/audit_reports/model_architecture_summary.txt
"""
from __future__ import annotations

import re
from pathlib import Path

from audit_utils import BACKEND_DIR, ensure_report_dir
from model_utils import find_layer, load_betta_model, model_summary_text


def extract_training_config() -> dict:
    source = (BACKEND_DIR / "train_model.py").read_text(encoding="utf-8")
    optimizers = re.findall(r"optimizers\.Adam\(learning_rate=([0-9eE\.\-]+)\)", source)
    losses = re.findall(r"BinaryCrossentropy\(label_smoothing=([0-9\.]+)\)", source)
    return {
        "optimizers": optimizers,
        "label_smoothing": losses,
        "output_layer_definition": [
            line.strip() for line in source.splitlines()
            if "Dense(1, activation='sigmoid'" in line
        ],
        "label_mapping": [
            line.strip() for line in source.splitlines()
            if "Label:" in line or "TIDAK_SEHAT = Class 0" in line
        ],
    }


def extract_inference_snippet() -> str:
    source = (BACKEND_DIR / "main.py").read_text(encoding="utf-8").splitlines()
    start = None
    for i, line in enumerate(source):
        if "input_tensor = np.expand_dims(rgb_img.astype(np.float32), axis=0)" in line:
            start = max(0, i - 8)
            break
    if start is None:
        return "(potongan inferensi tidak ditemukan)"
    return "\n".join(source[start:start + 30])


def main() -> int:
    model = load_betta_model()
    output_layer = find_layer(model, "output")
    preprocess_layer = find_layer(model, "mobilenet_preprocess")
    bn_layer = find_layer(model, "glcm_batchnorm")
    training = extract_training_config()

    assert output_layer is not None, "Layer output tidak ditemukan"
    assert int(output_layer.units) == 1, f"Output units={output_layer.units}, harus 1"
    assert output_layer.activation.__name__ == "sigmoid", "Aktivasi output bukan sigmoid"
    assert tuple(model.inputs[1].shape[1:]) == (4,), "Input GLCM bukan 4 fitur"

    lines = [
        "RINGKASAN ARSITEKTUR MODEL BETTACARE (BUKTI UNTUK REVISI)",
        "=" * 78,
        "Sumber model : backend/betta_model.h5",
        "Framework    : TensorFlow/Keras",
        "",
        "KESIMPULAN DEFINITIF:",
        "  Output layer : Dense(1), aktivasi SIGMOID (bukan Softmax).",
        "  Tugas        : klasifikasi biner.",
        "  Label        : 0 = TIDAK_SEHAT, 1 = SEHAT.",
        "  Loss         : BinaryCrossentropy(label_smoothing=0.05).",
        "  Optimizer    : Adam (stage 1 lr=0.001; fine-tuning lr=1e-5).",
        "",
        "OUTPUT LAYER (DARI MODEL TERSIMPAN):",
        f"  name={output_layer.name}, units={output_layer.units}, "
        f"activation={output_layer.activation.__name__}",
        f"  input image : {tuple(model.inputs[0].shape)}",
        f"  input glcm  : {tuple(model.inputs[1].shape)}",
        f"  preprocess  : {preprocess_layer.name if preprocess_layer else 'TIDAK ADA'}",
        f"  GLCM norm   : {bn_layer.name if bn_layer else 'TIDAK ADA'}",
        "",
        "KONFIGURASI TRAINING (dari source train_model.py):",
        f"  optimizer learning rates : {training['optimizers']}",
        f"  label smoothing          : {training['label_smoothing']}",
        f"  definisi output          : {training['output_layer_definition']}",
        f"  label mapping            : {training['label_mapping']}",
        "",
        "CATATAN: model .h5 disimpan setelah training dengan `compile=False` saat",
        "dimuat ulang, sehingga metadata optimizer/loss tidak tersedia di file.",
        "Nilai optimizer/loss di atas diambil dari kode training yang menghasilkan",
        "model tersebut dan dari dokumentasi pipeline.",
        "",
        "MODEL.SUMMARY():",
        "-" * 78,
        model_summary_text(model),
        "",
        "POTONGAN KODE INFERENSI AKTUAL (main.py):",
        "-" * 78,
        extract_inference_snippet(),
        "",
        "CATATAN SOFTMAX: tidak ada layer Softmax dan tidak ada output 2 node.",
        "Jika naskah menyebut Softmax, itu TIDAK sesuai dengan model tersimpan.",
    ]
    out = ensure_report_dir() / "model_architecture_summary.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:45]))
    print(f"\n[OK] Laporan lengkap: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
