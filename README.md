# Mini-ERP Manufaktur — PT MANNA ENGINEERING TEKNIK INDONESIA

Aplikasi Mini-ERP berbasis web untuk **PT MANNA ENGINEERING TEKNIK INDONESIA** menggunakan **Python**, **NiceGUI**, **SQLModel (SQLite WAL)**, **FPDF2**, dan **OpenPyXL**.

> **Alamat Perusahaan Default (Kop Surat PDF):**  
> JL. GALAXI RAYA, RUKO TAMAN GALAXI BLOK B 289 B, JAKASETIA, RT.003/RW.010, BEKASI SELATAN, KOTA BEKASI, JAWA BARAT 17147

Dirancang ringan untuk dijalankan langsung lewat Python maupun dibungkus menjadi `.exe` (PyInstaller) pada jaringan lokal (LAN) multi-komputer.

---

## Alur Kerja (SAP-Flow)

```text
Master Klien ──▶ Penawaran Harga (PPN & PPh 23) ──▶ Copy-To PO Masuk (+ Gambar Kerja)
                                                            │
                        ┌───────────────────────────────────┴───────────────────────────────┐
                        ▼                                                                   ▼
             Schedule PPIC & Produksi                                       Pembayaran (DP/Pelunasan)
         (Update Tahap & Biaya HPP Aktual)                                  & Cetak Surat Jalan / Invoice
                        │                                                                   │
                        └───────────────────────────▶ Laba/Rugi & Audit Log ◀───────────────┘
                                                      (Export Laporan Excel)
```

---

## Fitur Utama

- **Dashboard Utama**: Ringkasan PO aktif, PO selesai kirim, peringatan deadline terlewati, serta ringkasan omzet/pembayaran/laba kotor sesuai hak akses role.
- **Master Klien (`Customer`)**: Pengelolaan data perusahaan klien (kode klien, nama, NPWP, telepon, alamat) yang terintegrasi ke form Penawaran, PO Masuk, Surat Jalan, dan Invoice.
- **Master Supplier (`Supplier`)**: Pengelolaan data supplier (kode supplier, nama supplier, PIC, telepon, NPWP, alamat lengkap) yang otomatis mengisi alamat supplier saat pembuatan **PO Supplier** dan pencetakan **Surat Jalan** (baik Form Jadi maupun PDF Kop).
- **Penawaran & Pajak (`SalesQuotation` & `PajakPPh21`)**:
  - **Form Penawaran Harga Resmi PT. MANNA (Staf 2 & Owner)**: Mendukung **multi-item Part Name** (`+ Tambah Part / Item`), kolom **`NO PR`** tepat di bawah **`NO:`** (Nomor Penawaran), serta 5 tombol centang **Hide / Unhide kolom opsional (`Item Number`, `NO CS`, `Drawing No`, `Material`, `Type of Work`)** yang otomatis menyesuaikan form input, Preview A4, Export PDF, dan Export Excel (lebar kolom yang disembunyikan otomatis memperluas `Part Name`). Dilengkapi auto-isi alamat dari Master Klien, tujuan `Kepada` / `Departemen`, **Preview Penawaran A4**, serta tombol **Export PDF** resmi (**Kop Surat PT. MANNA merah-hijau**, stempel `MANNA CORP` & tanda tangan **Yohanes Susanto**, syarat penyerahan/pembayaran, dan footer alamat merah Taman Galaxi) maupun **Export Excel (`.xlsx`)** dengan rumus aktif untuk edit manual.
  - Edit & Hapus Penawaran, pembatalan penawaran berstatus `Open`, kalkulasi catatan internal **PPN (%) & PPh 23 (%)**, serta **SAP Copy-To** multi-item langsung ke Input PO Masuk.
  - Pencatatan & rekap **Pajak PPh 21** per periode (`YYYY-MM`) untuk Karyawan Tetap dan Tenaga Ahli/Borongan.
