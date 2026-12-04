import hashlib
import io
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest
from openpyxl import load_workbook
from PIL import Image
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


def test_default_users_staf1_staf2_and_change_password(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    assert owner and owner["role"] == "owner"
    assert staf1 and staf1["role"] == "sales"
    assert staf2 and staf2["role"] == "pajak"
    assert ppic and ppic["role"] == "ppic"
    assert services.login_user("sales", "123") is None
    assert services.login_user("pajak", "123") is None
    assert services.login_user("owner", "salah") is None

    ok, _ = services.ganti_password(owner, "salah", "baru123")
    assert not ok
    ok, _ = services.ganti_password(owner, "123", "12")  # too short
    assert not ok
    ok, _ = services.ganti_password(owner, "123", "baru123")
    assert ok
    assert services.login_user("owner", "123") is None
    assert services.login_user("owner", "baru123") is not None


def test_legacy_username_migration_sales_pajak_to_staf1_staf2(tmp_path, monkeypatch):
    """Existing databases with 'sales' & 'pajak' automatically migrate to 'staf 1' & 'staf 2'."""
    db_file = tmp_path / "legacy_users.db"
    eng = models.create_erp_engine(f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setattr(models, "engine", eng)
    models.SQLModel.metadata.create_all(eng)
    with Session(eng) as session:
        session.add_all([
            models.User(username="owner", password_hash=models.hash_pwd("123"), nama_lengkap="Owner", role="owner"),
            models.User(username="sales", password_hash=models.hash_pwd("123"), nama_lengkap="Sales", role="sales"),
            models.User(username="pajak", password_hash=models.hash_pwd("123"), nama_lengkap="Pajak", role="pajak"),
            models.User(username="ppic", password_hash=models.hash_pwd("123"), nama_lengkap="PPIC", role="ppic"),
        ])
        session.commit()

    models.init_database(eng)

    assert services.login_user("staf 1", "123")["role"] == "sales"
    assert services.login_user("staf 2", "123")["role"] == "pajak"
    assert services.login_user("sales", "123") is None
    assert services.login_user("pajak", "123") is None
    eng.dispose()


def test_user_management_rbac(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")

    created, _ = services.buat_user(staf1, "baru", "pass123", "Staf Baru", "ppic")
    assert created is None  # non-owner blocked

    created, _ = services.buat_user(owner, "staf 3", "pass123", "Staf PPIC 2", "ppic")
    assert created is not None

    dup, _ = services.buat_user(owner, "staf 3", "pass123", "Dup", "ppic")
    assert dup is None

    bad_role, _ = services.buat_user(owner, "badrole", "pass123", "Bad", "superadmin")
    assert bad_role is None

    # Only Owner can rename display names (non-owner blocked even for themselves)
    denied_self, _ = services.ubah_nama_user(staf1, staf1["id"], "Budi Santoso")
    assert denied_self is None
    denied_other, _ = services.ubah_nama_user(staf1, owner["id"], "Hack")
    assert denied_other is None
    upd_by_owner, _ = services.ubah_nama_user(owner, staf1["id"], "Rina Wijaya")
    assert upd_by_owner is not None and upd_by_owner.nama_lengkap == "Rina Wijaya"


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


# --- 2. COMPANY PROFILE & LOGO TESTS ---
def test_company_profile_default_and_logo_upload(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")

    profile = services.get_company_profile()
    assert profile.nama_perusahaan == "PT MANNA ENGINEERING TEKNIK INDONESIA"
    assert "GALAXI RAYA" in profile.alamat
    assert "17147" in profile.alamat

    # Default bundled Manna logo exists
    default_logo = models.resolve_company_logo_path(profile)
    assert default_logo is not None and default_logo.is_file()
    assert default_logo.name == "logo_manna.png"

    # Non-owner blocked from editing company profile or logo
    denied, _ = services.update_company_profile(staf1, {"nama_perusahaan": "PT X", "alamat": "Jl X"})
    assert denied is None

    # Owner updates profile with contact & bank details
    updated, msg = services.update_company_profile(
        owner,
        {
            "nama_perusahaan": profile.nama_perusahaan,
            "alamat": profile.alamat,
            "telepon": "021-8240-1234",
            "email": "admin@mannaengineering.co.id",
            "npwp": "01.234.567.8-432.000",
            "rekening_bank": "BCA 123-456-7890 a.n. PT MANNA ENGINEERING TEKNIK INDONESIA",
        },
    )
    assert updated is not None, msg
    assert updated.rekening_bank.startswith("BCA")

    # Create a large valid PNG in memory and test resizing & saving
    big_img = Image.new("RGBA", (1200, 1200), (120, 200, 50, 255))
    buf = io.BytesIO()
    big_img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    denied_logo, _ = services.simpan_logo_perusahaan(staf1, "logo.png", png_bytes)
    assert denied_logo is None

    fname, lmsg = services.simpan_logo_perusahaan(owner, "custom_logo.png", png_bytes)
    assert fname == "company_logo.png", lmsg
    saved_logo = models.resolve_company_logo_path(services.get_company_profile())
    assert saved_logo.name == "company_logo.png"
    with Image.open(saved_logo) as resized:
        assert resized.size[0] <= 600 and resized.size[1] <= 600


# --- 3. MASTER CUSTOMER TESTS ---
def test_customer_crud_and_rbac(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    ppic = services.login_user("ppic", "123")

    # PPIC cannot add customer
    c, _ = services.buat_customer(ppic, {"kode_klien": "CL-1", "nama_perusahaan": "PT A"})
    assert c is None

    c, _ = services.buat_customer(staf1, {"kode_klien": "CL-001", "nama_perusahaan": "PT Maju Presisi", "npwp": "01.234.567.8-901.000"})
    assert c is not None

    # Duplicate rejected gracefully
    dup, _ = services.buat_customer(staf1, {"kode_klien": "CL-001", "nama_perusahaan": "PT Lain"})
    assert dup is None

    # PPIC cannot edit customer; Owner and Staf 1/2 can edit customer
    assert services.edit_customer(ppic, c.id, {"kode_klien": "CL-001", "nama_perusahaan": "Hack"})[0] is None
    edited, emsg = services.edit_customer(
        owner,
        c.id,
        {
            "kode_klien": "CL-001",
            "nama_perusahaan": "PT Maju Presisi Utama",
            "npwp": "01.234.567.8-901.000",
            "telepon": "021-88889999",
            "alamat": "Jl. Industri Baru No. 88, Bekasi",
        },
    )
    assert edited is not None, emsg
    assert edited.nama_perusahaan == "PT Maju Presisi Utama"
    assert services.cari_alamat_klien("PT Maju Presisi Utama") == "Jl. Industri Baru No. 88, Bekasi"

    # Only owner can delete
    ok, _ = services.hapus_customer(staf1, c.id)
    assert not ok
    ok, _ = services.hapus_customer(owner, c.id)
    assert ok
    assert services.daftar_customer() == []


# --- 4. SALES QUOTATION & PPH 21 TESTS ---
def test_sales_quotation_lifecycle_and_validation(erp_env):
    staf2 = services.login_user("staf 2", "123")
    staf1 = services.login_user("staf 1", "123")

    # Staf 1 (sales) cannot create quotation
    sq_denied, _ = services.buat_penawaran(
        staf1,
        {"no_penawaran": "SQ-001", "nama_klien": "PT A", "deskripsi_jasa": "CNC", "qty": 2, "harga_satuan": 1000},
    )
    assert sq_denied is None

    # Validation checks
    bad_qty, _ = services.buat_penawaran(
        staf2,
        {"no_penawaran": "SQ-BAD", "nama_klien": "PT A", "deskripsi_jasa": "CNC", "qty": 0, "harga_satuan": 1000},
    )
    assert bad_qty is None

    sq, _ = services.buat_penawaran(
        staf2,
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
        staf2,
        {"no_penawaran": "SQ-001", "nama_klien": "PT B", "deskripsi_jasa": "CNC", "qty": 1, "harga_satuan": 100},
    )
    assert dup is None

    # Cancel quotation works on Open
    sq2, _ = services.buat_penawaran(
        staf2,
        {"no_penawaran": "SQ-002", "nama_klien": "PT C", "deskripsi_jasa": "Las", "qty": 1, "harga_satuan": 500_000},
    )
    ok, _ = services.batalkan_penawaran(staf2, sq2.id)
    assert ok
    ok2, _ = services.batalkan_penawaran(staf2, sq2.id)
    assert not ok2


def test_pph21_crud_and_validation(erp_env):
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    denied, _ = services.buat_pph21(
        ppic,
        {"periode": "2026-12", "nama_penerima": "Budi", "kategori": "Karyawan Tetap", "penghasilan_bruto": 8_000_000, "potongan_pph21": 200_000},
    )
    assert denied is None

    bad_period, _ = services.buat_pph21(
        staf2,
        {"periode": "2026-13", "nama_penerima": "Budi", "kategori": "Karyawan Tetap", "penghasilan_bruto": 8_000_000, "potongan_pph21": 200_000},
    )
    assert bad_period is None

    rec, _ = services.buat_pph21(
        staf2,
        {"periode": "2026-12", "nama_penerima": "Budi Santoso", "kategori": "Karyawan Tetap", "penghasilan_bruto": 8_000_000, "potongan_pph21": 250_000},
    )
    assert rec is not None

    ok, _ = services.hapus_pph21(staf2, rec.id)
    assert ok


# --- 5. JOB ORDER, PAYMENT, SURAT JALAN & PPIC END-TO-END ---
def test_sap_flow_end_to_end(erp_env):
    owner = services.login_user("owner", "123")
    staf2 = services.login_user("staf 2", "123")
    staf1 = services.login_user("staf 1", "123")
    ppic = services.login_user("ppic", "123")

    # 1) Create Quotation
    sq, _ = services.buat_penawaran(
        staf2,
        {
            "no_penawaran": "SQ/2026/001",
            "nama_klien": "PT Astra Komponen",
            "deskripsi_jasa": "CNC Milling Flange Ø120 × 25mm ±0.02",
            "qty": 20,
            "harga_satuan": 500_000,
        },
    )
    assert sq.status == "Open"

    # 2) Staf 1 blocked from inputting PO Masuk; Staf 2 converts Quotation to PO (with slash in PO number!)
    denied_po, _ = services.buat_job_order(
        staf1,
        {
            "no_po": "PO-DENIED",
            "nama_klien": "PT X",
            "deskripsi_jasa": "Test",
            "qty_order": 1,
            "harga_satuan": 1000,
            "deadline": str(date.today()),
        },
    )
    assert denied_po is None

    jo, msg = services.buat_job_order(
        staf2,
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
        staf2,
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
    over, _ = services.catat_pembayaran(staf1, jo.id, 8_000_000)
    assert over is None
    paid, _ = services.catat_pembayaran(staf1, jo.id, 7_000_000)
    assert paid is not None
    assert paid.dp_masuk == 10_000_000
    assert paid.status_bayar == "Lunas"

    # 4) PPIC updates stage and HPP (sales cannot update PPIC)
    denied_ppic, _ = services.update_progress_ppic(staf1, jo.id, "Produksi", 1_000_000)
    assert denied_ppic is None

    bad_stage, _ = services.update_progress_ppic(ppic, jo.id, "InvalidStage", 0)
    assert bad_stage is None

    neg_hpp, _ = services.update_progress_ppic(ppic, jo.id, "Produksi", -500)
    assert neg_hpp is None

    upd, _ = services.update_progress_ppic(ppic, jo.id, "Produksi", 2_500_000)
    assert upd.stage_ppic == "Produksi"
    assert upd.hpp_aktual == 2_500_000

    # 5) Surat Jalan partial + full -> auto Selesai
    bad_sj, _ = services.proses_surat_jalan(staf1, jo.id, 25)
    assert bad_sj is None

    sj1, _ = services.proses_surat_jalan(staf1, jo.id, 8)
    assert sj1.open_qty == 12
    assert sj1.stage_ppic == "Produksi"

    sj2, _ = services.proses_surat_jalan(staf1, jo.id, 12)
    assert sj2.open_qty == 0
    assert sj2.stage_ppic == "Selesai"

    # 6) Export Excel (owner only)
    denied_xls, _ = services.export_laporan_excel(staf1)
    assert denied_xls is None

    xlsx_bytes, _ = services.export_laporan_excel(owner)
    assert xlsx_bytes is not None
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Laba Rugi Job Order", "Penawaran", "Pajak PPh 21", "Buku Kas", "Audit Log"]
    ws1 = wb["Laba Rugi Job Order"]
    assert ws1.cell(row=2, column=1).value == "PO/2026/001"
    assert ws1.cell(row=2, column=13).value == 7_500_000  # 10M - 2.5M HPP


# --- 6. SAFE FILE UPLOAD & PATH TRAVERSAL PROTECTION ---
def test_upload_security_and_cleanup(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")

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

    # Create PO linked to uploaded image (Staf 2), then owner deletes PO -> image cleaned up
    staf2 = services.login_user("staf 2", "123")
    jo, _ = services.buat_job_order(
        staf2,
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

    ok_denied, _ = services.hapus_job_order(staf1, jo.id)
    assert not ok_denied

    ok_del, _ = services.hapus_job_order(owner, jo.id)
    assert ok_del
    assert not (Path(models.UPLOAD_DIR) / fname2).exists()


# --- 7. PDF GENERATION WITH COMPANY LETTERHEAD, LOGO & UNICODE ---
def test_pdf_generation_with_logo_letterhead_and_unicode(erp_env):
    owner = services.login_user("owner", "123")
    staf2 = services.login_user("staf 2", "123")
    staf1 = services.login_user("staf 1", "123")

    services.update_company_profile(
        owner,
        {
            "nama_perusahaan": models.DEFAULT_COMPANY_NAME,
            "alamat": models.DEFAULT_COMPANY_ADDRESS,
            "telepon": "021-8240-9999",
            "rekening_bank": "Bank Mandiri 156-00-1234567-8 a.n. PT MANNA ENGINEERING TEKNIK INDONESIA",
        },
    )

    long_unicode_desc = (
        "Pembuatan Poros Presisi Ø85 × 450mm toleransi ±0.01mm suhu 20°C — "
        "Material SUS304 dengan finishing grinding halus untuk mesin produksi utama"
    )
    sq, _ = services.buat_penawaran(
        staf2,
        {
            "no_penawaran": "SQ-UNI-01",
            "nama_klien": "PT Presisi Nusantara",
            "deskripsi_jasa": long_unicode_desc,
            "qty": 3,
            "harga_satuan": 2_500_000,
        },
    )
    jo, _ = services.buat_job_order(
        staf2,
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
        # Embedded logo PNG makes the PDF substantially larger than text-only
        assert len(blob) > 10_000

    with pytest.raises(ValueError):
        pdf_gen.generate_dokumen_pdf(jo, "UNKNOWN")


# --- 8. KAS HARIAN (STAF 1) & AKUNTANSI GLOBAL (STAF 2 / OWNER) ---
def test_kas_harian_and_akuntansi_global(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    # PPIC blocked from recording cash transactions
    denied_ppic, _ = services.buat_transaksi_kas(
        ppic,
        {"jenis": "Pengeluaran", "kategori": "Operasional Harian", "keterangan": "Beli kopi", "nominal": 50_000},
    )
    assert denied_ppic is None

    # Staf 1 records daily cash income & expense -> status Pending
    tx1, msg1 = services.buat_transaksi_kas(
        staf1,
        {
            "tanggal": "2026-12-01",
            "jenis": "Pemasukan",
            "kategori": "Pembayaran Klien / DP",
            "metode_bayar": "Tunai / Kas",
            "keterangan": "Terima kas awal operasional & DP tunai",
            "nominal": 5_000_000,
        },
    )
    assert tx1 is not None, msg1
    assert tx1.sumber == "Kas Harian"
    assert tx1.status_verifikasi == "Pending"

    tx2, msg2 = services.buat_transaksi_kas(
        staf1,
        {
            "tanggal": "2026-12-02",
            "jenis": "Pengeluaran",
            "kategori": "Pembelian Bahan/Material",
            "metode_bayar": "Tunai / Kas",
            "keterangan": "Beli plat besi dan baut",
            "nominal": 1_250_000,
        },
    )
    assert tx2 is not None, msg2

    # Staf 1 cannot verify own transactions or export global accounting Excel
    v_denied, _ = services.verifikasi_transaksi_kas(staf1, tx1.id)
    assert v_denied is None
    xls_denied, _ = services.export_akuntansi_global_excel(staf1)
    assert xls_denied is None

    # Staf 2 (Akuntansi Global) verifies tx1 and adds a bank transfer expense (auto-verified)
    tx1_verif, _ = services.verifikasi_transaksi_kas(staf2, tx1.id)
    assert tx1_verif is not None
    assert tx1_verif.status_verifikasi == "Terverifikasi"
    assert tx1_verif.diverifikasi_oleh == "staf 2"

    # Once verified, Staf 1 cannot delete tx1, but can still delete pending tx2 if desired
    del_verif_denied, _ = services.hapus_transaksi_kas(staf1, tx1.id)
    assert not del_verif_denied

    tx3, _ = services.buat_transaksi_kas(
        staf2,
        {
            "tanggal": "2026-12-03",
            "jenis": "Pengeluaran",
            "kategori": "Pajak & Administrasi",
            "metode_bayar": "Transfer Bank",
            "keterangan": "Setor PPN & administrasi bank",
            "nominal": 750_000,
        },
    )
    assert tx3 is not None
    assert tx3.sumber == "Akuntansi Global"
    assert tx3.status_verifikasi == "Terverifikasi"

    # Verify running balance (latest first in daftar_transaksi_kas)
    rows = services.daftar_transaksi_kas("2026-12")
    assert len(rows) == 3
    assert rows[0]["id"] == tx3.id
    assert rows[0]["saldo_berjalan"] == 3_000_000.0  # 5,000,000 - 1,250,000 - 750,000
    assert rows[1]["saldo_berjalan"] == 3_750_000.0
    assert rows[2]["saldo_berjalan"] == 5_000_000.0

    # Verify global summary
    summary = services.ringkasan_akuntansi_global("2026-12")
    assert summary["total_pemasukan"] == 5_000_000.0
    assert summary["total_pengeluaran"] == 2_000_000.0
    assert summary["saldo_bersih"] == 3_000_000.0
    assert summary["saldo_tunai"] == 3_750_000.0
    assert summary["saldo_bank"] == -750_000.0
    assert summary["pending_verifikasi"] == 1  # tx2 masih Pending

    # Export Excel Akuntansi Global (allowed for Staf 2)
    xlsx_bytes, _ = services.export_akuntansi_global_excel(staf2, "2026-12")
    assert xlsx_bytes is not None
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Ringkasan Keuangan", "Buku Kas & Jurnal", "Rekap Kategori", "Piutang & PO", "PO Supplier", "Pajak PPh 21"]

    # Export PDF Buku Kas with PT Manna letterhead & logo
    pdf_bytes = pdf_gen.generate_laporan_kas_pdf(rows, summary, judul="LAPORAN AKUNTANSI GLOBAL")
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 10_000

    # Owner can delete verified entry
    ok_owner_del, _ = services.hapus_transaksi_kas(owner, tx1.id)
    assert ok_owner_del


def test_get_lan_urls_format():
    urls = services.get_lan_urls(8080)
    assert len(urls) >= 1
    for url in urls:
        assert url.startswith("http://")
        assert url.endswith(":8080")
        assert "169.254." not in url


# --- 9. PO SUPPLIER & REKAP PIUTANG (SUPPLIER & CUSTOMER) ---
def test_po_supplier_and_rekap_piutang(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    # Staf 2 & PPIC cannot create PO Supplier
    denied_s2, _ = services.buat_po_supplier(
        staf2,
        {"no_po_supplier": "PO-SUP-X", "nama_supplier": "CV Baja", "deskripsi_barang": "Plat", "qty": 2, "harga_satuan": 500_000, "jatuh_tempo": str(date.today())},
    )
    assert denied_s2 is None
    denied_ppic, _ = services.buat_po_supplier(
        ppic,
        {"no_po_supplier": "PO-SUP-X", "nama_supplier": "CV Baja", "deskripsi_barang": "Plat", "qty": 2, "harga_satuan": 500_000, "jatuh_tempo": str(date.today())},
    )
    assert denied_ppic is None

    # Staf 2 inputs Customer PO (for Rekap Piutang Customer)
    jo, msg_jo = services.buat_job_order(
        staf2,
        {
            "no_po": "PO-CUST-01",
            "nama_klien": "PT Klien Utama",
            "deskripsi_jasa": "Fabrikasi Rangka",
            "qty_order": 4,
            "harga_satuan": 2_000_000,
            "dp_masuk": 2_000_000,
            "deadline": str(date.today() - timedelta(days=1)),  # overdue
        },
    )
    assert jo is not None, msg_jo

    # Staf 1 creates PO Supplier linked to Customer PO with 11% PPN & partial DP
    po_sup, msg_sup = services.buat_po_supplier(
        staf1,
        {
            "no_po_supplier": "PO-SUP/2026/001",
            "nama_supplier": "CV Baja Makmur",
            "kontak_supplier": "021-8899-0011",
            "referensi_po_customer": "PO-CUST-01",
            "deskripsi_barang": "Plat SUS304 tebal 5mm (1200×2400mm)",
            "qty": 5,
            "satuan": "lembar",
            "harga_satuan": 1_000_000,
            "ppn_persen": 11.0,
            "dibayar": 1_550_000,
            "jatuh_tempo": str(date.today() + timedelta(days=14)),
        },
    )
    assert po_sup is not None, msg_sup
    assert po_sup.total_nilai == 5_550_000.0
    assert po_sup.status_bayar == "DP / Sebagian"

    # Reject duplicate & overpayment
    dup_sup, _ = services.buat_po_supplier(
        staf1,
        {"no_po_supplier": "PO-SUP/2026/001", "nama_supplier": "CV Lain", "deskripsi_barang": "Baut", "qty": 1, "harga_satuan": 1000, "jatuh_tempo": str(date.today())},
    )
    assert dup_sup is None
    over_sup, _ = services.catat_pembayaran_supplier(staf1, po_sup.id, 5_000_000)
    assert over_sup is None

    # Check Rekap Piutang Supplier & Customer before full payment
    r_sup = services.rekap_piutang_supplier()
    assert r_sup["total_nilai"] == 5_550_000.0
    assert r_sup["total_dibayar"] == 1_550_000.0
    assert r_sup["total_sisa"] == 4_000_000.0
    assert r_sup["belum_lunas_count"] == 1
    assert r_sup["per_supplier"][0]["nama_supplier"] == "CV Baja Makmur"

    r_cust = services.rekap_piutang_customer()
    assert r_cust["total_nilai"] == 8_000_000.0
    assert r_cust["total_terbayar"] == 2_000_000.0
    assert r_cust["total_piutang"] == 6_000_000.0
    assert r_cust["overdue_count"] == 1

    # Pay remaining supplier balance -> Lunas & update delivery status -> Diterima
    paid_sup, _ = services.catat_pembayaran_supplier(staf1, po_sup.id, 4_000_000)
    assert paid_sup.status_bayar == "Lunas"
    recv_sup, _ = services.update_status_barang_supplier(staf1, po_sup.id, "Diterima")
    assert recv_sup.status_barang == "Diterima"

    # Generate PDF PO Supplier with PT Manna letterhead & logo
    po_sup_pdf = pdf_gen.generate_po_supplier_pdf(paid_sup)
    assert po_sup_pdf.startswith(b"%PDF-")
    assert len(po_sup_pdf) > 10_000

    # Global accounting includes PO Supplier totals
    acc_sum = services.ringkasan_akuntansi_global()
    assert acc_sum["total_po_supplier"] == 5_550_000.0
    assert acc_sum["total_sisa_supplier"] == 0.0

    # Staf 2 & PPIC cannot delete PO Supplier; Staf 1 & Owner can delete
    del_denied_s2, _ = services.hapus_po_supplier(staf2, po_sup.id)
    assert not del_denied_s2
    del_denied_ppic, _ = services.hapus_po_supplier(ppic, po_sup.id)
    assert not del_denied_ppic
    del_ok, _ = services.hapus_po_supplier(staf1, po_sup.id)
    assert del_ok


# --- 10. MULTI-ITEM PO, SPESIFIKASI PRODUK, EDIT & HAPUS PO ---
def test_multi_item_po_edit_delete_and_pdf(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    # 1) Staf 2 creates a multi-item Customer PO with Spesifikasi Produk
    jo, msg = services.buat_job_order(
        staf2,
        {
            "no_po": "PO-MULTI-01",
            "nama_klien": "PT Maju Presisi",
            "deadline": str(date.today() + timedelta(days=10)),
            "dp_masuk": 2_000_000,
            "items": [
                {
                    "nama_item": "Shaft Stainless",
                    "spesifikasi": "SUS304 Dia. 32mm x 450mm, toleransi ±0.02mm",
                    "qty": 5,
                    "satuan": "pcs",
                    "harga_satuan": 600_000,
                },
                {
                    "nama_item": "Flange Mounting",
                    "spesifikasi": "SS400 tebal 12mm, 6 lubang M10, powder coating",
                    "qty": 10,
                    "satuan": "pcs",
                    "harga_satuan": 250_000,
                },
            ],
        },
    )
    assert jo is not None, msg
    assert jo.qty_order == 15
    assert jo.open_qty == 15
    assert jo.total_nilai_po == 5_500_000.0
    assert "+1 item lainnya" in jo.deskripsi_jasa
    assert "SUS304" in jo.spesifikasi_produk
    assert "SS400" in jo.spesifikasi_produk
    parsed_items = services.get_job_order_items(jo)
    assert len(parsed_items) == 2

    # Partial shipment of 4 units
    jo_shipped, _ = services.proses_surat_jalan(staf1, jo.id, 4)
    assert jo_shipped.open_qty == 11

    # Staf 1 & PPIC cannot edit or delete Customer PO
    ed_denied, _ = services.edit_job_order(
        staf1,
        jo.id,
        {"no_po": "PO-MULTI-01", "nama_klien": "PT Maju Presisi", "deadline": str(date.today()), "items": parsed_items},
    )
    assert ed_denied is None
    del_denied, _ = services.hapus_job_order(staf1, jo.id)
    assert not del_denied

    # Cannot reduce total qty below already-shipped qty (4)
    bad_qty, _ = services.edit_job_order(
        staf2,
        jo.id,
        {
            "no_po": "PO-MULTI-01",
            "nama_klien": "PT Maju Presisi",
            "deadline": str(date.today() + timedelta(days=12)),
            "dp_masuk": 2_000_000,
            "items": [{"nama_item": "Shaft Stainless", "spesifikasi": "SUS304", "qty": 3, "satuan": "pcs", "harga_satuan": 1_000_000}],
        },
    )
    assert bad_qty is None

    # Staf 2 edits PO: adds a 3rd item and updates specs -> open_qty adjusts cleanly (20 - 4 = 16)
    jo_edited, msg_ed = services.edit_job_order(
        staf2,
        jo.id,
        {
            "no_po": "PO-MULTI-01-REV",
            "nama_klien": "PT Maju Presisi",
            "deadline": str(date.today() + timedelta(days=14)),
            "dp_masuk": 2_000_000,
            "items": [
                *parsed_items,
                {
                    "nama_item": "Bushing Bronze",
                    "spesifikasi": "Bronze C93200 OD 40mm ID 32mm",
                    "qty": 5,
                    "satuan": "set",
                    "harga_satuan": 300_000,
                },
            ],
        },
    )
    assert jo_edited is not None, msg_ed
    assert jo_edited.no_po == "PO-MULTI-01-REV"
    assert jo_edited.qty_order == 20
    assert jo_edited.open_qty == 16
    assert jo_edited.total_nilai_po == 7_000_000.0
    assert len(services.get_job_order_items(jo_edited)) == 3

    # Multi-item Invoice & Surat Jalan PDFs render cleanly
    inv_pdf = pdf_gen.generate_dokumen_pdf(jo_edited, "INVOICE")
    sj_pdf = pdf_gen.generate_dokumen_pdf(jo_edited, "SURAT JALAN", qty_kirim=4)
    assert inv_pdf.startswith(b"%PDF-") and len(inv_pdf) > 10_000
    assert sj_pdf.startswith(b"%PDF-") and len(sj_pdf) > 10_000

    # Staf 2 can delete Customer PO
    ok_del_jo, _ = services.hapus_job_order(staf2, jo_edited.id)
    assert ok_del_jo

    # 2) Staf 1 creates & edits multi-item PO Supplier with PPN
    po_sup, msg_s = services.buat_po_supplier(
        staf1,
        {
            "no_po_supplier": "PO-SUP-MULTI-01",
            "nama_supplier": "PT Logam Nusantara",
            "jatuh_tempo": str(date.today() + timedelta(days=14)),
            "ppn_persen": 11.0,
            "dibayar": 1_000_000,
            "items": [
                {"nama_item": "AS SUS304", "spesifikasi": "Dia. 35mm panjang 6m", "qty": 2, "satuan": "batang", "harga_satuan": 1_500_000},
                {"nama_item": "Plat SS400", "spesifikasi": "Tebal 12mm x 1200x2400mm", "qty": 1, "satuan": "lembar", "harga_satuan": 2_000_000},
            ],
        },
    )
    assert po_sup is not None, msg_s
    assert po_sup.qty == 3
    assert po_sup.total_nilai == 5_550_000.0  # 5,000,000 + 11%
    assert len(services.get_po_supplier_items(po_sup)) == 2

    # Staf 2 & PPIC blocked from editing PO Supplier
    assert services.edit_po_supplier(staf2, po_sup.id, {"no_po_supplier": "X", "nama_supplier": "Y", "jatuh_tempo": str(date.today()), "items": services.get_po_supplier_items(po_sup)})[0] is None
    assert services.edit_po_supplier(ppic, po_sup.id, {"no_po_supplier": "X", "nama_supplier": "Y", "jatuh_tempo": str(date.today()), "items": services.get_po_supplier_items(po_sup)})[0] is None

    # Staf 1 edits PO Supplier -> adds 3rd item
    po_sup_ed, msg_se = services.edit_po_supplier(
        staf1,
        po_sup.id,
        {
            "no_po_supplier": "PO-SUP-MULTI-01-REV",
            "nama_supplier": "PT Logam Nusantara",
            "jatuh_tempo": str(date.today() + timedelta(days=20)),
            "ppn_persen": 11.0,
            "dibayar": 1_000_000,
            "status_barang": "Diterima Sebagian",
            "items": [
                *services.get_po_supplier_items(po_sup),
                {"nama_item": "Baut M10", "spesifikasi": "SUS304 panjang 40mm + mur", "qty": 100, "satuan": "pcs", "harga_satuan": 5_000},
            ],
        },
    )
    assert po_sup_ed is not None, msg_se
    assert po_sup_ed.no_po_supplier == "PO-SUP-MULTI-01-REV"
    assert po_sup_ed.qty == 103
    assert po_sup_ed.total_nilai == 6_105_000.0  # 5,500,000 + 11%
    assert po_sup_ed.status_barang == "Diterima Sebagian"

    sup_pdf = pdf_gen.generate_po_supplier_pdf(po_sup_ed)
    assert sup_pdf.startswith(b"%PDF-") and len(sup_pdf) > 10_000

    # Owner can also delete PO Supplier
    assert services.hapus_po_supplier(owner, po_sup_ed.id)[0] is True


# --- 11. CETAK FORM JADI (PRE-PRINTED A4 CENTERED) & TERBILANG ---
def test_preprinted_forms_terbilang_and_calibration(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")

    # Terbilang Indonesia accuracy
    assert pdf_gen.terbilang_rupiah(0) == "Nol Rupiah"
    assert pdf_gen.terbilang_rupiah(150_000) == "Seratus Lima Puluh Ribu Rupiah"
    assert pdf_gen.terbilang_rupiah(7_936_500) == "Tujuh Juta Sembilan Ratus Tiga Puluh Enam Ribu Lima Ratus Rupiah"

    # Save customer address & calibration offsets
    services.buat_customer(owner, {"kode_klien": "CL-PRE", "nama_perusahaan": "PT Preprint", "alamat": "Kawasan Industri Bekasi Blok A1"})
    prof, msg_p = services.update_company_profile(
        owner,
        {
            "nama_perusahaan": models.DEFAULT_COMPANY_NAME,
            "alamat": models.DEFAULT_COMPANY_ADDRESS,
            "rekening_bank": "BCA 123-456-7890",
            "offset_po_x": 1.5,
            "offset_po_y": -1.0,
            "offset_sj_x": 0.5,
            "offset_sj_y": 0.0,
            "offset_inv_x": -1.0,
            "offset_inv_y": 2.0,
        },
    )
    assert prof is not None, msg_p
    assert prof.offset_inv_x == -1.0 and prof.offset_inv_y == 2.0

    # Out-of-range calibration offset rejected
    bad_prof, _ = services.update_company_profile(
        owner,
        {"nama_perusahaan": models.DEFAULT_COMPANY_NAME, "alamat": models.DEFAULT_COMPANY_ADDRESS, "offset_inv_x": 99.0},
    )
    assert bad_prof is None

    jo, _ = services.buat_job_order(
        staf2,
        {
            "no_po": "PO-PRE-01",
            "nama_klien": "PT Preprint",
            "deadline": str(date.today() + timedelta(days=5)),
            "dp_masuk": 1_000_000,
            "items": [
                {"nama_item": "Shaft CNC", "spesifikasi": "SUS304 Dia.32mm", "qty": 4, "satuan": "pcs", "harga_satuan": 500_000},
                {"nama_item": "Flange", "spesifikasi": "SS400 t=12mm", "qty": 6, "satuan": "pcs", "harga_satuan": 200_000},
            ],
        },
    )
    po_sup, _ = services.buat_po_supplier(
        staf1,
        {
            "no_po_supplier": "PO-SUP-PRE-01",
            "nama_supplier": "CV Baja Preprint",
            "kontak_supplier": "Cikarang 021-89001122",
            "referensi_po_customer": "PO-PRE-01",
            "jatuh_tempo": str(date.today() + timedelta(days=10)),
            "ppn_persen": 11.0,
            "items": [
                {"nama_item": "AS SUS304", "spesifikasi": "Dia.35mm x 6m", "qty": 2, "satuan": "btg", "harga_satuan": 1_000_000},
            ],
        },
    )

    po_form_pdf = pdf_gen.generate_po_supplier_preprinted_pdf(po_sup, company=prof)
    sj_form_pdf = pdf_gen.generate_surat_jalan_preprinted_pdf(jo, qty_kirim=4, no_pol="B 1234 XYZ", company=prof)
    inv_form_pdf = pdf_gen.generate_invoice_preprinted_pdf(jo, ppn_persen=11.0, company=prof)

    for pdf_b in (po_form_pdf, sj_form_pdf, inv_form_pdf):
        assert pdf_b.startswith(b"%PDF-")
        # Text-only pre-printed overlay PDFs stay ultra-lightweight (< 10 KB, no embedded logo raster!)
        assert 500 < len(pdf_b) < 10_000


# --- 12. PPIC PROGRESS SCHEDULE PER CUSTOMER & EXPORT PDF A4 LANDSCAPE ---
def test_ppic_progress_schedule_per_customer_and_pdf(erp_env):
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    # Staf 2 inputs multi-item POs across two customers
    jo_a, _ = services.buat_job_order(
        staf2,
        {
            "no_po": "PO 00356",
            "nama_klien": "PT. ELANGPERDANA TYRE INDUSTRI",
            "deadline": "2026-08-21",
            "items": [
                {"nama_item": "SPACER DRUM R17 JYE W 110", "spesifikasi": "SUS304", "qty": 1, "satuan": "set", "harga_satuan": 5_000_000},
                {"nama_item": "SPACER DRUM R16 JYE W 80", "spesifikasi": "SUS304", "qty": 1, "satuan": "set", "harga_satuan": 4_500_000},
            ],
        },
    )
    jo_b, _ = services.buat_job_order(
        staf2,
        {
            "no_po": "PO 00999",
            "nama_klien": "PT. ABADI MOTOR",
            "deadline": "2026-12-20",
            "items": [
                {"nama_item": "SHAFT DRIVE", "spesifikasi": "S45C", "qty": 4, "satuan": "pcs", "harga_satuan": 750_000},
            ],
        },
    )
    assert jo_a is not None and jo_b is not None

    # Staf 1 cannot update PPIC item progress; invalid percentage (>100) rejected
    denied, _ = services.update_ppic_item_progress(staf1, jo_a.id, [{"re_schedule": "11-Dec-26", "progress_persen": 60, "keterangan": "OK"}])
    assert denied is None
    bad_pct, _ = services.update_ppic_item_progress(ppic, jo_a.id, [{"re_schedule": "11-Dec-26", "progress_persen": 150, "keterangan": "X"}])
    assert bad_pct is None

    # PPIC fills Re Schedule, %, and Keterangan per item without changing selling prices!
    upd, msg = services.update_ppic_item_progress(
        ppic,
        jo_a.id,
        [
            {"re_schedule": "11-Dec-26", "progress_persen": 60, "keterangan": "Welding selesai"},
            {"re_schedule": "17-Dec-26", "progress_persen": 50, "keterangan": "Finishing CNC"},
        ],
    )
    assert upd is not None, msg
    assert upd.total_nilai_po == 9_500_000.0  # Selling price untouched!
    items_after = services.get_job_order_items(upd)
    assert items_after[0]["re_schedule"] == "11-Dec-26"
    assert items_after[0]["progress_persen"] == 60
    assert items_after[0]["keterangan"] == "Welding selesai"
    assert items_after[1]["progress_persen"] == 50

    # Grouped by customer alphabetically
    grouped = services.daftar_schedule_per_customer()
    assert list(grouped.keys()) == ["PT. ABADI MOTOR", "PT. ELANGPERDANA TYRE INDUSTRI"]

    # Export A4 Landscape PDF for customer
    sched_pdf = pdf_gen.generate_ppic_progress_schedule_pdf(
        "PT. ELANGPERDANA TYRE INDUSTRI",
        grouped["PT. ELANGPERDANA TYRE INDUSTRI"],
        tanggal_laporan="27 November 2026",
    )
    assert sched_pdf.startswith(b"%PDF-")
    assert len(sched_pdf) > 1_500


def test_penawaran_multi_item_format_manna_and_pdf(erp_env):
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")

    # Multi-item quotation matching PT. MANNA official format
    sq, msg = services.buat_penawaran(
        staf2,
        {
            "no_penawaran": "Ph-MANNA/0204 - VI/2026",
            "tanggal": "2026-06-12",
            "kota": "Bekasi",
            "nama_klien": "PT. AKEBONO BRAKE ASTRA IND",
            "alamat_klien": "Jl. Pegangsaan II Blok A1 Km 1,6\nKelapa Gading Jakarta Utara",
            "pic_klien": "Bp. Kusnadi",
            "departemen_klien": "Purchasing",
            "items": [
                {
                    "item_number": "B0038/ENG/03/26",
                    "no_cs": "CS 0449 C 26",
                    "part_name": "MACHINE AUTO BOOT INSTALL",
                    "type_of_work": "ASSY PART",
                    "qty": 1,
                    "satuan": "UNIT",
                    "harga_satuan": 12_375_000,
                },
                {
                    "item_number": "B0039/ENG/03/26",
                    "no_cs": "CS 0450 C 26",
                    "part_name": "JIG CHECKING CALIPER DISC BRAKE",
                    "type_of_work": "FABRIKASI",
                    "qty": 2,
                    "satuan": "SET",
                    "harga_satuan": 4_000_000,
                },
            ],
            "ppn_persen": 11.0,
            "pph23_persen": 2.0,
            "perkiraan_penyerahan": "30 Hari setelah terima PO",
            "masa_berlaku": "1 Minggu dari penawaran",
            "syarat_pembayaran": "30 Hari",
            "catatan_pajak": "Harga belum termasuk PPN 11%",
            "nama_penandatangan": "Yohanes Susanto",
            "tampilkan_ttd": True,
        },
    )
    assert sq is not None, msg
    items = services.get_quotation_items(sq)
    assert len(items) == 2
    assert sum(it["subtotal"] for it in items) == 20_375_000.0
    assert sq.qty == 3
    assert sq.pic_klien == "Bp. Kusnadi"
    assert sq.departemen_klien == "Purchasing"
    assert sq.nama_penandatangan == "Yohanes Susanto"

    # Staf 1 blocked from editing/deleting quotations
    assert services.update_penawaran(staf1, sq.id, {"no_penawaran": sq.no_penawaran, "nama_klien": sq.nama_klien, "items": items})[0] is None
    assert not services.hapus_penawaran(staf1, sq.id)[0]

    # Staf 2 adds a 3rd Part Name row via update_penawaran
    updated, msg_u = services.update_penawaran(
        staf2,
        sq.id,
        {
            "no_penawaran": sq.no_penawaran,
            "tanggal": "2026-06-12",
            "kota": "Bekasi",
            "nama_klien": sq.nama_klien,
            "alamat_klien": sq.alamat_klien,
            "pic_klien": sq.pic_klien,
            "departemen_klien": sq.departemen_klien,
            "items": [
                *items,
                {
                    "item_number": "B0040/ENG/03/26",
                    "no_cs": "CS 0451 C 26",
                    "part_name": "SHAFT PRESISI S45C",
                    "type_of_work": "MACHINING",
                    "qty": 5,
                    "satuan": "PCS",
                    "harga_satuan": 500_000,
                },
            ],
            "nama_penandatangan": "Yohanes Susanto",
            "tampilkan_ttd": True,
        },
    )
    assert updated is not None, msg_u
    assert len(services.get_quotation_items(updated)) == 3
    assert sum(it["subtotal"] for it in services.get_quotation_items(updated)) == 22_875_000.0

    # PDF generation from saved model AND from draft dict both succeed cleanly
    pdf_saved = pdf_gen.generate_penawaran_pdf(updated)
    assert pdf_saved.startswith(b"%PDF-") and len(pdf_saved) > 50_000

    draft_many = {
        "no_penawaran": "Ph-MANNA/0999 - XII/2026",
        "tanggal": "2026-12-03",
        "nama_klien": "PT. AKEBONO BRAKE ASTRA IND",
        "items": [
            {
                "item_number": f"B{i:04d}/ENG/12/26",
                "no_cs": f"CS {i:04d} C 26",
                "part_name": f"PRECISION PART COMPONENT #{i} FOR AUTO ASSEMBLY LINE",
                "type_of_work": "MACHINING",
                "qty": i,
                "satuan": "UNIT",
                "harga_satuan": 1_000_000,
            }
            for i in range(1, 26)
        ],
    }
    pdf_many = pdf_gen.generate_penawaran_pdf(draft_many)
    assert pdf_many.startswith(b"%PDF-") and len(pdf_many) > 50_000

    # Delete quotation works for Staf 2
    ok_del, _ = services.hapus_penawaran(staf2, updated.id)
    assert ok_del


def test_master_supplier_crud_po_and_surat_jalan(erp_env):
    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    # PPIC blocked from creating/editing Master Supplier
    sup_denied, _ = services.buat_supplier(ppic, {"kode_supplier": "SUP-X", "nama_supplier": "CV X"})
    assert sup_denied is None

    # Staf 1 creates Master Supplier with full address
    sup, msg = services.buat_supplier(
        staf1,
        {
            "kode_supplier": "SUP-001",
            "nama_supplier": "PT Baja Makmur Sejahtera",
            "pic": "Bp. Hendra",
            "telepon": "021-88991122",
            "npwp": "01.234.567.8-401.000",
            "alamat": "Jl. Raya Narogong Km 12, Bekasi Timur",
        },
    )
    assert sup is not None, msg
    assert services.cari_alamat_supplier("PT Baja Makmur Sejahtera") == "Jl. Raya Narogong Km 12, Bekasi Timur"

    # Duplicate code rejected
    dup, _ = services.buat_supplier(staf2, {"kode_supplier": "SUP-001", "nama_supplier": "Other"})
    assert dup is None

    # Staf 1 edits supplier address
    sup_upd, msg_u = services.edit_supplier(
        staf1,
        sup.id,
        {
            "kode_supplier": "SUP-001",
            "nama_supplier": "PT Baja Makmur Sejahtera",
            "pic": "Bp. Hendra",
            "telepon": "021-88991122",
            "alamat": "Kawasan Industri Jababeka Blok C-15, Cikarang",
        },
    )
    assert sup_upd is not None, msg_u
    assert services.cari_alamat_supplier("PT Baja Makmur Sejahtera") == "Kawasan Industri Jababeka Blok C-15, Cikarang"

    # Non-owner cannot delete Master Supplier
    assert not services.hapus_supplier(staf1, sup.id)[0]

    # Creating PO Supplier auto-fills alamat_supplier from Master Supplier when omitted
    po_sup, msg_p = services.buat_po_supplier(
        staf1,
        {
            "no_po_supplier": "PO-SUP-ADDR-01",
            "nama_supplier": "PT Baja Makmur Sejahtera",
            "kontak_supplier": "Bp. Hendra / 021-88991122",
            "jatuh_tempo": str(date.today() + timedelta(days=14)),
            "items": [
                {
                    "nama_item": "Plat S45C",
                    "spesifikasi": "Tebal 20mm x 1000x2000mm",
                    "qty": 2,
                    "satuan": "lembar",
                    "harga_satuan": 2_000_000,
                }
            ],
        },
    )
    assert po_sup is not None, msg_p
    assert po_sup.alamat_supplier == "Kawasan Industri Jababeka Blok C-15, Cikarang"

    # PO Supplier PDFs (Form Jadi & Kop) and Surat Jalan ke Supplier PDFs (Form Jadi & Kop) all succeed
    po_form = pdf_gen.generate_po_supplier_preprinted_pdf(po_sup)
    po_kop = pdf_gen.generate_po_supplier_pdf(po_sup)
    sj_sup_form = pdf_gen.generate_surat_jalan_po_supplier_pdf(po_sup, no_pol="B 1234 XYZ", preprinted=True)
    sj_sup_kop = pdf_gen.generate_surat_jalan_po_supplier_pdf(po_sup, preprinted=False)
    for blob in (po_form, po_kop, sj_sup_form, sj_sup_kop):
        assert blob.startswith(b"%PDF-") and len(blob) > 1_000

    # Surat Jalan for a Customer PO can also target a Master Supplier (e.g., subkon/heat treatment)
    jo, _ = services.buat_job_order(
        staf2,
        {
            "no_po": "PO-SUBKON-01",
            "nama_klien": "PT Klien Utama",
            "deadline": str(date.today() + timedelta(days=7)),
            "items": [{"nama_item": "Shaft S45C", "spesifikasi": "Hardening", "qty": 5, "satuan": "pcs", "harga_satuan": 400_000}],
        },
    )
    sj_to_sup = pdf_gen.generate_surat_jalan_preprinted_pdf(
        jo,
        qty_kirim=5,
        tujuan_nama=sup_upd.nama_supplier,
        tujuan_alamat=sup_upd.alamat,
    )
    sj_kop_to_sup = pdf_gen.generate_dokumen_pdf(
        jo,
        "SURAT JALAN",
        qty_kirim=5,
        tujuan_nama=sup_upd.nama_supplier,
        tujuan_alamat=sup_upd.alamat,
    )
    assert sj_to_sup.startswith(b"%PDF-") and len(sj_to_sup) > 1_000
    assert sj_kop_to_sup.startswith(b"%PDF-") and len(sj_kop_to_sup) > 1_000

    # Owner can delete Master Supplier
    ok_del_sup, _ = services.hapus_supplier(owner, sup.id)
    assert ok_del_sup


def test_penawaran_hide_unhide_optional_columns(erp_env):
    from io import BytesIO
    import openpyxl
    import main as erp_main

    staf2 = services.login_user("staf 2", "123")
    sq, msg = services.buat_penawaran(
        staf2,
        {
            "no_penawaran": "Ph-MANNA/0555 - XII/2026",
            "no_pr": "PR-2026/0098",
            "tanggal": "2026-12-03",
            "nama_klien": "PT Klien Tanpa Kode",
            "alamat_klien": "Bekasi",
            "show_item_number": False,
            "show_no_cs": False,
            "show_drawing_no": False,
            "show_material": False,
            "show_type_of_work": False,
            "items": [
                {
                    "item_number": "IGNORED-ITEM",
                    "no_cs": "IGNORED-CS",
                    "drawing_no": "IGNORED-DWG",
                    "part_name": "JIG WELDING FRAME",
                    "material": "IGNORED-MAT",
                    "type_of_work": "IGNORED-WORK",
                    "qty": 2,
                    "satuan": "UNIT",
                    "harga_satuan": 3_500_000,
                }
            ],
        },
    )
    assert sq is not None, msg
    assert sq.no_pr == "PR-2026/0098"
    assert sq.show_item_number is False
    assert sq.show_no_cs is False
    assert sq.show_drawing_no is False
    assert sq.show_material is False
    assert sq.show_type_of_work is False

    # Preview HTML shows NO PR below NO: and hides all 5 optional columns
    html_hidden = erp_main._build_quotation_preview_html(erp_main._sq_to_payload(sq))
    assert "NO: Ph-MANNA/0555 - XII/2026" in html_hidden
    assert "NO PR: PR-2026/0098" in html_hidden
    assert "Part Name" in html_hidden
    assert "JIG WELDING FRAME" in html_hidden
    assert ">Item Number<" not in html_hidden
    assert ">NO CS<" not in html_hidden
    assert ">Drawing No<" not in html_hidden
    assert ">Material<" not in html_hidden
    assert ">Type of Work<" not in html_hidden
    assert "IGNORED-ITEM" not in html_hidden
    assert "IGNORED-CS" not in html_hidden
    assert "IGNORED-DWG" not in html_hidden
    assert "IGNORED-MAT" not in html_hidden
    assert "IGNORED-WORK" not in html_hidden

    # PDF & Excel export with all 5 optional columns hidden succeed cleanly
    pdf_hidden = pdf_gen.generate_penawaran_pdf(sq)
    assert pdf_hidden.startswith(b"%PDF-") and len(pdf_hidden) > 50_000

    xls_hidden = services.export_penawaran_excel(sq)
    assert xls_hidden[:2] == b"PK"
    wb_h = openpyxl.load_workbook(BytesIO(xls_hidden), data_only=False)
    ws_h = wb_h.active
    assert str(ws_h.page_setup.paperSize) == str(ws_h.PAPERSIZE_A4)
    vals_h = [str(c.value) for row in ws_h.iter_rows() for c in row if c.value is not None]
    assert any("NO PR: PR-2026/0098" in v for v in vals_h)
    assert "Part Name" in vals_h
    assert "Drawing No" not in vals_h
    assert "Material" not in vals_h
    assert "Item Number" not in vals_h
    assert "NO CS" not in vals_h
    assert "Type of Work" not in vals_h
    assert any(v.startswith("=SUM(") for v in vals_h)

    # Unhide Drawing No, Material, Item Number, and Type of Work (keep NO CS hidden) via update_penawaran
    sq_upd, msg_u = services.update_penawaran(
        staf2,
        sq.id,
        {
            "no_penawaran": "Ph-MANNA/0555 - XII/2026",
            "no_pr": "PR-2026/0099-REV",
            "tanggal": "2026-12-03",
            "nama_klien": "PT Klien Tanpa Kode",
            "show_item_number": True,
            "show_no_cs": False,
            "show_drawing_no": True,
            "show_material": True,
            "show_type_of_work": True,
            "items": [
                {
                    "item_number": "ITM-01",
                    "no_cs": "CS-HIDDEN",
                    "drawing_no": "DWG-7788-A",
                    "part_name": "JIG WELDING FRAME",
                    "material": "SUS304",
                    "type_of_work": "FABRICATION",
                    "qty": 2,
                    "satuan": "UNIT",
                    "harga_satuan": 3_500_000,
                }
            ],
        },
    )
    assert sq_upd is not None, msg_u
    assert sq_upd.no_pr == "PR-2026/0099-REV"
    assert sq_upd.show_item_number is True
    assert sq_upd.show_no_cs is False
    assert sq_upd.show_drawing_no is True
    assert sq_upd.show_material is True
    assert sq_upd.show_type_of_work is True

    html_partial = erp_main._build_quotation_preview_html(erp_main._sq_to_payload(sq_upd))
    assert "NO PR: PR-2026/0099-REV" in html_partial
    assert ">Item Number<" in html_partial
    assert "ITM-01" in html_partial
    assert ">Drawing No<" in html_partial
    assert "DWG-7788-A" in html_partial
    assert ">Material<" in html_partial
    assert "SUS304" in html_partial
    assert ">Type of Work<" in html_partial
    assert "FABRICATION" in html_partial
    assert ">NO CS<" not in html_partial
    assert "CS-HIDDEN" not in html_partial

    pdf_partial = pdf_gen.generate_penawaran_pdf(sq_upd)
    assert pdf_partial.startswith(b"%PDF-") and len(pdf_partial) > 50_000

    # Excel export with 4 optional columns visible (incl. Drawing No & Material)
    xls_partial = services.export_penawaran_excel(sq_upd)
    assert xls_partial[:2] == b"PK"
    wb_p = openpyxl.load_workbook(BytesIO(xls_partial), data_only=False)
    ws_p = wb_p.active
    vals_p = [str(c.value) for row in ws_p.iter_rows() for c in row if c.value is not None]
    assert any("NO PR: PR-2026/0099-REV" in v for v in vals_p)
    assert "Item Number" in vals_p
    assert "Drawing No" in vals_p
    assert "DWG-7788-A" in vals_p
    assert "Material" in vals_p
    assert "SUS304" in vals_p
    assert "Type of Work" in vals_p
    assert "NO CS" not in vals_p
    assert "CS-HIDDEN" not in vals_p
    assert any(v.startswith("=SUM(") for v in vals_p)


def test_preprinted_form_jadi_excel_exports(erp_env):
    from io import BytesIO
    import openpyxl

    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")

    sup, _ = services.buat_supplier(
        staf1,
        {
            "kode_supplier": "SUP-XLS-01",
            "nama_supplier": "PT Material Excel Utama",
            "pic": "Bp. Andi",
            "telepon": "021-777888",
            "alamat": "Jl. Industri Raya No. 88, Bekasi",
        },
    )
    assert sup is not None

    po_sup, msg_ps = services.buat_po_supplier(
        staf1,
        {
            "no_po_supplier": "PO-SUP-XLS-01",
            "nama_supplier": sup.nama_supplier,
            "kontak_supplier": "Bp. Andi",
            "jatuh_tempo": str(date.today() + timedelta(days=14)),
            "ppn_persen": 11.0,
            "items": [
                {"nama_item": "Plat S45C", "spesifikasi": "20mm", "qty": 2, "satuan": "lembar", "harga_satuan": 1_500_000},
                {"nama_item": "Baut M12", "spesifikasi": "SUS304", "qty": 100, "satuan": "pcs", "harga_satuan": 5_000},
            ],
        },
    )
    assert po_sup is not None, msg_ps

    # 1) PO Supplier Form Jadi Excel
    po_xls = services.export_po_supplier_form_excel(po_sup)
    assert po_xls[:2] == b"PK"
    wb_po = openpyxl.load_workbook(BytesIO(po_xls), data_only=False)
    ws_po = wb_po.active
    assert str(ws_po.page_setup.paperSize) == str(ws_po.PAPERSIZE_A4)
    assert ws_po.page_setup.orientation == ws_po.ORIENTATION_PORTRAIT
    assert ws_po.views.sheetView[0].showGridLines is True
    assert ws_po.print_options.gridLines is False
    po_vals = [str(cell.value) for row in ws_po.iter_rows() for cell in row if cell.value is not None]
    assert any("PT Material Excel Utama" in v for v in po_vals)
    assert any("PO-SUP-XLS-01" in v for v in po_vals)
    assert any("Plat S45C" in v for v in po_vals)
    assert any(v.startswith("=SUM(") for v in po_vals)
    assert any(v.startswith("=ROUND(") for v in po_vals)

    # 2) Surat Jalan ke Supplier Form Jadi Excel
    sj_sup_xls = services.export_surat_jalan_po_supplier_excel(po_sup, no_pol="B 9999 ABC")
    assert sj_sup_xls[:2] == b"PK"
    wb_sjs = openpyxl.load_workbook(BytesIO(sj_sup_xls), data_only=False)
    ws_sjs = wb_sjs.active
    assert ws_sjs.print_options.gridLines is False
    sjs_vals = [str(cell.value) for row in ws_sjs.iter_rows() for cell in row if cell.value is not None]
    assert any("PT Material Excel Utama" in v for v in sjs_vals)
    assert any("B 9999 ABC" in v for v in sjs_vals)
    assert any("Plat S45C" in v for v in sjs_vals)

    # 3) Customer Job Order -> Surat Jalan Form Jadi Excel & Invoice Form Jadi Excel
    jo, msg_jo = services.buat_job_order(
        staf2,
        {
            "no_po": "PO-CUST-XLS-01",
            "nama_klien": "PT Customer Excel",
            "deadline": str(date.today() + timedelta(days=10)),
            "items": [
                {"nama_item": "Jig Machining", "spesifikasi": "Presisi CNC", "qty": 3, "satuan": "unit", "harga_satuan": 2_000_000},
            ],
        },
    )
    assert jo is not None, msg_jo

    sj_xls = services.export_surat_jalan_form_excel(
        jo,
        qty_kirim=2,
        no_pol="B 1234 XYZ",
        tujuan_nama=sup.nama_supplier,
        tujuan_alamat=sup.alamat,
    )
    assert sj_xls[:2] == b"PK"
    wb_sj = openpyxl.load_workbook(BytesIO(sj_xls), data_only=False)
    ws_sj = wb_sj.active
    assert ws_sj.print_options.gridLines is False
    sj_vals = [str(cell.value) for row in ws_sj.iter_rows() for cell in row if cell.value is not None]
    assert any("PT Material Excel Utama" in v for v in sj_vals)
    assert any("PO-CUST-XLS-01" in v for v in sj_vals)
    assert any("Jig Machining" in v for v in sj_vals)

    inv_xls = services.export_invoice_form_excel(jo, ppn_persen=11.0)
    assert inv_xls[:2] == b"PK"
    wb_inv = openpyxl.load_workbook(BytesIO(inv_xls), data_only=False)
    ws_inv = wb_inv.active
    assert ws_inv.print_options.gridLines is False
    inv_vals = [str(cell.value) for row in ws_inv.iter_rows() for cell in row if cell.value is not None]
    assert any("PT Customer Excel" in v for v in inv_vals)
    assert any("PO-CUST-XLS-01" in v for v in inv_vals)
    assert any("Jig Machining" in v for v in inv_vals)
    assert any("Rupiah" in v for v in inv_vals)
    assert any(v.startswith("=SUM(") for v in inv_vals)
    assert any(v.startswith("=ROUND(") for v in inv_vals)


def test_form_order_material_rbac_pdf_and_po_piutang_integration(erp_env):
    import main as erp_main

    owner = services.login_user("owner", "123")
    staf1 = services.login_user("staf 1", "123")
    staf2 = services.login_user("staf 2", "123")
    ppic = services.login_user("ppic", "123")

    # 1) Staf 2 (pajak) blocked from creating Form Order Material
    denied_s2, _ = services.buat_order_material(
        staf2,
        {
            "no_order": "OM-BLOCKED-01",
            "items": [{"dimensi": "50x50x300mm", "spek_material": "S45C", "qty": 2, "satuan": "btg"}],
        },
    )
    assert denied_s2 is None

    # 2) Engineering & PPIC creates a multi-item Form Order Material (watermark URGENT hidden)
    mo, msg = services.buat_order_material(
        ppic,
        {
            "no_order": "OM-MANNA/001/12/2026",
            "tanggal": "2026-12-03",
            "referensi_po_customer": "PO-CUST-99",
            "keterangan": "Material pembuatan jig machining",
            "show_urgent": False,
            "nama_pemohon": "Anjar.S",
            "jabatan_pemohon": "Engineering & PPIC",
            "items": [
                {"dimensi": "Dia. 50 x 400 mm", "spek_material": "SUS304", "qty": 4, "satuan": "btg"},
                {"dimensi": "20 x 500 x 1000 mm", "spek_material": "S45C", "qty": 2, "satuan": "lbr"},
            ],
        },
    )
    assert mo is not None, msg
    assert mo.status == "Diminta"
    assert mo.show_urgent is False
    assert mo.total_qty == 6
    assert mo.nama_pemohon == "Anjar.S"

    # Preview HTML & PDF A4 without URGENT watermark
    html_normal = erp_main._build_material_order_preview_html(erp_main._mo_to_payload(mo))
    assert "FORM ORDER MATERIAL" in html_normal
    assert "DIMENSI" in html_normal
    assert "SPEK MAT." in html_normal
    assert "SUS304" in html_normal
    assert "Anjar.S" in html_normal
    assert "Engineering &amp; PPIC" in html_normal
    assert "URGENT" not in html_normal

    pdf_normal = pdf_gen.generate_order_material_pdf(mo)
    assert pdf_normal.startswith(b"%PDF-") and len(pdf_normal) > 10_000

    # 3) Staf 1 edits Form Order Material (adjusts qty & unhides URGENT watermark)
    mo_edited, msg_e = services.edit_order_material(
        staf1,
        mo.id,
        {
            "no_order": "OM-MANNA/001/12/2026",
            "tanggal": "2026-12-03",
            "referensi_po_customer": "PO-CUST-99",
            "keterangan": "Material pembuatan jig machining (revisi staf 1)",
            "show_urgent": True,
            "nama_pemohon": "Anjar.S",
            "jabatan_pemohon": "Engineering & PPIC",
            "items": [
                {"dimensi": "Dia. 50 x 400 mm", "spek_material": "SUS304", "qty": 5, "satuan": "btg"},
                {"dimensi": "20 x 500 x 1000 mm", "spek_material": "S45C", "qty": 3, "satuan": "lbr"},
            ],
        },
    )
    assert mo_edited is not None, msg_e
    assert mo_edited.show_urgent is True
    assert mo_edited.total_qty == 8

    # Preview HTML & PDF A4 WITH URGENT watermark
    html_urgent = erp_main._build_material_order_preview_html(erp_main._mo_to_payload(mo_edited))
    assert "URGENT" in html_urgent
    pdf_urgent = pdf_gen.generate_order_material_pdf(mo_edited)
    assert pdf_urgent.startswith(b"%PDF-") and len(pdf_urgent) > 10_000

    # 4) Staf 1 converts Form Order Material -> PO Supplier -> automatically updates Order Material & Rekap Piutang
    po_items = services.order_material_ke_po_items(mo_edited)
    assert len(po_items) == 2
    po_items[0]["harga_satuan"] = 500_000
    po_items[1]["harga_satuan"] = 1_200_000

    po_sup, msg_po = services.buat_po_supplier(
        staf1,
        {
            "no_po_supplier": "PO-SUP-FROM-OM-01",
            "no_order_material_asal": mo_edited.no_order,
            "nama_supplier": "PT Baja Sejahtera",
            "jatuh_tempo": str(date.today() + timedelta(days=14)),
            "ppn_persen": 11.0,
            "dibayar": 1_000_000,
            "items": po_items,
        },
    )
    assert po_sup is not None, msg_po
    assert po_sup.no_order_material_asal == "OM-MANNA/001/12/2026"
    assert po_sup.referensi_po_customer == "PO-CUST-99"
    # Subtotal = 5*500k + 3*1.2M = 6.1M; +11% PPN = 6.771M
    assert po_sup.total_nilai == 6_771_000.0

    # MaterialOrder status automatically transitioned to 'Diproses PO' with PO link
    refreshed_list = services.daftar_order_material()
    assert refreshed_list[0].status == "Diproses PO"
    assert refreshed_list[0].no_po_supplier_terkait == "PO-SUP-FROM-OM-01"

    # Rekap Piutang Supplier automatically includes the linked PO with no_order_material_asal
    rekap = services.rekap_piutang_supplier()
    matched = [d for d in rekap["details"] if d["no_po_supplier"] == "PO-SUP-FROM-OM-01"]
    assert len(matched) == 1
    assert matched[0]["no_order_material_asal"] == "OM-MANNA/001/12/2026"
    assert matched[0]["sisa"] == 5_771_000.0

    # PPIC cannot delete a Diproses PO order; Owner/Staf 1 can
    ok_ppic_del, _ = services.hapus_order_material(ppic, mo_edited.id)
    assert not ok_ppic_del
    ok_owner_del, _ = services.hapus_order_material(owner, mo_edited.id)
    assert ok_owner_del




