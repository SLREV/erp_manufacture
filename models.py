import hashlib
import hmac
import os
import secrets
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import event, text
from sqlmodel import Field, Session, SQLModel, create_engine, select

# --- Identitas Default Perusahaan ---
DEFAULT_COMPANY_NAME = "PT MANNA ENGINEERING TEKNIK INDONESIA"
DEFAULT_COMPANY_ADDRESS = (
    "JL. GALAXI RAYA, RUKO TAMAN GALAXI BLOK B 289 B, JAKASETIA, "
    "RT.003/RW.010, BEKASI SELATAN, KOTA BEKASI, JAWA BARAT 17147"
)
DEFAULT_LOGO_ASSET = "logo_manna.png"
DEFAULT_LOGIN_BG_ASSET = "login_bg.png"
DEFAULT_QUOTATION_HEADER_ASSET = "kop_penawaran_header.png"
DEFAULT_QUOTATION_FOOTER_ASSET = "kop_penawaran_footer.png"
DEFAULT_QUOTATION_SIG_ASSET = "ttd_yohanes_susanto.png"


# --- Konfigurasi Direktori Data (Lintas Platform & Ramah PyInstaller) ---
# Default: C:/DataERP di Windows (aman saat .exe di-update), ./data di Linux/macOS.
# Dapat ditimpa melalui environment variable ERP_DATA_DIR.
def resolve_data_dir() -> Path:
    env_dir = os.environ.get("ERP_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if os.name == "nt":
        return Path("C:/DataERP")
    return (Path(__file__).resolve().parent / "data").resolve()


def resolve_asset_path(filename: str) -> Path:
    """Resolve file asset baik saat dijalankan via Python maupun dibundel PyInstaller (.exe)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return (base / "assets" / filename).resolve()


DATA_DIR = resolve_data_dir()
DB_FOLDER = str(DATA_DIR)
UPLOAD_DIR = str(DATA_DIR / "uploads")

os.makedirs(DB_FOLDER, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

DATABASE_URL = f"sqlite:///{(DATA_DIR / 'manufaktur.db').as_posix()}"


def get_storage_secret() -> str:
    """Ambil storage_secret dari env atau simpan secret acak persisten di DATA_DIR."""
    env_secret = os.environ.get("ERP_STORAGE_SECRET", "").strip()
    if env_secret:
        return env_secret

    secret_file = DATA_DIR / ".storage_secret"
    if secret_file.exists():
        saved = secret_file.read_text(encoding="utf-8").strip()
        if saved:
            return saved

    generated = secrets.token_urlsafe(32)
    secret_file.write_text(generated, encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(secret_file, 0o600)
        except OSError:
            pass
    return generated


def create_erp_engine(db_url: str = DATABASE_URL):
    """Buat SQLAlchemy/SQLModel engine dengan PRAGMA SQLite yang aman untuk multi-client."""
    eng = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    return eng


engine = create_erp_engine(DATABASE_URL)

# --- Konstanta Domain ---
VALID_ROLES = ("owner", "sales", "pajak", "ppic")
VALID_PPIC_STAGES = ("Antrean", "Engineering", "Produksi", "QC", "Selesai")
VALID_SQ_STATUSES = ("Open", "Converted to PO", "Canceled")
VALID_PAYMENT_STATUSES = ("Belum DP", "DP Masuk", "Lunas")
VALID_PPH21_CATEGORIES = ("Karyawan Tetap", "Tenaga Ahli/Borongan")
VALID_KAS_JENIS = ("Pemasukan", "Pengeluaran")
VALID_KAS_METODE = ("Tunai / Kas", "Transfer Bank")
VALID_KAS_STATUS = ("Pending", "Terverifikasi")
VALID_SUPPLIER_PAY_STATUS = ("Belum Bayar", "DP / Sebagian", "Lunas")
VALID_SUPPLIER_DELIVERY_STATUS = ("Dipesan", "Diterima Sebagian", "Diterima")
VALID_MATERIAL_ORDER_STATUS = ("Diminta", "Diproses PO", "Dibatalkan")
VALID_KAS_KATEGORI = (
    "Pembayaran Klien / DP",
    "Operasional Harian",
    "Pembelian Bahan/Material",
    "Transportasi & Pengiriman",
    "Gaji & Upah",
    "Utilitas (Listrik/Air/Internet)",
    "Pajak & Administrasi",
    "Perawatan Mesin/Alat",
    "Lain-lain",
)

# --- Keamanan Password (PBKDF2-HMAC-SHA256 + Backward Compatibility SHA-256) ---
_PBKDF2_PREFIX = "pbkdf2_sha256"
_PBKDF2_ITERATIONS = 260_000


def hash_pwd(password: str) -> str:
    """Hash password menggunakan PBKDF2-HMAC-SHA256 dengan random salt per user."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERATIONS,
    ).hex()
    return f"{_PBKDF2_PREFIX}${_PBKDF2_ITERATIONS}${salt}${digest}"


