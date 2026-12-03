"""TASK-ML-05: Evaluasi komprehensif model BettaCare."""
from __future__ import annotations

import argparse
import glob
import json
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

from audit_utils import (
    BACKEND_DIR,
    allocate_dataset,
    ensure_report_dir,
    load_manifest,
    manifest_items,
)
from model_utils import load_betta_model, load_health_threshold, load_image_bgr, predict_raw_healthy

PORT_DEFAULT = "8001"
BASE_THRESHOLDS = [0.50, 0.80, 0.88, 0.95]


def _threshold_list(deployed: float) -> list[float]:
    return sorted({*BASE_THRESHOLDS, round(deployed, 2)})


def predict_server(path: str, base: str) -> dict:
    boundary = "----bettauitest"
    with open(path, "rb") as handle:
        data = handle.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{path}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        base + "/predict",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read().decode())
    except Exception as exc:
        return {"result": f"ERROR: {exc}", "confidence": 0}


def collect_direct(items: list[dict], model) -> list[dict]:
    rows = []
    for i, item in enumerate(items, start=1):
        image = load_image_bgr(item["file"])
        prob_healthy, inputs = predict_raw_healthy(model, image)
        gray = inputs["gray"]
        brightness = float(gray.mean())
        rows.append(
            {
                "file": item["file"],
                "filename": item["filename"],
                "format": item["format"],
                "fish_id": item["fish_id"],
                "true_label": item["class_label"],
                "prob_healthy": float(prob_healthy),
                "brightness": brightness,
                "width": item.get("width"),
                "height": item.get("height"),
            }
        )
        if i % 10 == 0 or i == len(items):
            print(f"  evaluasi {i}/{len(items)}")
    return rows


def collect_server(paths: list[str], port: str = PORT_DEFAULT) -> list[dict]:
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(base + "/health", timeout=10) as response:
            health = json.loads(response.read().decode())
        print(f"Server OK: {health}")
    except Exception as exc:
        print(f"Server tidak merespons di {base}: {exc}")
        sys.exit(1)

    rows = []
    for path in paths:
        result = predict_server(path, base)
        label = "SEHAT" if "SEHAT" in Path(path).parent.name else "TIDAK_SEHAT"
        raw = result.get("meta", {}).get("raw_prob_healthy")
        if raw is None:
            confidence = float(result.get("confidence") or 0)
            prob = confidence / 100.0 if result.get("result") == "SEHAT" else 1 - confidence / 100.0
        else:
            prob = float(raw) / 100.0
        rows.append(
            {
                "file": path,
                "filename": Path(path).name,
                "format": Path(path).suffix.lstrip(".").upper(),
                "fish_id": "",
                "true_label": label,
                "prob_healthy": float(prob),
                "brightness": float(cv2.imread(path, cv2.IMREAD_GRAYSCALE).mean()),
                "width": None,
                "height": None,
            }
        )
    return rows


def metrics_at(rows: list[dict], threshold: float) -> dict:
    """Metrik dengan disease-positive = TIDAK_SEHAT."""
    tp_sick = fn_sick = fp_healthy = tn_healthy = 0
    false_negatives = []
    false_positives = []
    errors_all = []
    for row in rows:
        actual_sick = row["true_label"] == "TIDAK_SEHAT"
        predicted_sick = row["prob_healthy"] < threshold
        if actual_sick and predicted_sick:
            tp_sick += 1
        elif actual_sick and not predicted_sick:
            fn_sick += 1
            false_negatives.append(row)
            errors_all.append(row)
        elif (not actual_sick) and predicted_sick:
            fp_healthy += 1
            false_positives.append(row)
            errors_all.append(row)
        else:
            tn_healthy += 1
    recall_sick = tp_sick / (tp_sick + fn_sick) if (tp_sick + fn_sick) else float("nan")
    specificity_sick = tn_healthy / (tn_healthy + fp_healthy) if (tn_healthy + fp_healthy) else float("nan")
    precision_sick = tp_sick / (tp_sick + fp_healthy) if (tp_sick + fp_healthy) else 0.0
    f1_sick = (
        2 * precision_sick * recall_sick / (precision_sick + recall_sick)
        if (precision_sick + recall_sick) else 0.0
    )
    precision_healthy = tn_healthy / (tn_healthy + fn_sick) if (tn_healthy + fn_sick) else 0.0
    recall_healthy = tn_healthy / (tn_healthy + fp_healthy) if (tn_healthy + fp_healthy) else float("nan")
    f1_healthy = (
        2 * precision_healthy * recall_healthy / (precision_healthy + recall_healthy)
        if (precision_healthy + recall_healthy) else 0.0
    )
    accuracy = (tp_sick + tn_healthy) / len(rows) if rows else float("nan")
    return {
        "threshold": threshold,
        "confusion_disease_positive": {
            "TP_sick": tp_sick,
            "FN_sick": fn_sick,
            "FP_healthy": fp_healthy,
            "TN_healthy": tn_healthy,
        },
        "accuracy": accuracy,
        "sick": {
            "precision": precision_sick,
            "recall": recall_sick,
            "specificity": specificity_sick,
            "f1": f1_sick,
        },
        "healthy": {
            "precision": precision_healthy,
            "recall": recall_healthy,
            "f1": f1_healthy,
        },
        "false_negatives": false_negatives,
        "false_positives": false_positives,
        "errors_all": errors_all,
    }


