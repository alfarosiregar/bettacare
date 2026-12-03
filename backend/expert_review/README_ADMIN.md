# Paket Penilaian Pakar Buta Label — Panduan Admin

Paket ini memisahkan **foto netral** yang dilihat pakar dari **mapping label**
yang hanya dipegang admin.

## Isi paket

| Path | Dibagikan? | Isi |
|---|---|---|
| `photos/S001.jpg` … `S226.jpg` | Ya | Foto JPEG netral, EXIF/GPS/tanggal dihapus |
| `forms/form_rater_1.csv` … `form_rater_3.csv` | Ya, satu per pakar | `sample_id`, `photo_file`, kolom rater, `catatan` |
| `PANDUAN_PAKAR.md` | Ya | Kriteria & aturan penilaian |
| `private/mapping.csv` | **TIDAK** | ID netral → file asli, `class_label`, `fish_id` |
| `prepare_expert_review.py` | Tidak perlu | Generator paket |
| `merge_expert_ratings.py` | Tidak perlu | Penggabung hasil |

Folder `photos/`, `forms/`, dan `private/` bersifat generated dan di-ignore Git.
File asli di `backend/dataset/` tidak diubah.

## 1. Membuat / membuat ulang paket

Dari folder `backend`:

```bash
../.venv/bin/python expert_review/prepare_expert_review.py
```

Opsi:

```bash
# Foto maksimal 1600 px (default), kualitas 92, metadata dihapus
../.venv/bin/python expert_review/prepare_expert_review.py --max-size 1600

# Pertahankan resolusi asli (file lebih besar)
../.venv/bin/python expert_review/prepare_expert_review.py --max-size 0

# Membuat ulang dari awal
../.venv/bin/python expert_review/prepare_expert_review.py --force
```

Nama netral diacak dengan `--seed 42`; mapping menyimpan file aslinya.

## 2. Membagikan ke pakar

Untuk setiap pakar:

1. Kirim folder `photos/` (atau link unduhan).
2. Kirim **satu** form, misalnya `form_rater_1.csv`.
3. Kirim `PANDUAN_PAKAR.md`.
4. Minta pakar mengembalikan CSV dengan nama yang sama.

Jangan mengirim `private/mapping.csv`, `expert_ratings.json`, atau folder
`dataset/` karena memuat label.

## 3. Menggabungkan hasil

Setelah ketiga CSV kembali, letakkan di `forms/` dengan nama semula (atau
sebutkan path-nya), lalu dari folder `backend`:

```bash
../.venv/bin/python expert_review/merge_expert_ratings.py
```

Default output: `backend/expert_ratings_filled.json`.

Bila file dari pakar diberi nama lain:

```bash
../.venv/bin/python expert_review/merge_expert_ratings.py \
  --rater-1 hasil/pakar1.csv \
  --rater-2 hasil/pakar2.csv \
  --rater-3 hasil/pakar3.csv
```

Script akan gagal bila ada sel kosong, nilai selain `SEHAT`/`TIDAK_SEHAT`,
`sample_id` duplikat, atau sampel hilang. Perbaiki form lalu ulangi.

## 4. Melengkapi metadata pakar

Sebelum atau sesudah merge, lengkapi `backend/expert_ratings.json`:

```json
"raters": [
  {
    "id": "rater_1",
    "name": "Nama Pakar 1",
    "competence": "S1 Akuakultur, 10 tahun, Universitas ..."
  }
]
```

Jika merge sudah terlanjur dijalankan, edit juga bagian `raters` di
`expert_ratings_filled.json`, atau jalankan merge ulang setelah template
diperbaiki.

## 5. Menghitung Kappa

```bash
../.venv/bin/python calculate_kappa.py \
  --ratings expert_ratings_filled.json \
  --output audit_reports/inter_rater_reliability_real.txt
```

Lampirkan **hanya** laporan `_real.txt`. Jangan lampirkan mode simulasi.

## 6. Catatan penting

- `run_all_audits.py` saat ini menjalankan mode template + demo, sehingga
  menjalankannya lagi dapat menimpa laporan Kappa. Jalankan Kappa asli
  **setelah** audit lain, atau minta master suite disesuaikan agar memakai
  `expert_ratings_filled.json` bila tersedia.
- Jangan mengarang nilai untuk sampel yang belum dinilai. Script sengaja
  menolak form tidak lengkap.
- Foto yang dibagikan sudah di-resize dan metadata-nya dihapus. Foto asli
  tetap ada di `backend/dataset/` untuk analisis model.
