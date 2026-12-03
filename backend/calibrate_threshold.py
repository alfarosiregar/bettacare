"""Kalibrasi ambang keputusan SEHAT (HEALTH_THRESHOLD).

Ambang 0.88 sebelumnya dipakai tanpa dasar empiris: pada test group-aware angka
itu menurunkan akurasi menjadi 66% dan presisi TIDAK_SEHAT menjadi 39.29%.
Script ini memilih ambang dari data validation (bukan test), lalu melaporkan
konsekuensinya pada test agar tidak terjadi optimisme seleksi.

Aturan pemilihan: Youden's J = recall(TIDAK_SEHAT) + specificity(TIDAK_SEHAT) - 1
pada validation (identik dengan balanced accuracy untuk klasifikasi biner).
Tie-break ke ambang lebih tinggi. Hasil ditulis ke
backend/decision_threshold.json dan dipakai otomatis oleh main.py (kecuali
HEALTH_THRESHOLD di-set via env untuk eksperimen).

CATATAN PENTING: pada dataset ini validation sangat kecil (37 citra / 10
sakit) dan model group-aware tidak punya daya pisah yang stabil (AUC test
~0.48). Ambang hasil kalibrasi adalah kompromi operasional, BUKAN bukti
model dapat membedakan ikan sehat/sakit pada individu baru.

Output:
  backend/audit_reports/threshold_calibration.txt
  backend/audit_reports/threshold_calibration.json
  backend/decision_threshold.json
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np

from audit_utils import BACKEND_DIR, allocate_dataset, ensure_report_dir, load_manifest, manifest_items
from model_utils import load_betta_model, load_image_bgr, predict_raw_healthy

DECISION_PATH = BACKEND_DIR / "decision_threshold.json"
GRID = np.round(np.arange(0.05, 0.96, 0.01), 2)
COMPARISON = [0.50, 0.80, 0.88]


def collect_probs(items: list[dict], model) -> tuple[np.ndarray, np.ndarray]:
    probs, labels = [], []
    for i, item in enumerate(items, start=1):
        image = load_image_bgr(item["file"])
        prob_healthy, _ = predict_raw_healthy(model, image)
        probs.append(prob_healthy)
        labels.append(1 if item["class_label"] == "SEHAT" else 0)
        if i % 25 == 0 or i == len(items):
            print(f"  inferensi {i}/{len(items)}")
    return np.array(probs, dtype=float), np.array(labels, dtype=int)


def metrics(labels: np.ndarray, probs: np.ndarray, threshold: float) -> dict:
    """Label 1=SEHAT, 0=TIDAK_SEHAT. Positif penyakit = TIDAK_SEHAT."""
    pred_healthy = probs >= threshold
    actual_healthy = labels == 1
    tp_sick = int(np.sum(~actual_healthy & ~pred_healthy))
    fn_sick = int(np.sum(~actual_healthy & pred_healthy))
    fp_sick = int(np.sum(actual_healthy & ~pred_healthy))
    tn_sick = int(np.sum(actual_healthy & pred_healthy))
    recall = tp_sick / (tp_sick + fn_sick) if (tp_sick + fn_sick) else float("nan")
    specificity = tn_sick / (tn_sick + fp_sick) if (tn_sick + fp_sick) else float("nan")
    precision = tp_sick / (tp_sick + fp_sick) if (tp_sick + fp_sick) else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) else 0.0
    )
    accuracy = (tp_sick + tn_sick) / len(labels) if len(labels) else float("nan")
    return {
        "threshold": float(threshold),
        "accuracy": float(accuracy),
        "recall_sick": float(recall),
        "specificity_sick": float(specificity),
        "precision_sick": float(precision),
        "f1_sick": float(f1),
        "confusion": {"TP_sick": tp_sick, "FN_sick": fn_sick, "FP_sick": fp_sick, "TN_sick": tn_sick},
        "youden_j": float(recall + specificity - 1) if not (np.isnan(recall) or np.isnan(specificity)) else float("nan"),
    }


def choose_threshold(labels: np.ndarray, probs: np.ndarray) -> tuple[float, dict]:
    """Pilih ambang yang memaksimalkan Youden's J pada validation."""
    scored = [(t, metrics(labels, probs, t)) for t in GRID]
    valid = [(t, m) for t, m in scored if not np.isnan(m["youden_j"])]
    if not valid:
        return 0.50, metrics(labels, probs, 0.50)
    # Maksimalkan Youden's J; tie-break ke ambang yang lebih tinggi (lebih
    # konservatif terhadap false positive).
    best_t, best_m = max(valid, key=lambda item: (item[1]["youden_j"], item[0]))
    return float(best_t), best_m


