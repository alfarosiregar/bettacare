@AGENTS.md

## Arsitektur inferensi (wajib konsisten)

BettaCare memakai **inferensi server-side**, bukan on-device:

- Aplikasi Expo mengirim foto ke backend FastAPI (`/predict` atau `/predict_base64`).
- Backend menjalankan model hybrid MobileNetV2 + GLCM dan mengembalikan hasil.
- Riwayat disimpan di Firebase Realtime Database.
- Jangan menulis klaim "diproses di memori ponsel" / "on-device processing" pada UI.
- Penjelasan dari LLM adalah **generative advisory**, bukan XAI kausal dan bukan diagnosis klinis.
