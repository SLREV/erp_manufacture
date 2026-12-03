import hashlib
import hmac
import os
import secrets
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import event, text
from sqlmodel import Field, Session, SQLModel, create_engine, select

# --- Konfigurasi Direktori Data (Lintas Platform) ---
# Default: C:/DataERP di Windows (aman saat .exe di-update), ./data di Linux/macOS.
# Dapat ditimpa melalui environment variable ERP_DATA_DIR.
def resolve_data_dir() -> Path:
    env_dir = os.environ.get("ERP_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if os.name == "nt":
        return Path("C:/DataERP")
    return (Path(__file__).resolve().parent / "data").resolve()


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


# --- 2. Master Business Partner (Klien) ---
class Customer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    kode_klien: str = Field(unique=True, index=True)
    nama_perusahaan: str
    npwp: str = ""
    alamat: str = ""
    telepon: str = ""


# --- 3. Modul Penawaran & Pajak Barang (Staf 2) ---
class SalesQuotation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_penawaran: str = Field(unique=True, index=True)
    tanggal: date = Field(default_factory=date.today)
    nama_klien: str
    deskripsi_jasa: str
    qty: int
    harga_satuan: float
    ppn_persen: float = 11.0
    pph23_persen: float = 2.0
    total_netto: float
    status: str = "Open"  # 'Open', 'Converted to PO', 'Canceled'


# --- 4. Modul Utama PO Masuk & Schedule PPIC (Staf 1 & Staf 3) ---
class JobOrder(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_po: str = Field(unique=True, index=True)
    no_penawaran_asal: str = ""
    tanggal_po: date = Field(default_factory=date.today)
    deadline: date
    nama_klien: str
    deskripsi_jasa: str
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


# --- 5. Modul Pajak PPh 21 (Staf 2) ---
class PajakPPh21(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    periode: str  # Contoh: "2026-12"
    nama_penerima: str
    kategori: str  # 'Karyawan Tetap' atau 'Tenaga Ahli/Borongan'
    penghasilan_bruto: float
    potongan_pph21: float


# --- 6. Audit Trail (Catatan Aktivitas) ---
class AuditLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    waktu: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    username: str
    role: str
    aktivitas: str


def _migrate_schema(target_engine) -> None:
    """Migrasi ringan dan aman untuk database lama agar kolom baru otomatis ditambahkan."""
    with target_engine.begin() as conn:
        cols = [row[1] for row in conn.execute(text("PRAGMA table_info(joborder)")).fetchall()]
        if cols and "gambar_kerja" not in cols:
            conn.execute(text("ALTER TABLE joborder ADD COLUMN gambar_kerja VARCHAR DEFAULT ''"))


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
                    username="sales",
                    password_hash=hash_pwd("123"),
                    nama_lengkap="Staf Admin Penjualan",
                    role="sales",
                ),
                User(
                    username="pajak",
                    password_hash=hash_pwd("123"),
                    nama_lengkap="Staf Admin Pajak",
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