- **Input PO Masuk & Gambar Kerja (`JobOrder` — Staf 2 & Owner)**:
  - **Multi-Item & Kolom Spesifikasi Produk**: Satu PO dapat berisi 1 atau banyak item produk/jasa sekaligus (Nama Produk/Jasa, **Spesifikasi Produk**, Qty, Satuan, Harga Satuan, Subtotal otomatis).
  - **Edit & Hapus PO**: Staf 2 & Owner dapat mengedit seluruh rincian PO (termasuk tambah/ubah/hapus item, spesifikasi, deadline, DP, dan ganti gambar kerja) maupun menghapus PO langsung dari modul Input PO Masuk dengan dialog konfirmasi.
  - **SAP Copy-To**: Salin data otomatis dari Penawaran `Open` ke PO baru (status penawaran otomatis berubah menjadi `Converted to PO`).
  - Upload **Gambar Kerja / Blueprint** (JPG/PNG, maks. 10 MB) dengan validasi ekstensi, magic bytes, sanitasi nama file, dan akses terproteksi login (`/uploads/{filename}`).
  - PO yang diinput otomatis masuk ke **Schedule PPIC**, menu **Surat Jalan & Invoice (Staf 1)**, dan **Rekap Piutang Customer**.
- **Form Order Material (`MaterialOrder` — Engineering & PPIC ↔ Staf 1 & Owner)**:
  - **Staf Engineering & PPIC** membuat permintaan material multi-item dengan kolom **`NO`**, **`DIMENSI`**, **`SPEK MAT.`**, dan **`QTY`** (ukuran **A4 Portrait berlogo PT MANNA**), dilengkapi toggle **Hide / Unhide Watermark `URGENT`** serta blok **Tanggal, Tanda Tangan, dan Nama (Engineering & PPIC)** di bagian bawah.
  - **Staf 1 & Owner** dapat **mengedit** Form Order Material, meninjau **Preview A4 / Export PDF A4**, serta langsung mengonversinya (**`Proses ke PO Supplier`** atau **Salin dari Form Order Material** di modul PO Supplier) sehingga otomatis masuk ke **PO Supplier** & **Rekap Piutang Supplier** (dan mengubah status Order Material menjadi `Diproses PO`).
- **PO Supplier (`PurchaseOrderSupplier` — Staf 1 & Owner)**:
  - Pembuatan Purchase Order (PO) multi-item dengan **kolom Spesifikasi Produk** kepada supplier (dengan PPN opsional & tautan Ref. PO Customer), plus tombol **Edit PO** & **Hapus PO** langsung untuk Staf 1 & Owner.
  - Cetak **PDF PO Supplier** multi-item resmi dengan Kop Surat & Logo PT MANNA, pencatatan pembayaran ke supplier (`Belum Bayar` → `DP / Sebagian` → `Lunas`), serta update status penerimaan barang (`Dipesan` / `Diterima Sebagian` / `Diterima`).
- **Rekap Piutang Supplier & Customer (Staf 1 & Owner)**:
  - **Tab Rekap Piutang Supplier** (berdasarkan PO Supplier): ringkasan per supplier, deteksi jatuh tempo, rincian tagihan, bayar cepat & cetak PDF PO.
  - **Tab Rekap Piutang Customer** (berdasarkan PO Masuk & Invoice): ringkasan piutang per customer, deteksi overdue, rincian tagihan, catat pelunasan & cetak Invoice PDF.
- **Export Form Jadi Excel (`.xlsx` — Pre-Printed PT MANNA) & PDF Polos Kop Surat**:
  - **Form Jadi (Excel `.xlsx`)**: **PO Supplier Jadi**, **Surat Jalan Jadi** (Customer & Supplier), dan **Invoice Jadi** diekspor ke file **Excel (`.xlsx`)** siap cetak A4 Portrait (`gridlines` tampil di layar untuk penyesuaian, otomatis tidak tercetak saat print, lengkap dengan rumus aktif `=SUM(...)`, PPN 11% opsional, dan **Terbilang Rupiah otomatis**). Memudahkan user menggeser lebar kolom/baris atau margin secara manual di Excel agar 100% presisi saat dicetak ke blangko fisik PT MANNA.
  - Tombol **PDF Kop** tetap tersedia untuk mengirim dokumen digital lengkap dengan kop surat & logo PT MANNA via Email/WhatsApp.
