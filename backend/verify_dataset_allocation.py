"""TASK-DATA-03: Rekonsiliasi alokasi dataset 226 citra."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from audit_utils import (
    BACKEND_DIR,
    DATASET_DIR,
    REPORT_DIR,
    allocate_dataset,
    class_counts,
    ensure_report_dir,
    load_manifest,
    manifest_items,
    write_text,
)

TEST_INDEPENDEN = DATASET_DIR / "TEST_INDEPENDEN"


def _hash_index(manifest: dict) -> dict[str, str]:
    return {item["file_hash"]: item["relative_path"] for item in manifest["images"]}


def _check_separate_test_folder(manifest: dict) -> dict | None:
    if not TEST_INDEPENDEN.exists():
        return None
    files = [p for p in TEST_INDEPENDEN.rglob("*") if p.is_file()]
    if not files:
        return None
    from audit_utils import sha256_file
    hashes = {sha256_file(p) for p in files}
    overlap = hashes & set(_hash_index(manifest))
    return {
        "exists": True,
        "file_count": len(files),
        "hash_overlap_count": len(overlap),
        "independent": len(overlap) == 0,
    }


def _ascii_diagram(total: int, test_count: int, train_count: int, val_count: int, healthy: dict, sick: dict) -> str:
    return f"""
DIAGRAM ALOKASI DATASET BETTACARE
=================================

[Total koleksi fisik: {total} citra]
   |-- SEHAT       : {healthy['total']}
   |-- TIDAK_SEHAT : {sick['total']}
   |
   +--> [Test holdout group-aware: {test_count} citra]
   |       |-- SEHAT       : {healthy['test']}
   |       +-- TIDAK_SEHAT : {sick['test']}
   |
   +--> [Sisa untuk train/validation: {train_count + val_count} citra]
           |-- Train      : {train_count} citra (SEHAT {healthy['train']}, TIDAK_SEHAT {sick['train']})
           +-- Validation : {val_count} citra (SEHAT {healthy['val']}, TIDAK_SEHAT {sick['val']})

Rekonsiliasi:
  {test_count} + {train_count} + {val_count} = {test_count + train_count + val_count} = {total}
  Cross-validation (train + validation) = {train_count} + {val_count} = {train_count + val_count} citra.
  Tidak ada fish_id maupun berkas yang lintas subset (diaudit otomatis).

Catatan:
  Angka "50 citra uji independen" pada naskah TIDAK dapat dibuktikan sebagai
  pemotretan terpisah dari isi repo ini. Yang dapat direproduksi adalah
  holdout group-aware dari 226 citra. Jika 50 citra uji berasal dari
  pemotretan terpisah, letakkan di backend/dataset/TEST_INDEPENDEN/ dan
  jalankan ulang script ini.
""".strip()


def _reconciliation_lines(total: int, test_count: int, train_count: int, val_count: int) -> list[str]:
    cv_count = train_count + val_count
    return [
        "REKONSILIASI ANGKA NASKAH (TASK-DATA-03)",
        "-" * 70,
        f"  Total fisik citra              : {total}",
        f"  Holdout test group-aware       : {test_count}",
        f"  Cross-validation (train+val)   : {cv_count} ({train_count} train + {val_count} val)",
        f"  Cek penjumlahan                : {test_count} + {cv_count} = {test_count + cv_count} = {total}",
        "",
        "  Klaim naskah '180 citra CV' + '50 citra uji' = 230 > 226, sehingga",
        f"  TIDAK mungkin bila seluruh 226 citra adalah populasi yang sama. Angka"
        f" yang konsisten dengan isi repo adalah CV = {cv_count} citra dan test = {test_count} citra.",
        "  Klaim '50 citra uji independen' hanya sah bila 50 citra berasal dari",
        "  pemotretan terpisah (total populasi 276 = 226 CV + 50 test). Folder",
        "  backend/dataset/TEST_INDEPENDEN/ tidak ada/kosong, jadi skenario itu",
        "  belum didukung bukti. Gunakan kalimat: '50 citra uji adalah holdout",
        "  group-aware yang dieksklusikan dari 226 citra', bukan 'pemotretan terpisah'.",
        "",
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifikasi alokasi dataset 226 citra")
    parser.add_argument("--test-size", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    manifest = load_manifest()
    items = manifest_items(manifest)
    total = len(items)
    if total != 226:
        print(f"[WARN] Total manifest {total}, bukan 226. Script tetap melanjutkan.")

    separate = _check_separate_test_folder(manifest)
    allocation = allocate_dataset(items, test_size=args.test_size, seed=args.seed)
    splits = allocation["splits"]
    audit = allocation["audit"]

    counts = {name: len(rows) for name, rows in splits.items()}
    cls = {name: class_counts(rows) for name, rows in splits.items()}
    healthy = {name: cls[name]["SEHAT"] for name in counts}
    sick = {name: cls[name]["TIDAK_SEHAT"] for name in counts}
    healthy["total"] = manifest["summary"]["per_class"]["SEHAT"]
    sick["total"] = manifest["summary"]["per_class"]["TIDAK_SEHAT"]

    assert sum(counts.values()) == total, "Alokasi tidak menjumlah ke total citra"
    assert audit["group_overlap_zero"], "Terdapat kebocoran grup"
    assert set(splits) == {"train", "val", "test"}
    allocated_files = [item["file"] for rows in splits.values() for item in rows]
    assert len(allocated_files) == len(set(allocated_files)), "Ada berkas yang teralokasi ganda"
    assert len(allocated_files) == total, "Tidak semua berkas teralokasi tepat sekali"

    diagram = _ascii_diagram(total, counts["test"], counts["train"], counts["val"], healthy, sick)
    report = [
        "VERIFIKASI ALOKASI DATASET",
        "=" * 70,
        f"Manifest     : {BACKEND_DIR / 'dataset_manifest.json'}",
        f"Total citra  : {total}",
        f"Test         : {counts['test']} ({healthy['test']} SEHAT, {sick['test']} TIDAK_SEHAT)",
        f"Train        : {counts['train']} ({healthy['train']} SEHAT, {sick['train']} TIDAK_SEHAT)",
        f"Validation   : {counts['val']} ({healthy['val']} SEHAT, {sick['val']} TIDAK_SEHAT)",
        f"Jumlah       : {counts['test']} + {counts['train']} + {counts['val']} = {sum(counts.values())}",
        f"Group overlap: {audit['group_overlap_zero']} (0%)",
        f"Test groups  : {', '.join(allocation['config']['test_groups'])}",
        "",
        *_reconciliation_lines(total, counts["test"], counts["train"], counts["val"]),
        "Skema test independen terpisah:",
        json.dumps(separate, indent=2, ensure_ascii=False) if separate else
        "Tidak ditemukan folder backend/dataset/TEST_INDEPENDEN/ yang berisi citra.\n"
        "Maka skenario yang dipakai adalah holdout group-aware dari 226 citra.",
        "",
        diagram,
    ]
    report_text = "\n".join(report) + "\n"
    out = ensure_report_dir() / "diagram_alokasi_dataset.txt"
    write_text(out, report_text)
    print(report_text)
    print(f"[OK] Laporan: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