def pct(value: float) -> str:
    return "n/a" if value is None or np.isnan(value) else f"{value * 100:.2f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description="Kalibrasi HEALTH_THRESHOLD BettaCare")
    parser.add_argument("--test-size", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--dry-run", action="store_true", help="Jangan tulis decision_threshold.json")
    args = parser.parse_args()

    items = manifest_items(load_manifest())
    allocation = allocate_dataset(items, test_size=args.test_size, seed=args.seed)
    splits = allocation["splits"]
    assert allocation["audit"]["group_overlap_zero"], "Kebocoran grup pada split!"

    model = load_betta_model()
    print(f"Validasi: {len(splits['val'])} citra | Test: {len(splits['test'])} citra")
    val_probs, val_labels = collect_probs(splits["val"], model)
    test_probs, test_labels = collect_probs(splits["test"], model)

    from sklearn.metrics import roc_auc_score

    try:
        val_auc = float(roc_auc_score(val_labels, val_probs))
    except ValueError:
        val_auc = float("nan")
    try:
        test_auc = float(roc_auc_score(test_labels, test_probs))
    except ValueError:
        test_auc = float("nan")

    chosen, val_metric = choose_threshold(val_labels, val_probs)
    val_deployed = metrics(val_labels, val_probs, 0.88)
    test_chosen = metrics(test_labels, test_probs, chosen)
    test_deployed = metrics(test_labels, test_probs, 0.88)

    comparison_thresholds = sorted({chosen, *COMPARISON})
    test_rows = [(t, metrics(test_labels, test_probs, t)) for t in comparison_thresholds]

    lines = [
        "KALIBRASI AMBANG KEPUTUSAN (HEALTH_THRESHOLD)",
        "=" * 78,
        f"Protokol split : group-aware (fish_id), seed={args.seed}, test={args.test_size}",
        f"Validasi       : {len(splits['val'])} citra "
        f"({int((val_labels == 1).sum())} SEHAT, {int((val_labels == 0).sum())} TIDAK_SEHAT)",
        f"Test           : {len(splits['test'])} citra "
        f"({int((test_labels == 1).sum())} SEHAT, {int((test_labels == 0).sum())} TIDAK_SEHAT)",
        "Model          : backend/betta_model.h5",
        f"AUC-ROC        : validation={val_auc:.3f}, test={test_auc:.3f} "
        "(0.5 = tanpa daya pisah)",
        "",
        "ATURAN PEMILIHAN:",
        "  Ambang dipilih HANYA dari validation dengan memaksimalkan Youden's J",
        "  = recall(TIDAK_SEHAT) + specificity(TIDAK_SEHAT) - 1; tie-break ambang",
        "  lebih tinggi. Test hanya melaporkan dampaknya, tidak dipakai memilih.",
        "",
        "HASIL VALIDATION:",
        f"  Ambang terpilih        : {chosen:.2f} (J={val_metric['youden_j']:.4f})",
        f"  Recall TIDAK_SEHAT     : {pct(val_metric['recall_sick'])}",
        f"  Specificity TIDAK      : {pct(val_metric['specificity_sick'])}",
        f"  Akurasi                : {pct(val_metric['accuracy'])}",
        f"  Pembanding 0.88        : J={val_deployed['youden_j']:.4f}, "
        f"recall={pct(val_deployed['recall_sick'])}, specificity={pct(val_deployed['specificity_sick'])}",
        "",
        "DAMPAK PADA TEST GROUP-AWARE (50 citra):",
        f"  Ambang terpilih {chosen:.2f} : akurasi={pct(test_chosen['accuracy'])}, "
        f"recall TIDAK={pct(test_chosen['recall_sick'])}, "
        f"precision TIDAK={pct(test_chosen['precision_sick'])}, "
        f"specificity={pct(test_chosen['specificity_sick'])}, F1 TIDAK={pct(test_chosen['f1_sick'])}",
        f"  Ambang lama 0.88       : akurasi={pct(test_deployed['accuracy'])}, "
        f"recall TIDAK={pct(test_deployed['recall_sick'])}, "
        f"precision TIDAK={pct(test_deployed['precision_sick'])}, "
        f"specificity={pct(test_deployed['specificity_sick'])}, F1 TIDAK={pct(test_deployed['f1_sick'])}",
        "",
        "TABEL PERBANDINGAN PADA TEST:",
        "| Threshold | Accuracy | Recall TIDAK | Precision TIDAK | Specificity TIDAK | F1 TIDAK |",
        "|---|---|---|---|---|---|",
    ]
    for threshold, metric in test_rows:
        marker = " (terpilih)" if abs(threshold - chosen) < 1e-9 else ""
        lines.append(
            f"| {threshold:.2f}{marker} | {pct(metric['accuracy'])} | {pct(metric['recall_sick'])} | "
            f"{pct(metric['precision_sick'])} | {pct(metric['specificity_sick'])} | {pct(metric['f1_sick'])} |"
        )
    lines += [
        "",
        "CONFUSION MATRIX PADA AMBANG TERPILIH (positif = TIDAK_SEHAT):",
        f"  TP_sick={test_chosen['confusion']['TP_sick']}, FN_sick={test_chosen['confusion']['FN_sick']}, "
        f"FP_sick={test_chosen['confusion']['FP_sick']}, TN_sick={test_chosen['confusion']['TN_sick']}",
        "",
        "CATATAN:",
        "- Ambang ini dioptimalkan untuk skrining (sensitif terhadap ikan sakit),",
        "  bukan untuk memaksimalkan akurasi mentah.",
        "- Nilai dipakai serving lewat backend/decision_threshold.json; env",
        "  HEALTH_THRESHOLD tetap menimpa bila di-set (mis. untuk eksperimen).",
        "- Kalibrasi diulang setiap model dilatih ulang: python calibrate_threshold.py",
    ]
    report = "\n".join(lines) + "\n"
    out = ensure_report_dir() / "threshold_calibration.txt"
    out.write_text(report, encoding="utf-8")
    with open(ensure_report_dir() / "threshold_calibration.json", "w", encoding="utf-8") as handle:
        json.dump(
            {
                "selected_threshold": chosen,
                "selection_split": "validation",
                "selection_rule": "max Youden's J",
                "validation": val_metric,
                "test": {f"{t:.2f}": m for t, m in test_rows},
                "test_at_previous_threshold_0.88": test_deployed,
                "n_val": len(splits["val"]),
                "n_test": len(splits["test"]),
                "validation_auc": val_auc,
                "test_auc": test_auc,
            },
            handle,
            indent=2,
        )

    if args.dry_run:
        print("[DRY-RUN] decision_threshold.json tidak ditulis.")
    else:
        payload = {
            "health_threshold": chosen,
            "selection_split": "validation",
            "selection_rule": "max Youden's J",
            "validation_youden_j": round(float(val_metric["youden_j"]), 4),
            "validation_recall_sick": round(float(val_metric["recall_sick"]), 4),
            "validation_specificity_sick": round(float(val_metric["specificity_sick"]), 4),
            "test_accuracy": round(float(test_chosen["accuracy"]), 4),
            "test_recall_sick": round(float(test_chosen["recall_sick"]), 4),
            "validation_auc": round(val_auc, 4),
            "test_auc": round(test_auc, 4),
            "n_val": len(splits["val"]),
            "n_test": len(splits["test"]),
            "note": (
                "Dikalibrasi oleh calibrate_threshold.py pada validation group-aware. "
                "Ulangi setelah retrain."
            ),
        }
        with open(DECISION_PATH, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        print(f"[OK] Ambang tersimpan di {DECISION_PATH}: {chosen:.2f}")

    print(report)
    print(f"[OK] Laporan: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
