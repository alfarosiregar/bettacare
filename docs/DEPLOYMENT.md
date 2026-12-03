# Deployment & Latency Budget — BettaCare

Dokumen ini melengkapi `INDEX_AUDIT.md`. Semua angka latensi berasal dari
`backend/audit_reports/latency_benchmark_report.json` (n=100, CPU mesin
pengembangan 4 core), **bukan** SLA VPS produksi.

## 1. Diagram deployment

```mermaid
flowchart LR
    subgraph Device["Android — Expo / React Native"]
        CAM["Kamera & galeri"]
        UI["Layar hasil, riwayat,\nvisualisasi GLCM/RGB"]
        FB_AUTH["Firebase Auth"]
        FB_DB["Firebase Realtime DB"]
    end

    subgraph Edge["Edge / VPS"]
        NGINX["Nginx / reverse proxy\n(HTTPS di produksi)"]
        API["FastAPI + Uvicorn\nbetta-backend:8000"]
        MODEL["betta_model.h5\nMobileNetV2 + GLCM\n(Dense 1 sigmoid)"]
        OOD["OOD verifier\n2x MobileNetV2 + reference embedding"]
        VIZ["Render visualisasi\n6 data URI JPEG"]
    end

    subgraph External["Layanan eksternal"]
        GROQ["Groq API\nLLM generatif (advisory)"]
    end

    CAM -->|"multipart / base64"| NGINX
    UI -->|"POST /predict\nPOST /predict_base64"| NGINX
    NGINX --> API
    API --> OOD
    OOD -->|"lolos"| MODEL
    API --> VIZ
    API -->|"POST /analyze_features"| GROQ
    FB_AUTH <--> UI
    FB_DB <--> UI
    API -->|"JSON: kelas, confidence,\nfitur, visualisasi, OOD"| UI
```

Catatan penting:

- **Inferensi server-side**, bukan on-device. Aplikasi hanya mengunggah foto
  dan merender hasil.
- Repo saat ini memakai `http://` + `usesCleartextTraffic` untuk demo. Untuk
  produksi, pasang TLS di Nginx dan hapus cleartext.
- `POST /predict` menjalankan seluruh pipeline (OOD, model, visualisasi).
  `POST /analyze_features` memanggil Groq dan tidak termasuk benchmark latensi
  pipeline klasifikasi.
- Model inference dilindungi `threading.Lock`; satu proses Uvicorn melayani
  satu inferensi TensorFlow pada satu waktu.

### Alur request

```mermaid
sequenceDiagram
    participant App as Aplikasi
    participant API as FastAPI
    participant OOD as OOD verifier
    participant M as Model hybrid
    participant LLM as Groq

    App->>API: POST /predict (foto)
    API->>API: decode + resize 224x224 + GLCM
    API->>OOD: cosine similarity (animal check = diagnostik)
    alt OOD menolak
        API-->>App: 200 {result: "BUKAN IKAN CUPANG", ood}
    else lolos
        API->>M: predict([RGB 0-255, GLCM 4])
        M-->>API: probabilitas SEHAT
        API->>API: threshold dari decision_threshold.json + visualisasi
        API-->>App: 200 {result, confidence, features}
    end
    App->>API: POST /analyze_features
    API->>LLM: prompt fitur (opsional, 30 s timeout)
    LLM-->>API: narasi generatif
    API-->>App: {analysis, explanation_type: generative_advisory}
```

## 2. Latency budget (terukur)

Sumber: `latency_benchmark_report.txt`, n=100, CPU 4 core.

| Tahap | Median (ms) | P95 (ms) | P99 (ms) | Porsi P95 |
|---|---:|---:|---:|---:|
| Decode & baca file | 95.1 | 227.2 | 282.2 | 41% |
| Resize + RGB/grayscale | 0.5 | 0.9 | 1.0 | <1% |
| GLCM (matriks + 4 fitur) | 2.6 | 4.0 | 5.1 | 1% |
| OOD (2x MobileNetV2) | 197.8 | 238.5 | 364.0 | 43% |
| Inferensi model hybrid | 103.7 | 191.8 | 228.2 | 34% |
| Render visualisasi | 5.5 | 8.1 | 14.4 | 1% |
| **Total end-to-end** | **402.2** | **560.3** | **780.5** | **100%** |

