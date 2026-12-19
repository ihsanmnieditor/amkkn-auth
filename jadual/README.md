# Jadual posting

Satu folder setiap post: `jadual/<id>/post.json`, ditulis Pejabat AI bila Ketua luluskan, tekan Post sekarang atau tukar jadual.
Workflow `jadual.yml` (skrip `.github/scripts/jadual_post.py`) menerbitkannya.

Peraturan Ketua (19 Dis 2026):

1. Tarikh dan masa yang Ketua tetapkan (`masa_terbit`, UTC) ialah masa post. Post terbit pada masa itu (workflow berjalan setiap 5 minit).
2. Post sekarang = post terus. `sekarang: true` menukar `masa_terbit` kepada masa semasa (UTC) walaupun jadual asal kemudian
   (asal disimpan dalam `masa_terbit_asal`). Push ke `jadual/**` mencetuskan workflow serta-merta.
3. Tiada had bilangan post dan tiada had lewat: post yang `masa_terbit` sudah tiba diterbitkan walau lewat berapa lama pun.

Poster diambil dari repo peribadi (`poster_fail`, `poster_ref`) hanya pada masa posting, supaya poster yang belum
diluluskan tidak masuk repo awam ini. Jika fail poster tiada (404), post ditandakan `GAGAL` dengan ralat yang menamakan
laluan fail; betulkan `poster_fail` dan kosongkan `status` untuk cuba semula.

Status: kosong (menunggu) | `BERJAYA` | `SEBAHAGIAN` | `GAGAL` | `DIBATAL`.
