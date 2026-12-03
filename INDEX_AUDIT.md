# INDEX AUDIT BETTACARE

Digenerate: 2026-12-03T10:28:02  
Durasi: 281.6 detik  
**Status keseluruhan: PASS dengan catatan** (11 PASS, 3 WARN, 0 FAIL)

> Master suite: `cd backend && ../.venv/bin/python run_all_audits.py --full`.
> WARN berarti bukti belum memenuhi klaim (mis. data pakar belum ada), bukan berarti pipeline rusak. Jangan ubah WARN menjadi PASS tanpa data.

## Ringkasan eksekusi

| # | Audit | Status | Bukti kunci | Laporan |
|---|---|---|---|---|
| 1 | Manifest & audit dataset | ✅ PASS | 226 citra; SEHAT=178, TIDAK_SEHAT=48; duplikasi hash=0 | `backend/audit_reports/dataset_manifest_summary.txt` |
| 2 | Alokasi group-aware | ✅ PASS | Test=50, Train=139, Val=37; 50+139+37=226; CV=176; overlap fish_id=0% | `backend/audit_reports/diagram_alokasi_dataset.txt` |
| 3 | Template penilaian pakar | ⚠️ WARN | Template 226 sampel siap; 0/226 terisi 3 rater (belum dapat dihitung) | `backend/audit_reports/inter_rater_reliability_template_status.txt` |
| 4 | Pipeline Kappa (simulasi) | ⚠️ WARN | Pipeline Kappa terbukti berjalan (SIMULASI, bukan data pakar) | `backend/audit_reports/inter_rater_reliability.txt` |
| 5 | Spesifikasi GLCM & input model | ✅ PASS | 4 fitur (contrast, correlation, energy, homogeneity); input (None,4) | `backend/audit_reports/glcm_specification.txt` |
| 6 | Arsitektur model final | ✅ PASS | Dense(1) sigmoid; BCE label_smoothing=0.05; input GLCM 4 | `backend/audit_reports/model_architecture_summary.txt` |
| 7 | Integritas preprocessing | ✅ PASS | Input 0-255, preprocess satu kali di graph; max diff=0; tanpa StandardScaler | `backend/audit_reports/preprocessing_audit.txt` |
| 8 | Kalibrasi ambang keputusan | ✅ PASS | threshold=0.89 dipilih di validation (Youden's J); test recall TIDAK=63.64%, accuracy=38.00%, AUC=0.478 | `backend/audit_reports/threshold_calibration.txt`<br>`backend/decision_threshold.json` |
| 9 | Kontrak serving (ambang/label/OOD/LLM) | ✅ PASS | ambang/label/OOD/LLM/frontend konsisten dengan kontrak | `backend/audit_reports/serving_contract.txt` |
| 10 | Evaluasi group-aware 50 citra | ✅ PASS | n=50, threshold=0.89 (== serving): recall TIDAK=63.64%, specificity=30.77% | `backend/audit_reports/comprehensive_evaluation_report.txt` |
| 11 | Evaluasi seluruh 226 citra (in-sample) | ✅ PASS | n=226 (in-sample), threshold=0.89: recall TIDAK=91.67%, specificity=33.15% | `backend/audit_reports/comprehensive_evaluation_report_all_dataset.txt` |
| 12 | Benchmark OOD FAR/FRR | ✅ PASS | threshold 0.63: FRR=0.0%, FAR=0.0% (pita separasi 0.528–0.747) | `backend/audit_reports/ood_benchmark_report.txt` |
| 13 | Benchmark latensi per komponen | ✅ PASS | n=100; median=508 ms, P95=844 ms, P99=1126 ms (CPU dev) | `backend/audit_reports/latency_benchmark_report.txt` |
| 14 | Ablation study 3 model (5-fold) | ⚠️ WARN | 5-fold: recall TIDAK hybrid=55.6±35.8%, RGB=54.4±14.2%; ΔAUC berpasangan=-0.055±0.212 (menang 3/5 fold) | `backend/audit_reports/ablation_study_results.txt` |

## Catatan yang wajib dilaporkan apa adanya

- **Manifest & audit dataset** — Manifest 226 citra, 48 grup proxy fish_id.
- **Alokasi group-aware** — Holdout group-aware; bukan test pemotretan terpisah. Klaim '180 CV' dikoreksi.
- **Template penilaian pakar** — WARN: angka Kappa pakar belum ada; jangan mengarang.
- **Pipeline Kappa (simulasi)** — WARN: hanya validasi perhitungan, bukan reliabilitas pakar.
- **Spesifikasi GLCM & input model** — GLCM dihitung pada seluruh citra 224x224, bukan ROI.
- **Arsitektur model final** — Metadata optimizer/loss diambil dari source training, bukan file .h5.
- **Integritas preprocessing** — Audit membandingkan training dan serving.
- **Kalibrasi ambang keputusan** — Angka test tidak dipakai untuk memilih ambang. PERINGATAN: AUC test=0.48 (mendekati 0.5) — model group-aware belum terbukti punya daya pisah pada ikan baru; ambang hanya kompromi operasional.
- **Kontrak serving (ambang/label/OOD/LLM)** — Kontrak diuji terhadap kode serving dan teks aplikasi.
- **Evaluasi group-aware 50 citra** — Model dilatih ulang dengan split group-aware; test bebas leakage; split evaluasi == split training.
- **Evaluasi seluruh 226 citra (in-sample)** — In-sample; hanya untuk breakdown format/kecerahan.
- **Benchmark OOD FAR/FRR** — WARN: OOD proxy scikit-image, bukan foto jalanan nyata.
- **Benchmark latensi per komponen** — Bukan SLA VPS produksi; ukur ulang di target.
- **Ablation study 3 model (5-fold)** — WARN: tidak ada bukti konsisten GLCM menambah kinerja (ΔAUC berpasangan tidak searah mayoritas fold); variansi tinggi.

## Batas klaim

- Hasil klasifikasi adalah **deteksi indikator visual**, bukan diagnosis klinis.
- Penjelasan LLM adalah **AI generatif pendukung**, bukan XAI kausal.
- Model final dilatih dengan split group-aware (fish_id); test 50 citra tidak berbagi ikan dengan train/validation.
- OOD memakai proxy offline, bukan foto non-ikan nyata.
- Latensi diukur di CPU mesin pengembangan, bukan VPS produksi.
- AUC-ROC test group-aware = 0.478 (mendekati 0.5). Model belum terbukti mampu membedakan ikan sehat/sakit pada individu yang tidak pernah dilihat; jangan klaim performa klinis.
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