Porsi P95 dihitung terhadap P95 total; penjumlahan P95 per tahap tidak sama
dengan P95 total karena percentile tidak aditif. Dua run penuh berturut-turut
menghasilkan total median 402–480 ms dan P95 560–679 ms; pakai batas atas
untuk perencanaan. Variasi ini nyata pada CPU tanpa isolasi core.

### Target budget yang diusulkan

| Lingkup | Target | Status terhadap pengukuran |
|---|---|---|
| Pipeline server, P95 | ≤ 1.500 ms | Lolos (560 ms; run lain 679 ms) |
| Pipeline server, P99 | ≤ 2.000 ms | Lolos (781 ms; run lain 872 ms) |
| OOD, P95 | ≤ 700 ms | Lolos (239 ms; run lain 345 ms) |
| Inferensi model, P95 | ≤ 400 ms | Lolos (192 ms; run lain 195 ms) |
| Respons `/predict` (server) | ≤ 1.200 ms P95 | Lolos (560 ms; run lain 679 ms) |
| Pengalaman pengguna (termasuk jaringan) | ≤ 2.500 ms P95 | **Belum diukur**; perlu uji lapangan |

Angka di atas adalah **anggaran server**, bukan janji SLA. Jaringan seluler,
antrean, dan cold start tidak masuk benchmark.

### Kapasitas kasar

- Median 402–480 ms per request → satu worker ≈ **2,1–2,5 request/detik**.
- P95 560–679 ms → pada beban buruk ≈ **1,5–1,8 request/detik** per worker.
- Karena inferensi diserialisasi lock, menambah thread tidak menaikkan
  throughput TensorFlow. Skala horizontal dengan beberapa container/worker,
  bukan thread.
- Groq dipanggil terpisah; latensinya tidak termasuk tabel dan bisa menjadi
  bottleneck pengalaman pengguna (timeout 30 s).

## 3. Kandidat optimasi (berdasarkan data)

1. **OOD** menyumbang 43% P95: dua forward pass MobileNetV2. Gabungkan
   klasifikasi hewan + embedding dalam satu pass, atau turunkan resolusi
   verifier.
2. **Decode** 41% P95: batasi ukuran upload dan decode langsung ke 224 px;
   pertimbangkan format JPEG terkompresi dari klien.
3. **Visualisasi** hanya diperlukan untuk demonstrasi/skripsi. Sediakan flag
   `include_visualizations=false` untuk produksi guna memangkas payload dan
   ~9 ms P95.
4. **Cache** reference embedding dan model OOD saat startup (sudah dimuat
   global; pastikan tidak reload per request).
5. Ukur ulang seluruh tabel di VPS target dan dengan koneksi seluler nyata
   sebelum mengklaim SLA.

## 4. Ambang keputusan (satu sumber kebenaran)

Ambang SEHAT **tidak** di-hardcode. Nilainya dibaca dari
`backend/decision_threshold.json` yang dibuat oleh `calibrate_threshold.py`
pada validation split (Youden's J), lalu dipakai oleh `/predict` dan seluruh
laporan evaluasi. Jangan menetapkan `HEALTH_THRESHOLD` di `.env` atau
`docker-compose.yml`; itu akan menimpa hasil kalibrasi dan membuat angka
serving berbeda dari angka audit. Override env hanya untuk eksperimen
temporer yang tidak dilaporkan.

Periksa konsistensi kapan saja:

```bash
cd backend && ../.venv/bin/python test_serving_contract.py
```

## 5. Checklist produksi

- [ ] TLS/HTTPS di reverse proxy; hapus `usesCleartextTraffic`.
- [ ] Batas upload (`MAX_UPLOAD_MB`) dan rate limit aktif.
- [ ] Ambang SEHAT dibaca dari `decision_threshold.json` (tanpa override env);
      `OOD_THRESHOLD` dieksplisitkan di environment.
- [ ] Jalankan `test_serving_contract.py` dan pastikan laporan tersimpan PASS.
- [ ] `GROQ_API_KEY` hanya di server, tidak pernah di aplikasi.
- [ ] `/health` dipantau (model_loaded, ood_check_enabled).
- [ ] Retrain dengan split group-aware sebelum mengklaim performa bebas leakage.
- [ ] Ganti benchmark OOD proxy dengan foto non-ikan nyata.
- [ ] Isi penilaian pakar untuk Kappa; jangan lampirkan mode simulasi.
