import io
import os
import re
from datetime import date
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image, UnidentifiedImageError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

import models
from models import (
    AuditLog,
    CompanyProfile,
    Customer,
    DEFAULT_COMPANY_ADDRESS,
    DEFAULT_COMPANY_NAME,
    JobOrder,
    PajakPPh21,
    SalesQuotation,
    User,
    VALID_PPH21_CATEGORIES,
    VALID_PPIC_STAGES,
    VALID_ROLES,
    hash_pwd,
    is_legacy_hash,
    verify_pwd,
)

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
_PERIODE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _has_role(user: Optional[dict], allowed_roles: tuple[str, ...]) -> bool:
    return bool(user and user.get("role") in allowed_roles)


def catat_log(session: Session, user: dict, pesan: str) -> None:
    log = AuditLog(
        username=user.get("username", "unknown"),
        role=user.get("role", "unknown"),
        aktivitas=pesan,
    )
    session.add(log)


# --- AUTH & MANAJEMEN PENGGUNA ---
def login_user(username: str, password: str) -> Optional[dict]:
    clean_username = (username or "").strip()
    if not clean_username or not password:
        return None

    with Session(models.engine) as session:
        user = session.exec(select(User).where(User.username == clean_username)).first()
        if not user or not verify_pwd(password, user.password_hash):
            return None

        # Upgrade hash SHA-256 lama ke PBKDF2 secara otomatis saat login berhasil
        if is_legacy_hash(user.password_hash):
            user.password_hash = hash_pwd(password)

        user_dict = {
            "id": user.id,
            "username": user.username,
            "nama": user.nama_lengkap,
            "role": user.role,
        }
        catat_log(session, user_dict, f"Login berhasil ke sistem ({user.role})")
        session.commit()
        return user_dict


def ganti_password(user: dict, password_lama: str, password_baru: str) -> tuple[bool, str]:
    if not user or not user.get("username"):
        return False, "Sesi pengguna tidak valid."
    if not password_lama or not password_baru:
        return False, "Password lama dan password baru wajib diisi."
    if len(password_baru) < 4:
        return False, "Password baru minimal 4 karakter."

    with Session(models.engine) as session:
        db_user = session.exec(select(User).where(User.username == user["username"])).first()
        if not db_user or not verify_pwd(password_lama, db_user.password_hash):
            return False, "Password lama salah!"
        db_user.password_hash = hash_pwd(password_baru)
        catat_log(session, user, "Mengganti password akun sendiri")
        session.commit()
        return True, "Password berhasil diperbarui."


def buat_user(
    actor: dict,
    username: str,
    password: str,
    nama_lengkap: str,
    role: str,
) -> tuple[Optional[User], str]:
    if not _has_role(actor, ("owner",)):
        return None, "Hanya Owner yang dapat menambahkan pengguna."

    clean_username = (username or "").strip()
    clean_nama = (nama_lengkap or "").strip()
    if not clean_username or not clean_nama:
        return None, "Username dan Nama Lengkap wajib diisi."
    if not re.match(r"^[A-Za-z0-9_ .-]{3,32}$", clean_username):
        return None, "Username harus 3-32 karakter (huruf, angka, spasi, _, ., -)."
    if not password or len(password) < 4:
        return None, "Password minimal 4 karakter."
    if role not in VALID_ROLES:
        return None, f"Role tidak valid. Pilih salah satu: {', '.join(VALID_ROLES)}."

    with Session(models.engine) as session:
        if session.exec(select(User).where(User.username == clean_username)).first():
            return None, f"Username '{clean_username}' sudah terdaftar."
        new_user = User(
            username=clean_username,
            password_hash=hash_pwd(password),
            nama_lengkap=clean_nama,
            role=role,
        )
        session.add(new_user)
        catat_log(session, actor, f"Menambahkan user baru '{clean_username}' (role: {role})")
        try:
            session.commit()
            session.refresh(new_user)
            return new_user, f"Pengguna '{clean_username}' berhasil ditambahkan."
        except IntegrityError:
            session.rollback()
            return None, f"Username '{clean_username}' sudah terdaftar."


