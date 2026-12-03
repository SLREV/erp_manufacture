import hashlib
import io
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest
from openpyxl import load_workbook
from sqlmodel import Session, select

import models
import pdf_gen
import services


@pytest.fixture()
def erp_env(tmp_path, monkeypatch):
    """Isolate database & upload directory per test."""
    db_file = tmp_path / "test_manufaktur.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    test_engine = models.create_erp_engine(f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setattr(models, "engine", test_engine)
    monkeypatch.setattr(models, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(models, "DATA_DIR", tmp_path)
    monkeypatch.setattr(models, "DB_FOLDER", str(tmp_path))

    models.init_database(test_engine)
    yield {"engine": test_engine, "db_file": db_file, "upload_dir": upload_dir}
    test_engine.dispose()


# --- 1. SECURITY & AUTH TESTS ---
def test_password_hashing_and_legacy_upgrade(erp_env):
    h1 = models.hash_pwd("secret123")
    h2 = models.hash_pwd("secret123")
    assert h1 != h2  # unique random salts
    assert h1.startswith("pbkdf2_sha256$")
    assert models.verify_pwd("secret123", h1)
    assert not models.verify_pwd("wrong", h1)

    # Seed a legacy SHA-256 user and ensure login succeeds AND upgrades hash
    legacy_hash = hashlib.sha256(b"oldpass").hexdigest()
    with Session(models.engine) as session:
        session.add(
            models.User(
                username="legacy_user",
                password_hash=legacy_hash,
                nama_lengkap="Legacy User",
                role="sales",
            )
        )
        session.commit()

    user = services.login_user("legacy_user", "oldpass")
    assert user is not None
    assert user["role"] == "sales"

    with Session(models.engine) as session:
        refreshed = session.exec(select(models.User).where(models.User.username == "legacy_user")).first()
        assert refreshed.password_hash.startswith("pbkdf2_sha256$")
        assert models.verify_pwd("oldpass", refreshed.password_hash)


def test_default_users_login_and_change_password(erp_env):
    owner = services.login_user("owner", "123")
    assert owner and owner["role"] == "owner"
    assert services.login_user("owner", "salah") is None

    ok, _ = services.ganti_password(owner, "salah", "baru123")
    assert not ok
    ok, _ = services.ganti_password(owner, "123", "12")  # too short
    assert not ok
    ok, _ = services.ganti_password(owner, "123", "baru123")
    assert ok
    assert services.login_user("owner", "123") is None
    assert services.login_user("owner", "baru123") is not None


def test_user_management_rbac(erp_env):
    owner = services.login_user("owner", "123")
    sales = services.login_user("sales", "123")

    created, _ = services.buat_user(sales, "baru", "pass123", "Staf Baru", "ppic")
    assert created is None  # non-owner blocked

    created, _ = services.buat_user(owner, "staf_ppic2", "pass123", "Staf PPIC 2", "ppic")
    assert created is not None

    dup, _ = services.buat_user(owner, "staf_ppic2", "pass123", "Dup", "ppic")
    assert dup is None

    bad_role, _ = services.buat_user(owner, "badrole", "pass123", "Bad", "superadmin")
    assert bad_role is None


def test_legacy_db_schema_migration(tmp_path):
    """Ensure older manufaktur.db without gambar_kerja upgrades cleanly."""
    old_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(old_db)
    conn.execute(
        """
        CREATE TABLE joborder (
            id INTEGER PRIMARY KEY,
            no_po VARCHAR NOT NULL UNIQUE,
            no_penawaran_asal VARCHAR NOT NULL,
            tanggal_po DATE NOT NULL,
            deadline DATE NOT NULL,
            nama_klien VARCHAR NOT NULL,
            deskripsi_jasa VARCHAR NOT NULL,
            qty_order INTEGER NOT NULL,
            open_qty INTEGER NOT NULL,
            harga_satuan FLOAT NOT NULL,
            total_nilai_po FLOAT NOT NULL,
            dp_masuk FLOAT NOT NULL,
            status_bayar VARCHAR NOT NULL,
            stage_ppic VARCHAR NOT NULL,
            estimasi_hpp FLOAT NOT NULL,
            hpp_aktual FLOAT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    eng = models.create_erp_engine(f"sqlite:///{old_db.as_posix()}")
    models.init_database(eng)
    eng.dispose()

    conn = sqlite3.connect(old_db)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(joborder)").fetchall()]
    conn.close()
    assert "gambar_kerja" in cols


# --- 2. MASTER CUSTOMER TESTS ---
def test_customer_crud_and_rbac(erp_env):
    owner = services.login_user("owner", "123")
    sales = services.login_user("sales", "123")
    ppic = services.login_user("ppic", "123")

    # PPIC cannot add customer
    c, _ = services.buat_customer(ppic, {"kode_klien": "CL-1", "nama_perusahaan": "PT A"})
    assert c is None

    c, _ = services.buat_customer(sales, {"kode_klien": "CL-001", "nama_perusahaan": "PT Maju Presisi", "npwp": "01.234.567.8-901.000"})
    assert c is not None

    # Duplicate rejected gracefully
    dup, _ = services.buat_customer(sales, {"kode_klien": "CL-001", "nama_perusahaan": "PT Lain"})
    assert dup is None

    # Only owner can delete
    ok, _ = services.hapus_customer(sales, c.id)
    assert not ok
    ok, _ = services.hapus_customer(owner, c.id)
    assert ok
    assert services.daftar_customer() == []


# --- 3. SALES QUOTATION & PPH 21 TESTS ---
def test_sales_quotation_lifecycle_and_validation(erp_env):
    pajak = services.login_user("pajak", "123")
    sales = services.login_user("sales", "123")

    # Sales cannot create quotation
    sq_denied, _ = services.buat_penawaran(
        sales,
        {"no_penawaran": "SQ-001", "nama_klien": "PT A", "deskripsi_jasa": "CNC", "qty": 2, "harga_satuan": 1000},
    )
    assert sq_denied is None

    # Validation checks
    bad_qty, _ = services.buat_penawaran(
        pajak,
        {"no_penawaran": "SQ-BAD", "nama_klien": "PT A", "deskripsi_jasa": "CNC", "qty": 0, "harga_satuan": 1000},
    )
    assert bad_qty is None

    sq, _ = services.buat_penawaran(
        pajak,
        {
            "no_penawaran": "SQ-001",
            "nama_klien": "PT Industri Jaya",
            "deskripsi_jasa": "Bubut Shaft Ø50 × 200mm",
            "qty": 10,
            "harga_satuan": 1_000_000,
            "ppn_persen": 11.0,
            "pph23_persen": 2.0,
        },
    )
    assert sq is not None
    # Subtotal = 10,000,000; +PPN 11% (1,100,000) - PPh23 2% (200,000) = 10,900,000
    assert sq.total_netto == 10_900_000.0

    # Duplicate prevented
    dup, _ = services.buat_penawaran(
        pajak,
        {"no_penawaran": "SQ-001", "nama_klien": "PT B", "deskripsi_jasa": "CNC", "qty": 1, "harga_satuan": 100},
    )
    assert dup is None

    # Cancel quotation works on Open
    sq2, _ = services.buat_penawaran(
        pajak,
        {"no_penawaran": "SQ-002", "nama_klien": "PT C", "deskripsi_jasa": "Las", "qty": 1, "harga_satuan": 500_000},
    )
    ok, _ = services.batalkan_penawaran(pajak, sq2.id)
    assert ok
    ok2, _ = services.batalkan_penawaran(pajak, sq2.id)
    assert not ok2


def test_pph21_crud_and_validation(erp_env):
    pajak = services.login_user("pajak", "123")
    ppic = services.login_user("ppic", "123")

    denied, _ = services.buat_pph21(
        ppic,
        {"periode": "2026-12", "nama_penerima": "Budi", "kategori": "Karyawan Tetap", "penghasilan_bruto": 8_000_000, "potongan_pph21": 200_000},
    )
    assert denied is None

    bad_period, _ = services.buat_pph21(
        pajak,
        {"periode": "2026-13", "nama_penerima": "Budi", "kategori": "Karyawan Tetap", "penghasilan_bruto": 8_000_000, "potongan_pph21": 200_000},
    )
    assert bad_period is None

    rec, _ = services.buat_pph21(
        pajak,
        {"periode": "2026-12", "nama_penerima": "Budi Santoso", "kategori": "Karyawan Tetap", "penghasilan_bruto": 8_000_000, "potongan_pph21": 250_000},
    )
    assert rec is not None

    ok, _ = services.hapus_pph21(pajak, rec.id)
    assert ok


# --- 4. JOB ORDER, PAYMENT, SURAT JALAN & PPIC END-TO-END ---
def test_sap_flow_end_to_end(erp_env):
    owner = services.login_user("owner", "123")
    pajak = services.login_user("pajak", "123")
    sales = services.login_user("sales", "123")
    ppic = services.login_user("ppic", "123")

    # 1) Create Quotation
    sq, _ = services.buat_penawaran(
        pajak,
        {
            "no_penawaran": "SQ/2026/001",
            "nama_klien": "PT Astra Komponen",
            "deskripsi_jasa": "CNC Milling Flange Ø120 × 25mm ±0.02",
            "qty": 20,
            "harga_satuan": 500_000,
        },
    )
    assert sq.status == "Open"

    # 2) Convert to PO (with slash in PO number!)
    jo, msg = services.buat_job_order(
        sales,
        {
            "no_po": "PO/2026/001",
            "no_penawaran_asal": "SQ/2026/001",
            "nama_klien": sq.nama_klien,
            "deskripsi_jasa": sq.deskripsi_jasa,
            "qty_order": 20,
            "harga_satuan": 500_000,
            "dp_masuk": 3_000_000,
            "estimasi_hpp": 4_000_000,
            "deadline": str(date.today() + timedelta(days=7)),
        },
    )
    assert jo is not None, msg
    assert jo.total_nilai_po == 10_000_000
    assert jo.status_bayar == "DP Masuk"
    assert jo.open_qty == 20

    # Quotation must now be Converted to PO and cannot be converted again
    with Session(models.engine) as session:
        sq_refreshed = session.get(models.SalesQuotation, sq.id)
        assert sq_refreshed.status == "Converted to PO"

    jo_dup_sq, _ = services.buat_job_order(
        sales,
        {
            "no_po": "PO/2026/002",
            "no_penawaran_asal": "SQ/2026/001",
            "nama_klien": "PT X",
            "deskripsi_jasa": "Test",
            "qty_order": 1,
            "harga_satuan": 1000,
            "deadline": str(date.today()),
        },
    )
    assert jo_dup_sq is None

    # 3) Payment: reject overpayment, accept pelunasan -> Lunas
    over, _ = services.catat_pembayaran(sales, jo.id, 8_000_000)
    assert over is None
    paid, _ = services.catat_pembayaran(sales, jo.id, 7_000_000)
    assert paid is not None
    assert paid.dp_masuk == 10_000_000
    assert paid.status_bayar == "Lunas"

    # 4) PPIC updates stage and HPP (sales cannot update PPIC)
    denied_ppic, _ = services.update_progress_ppic(sales, jo.id, "Produksi", 1_000_000)
    assert denied_ppic is None

    bad_stage, _ = services.update_progress_ppic(ppic, jo.id, "InvalidStage", 0)
    assert bad_stage is None

    neg_hpp, _ = services.update_progress_ppic(ppic, jo.id, "Produksi", -500)
    assert neg_hpp is None

    upd, _ = services.update_progress_ppic(ppic, jo.id, "Produksi", 2_500_000)
    assert upd.stage_ppic == "Produksi"
    assert upd.hpp_aktual == 2_500_000

    # 5) Surat Jalan partial + full -> auto Selesai
    bad_sj, _ = services.proses_surat_jalan(sales, jo.id, 25)
    assert bad_sj is None

    sj1, _ = services.proses_surat_jalan(sales, jo.id, 8)
    assert sj1.open_qty == 12
    assert sj1.stage_ppic == "Produksi"

    sj2, _ = services.proses_surat_jalan(sales, jo.id, 12)
    assert sj2.open_qty == 0
    assert sj2.stage_ppic == "Selesai"

    # 6) Export Excel (owner only)
    denied_xls, _ = services.export_laporan_excel(sales)
    assert denied_xls is None

    xlsx_bytes, _ = services.export_laporan_excel(owner)
    assert xlsx_bytes is not None
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Laba Rugi Job Order", "Penawaran", "Pajak PPh 21", "Audit Log"]
    ws1 = wb["Laba Rugi Job Order"]
    assert ws1.cell(row=2, column=1).value == "PO/2026/001"
    assert ws1.cell(row=2, column=13).value == 7_500_000  # 10M - 2.5M HPP


# --- 5. SAFE FILE UPLOAD & PATH TRAVERSAL PROTECTION ---
def test_upload_security_and_cleanup(erp_env):
    owner = services.login_user("owner", "123")
    sales = services.login_user("sales", "123")

    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 32

    # Reject wrong extension & disguised text file
    fname, _ = services.simpan_gambar_kerja("PO-1", "evil.exe", fake_png)
    assert fname is None
    fname, _ = services.simpan_gambar_kerja("PO-1", "fake.png", b"not a real png")
    assert fname is None

    # Safely sanitize PO containing slashes and traversal chars
    fname, msg = services.simpan_gambar_kerja("../../PO/2026/99", "../../drawing.png", fake_png)
    assert fname is not None, msg
    assert "/" not in fname and ".." not in fname
    saved_path = Path(models.UPLOAD_DIR) / fname
    assert saved_path.is_file()

    # Overwriting with jpg cleans up old png
    fname2, _ = services.simpan_gambar_kerja("../../PO/2026/99", "new.jpg", fake_jpg)
    assert fname2.endswith(".jpg")
    assert not saved_path.exists()

    # Create PO linked to uploaded image, then owner deletes PO -> image cleaned up
    jo, _ = services.buat_job_order(
        sales,
        {
            "no_po": "PO/2026/99",
            "nama_klien": "PT Test",
            "deskripsi_jasa": "Gear",
            "qty_order": 5,
            "harga_satuan": 100_000,
            "deadline": str(date.today()),
            "gambar_kerja": fname2,
        },
    )
    assert services.cari_gambar_kerja(jo) == fname2

    ok_denied, _ = services.hapus_job_order(sales, jo.id)
    assert not ok_denied

    ok_del, _ = services.hapus_job_order(owner, jo.id)
    assert ok_del
    assert not (Path(models.UPLOAD_DIR) / fname2).exists()


# --- 6. PDF GENERATION WITH UNICODE & LONG TEXT ---
def test_pdf_generation_unicode_and_wrapping(erp_env):
    pajak = services.login_user("pajak", "123")
    sales = services.login_user("sales", "123")

    long_unicode_desc = (
        "Pembuatan Poros Presisi Ø85 × 450mm toleransi ±0.01mm suhu 20°C — "
        "Material SUS304 dengan finishing grinding halus untuk mesin produksi utama"
    )
    sq, _ = services.buat_penawaran(
        pajak,
        {
            "no_penawaran": "SQ-UNI-01",
            "nama_klien": "PT Presisi Nusantara",
            "deskripsi_jasa": long_unicode_desc,
            "qty": 3,
            "harga_satuan": 2_500_000,
        },
    )
    jo, _ = services.buat_job_order(
        sales,
        {
            "no_po": "PO-UNI-01",
            "no_penawaran_asal": "SQ-UNI-01",
            "nama_klien": sq.nama_klien,
            "deskripsi_jasa": long_unicode_desc,
            "qty_order": 3,
            "harga_satuan": 2_500_000,
            "dp_masuk": 2_500_000,
            "deadline": str(date.today() + timedelta(days=5)),
        },
    )

    sq_pdf = pdf_gen.generate_penawaran_pdf(sq)
    sj_pdf = pdf_gen.generate_dokumen_pdf(jo, "SURAT JALAN", qty_kirim=2)
    inv_pdf = pdf_gen.generate_dokumen_pdf(jo, "INVOICE")

    for blob in (sq_pdf, sj_pdf, inv_pdf):
        assert blob.startswith(b"%PDF-")
        assert len(blob) > 500

    with pytest.raises(ValueError):
        pdf_gen.generate_dokumen_pdf(jo, "UNKNOWN")