- **Surat Jalan, Invoice & Pembayaran Customer (Staf 1 & Owner)**:
  - Pencatatan **DP & Pelunasan** dengan pembaruan status bayar otomatis (`Belum DP` → `DP Masuk` → `Lunas`).
  - Cetak **Surat Jalan PDF** (otomatis mengurangi `open_qty` di Schedule PPIC dan mengubah tahap menjadi `Selesai` saat sisa kirim `0`) serta **Invoice PDF**.
- **Manajemen Akuntansi — Kas Harian (Staf 1 & Owner)**:
  - Pencatatan pemasukan dan pengeluaran uang kas harian (tanggal, jenis, kategori, metode Tunai/Transfer Bank, referensi PO opsional, nominal, keterangan) dengan perhitungan **Saldo Berjalan** otomatis dan cetak **PDF Buku Kas Harian**.
  - Transaksi Staf 1 masuk berstatus `Pending` untuk diverifikasi oleh Staf 2 / Owner.
- **Manajemen Akuntansi Global (Staf 2 / Admin 2 & Owner)**:
  - Konsolidasi seluruh catatan Kas Harian Staf 1, input **Jurnal Akuntansi Global**, antrean **Verifikasi / Rekonsiliasi** kas harian, pemisahan saldo **Tunai vs Transfer Bank**, **Rekap per Kategori**, **Monitoring Piutang PO (AR)**, HPP Aktual, dan Pajak PPh 21 dengan filter periode (`Semua` atau `YYYY-MM`).
  - **Export Excel Akuntansi Global (`.xlsx`)** 5 sheet dan **Cetak PDF Laporan Akuntansi Global** dengan Kop Surat + Logo perusahaan.
- **Schedule PPIC & Engineering**:
  - **Progress Schedule per Customer (PDF A4 Landscape)**: Data PO Masuk dari Staf 2 otomatis dikelompokkan per nama customer/perusahaan (mendukung multi-item PO). PPIC/Engineering dapat mengisi manual kolom **RE SCHEDULE**, **PROGRES (%)**, dan **KETERANGAN** per item, lalu mengekspor laporan **PDF A4 Landscape** (lengkap dengan header perusahaan & blok tanda tangan `GM. Engineering`, `Engineering & PPIC`, `Quality assurance`).
  - Melihat jadwal aktif, peringatan keterlambatan deadline, dan preview Gambar Kerja.
  - Memperbarui tahap produksi (`Antrean`, `Engineering`, `Produksi`, `QC`, `Selesai`) dan mencatat tambahan biaya bahan / **HPP Aktual**.
  - **Tanpa akses harga jual / nilai PO** untuk menjaga kerahasiaan komersial.
- **Laporan Owner, Profil Perusahaan & Audit Trail**:
  - Laporan Laba/Rugi per Job Order (`Nilai PO - HPP Aktual`).
  - **Export Laporan Excel (`.xlsx`)** berisi 4 sheet: *Laba Rugi Job Order*, *Penawaran*, *Pajak PPh 21*, dan *Audit Log*.
  - **Profil Perusahaan & Kop Surat PDF**: Ubah nama perusahaan, alamat, telepon, email, NPWP, info rekening bank (tampil di Invoice), serta ganti logo perusahaan (otomatis terpasang pada PDF Penawaran, Surat Jalan, dan Invoice tanpa perlu build ulang `.exe`).
  - Hapus PO dengan dialog konfirmasi (termasuk pembersihan gambar kerja terkait).
  - Manajemen pengguna (tambah staf baru) & **Audit Log** yang dapat dicari.
