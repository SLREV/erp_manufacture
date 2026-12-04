import asyncio
from datetime import date, timedelta

from nicegui import ui
from nicegui.testing import user_simulation

import models
import services


def test_ui_full_navigation_and_rbac(tmp_path, monkeypatch):
    """Simulate real browser user interactions across login, all 6 modules, staf 1/2, and PPIC price-hiding."""
    db_file = tmp_path / "ui_test.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    test_engine = models.create_erp_engine(f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setattr(models, "engine", test_engine)
    monkeypatch.setattr(models, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(models, "DATA_DIR", tmp_path)
    monkeypatch.setattr(models, "DB_FOLDER", str(tmp_path))
    monkeypatch.setenv("ERP_DATA_DIR", str(tmp_path))

    models.init_database(test_engine)

    # Seed one customer, one supplier, one quotation, one PO, and one PPh21 record
    owner = services.login_user("owner", "123")
    services.buat_customer(owner, {"kode_klien": "CL-UI", "nama_perusahaan": "PT UI Test"})
    services.buat_supplier(
        owner,
        {
            "kode_supplier": "SUP-UI",
            "nama_supplier": "CV Baja UI",
            "pic": "Bp. Andi",
            "telepon": "021-889900",
            "alamat": "Jl. Industri Jababeka Blok A-1, Cikarang",
        },
    )
    services.buat_penawaran(
        owner,
        {
            "no_penawaran": "SQ-UI-1",
            "nama_klien": "PT UI Test",
            "deskripsi_jasa": "Milling Presisi",
            "qty": 5,
            "harga_satuan": 1_000_000,
        },
    )
    services.buat_pph21(
        owner,
        {
            "periode": "2026-12",
            "nama_penerima": "Andi",
            "kategori": "Karyawan Tetap",
            "penghasilan_bruto": 7_000_000,
            "potongan_pph21": 150_000,
        },
    )
    services.buat_job_order(
        owner,
        {
            "no_po": "PO-UI-1",
            "nama_klien": "PT UI Test",
            "items": [
                {
                    "nama_item": "CNC Shaft",
                    "spesifikasi": "SUS304 Dia. 25mm x 300mm",
                    "qty": 5,
                    "satuan": "pcs",
                    "harga_satuan": 1_234_567,
                }
            ],
            "dp_masuk": 1_000_000,
            "deadline": str(date.today() + timedelta(days=3)),
        },
    )
    services.buat_po_supplier(
        owner,
        {
            "no_po_supplier": "PO-SUP-UI-1",
            "nama_supplier": "CV Baja UI",
            "jatuh_tempo": str(date.today() + timedelta(days=10)),
            "items": [
                {
                    "nama_item": "Plat SUS304",
                    "spesifikasi": "Tebal 5mm x 1200x2400mm",
                    "qty": 2,
                    "satuan": "lembar",
                    "harga_satuan": 800_000,
                }
            ],
        },
    )
    ppic_seed = services.login_user("ppic", "123")
    services.buat_order_material(
        ppic_seed,
        {
            "no_order": "OM-UI-001",
            "referensi_po_customer": "PO-UI-1",
            "show_urgent": True,
            "nama_pemohon": "Anjar.S",
            "items": [
                {"dimensi": "Dia. 40 x 500 mm", "spek_material": "S45C", "qty": 3, "satuan": "btg"},
            ],
        },
    )

    async def _run():
        async with user_simulation(main_file="main.py") as user:
            def set_login_fields(username_val: str, password_val: str):
                for inp in user.find(ui.input).elements:
                    lbl = inp._props.get("label")
                    if lbl == "Username":
                        inp.set_value(username_val)
                    elif lbl == "Password":
                        inp.set_value(password_val)

            # 1) Unauthenticated visit to / redirects to /login showing PT MANNA branding + login background endpoint
            bg_resp = await user.http_client.get("/login-bg")
            assert bg_resp.status_code == 200
            assert bg_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

            for q_kind in ("header", "footer", "signature"):
                q_resp = await user.http_client.get(f"/quotation-asset/{q_kind}")
                assert q_resp.status_code == 200
                assert q_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

            await user.open("/")
            await user.should_see("PT MANNA ENGINEERING TEKNIK INDONESIA")

            # 2) Failed login shows error notification
            await user.open("/login")
            set_login_fields("owner", "wrongpass")
            user.find("MASUK SISTEM").click()
            await user.should_see("Username atau Password salah!")

            # 3) Successful login as owner -> navigates to /
            set_login_fields("owner", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Direktur / Pemilik!")
            await user.should_see("Selamat bekerja!")
            await user.should_not_see("Ubah Nama")
            await user.should_see("Laba Kotor (Omzet - HPP Aktual)")
            await user.should_see("Alamat Akses LAN (Untuk Komputer Staf 1, Staf 2 & PPIC)")

            # 4) Visit every module in drawer as owner
            user.find("Master Klien").click()
            await user.should_see("Master Business Partner (Data Klien)")
            await user.should_see("Edit / Kelola Data Klien")
            await user.should_see("Edit")

            user.find("Master Supplier").click()
            await user.should_see("Master Supplier (Data Alamat & Kontak Supplier)")
            await user.should_see("Edit / Kelola Data Supplier")
            await user.should_see("CV Baja UI")
            await user.should_see("Edit")

            user.find("Penawaran & Pajak").click()
            await user.should_see("Modul Administrasi Pajak & Penawaran")
            await user.should_see("Tampilkan / Sembunyikan Kolom Opsional (Form, Preview, PDF & Excel):")
            await user.should_see("Item Number")
            await user.should_see("NO CS")
            await user.should_see("Drawing No")
            await user.should_see("Material")
            await user.should_see("Type of Work")
            await user.should_see("+ Tambah Part / Item")
            await user.should_see("Preview Penawaran")
            await user.should_see("Export Excel")
            user.find("Preview Penawaran").click()
            await user.should_see("Preview Penawaran Harga")
            user.find("Tutup Preview").click()

            user.find("Input PO Masuk").click()
            await user.should_see("Modul Input PO Masuk (Data PO & Gambar Kerja — Staf 2)")
            await user.should_see("+ Tambah Item")
            await user.should_see("Edit PO")
            await user.should_see("Hapus PO")
            tables = list(user.find(ui.table).elements)
            assert any(any(r.get("no_po") == "PO-UI-1" for r in tbl.rows) for tbl in tables)

            user.find("Form Order Material").click()
            await user.should_see("Modul Form Order Material (Engineering & PPIC ↔ Staf 1)")
            await user.should_see("Tampilkan Watermark URGENT (Hide / Unhide)")
            await user.should_see("OM-UI-001")
            await user.should_see("Proses ke PO Supplier")

            user.find("PO Supplier").click()
            await user.should_see("Modul Purchase Order (PO) ke Supplier (Staf 1)")
            await user.should_see("Salin dari Form Order Material (PPIC):")
            await user.should_see("+ Tambah Item")
            await user.should_see("Form Jadi (Excel)")
            await user.should_see("SJ Form (Excel)")
            await user.should_see("Edit PO")
            await user.should_see("Hapus PO")
            await user.should_see("PO-SUP-UI-1")

            user.find("Rekap Piutang").click()
            await user.should_see("Rekap Piutang Supplier & Piutang Customer (Staf 1)")
            await user.should_see("Form Excel")

            user.find("Surat Jalan & Invoice").click()
            await user.should_see("Modul Surat Jalan, Invoice & Pembayaran Customer (Staf 1)")
            await user.should_see("Surat Jalan (Excel)")
            await user.should_see("Invoice (Excel)")
            await user.should_see("PO-UI-1")

            user.find("Schedule PPIC & Gambar").click()
            await user.should_see("Jadwal Produksi & Engineering (PPIC)")

            user.find("Laba/Rugi & Audit Log").click()
            await user.should_see("Laporan Laba/Rugi per Job Order & Audit Log")
            await user.should_see("Profil Perusahaan & Logo Kop Surat PDF")
            await user.should_see("Edit Nama")

            # 5) Login as 'staf 1' (sales) -> Form Order Material, PO Supplier, Rekap Piutang, Surat Jalan & Invoice, Kas Harian
            user.find("Logout").click()
            await user.should_see("MASUK SISTEM")
            set_login_fields("staf 1", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Staf 1 - Admin Penjualan")
            await user.should_see("Form Order Material")
            await user.should_see("PO Supplier")
            await user.should_see("Rekap Piutang")
            await user.should_see("Surat Jalan & Invoice")
            await user.should_see("Kas Harian")
            await user.should_not_see("Input PO Masuk")
            await user.should_not_see("Penawaran & Pajak")
            await user.should_not_see("Akuntansi Global")
            user.find("Form Order Material").click()
            await user.should_see("OM-UI-001")
            await user.should_see("Proses ke PO Supplier")
            user.find("Kas Harian").click()
            await user.should_see("Manajemen Akuntansi — Kas Harian (Staf 1)")

            # 6) Login as 'staf 2' (pajak) -> Penawaran & Pajak, Input PO Masuk, Akuntansi Global
            user.find("Logout").click()
            await user.should_see("MASUK SISTEM")
            set_login_fields("staf 2", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Staf 2 - Admin Pajak")
            await user.should_see("Penawaran & Pajak")
            await user.should_see("Input PO Masuk")
            await user.should_see("Akuntansi Global")
            await user.should_not_see("Form Order Material")
            await user.should_not_see("PO Supplier")
            await user.should_not_see("Rekap Piutang")
            await user.should_not_see("Surat Jalan & Invoice")
            await user.should_not_see("Kas Harian")
            user.find("Input PO Masuk").click()
            await user.should_see("Modul Input PO Masuk (Data PO & Gambar Kerja — Staf 2)")
            user.find("Akuntansi Global").click()
            await user.should_see("Manajemen Akuntansi Global (Admin / Staf 2)")

            # 7) Logout & login as PPIC -> Form Order Material & Schedule PPIC, NO pricing / NO PO Supplier
            user.find("Logout").click()
            await user.should_see("MASUK SISTEM")

            set_login_fields("ppic", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Staf Engineering & PPIC")
            await user.should_see("Form Order Material")
            await user.should_not_see("Total Nilai PO")
            await user.should_not_see("Laba Kotor")
            await user.should_not_see("Input PO Masuk")
            await user.should_not_see("PO Supplier")
            await user.should_not_see("Surat Jalan & Invoice")
            await user.should_not_see("Kas Harian")
            await user.should_not_see("Akuntansi Global")

            user.find("Form Order Material").click()
            await user.should_see("Modul Form Order Material (Engineering & PPIC ↔ Staf 1)")
            await user.should_see("OM-UI-001")
            await user.should_see("Preview A4")
            await user.should_not_see("Proses ke PO Supplier")

            user.find("Schedule PPIC & Gambar").click()
            await user.should_see("Jadwal Produksi & Engineering (PPIC)")
            await user.should_see("Export PDF A4 Landscape")
            await user.should_see("PT UI TEST")
            await user.should_not_see("1,234,567")
            await user.should_not_see("6,172,835")

    try:
        asyncio.run(_run())
    finally:
        test_engine.dispose()
