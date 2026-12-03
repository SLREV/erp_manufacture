import os
import hashlib
from datetime import date, datetime
from typing import Optional
from sqlmodel import SQLModel, Field, create_engine, Session, select
from sqlalchemy import event

# Folder penyimpanan tetap di Komputer Induk (aman saat .exe di-update)
DB_FOLDER = "C:/DataERP"
os.makedirs(DB_FOLDER, exist_ok=True)
DATABASE_URL = f"sqlite:///{DB_FOLDER}/manufaktur.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

# Aktifkan WAL Mode agar 4 komputer bisa baca/tulis bersamaan tanpa bentrok
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.close()

def hash_pwd(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

# 1. Tabel Pengguna & Hak Akses
class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    password_hash: str
    nama_lengkap: str
    role: str  # 'owner', 'sales', 'pajak', 'ppic'

# 2. Master Business Partner (Klien)
class Customer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    kode_klien: str = Field(unique=True)
    nama_perusahaan: str
    npwp: str = ""
    alamat: str = ""
    telepon: str = ""

# 3. Modul Penawaran & Pajak Barang (Staf 2)
class SalesQuotation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    no_penawaran: str = Field(unique=True)
    tanggal: date = Field(default_factory=date.today)
    nama_klien: str
    deskripsi_jasa: str
    qty: int
    harga_satuan: float
    ppn_persen: float = 11.0
    pph23_persen: float = 2.0
    total_netto: float
    status: str = "Open"  # 'Open', 'Converted to PO', 'Canceled'

# 4. Modul Utama PO Masuk & Schedule PPIC (Staf 1 & Staf 3)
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

# 5. Modul Pajak PPh 21 (Staf 2)
class PajakPPh21(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    periode: str  # Contoh: "2026-12"
    nama_penerima: str
    kategori: str  # 'Karyawan Tetap' atau 'Tenaga Ahli/Borongan'
    penghasilan_bruto: float
    potongan_pph21: float

# 6. Audit Trail (Catatan Aktivitas)
class AuditLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    waktu: datetime = Field(default_factory=datetime.now)
    username: str
    role: str
    aktivitas: str

def init_database():
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        if not session.exec(select(User)).first():
            default_users = [
                User(username="owner", password_hash=hash_pwd("123"), nama_lengkap="Direktur / Pemilik", role="owner"),
                User(username="sales", password_hash=hash_pwd("123"), nama_lengkap="Staf Admin Penjualan", role="sales"),
                User(username="pajak", password_hash=hash_pwd("123"), nama_lengkap="Staf Admin Pajak", role="pajak"),
                User(username="ppic", password_hash=hash_pwd("123"), nama_lengkap="Staf Engineering & PPIC", role="ppic"),
            ]
            session.add_all(default_users)
            session.commit()
