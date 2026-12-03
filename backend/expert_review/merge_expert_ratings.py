"""Menggabungkan tiga form penilaian pakar buta label."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = PACKAGE_DIR.parent

LABELS = {"SEHAT", "TIDAK_SEHAT"}
ALIASES = {
    "SEHAT": "SEHAT",
    "HEALTHY": "SEHAT",
    "TIDAK_SEHAT": "TIDAK_SEHAT",
    "TIDAKSEHAT": "TIDAK_SEHAT",
    "TIDAK SEHAT": "TIDAK_SEHAT",
    "SAKIT": "TIDAK_SEHAT",
    "UNHEALTHY": "TIDAK_SEHAT",
}


def normalize_label(raw: str) -> str:
    value = " ".join(str(raw or "").strip().upper().replace("_", " ").split())
    canonical = ALIASES.get(value)
    if canonical is None:
        raise ValueError(f"nilai '{raw}' bukan SEHAT / TIDAK_SEHAT")
    return canonical


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Form tidak ditemukan: {path}")
    with open(path, "r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def load_form(path: Path, rater_key: str, expected_ids: set[str]) -> tuple[dict[str, str], dict[str, str]]:
    rows = read_csv(path)
    if not rows:
        raise ValueError(f"{path.name} kosong")
    if "sample_id" not in rows[0]:
        raise ValueError(f"{path.name} tidak memiliki kolom sample_id")
    if rater_key not in rows[0]:
        raise ValueError(f"{path.name} tidak memiliki kolom {rater_key}")

    values: dict[str, str] = {}
    notes: dict[str, str] = {}
    duplicates: list[str] = []
    blank: list[str] = []
    invalid: list[str] = []
    unknown: list[str] = []

    for row in rows:
        sample_id = str(row.get("sample_id", "")).strip()
        if not sample_id:
            continue
        if sample_id in values:
            duplicates.append(sample_id)
            continue
        if sample_id not in expected_ids:
            unknown.append(sample_id)
            continue
        raw = row.get(rater_key, "")
        if not str(raw).strip():
            blank.append(sample_id)
            values[sample_id] = ""
            continue
        try:
            values[sample_id] = normalize_label(raw)
        except ValueError:
            invalid.append(f"{sample_id}={raw}")
            values[sample_id] = ""
        note = str(row.get("catatan", "") or "").strip()
        if note:
            notes[sample_id] = note

    errors = []
    if duplicates:
        errors.append(f"sample_id duplikat: {', '.join(sorted(duplicates)[:10])}")
    if unknown:
        errors.append(f"sample_id tidak dikenal: {', '.join(sorted(unknown)[:10])}")
    if blank:
        errors.append(f"{len(blank)} sel kosong, mis. {', '.join(blank[:10])}")
    if invalid:
        errors.append(f"nilai tidak valid: {', '.join(invalid[:10])}")
    missing = sorted(expected_ids - set(values))
    if missing:
        errors.append(f"{len(missing)} sampel tidak ada di form, mis. {', '.join(missing[:10])}")
    if errors:
        raise ValueError(f"{path.name}: " + "; ".join(errors))
    return values, notes


def main() -> int:
    parser = argparse.ArgumentParser(description="Gabungkan form penilaian 3 pakar")
    parser.add_argument("--rater-1", default=str(PACKAGE_DIR / "forms" / "form_rater_1.csv"))
    parser.add_argument("--rater-2", default=str(PACKAGE_DIR / "forms" / "form_rater_2.csv"))
    parser.add_argument("--rater-3", default=str(PACKAGE_DIR / "forms" / "form_rater_3.csv"))
    parser.add_argument("--mapping", default=str(PACKAGE_DIR / "private" / "mapping.csv"))
    parser.add_argument("--template", default=str(BACKEND_DIR / "expert_ratings.json"))
    parser.add_argument("--output", default=str(BACKEND_DIR / "expert_ratings_filled.json"))
    args = parser.parse_args()

    with open(args.template, "r", encoding="utf-8") as handle:
        template = json.load(handle)
    template_rows = template.get("ratings", [])
    if not template_rows:
        print("[ERROR] Template tidak memiliki array ratings.", file=sys.stderr)
        return 2

    mapping_rows = read_csv(Path(args.mapping))
    by_original = {row["original_filename"]: row for row in mapping_rows}
    if len(by_original) != len(mapping_rows):
        print("[ERROR] Mapping memiliki original_filename duplikat.", file=sys.stderr)
        return 2

    expected_ids = {row["sample_id"] for row in mapping_rows}
    form_paths = {
        "rater_1": Path(args.rater_1),
        "rater_2": Path(args.rater_2),
        "rater_3": Path(args.rater_3),
    }

    rater_values: dict[str, dict[str, str]] = {}
    rater_notes: dict[str, dict[str, str]] = {}
    try:
        for rater_key, path in form_paths.items():
            values, notes = load_form(path, rater_key, expected_ids)
            rater_values[rater_key] = values
            rater_notes[rater_key] = notes
    except (FileNotFoundError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    merged_rows = []
    missing_template = []
    for row in template_rows:
        sample_id = row["sample_id"]
        mapped = by_original.get(sample_id)
        if mapped is None:
            missing_template.append(sample_id)
            continue
        neutral_id = mapped["sample_id"]
        merged = dict(row)
        for rater_key in form_paths:
            merged[rater_key] = rater_values[rater_key][neutral_id]
        notes = {
            rater_key: rater_notes[rater_key][neutral_id]
            for rater_key in form_paths
            if neutral_id in rater_notes[rater_key]
        }
        merged["review_notes"] = notes
        merged_rows.append(merged)

    if missing_template:
        print(
            f"[ERROR] {len(missing_template)} sampel template tidak ada di mapping: "
            f"{', '.join(missing_template[:10])}",
            file=sys.stderr,
        )
        return 2

    placeholders = [
        rater.get("id", "?")
        for rater in template.get("raters", [])
        if "ISI:" in str(rater.get("competence", "")) or rater.get("name", "").startswith("Pakar ")
    ]
    if placeholders:
        print(
            "[WARN] Metadata pakar masih placeholder "
            f"({', '.join(placeholders)}). Lengkapi nama/kompetensi sebelum lampirkan.",
            file=sys.stderr,
        )

    payload = {
        key: value
        for key, value in template.items()
        if key not in {"ratings", "status"}
    }
    payload.update(
        {
            "status": "SIAP_DIHITUNG",
            "merged_at": datetime.now(timezone.utc).isoformat(),
            "n_samples": len(merged_rows),
            "source_forms": {key: str(path) for key, path in form_paths.items()},
            "blind_mapping": args.mapping,
            "ratings": merged_rows,
        }
    )
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    unanimous = 0
    for row in merged_rows:
        if len({row[key] for key in form_paths}) == 1:
            unanimous += 1
    print(f"[OK] {len(merged_rows)} sampel digabung -> {output_path}")
    print(f"     Preview kesepakatan penuh: {unanimous}/{len(merged_rows)} "
          f"({unanimous / len(merged_rows) * 100:.1f}%)")
    print("     Ini belum Kappa. Hitung dengan:")
    print(f"       ../.venv/bin/python calculate_kappa.py --ratings {output_path} "
          "--output audit_reports/inter_rater_reliability_real.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
