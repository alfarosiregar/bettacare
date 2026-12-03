"""TASK-API-03: Profiling latensi per komponen pipeline inferensi."""
from __future__ import annotations

import argparse
import json
import os
import platform
import time
from pathlib import Path

import cv2
import numpy as np

from audit_utils import allocate_dataset, ensure_report_dir, load_manifest, manifest_items

STAGES = [
    "decode_ms",
    "resize_ms",
    "glcm_ms",
    "ood_ms",
    "model_ms",
    "visualization_ms",
    "total_ms",
]


def summarize(values: list[float]) -> dict:
    array = np.array(values, dtype=float)
    return {
        "min": float(np.min(array)),
        "max": float(np.max(array)),
        "mean": float(np.mean(array)),
        "median": float(np.median(array)),
        "p95": float(np.percentile(array, 95)),
        "p99": float(np.percentile(array, 99)),
        "std": float(np.std(array)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark latensi pipeline BettaCare")
    parser.add_argument("--n", type=int, default=100)
    args = parser.parse_args()

    import main as serving
    from skimage.feature import graycomatrix, graycoprops

    if serving.real_model is None:
        raise SystemExit("Model tidak tersedia.")

    items = manifest_items(load_manifest())
    allocation = allocate_dataset(items, test_size=50, seed=42)
    # Gunakan campuran test + train agar tidak selalu citra yang sama.
    pool = allocation["splits"]["test"] + allocation["splits"]["train"]
    rng = np.random.default_rng(42)
    indices = rng.choice(len(pool), size=min(args.n, len(pool)), replace=False)
    selected = [pool[int(i)] for i in indices]

    timings = {stage: [] for stage in STAGES}
    print(f"Benchmark {len(selected)} citra...")
    for i, item in enumerate(selected, start=1):
        path = Path(item["file"])
        t0 = time.perf_counter()
        contents = path.read_bytes()
        image = serving._load_image(contents, path.name.lower())
        t1 = time.perf_counter()

        resized = cv2.resize(image, (224, 224))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        t2 = time.perf_counter()

        glcm_matrix = graycomatrix(
            gray, distances=[1], angles=[0], levels=256, symmetric=True, normed=True
        )
        glcm_features = np.array(
            [[
                float(graycoprops(glcm_matrix, "contrast")[0, 0]),
                float(graycoprops(glcm_matrix, "correlation")[0, 0]),
                float(graycoprops(glcm_matrix, "energy")[0, 0]),
                float(graycoprops(glcm_matrix, "homogeneity")[0, 0]),
            ]],
            dtype=np.float32,
        )
        t3 = time.perf_counter()

        serving._compute_ood_info(rgb)
        t4 = time.perf_counter()

        input_tensor = np.expand_dims(rgb.astype(np.float32), axis=0)
        with serving._inference_lock:
            serving.real_model.predict([input_tensor, glcm_features], verbose=0)
        t5 = time.perf_counter()

        serving._render_feature_visualizations(rgb, gray, glcm_matrix)
        t6 = time.perf_counter()

        timings["decode_ms"].append((t1 - t0) * 1000)
        timings["resize_ms"].append((t2 - t1) * 1000)
        timings["glcm_ms"].append((t3 - t2) * 1000)
        timings["ood_ms"].append((t4 - t3) * 1000)
        timings["model_ms"].append((t5 - t4) * 1000)
        timings["visualization_ms"].append((t6 - t5) * 1000)
        timings["total_ms"].append((t6 - t0) * 1000)
        if i % 10 == 0 or i == len(selected):
            print(f"  {i}/{len(selected)}")

    summary = {stage: summarize(values) for stage, values in timings.items()}
    lines = [
        "BENCHMARK LATENSI PIPELINE INFERENSI",
        "=" * 78,
        f"Jumlah request       : {len(selected)}",
        f"Hardware/dev         : {platform.platform()} | {platform.processor()} | CPU={os.cpu_count()}",
        f"Python              : {platform.python_version()}",
        "Catatan: angka ini diukur di mesin pengembangan (CPU), BUKAN VPS produksi.",
        "Untuk angka produksi, jalankan script yang sama di server target.",
        "",
        "STATISTIK PER TAHAP (milidetik):",
        "| Tahap | Min | Mean | Median | P95 | P99 | Max |",
        "|---|---|---|---|---|---|---|",
    ]
    labels = {
        "decode_ms": "Decode & baca file",
        "resize_ms": "Resize + RGB/grayscale",
        "glcm_ms": "GLCM (matriks + 4 fitur)",
        "ood_ms": "OOD (2x MobileNetV2)",
        "model_ms": "Inferensi model hybrid",
        "visualization_ms": "Render visualisasi",
        "total_ms": "TOTAL end-to-end",
    }
    for stage in STAGES:
        s = summary[stage]
        lines.append(
            f"| {labels[stage]} | {s['min']:.1f} | {s['mean']:.1f} | {s['median']:.1f} | "
            f"{s['p95']:.1f} | {s['p99']:.1f} | {s['max']:.1f} |"
        )
    total = summary["total_ms"]
    lines += [
        "",
        f"Latency budget ringkas: median={total['median']:.0f} ms, "
        f"P95={total['p95']:.0f} ms, P99={total['p99']:.0f} ms.",
        "",
        "CATATAN INTERPRETASI:",
        "- OOD memakai DUA forward pass MobileNetV2 (embedding + probabilitas),",
        "  sehingga menjadi kandidat optimasi terbesar.",
        "- Render visualisasi membuat 6 data URI JPEG; ini bagian dari respons",
        "  /predict dan menambah latensi serta ukuran payload.",
        "- Angka ini bukan SLA; untuk deployment gunakan Nginx + worker/thread",
        "  yang memadai dan ukur ulang di VPS.",
        "",
        "REPRODUKSI: python benchmark_latency.py --n 100",
    ]
    report = "\n".join(lines) + "\n"
    out = ensure_report_dir() / "latency_benchmark_report.txt"
    out.write_text(report, encoding="utf-8")
    with open(ensure_report_dir() / "latency_benchmark_report.json", "w", encoding="utf-8") as handle:
        json.dump(
            {
                "n": len(selected),
                "hardware": {
                    "platform": platform.platform(),
                    "processor": platform.processor(),
                    "cpu_count": os.cpu_count(),
                    "python": platform.python_version(),
                },
                "summary_ms": summary,
            },
            handle,
            indent=2,
        )
    print(report)
    print(f"[OK] Laporan: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
