"""TASK-DATA-01: Audit manifest metadata citra & ekstraksi EXIF."""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from PIL import Image, ExifTags

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover - HEIC opsional saat audit
    pillow_heif = None

from audit_utils import (
    BACKEND_DIR,
    DATASET_DIR,
    MANIFEST_CSV,
    MANIFEST_JSON,
    ensure_report_dir,
    sha256_file,
    write_json,
)

CLASS_DIRS = {"SEHAT": "SEHAT", "TIDAK_SEHAT": "TIDAK_SEHAT"}
CLASS_PREFIX = {"SEHAT": "H", "TIDAK_SEHAT": "U"}
VALID_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".dng", ".webp"}

EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME_DIGITIZED = 36868
EXIF_DATETIME = 306
EXIF_MAKE = 271
EXIF_MODEL = 272
EXIF_LENS = 42034


def _to_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8", errors="replace").strip("\x00").strip()
        except Exception:
            return repr(value)
    return str(value).strip()


def _parse_exif_datetime(value: str) -> datetime | None:
    text = _to_text(value)
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _filename_number(filename: str) -> int | None:
    match = re.search(r"(\d+)", Path(filename).stem)
    return int(match.group(1)) if match else None


def extract_record(path: Path, class_label: str) -> dict:
    stat = path.stat()
    file_hash = sha256_file(path)
    width = height = None
    make = model = lens = ""
    datetime_original = ""
    exif_available = False
    image_error = ""

    try:
        with Image.open(path) as image:
            width, height = image.size
            exif = image.getexif()
            exif_available = bool(exif)
            if exif:
                make = _to_text(exif.get(EXIF_MAKE))
                model = _to_text(exif.get(EXIF_MODEL))
                lens = _to_text(exif.get(EXIF_LENS))
                datetime_original = _to_text(
                    exif.get(EXIF_DATETIME_ORIGINAL)
                    or exif.get(EXIF_DATETIME_DIGITIZED)
                    or exif.get(EXIF_DATETIME)
                )
    except Exception as exc:  # gambar rusak tetap dicatat, jangan hilang dari manifest
        image_error = f"{type(exc).__name__}: {exc}"

    capture_dt = _parse_exif_datetime(datetime_original)
    if capture_dt is None:
        capture_dt = datetime.fromtimestamp(stat.st_mtime)

    return {
        "file": str(path),
        "relative_path": str(path.relative_to(BACKEND_DIR)),
        "filename": path.name,
        "class_label": class_label,
        "label_int": 1 if class_label == "SEHAT" else 0,
        "file_hash": file_hash,
        "format": path.suffix.lower().lstrip(".").upper(),
        "width": width,
        "height": height,
        "make": make,
        "model": model,
        "lens": lens,
        "datetime_original": datetime_original,
        "capture_datetime_iso": capture_dt.isoformat(),
        "capture_datetime_source": "exif" if datetime_original else "file_mtime",
        "file_size_bytes": stat.st_size,
        "file_mtime_iso": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        "exif_available": exif_available,
        "filename_number": _filename_number(path.name),
        "image_read_error": image_error,
    }


def assign_session_ids(records: list[dict], session_gap_seconds: int, filename_gap: int) -> None:
    """Beri fish_id/session_id proxy per kelas berdasarkan waktu + urutan nama."""
    by_class: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        by_class[record["class_label"]].append(record)

    for class_label, rows in by_class.items():
        rows.sort(key=lambda r: (r["capture_datetime_iso"], r["filename"]))
        prefix = CLASS_PREFIX[class_label]
        session_number = 0
        previous = None
        for record in rows:
            current_dt = datetime.fromisoformat(record["capture_datetime_iso"])
            current_num = record["filename_number"]
            new_session = previous is None
            if previous is not None:
                prev_dt = datetime.fromisoformat(previous["capture_datetime_iso"])
                prev_num = previous["filename_number"]
                time_gap = abs((current_dt - prev_dt).total_seconds())
                num_gap = abs(current_num - prev_num) if (current_num is not None and prev_num is not None) else 0
                if time_gap > session_gap_seconds or num_gap > filename_gap:
                    new_session = True
            if new_session:
                session_number += 1
            record["session_id"] = f"SES_{prefix}_{session_number:03d}"
            record["fish_id"] = f"FISH_{prefix}_{session_number:03d}"
            record["fish_id_method"] = "exif_capture_session_proxy"
            previous = record