# --- PROFIL PERUSAHAAN & LOGO KOP SURAT PDF ---
def get_company_profile() -> CompanyProfile:
    """Ambil profil perusahaan aktif (otomatis buat default bila belum ada)."""
    with Session(models.engine) as session:
        profile = session.exec(select(CompanyProfile)).first()
        if not profile:
            profile = CompanyProfile(
                nama_perusahaan=DEFAULT_COMPANY_NAME,
                alamat=DEFAULT_COMPANY_ADDRESS,
            )
            session.add(profile)
            session.commit()
            session.refresh(profile)
        return profile


def update_company_profile(user: dict, data: dict) -> tuple[Optional[CompanyProfile], str]:
    if not _has_role(user, ("owner",)):
        return None, "Akses ditolak: hanya Owner yang dapat mengubah Profil Perusahaan."

    nama = str(data.get("nama_perusahaan", "")).strip()
    alamat = str(data.get("alamat", "")).strip()
    if not nama or not alamat:
        return None, "Nama Perusahaan dan Alamat wajib diisi."

    with Session(models.engine) as session:
        profile = session.exec(select(CompanyProfile)).first()
        if not profile:
            profile = CompanyProfile()
            session.add(profile)

        profile.nama_perusahaan = nama
        profile.alamat = alamat
        profile.telepon = str(data.get("telepon", "")).strip()
        profile.email = str(data.get("email", "")).strip()
        profile.npwp = str(data.get("npwp", "")).strip()
        profile.rekening_bank = str(data.get("rekening_bank", "")).strip()

        catat_log(session, user, f"OWNER memperbarui Profil Perusahaan ({profile.nama_perusahaan})")
        session.commit()
        session.refresh(profile)
        return profile, "Profil Perusahaan berhasil disimpan."


def simpan_logo_perusahaan(
    user: dict,
    original_name: str,
    content: bytes,
    upload_dir: Optional[str] = None,
) -> tuple[Optional[str], str]:
    """Upload & optimasi ukuran logo perusahaan (PNG/JPG) agar export PDF tetap ringan."""
    if not _has_role(user, ("owner",)):
        return None, "Akses ditolak: hanya Owner yang dapat mengganti logo perusahaan."
    if not original_name or not content:
        return None, "File logo kosong."
    if len(content) > MAX_UPLOAD_BYTES:
        return None, "Ukuran logo maksimal 10 MB."

    ext = Path(os.path.basename(original_name)).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        return None, "Format logo harus JPG, JPEG, atau PNG."
    if not _is_valid_image_bytes(ext, content):
        return None, "Isi file bukan gambar JPG/PNG yang valid."

    try:
        with Image.open(io.BytesIO(content)) as img:
            img.thumbnail((600, 600))
            out_buf = io.BytesIO()
            if ext == ".png":
                img.convert("RGBA").save(out_buf, format="PNG", optimize=True)
                target_ext = ".png"
            else:
                img.convert("RGB").save(out_buf, format="JPEG", quality=90, optimize=True)
                target_ext = ".jpg"
            optimized_bytes = out_buf.getvalue()
    except (UnidentifiedImageError, OSError):
        return None, "File gambar rusak atau tidak dapat dibaca."

    target_dir = Path(upload_dir or models.UPLOAD_DIR).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    filename = f"company_logo{target_ext}"
    dest = (target_dir / filename).resolve()
    if not dest.is_relative_to(target_dir):
        return None, "Nama file tidak valid."

    for other_ext in ALLOWED_IMAGE_EXTS:
        other_path = (target_dir / f"company_logo{other_ext}").resolve()
        if other_path != dest and other_path.is_relative_to(target_dir) and other_path.exists():
            try:
                other_path.unlink()
            except OSError:
                pass

    dest.write_bytes(optimized_bytes)

    with Session(models.engine) as session:
        profile = session.exec(select(CompanyProfile)).first()
        if not profile:
            profile = CompanyProfile(
                nama_perusahaan=DEFAULT_COMPANY_NAME,
                alamat=DEFAULT_COMPANY_ADDRESS,
            )
            session.add(profile)
        profile.logo_filename = filename
        catat_log(session, user, f"OWNER memperbarui logo perusahaan ({filename})")
        session.commit()

    return filename, "Logo perusahaan berhasil diperbarui!"


