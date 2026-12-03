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

    # Seed one customer, one quotation, one PO, and one PPh21 record
    owner = services.login_user("owner", "123")
    services.buat_customer(owner, {"kode_klien": "CL-UI", "nama_perusahaan": "PT UI Test"})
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
            "deskripsi_jasa": "CNC Shaft",
            "qty_order": 5,
            "harga_satuan": 1_234_567,
            "dp_masuk": 1_000_000,
            "deadline": str(date.today() + timedelta(days=3)),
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

            # 1) Unauthenticated visit to / redirects to /login showing PT MANNA branding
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
            await user.should_see("Selamat Datang, Direktur / Pemilik")
            await user.should_see("Laba Kotor (Omzet - HPP Aktual)")
            await user.should_see("Alamat Akses LAN (Untuk Komputer Staf 1, Staf 2 & PPIC)")

            # 4) Visit every module in drawer as owner
            user.find("Master Klien").click()
            await user.should_see("Master Business Partner (Data Klien)")

            user.find("Penawaran & Pajak").click()
            await user.should_see("Modul Administrasi Pajak & Penawaran")

            user.find("PO Masuk & Surat Jalan").click()
            await user.should_see("Modul PO Masuk, Gambar Kerja & Surat Jalan")
            await user.should_see("PO-UI-1")

            user.find("Schedule PPIC & Gambar").click()
            await user.should_see("Jadwal Produksi & Engineering (PPIC)")

            user.find("Laba/Rugi & Audit Log").click()
            await user.should_see("Laporan Laba/Rugi per Job Order & Audit Log")
            await user.should_see("Profil Perusahaan & Logo Kop Surat PDF")

            # 5) Login as 'staf 1' (sales) -> sees Kas Harian, NOT Akuntansi Global
            user.find("Logout").click()
            await user.should_see("MASUK SISTEM")
            set_login_fields("staf 1", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Staf 1 - Admin Penjualan")
            await user.should_see("PO Masuk & Surat Jalan")
            await user.should_see("Kas Harian")
            await user.should_not_see("Penawaran & Pajak")
            await user.should_not_see("Akuntansi Global")
            user.find("Kas Harian").click()
            await user.should_see("Manajemen Akuntansi — Kas Harian (Staf 1)")

            # 6) Login as 'staf 2' (pajak) -> sees Akuntansi Global, NOT Kas Harian
            user.find("Logout").click()
            await user.should_see("MASUK SISTEM")
            set_login_fields("staf 2", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Staf 2 - Admin Pajak")
            await user.should_see("Penawaran & Pajak")
            await user.should_see("Akuntansi Global")
            await user.should_not_see("PO Masuk & Surat Jalan")
            await user.should_not_see("Kas Harian")
            user.find("Akuntansi Global").click()
            await user.should_see("Manajemen Akuntansi Global (Admin / Staf 2)")

            # 7) Logout & login as PPIC -> verify selling prices & accounting modules are NOT exposed
            user.find("Logout").click()
            await user.should_see("MASUK SISTEM")

            set_login_fields("ppic", "123")
            user.find("MASUK SISTEM").click()
            await user.should_see("Selamat Datang, Staf Engineering & PPIC")
            await user.should_not_see("Total Nilai PO")
            await user.should_not_see("Laba Kotor")
            await user.should_not_see("PO Masuk & Surat Jalan")
            await user.should_not_see("Kas Harian")
            await user.should_not_see("Akuntansi Global")

            user.find("Schedule PPIC & Gambar").click()
            await user.should_see("Jadwal Produksi & Engineering (PPIC)")
            await user.should_not_see("1,234,567")
            await user.should_not_see("6,172,835")

    try:
        asyncio.run(_run())
    finally:
        test_engine.dispose()