def build_summary(records: list[dict], config: dict) -> dict:
    per_class = Counter(r["class_label"] for r in records)
    per_fish = Counter(r["fish_id"] for r in records)
    per_format = Counter(r["format"] for r in records)
    per_camera = Counter(f"{r['make']} {r['model']}".strip() or "TIDAK_TERDETEKSI" for r in records)
    hashes = Counter(r["file_hash"] for r in records)
    duplicates = sum(count - 1 for count in hashes.values() if count > 1)
    dates = sorted(r["capture_datetime_iso"] for r in records if r["capture_datetime_iso"])
    photos_per_fish = sorted(per_fish.values())
    return {
        "total_images": len(records),
        "per_class": dict(per_class),
        "unique_fish_ids": len(per_fish),
        "unique_fish_ids_per_class": {
            cls: len({r["fish_id"] for r in records if r["class_label"] == cls})
            for cls in CLASS_DIRS
        },
        "photos_per_fish": {
            "min": min(photos_per_fish) if photos_per_fish else 0,
            "max": max(photos_per_fish) if photos_per_fish else 0,
            "mean": round(sum(photos_per_fish) / len(photos_per_fish), 2) if photos_per_fish else 0,
            "distribution": dict(sorted(Counter(photos_per_fish).items())),
        },
        "formats": dict(per_format),
        "cameras": dict(per_camera),
        "duplicate_hash_extra_files": duplicates,
        "duplicate_hashes": {h: c for h, c in hashes.items() if c > 1},
        "capture_date_range": {
            "first": dates[0] if dates else None,
            "last": dates[-1] if dates else None,
        },
        "exif_datetime_available": sum(1 for r in records if r["capture_datetime_source"] == "exif"),
        "image_read_errors": sum(1 for r in records if r["image_read_error"]),
        "config": config,
        "method_note": (
            "fish_id adalah proxy sesi pemotretan berbasis EXIF DateTimeOriginal "
            "dan jarak nomor berkas. Ini BUKAN identitas individu biologis yang "
            "diverifikasi; lihat fish_id_method pada setiap baris."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit manifest dataset BettaCare")
    parser.add_argument("--dataset-dir", default=str(DATASET_DIR))
    parser.add_argument("--session-gap", type=int, default=60, help="Jarak detik untuk memecah sesi (default 60)")
    parser.add_argument("--filename-gap", type=int, default=5, help="Jarak nomor file untuk memecah sesi (default 5)")
    args = parser.parse_args()

    dataset_dir = Path(args.dataset_dir)
    records: list[dict] = []
    for class_label in CLASS_DIRS:
        folder = dataset_dir / class_label
        if not folder.exists():
            print(f"[ERROR] Folder tidak ditemukan: {folder}", file=sys.stderr)
            return 2
        files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VALID_EXT)
        print(f"[INFO] {class_label}: {len(files)} file")
        for path in files:
            records.append(extract_record(path, class_label))

    config = {
        "session_gap_seconds": args.session_gap,
        "filename_gap": args.filename_gap,
        "class_dirs": CLASS_DIRS,
        "valid_extensions": sorted(VALID_EXT),
    }
    assign_session_ids(records, args.session_gap, args.filename_gap)
    records.sort(key=lambda r: (r["class_label"], r["fish_id"], r["capture_datetime_iso"], r["filename"]))
    summary = build_summary(records, config)

    manifest = {
        "schema_version": "1.0",
        "generated_at": datetime.now().isoformat(),
        "summary": summary,
        "images": records,
    }
    write_json(MANIFEST_JSON, manifest)

    fieldnames = [
        "file", "relative_path", "filename", "class_label", "label_int",
        "fish_id", "session_id", "fish_id_method", "file_hash", "format",
        "width", "height", "make", "model", "lens", "datetime_original",
        "capture_datetime_iso", "capture_datetime_source", "file_size_bytes",
        "file_mtime_iso", "exif_available", "filename_number", "image_read_error",
    ]
    with open(MANIFEST_CSV, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            writer.writerow({key: record.get(key, "") for key in fieldnames})

    report_lines = [
        "AUDIT MANIFEST DATASET BETTACARE",
        "=" * 70,
        f"Generated: {manifest['generated_at']}",
        f"Total citra: {summary['total_images']}",
        f"  SEHAT       : {summary['per_class'].get('SEHAT', 0)}",
        f"  TIDAK_SEHAT : {summary['per_class'].get('TIDAK_SEHAT', 0)}",
        f"Proxy individu (fish_id): {summary['unique_fish_ids']}",
        f"  per kelas: {summary['unique_fish_ids_per_class']}",
        f"Foto per fish_id: min={summary['photos_per_fish']['min']}, "
        f"max={summary['photos_per_fish']['max']}, mean={summary['photos_per_fish']['mean']}",
        f"Format: {summary['formats']}",
        f"Kamera: {summary['cameras']}",
        f"Duplikasi hash (file ekstra): {summary['duplicate_hash_extra_files']}",
        f"EXIF datetime tersedia: {summary['exif_datetime_available']}/{len(records)}",
        f"Rentang tanggal: {summary['capture_date_range']['first']} s/d {summary['capture_date_range']['last']}",
        "",
        "CATATAN METODOLOGIS:",
        summary["method_note"],
        "",
        "Rekonsiliasi:",
        "- Jumlah 226 adalah jumlah FOTO, bukan jumlah individu ikan.",
        "- Manifest ini memisahkan jumlah foto, proxy sesi/individu, dan distribusi per kelas.",
        "- Verifikasi identitas biologis individual tetap memerlukan catatan breeding/foto ID.",
    ]
    report_path = ensure_report_dir() / "dataset_manifest_summary.txt"
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    print("\n".join(report_lines))
    print(f"\n[OK] CSV  : {MANIFEST_CSV}")
    print(f"[OK] JSON : {MANIFEST_JSON}")
    print(f"[OK] Ringkasan: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