- **Keamanan**:
  - Hashing password **PBKDF2-HMAC-SHA256** (260.000 iterasi + salt acak per pengguna) dengan auto-upgrade dari hash SHA-256 lama.
  - Fitur **Ganti Password** untuk setiap pengguna.
  - Penegakan hak akses berbasis peran (**RBAC**) di sisi UI maupun layer service.

---

## Matriks Hak Akses (RBAC)

| Modul / Aksi | `owner` | `sales` | `pajak` | `ppic` |
|---|:---:|:---:|:---:|:---:|
| Dashboard (Statistik Operasional) | Ya | Ya | Ya | Ya |
| Dashboard (Omzet / Nilai PO) | Ya | Ya | Ya | Tidak |
| Dashboard (Laba Kotor) | Ya | Tidak | Tidak | Tidak |
| Master Klien (Tambah / Lihat) | Ya | Ya | Ya | Tidak |
| Penawaran, PPN/PPh 23 & PPh 21 | Ya | Tidak | Ya | Tidak |
| Input PO Masuk (Data PO + Gambar Kerja) | Ya | Tidak | Ya | Tidak |
| Akuntansi Global (Verifikasi Kas, Jurnal, Rekap, Piutang, PO Supplier, Export) | Ya | Tidak | Ya | Tidak |
| PO Supplier (Buat PO ke Supplier + PDF + Pembayaran) | Ya | Ya | Tidak | Tidak |
| Rekap Piutang Supplier & Customer | Ya | Ya | Tidak | Tidak |
| Surat Jalan, Invoice & Pembayaran Customer | Ya | Ya | Tidak | Tidak |
| Kas Harian (Pemasukan & Pengeluaran Kas Harian) | Ya | Ya | Tidak | Tidak |
| Schedule PPIC, Gambar Kerja & Input HPP Aktual | Ya | Tidak | Tidak | Ya |
| Laba/Rugi, Export Excel, Hapus PO, Kelola User & Audit Log | Ya | Tidak | Tidak | Tidak |

---

## Struktur Proyek

```text
erp_manufacture/
├── assets/
│   └── logo_manna.png       # Logo default perusahaan (Kop Surat PDF, Login & Header)
├── buka_firewall_lan.bat    # Script 1-klik (Admin) buka port 8080 di Windows Firewall Komputer Induk
├── jalankan_server_erp.bat  # Script 1-klik jalankan server ERP + tampilkan IP LAN untuk Staf 1/2/PPIC
├── main.py                  # Aplikasi web NiceGUI, routing, auth guard, /company-logo & /uploads aman
├── models.py                # Konfigurasi DB (SQLite WAL), hashing PBKDF2, model SQLModel, & migrasi ringan
├── services.py              # Logika bisnis, validasi, RBAC, profil perusahaan, kas & akuntansi, export Excel
├── pdf_gen.py               # Generator PDF (Kop Surat Logo + Alamat: Penawaran, Surat Jalan, Invoice, Kas)
├── requirements.txt         # Dependensi Python
├── pytest.ini               # Konfigurasi pytest
└── tests/
    ├── test_erp.py          # Unit & integration test (auth, DB migration, RBAC, alur ERP, PDF, Excel, upload)
    └── test_ui.py           # Simulasi end-to-end antarmuka NiceGUI
```

---

## Persyaratan & Cara Menjalankan

### 1. Persyaratan
- Python **3.10+** (disarankan Python 3.11)

### 2. Instalasi Dependensi

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Menjalankan Aplikasi & Akses dari Komputer Staf 1, Staf 2, dan PPIC (LAN)

**Di Komputer Induk (Windows — paling praktis):**
1. *(Cukup 1x di awal)* Klik kanan **`buka_firewall_lan.bat`** → pilih **Run as Administrator** untuk membuka port `8080` pada Windows Firewall dan melihat alamat IP LAN Komputer Induk.
2. Jalankan **`jalankan_server_erp.bat`** (atau `python main.py` / `MiniERP_Manufaktur.exe`).

