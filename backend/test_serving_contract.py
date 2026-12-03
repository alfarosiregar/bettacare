"""Kontrak serving BettaCare — jaga agar kode, ambang, dan klaim UI konsisten.

Masalah yang dicegah:
1. Ambang SEHAT di-hardcode lewat env/docker sehingga berbeda dari hasil
   kalibrasi yang dilaporkan pada audit dan skripsi.
2. Keputusan OOD kembali meloloskan objek apa pun yang terdeteksi sebagai
   "hewan" (FAR tinggi).
3. Endpoint LLM kehilangan metadata non-kausal / disclaimer.
4. UI kembali mengklaim pemrosesan on-device atau diagnosis klinis.

Output: backend/audit_reports/serving_contract.txt
Exit code 0 hanya jika semua pemeriksaan PASS.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from audit_utils import BACKEND_DIR, ensure_report_dir

ROOT_DIR = BACKEND_DIR.parent
APP_SRC = ROOT_DIR / "app" / "src"
DECISION_PATH = BACKEND_DIR / "decision_threshold.json"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def main() -> int:
    checks: list[tuple[str, bool, str]] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        checks.append((label, bool(ok), detail))

    # ── 1. Ambang serving == hasil kalibrasi ────────────────────────────
    decision = json.loads(DECISION_PATH.read_text(encoding="utf-8"))
    calibrated = float(decision["health_threshold"])

    env_override = os.environ.get("HEALTH_THRESHOLD")
    import main  # noqa: PLC0415 - import setelah env dibersihkan/diperiksa

    check(
        "tidak ada override HEALTH_THRESHOLD di environment",
        env_override is None,
        f"HEALTH_THRESHOLD={env_override!r} menimpa hasil kalibrasi",
    )
    check(
        "ambang serving == decision_threshold.json",
        abs(float(main.HEALTH_THRESHOLD) - calibrated) < 1e-9,
        f"serving={main.HEALTH_THRESHOLD}, kalibrasi={calibrated}",
    )
    check(
        "ambang dipilih pada validation (bukan test)",
        decision.get("selection_split") == "validation",
        str(decision.get("selection_split")),
    )

    # ── 2. Arsitektur & label encoding ──────────────────────────────────
    model = main.real_model
    check("model klasifikasi termuat", model is not None)
    if model is not None:
        output = next((l for l in model.layers if l.name == "output"), None)
        check("output layer ada", output is not None)
        if output is not None:
            check(
                "output Dense(1) sigmoid (bukan softmax)",
                int(output.units) == 1 and output.activation.__name__ == "sigmoid",
                f"units={output.units}, activation={output.activation.__name__}",
            )
        check(
            "input GLCM 4 fitur",
            tuple(model.inputs[1].shape[1:]) == (4,),
            str(tuple(model.inputs[1].shape)),
        )
    main_src = read(BACKEND_DIR / "main.py")
    train_src = read(BACKEND_DIR / "train_model.py")
    check(
        "label 0=TIDAK_SEHAT, 1=SEHAT terdokumentasi",
        "TIDAK_SEHAT = Class 0" in train_src and "SEHAT = Class 1" in train_src,
        "cari mapping label pada train_model.py",
    )

    # ── 3. Keputusan OOD hanya cosine similarity ────────────────────────
    check(
        "OOD hanya cosine similarity",
        "passed = bool(sim >= OOD_THRESHOLD)" in main_src
        and "or top_animal" not in main_src
        and '"decision_basis": "cosine_similarity"' in main_src,
        "sinyal hewan tidak boleh menjadi automatic pass",
    )
    check(
        "OOD melaporkan similarity & threshold",
        '"similarity": round(sim, 3)' in main_src and '"threshold": OOD_THRESHOLD' in main_src,
    )

    # ── 4. Disclaimer LLM non-kausal ────────────────────────────────────
    check(
        "disclaimer LLM",
        "LLM_EXPLANATION_TYPE" in main_src
        and '"explanation_type": LLM_EXPLANATION_TYPE' in main_src
        and '"is_causal_xai": False' in main_src
        and '"disclaimer": LLM_DISCLAIMER' in main_src,
        "respons /analyze_features wajib memuat metadata non-kausal",
    )
    check(
        "prompt LLM tidak mengklaim diagnosis pasti",
        "Jangan menyebut hasil ini sebagai diagnosis klinis pasti" in main_src
        and "Gunakan bahasa 'perlu diperiksa'" in main_src,
        "prompt harus memakai bahasa indikasi visual, bukan vonis",
    )
    check(
        "label heatmap GLCM deskriptif (bukan peta penyakit)",
        "Representasi Pola Ko-okurensi Piksel (Tekstur)" in main_src,
    )

    # ── 5. Teks aplikasi: server-side & bukan diagnosis klinis ──────────
    forbidden = [
        "diproses langsung pada memori ponsel",
        "on-device processing",
        "diproses di memori ponsel",
        "analisis lokal",
    ]
    ui_files = [
        APP_SRC / "app" / "privacy.tsx",
        APP_SRC / "app" / "faq.tsx",
        APP_SRC / "app" / "about.tsx",
        APP_SRC / "app" / "result.tsx",
        APP_SRC / "app" / "history-detail.tsx",
    ]
    ui_text = "\n".join(read(path) for path in ui_files).lower()
    found_forbidden = [phrase for phrase in forbidden if phrase in ui_text]
    check(
        "tanpa klaim on-device",
        not found_forbidden,
        f"ditemukan: {found_forbidden}",
    )
    check(
        "privacy & FAQ menyatakan inferensi server-side",
        "server" in read(APP_SRC / "app" / "privacy.tsx").lower()
        and "server fastapi" in read(APP_SRC / "app" / "faq.tsx").lower(),
        "teks harus transparan: foto diunggah ke server",
    )
    check(
        "layar hasil & riwayat memuat disclaimer bukan diagnosis klinis",
        "BUKAN DIAGNOSIS KLINIS" in read(APP_SRC / "app" / "result.tsx")
        and "BUKAN DIAGNOSIS KLINIS" in read(APP_SRC / "app" / "history-detail.tsx"),
    )
    check(
        "UI memisahkan GLCM (fitur model) dan narasi AI generatif",
        "Visualisasi Distribusi Tekstur GLCM" in read(APP_SRC / "components" / "FeatureVisualizations.tsx")
        and "AI Generatif" in read(APP_SRC / "components" / "AnalysisInsights.tsx"),
    )

    passed = all(ok for _, ok, _ in checks)
    lines = [
        "KONTRAK SERVING BETTACARE",
        "=" * 78,
        f"Status: {'PASS' if passed else 'FAIL'}",
        f"Ambang terkalibrasi : {calibrated:.4f}",
        f"Ambang serving      : {main.HEALTH_THRESHOLD:.4f}",
        "",
        "PEMERIKSAAN:",
    ]
    for label, ok, detail in checks:
        suffix = f" — {detail}" if (detail and not ok) else ""
        lines.append(f"  [{'PASS' if ok else 'FAIL'}] {label}{suffix}")
    lines += [
        "",
        "CATATAN:",
        "- Kontrak ini mengikat kode serving (main.py) dengan laporan audit,",
        "  benchmark, dan teks aplikasi. Jalankan setiap kali model/ambang/UI berubah.",
        "- Laporan PASS bukan bukti kualitas model; ia hanya mencegah inkonsistensi",
        "  klaim antara implementasi dan dokumen.",
    ]

    out = ensure_report_dir() / "serving_contract.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n[{'OK' if passed else 'FAIL'}] Laporan: {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