def brightness_bin(value: float) -> str:
    """Bin lebih halus supaya kegagalan di pencahayaan tertentu tidak tersembunyi."""
    if value < 90:
        return "sangat gelap (<90)"
    if value < 110:
        return "gelap (90-110)"
    if value < 130:
        return "normal-rendah (110-130)"
    if value < 150:
        return "normal-tinggi (130-150)"
    if value < 180:
        return "terang (150-180)"
    return "sangat terang (>180)"


def breakdown(rows: list[dict], errors: list[dict]) -> dict:
    total_by_format = Counter(row["format"] for row in rows)
    error_by_format = Counter(row["format"] for row in errors)
    total_by_light = Counter(brightness_bin(row["brightness"]) for row in rows)
    error_by_light = Counter(brightness_bin(row["brightness"]) for row in errors)
    return {
        "format": {
            fmt: {"total": total_by_format[fmt], "errors": error_by_format[fmt]}
            for fmt in sorted(total_by_format)
        },
        "brightness": {
            bucket: {"total": total_by_light[bucket], "errors": error_by_light[bucket]}
            for bucket in sorted(total_by_light)
        },
    }


def pct(value: float) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "n/a"
    return f"{value * 100:.2f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluasi komprehensif BettaCare")
    parser.add_argument("--direct", action="store_true", help="Evaluasi langsung dengan model lokal")
    parser.add_argument("--all", action="store_true", help="Evaluasi seluruh 226 citra (in-sample; untuk breakdown format)")
    parser.add_argument("--test-size", type=int, default=50)
    parser.add_argument("--port", default=PORT_DEFAULT)
    args = parser.parse_args()

    # Ambang deployment WAJIB berasal dari hasil kalibrasi. Sebelumnya file ini
    # bisa tidak ada dan evaluasi diam-diam memakai default 0.50, sehingga
    # laporan berbeda dari ambang yang dipakai server. Gagal keras lebih baik.
    decision_path = BACKEND_DIR / "decision_threshold.json"
    if not decision_path.exists():
        print(
            "[ERROR] backend/decision_threshold.json tidak ada. Jalankan "
            "`python calibrate_threshold.py` sebelum evaluasi agar ambang "
            "laporan sama dengan ambang serving."
        )
        return 1

    deployed_threshold = round(load_health_threshold(), 2)
    thresholds = _threshold_list(deployed_threshold)
    provenance_path = BACKEND_DIR / "audit_reports" / "training_provenance.json"
    provenance = None
    if provenance_path.exists():
        try:
            provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            provenance = None
    model_is_group_aware = bool(
        provenance and provenance.get("protocol", "").startswith("group-aware")
    )

    output_suffix = ""
    audit: dict | None = None
    if args.direct:
        manifest = load_manifest()
        items = manifest_items(manifest)
        if args.all:
            test_items = items
            audit = {"group_overlap_zero": True}
            output_suffix = "_all_dataset"
            print(f"Evaluasi SELURUH dataset: {len(test_items)} citra (in-sample)")
        else:
            allocation = allocate_dataset(items, test_size=args.test_size, seed=42)
            test_items = allocation["splits"]["test"]
            audit = allocation["audit"]
            eval_groups = sorted(audit["groups"]["test"])
            # Evaluasi harus memakai split yang SAMA dengan saat training. Bila
            # provenance ada, bandingkan daftar fish_id test secara eksplisit.
            if provenance and provenance.get("test_groups"):
                train_groups = sorted(str(g) for g in provenance["test_groups"])
                if eval_groups != train_groups:
                    only_eval = sorted(set(eval_groups) - set(train_groups))
                    only_train = sorted(set(train_groups) - set(eval_groups))
                    print(
                        "[ERROR] Split evaluasi berbeda dari split training. "
                        f"Hanya di evaluasi: {only_eval}; hanya di training: {only_train}"
                    )
                    return 1
            print(
                f"Test group-aware: {len(test_items)} citra | overlap zero: "
                f"{audit['group_overlap_zero']} | fish_id == provenance"
            )
        model = load_betta_model()
        rows = collect_direct(test_items, model)
        if args.all:
            source_note = (
                "Evaluasi seluruh 226 citra (IN-SAMPLE, bukan test independen). "
                "Gunakan hanya untuk breakdown format/kecerahan; angka performa "
                "utama tetap dari group-aware test split."
            )
        elif model_is_group_aware:
            source_note = (
                "Evaluasi langsung pada group-aware test split. Provenance training "
                "menyatakan model dilatih ulang dengan split group-aware (fish_id); "
                "tidak ada grup ikan yang muncul di lebih dari satu subset, sehingga "
                "angka test ini bebas leakage lintas-foto ikan yang sama."
            )
        else:
            source_note = (
                "Evaluasi langsung pada group-aware test split. Model betta_model.h5 "
                "yang dievaluasi dilatih SEBELUM protokol group split diterapkan; "
                "karena itu sebagian citra test mungkin pernah terlihat saat training. "
                "Jalankan `python train_model.py` untuk retrain group-aware lalu "
                "evaluasi ulang."
            )
    else:
        paths = sorted(
            p for p in glob.glob(str(BACKEND_DIR / "dataset" / "*" / "*"))
            if Path(p).suffix.lower() in {".jpg", ".jpeg", ".png", ".heic", ".dng"}
        )
        rows = collect_server(paths, args.port)
        source_note = "Evaluasi via server /predict pada seluruh file dataset."

    results = {threshold: metrics_at(rows, threshold) for threshold in thresholds}
    primary_threshold = deployed_threshold
    test_groups = (
        sorted(audit["groups"]["test"])
        if args.direct and not args.all and isinstance(audit, dict) and "groups" in audit
        else []
    )
    primary = results[primary_threshold]
    err = primary["false_negatives"]
    bd = breakdown(rows, primary["errors_all"])

    lines = [
        "EVALUASI KOMPREHENSIF MODEL BETTACARE",
        "=" * 78,
        f"Jumlah citra dievaluasi : {len(rows)}",
        f"Distribusi label asli    : {dict(Counter(row['true_label'] for row in rows))}",
        f"Threshold utama         : {primary_threshold:.2f} "
        "(hasil kalibrasi validation, decision_threshold.json)",
        "",
        "DEFINISI KELAS POSITIF: TIDAK_SEHAT (penyakit) — TP_sick, FN_sick, FP_healthy, TN_healthy.",
        "False negative = ikan sakit diprediksi SEHAT (paling berbahaya untuk skrining).",
        "",
        "CONFUSION MATRIX (disease-positive = TIDAK_SEHAT):",
        "                     prediksi TIDAK_SEHAT   prediksi SEHAT",
        f"  aktual TIDAK_SEHAT        {primary['confusion_disease_positive']['TP_sick']:>3}                {primary['confusion_disease_positive']['FN_sick']:>3}",
        f"  aktual SEHAT              {primary['confusion_disease_positive']['FP_healthy']:>3}                {primary['confusion_disease_positive']['TN_healthy']:>3}",
        "",
        f"METRIK PADA THRESHOLD {primary_threshold}:",
        f"  Accuracy                 : {pct(primary['accuracy'])}",
        f"  Kelas TIDAK_SEHAT       : precision={pct(primary['sick']['precision'])}, "
        f"recall={pct(primary['sick']['recall'])}, specificity={pct(primary['sick']['specificity'])}, "
        f"F1={pct(primary['sick']['f1'])}",
        f"  Kelas SEHAT              : precision={pct(primary['healthy']['precision'])}, "
        f"recall={pct(primary['healthy']['recall'])}, F1={pct(primary['healthy']['f1'])}",
        "",
        "PERBANDINGAN THRESHOLD:",
        "| Threshold | Accuracy | Recall TIDAK | Precision TIDAK | Specificity TIDAK | F1 TIDAK | Recall SEHAT |",
        "|---|---|---|---|---|---|---|",
    ]
    for threshold, metric in results.items():
        lines.append(
            f"| {threshold:.2f} | {pct(metric['accuracy'])} | {pct(metric['sick']['recall'])} | "
            f"{pct(metric['sick']['precision'])} | {pct(metric['sick']['specificity'])} | "
            f"{pct(metric['sick']['f1'])} | {pct(metric['healthy']['recall'])} |"
        )

    lines += [
        "",
        f"ERROR BREAKDOWN (threshold utama) — total misklasifikasi: {len(primary['errors_all'])} citra:",
        "  Per format:",
    ]
    for fmt, stats in bd["format"].items():
        lines.append(f"    {fmt}: {stats['errors']} error / {stats['total']} citra")
    lines.append("  Per kecerahan (rata-rata grayscale 224x224):")
    for bucket, stats in bd["brightness"].items():
        lines.append(f"    {bucket}: {stats['errors']} error / {stats['total']} citra")

    lines += [
        "",
        f"FALSE POSITIVE (sehat diprediksi TIDAK SEHAT) — {len(primary['false_positives'])} citra:",
    ]
    if primary["false_positives"]:
        for row in sorted(primary["false_positives"], key=lambda r: r["prob_healthy"]):
            lines.append(
                f"  {row['filename']} | {row['format']} | fish_id={row['fish_id']} | "
                f"prob_healthy={row['prob_healthy']:.4f} | brightness={row['brightness']:.1f}"
            )
    else:
        lines.append("  (tidak ada)")

    lines += [
        "",
        f"FALSE NEGATIVE (sakit diprediksi SEHAT) — {len(err)} citra:",
    ]
    if err:
        for row in sorted(err, key=lambda r: r["prob_healthy"], reverse=True):
            lines.append(
                f"  {row['filename']} | {row['format']} | fish_id={row['fish_id']} | "
                f"prob_healthy={row['prob_healthy']:.4f} | brightness={row['brightness']:.1f}"
            )
    else:
        lines.append("  (tidak ada)")

    lines += [
        "",
        "CATATAN GEJALA DINI:",
        "Dataset tidak memiliki label stadium/gejala dini yang terverifikasi. Daftar",
        "false negative di atas adalah kandidat kegagalan deteksi yang perlu diperiksa",
        "manual; JANGAN labeli sebagai 'gejala dini' tanpa verifikasi pakar.",
        "",
        "CATATAN METODOLOGIS:",
        source_note,
        f"Ambang deployment {primary_threshold:.2f} dibaca dari backend/decision_threshold.json "
        "(dipilih di validation oleh calibrate_threshold.py). Ambang 0.50/0.80/0.88/0.95 "
        "ditampilkan sebagai pembanding.",
        "Metrik specificity TIDAK_SEHAT = proporsi ikan sehat yang benar diprediksi "
        "sehat (true negative rate untuk penyakit).",
    ]

    report = "\n".join(lines) + "\n"
    out = ensure_report_dir() / f"comprehensive_evaluation_report{output_suffix}.txt"
    out.write_text(report, encoding="utf-8")
    with open(ensure_report_dir() / f"comprehensive_evaluation_report{output_suffix}.json", "w", encoding="utf-8") as handle:
        json.dump(
            {
                "n": len(rows),
                "primary_threshold": primary_threshold,
                "results": {
                    str(k): {
                        key: value for key, value in v.items() if key != "false_negatives"
                    }
                    for k, v in results.items()
                },
                "error_breakdown": bd,
                "test_groups": test_groups,
                "false_negative_files": [row["filename"] for row in err],
                "false_positive_files": [row["filename"] for row in primary["false_positives"]],
                "source_note": source_note,
            },
            handle,
            indent=2,
        )
    print(report)
    print(f"[OK] Laporan: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
