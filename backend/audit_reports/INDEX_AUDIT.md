# INDEX AUDIT BETTACARE

Digenerate: 2026-11-30T23:15:04  
Durasi: 237.0 detik  
**Status keseluruhan: PASS dengan catatan** (9 PASS, 3 WARN, 0 FAIL)

> Master suite: `cd backend && ../.venv/bin/python run_all_audits.py --full`.
> WARN berarti bukti belum memenuhi klaim (mis. data pakar belum ada), bukan berarti pipeline rusak. Jangan ubah WARN menjadi PASS tanpa data.

## Ringkasan eksekusi

| # | Audit | Status | Bukti kunci | Laporan |
|---|---|---|---|---|
| 1 | Manifest & audit dataset | ✅ PASS | 226 citra; SEHAT=178, TIDAK_SEHAT=48; duplikasi hash=0 | `backend/audit_reports/dataset_manifest_summary.txt` |
| 2 | Alokasi group-aware | ✅ PASS | Test=50, Train=139, Val=37; 50+139+37=226; overlap fish_id=0% | `backend/audit_reports/diagram_alokasi_dataset.txt` |
| 3 | Template penilaian pakar | ⚠️ WARN | Template 226 sampel siap; 0/226 terisi 3 rater (belum dapat dihitung) | `backend/audit_reports/inter_rater_reliability_template_status.txt` |
| 4 | Pipeline Kappa (simulasi) | ⚠️ WARN | Pipeline Kappa terbukti berjalan (SIMULASI, bukan data pakar) | `backend/audit_reports/inter_rater_reliability.txt` |
| 5 | Spesifikasi GLCM & input model | ✅ PASS | 4 fitur (contrast, correlation, energy, homogeneity); input (None,4) | `backend/audit_reports/glcm_specification.txt` |
| 6 | Arsitektur model final | ✅ PASS | Dense(1) sigmoid; BCE label_smoothing=0.05; input GLCM 4 | `backend/audit_reports/model_architecture_summary.txt` |
| 7 | Integritas preprocessing | ✅ PASS | Input 0-255, preprocess satu kali di graph; max diff=0; tanpa StandardScaler | `backend/audit_reports/preprocessing_audit.txt` |
| 8 | Evaluasi group-aware 50 citra | ✅ PASS | n=50, threshold=0.88: recall TIDAK=100.00%, specificity=56.41% | `backend/audit_reports/comprehensive_evaluation_report.txt` |
| 9 | Evaluasi seluruh 226 citra (in-sample) | ✅ PASS | n=226 (in-sample), threshold=0.88: recall TIDAK=100.00%, specificity=73.03% | `backend/audit_reports/comprehensive_evaluation_report_all_dataset.txt` |
| 10 | Benchmark OOD FAR/FRR | ✅ PASS | threshold 0.63: FRR=0.0%, FAR=40.0%, FAR similarity-only=0.0% | `backend/audit_reports/ood_benchmark_report.txt` |
| 11 | Benchmark latensi per komponen | ✅ PASS | n=100; median=456 ms, P95=611 ms, P99=732 ms (CPU dev) | `backend/audit_reports/latency_benchmark_report.txt` |
| 12 | Ablation study 3 model (5-fold) | ⚠️ WARN | 5-fold: recall TIDAK hybrid=16.4±23.4%, RGB=22.2±39.1% | `backend/audit_reports/ablation_study_results.txt` |

## Catatan yang wajib dilaporkan apa adanya

- **Manifest & audit dataset** — Manifest 226 citra, 48 grup proxy fish_id.
- **Alokasi group-aware** — Holdout group-aware; bukan test pemotretan terpisah.
- **Template penilaian pakar** — WARN: angka Kappa pakar belum ada; jangan mengarang.
- **Pipeline Kappa (simulasi)** — WARN: hanya validasi perhitungan, bukan reliabilitas pakar.
- **Spesifikasi GLCM & input model** — GLCM dihitung pada seluruh citra 224x224, bukan ROI.
- **Arsitektur model final** — Metadata optimizer/loss diambil dari source training, bukan file .h5.
- **Integritas preprocessing** — Audit membandingkan training dan serving.
- **Evaluasi group-aware 50 citra** — Model dievaluasi belum retrain dengan split group-aware; lihat catatan source.
- **Evaluasi seluruh 226 citra (in-sample)** — In-sample; hanya untuk breakdown format/kecerahan.
- **Benchmark OOD FAR/FRR** — WARN: OOD proxy scikit-image, bukan foto jalanan nyata.
- **Benchmark latensi per komponen** — Bukan SLA VPS produksi; ukur ulang di target.
- **Ablation study 3 model (5-fold)** — WARN: tidak ada bukti konsisten GLCM menambah kinerja; variansi tinggi.

## Batas klaim

- Hasil klasifikasi adalah **deteksi indikator visual**, bukan diagnosis klinis.
- Penjelasan LLM adalah **AI generatif pendukung**, bukan XAI kausal.
- Angka evaluasi group-aware memakai model yang dilatih sebelum protokol split
  diterapkan; angka bebas leakage memerlukan retrain penuh.
- OOD memakai proxy offline, bukan foto non-ikan nyata.
- Latensi diukur di CPU mesin pengembangan, bukan VPS produksi.
- Kappa pakar belum ada; laporan simulasi hanya membuktikan pipeline.

## Dokumen terkait

- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — diagram deployment,
  latency budget, kapasitas, dan checklist produksi.
- [`README.md`](README.md) — cara menjalankan aplikasi & backend.

## Reproduksi

```bash
cd backend
../.venv/bin/python run_all_audits.py --full       # semua audit + frontend
../.venv/bin/python run_all_audits.py              # lewati ablation berat
../.venv/bin/python run_all_audits.py --skip-frontend
```

Ringkasan mesin: `backend/audit_reports/master_audit_summary.json`.
