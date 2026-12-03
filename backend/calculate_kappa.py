"""TASK-DATA-04: Reliabilitas label pakar — Fleiss' Kappa + Cohen's Kappa."""
from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.metrics import cohen_kappa_score

from audit_utils import BACKEND_DIR, REPORT_DIR, ensure_report_dir, write_text

LABELS = ["SEHAT", "TIDAK_SEHAT"]
RATER_KEYS = ["rater_1", "rater_2", "rater_3"]


def _interpret(kappa: float) -> str:
    if kappa < 0:
        return "Poor (lebih buruk dari kebetulan)"
    if kappa <= 0.20:
        return "Slight (0.00-0.20)"
    if kappa <= 0.40:
        return "Fair (0.21-0.40)"
    if kappa <= 0.60:
        return "Moderate (0.41-0.60)"
    if kappa <= 0.80:
        return "Substantial (0.61-0.80)"
    return "Almost Perfect / Very Good (0.81-1.00)"


def fleiss_kappa(ratings: list[list[str]]) -> tuple[float, float, list[float]]:
    """Hitung Fleiss' Kappa untuk kategori nominal dan jumlah rater tetap."""
    n_subjects = len(ratings)
    n_raters = len(ratings[0])
    categories = sorted({label for row in ratings for label in row})
    counts = np.zeros((n_subjects, len(categories)), dtype=float)
    for i, row in enumerate(ratings):
        for j, category in enumerate(categories):
            counts[i, j] = sum(1 for label in row if label == category)

    p_i = ((counts ** 2).sum(axis=1) - n_raters) / (n_raters * (n_raters - 1))
    p_bar = float(p_i.mean())
    p_j = counts.sum(axis=0) / (n_subjects * n_raters)
    p_e = float((p_j ** 2).sum())
    kappa = (p_bar - p_e) / (1 - p_e) if (1 - p_e) != 0 else float("nan")
    return float(kappa), p_bar, [float(x) for x in p_j]


def build_demo_ratings(rows: list[dict], seed: int = 42) -> list[dict]:
    """Simulasi deterministik: label folder + noise 8% per rater."""
    rng = random.Random(seed)
    demo = []
    for row in rows:
        base = row.get("class_label_folder") or "SEHAT"
        new_row = dict(row)
        for key in RATER_KEYS:
            value = base
            if rng.random() < 0.08:
                value = "TIDAK_SEHAT" if base == "SEHAT" else "SEHAT"
            new_row[key] = value
        demo.append(new_row)
    return demo