# --- MASTER BUSINESS PARTNER (KLIEN) ---
def daftar_customer() -> list[Customer]:
    with Session(models.engine) as session:
        return list(session.exec(select(Customer).order_by(Customer.nama_perusahaan)).all())


def buat_customer(user: dict, data: dict) -> tuple[Optional[Customer], str]:
    if not _has_role(user, ("owner", "sales", "pajak")):
        return None, "Akses ditolak: Anda tidak memiliki hak menambah Master Klien."

    kode = str(data.get("kode_klien", "")).strip()
    nama = str(data.get("nama_perusahaan", "")).strip()
    if not kode or not nama:
        return None, "Kode Klien dan Nama Perusahaan wajib diisi."

    with Session(models.engine) as session:
        if session.exec(select(Customer).where(Customer.kode_klien == kode)).first():
            return None, f"Kode Klien '{kode}' sudah terdaftar."

        cust = Customer(
            kode_klien=kode,
            nama_perusahaan=nama,
            npwp=str(data.get("npwp", "")).strip(),
            alamat=str(data.get("alamat", "")).strip(),
            telepon=str(data.get("telepon", "")).strip(),
        )
        session.add(cust)
        catat_log(session, user, f"Menambah Master Klien {cust.kode_klien} - {cust.nama_perusahaan}")
        try:
            session.commit()
            session.refresh(cust)
            return cust, f"Klien '{cust.nama_perusahaan}' berhasil disimpan."
        except IntegrityError:
            session.rollback()
            return None, f"Kode Klien '{kode}' sudah terdaftar."


def hapus_customer(user: dict, customer_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner",)):
        return False, "Hanya Owner yang dapat menghapus Master Klien."
    with Session(models.engine) as session:
        cust = session.get(Customer, customer_id)
        if not cust:
            return False, "Data klien tidak ditemukan."
        catat_log(session, user, f"OWNER menghapus Master Klien {cust.kode_klien} - {cust.nama_perusahaan}")
        session.delete(cust)
        session.commit()
        return True, f"Klien '{cust.nama_perusahaan}' berhasil dihapus."


# --- STAF 2: PENAWARAN & PAJAK ---
def hitung_penawaran(
    qty: int,
    harga_satuan: float,
    ppn_persen: float = 11.0,
    pph23_persen: float = 2.0,
) -> dict:
    subtotal = round(qty * harga_satuan, 2)
    ppn = round(subtotal * (ppn_persen / 100.0), 2)
    pph23 = round(subtotal * (pph23_persen / 100.0), 2)
    total_netto = round(subtotal + ppn - pph23, 2)
    return {
        "subtotal": subtotal,
        "ppn": ppn,
        "pph23": pph23,
        "total_netto": total_netto,
    }


def buat_penawaran(user: dict, data: dict) -> tuple[Optional[SalesQuotation], str]:
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf Pajak atau Owner yang dapat membuat penawaran."

    no_penawaran = str(data.get("no_penawaran", "")).strip()
    nama_klien = str(data.get("nama_klien", "")).strip()
    deskripsi = str(data.get("deskripsi_jasa", "")).strip()

    if not no_penawaran or not nama_klien or not deskripsi:
        return None, "Nomor Penawaran, Nama Klien, dan Deskripsi Jasa wajib diisi."

    try:
        qty = int(data["qty"])
        harga_satuan = float(data["harga_satuan"])
        ppn_persen = float(data.get("ppn_persen", 11.0))
        pph23_persen = float(data.get("pph23_persen", 2.0))
    except (KeyError, TypeError, ValueError):
        return None, "Qty, Harga Satuan, PPN, dan PPh 23 harus berupa angka valid."

    if qty <= 0:
        return None, "Qty harus lebih besar dari 0."
    if harga_satuan < 0:
        return None, "Harga satuan tidak boleh negatif."
    if not (0.0 <= ppn_persen <= 100.0) or not (0.0 <= pph23_persen <= 100.0):
        return None, "Persentase PPN dan PPh 23 harus berada antara 0% dan 100%."

    calc = hitung_penawaran(qty, harga_satuan, ppn_persen, pph23_persen)

    with Session(models.engine) as session:
        if session.exec(select(SalesQuotation).where(SalesQuotation.no_penawaran == no_penawaran)).first():
            return None, f"Nomor Penawaran '{no_penawaran}' sudah digunakan."

        sq = SalesQuotation(
            no_penawaran=no_penawaran,
            nama_klien=nama_klien,
            deskripsi_jasa=deskripsi,
            qty=qty,
            harga_satuan=harga_satuan,
            ppn_persen=ppn_persen,
            pph23_persen=pph23_persen,
            total_netto=calc["total_netto"],
        )
        session.add(sq)
        catat_log(
            session,
            user,
            f"Membuat Penawaran {sq.no_penawaran} untuk {sq.nama_klien} (Netto Rp {sq.total_netto:,.0f})",
        )
        try:
            session.commit()
            session.refresh(sq)
            return sq, f"Penawaran '{sq.no_penawaran}' berhasil disimpan!"
        except IntegrityError:
            session.rollback()
            return None, f"Nomor Penawaran '{no_penawaran}' sudah digunakan."


def batalkan_penawaran(user: dict, sq_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "pajak")):
        return False, "Akses ditolak: hanya Staf Pajak atau Owner yang dapat membatalkan penawaran."

    with Session(models.engine) as session:
        sq = session.get(SalesQuotation, sq_id)
        if not sq:
            return False, "Data penawaran tidak ditemukan."
        if sq.status != "Open":
            return False, f"Penawaran berstatus '{sq.status}' tidak dapat dibatalkan."
        sq.status = "Canceled"
        catat_log(session, user, f"Membatalkan Penawaran {sq.no_penawaran} ({sq.nama_klien})")
        session.commit()
        return True, f"Penawaran '{sq.no_penawaran}' dibatalkan."


