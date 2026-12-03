"""Membuat paket penilaian pakar buta label untuk BettaCare."""
from __future__ import annotations

import argparse
import csv
import random
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from audit_utils import load_manifest, manifest_items  # noqa: E402

PACKAGE_DIR = Path(__file__).resolve().parent
FORM_KEYS = ("rater_1", "rater_2", "rater_3")


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig agar nyaman dibuka di Excel tanpa merusak karakter Indonesia.
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def export_photo(source: Path, target: Path, max_size: int) -> None:
    """Konversi ke JPEG RGB, resize opsional, dan hapus metadata."""
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode != "RGB":
            image = image.convert("RGB")
        if max_size > 0 and max(image.size) > max_size:
            image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        image.save(
            target,
            format="JPEG",
            quality=92,
            optimize=True,
            progressive=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Siapkan paket penilaian pakar buta label")
    parser.add_argument("--output-dir", default=str(PACKAGE_DIR), help="Folder paket")
    parser.add_argument("--seed", type=int, default=42, help="Seed pengacakan nama netral")
    parser.add_argument(
        "--max-size",
        type=int,
        default=1600,
        help="Sisi terpanjang foto (px). 0 = pertahankan resolusi asli.",
    )
    parser.add_argument("--force", action="store_true", help="Timpa paket yang sudah ada")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    photos_dir = output_dir / "photos"
    forms_dir = output_dir / "forms"
    private_dir = output_dir / "private"

    generated = [photos_dir, forms_dir, private_dir]
    if any(path.exists() and any(path.iterdir()) for path in generated) and not args.force:
        print("[ERROR] Paket sudah ada. Gunakan --force untuk membuat ulang.", file=sys.stderr)
        return 2

    for path in generated:
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(parents=True, exist_ok=True)

    register_heif_opener()
    items = manifest_items(load_manifest())
    if not items:
        print("[ERROR] Manifest kosong. Jalankan audit_dataset.py dulu.", file=sys.stderr)
        return 2

    # Acak sekali; urutan ini yang menentukan S001..S226.
    ordered = sorted(items, key=lambda item: (item["filename"], item["class_label"]))
    random.Random(args.seed).shuffle(ordered)

    width = max(3, len(str(len(ordered))))
    mapping_rows: list[dict] = []
    print(f"Membuat {len(ordered)} foto netral (max_size={args.max_size})...")

    for index, item in enumerate(ordered, start=1):
        sample_id = f"S{index:0{width}d}"
        source = Path(item["file"])
        if not source.exists():
            print(f"[ERROR] Foto tidak ditemukan: {source}", file=sys.stderr)
            return 2
        target = photos_dir / f"{sample_id}.jpg"
        export_photo(source, target, args.max_size)
        mapping_rows.append(
            {
                "sample_id": sample_id,
                "photo_file": f"photos/{sample_id}.jpg",
                "original_relative_path": item["relative_path"],
                "original_filename": item["filename"],
                "class_label": item["class_label"],
                "fish_id": item["fish_id"],
            }
        )
        if index % 25 == 0 or index == len(ordered):
            print(f"  {index}/{len(ordered)}")

    mapping_rows.sort(key=lambda row: row["sample_id"])
    write_csv(
        private_dir / "mapping.csv",
        [
            "sample_id",
            "photo_file",
            "original_relative_path",
            "original_filename",
            "class_label",
            "fish_id",
        ],
        mapping_rows,
    )

    for rater_key in FORM_KEYS:
        rows = [
            {
                "sample_id": row["sample_id"],
                "photo_file": row["photo_file"],
                rater_key: "",
                "catatan": "",
            }
            for row in mapping_rows
        ]
        write_csv(
            forms_dir / f"form_{rater_key}.csv",
            ["sample_id", "photo_file", rater_key, "catatan"],
            rows,
        )

    print("\n[OK] Paket siap:")
    print(f"  Foto      : {photos_dir} ({len(mapping_rows)} file)")
    print(f"  Form      : {forms_dir}/form_rater_1.csv .. form_rater_3.csv")
    print(f"  Mapping   : {private_dir}/mapping.csv  <-- JANGAN dibagikan")
    print("\nLangkah berikutnya:")
    print("  1. Bagikan folder photos/ + satu form ke masing-masing pakar.")
    print("  2. Pakar mengisi kolom rater masing-masing (SEHAT / TIDAK_SEHAT).")
    print("  3. Setelah ketiganya selesai: python expert_review/merge_expert_ratings.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