**Di Komputer Induk (Linux/macOS atau manual):**
```bash
python main.py
```

**Akses Aplikasi:**
- Di Komputer Induk: `http://localhost:8080`
- Di Komputer **Staf 1**, **Staf 2**, dan **PPIC** (dalam Wi-Fi / jaringan LAN yang sama): buka Chrome/Edge lalu ketik alamat IP Komputer Induk yang tampil di konsol atau kartu **Alamat Akses LAN** pada Dashboard Owner, contoh:
  ```text
  http://192.168.1.10:8080
  ```
  - Staf 1 login dengan username **`staf 1`** (password awal `123`)
  - Staf 2 login dengan username **`staf 2`** (password awal `123`)
  - PPIC login dengan username **`ppic`** (password awal `123`)

> **Tips LAN:** Atur Wi-Fi/Ethernet Komputer Induk ke **Private Network** dan gunakan *DHCP Reservation* pada router kantor agar IP Komputer Induk tidak berubah setelah restart.

---

## Akun Default

Saat database pertama kali dibuat, sistem otomatis membuat 4 akun awal dengan password default **`123`**:

| Username | Password Awal | Role | Keterangan |
|---|---|---|---|
| `owner` | `123` | `owner` | Direktur / Pemilik |
| `staf 1` | `123` | `sales` | Staf 1 - Admin Penjualan |
| `staf 2` | `123` | `pajak` | Staf 2 - Admin Pajak |
| `ppic` | `123` | `ppic` | Staf Engineering & PPIC |

> **Penting:** Segera ganti password akun default melalui tombol **Password** di pojok kanan atas setelah login pertama di lingkungan produksi.

---

## Konfigurasi Environment Variable (Opsional)

| Variabel | Default | Keterangan |
|---|---|---|
| `ERP_DATA_DIR` | `C:/DataERP` (Windows) / `./data` (Linux/macOS) | Direktori penyimpanan database `manufaktur.db`, folder `uploads/`, dan `.storage_secret` |
| `ERP_STORAGE_SECRET` | Auto-generated di `ERP_DATA_DIR/.storage_secret` | Kunci rahasia sesi NiceGUI |
| `ERP_HOST` | `0.0.0.0` | Alamat bind server |
| `ERP_PORT` | `8080` | Port server HTTP |
| `ERP_OPEN_BROWSER` | `0` | Set `1` agar browser otomatis terbuka saat aplikasi dijalankan |

---

## Backup & Penyimpanan Data

- Database SQLite menggunakan mode **WAL** (`journal_mode=WAL`, `busy_timeout=5000`) sehingga aman untuk akses baca/tulis bersamaan di LAN.
- Seluruh data tersimpan di luar kode sumber/executable (`C:/DataERP` di Windows atau `./data` di Linux/macOS):
  - `manufaktur.db` — database utama
  - `uploads/` — gambar kerja / blueprint PO
- Untuk backup rutin, cukup salin seluruh folder data tersebut saat aplikasi sedang berhenti (atau gunakan perintah backup SQLite).

---

## Build File `.exe` (Windows — PyInstaller)

Untuk membuat executable Windows yang ringan:

```powershell
pyinstaller --noconfirm --onedir --name "MiniERP_Manufaktur" ^
  --add-data "assets;assets" ^
  --add-data ".venv\Lib\site-packages\nicegui;nicegui" ^
  --exclude-module pytest ^
  --exclude-module _pytest ^
  main.py
```

Data tetap tersimpan di `C:/DataERP`, sehingga pembaruan `.exe` tidak akan menghapus database maupun lampiran gambar kerja.

---

## Menjalankan Pengujian Otomatis

Pasang `pytest` (jika belum terpasang), lalu jalankan:

```bash
pip install pytest
pytest -v
```