# --- STAF 2: PAJAK PPh 21 ---
def buat_pph21(user: dict, data: dict) -> tuple[Optional[PajakPPh21], str]:
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf Pajak atau Owner yang dapat mencatat PPh 21."

    periode = str(data.get("periode", "")).strip()
    nama_penerima = str(data.get("nama_penerima", "")).strip()
    kategori = str(data.get("kategori", "")).strip()

    if not _PERIODE_RE.match(periode):
        return None, "Format periode harus YYYY-MM (contoh: 2026-12)."
    if not nama_penerima:
        return None, "Nama penerima wajib diisi."
    if kategori not in VALID_PPH21_CATEGORIES:
        return None, f"Kategori harus salah satu dari: {', '.join(VALID_PPH21_CATEGORIES)}."

    try:
        bruto = float(data["penghasilan_bruto"])
        potongan = float(data["potongan_pph21"])
    except (KeyError, TypeError, ValueError):
        return None, "Penghasilan bruto dan potongan PPh 21 harus berupa angka."

    if bruto <= 0:
        return None, "Penghasilan bruto harus lebih besar dari 0."
    if potongan < 0 or potongan > bruto:
        return None, "Potongan PPh 21 harus berada antara 0 dan penghasilan bruto."

    with Session(models.engine) as session:
        rec = PajakPPh21(
            periode=periode,
            nama_penerima=nama_penerima,
            kategori=kategori,
            penghasilan_bruto=round(bruto, 2),
            potongan_pph21=round(potongan, 2),
        )
        session.add(rec)
        catat_log(
            session,
            user,
            f"Input PPh 21 periode {rec.periode} untuk {rec.nama_penerima} (Potongan Rp {rec.potongan_pph21:,.0f})",
        )
        session.commit()
        session.refresh(rec)
        return rec, "Catatan PPh 21 berhasil disimpan."


def hapus_pph21(user: dict, record_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "pajak")):
        return False, "Akses ditolak."
    with Session(models.engine) as session:
        rec = session.get(PajakPPh21, record_id)
        if not rec:
            return False, "Data PPh 21 tidak ditemukan."
        catat_log(session, user, f"Menghapus catatan PPh 21 {rec.periode} - {rec.nama_penerima}")
        session.delete(rec)
        session.commit()
        return True, "Catatan PPh 21 berhasil dihapus."