def is_legacy_hash(stored_hash: str) -> bool:
    """Deteksi hash SHA-256 lama tanpa salt (64 karakter hex)."""
    return (
        isinstance(stored_hash, str)
        and len(stored_hash) == 64
        and all(c in "0123456789abcdefABCDEF" for c in stored_hash)
    )


def verify_pwd(password: str, stored_hash: str) -> bool:
    """Verifikasi password secara constant-time (mendukung PBKDF2 dan hash SHA-256 lama)."""
    if not isinstance(password, str) or not isinstance(stored_hash, str) or not stored_hash:
        return False

    if stored_hash.startswith(f"{_PBKDF2_PREFIX}$"):
        parts = stored_hash.split("$")
        if len(parts) != 4:
            return False
        _, iter_str, salt, expected_hex = parts
        try:
            iterations = int(iter_str)
        except ValueError:
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        ).hex()
        return hmac.compare_digest(candidate, expected_hex)

    if is_legacy_hash(stored_hash):
        legacy_candidate = hashlib.sha256(password.encode("utf-8")).hexdigest()
        return hmac.compare_digest(legacy_candidate, stored_hash.lower())

    return False


# --- 1. Tabel Pengguna & Hak Akses ---
class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    password_hash: str
    nama_lengkap: str
    role: str  # 'owner', 'sales', 'pajak', 'ppic'


# --- 2. Profil Perusahaan (Kop Surat PDF & Identitas UI) ---
class CompanyProfile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    nama_perusahaan: str = DEFAULT_COMPANY_NAME
    alamat: str = DEFAULT_COMPANY_ADDRESS
    telepon: str = ""
    email: str = ""
    npwp: str = ""
    rekening_bank: str = ""
    logo_filename: str = ""  # Jika kosong, otomatis memakai assets/logo_manna.png
    # Kalibrasi geser posisi cetak form jadi (mm) jika printer kantor bergeser beberapa mm
    offset_po_x: float = 0.0
    offset_po_y: float = 0.0
    offset_sj_x: float = 0.0
    offset_sj_y: float = 0.0
    offset_inv_x: float = 0.0
    offset_inv_y: float = 0.0


# --- 3. Master Business Partner (Klien) ---
class Customer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    kode_klien: str = Field(unique=True, index=True)
    nama_perusahaan: str
    npwp: str = ""
    alamat: str = ""
    telepon: str = ""


