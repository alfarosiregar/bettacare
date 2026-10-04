export const DISEASE_DATA = [
  {
    id: 1,
    title: 'Busuk Sirip',
    icon: 'fish',
    color: '#EF4444',
    description: 'Busuk sirip (Fin Rot) adalah infeksi bakteri atau jamur yang sangat umum terjadi pada ikan cupang, terutama akibat kualitas air yang buruk.',
    symptoms: [
      'Ujung sirip terlihat compang-camping atau robek.',
      'Terdapat warna putih, hitam, atau kemerahan di ujung sirip.',
      'Nafsu makan menurun dan ikan menjadi tidak aktif.',
      'Jika dibiarkan, pembusukan dapat mencapai pangkal tubuh.'
    ],
    treatment: 'Ganti 50% air segera. Tambahkan garam ikan dan obat anti-bakteri (seperti Methylene Blue atau Acriflavine) sesuai dosis. Jaga suhu air tetap di angka 26-28°C.',
    sourceTitle: 'Diagnosis & Penanganan Penyakit Fin Rot pada Cupang (Jurnal Algoritma)',
    sourceUrl: 'https://jurnal.itg.ac.id/index.php/algoritma/article/view/636'
  },
  {
    id: 2,
    title: 'Jamur (Fungus)',
    icon: 'bacteria-outline',
    color: '#3B82F6',
    description: 'Penyakit jamur sering muncul setelah ikan terluka, stres, atau terserang parasit. Jamur tumbuh subur di air yang dingin atau kotor.',
    symptoms: [
      'Terdapat bercak putih seperti kapas pada tubuh atau sirip ikan.',
      'Ikan sering menggesekkan tubuh ke benda-benda di akuarium (flashing).',
      'Ikan terlihat lemas dan berdiam diri di dasar akuarium.'
    ],
    treatment: 'Isolasi ikan di akuarium karantina. Gunakan obat anti-jamur khusus ikan atau Methylene Blue. Naikkan suhu air ke 28-30°C karena jamur tidak menyukai suhu hangat.',
    sourceTitle: 'Pengobatan Infeksi Jamur Saprolegnia sp. Alami (Jurnal Borneo Akuatika)',
    sourceUrl: 'https://openjurnal.unmuhpnk.ac.id/JBA/article/view/7344'
  },
  {
    id: 3,
    title: 'Dropsy',
    icon: 'water',
    color: '#F59E0B',
    description: 'Dropsy (Sisik Nanas) bukanlah sebuah penyakit tunggal, melainkan gejala kegagalan ginjal atau infeksi bakteri internal kronis yang menyebabkan cairan menumpuk di dalam tubuh.',
    symptoms: [
      'Perut ikan sangat membengkak secara tidak wajar.',
      'Sisik ikan berdiri atau mekar, menyerupai buah nanas (pineconing).',
      'Mata menonjol (Pop-eye) pada kasus yang parah.',
      'Ikan kehilangan keseimbangan saat berenang.'
    ],
    treatment: 'Sangat sulit disembuhkan jika sudah tahap lanjut. Karantina ikan, berikan obat antibiotik spektrum luas (seperti Kanamycin), dan tambahkan garam epsom (Epsom Salt) untuk membantu menarik cairan keluar dari tubuh ikan.',
    sourceTitle: 'Diagnosis Klinis Penyakit Dropsy pada Ikan Cupang (Jurnal Budidarma)',
    sourceUrl: 'https://ejurnal.stmik-budidarma.ac.id/index.php/mib/article/view/3414'
  },
  {
    id: 4,
    title: 'White Spot',
    icon: 'snowflake',
    color: '#10B981',
    description: 'Penyakit Bintik Putih (Ich / White Spot) disebabkan oleh parasit Ichthyophthirius multifiliis yang menempel pada kulit ikan dan menghisap nutrisinya.',
    symptoms: [
      'Bintik-bintik putih kecil (seperti butiran garam) di sekujur tubuh dan sirip.',
      'Ikan menggesek-gesekkan tubuhnya ke dekorasi akuarium.',
      'Napas ikan terlihat lebih cepat (insang bergerak cepat).',
      'Ikan menjadi sangat lesu dan diam di permukaan atau dasar air.'
    ],
    treatment: 'Parasit ini sangat sensitif terhadap panas. Segera naikkan suhu air menjadi 29-30°C selama 7-10 hari berturut-turut. Gunakan obat khusus anti-Ich atau Methylene Blue sesuai anjuran.',
    sourceTitle: 'Identifikasi dan Prevalensi Ektoparasit pada Ikan Cupang (Intek Akuakultur)',
    sourceUrl: 'https://ojs.umrah.ac.id/index.php/intek/article/view/4990'
  }
];