def main() -> int:
    parser = argparse.ArgumentParser(description="Hitung reliabilitas label 3 pakar")
    parser.add_argument("--ratings", default=str(BACKEND_DIR / "expert_ratings.json"))
    parser.add_argument("--demo", action="store_true", help="Simulasi pipeline (BUKAN data pakar)")
    parser.add_argument("--output", default=str(REPORT_DIR / "inter_rater_reliability.txt"))
    args = parser.parse_args()

    with open(args.ratings, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    rows = payload.get("ratings", [])
    if not rows:
        raise SystemExit("File ratings tidak memiliki array `ratings`.")

    if args.demo:
        rows = build_demo_ratings(rows)

    complete = [
        row for row in rows
        if all(str(row.get(key, "")).strip().upper() in LABELS for key in RATER_KEYS)
    ]
    missing = [row.get("sample_id", "?") for row in rows if row not in complete]

    lines = [
        "RELIABILITAS LABEL ANTAR PAKAR (INTER-RATER RELIABILITY)",
        "=" * 78,
    ]
    if args.demo:
        lines += [
            "STATUS: SIMULASI PIPELINE — BUKAN DATA PAKAR SEBENARNYA",
            "Angka pada laporan ini hanya membuktikan bahwa perhitungan Kappa",
            "berjalan. JANGAN lampirkan sebagai hasil penilaian pakar pada skripsi.",
            "",
        ]
    else:
        lines += [
            "STATUS: DATA PENILAIAN PAKAR",
            f"Sumber: {args.ratings}",
            "",
        ]

    lines += [
        "KRITERIA PENILAIAN (diisi di template):",
        "  SEHAT       : sirip utuh, warna cerah, tidak ada bercak kapas, sisik rapi, aktif.",
        "  TIDAK_SEHAT : sirip robek, bercak putih/kapas, perut membengkak/sisik nanas, bintik putih, lemas.",
        "",
        "PAKAR:",
    ]
    for rater in payload.get("raters", []):
        lines.append(f"  {rater.get('id')}: {rater.get('name')} — {rater.get('competence')}")

    lines += [
        "",
        f"Total sampel pada file : {len(rows)}",
        f"Sampel lengkap 3 rater : {len(complete)}",
        f"Sampel belum lengkap  : {len(missing)}",
    ]
    if missing:
        preview = ", ".join(str(x) for x in missing[:20])
        suffix = " ..." if len(missing) > 20 else ""
        lines += [f"  Contoh yang belum lengkap: {preview}{suffix}"]

    if len(complete) == 0:
        lines += [
            "",
            "HASIL: BELUM DAPAT DIHITUNG.",
            "Isi rater_1/rater_2/rater_3 pada expert_ratings.json (atau file hasil",
            "penilaian pakar), lalu jalankan ulang:",
            "  python calculate_kappa.py --ratings expert_ratings_filled.json",
            "",
            "Untuk memvalidasi pipeline tanpa data pakar, jalankan mode demo:",
            "  python calculate_kappa.py --demo",
        ]
        write_text(args.output, "\n".join(lines) + "\n")
        print("\n".join(lines))
        print(f"[OK] Laporan status: {args.output}")
        return 0

    ratings = [[str(row[key]).strip().upper() for key in RATER_KEYS] for row in complete]
    fleiss, p_bar, p_j = fleiss_kappa(ratings)

    pairwise = {}
    for i in range(len(RATER_KEYS)):
        for j in range(i + 1, len(RATER_KEYS)):
            a = [row[i] for row in ratings]
            b = [row[j] for row in ratings]
            key = f"{RATER_KEYS[i]} vs {RATER_KEYS[j]}"
            pairwise[key] = {
                "cohen_kappa": float(cohen_kappa_score(a, b, labels=LABELS)),
                "agreement": float(np.mean([x == y for x, y in zip(a, b)])),
                "matrix": {
                    "rows": RATER_KEYS[i],
                    "cols": RATER_KEYS[j],
                    "counts": {
                        f"{left}->{right}": sum(1 for x, y in zip(a, b) if x == left and y == right)
                        for left in LABELS for right in LABELS
                    },
                },
            }

    all_three_agree = sum(1 for row in ratings if len(set(row)) == 1)
    pairwise_agreement = float(np.mean([v["agreement"] for v in pairwise.values()]))
    majority = []
    for row in ratings:
        counts = Counter(row)
        majority.append(counts.most_common(1)[0][0])
    folder_labels = [row.get("class_label_folder", "") for row in complete]
    consensus_accuracy = float(np.mean([m == f for m, f in zip(majority, folder_labels)]))

    lines += [
        "",
        "HASIL PERHITUNGAN:",
        f"  Percentage Agreement (ketiga rater sama) : {all_three_agree / len(ratings) * 100:.2f}%",
        f"  Rata-rata agreement pairwise            : {pairwise_agreement * 100:.2f}%",
        f"  Fleiss' Kappa                           : {fleiss:.4f}  ({_interpret(fleiss)})",
        f"  P_bar (observed agreement)              : {p_bar:.4f}",
        f"  Proporsi kategori (p_j)                 : SEHAT={p_j[0]:.4f}, TIDAK_SEHAT={p_j[1]:.4f}",
        f"  Konsensus mayoritas vs label folder     : {consensus_accuracy * 100:.2f}%",
        "",
        "PAIRWISE COHEN'S KAPPA:",
    ]
    for pair, stats in pairwise.items():
        lines.append(
            f"  {pair}: kappa={stats['cohen_kappa']:.4f} "
            f"({_interpret(stats['cohen_kappa'])}), agreement={stats['agreement'] * 100:.2f}%"
        )
        matrix = stats["matrix"]
        lines.append("    confusion (baris vs kolom):")
        for left in LABELS:
            row_counts = [
                matrix["counts"][f"{left}->{right}"] for right in LABELS
            ]
            lines.append(f"      {left:12s}: {row_counts}")

    lines += [
        "",
        "INTERPRETASI (Landis & Koch, 1977):",
        "  <0.00 Poor | 0.00-0.20 Slight | 0.21-0.40 Fair | 0.41-0.60 Moderate",
        "  0.61-0.80 Substantial | 0.81-1.00 Almost Perfect",
        "",
        "CATATAN METODOLOGIS:",
        "- Penilaian harus independen; pakar tidak melihat label folder/konsensus.",
        "- Fleiss' Kappa dipakai karena 3 rater menilai semua sampel yang sama.",
        "- Cohen's Kappa pairwise melengkapi gambaran pasangan rater.",
        "- Bila ada sampel tidak lengkap, sampel tersebut dikeluarkan dari perhitungan",
        "  dan jumlahnya dilaporkan di atas.",
    ]
    if args.demo:
        lines += [
            "",
            "PERINGATAN: laporan ini adalah SIMULASI. Ganti dengan penilaian pakar",
            "sungguhan sebelum dilampirkan pada naskah skripsi.",
        ]

    report = "\n".join(lines) + "\n"
    write_text(args.output, report)
    print(report)
    print(f"[OK] Laporan: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
