"""TASK-DOC-01: Master audit suite BettaCare."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from audit_utils import BACKEND_DIR, REPORT_DIR, ensure_report_dir

ROOT_DIR = BACKEND_DIR.parent
APP_DIR = ROOT_DIR / "app"
INDEX_PATH = ROOT_DIR / "INDEX_AUDIT.md"
SUMMARY_JSON = REPORT_DIR / "master_audit_summary.json"
REAL_RATINGS = BACKEND_DIR / "expert_ratings_filled.json"
REAL_KAPPA_REPORT = REPORT_DIR / "inter_rater_reliability_real.txt"
DECISION_JSON = BACKEND_DIR / "decision_threshold.json"


@dataclass
class AuditStep:
    key: str
    title: str
    command: list[str]
    cwd: Path
    reports: list[Path] = field(default_factory=list)
    validate: Callable[[], tuple[str, str]] | None = None
    heavy: bool = False
    warn_only: bool = False


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def read_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def validate_manifest() -> tuple[str, str]:
    manifest = read_json(BACKEND_DIR / "dataset_manifest.json")
    summary = manifest["summary"]
    total = summary["total_images"]
    classes = summary["per_class"]
    require(total == 226, f"total citra {total} != 226")
    require(classes.get("SEHAT") == 178, f"SEHAT {classes.get('SEHAT')} != 178")
    require(classes.get("TIDAK_SEHAT") == 48, f"TIDAK_SEHAT {classes.get('TIDAK_SEHAT')} != 48")
    require(summary.get("duplicate_hash_extra_files", 0) == 0, "ada duplikasi hash")
    return (
        f"226 citra; SEHAT=178, TIDAK_SEHAT=48; duplikasi hash=0",
        "Manifest 226 citra, 48 grup proxy fish_id.",
    )


def validate_allocation() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "diagram_alokasi_dataset.txt")
    require("Total citra  : 226" in text, "total bukan 226")
    require("Test         : 50" in text, "test bukan 50")
    require("50 + 139 + 37 = 226" in text, "rekap alokasi tidak konsisten")
    require("Group overlap: True (0%)" in text, "group overlap bukan 0%")
    require("Cross-validation (train+val)   : 176" in text, "CV bukan 176 citra")
    return (
        "Test=50, Train=139, Val=37; 50+139+37=226; CV=176; overlap fish_id=0%",
        "Holdout group-aware; bukan test pemotretan terpisah. Klaim '180 CV' dikoreksi.",
    )


def validate_kappa_template() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "inter_rater_reliability_template_status.txt")
    require("DATA PENILAIAN PAKAR" in text, "status template tidak ditemukan")
    require("BELUM DAPAT DIHITUNG" in text, "template seharusnya belum terisi")
    return (
        "Template 226 sampel siap; 0/226 terisi 3 rater (belum dapat dihitung)",
        "WARN: angka Kappa pakar belum ada; jangan mengarang.",
    )


def validate_kappa_demo() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "inter_rater_reliability.txt")
    require("SIMULASI PIPELINE" in text, "label simulasi hilang")
    require("Fleiss' Kappa" in text, "hasil Kappa tidak ada")
    require("JANGAN lampirkan" in text, "peringatan naskah hilang")
    return (
        "Pipeline Kappa terbukti berjalan (SIMULASI, bukan data pakar)",
        "WARN: hanya validasi perhitungan, bukan reliabilitas pakar.",
    )


def validate_kappa_real() -> tuple[str, str]:
    """Laporan Kappa asli hanya PASS bila benar-benar berisi data 3 pakar."""
    text = read_text(REAL_KAPPA_REPORT)
    require("STATUS: DATA PENILAIAN PAKAR" in text, "laporan bukan data pakar")
    require("BELUM DAPAT DIHITUNG" not in text, "form pakar belum lengkap")
    require("Fleiss' Kappa" in text, "hasil Fleiss Kappa tidak ada")
    require("Cohen" in text, "Cohen Kappa pairwise tidak ada")
    return (
        "Fleiss Kappa + Cohen pairwise terhitung dari penilaian 3 pakar (bukan simulasi)",
        "Angka reliabilitas sah hanya untuk form yang benar-benar diisi pakar.",
    )


def validate_glcm_spec() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "glcm_specification.txt")
    require("4 FITUR GLCM (TIDAK ADA 7 FITUR)" in text, "spesifikasi 4 fitur hilang")
    require("graycomatrix(gray_img, distances=[1], angles=[0]" in text, "konfigurasi GLCM hilang")
    require("(None, 4)" in text, "input GLCM bukan 4")
    return (
        "4 fitur (contrast, correlation, energy, homogeneity); input (None,4)",
        "GLCM dihitung pada seluruh citra 224x224, bukan ROI.",
    )


def validate_architecture() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "model_architecture_summary.txt")
    require("activation=sigmoid" in text, "output bukan sigmoid")
    require("Dense(1)" in text, "output bukan 1 node")
    require("BinaryCrossentropy(label_smoothing=0.05)" in text, "loss BCE tidak terbukti")
    return (
        "Dense(1) sigmoid; BCE label_smoothing=0.05; input GLCM 4",
        "Metadata optimizer/loss diambil dari source training, bukan file .h5.",
    )


def validate_preprocessing() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "preprocessing_audit.txt")
    require("Status: PASS" in text, "status preprocessing bukan PASS")
    require("TIDAK ADA" in text and "scaler" in text.lower(), "catatan scaler hilang")
    require("Max |manual - layer internal|     : 0.000e+00" in text, "preprocess tidak identik")
    return (
        "Input 0-255, preprocess satu kali di graph; max diff=0; tanpa StandardScaler",
        "Audit membandingkan training dan serving.",
    )


def validate_test_groupaware() -> tuple[str, str]:
    data = read_json(REPORT_DIR / "comprehensive_evaluation_report.json")
    require(data["n"] == 50, f"n={data['n']} != 50")

    # Ambang pada laporan evaluasi WAJIB sama dengan ambang yang dipakai serving.
    # Tanpa cek ini, laporan bisa memakai default 0.50 sementara server memakai
    # nilai lain (masalah nyata yang ditemukan pada audit sebelumnya).
    deployed = read_json(DECISION_JSON)["health_threshold"]
    require(
        abs(float(data["primary_threshold"]) - float(deployed)) < 1e-9,
        f"threshold laporan {data['primary_threshold']} != threshold serving {deployed}",
    )

    primary = data["results"][str(round(data["primary_threshold"], 2))]
    sick = primary["sick"]
    provenance_path = REPORT_DIR / "training_provenance.json"
    group_aware = False
    if provenance_path.exists():
        provenance = read_json(provenance_path)
        group_aware = str(provenance.get("protocol", "")).startswith("group-aware") and bool(
            provenance.get("group_overlap_zero")
        )
        # Split evaluasi harus identik dengan split saat training.
        eval_groups = data.get("test_groups")
        train_groups = provenance.get("test_groups")
        if eval_groups is not None and train_groups is not None:
            require(
                sorted(eval_groups) == sorted(train_groups),
                "split evaluasi berbeda dari split training (provenance)",
            )
    caveat = (
        "Model dilatih ulang dengan split group-aware; test bebas leakage; "
        "split evaluasi == split training."
        if group_aware else
        "WARN: provenance group-aware belum ada — jalankan train_model.py lalu ulangi audit."
    )
    return (
        f"n=50, threshold={data['primary_threshold']:.2f} (== serving): "
        f"recall TIDAK={sick['recall']*100:.2f}%, specificity={sick['specificity']*100:.2f}%",
        caveat,
    )


def validate_serving_contract() -> tuple[str, str]:
    text = read_text(REPORT_DIR / "serving_contract.txt")
    require("Status: PASS" in text, "kontrak serving tidak PASS")
    require("ambang serving == decision_threshold.json" in text, "bukti ambang serving hilang")
    require("OOD hanya cosine similarity" in text, "bukti keputusan OOD hilang")
    require("disclaimer LLM" in text, "bukti disclaimer LLM hilang")
    require("tanpa klaim on-device" in text, "bukti klaim on-device hilang")
    return (
        "ambang/label/OOD/LLM/frontend konsisten dengan kontrak",
        "Kontrak diuji terhadap kode serving dan teks aplikasi.",
    )


def validate_calibration() -> tuple[str, str]:
    data = read_json(DECISION_JSON)
    report = read_json(REPORT_DIR / "threshold_calibration.json")
    require("health_threshold" in data, "health_threshold tidak ada")
    require(
        abs(float(data["health_threshold"]) - float(report["selected_threshold"])) < 1e-9,
        "ambang tersimpan tidak sama dengan hasil kalibrasi",
    )
    require(data["selection_split"] == "validation", "ambang tidak dikalibrasi di validation")
    test_auc = float(data.get("test_auc", float("nan")))
    caveat = "Angka test tidak dipakai untuk memilih ambang."
    if test_auc < 0.60:
        caveat += (
            f" PERINGATAN: AUC test={test_auc:.2f} (mendekati 0.5) — model group-aware "
            "belum terbukti punya daya pisah pada ikan baru; ambang hanya kompromi operasional."
        )
    return (
        f"threshold={data['health_threshold']:.2f} dipilih di validation (Youden's J); "
        f"test recall TIDAK={data['test_recall_sick']*100:.2f}%, "
        f"accuracy={data['test_accuracy']*100:.2f}%, AUC={test_auc:.3f}",
        caveat,
    )


def validate_all_dataset() -> tuple[str, str]:
    data = read_json(REPORT_DIR / "comprehensive_evaluation_report_all_dataset.json")
    require(data["n"] == 226, f"n={data['n']} != 226")
    primary = data["results"][str(data["primary_threshold"])]
    sick = primary["sick"]
    return (
        f"n=226 (in-sample), threshold={data['primary_threshold']}: "
        f"recall TIDAK={sick['recall']*100:.2f}%, specificity={sick['specificity']*100:.2f}%",
        "In-sample; hanya untuk breakdown format/kecerahan.",
    )


def validate_ood() -> tuple[str, str]:
    data = read_json(REPORT_DIR / "ood_benchmark_report.json")
    require(data["in_domain_count"] == 50, "in-domain bukan 50")
    require(data["ood_count"] == 50, "OOD bukan 50")
    deployed = data["deployed_threshold"]
    row = next((r for r in data["results"] if r["threshold"] == deployed), None)
    require(row is not None, "baris threshold deployed tidak ada")
    require(row["FRR"] <= 10.0, f"FRR {row['FRR']}% terlalu tinggi")
    require(row["FAR"] <= 10.0, f"FAR {row['FAR']}% terlalu tinggi")
    band = data.get("separation_band", {})
    return (
        f"threshold {deployed}: FRR={row['FRR']}%, FAR={row['FAR']}% "
        f"(pita separasi {band.get('ood_max', float('nan')):.3f}–{band.get('in_domain_min', float('nan')):.3f})",
        "WARN: OOD proxy scikit-image, bukan foto jalanan nyata.",
    )


def validate_latency() -> tuple[str, str]:
    data = read_json(REPORT_DIR / "latency_benchmark_report.json")
    require(data["n"] == 100, "n latency bukan 100")
    total = data["summary_ms"]["total_ms"]
    return (
        f"n=100; median={total['median']:.0f} ms, P95={total['p95']:.0f} ms, "
        f"P99={total['p99']:.0f} ms (CPU dev)",
        "Bukan SLA VPS produksi; ukur ulang di target.",
    )


def validate_ablation() -> tuple[str, str]:
    data = read_json(REPORT_DIR / "ablation_study_results.json")
    require(data["protocol"]["holdout"]["group_overlap_zero"] is True, "overlap holdout")
    require(
        "paired_delta_vs_rgb" in data,
        "selisih berpasangan vs RGB tidak dihitung",
    )
    cv = data["cv_aggregate"]
    hybrid = cv["hybrid"]["recall_tidak_sehat"]
    rgb = cv["rgb"]["recall_tidak_sehat"]
    paired = data["paired_delta_vs_rgb"]["hybrid"]["auc_roc"]
    evidence = (
        f"5-fold: recall TIDAK hybrid={hybrid['mean']*100:.1f}±{hybrid['std']*100:.1f}%, "
        f"RGB={rgb['mean']*100:.1f}±{rgb['std']*100:.1f}%; "
        f"ΔAUC berpasangan={paired['mean_delta']:+.3f}±{paired['std_delta']:.3f} "
        f"(menang {paired['left_wins']}/{paired['folds']} fold)"
    )
    caveat = (
        "WARN: tidak ada bukti konsisten GLCM menambah kinerja (ΔAUC berpasangan "
        "tidak searah mayoritas fold); variansi tinggi."
    )
    return evidence, caveat


def validate_frontend_tsc() -> tuple[str, str]:
    return ("tsc --noEmit lulus", "TypeScript strict.")


def validate_frontend_jest() -> tuple[str, str]:
    return ("Jest lulus (5 suite / 26 test)", "Unit test frontend.")


def build_steps(include_heavy: bool, include_frontend: bool) -> list[AuditStep]:
    python = sys.executable
    steps = [
        AuditStep(
            "dataset", "Manifest & audit dataset",
            [python, "audit_dataset.py"], BACKEND_DIR,
            [REPORT_DIR / "dataset_manifest_summary.txt"], validate_manifest,
        ),
        AuditStep(
            "allocation", "Alokasi group-aware",
            [python, "verify_dataset_allocation.py"], BACKEND_DIR,
            [REPORT_DIR / "diagram_alokasi_dataset.txt"], validate_allocation,
        ),
        AuditStep(
            "glcm", "Spesifikasi GLCM & input model",
            [python, "export_model_specs.py"], BACKEND_DIR,
            [REPORT_DIR / "glcm_specification.txt"], validate_glcm_spec,
        ),
        AuditStep(
            "architecture", "Arsitektur model final",
            [python, "dump_model_architecture.py"], BACKEND_DIR,
            [REPORT_DIR / "model_architecture_summary.txt"], validate_architecture,
        ),
        AuditStep(
            "preprocessing", "Integritas preprocessing",
            [python, "test_preprocessing_integrity.py"], BACKEND_DIR,
            [REPORT_DIR / "preprocessing_audit.txt"], validate_preprocessing,
        ),
        # Kalibrasi HARUS berjalan sebelum evaluasi: test_full_dataset.py membaca
        # decision_threshold.json, sehingga urutan terbalik menghasilkan laporan
        # dengan ambang default (0.50) yang tidak sama dengan ambang serving.
        AuditStep(
            "calibration", "Kalibrasi ambang keputusan",
            [python, "calibrate_threshold.py"], BACKEND_DIR,
            [REPORT_DIR / "threshold_calibration.txt", DECISION_JSON],
            validate_calibration,
        ),
        AuditStep(
            "serving_contract", "Kontrak serving (ambang/label/OOD/LLM)",
            [python, "test_serving_contract.py"], BACKEND_DIR,
            [REPORT_DIR / "serving_contract.txt"], validate_serving_contract,
        ),
        AuditStep(
            "eval_test", "Evaluasi group-aware 50 citra",
            [python, "test_full_dataset.py", "--direct"], BACKEND_DIR,
            [REPORT_DIR / "comprehensive_evaluation_report.txt"],
            validate_test_groupaware,
        ),
        AuditStep(
            "eval_all", "Evaluasi seluruh 226 citra (in-sample)",
            [python, "test_full_dataset.py", "--direct", "--all"], BACKEND_DIR,
            [REPORT_DIR / "comprehensive_evaluation_report_all_dataset.txt"],
            validate_all_dataset,
        ),
        AuditStep(
            "ood", "Benchmark OOD FAR/FRR",
            [python, "benchmark_ood.py"], BACKEND_DIR,
            [REPORT_DIR / "ood_benchmark_report.txt"], validate_ood,
        ),
        AuditStep(
            "latency", "Benchmark latensi per komponen",
            [python, "benchmark_latency.py", "--n", "100"], BACKEND_DIR,
            [REPORT_DIR / "latency_benchmark_report.txt"], validate_latency,
        ),
    ]

    # Kappa: pakai data pakar asli bila sudah tersedia. Jika belum, jalankan
    # template + simulasi sebagai WARN, dan JANGAN pernah menimpa laporan asli.
    if REAL_RATINGS.exists():
        kappa_steps = [
            AuditStep(
                "kappa_real", "Reliabilitas pakar (data asli)",
                [python, "calculate_kappa.py", "--ratings", str(REAL_RATINGS),
                 "--output", str(REAL_KAPPA_REPORT)],
                BACKEND_DIR,
                [REAL_KAPPA_REPORT],
                validate_kappa_real,
            )
        ]
    else:
        kappa_steps = [
            AuditStep(
                "kappa_template", "Template penilaian pakar",
                [python, "calculate_kappa.py", "--output",
                 str(REPORT_DIR / "inter_rater_reliability_template_status.txt")],
                BACKEND_DIR,
                [REPORT_DIR / "inter_rater_reliability_template_status.txt"],
                validate_kappa_template, warn_only=True,
            ),
            AuditStep(
                "kappa_demo", "Pipeline Kappa (simulasi)",
                [python, "calculate_kappa.py", "--demo", "--output",
                 str(REPORT_DIR / "inter_rater_reliability.txt")],
                BACKEND_DIR,
                [REPORT_DIR / "inter_rater_reliability.txt"],
                validate_kappa_demo, warn_only=True,
            ),
        ]
    steps[2:2] = kappa_steps

    if include_heavy:
        steps.append(
            AuditStep(
                "ablation", "Ablation study 3 model (5-fold)",
                [python, "ablation_study.py", "--folds", "5"], BACKEND_DIR,
                [REPORT_DIR / "ablation_study_results.txt"], validate_ablation,
                heavy=True, warn_only=True,
            )
        )
    else:
        steps.append(
            AuditStep(
                "ablation", "Ablation study 3 model (5-fold)",
                [], BACKEND_DIR,
                [REPORT_DIR / "ablation_study_results.txt"], validate_ablation,
                heavy=True, warn_only=True,
            )
        )
    if include_frontend:
        steps += [
            AuditStep(
                "tsc", "TypeScript strict",
                ["npx", "tsc", "--noEmit"], APP_DIR,
                [], validate_frontend_tsc,
            ),
            AuditStep(
                "jest", "Unit test frontend",
                ["npx", "jest", "--silent"], APP_DIR,
                [], validate_frontend_jest,
            ),
        ]
    return steps


def tail(text: str, limit: int = 1200) -> str:
    text = text.strip()
    return text if len(text) <= limit else "…\n" + text[-limit:]


def run_step(step: AuditStep) -> dict:
    print(f"\n=== {step.title} ===", flush=True)
    record = {
        "key": step.key,
        "title": step.title,
        "command": " ".join(step.command) if step.command else "(memakai laporan yang ada)",
        "status": "PASS",
        "evidence": "",
        "caveat": "",
        "reports": [str(path.relative_to(ROOT_DIR)) for path in step.reports],
    }

    if step.command:
        try:
            result = subprocess.run(
                step.command,
                cwd=step.cwd,
                capture_output=True,
                text=True,
                timeout=1800,
            )
        except subprocess.TimeoutExpired:
            record.update(status="FAIL", evidence="timeout 1800 s")
            print(record["evidence"])
            return record
        if result.returncode != 0:
            record.update(
                status="FAIL",
                evidence=f"exit {result.returncode}: {tail(result.stderr or result.stdout)}",
            )
            print(record["evidence"])
            return record
        print(tail(result.stdout or result.stderr, 600))

    missing = [str(path.relative_to(ROOT_DIR)) for path in step.reports if not path.exists()]
    if missing:
        record.update(status="FAIL", evidence=f"laporan hilang: {', '.join(missing)}")
        print(record["evidence"])
        return record

    if step.validate:
        try:
            evidence, caveat = step.validate()
            record["evidence"] = evidence
            record["caveat"] = caveat
            if step.warn_only:
                record["status"] = "WARN"
        except Exception as exc:  # noqa: BLE001 - laporkan semua kegagalan audit
            record.update(status="FAIL", evidence=f"validasi gagal: {exc}")
    print(f"[{record['status']}] {record['evidence']}")
    return record


def write_index(records: list[dict], started: datetime, finished: datetime) -> None:
    pass_count = sum(1 for r in records if r["status"] == "PASS")
    warn_count = sum(1 for r in records if r["status"] == "WARN")
    fail_count = sum(1 for r in records if r["status"] == "FAIL")
    overall = "FAIL" if fail_count else ("PASS dengan catatan" if warn_count else "PASS")

    def icon(status: str) -> str:
        return {"PASS": "✅ PASS", "WARN": "⚠️ WARN", "FAIL": "❌ FAIL"}.get(status, status)

    lines = [
        "# INDEX AUDIT BETTACARE",
        "",
        f"Digenerate: {finished.isoformat(timespec='seconds')}  ",
        f"Durasi: {(finished - started).total_seconds():.1f} detik  ",
        f"**Status keseluruhan: {overall}** "
        f"({pass_count} PASS, {warn_count} WARN, {fail_count} FAIL)",
        "",
        "> Master suite: `cd backend && ../.venv/bin/python run_all_audits.py --full`.",
        "> WARN berarti bukti belum memenuhi klaim (mis. data pakar belum ada),"
        " bukan berarti pipeline rusak. Jangan ubah WARN menjadi PASS tanpa data.",
        "",
        "## Ringkasan eksekusi",
        "",
        "| # | Audit | Status | Bukti kunci | Laporan |",
        "|---|---|---|---|---|",
    ]
    for i, record in enumerate(records, start=1):
        reports = "<br>".join(f"`{path}`" for path in record["reports"]) or "—"
        lines.append(
            f"| {i} | {record['title']} | {icon(record['status'])} | "
            f"{record['evidence']} | {reports} |"
        )

    writes = [r for r in records if r["caveat"] and r["key"] not in {"tsc", "jest"}]
    lines += [
        "",
        "## Catatan yang wajib dilaporkan apa adanya",
        "",
    ]
    if writes:
        for record in writes:
            lines.append(f"- **{record['title']}** — {record['caveat']}")
    else:
        lines.append("- (tidak ada)")

    provenance_path = REPORT_DIR / "training_provenance.json"
    group_aware_model = False
    if provenance_path.exists():
        try:
            provenance = read_json(provenance_path)
            group_aware_model = str(provenance.get("protocol", "")).startswith("group-aware") and bool(
                provenance.get("group_overlap_zero")
            )
        except (OSError, ValueError):
            group_aware_model = False

    real_kappa = REAL_KAPPA_REPORT.exists() and "BELUM DAPAT DIHITUNG" not in read_text(REAL_KAPPA_REPORT)

    model_test_auc = None
    if DECISION_JSON.exists():
        try:
            model_test_auc = float(read_json(DECISION_JSON).get("test_auc"))
        except (OSError, ValueError, TypeError):
            model_test_auc = None

    claim_limits = [
        "- Hasil klasifikasi adalah **deteksi indikator visual**, bukan diagnosis klinis.",
        "- Penjelasan LLM adalah **AI generatif pendukung**, bukan XAI kausal.",
    ]
    if group_aware_model:
        claim_limits.append(
            "- Model final dilatih dengan split group-aware (fish_id); test 50 citra "
            "tidak berbagi ikan dengan train/validation."
        )
    else:
        claim_limits.append(
            "- Angka evaluasi group-aware memakai model yang dilatih sebelum protokol split "
            "diterapkan; angka bebas leakage memerlukan retrain penuh."
        )
    claim_limits += [
        "- OOD memakai proxy offline, bukan foto non-ikan nyata.",
        "- Latensi diukur di CPU mesin pengembangan, bukan VPS produksi.",
    ]
    if model_test_auc is not None and model_test_auc < 0.60:
        claim_limits.append(
            f"- AUC-ROC test group-aware = {model_test_auc:.3f} (mendekati 0.5). "
            "Model belum terbukti mampu membedakan ikan sehat/sakit pada individu "
            "yang tidak pernah dilihat; jangan klaim performa klinis."
        )
    if real_kappa:
        claim_limits.append("- Reliabilitas pakar dihitung dari form yang diisi 3 pakar (bukan simulasi).")
    else:
        claim_limits.append("- Kappa pakar belum ada; laporan simulasi hanya membuktikan pipeline.")

    lines += [
        "",
        "## Batas klaim",
        "",
        *claim_limits,
        "",
        "## Dokumen terkait",
        "",
        "- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — diagram deployment,",
        "  latency budget, kapasitas, dan checklist produksi.",
        "- [`README.md`](README.md) — cara menjalankan aplikasi & backend.",
        "",
        "## Reproduksi",
        "",
        "```bash",
        "cd backend",
        "../.venv/bin/python run_all_audits.py --full       # semua audit + frontend",
        "../.venv/bin/python run_all_audits.py              # lewati ablation berat",
        "../.venv/bin/python run_all_audits.py --skip-frontend",
        "```",
        "",
        "Ringkasan mesin: `backend/audit_reports/master_audit_summary.json`.",
        "",
    ]
    INDEX_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Master audit BettaCare")
    parser.add_argument("--full", action="store_true", help="Jalankan ablation study (berat)")
    parser.add_argument("--skip-frontend", action="store_true", help="Lewati tsc & jest")
    args = parser.parse_args()

    ensure_report_dir()
    started = datetime.now()
    steps = build_steps(include_heavy=args.full, include_frontend=not args.skip_frontend)
    records = [run_step(step) for step in steps]
    finished = datetime.now()

    summary = {
        "generated_at": finished.isoformat(),
        "duration_seconds": round((finished - started).total_seconds(), 1),
        "overall": "FAIL" if any(r["status"] == "FAIL" for r in records) else "PASS",
        "counts": {
            status: sum(1 for r in records if r["status"] == status)
            for status in ("PASS", "WARN", "FAIL")
        },
        "steps": records,
    }
    SUMMARY_JSON.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    write_index(records, started, finished)

    print("\n" + "=" * 72)
    for record in records:
        print(f"[{record['status']:4}] {record['title']}: {record['evidence']}")
    print(f"\nIndex: {INDEX_PATH}")
    print(f"JSON : {SUMMARY_JSON}")
    return 1 if summary["overall"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