# --- 3B. Master Supplier ---
class Supplier(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    kode_supplier: str = Field(unique=True, index=True)
    nama_supplier: str
    pic: str = ""
    npwp: str = ""
    telepon: str = ""
    alamat: str = ""


# --- 4. Modul Penawaran & Pajak Barang (Staf 2) ---
class SalesQuotation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_penawaran: str = Field(unique=True, index=True)
    no_pr: str = ""
    tanggal: date = Field(default_factory=date.today)
    kota: str = "Bekasi"
    nama_klien: str
    alamat_klien: str = ""
    pic_klien: str = ""
    departemen_klien: str = ""
    deskripsi_jasa: str
    items_json: str = "[]"  # JSON: [{item_number, no_cs, drawing_no, part_name, material, type_of_work, qty, satuan, harga_satuan, subtotal}]
    qty: int
    harga_satuan: float
    ppn_persen: float = 11.0
    pph23_persen: float = 2.0
    total_netto: float
    perkiraan_penyerahan: str = "30 Hari setelah terima PO"
    masa_berlaku: str = "1 Minggu dari penawaran"
    syarat_pembayaran: str = "30 Hari"
    catatan_pajak: str = "Harga belum termasuk PPN 11%"
    nama_penandatangan: str = "Yohanes Susanto"
    tampilkan_ttd: bool = True
    show_item_number: bool = True
    show_no_cs: bool = True
    show_drawing_no: bool = True
    show_material: bool = True
    show_type_of_work: bool = True
    status: str = "Open"  # 'Open', 'Converted to PO', 'Canceled'


# --- 5. Modul Utama PO Masuk & Schedule PPIC (Staf 1 & Staf 3) ---
class JobOrder(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_po: str = Field(unique=True, index=True)
    no_penawaran_asal: str = ""
    tanggal_po: date = Field(default_factory=date.today)
    deadline: date
    nama_klien: str
    deskripsi_jasa: str
    spesifikasi_produk: str = ""    # Ringkasan spesifikasi produk (mendukung multi-item)
    items_json: str = "[]"          # JSON daftar item PO: [{nama_item, spesifikasi, qty, satuan, harga_satuan, subtotal}]
    qty_order: int
    open_qty: int  # Sisa target produksi (berkurang otomatis saat Surat Jalan dibuat)
    harga_satuan: float
    total_nilai_po: float
    dp_masuk: float = 0.0
    status_bayar: str = "Belum DP"  # 'Belum DP', 'DP Masuk', 'Lunas'
    stage_ppic: str = "Antrean"     # 'Antrean', 'Engineering', 'Produksi', 'QC', 'Selesai'
    estimasi_hpp: float = 0.0
    hpp_aktual: float = 0.0         # Diisi PPIC/Owner untuk hitung Laba/Rugi
    gambar_kerja: str = ""          # Nama file gambar kerja tersanitasi di UPLOAD_DIR


# --- 6. Modul Pajak PPh 21 (Staf 2) ---
class PajakPPh21(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    periode: str  # Contoh: "2026-12"
    nama_penerima: str
    kategori: str  # 'Karyawan Tetap' atau 'Tenaga Ahli/Borongan'
    penghasilan_bruto: float
    potongan_pph21: float


# --- 7. Pencatatan Kas Harian (Staf 1) & Akuntansi Global (Staf 2 / Owner) ---
class TransaksiKas(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    tanggal: date = Field(default_factory=date.today, index=True)
    jenis: str  # 'Pemasukan' atau 'Pengeluaran'
    kategori: str
    keterangan: str
    nominal: float
    metode_bayar: str = "Tunai / Kas"  # 'Tunai / Kas' atau 'Transfer Bank'
    referensi_po: str = ""
    sumber: str = "Kas Harian"         # 'Kas Harian' atau 'Akuntansi Global'
    dicatat_oleh: str = ""
    status_verifikasi: str = "Pending"  # 'Pending' atau 'Terverifikasi'
    diverifikasi_oleh: str = ""


# --- 8. Modul PO ke Supplier & Rekap Piutang/Hutang Supplier (Staf 1 & Owner) ---
class PurchaseOrderSupplier(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_po_supplier: str = Field(unique=True, index=True)
    tanggal_po: date = Field(default_factory=date.today, index=True)
    jatuh_tempo: date
    nama_supplier: str
    kontak_supplier: str = ""
    alamat_supplier: str = ""
    referensi_po_customer: str = ""  # Opsional: ditautkan ke No. PO Masuk customer
    no_order_material_asal: str = ""  # Opsional: ditautkan ke No. Form Order Material
    deskripsi_barang: str
    spesifikasi_produk: str = ""     # Ringkasan spesifikasi barang/material (mendukung multi-item)
    items_json: str = "[]"           # JSON daftar item PO Supplier: [{nama_item, spesifikasi, qty, satuan, harga_satuan, subtotal}]
    qty: int
    satuan: str = "pcs"
    harga_satuan: float
    ppn_persen: float = 0.0
    total_nilai: float
    dibayar: float = 0.0
    status_bayar: str = "Belum Bayar"  # 'Belum Bayar', 'DP / Sebagian', 'Lunas'
    status_barang: str = "Dipesan"     # 'Dipesan', 'Diterima Sebagian', 'Diterima'
    dicatat_oleh: str = ""


# --- 8B. Modul Form Order Material (PPIC buat permintaan, Staf 1 & Owner edit & proses ke PO Supplier) ---
class MaterialOrder(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_order: str = Field(unique=True, index=True)
    tanggal: date = Field(default_factory=date.today, index=True)
    kota: str = "Bekasi"
    referensi_po_customer: str = ""
    keterangan: str = ""
    items_json: str = "[]"  # JSON: [{dimensi, spek_material, qty, satuan}]
    ringkasan_material: str = ""
    total_qty: int = 0
    show_urgent: bool = False  # Hide/Unhide watermark URGENT pada Form Order Material
    nama_pemohon: str = ""
    jabatan_pemohon: str = "Engineering & PPIC"
    status: str = "Diminta"  # 'Diminta', 'Diproses PO', 'Dibatalkan'
    no_po_supplier_terkait: str = ""
    dibuat_oleh: str = ""
    diubah_oleh: str = ""


# --- 9. Audit Trail (Catatan Aktivitas) ---
class AuditLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    waktu: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    username: str
    role: str
    aktivitas: str


def resolve_company_logo_path(profile: Optional[CompanyProfile] = None) -> Optional[Path]:
    """Kembalikan path logo perusahaan: prioritas logo custom di UPLOAD_DIR, fallback ke assets/logo_manna.png."""
    if profile and profile.logo_filename:
        upload_root = Path(UPLOAD_DIR).resolve()
        custom = (upload_root / os.path.basename(profile.logo_filename)).resolve()
        if custom.is_relative_to(upload_root) and custom.is_file():
            return custom

    bundled = resolve_asset_path(DEFAULT_LOGO_ASSET)
    if bundled.is_file():
        return bundled
    return None


def _migrate_schema(target_engine) -> None:
    """Migrasi ringan dan aman untuk database lama agar kolom baru otomatis ditambahkan."""
    migrations = {
        "companyprofile": [
            ("offset_po_x", "REAL DEFAULT 0.0"),
            ("offset_po_y", "REAL DEFAULT 0.0"),
            ("offset_sj_x", "REAL DEFAULT 0.0"),
            ("offset_sj_y", "REAL DEFAULT 0.0"),
            ("offset_inv_x", "REAL DEFAULT 0.0"),
            ("offset_inv_y", "REAL DEFAULT 0.0"),
        ],
        "joborder": [
            ("gambar_kerja", "VARCHAR DEFAULT ''"),
            ("spesifikasi_produk", "TEXT DEFAULT ''"),
            ("items_json", "TEXT DEFAULT '[]'"),
        ],
        "purchaseordersupplier": [
            ("spesifikasi_produk", "TEXT DEFAULT ''"),
            ("items_json", "TEXT DEFAULT '[]'"),
            ("alamat_supplier", "TEXT DEFAULT ''"),
            ("no_order_material_asal", "VARCHAR DEFAULT ''"),
        ],
        "salesquotation": [
            ("no_pr", "VARCHAR DEFAULT ''"),
            ("kota", "VARCHAR DEFAULT 'Bekasi'"),
            ("alamat_klien", "TEXT DEFAULT ''"),
            ("pic_klien", "VARCHAR DEFAULT ''"),
            ("departemen_klien", "VARCHAR DEFAULT ''"),
            ("items_json", "TEXT DEFAULT '[]'"),
            ("perkiraan_penyerahan", "VARCHAR DEFAULT '30 Hari setelah terima PO'"),
            ("masa_berlaku", "VARCHAR DEFAULT '1 Minggu dari penawaran'"),
            ("syarat_pembayaran", "VARCHAR DEFAULT '30 Hari'"),
            ("catatan_pajak", "VARCHAR DEFAULT 'Harga belum termasuk PPN 11%'"),
            ("nama_penandatangan", "VARCHAR DEFAULT 'Yohanes Susanto'"),
            ("tampilkan_ttd", "BOOLEAN DEFAULT 1"),
            ("show_item_number", "BOOLEAN DEFAULT 1"),
            ("show_no_cs", "BOOLEAN DEFAULT 1"),
            ("show_drawing_no", "BOOLEAN DEFAULT 1"),
            ("show_material", "BOOLEAN DEFAULT 1"),
            ("show_type_of_work", "BOOLEAN DEFAULT 1"),
        ],
    }
    with target_engine.begin() as conn:
        for table_name, col_defs in migrations.items():
            cols = [row[1] for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()]
            if not cols:
                continue
            for col_name, col_sql in col_defs:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_sql}"))


def _migrate_default_usernames(session: Session) -> None:
    """Migrasi otomatis username bawaan lama ('sales' -> 'staf 1', 'pajak' -> 'staf 2') bila belum diganti."""
    renames = (
        ("sales", "staf 1", "Staf 1 - Admin Penjualan"),
        ("pajak", "staf 2", "Staf 2 - Admin Pajak"),
    )
    changed = False
    for old_u, new_u, new_nama in renames:
        old_user = session.exec(select(User).where(User.username == old_u)).first()
        new_exists = session.exec(select(User).where(User.username == new_u)).first()
        if old_user and not new_exists:
            old_user.username = new_u
            old_user.nama_lengkap = new_nama
            changed = True
    if changed:
        session.commit()


def init_database(target_engine=None) -> None:
    eng = target_engine or engine
    SQLModel.metadata.create_all(eng)
    _migrate_schema(eng)
    with Session(eng) as session:
        if not session.exec(select(User)).first():
            default_users = [
                User(
                    username="owner",
                    password_hash=hash_pwd("123"),
                    nama_lengkap="Direktur / Pemilik",
                    role="owner",
                ),
                User(
                    username="staf 1",
                    password_hash=hash_pwd("123"),
                    nama_lengkap="Staf 1 - Admin Penjualan",
                    role="sales",
                ),
                User(
                    username="staf 2",
                    password_hash=hash_pwd("123"),
                    nama_lengkap="Staf 2 - Admin Pajak",
                    role="pajak",
                ),
                User(
                    username="ppic",
                    password_hash=hash_pwd("123"),
                    nama_lengkap="Staf Engineering & PPIC",
                    role="ppic",
                ),
            ]
            session.add_all(default_users)
            session.commit()
        else:
            _migrate_default_usernames(session)

        if not session.exec(select(CompanyProfile)).first():
            session.add(
                CompanyProfile(
                    nama_perusahaan=DEFAULT_COMPANY_NAME,
                    alamat=DEFAULT_COMPANY_ADDRESS,
                )
            )
            session.commit()
