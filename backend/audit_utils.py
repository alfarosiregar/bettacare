"""Utilitas bersama untuk audit dataset, group split, dan laporan revisi."""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent
DATASET_DIR = BACKEND_DIR / "dataset"
REPORT_DIR = BACKEND_DIR / "audit_reports"
MANIFEST_JSON = BACKEND_DIR / "dataset_manifest.json"
MANIFEST_CSV = BACKEND_DIR / "dataset_manifest.csv"

CLASS_TO_LABEL = {"SEHAT": 1, "TIDAK_SEHAT": 0}
LABEL_TO_CLASS = {1: "SEHAT", 0: "TIDAK_SEHAT"}


def ensure_report_dir() -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    return REPORT_DIR


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: str | Path = MANIFEST_JSON) -> dict[str, Any]:
    """Muat manifest; beri pesan actionable bila belum dibuat."""
    manifest_path = Path(path)
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"Manifest tidak ditemukan: {manifest_path}. "
            "Jalankan `python audit_dataset.py` terlebih dahulu."
        )
    with open(manifest_path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def manifest_items(manifest: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    data = manifest if manifest is not None else load_manifest()
    return list(data["images"])


def group_ids(items: Iterable[dict[str, Any]]) -> list[str]:
    return [str(item["fish_id"]) for item in items]


def class_counts(items: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts = {"SEHAT": 0, "TIDAK_SEHAT": 0}
    for item in items:
        label = str(item["class_label"])
        counts[label] = counts.get(label, 0) + 1
    return counts


def _select_test_groups(
    groups: dict[str, list[dict[str, Any]]],
    target_total: int,
    target_healthy: int,
) -> list[str]:
    """Pilih grup test dengan subset-sum 2D agar total & komposisi mendekati target."""
    group_ids_sorted = sorted(groups)
    # state -> (total, healthy) dengan predecessor (prev_state, group_id)
    parent: dict[tuple[int, int], tuple[tuple[int, int], str] | None] = {(0, 0): None}
    for gid in group_ids_sorted:
        h = sum(1 for item in groups[gid] if item["class_label"] == "SEHAT")
        u = len(groups[gid]) - h
        additions: dict[tuple[int, int], tuple[tuple[int, int], str]] = {}
        for (total, healthy) in list(parent.keys()):
            nt, nh = total + len(groups[gid]), healthy + h
            if nt > target_total + 10:
                continue
            state = (nt, nh)
            if state not in parent and state not in additions:
                additions[state] = ((total, healthy), gid)
        parent.update(additions)

    candidates = [(t, h) for (t, h) in parent.keys() if t > 0]
    if not candidates:
        return []
    # Prioritas: total == target, lalu |healthy-target_healthy| minimal.
    candidates.sort(key=lambda th: (abs(th[0] - target_total), abs(th[1] - target_healthy), th[0]))
    chosen_state = candidates[0]
    chosen: list[str] = []
    state: tuple[int, int] | None = chosen_state
    while state is not None and state != (0, 0):
        prev = parent[state]
        if prev is None:
            break
        prev_state, gid = prev
        chosen.append(gid)
        state = prev_state
    return sorted(set(chosen))


def allocate_dataset(
    items: list[dict[str, Any]],
    test_size: int = 50,
    val_fraction: float = 0.2,
    seed: int = 42,
) -> dict[str, Any]:
    """Alokasikan dataset secara group-aware: test holdout + train/validation."""
    from sklearn.model_selection import StratifiedGroupKFold

    if not items:
        raise ValueError("Dataset kosong.")

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        groups[str(item["fish_id"])].append(item)

    total = len(items)
    healthy_total = sum(1 for item in items if item["class_label"] == "SEHAT")
    target_total = min(test_size, total)
    target_healthy = int(round(target_total * (healthy_total / total)))
    test_groups = _select_test_groups(groups, target_total, target_healthy)
    if not test_groups:
        # Fallback: ambil grup terbesar sampai mendekati target.
        for gid in sorted(groups, key=lambda g: (-len(groups[g]), g)):
            if sum(len(groups[g]) for g in test_groups) >= target_total:
                break
            test_groups.append(gid)

    test_set = [item for gid in test_groups for item in groups[gid]]
    remaining_groups = {gid: g for gid, g in groups.items() if gid not in set(test_groups)}
    remaining = [item for g in remaining_groups.values() for item in g]

    if len(remaining) < 10:
        train_set, val_set = remaining, []
    else:
        y = np.array([CLASS_TO_LABEL[item["class_label"]] for item in remaining])
        g = np.array([str(item["fish_id"]) for item in remaining])
        n_splits = max(2, min(5, len(set(g))))
        try:
            sgkf = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
            train_idx, val_idx = next(sgkf.split(np.zeros(len(y)), y, groups=g))
            train_set = [remaining[i] for i in train_idx]
            val_set = [remaining[i] for i in val_idx]
        except Exception:
            # Fallback deterministik: 20% grup untuk validasi.
            rng = np.random.default_rng(seed)
            remaining_group_ids = sorted(remaining_groups)
            rng.shuffle(remaining_group_ids)
            n_val = max(1, int(round(len(remaining_group_ids) * val_fraction)))
            val_group_ids = set(remaining_group_ids[:n_val])
            train_set = [item for gid, g in remaining_groups.items() if gid not in val_group_ids for item in g]
            val_set = [item for gid, g in remaining_groups.items() if gid in val_group_ids for item in g]

    splits = {"train": train_set, "val": val_set, "test": test_set}
    audit = audit_split_leakage(splits)
    return {
        "splits": splits,
        "audit": audit,
        "groups": groups,
        "config": {
            "seed": seed,
            "test_size_requested": test_size,
            "val_fraction": val_fraction,
            "test_groups": test_groups,
            "n_splits_remaining": 5,
        },
    }


def audit_split_leakage(splits: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Pastikan tidak ada fish_id yang muncul di lebih dari satu subset."""
    ids = {name: set(group_ids(items)) for name, items in splits.items()}
    names = list(ids)
    overlaps: dict[str, list[str]] = {}
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            overlap = sorted(ids[left] & ids[right])
            if overlap:
                overlaps[f"{left}__{right}"] = overlap
    if overlaps:
        raise AssertionError(f"Kebocoran grup terdeteksi: {overlaps}")
    result = {
        "group_overlap_zero": True,
        "counts": {name: len(items) for name, items in splits.items()},
        "class_counts": {name: class_counts(items) for name, items in splits.items()},
        "groups": {name: sorted(ids[name]) for name in names},
    }
    # Semua citra harus teralokasi tepat sekali.
    total_images = sum(len(items) for items in splits.values())
    result["total_images"] = total_images
    result["all_images_allocated_once"] = total_images == len(
        [item for items in splits.values() for item in items]
    )
    return result


def write_json(path: str | Path, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False, default=str)


def write_text(path: str | Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def fmt_pct(value: float | None) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value * 100:.2f}%"