# --- KEAMANAN FILE UPLOAD GAMBAR KERJA ---
def sanitize_filename_stem(raw: str) -> str:
    """Bersihkan nomor PO atau nama file menjadi aman dari path traversal & slash."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (raw or "").strip())
    cleaned = cleaned.strip("._-")
    return cleaned or "dokumen"


def _is_valid_image_bytes(ext: str, content: bytes) -> bool:
    if not content:
        return False
    if ext in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    return False


def simpan_gambar_kerja(
    no_po: str,
    original_name: str,
    content: bytes,
    upload_dir: Optional[str] = None,
) -> tuple[Optional[str], str]:
    """Validasi & simpan gambar kerja secara aman tanpa celah path traversal."""
    if not original_name or not content:
        return None, "File gambar kosong."
    if len(content) > MAX_UPLOAD_BYTES:
        return None, "Ukuran gambar melebihi batas maksimal 10 MB."

    ext = Path(os.path.basename(original_name)).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        return None, "Format file harus JPG, JPEG, atau PNG."
    if not _is_valid_image_bytes(ext, content):
        return None, "Isi file tidak sesuai format gambar JPG/PNG yang valid."

    target_dir = Path(upload_dir or models.UPLOAD_DIR).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    stem = sanitize_filename_stem(no_po)
    filename = f"{stem}{ext}"
    dest = (target_dir / filename).resolve()

    if not dest.is_relative_to(target_dir):
        return None, "Nama file tidak valid."

    # Hapus file lama dengan ekstensi berbeda untuk PO yang sama agar tidak menumpuk
    for other_ext in ALLOWED_IMAGE_EXTS:
        other_path = (target_dir / f"{stem}{other_ext}").resolve()
        if other_path != dest and other_path.is_relative_to(target_dir) and other_path.exists():
            try:
                other_path.unlink()
            except OSError:
                pass

    dest.write_bytes(content)
    return filename, f"Gambar kerja '{filename}' berhasil disimpan."


def cari_gambar_kerja(jo: JobOrder, upload_dir: Optional[str] = None) -> Optional[str]:
    """Temukan nama file gambar kerja untuk sebuah JobOrder (mendukung format baru & lama)."""
    target_dir = Path(upload_dir or models.UPLOAD_DIR).resolve()
    candidates: list[str] = []
    if getattr(jo, "gambar_kerja", ""):
        candidates.append(os.path.basename(jo.gambar_kerja))

    safe_stem = sanitize_filename_stem(jo.no_po)
    for ext in (".jpg", ".jpeg", ".png"):
        candidates.append(f"{safe_stem}{ext}")
        if "/" not in jo.no_po and "\\" not in jo.no_po and ".." not in jo.no_po:
            candidates.append(f"{jo.no_po}{ext}")

    seen = set()
    for fname in candidates:
        if not fname or fname in seen:
            continue
        seen.add(fname)
        candidate_path = (target_dir / fname).resolve()
        if candidate_path.is_relative_to(target_dir) and candidate_path.is_file():
            return fname
    return None


# --- STAF 1: JOB ORDER (PO MASUK), PEMBAYARAN & SURAT JALAN ---
def hitung_status_bayar(total_nilai_po: float, dp_masuk: float) -> str:
    if total_nilai_po > 0 and dp_masuk >= total_nilai_po:
        return "Lunas"
    if dp_masuk > 0:
        return "DP Masuk"
    return "Belum DP"


def buat_job_order(user: dict, data: dict) -> tuple[Optional[JobOrder], str]:
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak: hanya Staf Sales atau Owner yang dapat menginput PO Masuk."

    no_po = str(data.get("no_po", "")).strip()
    no_penawaran_asal = str(data.get("no_penawaran_asal", "")).strip()
    nama_klien = str(data.get("nama_klien", "")).strip()
    deskripsi = str(data.get("deskripsi_jasa", "")).strip()

    if not no_po or not nama_klien or not deskripsi:
        return None, "Nomor PO, Nama Klien, dan Deskripsi Jasa wajib diisi."

    deadline_raw = data.get("deadline")
    if isinstance(deadline_raw, date):
        deadline = deadline_raw
    elif isinstance(deadline_raw, str):
        try:
            deadline = date.fromisoformat(deadline_raw.strip())
        except ValueError:
            return None, "Format Deadline harus YYYY-MM-DD."
    else:
        return None, "Deadline wajib diisi dengan format YYYY-MM-DD."

    try:
        qty_order = int(data["qty_order"])
        harga_satuan = float(data["harga_satuan"])
        dp_masuk = float(data.get("dp_masuk", 0.0))
        estimasi_hpp = float(data.get("estimasi_hpp", 0.0))
    except (KeyError, TypeError, ValueError):
        return None, "Qty, Harga Satuan, DP Masuk, dan Estimasi HPP harus berupa angka valid."

    if qty_order <= 0:
        return None, "Qty Order harus lebih besar dari 0."
    if harga_satuan < 0 or dp_masuk < 0 or estimasi_hpp < 0:
        return None, "Harga, DP Masuk, dan Estimasi HPP tidak boleh negatif."

    total_po = round(qty_order * harga_satuan, 2)
    if dp_masuk > total_po:
        return None, f"DP Masuk (Rp {dp_masuk:,.0f}) tidak boleh melebihi Total Nilai PO (Rp {total_po:,.0f})."

    status_bayar = hitung_status_bayar(total_po, dp_masuk)
    gambar_kerja = os.path.basename(str(data.get("gambar_kerja", "")).strip())

    with Session(models.engine) as session:
        if session.exec(select(JobOrder).where(JobOrder.no_po == no_po)).first():
            return None, f"Nomor PO '{no_po}' sudah terdaftar."

        sq = None
        if no_penawaran_asal:
            sq = session.exec(
                select(SalesQuotation).where(SalesQuotation.no_penawaran == no_penawaran_asal)
            ).first()
            if not sq:
                return None, f"Referensi Penawaran '{no_penawaran_asal}' tidak ditemukan."
            if sq.status != "Open":
                return None, f"Penawaran '{no_penawaran_asal}' sudah berstatus '{sq.status}' dan tidak bisa dikonversi lagi."

        jo = JobOrder(
            no_po=no_po,
            no_penawaran_asal=no_penawaran_asal,
            deadline=deadline,
            nama_klien=nama_klien,
            deskripsi_jasa=deskripsi,
            qty_order=qty_order,
            open_qty=qty_order,
            harga_satuan=harga_satuan,
            total_nilai_po=total_po,
            dp_masuk=round(dp_masuk, 2),
            status_bayar=status_bayar,
            estimasi_hpp=round(estimasi_hpp, 2),
            gambar_kerja=gambar_kerja,
        )
        session.add(jo)

        if sq:
            sq.status = "Converted to PO"

        catat_log(
            session,
            user,
            f"Input PO Masuk {jo.no_po} ({jo.nama_klien}) - Qty {jo.qty_order}, Status Bayar: {jo.status_bayar}",
        )
        try:
            session.commit()
            session.refresh(jo)
            return jo, f"PO Masuk '{jo.no_po}' tersimpan & otomatis masuk Schedule PPIC!"
        except IntegrityError:
            session.rollback()
            return None, f"Nomor PO '{no_po}' sudah terdaftar."


def catat_pembayaran(user: dict, po_id: int, tambahan_bayar: float) -> tuple[Optional[JobOrder], str]:
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak: hanya Staf Sales atau Owner yang dapat mencatat pembayaran."

    try:
        nominal = round(float(tambahan_bayar), 2)
    except (TypeError, ValueError):
        return None, "Nominal pembayaran harus berupa angka."

    if nominal <= 0:
        return None, "Nominal pembayaran harus lebih besar dari 0."

    with Session(models.engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo:
            return None, "Job Order tidak ditemukan."

        sisa = round(jo.total_nilai_po - jo.dp_masuk, 2)
        if sisa <= 0:
            return None, f"PO {jo.no_po} sudah Lunas."
        if nominal > sisa:
            return None, f"Nominal (Rp {nominal:,.0f}) melebihi sisa tagihan (Rp {sisa:,.0f})."

        jo.dp_masuk = round(jo.dp_masuk + nominal, 2)
        jo.status_bayar = hitung_status_bayar(jo.total_nilai_po, jo.dp_masuk)
        catat_log(
            session,
            user,
            f"Catat pembayaran PO {jo.no_po} sebesar Rp {nominal:,.0f} (Status: {jo.status_bayar})",
        )
        session.commit()
        session.refresh(jo)
        return jo, f"Pembayaran Rp {nominal:,.0f} tercatat. Status bayar: {jo.status_bayar}."


def proses_surat_jalan(user: dict, po_id: int, qty_kirim: int) -> tuple[Optional[JobOrder], str]:
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak: hanya Staf Sales atau Owner yang dapat memproses Surat Jalan."

    try:
        qty = int(qty_kirim)
    except (TypeError, ValueError):
        return None, "Jumlah kirim harus berupa bilangan bulat."

    with Session(models.engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo:
            return None, "Job Order tidak ditemukan."
        if qty <= 0 or qty > jo.open_qty:
            return None, f"Jumlah kirim tidak valid atau melebihi sisa order ({jo.open_qty} unit)!"

        jo.open_qty -= qty
        if jo.open_qty == 0:
            jo.stage_ppic = "Selesai"

        catat_log(
            session,
            user,
            f"Cetak Surat Jalan PO {jo.no_po} sebanyak {qty} unit (Sisa schedule: {jo.open_qty})",
        )
        session.commit()
        session.refresh(jo)
        return jo, "Surat Jalan berhasil diproses & Schedule PPIC otomatis berkurang!"


# --- STAF 3: UPDATE STAGE PPIC & HPP AKTUAL ---
def update_progress_ppic(
    user: dict,
    po_id: int,
    stage_baru: str,
    tambahan_biaya_hpp: float = 0.0,
) -> tuple[Optional[JobOrder], str]:
    if not _has_role(user, ("owner", "ppic")):
        return None, "Akses ditolak: hanya Staf PPIC atau Owner yang dapat memperbarui progres produksi."

    if stage_baru not in VALID_PPIC_STAGES:
        return None, f"Tahap PPIC tidak valid. Pilihan: {', '.join(VALID_PPIC_STAGES)}."

    try:
        biaya = round(float(tambahan_biaya_hpp or 0.0), 2)
    except (TypeError, ValueError):
        return None, "Tambahan biaya HPP harus berupa angka."

    if biaya < 0:
        return None, "Tambahan biaya HPP tidak boleh negatif."

    with Session(models.engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo:
            return None, "Job Order tidak ditemukan."

        jo.stage_ppic = stage_baru
        jo.hpp_aktual = round(jo.hpp_aktual + biaya, 2)
        detail_biaya = f", +HPP Rp {biaya:,.0f} (Total HPP: Rp {jo.hpp_aktual:,.0f})" if biaya > 0 else ""
        catat_log(session, user, f"PPIC update PO {jo.no_po} ke tahap '{stage_baru}'{detail_biaya}")
        session.commit()
        session.refresh(jo)
        return jo, f"Progres PO {jo.no_po} diperbarui ke tahap '{stage_baru}'."


# --- OWNER: HAPUS JOB ORDER & EXPORT EXCEL ---
def hapus_job_order(user: dict, po_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner",)):
        return False, "Akses ditolak: hanya Owner yang dapat menghapus Job Order."

    with Session(models.engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo:
            return False, "Job Order tidak ditemukan."

        # Hapus gambar kerja terkait bila ada
        gambar = cari_gambar_kerja(jo)
        if gambar:
            target_dir = Path(models.UPLOAD_DIR).resolve()
            img_path = (target_dir / gambar).resolve()
            if img_path.is_relative_to(target_dir) and img_path.is_file():
                try:
                    img_path.unlink()
                except OSError:
                    pass

        no_po = jo.no_po
        catat_log(session, user, f"OWNER menghapus PO {no_po} ({jo.nama_klien})")
        session.delete(jo)
        session.commit()
        return True, f"Job Order '{no_po}' berhasil dihapus."


def export_laporan_excel(user: dict) -> tuple[Optional[bytes], str]:
    """Export laporan Laba/Rugi Job Order, Penawaran & PPh 21, dan Audit Log ke Excel (.xlsx)."""
    if not _has_role(user, ("owner",)):
        return None, "Akses ditolak: hanya Owner yang dapat mengunduh laporan Excel."

    with Session(models.engine) as session:
        orders = session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()
        quotations = session.exec(select(SalesQuotation).order_by(SalesQuotation.id.desc())).all()
        pph_records = session.exec(select(PajakPPh21).order_by(PajakPPh21.periode.desc())).all()
        logs = session.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(500)).all()

    wb = Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    bold_font = Font(bold=True)

    # Sheet 1: Laba/Rugi Job Order
    ws1 = wb.active
    ws1.title = "Laba Rugi Job Order"
    headers1 = [
        "No. PO",
        "Tanggal PO",
        "Deadline",
        "Klien",
        "Deskripsi Jasa",
        "Qty Order",
        "Sisa Kirim",
        "Stage PPIC",
        "Status Bayar",
        "Nilai PO (Rp)",
        "DP / Bayar (Rp)",
        "HPP Aktual (Rp)",
        "Laba Kotor (Rp)",
    ]
    ws1.append(headers1)
    for col_idx in range(1, len(headers1) + 1):
        cell = ws1.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    total_omzet = 0.0
    total_dp = 0.0
    total_hpp = 0.0
    for o in orders:
        laba = round(o.total_nilai_po - o.hpp_aktual, 2)
        total_omzet += o.total_nilai_po
        total_dp += o.dp_masuk
        total_hpp += o.hpp_aktual
        ws1.append([
            o.no_po,
            str(o.tanggal_po),
            str(o.deadline),
            o.nama_klien,
            o.deskripsi_jasa,
            o.qty_order,
            o.open_qty,
            o.stage_ppic,
            o.status_bayar,
            o.total_nilai_po,
            o.dp_masuk,
            o.hpp_aktual,
            laba,
        ])

    summary_row = ws1.max_row + 1
    ws1.cell(row=summary_row, column=1, value="TOTAL").font = bold_font
    ws1.cell(row=summary_row, column=10, value=round(total_omzet, 2)).font = bold_font
    ws1.cell(row=summary_row, column=11, value=round(total_dp, 2)).font = bold_font
    ws1.cell(row=summary_row, column=12, value=round(total_hpp, 2)).font = bold_font
    ws1.cell(row=summary_row, column=13, value=round(total_omzet - total_hpp, 2)).font = bold_font

    for r in range(2, summary_row + 1):
        for c in (10, 11, 12, 13):
            ws1.cell(row=r, column=c).number_format = "#,##0"

    # Sheet 2: Penawaran
    ws2 = wb.create_sheet(title="Penawaran")
    headers2 = ["No. Penawaran", "Tanggal", "Klien", "Deskripsi", "Qty", "Harga Satuan", "PPN %", "PPh 23 %", "Total Netto", "Status"]
    ws2.append(headers2)
    for col_idx in range(1, len(headers2) + 1):
        cell = ws2.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    for s in quotations:
        ws2.append([
            s.no_penawaran,
            str(s.tanggal),
            s.nama_klien,
            s.deskripsi_jasa,
            s.qty,
            s.harga_satuan,
            s.ppn_persen,
            s.pph23_persen,
            s.total_netto,
            s.status,
        ])

    # Sheet 3: PPh 21
    ws3 = wb.create_sheet(title="Pajak PPh 21")
    headers3 = ["Periode", "Nama Penerima", "Kategori", "Penghasilan Bruto (Rp)", "Potongan PPh 21 (Rp)"]
    ws3.append(headers3)
    for col_idx in range(1, len(headers3) + 1):
        cell = ws3.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    for p in pph_records:
        ws3.append([p.periode, p.nama_penerima, p.kategori, p.penghasilan_bruto, p.potongan_pph21])

    # Sheet 4: Audit Log
    ws4 = wb.create_sheet(title="Audit Log")
    headers4 = ["Waktu", "Username", "Role", "Aktivitas"]
    ws4.append(headers4)
    for col_idx in range(1, len(headers4) + 1):
        cell = ws4.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    for l in logs:
        ts = l.waktu.astimezone() if l.waktu.tzinfo else l.waktu
        ws4.append([ts.strftime("%Y-%m-%d %H:%M:%S"), l.username, l.role, l.aktivitas])

    for ws in (ws1, ws2, ws3, ws4):
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "Laporan Excel berhasil dibuat."
