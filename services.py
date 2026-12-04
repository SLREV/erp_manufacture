import io
import json
import os
import re
import socket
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
    MaterialOrder,
    PajakPPh21,
    PurchaseOrderSupplier,
    SalesQuotation,
    Supplier,
    TransaksiKas,
    User,
    VALID_KAS_JENIS,
    VALID_KAS_KATEGORI,
    VALID_KAS_METODE,
    VALID_MATERIAL_ORDER_STATUS,
    VALID_PPH21_CATEGORIES,
    VALID_PPIC_STAGES,
    VALID_ROLES,
    VALID_SUPPLIER_DELIVERY_STATUS,
    hash_pwd,
    is_legacy_hash,
    verify_pwd,
)

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
_PERIODE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _has_role(user: Optional[dict], allowed_roles: tuple[str, ...]) -> bool:
    return bool(user and user.get("role") in allowed_roles)


def get_lan_ips() -> list[str]:
    """Deteksi alamat IPv4 LAN Komputer Induk secara ringan tanpa dependensi tambahan."""
    ips: list[str] = []

    # Metode 1: Deteksi interface outbound utama (tanpa mengirim paket ke internet)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            primary_ip = s.getsockname()[0]
            if primary_ip and not primary_ip.startswith(("127.", "169.254.")):
                ips.append(primary_ip)
    except OSError:
        pass

    # Metode 2: Cek seluruh IPv4 dari hostname lokal
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    return ips


def get_lan_urls(port: Optional[int] = None) -> list[str]:
    """Kembalikan daftar URL akses LAN (mis. http://192.168.1.10:8080) untuk komputer Staf 1/2/PPIC."""
    actual_port = port if port is not None else int(os.environ.get("ERP_PORT", "8080"))
    urls = [f"http://{ip}:{actual_port}" for ip in get_lan_ips()]
    if not urls:
        urls.append(f"http://localhost:{actual_port}")
    return urls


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


def ubah_nama_user(actor: dict, target_user_id: int, nama_baru: str) -> tuple[Optional[User], str]:
    """Ubah nama lengkap / nama sapaan operator (khusus Owner)."""
    if not _has_role(actor, ("owner",)):
        return None, "Akses ditolak: hanya Owner yang dapat mengubah nama pengguna."

    clean_nama = (nama_baru or "").strip()
    if len(clean_nama) < 2 or len(clean_nama) > 80:
        return None, "Nama tampilan harus antara 2 hingga 80 karakter."

    with Session(models.engine) as session:
        target = session.get(User, target_user_id)
        if not target:
            return None, "Data pengguna tidak ditemukan."
        nama_lama = target.nama_lengkap
        target.nama_lengkap = clean_nama
        catat_log(
            session,
            actor,
            f"Mengubah nama tampilan user '{target.username}' dari '{nama_lama}' menjadi '{clean_nama}'",
        )
        session.commit()
        session.refresh(target)
        return target, f"Nama tampilan berhasil diubah menjadi '{clean_nama}'!"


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

        for field_name in (
            "offset_po_x",
            "offset_po_y",
            "offset_sj_x",
            "offset_sj_y",
            "offset_inv_x",
            "offset_inv_y",
        ):
            if field_name in data and data[field_name] is not None:
                try:
                    val = round(float(data[field_name]), 2)
                except (TypeError, ValueError):
                    return None, f"Nilai kalibrasi {field_name} harus berupa angka (mm)."
                if not (-50.0 <= val <= 50.0):
                    return None, f"Nilai kalibrasi {field_name} harus antara -50 mm hingga +50 mm."
                setattr(profile, field_name, val)

        catat_log(session, user, f"OWNER memperbarui Profil Perusahaan ({profile.nama_perusahaan})")
        session.commit()
        session.refresh(profile)
        return profile, "Profil Perusahaan & Kalibrasi Cetak berhasil disimpan."


def cari_alamat_klien(nama_klien: str) -> str:
    """Ambil alamat klien dari Master Business Partner bila terdaftar."""
    clean = (nama_klien or "").strip()
    if not clean:
        return ""
    with Session(models.engine) as session:
        cust = session.exec(select(Customer).where(Customer.nama_perusahaan == clean)).first()
        return (cust.alamat or "").strip() if cust else ""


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


def edit_customer(user: dict, customer_id: int, data: dict) -> tuple[Optional[Customer], str]:
    if not _has_role(user, ("owner", "sales", "pajak")):
        return None, "Akses ditolak: Anda tidak memiliki hak mengubah Master Klien."

    kode = str(data.get("kode_klien", "")).strip()
    nama = str(data.get("nama_perusahaan", "")).strip()
    if not kode or not nama:
        return None, "Kode Klien dan Nama Perusahaan wajib diisi."

    with Session(models.engine) as session:
        cust = session.get(Customer, customer_id)
        if not cust:
            return None, "Data klien tidak ditemukan."
        if kode != cust.kode_klien:
            if session.exec(select(Customer).where(Customer.kode_klien == kode)).first():
                return None, f"Kode Klien '{kode}' sudah terdaftar."

        cust.kode_klien = kode
        cust.nama_perusahaan = nama
        cust.npwp = str(data.get("npwp", "")).strip()
        cust.alamat = str(data.get("alamat", "")).strip()
        cust.telepon = str(data.get("telepon", "")).strip()
        catat_log(session, user, f"Memperbarui Master Klien {cust.kode_klien} - {cust.nama_perusahaan}")
        session.commit()
        session.refresh(cust)
        return cust, f"Data klien '{cust.nama_perusahaan}' berhasil diperbarui."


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


# --- MASTER SUPPLIER ---
def daftar_supplier() -> list[Supplier]:
    with Session(models.engine) as session:
        return list(session.exec(select(Supplier).order_by(Supplier.nama_supplier)).all())


def cari_supplier(nama_supplier: str) -> Optional[Supplier]:
    clean = (nama_supplier or "").strip()
    if not clean:
        return None
    with Session(models.engine) as session:
        return session.exec(select(Supplier).where(Supplier.nama_supplier == clean)).first()


def cari_alamat_supplier(nama_supplier: str) -> str:
    """Ambil alamat supplier dari Master Supplier bila terdaftar."""
    sup = cari_supplier(nama_supplier)
    return (sup.alamat or "").strip() if sup else ""


def buat_supplier(user: dict, data: dict) -> tuple[Optional[Supplier], str]:
    if not _has_role(user, ("owner", "sales", "pajak")):
        return None, "Akses ditolak: Anda tidak memiliki hak menambah Master Supplier."

    kode = str(data.get("kode_supplier", "")).strip()
    nama = str(data.get("nama_supplier", "")).strip()
    if not kode or not nama:
        return None, "Kode Supplier dan Nama Supplier wajib diisi."

    with Session(models.engine) as session:
        if session.exec(select(Supplier).where(Supplier.kode_supplier == kode)).first():
            return None, f"Kode Supplier '{kode}' sudah terdaftar."

        sup = Supplier(
            kode_supplier=kode,
            nama_supplier=nama,
            pic=str(data.get("pic", "")).strip(),
            npwp=str(data.get("npwp", "")).strip(),
            telepon=str(data.get("telepon", "")).strip(),
            alamat=str(data.get("alamat", "")).strip(),
        )
        session.add(sup)
        catat_log(session, user, f"Menambah Master Supplier {sup.kode_supplier} - {sup.nama_supplier}")
        try:
            session.commit()
            session.refresh(sup)
            return sup, f"Supplier '{sup.nama_supplier}' berhasil disimpan."
        except IntegrityError:
            session.rollback()
            return None, f"Kode Supplier '{kode}' sudah terdaftar."


def edit_supplier(user: dict, supplier_id: int, data: dict) -> tuple[Optional[Supplier], str]:
    if not _has_role(user, ("owner", "sales", "pajak")):
        return None, "Akses ditolak: Anda tidak memiliki hak mengubah Master Supplier."

    kode = str(data.get("kode_supplier", "")).strip()
    nama = str(data.get("nama_supplier", "")).strip()
    if not kode or not nama:
        return None, "Kode Supplier dan Nama Supplier wajib diisi."

    with Session(models.engine) as session:
        sup = session.get(Supplier, supplier_id)
        if not sup:
            return None, "Data supplier tidak ditemukan."
        if kode != sup.kode_supplier:
            if session.exec(select(Supplier).where(Supplier.kode_supplier == kode)).first():
                return None, f"Kode Supplier '{kode}' sudah terdaftar."

        sup.kode_supplier = kode
        sup.nama_supplier = nama
        sup.pic = str(data.get("pic", "")).strip()
        sup.npwp = str(data.get("npwp", "")).strip()
        sup.telepon = str(data.get("telepon", "")).strip()
        sup.alamat = str(data.get("alamat", "")).strip()
        catat_log(session, user, f"Memperbarui Master Supplier {sup.kode_supplier} - {sup.nama_supplier}")
        session.commit()
        session.refresh(sup)
        return sup, f"Data supplier '{sup.nama_supplier}' berhasil diperbarui."


def hapus_supplier(user: dict, supplier_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner",)):
        return False, "Hanya Owner yang dapat menghapus Master Supplier."
    with Session(models.engine) as session:
        sup = session.get(Supplier, supplier_id)
        if not sup:
            return False, "Data supplier tidak ditemukan."
        catat_log(session, user, f"OWNER menghapus Master Supplier {sup.kode_supplier} - {sup.nama_supplier}")
        session.delete(sup)
        session.commit()
        return True, f"Supplier '{sup.nama_supplier}' berhasil dihapus."


# --- STAF 2: PENAWARAN & PAJAK ---
def normalize_quotation_items(
    raw_items: Optional[list[dict]],
    fallback_desc: str = "",
    fallback_qty: int = 1,
    fallback_harga: float = 0.0,
) -> tuple[list[dict], str]:
    """Validasi & normalisasi daftar item Penawaran (Part Name bisa banyak baris)."""
    if raw_items is not None and len(raw_items) > 0:
        cleaned: list[dict] = []
        for idx, item in enumerate(raw_items, start=1):
            part_name = str(item.get("part_name") or item.get("nama_item") or "").strip()
            if not part_name:
                return [], f"Part Name baris ke-{idx} wajib diisi."
            item_number = str(item.get("item_number", "")).strip()
            no_cs = str(item.get("no_cs", "")).strip()
            drawing_no = str(item.get("drawing_no", "")).strip()
            material = str(item.get("material", "")).strip()
            type_of_work = str(item.get("type_of_work", "")).strip()
            satuan = str(item.get("satuan", "UNIT")).strip() or "UNIT"
            try:
                qty = int(item.get("qty", 0))
                harga = float(item.get("harga_satuan", item.get("prices", 0)))
            except (TypeError, ValueError):
                return [], f"Qty dan Prices baris ke-{idx} harus berupa angka valid."
            if qty <= 0:
                return [], f"Qty baris ke-{idx} harus lebih besar dari 0."
            if harga < 0:
                return [], f"Prices baris ke-{idx} tidak boleh negatif."
            cleaned.append(
                {
                    "item_number": item_number,
                    "no_cs": no_cs,
                    "drawing_no": drawing_no,
                    "part_name": part_name,
                    "material": material,
                    "type_of_work": type_of_work,
                    "qty": qty,
                    "satuan": satuan,
                    "harga_satuan": harga,
                    "subtotal": round(qty * harga, 2),
                }
            )
        return cleaned, ""

    desc = str(fallback_desc or "").strip()
    if not desc:
        return [], "Minimal 1 item / Part Name wajib diisi."
    try:
        qty = int(fallback_qty)
        harga = float(fallback_harga)
    except (TypeError, ValueError):
        return [], "Qty dan Harga Satuan harus berupa angka valid."
    if qty <= 0:
        return [], "Qty harus lebih besar dari 0."
    if harga < 0:
        return [], "Harga satuan tidak boleh negatif."
    return (
        [
            {
                "item_number": "",
                "no_cs": "",
                "drawing_no": "",
                "part_name": desc,
                "material": "",
                "type_of_work": "",
                "qty": qty,
                "satuan": "UNIT",
                "harga_satuan": harga,
                "subtotal": round(qty * harga, 2),
            }
        ],
        "",
    )


def get_quotation_items(sq) -> list[dict]:
    """Ambil daftar item Penawaran dari items_json (fallback otomatis untuk data lama)."""
    if isinstance(sq, dict):
        raw_items = sq.get("items")
        if isinstance(raw_items, list):
            result = []
            for it in raw_items:
                qty = max(1, int(it.get("qty", 1) or 1))
                harga = float(it.get("harga_satuan", it.get("prices", 0.0)) or 0.0)
                result.append(
                    {
                        "item_number": str(it.get("item_number", "")).strip(),
                        "no_cs": str(it.get("no_cs", "")).strip(),
                        "drawing_no": str(it.get("drawing_no", "")).strip(),
                        "part_name": str(it.get("part_name") or it.get("nama_item") or "").strip(),
                        "material": str(it.get("material", "")).strip(),
                        "type_of_work": str(it.get("type_of_work", "")).strip(),
                        "qty": qty,
                        "satuan": str(it.get("satuan", "UNIT")).strip() or "UNIT",
                        "harga_satuan": harga,
                        "subtotal": round(float(it.get("subtotal", qty * harga)), 2),
                    }
                )
            return result
    raw_json = getattr(sq, "items_json", "") or ""
    if raw_json and raw_json != "[]":
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list) and parsed:
                result = []
                for it in parsed:
                    qty = max(1, int(it.get("qty", 1)))
                    harga = float(it.get("harga_satuan", it.get("prices", 0.0)))
                    result.append(
                        {
                            "item_number": str(it.get("item_number", "")).strip(),
                            "no_cs": str(it.get("no_cs", "")).strip(),
                            "drawing_no": str(it.get("drawing_no", "")).strip(),
                            "part_name": str(it.get("part_name") or it.get("nama_item") or "").strip(),
                            "material": str(it.get("material", "")).strip(),
                            "type_of_work": str(it.get("type_of_work", "")).strip(),
                            "qty": qty,
                            "satuan": str(it.get("satuan", "UNIT")).strip() or "UNIT",
                            "harga_satuan": harga,
                            "subtotal": round(float(it.get("subtotal", qty * harga)), 2),
                        }
                    )
                return result
        except (TypeError, ValueError, json.JSONDecodeError):
            pass

    qty = max(1, int(getattr(sq, "qty", 1) or 1))
    harga = float(getattr(sq, "harga_satuan", 0.0) or 0.0)
    return [
        {
            "item_number": "",
            "no_cs": "",
            "drawing_no": "",
            "part_name": str(getattr(sq, "deskripsi_jasa", "")).strip(),
            "material": "",
            "type_of_work": "",
            "qty": qty,
            "satuan": "UNIT",
            "harga_satuan": harga,
            "subtotal": round(qty * harga, 2),
        }
    ]


def hitung_penawaran(
    qty: int,
    harga_satuan: float,
    ppn_persen: float = 11.0,
    pph23_persen: float = 2.0,
) -> dict:
    subtotal = round(qty * harga_satuan, 2)
    return hitung_penawaran_subtotal(subtotal, ppn_persen, pph23_persen)


def hitung_penawaran_subtotal(
    subtotal: float,
    ppn_persen: float = 11.0,
    pph23_persen: float = 2.0,
) -> dict:
    subtotal = round(float(subtotal), 2)
    ppn = round(subtotal * (ppn_persen / 100.0), 2)
    pph23 = round(subtotal * (pph23_persen / 100.0), 2)
    total_netto = round(subtotal + ppn - pph23, 2)
    return {
        "subtotal": subtotal,
        "ppn": ppn,
        "pph23": pph23,
        "total_netto": total_netto,
    }


def _parse_sq_payload(data: dict) -> tuple[Optional[dict], str]:
    no_penawaran = str(data.get("no_penawaran", "")).strip()
    nama_klien = str(data.get("nama_klien", "")).strip()
    if not no_penawaran or not nama_klien:
        return None, "Nomor Penawaran dan Nama Klien wajib diisi."

    raw_items = data.get("items")
    items, err = normalize_quotation_items(
        raw_items if isinstance(raw_items, list) and len(raw_items) > 0 else None,
        fallback_desc=str(data.get("deskripsi_jasa", "")),
        fallback_qty=data.get("qty", 0),
        fallback_harga=data.get("harga_satuan", 0),
    )
    if err:
        return None, err

    try:
        ppn_persen = float(data.get("ppn_persen", 11.0))
        pph23_persen = float(data.get("pph23_persen", 2.0))
    except (TypeError, ValueError):
        return None, "PPN dan PPh 23 harus berupa angka valid."

    if not (0.0 <= ppn_persen <= 100.0) or not (0.0 <= pph23_persen <= 100.0):
        return None, "Persentase PPN dan PPh 23 harus berada antara 0% dan 100%."

    raw_tgl = data.get("tanggal")
    if isinstance(raw_tgl, date):
        tanggal = raw_tgl
    elif raw_tgl:
        try:
            tanggal = date.fromisoformat(str(raw_tgl).strip())
        except ValueError:
            return None, "Format tanggal penawaran tidak valid (gunakan YYYY-MM-DD)."
    else:
        tanggal = date.today()

    subtotal = round(sum(it["subtotal"] for it in items), 2)
    total_qty = sum(it["qty"] for it in items)
    avg_harga = round(subtotal / total_qty, 2) if total_qty > 0 else 0.0
    calc = hitung_penawaran_subtotal(subtotal, ppn_persen, pph23_persen)

    if len(items) == 1:
        deskripsi_summary = items[0]["part_name"]
    else:
        deskripsi_summary = "; ".join(f"{it['part_name']} ({it['qty']} {it['satuan']})" for it in items)

    return {
        "no_penawaran": no_penawaran,
        "no_pr": str(data.get("no_pr", "")).strip(),
        "tanggal": tanggal,
        "kota": str(data.get("kota", "Bekasi")).strip() or "Bekasi",
        "nama_klien": nama_klien,
        "alamat_klien": str(data.get("alamat_klien", "")).strip(),
        "pic_klien": str(data.get("pic_klien", "")).strip(),
        "departemen_klien": str(data.get("departemen_klien", "")).strip(),
        "deskripsi_jasa": deskripsi_summary,
        "items_json": json.dumps(items, ensure_ascii=False),
        "qty": total_qty,
        "harga_satuan": avg_harga,
        "ppn_persen": ppn_persen,
        "pph23_persen": pph23_persen,
        "total_netto": calc["total_netto"],
        "perkiraan_penyerahan": str(data.get("perkiraan_penyerahan", "30 Hari setelah terima PO")).strip()
        or "30 Hari setelah terima PO",
        "masa_berlaku": str(data.get("masa_berlaku", "1 Minggu dari penawaran")).strip()
        or "1 Minggu dari penawaran",
        "syarat_pembayaran": str(data.get("syarat_pembayaran", "30 Hari")).strip() or "30 Hari",
        "catatan_pajak": str(data.get("catatan_pajak", "Harga belum termasuk PPN 11%")).strip(),
        "nama_penandatangan": str(data.get("nama_penandatangan", "Yohanes Susanto")).strip() or "Yohanes Susanto",
        "tampilkan_ttd": bool(data.get("tampilkan_ttd", True)),
        "show_item_number": bool(data.get("show_item_number", True)),
        "show_no_cs": bool(data.get("show_no_cs", True)),
        "show_drawing_no": bool(data.get("show_drawing_no", True)),
        "show_material": bool(data.get("show_material", True)),
        "show_type_of_work": bool(data.get("show_type_of_work", True)),
        "items": items,
        "subtotal": subtotal,
    }, ""


def buat_penawaran(user: dict, data: dict) -> tuple[Optional[SalesQuotation], str]:
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf Pajak atau Owner yang dapat membuat penawaran."

    parsed, err = _parse_sq_payload(data)
    if err or not parsed:
        return None, err

    no_penawaran = parsed["no_penawaran"]
    with Session(models.engine) as session:
        if session.exec(select(SalesQuotation).where(SalesQuotation.no_penawaran == no_penawaran)).first():
            return None, f"Nomor Penawaran '{no_penawaran}' sudah digunakan."

        sq = SalesQuotation(
            no_penawaran=no_penawaran,
            no_pr=parsed["no_pr"],
            tanggal=parsed["tanggal"],
            kota=parsed["kota"],
            nama_klien=parsed["nama_klien"],
            alamat_klien=parsed["alamat_klien"],
            pic_klien=parsed["pic_klien"],
            departemen_klien=parsed["departemen_klien"],
            deskripsi_jasa=parsed["deskripsi_jasa"],
            items_json=parsed["items_json"],
            qty=parsed["qty"],
            harga_satuan=parsed["harga_satuan"],
            ppn_persen=parsed["ppn_persen"],
            pph23_persen=parsed["pph23_persen"],
            total_netto=parsed["total_netto"],
            perkiraan_penyerahan=parsed["perkiraan_penyerahan"],
            masa_berlaku=parsed["masa_berlaku"],
            syarat_pembayaran=parsed["syarat_pembayaran"],
            catatan_pajak=parsed["catatan_pajak"],
            nama_penandatangan=parsed["nama_penandatangan"],
            tampilkan_ttd=parsed["tampilkan_ttd"],
            show_item_number=parsed["show_item_number"],
            show_no_cs=parsed["show_no_cs"],
            show_drawing_no=parsed["show_drawing_no"],
            show_material=parsed["show_material"],
            show_type_of_work=parsed["show_type_of_work"],
        )
        session.add(sq)
        catat_log(
            session,
            user,
            f"Membuat Penawaran {sq.no_penawaran} untuk {sq.nama_klien} "
            f"({len(parsed['items'])} item, Subtotal Rp {parsed['subtotal']:,.0f}, Netto Rp {sq.total_netto:,.0f})",
        )
        try:
            session.commit()
            session.refresh(sq)
            return sq, f"Penawaran '{sq.no_penawaran}' ({len(parsed['items'])} item) berhasil disimpan!"
        except IntegrityError:
            session.rollback()
            return None, f"Nomor Penawaran '{no_penawaran}' sudah digunakan."


def update_penawaran(user: dict, sq_id: int, data: dict) -> tuple[Optional[SalesQuotation], str]:
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf Pajak atau Owner yang dapat mengedit penawaran."

    parsed, err = _parse_sq_payload(data)
    if err or not parsed:
        return None, err

    with Session(models.engine) as session:
        sq = session.get(SalesQuotation, sq_id)
        if not sq:
            return None, "Data penawaran tidak ditemukan."

        no_baru = parsed["no_penawaran"]
        if no_baru != sq.no_penawaran:
            if session.exec(select(SalesQuotation).where(SalesQuotation.no_penawaran == no_baru)).first():
                return None, f"Nomor Penawaran '{no_baru}' sudah digunakan."

        sq.no_penawaran = no_baru
        sq.no_pr = parsed["no_pr"]
        sq.tanggal = parsed["tanggal"]
        sq.kota = parsed["kota"]
        sq.nama_klien = parsed["nama_klien"]
        sq.alamat_klien = parsed["alamat_klien"]
        sq.pic_klien = parsed["pic_klien"]
        sq.departemen_klien = parsed["departemen_klien"]
        sq.deskripsi_jasa = parsed["deskripsi_jasa"]
        sq.items_json = parsed["items_json"]
        sq.qty = parsed["qty"]
        sq.harga_satuan = parsed["harga_satuan"]
        sq.ppn_persen = parsed["ppn_persen"]
        sq.pph23_persen = parsed["pph23_persen"]
        sq.total_netto = parsed["total_netto"]
        sq.perkiraan_penyerahan = parsed["perkiraan_penyerahan"]
        sq.masa_berlaku = parsed["masa_berlaku"]
        sq.syarat_pembayaran = parsed["syarat_pembayaran"]
        sq.catatan_pajak = parsed["catatan_pajak"]
        sq.nama_penandatangan = parsed["nama_penandatangan"]
        sq.tampilkan_ttd = parsed["tampilkan_ttd"]
        sq.show_item_number = parsed["show_item_number"]
        sq.show_no_cs = parsed["show_no_cs"]
        sq.show_drawing_no = parsed["show_drawing_no"]
        sq.show_material = parsed["show_material"]
        sq.show_type_of_work = parsed["show_type_of_work"]

        catat_log(
            session,
            user,
            f"Mengedit Penawaran {sq.no_penawaran} ({sq.nama_klien}, {len(parsed['items'])} item, Subtotal Rp {parsed['subtotal']:,.0f})",
        )
        session.commit()
        session.refresh(sq)
        return sq, f"Penawaran '{sq.no_penawaran}' berhasil diperbarui!"


def hapus_penawaran(user: dict, sq_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "pajak")):
        return False, "Akses ditolak: hanya Staf Pajak atau Owner yang dapat menghapus penawaran."

    with Session(models.engine) as session:
        sq = session.get(SalesQuotation, sq_id)
        if not sq:
            return False, "Data penawaran tidak ditemukan."
        no_sq = sq.no_penawaran
        klien = sq.nama_klien
        catat_log(session, user, f"Menghapus Penawaran {no_sq} ({klien})")
        session.delete(sq)
        session.commit()
        return True, f"Penawaran '{no_sq}' berhasil dihapus."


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


# --- HELPER MULTI-ITEM & SPESIFIKASI PRODUK PO ---
def normalize_po_items(
    raw_items: Optional[list[dict]],
    fallback_name: str = "",
    fallback_spec: str = "",
    fallback_qty=None,
    fallback_satuan: str = "pcs",
    fallback_harga=None,
) -> tuple[Optional[list[dict]], str]:
    """Normalisasi & validasi daftar item PO (mendukung 1 item maupun multi-item dengan spesifikasi produk)."""
    items_source = raw_items if isinstance(raw_items, list) and len(raw_items) > 0 else None

    if items_source is None:
        nama = str(fallback_name or "").strip()
        spec = str(fallback_spec or "").strip()
        if not nama:
            return None, "Minimal satu item produk/jasa wajib diisi."
        try:
            qty = int(fallback_qty)
            harga = float(fallback_harga)
        except (TypeError, ValueError):
            return None, "Qty dan Harga Satuan harus berupa angka valid."
        if qty <= 0:
            return None, "Qty harus lebih besar dari 0."
        if harga < 0:
            return None, "Harga Satuan tidak boleh negatif."
        satuan = str(fallback_satuan or "pcs").strip() or "pcs"
        return [
            {
                "nama_item": nama,
                "spesifikasi": spec,
                "qty": qty,
                "satuan": satuan,
                "harga_satuan": round(harga, 2),
                "subtotal": round(qty * harga, 2),
            }
        ], ""

    normalized: list[dict] = []
    for idx, row in enumerate(items_source, start=1):
        if not isinstance(row, dict):
            return None, f"Format item ke-{idx} tidak valid."
        nama = str(row.get("nama_item", "")).strip()
        spec = str(row.get("spesifikasi", "")).strip()
        satuan = str(row.get("satuan", "pcs") or "pcs").strip() or "pcs"
        if not nama:
            return None, f"Item ke-{idx}: Nama Produk/Jasa wajib diisi."
        try:
            qty = int(row.get("qty"))
            harga = float(row.get("harga_satuan", 0.0))
        except (TypeError, ValueError):
            return None, f"Item ke-{idx} ('{nama}'): Qty dan Harga Satuan harus berupa angka valid."
        if qty <= 0:
            return None, f"Item ke-{idx} ('{nama}'): Qty harus lebih besar dari 0."
        if harga < 0:
            return None, f"Item ke-{idx} ('{nama}'): Harga Satuan tidak boleh negatif."
        item_dict = {
            "nama_item": nama,
            "spesifikasi": spec,
            "qty": qty,
            "satuan": satuan,
            "harga_satuan": round(harga, 2),
            "subtotal": round(qty * harga, 2),
        }
        if "re_schedule" in row:
            item_dict["re_schedule"] = str(row.get("re_schedule") or "").strip()
        if "progress_persen" in row and row.get("progress_persen") not in (None, ""):
            try:
                pct = int(round(float(row.get("progress_persen"))))
                if 0 <= pct <= 100:
                    item_dict["progress_persen"] = pct
            except (TypeError, ValueError):
                pass
        if "keterangan" in row:
            item_dict["keterangan"] = str(row.get("keterangan") or "").strip()
        normalized.append(item_dict)

    if not normalized:
        return None, "Minimal satu item produk/jasa wajib diisi."
    return normalized, ""


def summarize_po_items(items: list[dict]) -> dict:
    """Ringkas daftar item PO ke kolom utama agar kompatibel dengan tabel, PPIC, dan laporan."""
    total_qty = sum(int(it["qty"]) for it in items)
    subtotal = round(sum(float(it["subtotal"]) for it in items), 2)
    harga_satuan = (
        float(items[0]["harga_satuan"])
        if len(items) == 1
        else (round(subtotal / total_qty, 2) if total_qty > 0 else 0.0)
    )
    if len(items) == 1:
        deskripsi = items[0]["nama_item"]
        spesifikasi = items[0].get("spesifikasi", "")
        satuan = items[0].get("satuan", "pcs") or "pcs"
    else:
        deskripsi = f"{items[0]['nama_item']} (+{len(items) - 1} item lainnya)"
        spec_parts = [
            f"{it['nama_item']}: {it['spesifikasi']}"
            for it in items
            if str(it.get("spesifikasi", "")).strip()
        ]
        spesifikasi = " | ".join(spec_parts) if spec_parts else f"{len(items)} item produk"
        satuan_set = {str(it.get("satuan", "pcs") or "pcs").strip() for it in items}
        satuan = next(iter(satuan_set)) if len(satuan_set) == 1 else "item"

    return {
        "deskripsi": deskripsi,
        "spesifikasi": spesifikasi,
        "total_qty": total_qty,
        "satuan": satuan,
        "subtotal": subtotal,
        "harga_satuan": harga_satuan,
        "items_json": json.dumps(items, ensure_ascii=False),
    }


def get_job_order_items(jo: JobOrder) -> list[dict]:
    """Kembalikan daftar item untuk sebuah JobOrder (otomatis mendukung PO lama, multi-item & progres PPIC)."""
    raw = getattr(jo, "items_json", "") or ""
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and len(parsed) > 0:
                result = []
                for it in parsed:
                    if not isinstance(it, dict):
                        continue
                    pct_raw = it.get("progress_persen", None)
                    pct_val = None
                    if pct_raw not in (None, ""):
                        try:
                            pct_val = max(0, min(100, int(round(float(pct_raw)))))
                        except (TypeError, ValueError):
                            pct_val = None
                    result.append(
                        {
                            "nama_item": str(it.get("nama_item", "")),
                            "spesifikasi": str(it.get("spesifikasi", "")),
                            "qty": int(it.get("qty", 1)),
                            "satuan": str(it.get("satuan", "pcs") or "pcs"),
                            "harga_satuan": float(it.get("harga_satuan", 0.0)),
                            "subtotal": float(
                                it.get("subtotal", round(int(it.get("qty", 1)) * float(it.get("harga_satuan", 0.0)), 2))
                            ),
                            "re_schedule": str(it.get("re_schedule", "") or "").strip(),
                            "progress_persen": pct_val,
                            "keterangan": str(it.get("keterangan", "") or "").strip(),
                        }
                    )
                if result:
                    return result
        except (ValueError, TypeError):
            pass

    return [
        {
            "nama_item": jo.deskripsi_jasa,
            "spesifikasi": getattr(jo, "spesifikasi_produk", "") or "",
            "qty": int(jo.qty_order),
            "satuan": "pcs",
            "harga_satuan": float(jo.harga_satuan),
            "subtotal": float(jo.total_nilai_po),
            "re_schedule": "",
            "progress_persen": None,
            "keterangan": "",
        }
    ]


def get_po_supplier_items(po_sup: PurchaseOrderSupplier) -> list[dict]:
    """Kembalikan daftar item untuk sebuah PurchaseOrderSupplier (mendukung PO lama & PO multi-item)."""
    raw = getattr(po_sup, "items_json", "") or ""
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and len(parsed) > 0:
                return [
                    {
                        "nama_item": str(it.get("nama_item", "")),
                        "spesifikasi": str(it.get("spesifikasi", "")),
                        "qty": int(it.get("qty", 1)),
                        "satuan": str(it.get("satuan", "pcs") or "pcs"),
                        "harga_satuan": float(it.get("harga_satuan", 0.0)),
                        "subtotal": float(
                            it.get("subtotal", round(int(it.get("qty", 1)) * float(it.get("harga_satuan", 0.0)), 2))
                        ),
                    }
                    for it in parsed
                    if isinstance(it, dict)
                ]
        except (ValueError, TypeError):
            pass

    return [
        {
            "nama_item": po_sup.deskripsi_barang,
            "spesifikasi": getattr(po_sup, "spesifikasi_produk", "") or "",
            "qty": int(po_sup.qty),
            "satuan": po_sup.satuan or "pcs",
            "harga_satuan": float(po_sup.harga_satuan),
            "subtotal": round(int(po_sup.qty) * float(po_sup.harga_satuan), 2),
        }
    ]


# --- STAF 2 & STAF 1: JOB ORDER (PO MASUK), EDIT/HAPUS, PEMBAYARAN & SURAT JALAN ---
def hitung_status_bayar(total_nilai_po: float, dp_masuk: float) -> str:
    if total_nilai_po > 0 and dp_masuk >= total_nilai_po:
        return "Lunas"
    if dp_masuk > 0:
        return "DP Masuk"
    return "Belum DP"


def buat_job_order(user: dict, data: dict) -> tuple[Optional[JobOrder], str]:
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf 2 atau Owner yang dapat menginput PO Masuk (Data PO)."

    no_po = str(data.get("no_po", "")).strip()
    no_penawaran_asal = str(data.get("no_penawaran_asal", "")).strip()
    nama_klien = str(data.get("nama_klien", "")).strip()

    if not no_po or not nama_klien:
        return None, "Nomor PO dan Nama Klien wajib diisi."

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

    items, item_err = normalize_po_items(
        data.get("items"),
        fallback_name=str(data.get("deskripsi_jasa", "")),
        fallback_spec=str(data.get("spesifikasi_produk", "")),
        fallback_qty=data.get("qty_order"),
        fallback_satuan=str(data.get("satuan", "pcs")),
        fallback_harga=data.get("harga_satuan"),
    )
    if item_err or not items:
        return None, item_err or "Item produk/jasa wajib diisi."

    try:
        dp_masuk = float(data.get("dp_masuk", 0.0) or 0.0)
        estimasi_hpp = float(data.get("estimasi_hpp", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None, "DP Masuk dan Estimasi HPP harus berupa angka valid."

    if dp_masuk < 0 or estimasi_hpp < 0:
        return None, "DP Masuk dan Estimasi HPP tidak boleh negatif."

    summary = summarize_po_items(items)
    qty_order = summary["total_qty"]
    harga_satuan = summary["harga_satuan"]
    total_po = summary["subtotal"]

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
            deskripsi_jasa=summary["deskripsi"],
            spesifikasi_produk=summary["spesifikasi"],
            items_json=summary["items_json"],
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
            f"Input PO Masuk {jo.no_po} ({jo.nama_klien}) - {len(items)} item, Qty {jo.qty_order}, Total Rp {jo.total_nilai_po:,.0f}",
        )
        try:
            session.commit()
            session.refresh(jo)
            return jo, f"PO Masuk '{jo.no_po}' ({len(items)} item) tersimpan & otomatis masuk Schedule PPIC!"
        except IntegrityError:
            session.rollback()
            return None, f"Nomor PO '{no_po}' sudah terdaftar."


def edit_job_order(user: dict, po_id: int, data: dict) -> tuple[Optional[JobOrder], str]:
    """Edit PO Masuk (termasuk multi-item, spesifikasi produk, deadline, DP, dan gambar kerja)."""
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf 2 atau Owner yang dapat mengedit PO Masuk."

    no_po = str(data.get("no_po", "")).strip()
    no_penawaran_asal = str(data.get("no_penawaran_asal", "")).strip()
    nama_klien = str(data.get("nama_klien", "")).strip()
    if not no_po or not nama_klien:
        return None, "Nomor PO dan Nama Klien wajib diisi."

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

    items, item_err = normalize_po_items(
        data.get("items"),
        fallback_name=str(data.get("deskripsi_jasa", "")),
        fallback_spec=str(data.get("spesifikasi_produk", "")),
        fallback_qty=data.get("qty_order"),
        fallback_satuan=str(data.get("satuan", "pcs")),
        fallback_harga=data.get("harga_satuan"),
    )
    if item_err or not items:
        return None, item_err or "Item produk/jasa wajib diisi."

    try:
        dp_masuk = float(data.get("dp_masuk", 0.0) or 0.0)
        estimasi_hpp = float(data.get("estimasi_hpp", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None, "DP Masuk dan Estimasi HPP harus berupa angka valid."

    if dp_masuk < 0 or estimasi_hpp < 0:
        return None, "DP Masuk dan Estimasi HPP tidak boleh negatif."

    summary = summarize_po_items(items)
    new_qty_order = summary["total_qty"]
    new_total_po = summary["subtotal"]

    if dp_masuk > new_total_po:
        return None, f"DP / Pembayaran (Rp {dp_masuk:,.0f}) melebihi Total Nilai PO baru (Rp {new_total_po:,.0f})."

    with Session(models.engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo:
            return None, "Job Order tidak ditemukan."

        if no_po != jo.no_po:
            dup = session.exec(select(JobOrder).where(JobOrder.no_po == no_po)).first()
            if dup and dup.id != jo.id:
                return None, f"Nomor PO '{no_po}' sudah dipakai oleh PO lain."

        sudah_dikirim = max(0, int(jo.qty_order) - int(jo.open_qty))
        if new_qty_order < sudah_dikirim:
            return None, (
                f"Total Qty baru ({new_qty_order}) tidak boleh kurang dari Qty yang sudah dikirim ({sudah_dikirim})."
            )

        new_open_qty = new_qty_order - sudah_dikirim
        old_no_po = jo.no_po

        jo.no_po = no_po
        jo.no_penawaran_asal = no_penawaran_asal
        jo.deadline = deadline
        jo.nama_klien = nama_klien
        jo.deskripsi_jasa = summary["deskripsi"]
        jo.spesifikasi_produk = summary["spesifikasi"]
        jo.items_json = summary["items_json"]
        jo.qty_order = new_qty_order
        jo.open_qty = new_open_qty
        jo.harga_satuan = summary["harga_satuan"]
        jo.total_nilai_po = new_total_po
        jo.dp_masuk = round(dp_masuk, 2)
        jo.status_bayar = hitung_status_bayar(new_total_po, dp_masuk)
        jo.estimasi_hpp = round(estimasi_hpp, 2)
        if new_open_qty == 0 and sudah_dikirim > 0:
            jo.stage_ppic = "Selesai"
        elif new_open_qty > 0 and jo.stage_ppic == "Selesai":
            jo.stage_ppic = "Produksi"

        if "gambar_kerja" in data and data["gambar_kerja"] is not None:
            new_img = os.path.basename(str(data["gambar_kerja"]).strip())
            if new_img:
                jo.gambar_kerja = new_img

        catat_log(
            session,
            user,
            f"Edit PO Masuk {old_no_po} -> {jo.no_po} ({jo.nama_klien}), {len(items)} item, Qty {jo.qty_order}, Total Rp {jo.total_nilai_po:,.0f}",
        )
        try:
            session.commit()
            session.refresh(jo)
            return jo, f"PO Masuk '{jo.no_po}' berhasil diperbarui ({len(items)} item)."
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


# --- STAF 1: PO SUPPLIER & REKAP PIUTANG (SUPPLIER & CUSTOMER) ---
def hitung_po_supplier(qty: int, harga_satuan: float, ppn_persen: float = 0.0) -> dict:
    subtotal = round(qty * harga_satuan, 2)
    ppn = round(subtotal * (ppn_persen / 100.0), 2)
    total_nilai = round(subtotal + ppn, 2)
    return {"subtotal": subtotal, "ppn": ppn, "total_nilai": total_nilai}


def hitung_status_bayar_supplier(total_nilai: float, dibayar: float) -> str:
    if total_nilai > 0 and dibayar >= total_nilai:
        return "Lunas"
    if dibayar > 0:
        return "DP / Sebagian"
    return "Belum Bayar"


def buat_po_supplier(user: dict, data: dict) -> tuple[Optional[PurchaseOrderSupplier], str]:
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak: hanya Staf 1 atau Owner yang dapat membuat PO Supplier."

    no_po = str(data.get("no_po_supplier", "")).strip()
    nama_supplier = str(data.get("nama_supplier", "")).strip()
    if not no_po or not nama_supplier:
        return None, "No. PO Supplier dan Nama Supplier wajib diisi."

    jt_raw = data.get("jatuh_tempo")
    if isinstance(jt_raw, date):
        jatuh_tempo = jt_raw
    elif isinstance(jt_raw, str):
        try:
            jatuh_tempo = date.fromisoformat(jt_raw.strip())
        except ValueError:
            return None, "Format Jatuh Tempo harus YYYY-MM-DD."
    else:
        return None, "Jatuh Tempo wajib diisi dengan format YYYY-MM-DD."

    tgl_raw = data.get("tanggal_po", date.today())
    if isinstance(tgl_raw, date):
        tanggal_po = tgl_raw
    elif isinstance(tgl_raw, str):
        try:
            tanggal_po = date.fromisoformat(tgl_raw.strip())
        except ValueError:
            return None, "Format Tanggal PO harus YYYY-MM-DD."
    else:
        tanggal_po = date.today()

    items, item_err = normalize_po_items(
        data.get("items"),
        fallback_name=str(data.get("deskripsi_barang", "")),
        fallback_spec=str(data.get("spesifikasi_produk", "")),
        fallback_qty=data.get("qty"),
        fallback_satuan=str(data.get("satuan", "pcs")),
        fallback_harga=data.get("harga_satuan"),
    )
    if item_err or not items:
        return None, item_err or "Minimal satu item barang/jasa wajib diisi."

    try:
        ppn_persen = float(data.get("ppn_persen", 0.0) or 0.0)
        dibayar = float(data.get("dibayar", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None, "PPN dan Pembayaran Awal harus berupa angka valid."

    if dibayar < 0:
        return None, "Pembayaran Awal tidak boleh negatif."
    if not (0.0 <= ppn_persen <= 100.0):
        return None, "PPN harus berada antara 0% dan 100%."

    summary = summarize_po_items(items)
    subtotal = summary["subtotal"]
    ppn = round(subtotal * (ppn_persen / 100.0), 2)
    total_nilai = round(subtotal + ppn, 2)
    if dibayar > total_nilai:
        return None, f"Pembayaran awal (Rp {dibayar:,.0f}) melebihi Total Nilai PO Supplier (Rp {total_nilai:,.0f})."

    kontak = str(data.get("kontak_supplier", "")).strip()
    alamat_sup = str(data.get("alamat_supplier", "")).strip() or cari_alamat_supplier(nama_supplier)
    ref_po_cust = str(data.get("referensi_po_customer", "")).strip()
    no_om_asal = str(data.get("no_order_material_asal", "")).strip()
    status_bayar = hitung_status_bayar_supplier(total_nilai, dibayar)

    with Session(models.engine) as session:
        if session.exec(
            select(PurchaseOrderSupplier).where(PurchaseOrderSupplier.no_po_supplier == no_po)
        ).first():
            return None, f"Nomor PO Supplier '{no_po}' sudah terdaftar."

        linked_mo = None
        if no_om_asal:
            linked_mo = session.exec(
                select(MaterialOrder).where(MaterialOrder.no_order == no_om_asal)
            ).first()
            if linked_mo and not ref_po_cust and linked_mo.referensi_po_customer:
                ref_po_cust = linked_mo.referensi_po_customer

        po_sup = PurchaseOrderSupplier(
            no_po_supplier=no_po,
            tanggal_po=tanggal_po,
            jatuh_tempo=jatuh_tempo,
            nama_supplier=nama_supplier,
            kontak_supplier=kontak,
            alamat_supplier=alamat_sup,
            referensi_po_customer=ref_po_cust,
            no_order_material_asal=no_om_asal,
            deskripsi_barang=summary["deskripsi"],
            spesifikasi_produk=summary["spesifikasi"],
            items_json=summary["items_json"],
            qty=summary["total_qty"],
            satuan=summary["satuan"],
            harga_satuan=summary["harga_satuan"],
            ppn_persen=ppn_persen,
            total_nilai=total_nilai,
            dibayar=round(dibayar, 2),
            status_bayar=status_bayar,
            dicatat_oleh=user.get("username", ""),
        )
        session.add(po_sup)
        if linked_mo:
            linked_mo.status = "Diproses PO"
            linked_mo.no_po_supplier_terkait = po_sup.no_po_supplier
            linked_mo.diubah_oleh = user.get("username", "")
        om_note = f" [dari Order Material {no_om_asal}]" if no_om_asal else ""
        catat_log(
            session,
            user,
            f"Membuat PO Supplier {po_sup.no_po_supplier} ke {po_sup.nama_supplier} ({len(items)} item, Total Rp {po_sup.total_nilai:,.0f}){om_note}",
        )
        try:
            session.commit()
            session.refresh(po_sup)
            return po_sup, f"PO Supplier '{po_sup.no_po_supplier}' ({len(items)} item) berhasil dibuat!"
        except IntegrityError:
            session.rollback()
            return None, f"Nomor PO Supplier '{no_po}' sudah terdaftar."


def edit_po_supplier(user: dict, sup_po_id: int, data: dict) -> tuple[Optional[PurchaseOrderSupplier], str]:
    """Edit PO Supplier (termasuk multi-item, spesifikasi produk, PPN, pembayaran, dan status barang)."""
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak: hanya Staf 1 atau Owner yang dapat mengedit PO Supplier."

    no_po = str(data.get("no_po_supplier", "")).strip()
    nama_supplier = str(data.get("nama_supplier", "")).strip()
    if not no_po or not nama_supplier:
        return None, "No. PO Supplier dan Nama Supplier wajib diisi."

    jt_raw = data.get("jatuh_tempo")
    if isinstance(jt_raw, date):
        jatuh_tempo = jt_raw
    elif isinstance(jt_raw, str):
        try:
            jatuh_tempo = date.fromisoformat(jt_raw.strip())
        except ValueError:
            return None, "Format Jatuh Tempo harus YYYY-MM-DD."
    else:
        return None, "Jatuh Tempo wajib diisi dengan format YYYY-MM-DD."

    items, item_err = normalize_po_items(
        data.get("items"),
        fallback_name=str(data.get("deskripsi_barang", "")),
        fallback_spec=str(data.get("spesifikasi_produk", "")),
        fallback_qty=data.get("qty"),
        fallback_satuan=str(data.get("satuan", "pcs")),
        fallback_harga=data.get("harga_satuan"),
    )
    if item_err or not items:
        return None, item_err or "Minimal satu item barang/jasa wajib diisi."

    try:
        ppn_persen = float(data.get("ppn_persen", 0.0) or 0.0)
        dibayar = float(data.get("dibayar", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None, "PPN dan Nominal Dibayar harus berupa angka valid."

    if dibayar < 0:
        return None, "Nominal Dibayar tidak boleh negatif."
    if not (0.0 <= ppn_persen <= 100.0):
        return None, "PPN harus berada antara 0% dan 100%."

    status_barang = str(data.get("status_barang", "")).strip()
    if status_barang and status_barang not in VALID_SUPPLIER_DELIVERY_STATUS:
        return None, f"Status barang tidak valid. Pilih: {', '.join(VALID_SUPPLIER_DELIVERY_STATUS)}."

    summary = summarize_po_items(items)
    subtotal = summary["subtotal"]
    ppn = round(subtotal * (ppn_persen / 100.0), 2)
    total_nilai = round(subtotal + ppn, 2)
    if dibayar > total_nilai:
        return None, f"Nominal dibayar (Rp {dibayar:,.0f}) melebihi Total Nilai PO baru (Rp {total_nilai:,.0f})."

    with Session(models.engine) as session:
        po_sup = session.get(PurchaseOrderSupplier, sup_po_id)
        if not po_sup:
            return None, "PO Supplier tidak ditemukan."

        if no_po != po_sup.no_po_supplier:
            dup = session.exec(
                select(PurchaseOrderSupplier).where(PurchaseOrderSupplier.no_po_supplier == no_po)
            ).first()
            if dup and dup.id != po_sup.id:
                return None, f"Nomor PO Supplier '{no_po}' sudah dipakai oleh PO lain."

        old_no = po_sup.no_po_supplier
        po_sup.no_po_supplier = no_po
        po_sup.jatuh_tempo = jatuh_tempo
        po_sup.nama_supplier = nama_supplier
        po_sup.kontak_supplier = str(data.get("kontak_supplier", "")).strip()
        if "alamat_supplier" in data:
            po_sup.alamat_supplier = str(data.get("alamat_supplier", "")).strip() or cari_alamat_supplier(nama_supplier)
        elif not po_sup.alamat_supplier:
            po_sup.alamat_supplier = cari_alamat_supplier(nama_supplier)
        po_sup.referensi_po_customer = str(data.get("referensi_po_customer", "")).strip()
        po_sup.deskripsi_barang = summary["deskripsi"]
        po_sup.spesifikasi_produk = summary["spesifikasi"]
        po_sup.items_json = summary["items_json"]
        po_sup.qty = summary["total_qty"]
        po_sup.satuan = summary["satuan"]
        po_sup.harga_satuan = summary["harga_satuan"]
        po_sup.ppn_persen = ppn_persen
        po_sup.total_nilai = total_nilai
        po_sup.dibayar = round(dibayar, 2)
        po_sup.status_bayar = hitung_status_bayar_supplier(total_nilai, dibayar)
        if status_barang:
            po_sup.status_barang = status_barang

        catat_log(
            session,
            user,
            f"Edit PO Supplier {old_no} -> {po_sup.no_po_supplier} ({po_sup.nama_supplier}), {len(items)} item, Total Rp {po_sup.total_nilai:,.0f}",
        )
        try:
            session.commit()
            session.refresh(po_sup)
            return po_sup, f"PO Supplier '{po_sup.no_po_supplier}' berhasil diperbarui ({len(items)} item)."
        except IntegrityError:
            session.rollback()
            return None, f"Nomor PO Supplier '{no_po}' sudah terdaftar."


def catat_pembayaran_supplier(user: dict, sup_po_id: int, nominal: float) -> tuple[Optional[PurchaseOrderSupplier], str]:
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak: hanya Staf 1 atau Owner yang dapat mencatat pembayaran PO Supplier."

    try:
        bayar = round(float(nominal), 2)
    except (TypeError, ValueError):
        return None, "Nominal pembayaran harus berupa angka."

    if bayar <= 0:
        return None, "Nominal pembayaran harus lebih besar dari 0."

    with Session(models.engine) as session:
        po_sup = session.get(PurchaseOrderSupplier, sup_po_id)
        if not po_sup:
            return None, "PO Supplier tidak ditemukan."

        sisa = round(po_sup.total_nilai - po_sup.dibayar, 2)
        if sisa <= 0:
            return None, f"PO Supplier {po_sup.no_po_supplier} sudah Lunas."
        if bayar > sisa:
            return None, f"Nominal (Rp {bayar:,.0f}) melebihi sisa tagihan supplier (Rp {sisa:,.0f})."

        po_sup.dibayar = round(po_sup.dibayar + bayar, 2)
        po_sup.status_bayar = hitung_status_bayar_supplier(po_sup.total_nilai, po_sup.dibayar)
        catat_log(
            session,
            user,
            f"Bayar PO Supplier {po_sup.no_po_supplier} ({po_sup.nama_supplier}) Rp {bayar:,.0f} -> {po_sup.status_bayar}",
        )
        session.commit()
        session.refresh(po_sup)
        return po_sup, f"Pembayaran Rp {bayar:,.0f} ke {po_sup.nama_supplier} tercatat ({po_sup.status_bayar})."


def update_status_barang_supplier(user: dict, sup_po_id: int, status_barang: str) -> tuple[Optional[PurchaseOrderSupplier], str]:
    if not _has_role(user, ("owner", "sales")):
        return None, "Akses ditolak."
    if status_barang not in VALID_SUPPLIER_DELIVERY_STATUS:
        return None, f"Status barang tidak valid. Pilih: {', '.join(VALID_SUPPLIER_DELIVERY_STATUS)}."

    with Session(models.engine) as session:
        po_sup = session.get(PurchaseOrderSupplier, sup_po_id)
        if not po_sup:
            return None, "PO Supplier tidak ditemukan."
        po_sup.status_barang = status_barang
        catat_log(session, user, f"Update status barang PO Supplier {po_sup.no_po_supplier} -> {status_barang}")
        session.commit()
        session.refresh(po_sup)
        return po_sup, f"Status penerimaan PO {po_sup.no_po_supplier} diperbarui ke '{status_barang}'."


def hapus_po_supplier(user: dict, sup_po_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "sales")):
        return False, "Akses ditolak: hanya Staf 1 atau Owner yang dapat menghapus PO Supplier."
    with Session(models.engine) as session:
        po_sup = session.get(PurchaseOrderSupplier, sup_po_id)
        if not po_sup:
            return False, "PO Supplier tidak ditemukan."
        no_po = po_sup.no_po_supplier
        catat_log(session, user, f"Menghapus PO Supplier {no_po} ({po_sup.nama_supplier})")
        session.delete(po_sup)
        session.commit()
        return True, f"PO Supplier '{no_po}' berhasil dihapus."


def rekap_piutang_supplier() -> dict:
    """Rekap hutang/piutang supplier berdasarkan seluruh PO Supplier (agregasi per supplier & detail)."""
    today = date.today()
    with Session(models.engine) as session:
        items = list(session.exec(select(PurchaseOrderSupplier).order_by(PurchaseOrderSupplier.jatuh_tempo.asc())).all())

    per_supplier: dict[str, dict] = {}
    details: list[dict] = []
    total_nilai = 0.0
    total_dibayar = 0.0
    total_sisa = 0.0
    overdue_count = 0

    for item in items:
        sisa = max(0.0, round(item.total_nilai - item.dibayar, 2))
        is_overdue = sisa > 0 and item.jatuh_tempo < today
        if is_overdue:
            overdue_count += 1
        total_nilai = round(total_nilai + item.total_nilai, 2)
        total_dibayar = round(total_dibayar + item.dibayar, 2)
        total_sisa = round(total_sisa + sisa, 2)

        bucket = per_supplier.setdefault(
            item.nama_supplier,
            {"nama_supplier": item.nama_supplier, "jumlah_po": 0, "total_nilai": 0.0, "dibayar": 0.0, "sisa": 0.0},
        )
        bucket["jumlah_po"] += 1
        bucket["total_nilai"] = round(bucket["total_nilai"] + item.total_nilai, 2)
        bucket["dibayar"] = round(bucket["dibayar"] + item.dibayar, 2)
        bucket["sisa"] = round(bucket["sisa"] + sisa, 2)

        details.append({
            "id": item.id,
            "no_po_supplier": item.no_po_supplier,
            "no_order_material_asal": getattr(item, "no_order_material_asal", "") or "",
            "nama_supplier": item.nama_supplier,
            "deskripsi_barang": item.deskripsi_barang,
            "tanggal_po": item.tanggal_po.strftime("%d-%m-%Y"),
            "jatuh_tempo": item.jatuh_tempo.strftime("%d-%m-%Y"),
            "total_nilai": item.total_nilai,
            "dibayar": item.dibayar,
            "sisa": sisa,
            "status_bayar": item.status_bayar,
            "status_barang": item.status_barang,
            "overdue": is_overdue,
            "obj": item,
        })

    ringkasan_per_supplier = sorted(per_supplier.values(), key=lambda x: x["sisa"], reverse=True)
    return {
        "total_po": len(items),
        "total_nilai": total_nilai,
        "total_dibayar": total_dibayar,
        "total_sisa": total_sisa,
        "overdue_count": overdue_count,
        "belum_lunas_count": sum(1 for d in details if d["sisa"] > 0),
        "per_supplier": ringkasan_per_supplier,
        "details": details,
    }


# --- MODUL FORM ORDER MATERIAL (PPIC BUAT PERMINTAAN, STAF 1 & OWNER EDIT & INTEGRASI PO SUPPLIER) ---
def normalize_material_order_items(raw_items: Optional[list[dict]]) -> tuple[list[dict], str]:
    """Validasi & normalisasi daftar baris Form Order Material: (DIMENSI, SPEK MAT., QTY, SATUAN)."""
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        return [], "Minimal harus ada 1 baris material pada Form Order Material."

    cleaned: list[dict] = []
    for idx, it in enumerate(raw_items, start=1):
        dimensi = str(it.get("dimensi", "") or "").strip()
        spek = str(it.get("spek_material", it.get("spek", "")) or "").strip()
        satuan = str(it.get("satuan", "pcs") or "pcs").strip() or "pcs"
        if not dimensi and not spek:
            return [], f"Baris ke-{idx}: minimal Dimensi atau Spek Material wajib diisi."
        try:
            qty = int(it.get("qty", 0))
        except (TypeError, ValueError):
            return [], f"Baris ke-{idx}: QTY harus berupa angka bulat valid."
        if qty <= 0:
            return [], f"Baris ke-{idx}: QTY harus lebih besar dari 0."
        cleaned.append(
            {
                "dimensi": dimensi,
                "spek_material": spek,
                "qty": qty,
                "satuan": satuan,
            }
        )
    return cleaned, ""


def get_material_order_items(mo) -> list[dict]:
    """Ambil daftar item dari MaterialOrder (atau dict draft)."""
    if isinstance(mo, dict):
        raw = mo.get("items")
        if isinstance(raw, list):
            return [
                {
                    "dimensi": str(it.get("dimensi", "") or "").strip(),
                    "spek_material": str(it.get("spek_material", it.get("spek", "")) or "").strip(),
                    "qty": max(1, int(it.get("qty", 1) or 1)),
                    "satuan": str(it.get("satuan", "pcs") or "pcs").strip() or "pcs",
                }
                for it in raw
            ]
        return []
    raw_json = getattr(mo, "items_json", "") or ""
    if raw_json and raw_json != "[]":
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                return [
                    {
                        "dimensi": str(it.get("dimensi", "") or "").strip(),
                        "spek_material": str(it.get("spek_material", it.get("spek", "")) or "").strip(),
                        "qty": max(1, int(it.get("qty", 1) or 1)),
                        "satuan": str(it.get("satuan", "pcs") or "pcs").strip() or "pcs",
                    }
                    for it in parsed
                ]
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    return []


def order_material_ke_po_items(mo) -> list[dict]:
    """Konversi item Form Order Material ke format item PO Supplier (siap diisi harga oleh Staf 1)."""
    out: list[dict] = []
    for it in get_material_order_items(mo):
        nama_item = it["spek_material"] or it["dimensi"] or "Material"
        spesifikasi = it["dimensi"] if it["spek_material"] else ""
        out.append(
            {
                "nama_item": nama_item,
                "spesifikasi": spesifikasi,
                "qty": it["qty"],
                "satuan": it["satuan"] or "pcs",
                "harga_satuan": 0.0,
            }
        )
    return out


def sarankan_no_order_material() -> str:
    """Hasilkan saran nomor otomatis Form Order Material, mis. OM-MANNA/001/12/2026."""
    today = date.today()
    with Session(models.engine) as session:
        count = len(session.exec(select(MaterialOrder)).all())
    return f"OM-MANNA/{count + 1:03d}/{today.month:02d}/{today.year}"


def daftar_order_material(status: Optional[str] = None) -> list[MaterialOrder]:
    with Session(models.engine) as session:
        stmt = select(MaterialOrder).order_by(MaterialOrder.id.desc())
        if status:
            stmt = stmt.where(MaterialOrder.status == status)
        return list(session.exec(stmt).all())


def _parse_material_order_payload(user: dict, data: dict) -> tuple[Optional[dict], str]:
    no_order = str(data.get("no_order", "")).strip()
    if not no_order:
        return None, "Nomor Form Order Material wajib diisi."

    items, err = normalize_material_order_items(data.get("items"))
    if err or not items:
        return None, err

    raw_tgl = data.get("tanggal")
    if isinstance(raw_tgl, date):
        tanggal = raw_tgl
    elif raw_tgl:
        try:
            tanggal = date.fromisoformat(str(raw_tgl).strip())
        except ValueError:
            return None, "Format tanggal Order Material tidak valid (gunakan YYYY-MM-DD)."
    else:
        tanggal = date.today()

    total_qty = sum(it["qty"] for it in items)
    first_label = " / ".join(p for p in (items[0]["spek_material"], items[0]["dimensi"]) if p) or "Material"
    ringkasan = first_label if len(items) == 1 else f"{first_label} (+{len(items) - 1} material lainnya)"

    nama_pemohon = str(data.get("nama_pemohon", "") or "").strip() or str(user.get("nama", "") or "").strip() or "Engineering & PPIC"
    jabatan_pemohon = str(data.get("jabatan_pemohon", "") or "").strip() or "Engineering & PPIC"

    return {
        "no_order": no_order,
        "tanggal": tanggal,
        "kota": str(data.get("kota", "Bekasi") or "Bekasi").strip() or "Bekasi",
        "referensi_po_customer": str(data.get("referensi_po_customer", "") or "").strip(),
        "keterangan": str(data.get("keterangan", "") or "").strip(),
        "items_json": json.dumps(items, ensure_ascii=False),
        "ringkasan_material": ringkasan,
        "total_qty": total_qty,
        "show_urgent": bool(data.get("show_urgent", False)),
        "nama_pemohon": nama_pemohon,
        "jabatan_pemohon": jabatan_pemohon,
        "items": items,
    }, ""


def buat_order_material(user: dict, data: dict) -> tuple[Optional[MaterialOrder], str]:
    if not _has_role(user, ("owner", "ppic", "sales")):
        return None, "Akses ditolak: hanya Engineering & PPIC, Staf 1, atau Owner yang dapat membuat Form Order Material."

    parsed, err = _parse_material_order_payload(user, data)
    if err or not parsed:
        return None, err

    with Session(models.engine) as session:
        if session.exec(select(MaterialOrder).where(MaterialOrder.no_order == parsed["no_order"])).first():
            return None, f"Nomor Order Material '{parsed['no_order']}' sudah digunakan."

        mo = MaterialOrder(
            no_order=parsed["no_order"],
            tanggal=parsed["tanggal"],
            kota=parsed["kota"],
            referensi_po_customer=parsed["referensi_po_customer"],
            keterangan=parsed["keterangan"],
            items_json=parsed["items_json"],
            ringkasan_material=parsed["ringkasan_material"],
            total_qty=parsed["total_qty"],
            show_urgent=parsed["show_urgent"],
            nama_pemohon=parsed["nama_pemohon"],
            jabatan_pemohon=parsed["jabatan_pemohon"],
            status="Diminta",
            dibuat_oleh=user.get("username", ""),
            diubah_oleh=user.get("username", ""),
        )
        session.add(mo)
        urg = " [URGENT]" if mo.show_urgent else ""
        catat_log(
            session,
            user,
            f"Membuat Form Order Material {mo.no_order}{urg} ({len(parsed['items'])} item, Total Qty {mo.total_qty})",
        )
        try:
            session.commit()
            session.refresh(mo)
            return mo, f"Form Order Material '{mo.no_order}' berhasil disimpan!"
        except IntegrityError:
            session.rollback()
            return None, f"Nomor Order Material '{parsed['no_order']}' sudah digunakan."


def edit_order_material(user: dict, mo_id: int, data: dict) -> tuple[Optional[MaterialOrder], str]:
    if not _has_role(user, ("owner", "ppic", "sales")):
        return None, "Akses ditolak: hanya Staf 1, Engineering & PPIC, atau Owner yang dapat mengedit Form Order Material."

    parsed, err = _parse_material_order_payload(user, data)
    if err or not parsed:
        return None, err

    with Session(models.engine) as session:
        mo = session.get(MaterialOrder, mo_id)
        if not mo:
            return None, "Data Form Order Material tidak ditemukan."

        no_baru = parsed["no_order"]
        if no_baru != mo.no_order:
            if session.exec(select(MaterialOrder).where(MaterialOrder.no_order == no_baru)).first():
                return None, f"Nomor Order Material '{no_baru}' sudah digunakan."

        old_no = mo.no_order
        mo.no_order = no_baru
        mo.tanggal = parsed["tanggal"]
        mo.kota = parsed["kota"]
        mo.referensi_po_customer = parsed["referensi_po_customer"]
        mo.keterangan = parsed["keterangan"]
        mo.items_json = parsed["items_json"]
        mo.ringkasan_material = parsed["ringkasan_material"]
        mo.total_qty = parsed["total_qty"]
        mo.show_urgent = parsed["show_urgent"]
        mo.nama_pemohon = parsed["nama_pemohon"]
        mo.jabatan_pemohon = parsed["jabatan_pemohon"]
        mo.diubah_oleh = user.get("username", "")

        new_status = str(data.get("status", "") or "").strip()
        if new_status in VALID_MATERIAL_ORDER_STATUS:
            mo.status = new_status

        # Jika nomor order diubah dan sudah tertaut ke PO Supplier, sinkronkan referensinya
        if old_no != no_baru:
            linked_pos = session.exec(
                select(PurchaseOrderSupplier).where(PurchaseOrderSupplier.no_order_material_asal == old_no)
            ).all()
            for po in linked_pos:
                po.no_order_material_asal = no_baru

        catat_log(
            session,
            user,
            f"Mengedit Form Order Material {mo.no_order} ({len(parsed['items'])} item, Urgent={mo.show_urgent})",
        )
        session.commit()
        session.refresh(mo)
        return mo, f"Form Order Material '{mo.no_order}' berhasil diperbarui!"


def batalkan_order_material(user: dict, mo_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "ppic", "sales")):
        return False, "Akses ditolak."
    with Session(models.engine) as session:
        mo = session.get(MaterialOrder, mo_id)
        if not mo:
            return False, "Data Form Order Material tidak ditemukan."
        if mo.status == "Diproses PO":
            return False, "Order Material sudah diproses menjadi PO Supplier."
        mo.status = "Dibatalkan"
        mo.diubah_oleh = user.get("username", "")
        catat_log(session, user, f"Membatalkan Form Order Material {mo.no_order}")
        session.commit()
        return True, f"Form Order Material '{mo.no_order}' dibatalkan."


def hapus_order_material(user: dict, mo_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "ppic", "sales")):
        return False, "Akses ditolak."
    with Session(models.engine) as session:
        mo = session.get(MaterialOrder, mo_id)
        if not mo:
            return False, "Data Form Order Material tidak ditemukan."
        if mo.status == "Diproses PO" and not _has_role(user, ("owner", "sales")):
            return False, "Order Material yang sudah diproses menjadi PO hanya dapat dihapus oleh Staf 1 atau Owner."
        no_ord = mo.no_order
        catat_log(session, user, f"Menghapus Form Order Material {no_ord}")
        session.delete(mo)
        session.commit()
        return True, f"Form Order Material '{no_ord}' berhasil dihapus."


def rekap_piutang_customer() -> dict:
    """Rekap piutang customer berdasarkan PO Masuk & Invoice (agregasi per customer & detail)."""
    today = date.today()
    with Session(models.engine) as session:
        orders = list(session.exec(select(JobOrder).order_by(JobOrder.deadline.asc())).all())

    per_customer: dict[str, dict] = {}
    details: list[dict] = []
    total_nilai = 0.0
    total_terbayar = 0.0
    total_piutang = 0.0
    overdue_count = 0

    for o in orders:
        sisa = max(0.0, round(o.total_nilai_po - o.dp_masuk, 2))
        is_overdue = sisa > 0 and o.deadline < today
        if is_overdue:
            overdue_count += 1
        total_nilai = round(total_nilai + o.total_nilai_po, 2)
        total_terbayar = round(total_terbayar + o.dp_masuk, 2)
        total_piutang = round(total_piutang + sisa, 2)

        bucket = per_customer.setdefault(
            o.nama_klien,
            {"nama_klien": o.nama_klien, "jumlah_po": 0, "total_nilai": 0.0, "terbayar": 0.0, "sisa_piutang": 0.0},
        )
        bucket["jumlah_po"] += 1
        bucket["total_nilai"] = round(bucket["total_nilai"] + o.total_nilai_po, 2)
        bucket["terbayar"] = round(bucket["terbayar"] + o.dp_masuk, 2)
        bucket["sisa_piutang"] = round(bucket["sisa_piutang"] + sisa, 2)

        details.append({
            "id": o.id,
            "no_po": o.no_po,
            "nama_klien": o.nama_klien,
            "deskripsi_jasa": o.deskripsi_jasa,
            "tanggal_po": o.tanggal_po.strftime("%d-%m-%Y"),
            "deadline": o.deadline.strftime("%d-%m-%Y"),
            "total_nilai": o.total_nilai_po,
            "terbayar": o.dp_masuk,
            "sisa_piutang": sisa,
            "status_bayar": o.status_bayar,
            "stage_ppic": o.stage_ppic,
            "overdue": is_overdue,
            "obj": o,
        })

    ringkasan_per_customer = sorted(per_customer.values(), key=lambda x: x["sisa_piutang"], reverse=True)
    return {
        "total_po": len(orders),
        "total_nilai": total_nilai,
        "total_terbayar": total_terbayar,
        "total_piutang": total_piutang,
        "overdue_count": overdue_count,
        "belum_lunas_count": sum(1 for d in details if d["sisa_piutang"] > 0),
        "per_customer": ringkasan_per_customer,
        "details": details,
    }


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


def update_ppic_item_progress(
    user: dict,
    po_id: int,
    item_updates: list[dict],
) -> tuple[Optional[JobOrder], str]:
    """Simpan Re Schedule, Persentase Progres (0-100%), dan Keterangan manual per item oleh PPIC/Owner."""
    if not _has_role(user, ("owner", "ppic")):
        return None, "Akses ditolak: hanya Staf PPIC/Engineering atau Owner yang dapat memperbarui schedule item."

    with Session(models.engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo:
            return None, "Job Order tidak ditemukan."

        items = get_job_order_items(jo)
        if not isinstance(item_updates, list):
            return None, "Format data progres item tidak valid."

        for idx, upd in enumerate(item_updates):
            if idx >= len(items) or not isinstance(upd, dict):
                continue
            re_sch = str(upd.get("re_schedule", "") or "").strip()
            ket = str(upd.get("keterangan", "") or "").strip()
            pct_raw = upd.get("progress_persen", None)
            pct_val = None
            if pct_raw not in (None, "", "-"):
                try:
                    pct_clean = str(pct_raw).replace("%", "").strip()
                    pct_num = int(round(float(pct_clean)))
                except (TypeError, ValueError):
                    return None, f"Item ke-{idx + 1}: Persentase progres harus berupa angka 0-100."
                if not (0 <= pct_num <= 100):
                    return None, f"Item ke-{idx + 1}: Persentase progres harus berada antara 0% dan 100%."
                pct_val = pct_num

            items[idx]["re_schedule"] = re_sch
            items[idx]["progress_persen"] = pct_val
            items[idx]["keterangan"] = ket

        jo.items_json = json.dumps(items, ensure_ascii=False)
        catat_log(session, user, f"PPIC update Re Schedule/Progres%/Keterangan PO {jo.no_po} ({jo.nama_klien})")
        session.commit()
        session.refresh(jo)
        return jo, f"Schedule & progres PO '{jo.no_po}' berhasil disimpan."


def daftar_schedule_per_customer(include_selesai: bool = False) -> dict[str, list[JobOrder]]:
    """Kelompokkan data PO Masuk (dari Staf 2) berdasarkan nama customer/perusahaan untuk Progress Schedule PPIC."""
    with Session(models.engine) as session:
        stmt = select(JobOrder)
        if not include_selesai:
            stmt = stmt.where(JobOrder.open_qty > 0)
        orders = list(session.exec(stmt.order_by(JobOrder.tanggal_po.desc(), JobOrder.id.desc())).all())

    grouped: dict[str, list[JobOrder]] = {}
    for jo in orders:
        key = (jo.nama_klien or "Tanpa Nama Customer").strip() or "Tanpa Nama Customer"
        grouped.setdefault(key, []).append(jo)

    return dict(sorted(grouped.items(), key=lambda kv: kv[0].lower()))


# --- AKUNTANSI: KAS HARIAN (STAF 1) & AKUNTANSI GLOBAL (STAF 2 / OWNER) ---
def _parse_periode(periode: Optional[str]) -> Optional[str]:
    clean = (periode or "").strip()
    if not clean or clean.lower() == "semua":
        return None
    if not _PERIODE_RE.match(clean):
        raise ValueError("Format periode harus YYYY-MM (contoh: 2026-12).")
    return clean


def buat_transaksi_kas(user: dict, data: dict) -> tuple[Optional[TransaksiKas], str]:
    """Catat pemasukan atau pengeluaran uang kas harian (Staf 1) maupun jurnal global (Staf 2 / Owner)."""
    if not _has_role(user, ("owner", "sales", "pajak")):
        return None, "Akses ditolak: Anda tidak memiliki hak mencatat transaksi kas/akuntansi."

    tanggal_raw = data.get("tanggal", date.today())
    if isinstance(tanggal_raw, date):
        tanggal = tanggal_raw
    elif isinstance(tanggal_raw, str):
        try:
            tanggal = date.fromisoformat(tanggal_raw.strip())
        except ValueError:
            return None, "Format tanggal harus YYYY-MM-DD."
    else:
        return None, "Tanggal transaksi tidak valid."

    jenis = str(data.get("jenis", "")).strip()
    if jenis not in VALID_KAS_JENIS:
        return None, f"Jenis transaksi harus salah satu dari: {', '.join(VALID_KAS_JENIS)}."

    kategori = str(data.get("kategori", "")).strip() or "Lain-lain"
    if kategori not in VALID_KAS_KATEGORI:
        return None, f"Kategori tidak valid. Pilih salah satu: {', '.join(VALID_KAS_KATEGORI)}."

    metode = str(data.get("metode_bayar", "Tunai / Kas")).strip()
    if metode not in VALID_KAS_METODE:
        return None, f"Metode bayar harus salah satu dari: {', '.join(VALID_KAS_METODE)}."

    keterangan = str(data.get("keterangan", "")).strip()
    if not keterangan:
        return None, "Keterangan transaksi wajib diisi."

    try:
        nominal = round(float(data["nominal"]), 2)
    except (KeyError, TypeError, ValueError):
        return None, "Nominal harus berupa angka valid."

    if nominal <= 0:
        return None, "Nominal transaksi harus lebih besar dari 0."

    referensi_po = str(data.get("referensi_po", "")).strip()
    role = user.get("role", "")
    sumber = str(data.get("sumber", "")).strip()
    if not sumber:
        sumber = "Kas Harian" if role == "sales" else "Akuntansi Global"

    # Transaksi yang dicatat langsung oleh Staf 2 / Owner di Akuntansi Global otomatis terverifikasi
    auto_verify = role in ("owner", "pajak") and sumber == "Akuntansi Global"
    status_verif = "Terverifikasi" if auto_verify else "Pending"
    verif_by = user.get("username", "") if auto_verify else ""

    with Session(models.engine) as session:
        tx = TransaksiKas(
            tanggal=tanggal,
            jenis=jenis,
            kategori=kategori,
            keterangan=keterangan,
            nominal=nominal,
            metode_bayar=metode,
            referensi_po=referensi_po,
            sumber=sumber,
            dicatat_oleh=user.get("username", ""),
            status_verifikasi=status_verif,
            diverifikasi_oleh=verif_by,
        )
        session.add(tx)
        catat_log(
            session,
            user,
            f"[{sumber}] {jenis} Rp {nominal:,.0f} ({kategori} - {metode}): {keterangan}",
        )
        session.commit()
        session.refresh(tx)
        return tx, f"{jenis} sebesar Rp {nominal:,.0f} berhasil dicatat."


def verifikasi_transaksi_kas(user: dict, tx_id: int) -> tuple[Optional[TransaksiKas], str]:
    """Verifikasi / rekonsiliasi catatan kas harian oleh Staf 2 (Akuntansi Global) atau Owner."""
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf 2 (Akuntansi Global) atau Owner yang dapat memverifikasi transaksi."

    with Session(models.engine) as session:
        tx = session.get(TransaksiKas, tx_id)
        if not tx:
            return None, "Transaksi kas tidak ditemukan."
        if tx.status_verifikasi == "Terverifikasi":
            return tx, "Transaksi ini sudah terverifikasi sebelumnya."

        tx.status_verifikasi = "Terverifikasi"
        tx.diverifikasi_oleh = user.get("username", "")
        catat_log(
            session,
            user,
            f"Verifikasi kas #{tx.id} ({tx.jenis} Rp {tx.nominal:,.0f} - {tx.keterangan})",
        )
        session.commit()
        session.refresh(tx)
        return tx, f"Transaksi #{tx.id} berhasil diverifikasi."


def hapus_transaksi_kas(user: dict, tx_id: int) -> tuple[bool, str]:
    """Hapus transaksi kas: Owner bisa hapus semua; Staf 1 hanya transaksi Pending miliknya; Staf 2 hanya Pending."""
    if not _has_role(user, ("owner", "sales", "pajak")):
        return False, "Akses ditolak."

    with Session(models.engine) as session:
        tx = session.get(TransaksiKas, tx_id)
        if not tx:
            return False, "Transaksi kas tidak ditemukan."

        role = user.get("role", "")
        if role != "owner":
            if tx.status_verifikasi == "Terverifikasi":
                return False, "Transaksi yang sudah terverifikasi hanya dapat dihapus oleh Owner."
            if role == "sales" and tx.dicatat_oleh != user.get("username"):
                return False, "Staf 1 hanya dapat menghapus catatan kas miliknya sendiri yang masih Pending."

        catat_log(
            session,
            user,
            f"Menghapus transaksi kas #{tx.id} ({tx.jenis} Rp {tx.nominal:,.0f} - {tx.keterangan})",
        )
        session.delete(tx)
        session.commit()
        return True, "Transaksi kas berhasil dihapus."


def daftar_transaksi_kas(
    periode: Optional[str] = None,
    sumber: Optional[str] = None,
) -> list[dict]:
    """Ambil daftar transaksi kas beserta saldo berjalan (kronologis) lalu tampilkan terbaru di atas."""
    clean_periode = _parse_periode(periode)
    with Session(models.engine) as session:
        stmt = select(TransaksiKas).order_by(TransaksiKas.tanggal.asc(), TransaksiKas.id.asc())
        all_tx = list(session.exec(stmt).all())

    if sumber:
        all_tx = [t for t in all_tx if t.sumber == sumber]

    running_balance = 0.0
    enriched: list[dict] = []
    for t in all_tx:
        delta = t.nominal if t.jenis == "Pemasukan" else -t.nominal
        running_balance = round(running_balance + delta, 2)
        if clean_periode and t.tanggal.strftime("%Y-%m") != clean_periode:
            continue
        enriched.append({
            "id": t.id,
            "tanggal": t.tanggal,
            "tanggal_str": t.tanggal.strftime("%d-%m-%Y"),
            "periode": t.tanggal.strftime("%Y-%m"),
            "jenis": t.jenis,
            "kategori": t.kategori,
            "keterangan": t.keterangan,
            "nominal": t.nominal,
            "pemasukan": t.nominal if t.jenis == "Pemasukan" else 0.0,
            "pengeluaran": t.nominal if t.jenis == "Pengeluaran" else 0.0,
            "saldo_berjalan": running_balance,
            "metode_bayar": t.metode_bayar,
            "referensi_po": t.referensi_po or "-",
            "sumber": t.sumber,
            "dicatat_oleh": t.dicatat_oleh,
            "status_verifikasi": t.status_verifikasi,
            "diverifikasi_oleh": t.diverifikasi_oleh or "-",
        })

    # Urutkan terbaru di atas untuk tampilan tabel
    enriched.reverse()
    return enriched


def ringkasan_akuntansi_global(periode: Optional[str] = None) -> dict:
    """Hitung ringkasan akuntansi global: Arus Kas Tunai/Bank, Kategori, Omzet/Piutang PO, HPP & PPh 21."""
    clean_periode = _parse_periode(periode)
    today = date.today()

    with Session(models.engine) as session:
        all_tx = list(session.exec(select(TransaksiKas)).all())
        all_po = list(session.exec(select(JobOrder)).all())
        all_sup_po = list(session.exec(select(PurchaseOrderSupplier)).all())
        all_pph21 = list(session.exec(select(PajakPPh21)).all())

    if clean_periode:
        tx_list = [t for t in all_tx if t.tanggal.strftime("%Y-%m") == clean_periode]
        po_list = [p for p in all_po if p.tanggal_po.strftime("%Y-%m") == clean_periode]
        sup_po_list = [s for s in all_sup_po if s.tanggal_po.strftime("%Y-%m") == clean_periode]
        pph_list = [r for r in all_pph21 if r.periode == clean_periode]
    else:
        tx_list = all_tx
        po_list = all_po
        sup_po_list = all_sup_po
        pph_list = all_pph21

    total_pemasukan = round(sum(t.nominal for t in tx_list if t.jenis == "Pemasukan"), 2)
    total_pengeluaran = round(sum(t.nominal for t in tx_list if t.jenis == "Pengeluaran"), 2)
    saldo_bersih = round(total_pemasukan - total_pengeluaran, 2)

    # Saldo harian (khusus hari ini dari seluruh transaksi)
    pemasukan_hari_ini = round(
        sum(t.nominal for t in all_tx if t.tanggal == today and t.jenis == "Pemasukan"), 2
    )
    pengeluaran_hari_ini = round(
        sum(t.nominal for t in all_tx if t.tanggal == today and t.jenis == "Pengeluaran"), 2
    )

    # Pemisahan saldo Tunai vs Transfer Bank
    saldo_tunai = round(
        sum(
            (t.nominal if t.jenis == "Pemasukan" else -t.nominal)
            for t in tx_list
            if t.metode_bayar == "Tunai / Kas"
        ),
        2,
    )
    saldo_bank = round(
        sum(
            (t.nominal if t.jenis == "Pemasukan" else -t.nominal)
            for t in tx_list
            if t.metode_bayar == "Transfer Bank"
        ),
        2,
    )

    pending_verifikasi = sum(1 for t in tx_list if t.status_verifikasi == "Pending")

    # Rekap per kategori
    kat_map: dict[str, dict] = {}
    for t in tx_list:
        bucket = kat_map.setdefault(
            t.kategori, {"kategori": t.kategori, "pemasukan": 0.0, "pengeluaran": 0.0, "netto": 0.0}
        )
        if t.jenis == "Pemasukan":
            bucket["pemasukan"] = round(bucket["pemasukan"] + t.nominal, 2)
        else:
            bucket["pengeluaran"] = round(bucket["pengeluaran"] + t.nominal, 2)
        bucket["netto"] = round(bucket["pemasukan"] - bucket["pengeluaran"], 2)

    rekap_kategori = sorted(kat_map.values(), key=lambda x: x["pengeluaran"] + x["pemasukan"], reverse=True)

    # Ringkasan PO Customer, PO Supplier, Piutang (AR), Hutang Supplier (AP), HPP & Pajak PPh 21
    total_omzet_po = round(sum(p.total_nilai_po for p in po_list), 2)
    total_bayar_po = round(sum(p.dp_masuk for p in po_list), 2)
    total_piutang_po = round(sum(max(0.0, p.total_nilai_po - p.dp_masuk) for p in po_list), 2)
    total_hpp_aktual = round(sum(p.hpp_aktual for p in po_list), 2)
    laba_kotor_po = round(total_omzet_po - total_hpp_aktual, 2)
    total_po_supplier = round(sum(s.total_nilai for s in sup_po_list), 2)
    total_bayar_supplier = round(sum(s.dibayar for s in sup_po_list), 2)
    total_sisa_supplier = round(sum(max(0.0, s.total_nilai - s.dibayar) for s in sup_po_list), 2)
    total_pph21 = round(sum(r.potongan_pph21 for r in pph_list), 2)

    return {
        "periode": clean_periode or "Semua Periode",
        "total_pemasukan": total_pemasukan,
        "total_pengeluaran": total_pengeluaran,
        "saldo_bersih": saldo_bersih,
        "saldo_tunai": saldo_tunai,
        "saldo_bank": saldo_bank,
        "pemasukan_hari_ini": pemasukan_hari_ini,
        "pengeluaran_hari_ini": pengeluaran_hari_ini,
        "pending_verifikasi": pending_verifikasi,
        "jumlah_transaksi": len(tx_list),
        "rekap_kategori": rekap_kategori,
        "total_omzet_po": total_omzet_po,
        "total_bayar_po": total_bayar_po,
        "total_piutang_po": total_piutang_po,
        "total_hpp_aktual": total_hpp_aktual,
        "laba_kotor_po": laba_kotor_po,
        "total_po_supplier": total_po_supplier,
        "total_bayar_supplier": total_bayar_supplier,
        "total_sisa_supplier": total_sisa_supplier,
        "total_pph21": total_pph21,
    }


def export_akuntansi_global_excel(user: dict, periode: Optional[str] = None) -> tuple[Optional[bytes], str]:
    """Export laporan Akuntansi Global (Ringkasan, Buku Kas, Rekap Kategori, Piutang PO, PPh 21) ke Excel."""
    if not _has_role(user, ("owner", "pajak")):
        return None, "Akses ditolak: hanya Staf 2 (Akuntansi Global) atau Owner yang dapat mengunduh laporan ini."

    try:
        clean_periode = _parse_periode(periode)
    except ValueError as exc:
        return None, str(exc)

    summary = ringkasan_akuntansi_global(clean_periode)
    tx_rows = list(reversed(daftar_transaksi_kas(clean_periode)))  # kronologis untuk pembukuan Excel

    with Session(models.engine) as session:
        all_po = list(session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all())
        all_sup_po = list(session.exec(select(PurchaseOrderSupplier).order_by(PurchaseOrderSupplier.id.desc())).all())
        all_pph = list(session.exec(select(PajakPPh21).order_by(PajakPPh21.periode.desc())).all())

    if clean_periode:
        po_list = [p for p in all_po if p.tanggal_po.strftime("%Y-%m") == clean_periode]
        sup_po_list = [s for s in all_sup_po if s.tanggal_po.strftime("%Y-%m") == clean_periode]
        pph_list = [r for r in all_pph if r.periode == clean_periode]
    else:
        po_list = all_po
        sup_po_list = all_sup_po
        pph_list = all_pph

    wb = Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    bold_font = Font(bold=True)

    # Sheet 1: Ringkasan Keuangan Global
    ws_sum = wb.active
    ws_sum.title = "Ringkasan Keuangan"
    ws_sum.append(["Pos Keuangan Global", "Periode", "Nilai (Rp)"])
    for col_idx in range(1, 4):
        c = ws_sum.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font

    summary_items = [
        ("Total Pemasukan Kas & Bank", summary["periode"], summary["total_pemasukan"]),
        ("Total Pengeluaran Kas & Bank", summary["periode"], summary["total_pengeluaran"]),
        ("Saldo Arus Kas Bersih", summary["periode"], summary["saldo_bersih"]),
        ("Saldo Kas Tunai", summary["periode"], summary["saldo_tunai"]),
        ("Saldo Transfer Bank", summary["periode"], summary["saldo_bank"]),
        ("Total Omzet Job Order (PO)", summary["periode"], summary["total_omzet_po"]),
        ("Total Pembayaran PO Masuk (DP/Pelunasan)", summary["periode"], summary["total_bayar_po"]),
        ("Total Piutang PO Belum Tertagih (AR)", summary["periode"], summary["total_piutang_po"]),
        ("Total Nilai PO Supplier", summary["periode"], summary["total_po_supplier"]),
        ("Total Sisa Tagihan Supplier", summary["periode"], summary["total_sisa_supplier"]),
        ("Total HPP Aktual Produksi", summary["periode"], summary["total_hpp_aktual"]),
        ("Laba Kotor Job Order (Omzet - HPP)", summary["periode"], summary["laba_kotor_po"]),
        ("Total Potongan Pajak PPh 21", summary["periode"], summary["total_pph21"]),
    ]
    for row_vals in summary_items:
        ws_sum.append(list(row_vals))
    for r in range(2, ws_sum.max_row + 1):
        ws_sum.cell(row=r, column=3).number_format = "#,##0"

    # Sheet 2: Buku Kas & Jurnal Global
    ws_kas = wb.create_sheet(title="Buku Kas & Jurnal")
    kas_headers = [
        "ID",
        "Tanggal",
        "Sumber",
        "Jenis",
        "Kategori",
        "Metode",
        "Ref. PO",
        "Keterangan",
        "Pemasukan (Rp)",
        "Pengeluaran (Rp)",
        "Saldo Berjalan (Rp)",
        "Dicatat Oleh",
        "Status Verifikasi",
        "Verifikator",
    ]
    ws_kas.append(kas_headers)
    for col_idx in range(1, len(kas_headers) + 1):
        c = ws_kas.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font

    for t in tx_rows:
        ws_kas.append([
            t["id"],
            t["tanggal_str"],
            t["sumber"],
            t["jenis"],
            t["kategori"],
            t["metode_bayar"],
            t["referensi_po"],
            t["keterangan"],
            t["pemasukan"],
            t["pengeluaran"],
            t["saldo_berjalan"],
            t["dicatat_oleh"],
            t["status_verifikasi"],
            t["diverifikasi_oleh"],
        ])

    tot_row = ws_kas.max_row + 1
    ws_kas.cell(row=tot_row, column=1, value="TOTAL").font = bold_font
    ws_kas.cell(row=tot_row, column=9, value=summary["total_pemasukan"]).font = bold_font
    ws_kas.cell(row=tot_row, column=10, value=summary["total_pengeluaran"]).font = bold_font
    ws_kas.cell(row=tot_row, column=11, value=summary["saldo_bersih"]).font = bold_font
    for r in range(2, tot_row + 1):
        for col_i in (9, 10, 11):
            ws_kas.cell(row=r, column=col_i).number_format = "#,##0"

    # Sheet 3: Rekap per Kategori
    ws_kat = wb.create_sheet(title="Rekap Kategori")
    ws_kat.append(["Kategori", "Total Pemasukan (Rp)", "Total Pengeluaran (Rp)", "Netto (Rp)"])
    for col_idx in range(1, 5):
        c = ws_kat.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
    for k in summary["rekap_kategori"]:
        ws_kat.append([k["kategori"], k["pemasukan"], k["pengeluaran"], k["netto"]])
    for r in range(2, ws_kat.max_row + 1):
        for col_i in (2, 3, 4):
            ws_kat.cell(row=r, column=col_i).number_format = "#,##0"

    # Sheet 4: Piutang & PO
    ws_po = wb.create_sheet(title="Piutang & PO")
    ws_po.append(["No. PO", "Tanggal PO", "Klien", "Status Bayar", "Nilai PO (Rp)", "Terbayar (Rp)", "Piutang / Sisa (Rp)", "HPP Aktual (Rp)"])
    for col_idx in range(1, 9):
        c = ws_po.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
    for p in po_list:
        sisa = max(0.0, round(p.total_nilai_po - p.dp_masuk, 2))
        ws_po.append([p.no_po, str(p.tanggal_po), p.nama_klien, p.status_bayar, p.total_nilai_po, p.dp_masuk, sisa, p.hpp_aktual])
    for r in range(2, ws_po.max_row + 1):
        for col_i in (5, 6, 7, 8):
            ws_po.cell(row=r, column=col_i).number_format = "#,##0"

    # Sheet 5: PO Supplier & Tagihan Supplier
    ws_sup = wb.create_sheet(title="PO Supplier")
    ws_sup.append(["No. PO Supplier", "Tanggal PO", "Jatuh Tempo", "Supplier", "Status Bayar", "Status Barang", "Total Nilai (Rp)", "Dibayar (Rp)", "Sisa Tagihan (Rp)"])
    for col_idx in range(1, 10):
        c = ws_sup.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
    for s in sup_po_list:
        sisa_s = max(0.0, round(s.total_nilai - s.dibayar, 2))
        ws_sup.append([s.no_po_supplier, str(s.tanggal_po), str(s.jatuh_tempo), s.nama_supplier, s.status_bayar, s.status_barang, s.total_nilai, s.dibayar, sisa_s])
    for r in range(2, ws_sup.max_row + 1):
        for col_i in (7, 8, 9):
            ws_sup.cell(row=r, column=col_i).number_format = "#,##0"

    # Sheet 6: Pajak PPh 21
    ws_pph = wb.create_sheet(title="Pajak PPh 21")
    ws_pph.append(["Periode", "Nama Penerima", "Kategori", "Penghasilan Bruto (Rp)", "Potongan PPh 21 (Rp)"])
    for col_idx in range(1, 6):
        c = ws_pph.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
    for r_pph in pph_list:
        ws_pph.append([r_pph.periode, r_pph.nama_penerima, r_pph.kategori, r_pph.penghasilan_bruto, r_pph.potongan_pph21])
    for r in range(2, ws_pph.max_row + 1):
        for col_i in (4, 5):
            ws_pph.cell(row=r, column=col_i).number_format = "#,##0"

    for ws in (ws_sum, ws_kas, ws_kat, ws_po, ws_sup, ws_pph):
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "Laporan Akuntansi Global Excel berhasil dibuat."


# --- HAPUS JOB ORDER (STAF 2 & OWNER) & EXPORT EXCEL (OWNER) ---
def hapus_job_order(user: dict, po_id: int) -> tuple[bool, str]:
    if not _has_role(user, ("owner", "pajak")):
        return False, "Akses ditolak: hanya Staf 2 atau Owner yang dapat menghapus Job Order (PO Masuk)."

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
        catat_log(session, user, f"Menghapus PO Masuk {no_po} ({jo.nama_klien})")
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

    # Sheet 4: Buku Kas & Akuntansi
    ws_kas_all = wb.create_sheet(title="Buku Kas")
    ws_kas_all.append(["Tanggal", "Sumber", "Jenis", "Kategori", "Metode", "Keterangan", "Pemasukan", "Pengeluaran", "Saldo", "Status"])
    for col_idx in range(1, 11):
        cell = ws_kas_all.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
    for t in reversed(daftar_transaksi_kas()):
        ws_kas_all.append([
            t["tanggal_str"],
            t["sumber"],
            t["jenis"],
            t["kategori"],
            t["metode_bayar"],
            t["keterangan"],
            t["pemasukan"],
            t["pengeluaran"],
            t["saldo_berjalan"],
            t["status_verifikasi"],
        ])

    # Sheet 5: Audit Log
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

    for ws in (ws1, ws2, ws3, ws_kas_all, ws4):
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "Laporan Excel berhasil dibuat."


# --- EXPORT EXCEL FORM JADI (PRE-PRINTED PT MANNA: PO SUPPLIER, SURAT JALAN, INVOICE) ---
_EXCEL_BULAN_ID = (
    "",
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)


def _excel_terbilang_int(n: int) -> str:
    satuan = (
        "",
        "Satu",
        "Dua",
        "Tiga",
        "Empat",
        "Lima",
        "Enam",
        "Tujuh",
        "Delapan",
        "Sembilan",
        "Sepuluh",
        "Sebelas",
    )
    if n < 0:
        return f"Minus {_excel_terbilang_int(-n)}"
    if n < 12:
        return satuan[n]
    if n < 20:
        return f"{satuan[n - 10]} Belas"
    if n < 100:
        return f"{satuan[n // 10]} Puluh {_excel_terbilang_int(n % 10)}".strip()
    if n < 200:
        return f"Seratus {_excel_terbilang_int(n - 100)}".strip()
    if n < 1000:
        return f"{satuan[n // 100]} Ratus {_excel_terbilang_int(n % 100)}".strip()
    if n < 2000:
        return f"Seribu {_excel_terbilang_int(n - 1000)}".strip()
    if n < 1_000_000:
        return f"{_excel_terbilang_int(n // 1000)} Ribu {_excel_terbilang_int(n % 1000)}".strip()
    if n < 1_000_000_000:
        return f"{_excel_terbilang_int(n // 1_000_000)} Juta {_excel_terbilang_int(n % 1_000_000)}".strip()
    return f"{_excel_terbilang_int(n // 1_000_000_000)} Miliar {_excel_terbilang_int(n % 1_000_000_000)}".strip()


def _excel_terbilang_rupiah(amount: float) -> str:
    angka = int(round(float(amount or 0.0)))
    if angka == 0:
        return "Nol Rupiah"
    return f"{_excel_terbilang_int(angka)} Rupiah"


def _setup_preprinted_sheet(ws, *, center_h: bool = False, left_in: float = 0.25, right_in: float = 0.25, top_in: float = 0.15, bottom_in: float = 0.15) -> None:
    """Konfigurasi kertas A4 Portrait tanpa garis cetak agar siap diprint ke blangko Form Jadi & mudah digeser manual."""
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.page_margins.left = left_in
    ws.page_margins.right = right_in
    ws.page_margins.top = top_in
    ws.page_margins.bottom = bottom_in
    ws.page_margins.header = 0.0
    ws.page_margins.footer = 0.0
    ws.print_options.horizontalCentered = center_h
    ws.print_options.gridLines = False
    ws.views.sheetView[0].showGridLines = True


def export_po_supplier_form_excel(po_sup, company: Optional[CompanyProfile] = None) -> bytes:
    """Export Excel (.xlsx) siap cetak & mudah disesuaikan manual untuk Form Jadi PO SUPPLIER (211x161mm pada A4)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    wb = Workbook()
    ws = wb.active
    ws.title = "PO Form Jadi"
    _setup_preprinted_sheet(ws, center_h=True, left_in=0.25, right_in=0.25, top_in=0.15, bottom_in=0.15)

    # Lebar kolom meniru blangko fisik PO PT MANNA (QTY | DESCRIPTION | UNIT PRICE | AMOUNT)
    col_widths = {"A": 4, "B": 13, "C": 44, "D": 17, "E": 19}
    for col_l, w in col_widths.items():
        ws.column_dimensions[col_l].width = w

    # Ruang kop blangko fisik di atas (sekitar 42 mm -> ~119 pt)
    for r in range(1, 7):
        ws.row_dimensions[r].height = 19.5

    font_reg = Font(name="Arial", size=9.5)
    font_bold = Font(name="Arial", size=10, bold=True)
    font_sm = Font(name="Arial", size=8.5)
    font_italic = Font(name="Arial", size=8.5, italic=True)

    alamat_sup = (getattr(po_sup, "alamat_supplier", "") or "").strip() or cari_alamat_supplier(po_sup.nama_supplier)
    kontak_sup = (getattr(po_sup, "kontak_supplier", "") or "").strip()
    ref_po = (getattr(po_sup, "referensi_po_customer", "") or "").strip()

    # Area Header Data (Baris 7..11 -> y ~42..68mm)
    ws.row_dimensions[7].height = 16
    ws.row_dimensions[8].height = 16
    ws.row_dimensions[9].height = 16
    ws.row_dimensions[10].height = 16
    ws.row_dimensions[11].height = 16

    # Kiri: NO. PO & DATE
    ws["B8"] = po_sup.no_po_supplier
    ws["B8"].font = font_bold
    ws["B10"] = po_sup.tanggal_po.strftime("%d-%m-%Y") if isinstance(po_sup.tanggal_po, date) else str(po_sup.tanggal_po)
    ws["B10"].font = font_reg

    # Kanan: TO. Nama Supplier, Alamat, Kontak, Ref. PO
    ws.merge_cells("D7:E7")
    ws["D7"] = po_sup.nama_supplier
    ws["D7"].font = font_bold
    ws["D7"].alignment = Alignment(horizontal="left", vertical="center")

    detail_lines = [p for p in (alamat_sup, kontak_sup) if p]
    ws.merge_cells("D8:E9")
    ws["D8"] = "\n".join(detail_lines)
    ws["D8"].font = font_sm
    ws["D8"].alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    if ref_po:
        ws.merge_cells("D10:E10")
        ws["D10"] = f"Ref. PO: {ref_po}"
        ws["D10"].font = font_italic
        ws["D10"].alignment = Alignment(horizontal="left", vertical="center")

    # Ruang header kolom cetak fisik (baris 12..13)
    ws.row_dimensions[12].height = 14
    ws.row_dimensions[13].height = 16

    # Isi item mulai baris 14 (maks 9 baris data agar pas ke kotak TOTAL baris 24)
    items = get_po_supplier_items(po_sup)
    start_row = 14
    curr_row = start_row
    for it in items:
        ws.row_dimensions[curr_row].height = 18
        sat = it.get("satuan", "pcs") or "pcs"
        spec = (it.get("spesifikasi", "") or "").strip()
        desc_full = f"{it['nama_item']} ({spec})" if spec else it["nama_item"]

        c_qty = ws.cell(row=curr_row, column=2, value=f"{it['qty']} {sat}")
        c_qty.font = font_reg
        c_qty.alignment = Alignment(horizontal="center", vertical="center")

        c_desc = ws.cell(row=curr_row, column=3, value=desc_full)
        c_desc.font = font_reg
        c_desc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        c_price = ws.cell(row=curr_row, column=4, value=float(it["harga_satuan"]))
        c_price.font = font_reg
        c_price.number_format = "#,##0"
        c_price.alignment = Alignment(horizontal="right", vertical="center")

        c_amt = ws.cell(row=curr_row, column=5, value=float(it["subtotal"]))
        c_amt.font = font_reg
        c_amt.number_format = "#,##0"
        c_amt.alignment = Alignment(horizontal="right", vertical="center")
        curr_row += 1

    last_item_row = max(start_row, curr_row - 1)
    ppn_persen = float(getattr(po_sup, "ppn_persen", 0.0) or 0.0)
    if ppn_persen > 0:
        ppn_row = max(curr_row, 22)
        ws.row_dimensions[ppn_row].height = 17
        ws.cell(row=ppn_row, column=3, value=f"PPN {ppn_persen:g}%").font = font_reg
        c_ppn = ws.cell(row=ppn_row, column=5, value=f"=ROUND(SUM(E{start_row}:E{last_item_row})*{ppn_persen / 100.0},0)")
        c_ppn.font = font_reg
        c_ppn.number_format = "#,##0"
        c_ppn.alignment = Alignment(horizontal="right", vertical="center")
        total_row = ppn_row + 1
        total_formula = f"=SUM(E{start_row}:E{last_item_row})+E{ppn_row}"
    else:
        total_row = max(curr_row + 1, 23)
        total_formula = f"=SUM(E{start_row}:E{last_item_row})"

    for r in range(curr_row, total_row):
        if ws.row_dimensions[r].height is None:
            ws.row_dimensions[r].height = 16

    ws.row_dimensions[total_row].height = 20
    c_tot = ws.cell(row=total_row, column=5, value=total_formula)
    c_tot.font = font_bold
    c_tot.number_format = "#,##0"
    c_tot.alignment = Alignment(horizontal="right", vertical="center")

    # SAY : Terbilang
    say_row = total_row + 2
    ws.row_dimensions[total_row + 1].height = 10
    ws.row_dimensions[say_row].height = 28
    ws.merge_cells(start_row=say_row, start_column=3, end_row=say_row, end_column=5)
    c_say = ws.cell(row=say_row, column=3, value=_excel_terbilang_rupiah(po_sup.total_nilai))
    c_say.font = font_italic
    c_say.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_surat_jalan_form_excel(
    jo,
    qty_kirim: int = 0,
    no_pol: str = "",
    tujuan_nama: str = "",
    tujuan_alamat: str = "",
    company: Optional[CompanyProfile] = None,
) -> bytes:
    """Export Excel (.xlsx) siap cetak & mudah disesuaikan manual untuk Form Jadi SURAT JALAN (211x161mm pada A4)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    wb = Workbook()
    ws = wb.active
    ws.title = "SJ Form Jadi"
    _setup_preprinted_sheet(ws, center_h=True, left_in=0.25, right_in=0.25, top_in=0.10, bottom_in=0.15)

    # Lebar kolom meniru blangko fisik Surat Jalan PT MANNA
    col_widths = {"A": 4, "B": 14, "C": 44, "D": 22, "E": 12}
    for col_l, w in col_widths.items():
        ws.column_dimensions[col_l].width = w

    font_reg = Font(name="Arial", size=9.5)
    font_bold = Font(name="Arial", size=10, bold=True)
    font_sm = Font(name="Arial", size=8.5)
    font_italic = Font(name="Arial", size=8.5, italic=True)

    today = date.today()
    # Baris 1: Bekasi, <DD Bulan> 20<YY>
    ws.row_dimensions[1].height = 16
    ws["D1"] = f"{today.day:02d} {_EXCEL_BULAN_ID[today.month]}"
    ws["D1"].font = font_reg
    ws["D1"].alignment = Alignment(horizontal="center", vertical="center")
    ws["E1"] = today.strftime("%y")
    ws["E1"].font = font_reg
    ws["E1"].alignment = Alignment(horizontal="left", vertical="center")

    for r in range(2, 5):
        ws.row_dimensions[r].height = 16

    nama_tujuan = (tujuan_nama or "").strip() or jo.nama_klien
    alamat_tujuan = (tujuan_alamat or "").strip()
    if not alamat_tujuan:
        if (tujuan_nama or "").strip():
            alamat_tujuan = cari_alamat_supplier(nama_tujuan) or cari_alamat_klien(nama_tujuan)
        else:
            alamat_tujuan = cari_alamat_klien(jo.nama_klien)

    # Blok Customer / Supplier Tujuan (kanan, baris 5..7)
    ws.row_dimensions[5].height = 17
    ws.row_dimensions[6].height = 17
    ws.row_dimensions[7].height = 17
    ws.merge_cells("D5:E5")
    ws["D5"] = nama_tujuan
    ws["D5"].font = font_bold
    ws["D5"].alignment = Alignment(horizontal="left", vertical="center")

    ws.merge_cells("D6:E7")
    ws["D6"] = alamat_tujuan if alamat_tujuan else f"Ref. PO: {jo.no_po}"
    ws["D6"].font = font_sm
    ws["D6"].alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    # Kiri: SURAT JALAN No. & No. Pol (baris 8..9)
    ws.row_dimensions[8].height = 16
    ws.row_dimensions[9].height = 16
    ws["C8"] = f"SJ/{jo.no_po}"
    ws["C8"].font = font_bold
    if (no_pol or "").strip():
        ws["C9"] = no_pol.strip()
        ws["C9"].font = font_reg

    # Spasi header tabel fisik (baris 10..11)
    ws.row_dimensions[10].height = 14
    ws.row_dimensions[11].height = 16

    # 10 baris item (baris 12..21, pitch ~19 pt sesuai garis fisik)
    items = get_job_order_items(jo)
    qty_tampil = int(qty_kirim) if qty_kirim > 0 else int(jo.qty_order)
    curr_row = 12
    for it in items:
        ws.row_dimensions[curr_row].height = 19.5
        sat = it.get("satuan", "pcs") or "pcs"
        qty_str = f"{qty_tampil} {sat}" if len(items) == 1 else f"{it['qty']} {sat}"
        spec = (it.get("spesifikasi", "") or "").strip()
        desc_full = f"{it['nama_item']} - {spec}" if spec else it["nama_item"]

        c_q = ws.cell(row=curr_row, column=2, value=qty_str)
        c_q.font = font_reg
        c_q.alignment = Alignment(horizontal="center", vertical="center")

        ws.merge_cells(start_row=curr_row, start_column=3, end_row=curr_row, end_column=5)
        c_d = ws.cell(row=curr_row, column=3, value=desc_full)
        c_d.font = font_reg
        c_d.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        curr_row += 1

    if len(items) > 1 or int(getattr(jo, "open_qty", 0) or 0) > 0:
        ws.row_dimensions[curr_row].height = 18
        ws.merge_cells(start_row=curr_row, start_column=3, end_row=curr_row, end_column=5)
        c_note = ws.cell(
            row=curr_row,
            column=3,
            value=f"PO: {jo.no_po} | Kirim saat ini: {qty_tampil} unit | Total Order: {jo.qty_order} | Sisa: {jo.open_qty}",
        )
        c_note.font = font_italic
        c_note.alignment = Alignment(horizontal="left", vertical="center")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_surat_jalan_po_supplier_excel(
    po_sup,
    no_pol: str = "",
    company: Optional[CompanyProfile] = None,
) -> bytes:
    """Export Excel (.xlsx) Form Jadi Surat Jalan yang ditujukan ke Supplier dari PO Supplier & Master Supplier."""
    from types import SimpleNamespace

    alamat_sup = (getattr(po_sup, "alamat_supplier", "") or "").strip() or cari_alamat_supplier(po_sup.nama_supplier)
    adapter = SimpleNamespace(
        no_po=po_sup.no_po_supplier,
        nama_klien=po_sup.nama_supplier,
        tanggal_po=po_sup.tanggal_po,
        deadline=po_sup.jatuh_tempo,
        deskripsi_jasa=po_sup.deskripsi_barang,
        spesifikasi_produk=getattr(po_sup, "spesifikasi_produk", ""),
        items_json=getattr(po_sup, "items_json", "[]"),
        qty_order=po_sup.qty,
        open_qty=0,
        harga_satuan=po_sup.harga_satuan,
        total_nilai_po=po_sup.total_nilai,
        dp_masuk=po_sup.dibayar,
        status_bayar=po_sup.status_bayar,
    )
    return export_surat_jalan_form_excel(
        adapter,
        qty_kirim=int(po_sup.qty),
        no_pol=no_pol,
        tujuan_nama=po_sup.nama_supplier,
        tujuan_alamat=alamat_sup,
        company=company,
    )


def export_invoice_form_excel(
    jo,
    ppn_persen: float = 0.0,
    company: Optional[CompanyProfile] = None,
) -> bytes:
    """Export Excel (.xlsx) siap cetak & mudah disesuaikan manual untuk Form Jadi INVOICE (161x211mm pas tengah A4)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    profile = company or get_company_profile()
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoice Form Jadi"
    # Horizontal centered di A4 (meniru blangko fisik Invoice 161x211mm pas di tengah A4!)
    _setup_preprinted_sheet(ws, center_h=True, left_in=0.95, right_in=0.95, top_in=0.20, bottom_in=0.20)

    # Total lebar ~72 char (~161mm) -> No | Nama Barang | Qty | Harga Satuan | Jumlah
    col_widths = {"A": 5, "B": 34, "C": 9, "D": 14, "E": 16}
    for col_l, w in col_widths.items():
        ws.column_dimensions[col_l].width = w

    font_reg = Font(name="Arial", size=9)
    font_bold = Font(name="Arial", size=9.5, bold=True)
    font_sm = Font(name="Arial", size=8)
    font_italic = Font(name="Arial", size=8, italic=True)

    # Ruang kop blangko fisik Invoice di atas (~48 mm)
    for r in range(1, 8):
        ws.row_dimensions[r].height = 19

    today = date.today()
    alamat_klien = cari_alamat_klien(jo.nama_klien)

    # Area Header Data (baris 8..11)
    for r in range(8, 12):
        ws.row_dimensions[r].height = 16

    # Kanan: Kepada Yth.
    ws.merge_cells("C8:E8")
    ws["C8"] = jo.nama_klien
    ws["C8"].font = font_bold
    ws["C8"].alignment = Alignment(horizontal="left", vertical="center")

    ws.merge_cells("C9:E10")
    ws["C9"] = alamat_klien
    ws["C9"].font = font_sm
    ws["C9"].alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    # Kiri: Invoice No. & Tanggal
    ws["B9"] = f"INV/{jo.no_po}"
    ws["B9"].font = font_bold
    ws["B10"] = f"{today.day:02d} {_EXCEL_BULAN_ID[today.month]} {today.year}"
    ws["B10"].font = font_reg

    # Spasi header tabel fisik (baris 12..13)
    ws.row_dimensions[12].height = 14
    ws.row_dimensions[13].height = 16

    # Item rows (mulai baris 14)
    items = get_job_order_items(jo)
    start_row = 14
    curr_row = start_row
    for idx, it in enumerate(items, start=1):
        ws.row_dimensions[curr_row].height = 18
        sat = it.get("satuan", "pcs") or "pcs"
        spec = (it.get("spesifikasi", "") or "").strip()
        desc_full = f"{it['nama_item']} - {spec}" if spec else it["nama_item"]

        c_no = ws.cell(row=curr_row, column=1, value=idx)
        c_no.font = font_reg
        c_no.alignment = Alignment(horizontal="center", vertical="center")

        c_desc = ws.cell(row=curr_row, column=2, value=desc_full)
        c_desc.font = font_reg
        c_desc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        c_qty = ws.cell(row=curr_row, column=3, value=f"{it['qty']} {sat}")
        c_qty.font = font_reg
        c_qty.alignment = Alignment(horizontal="center", vertical="center")

        c_price = ws.cell(row=curr_row, column=4, value=float(it["harga_satuan"]))
        c_price.font = font_reg
        c_price.number_format = "#,##0"
        c_price.alignment = Alignment(horizontal="right", vertical="center")

        c_amt = ws.cell(row=curr_row, column=5, value=float(it["subtotal"]))
        c_amt.font = font_reg
        c_amt.number_format = "#,##0"
        c_amt.alignment = Alignment(horizontal="right", vertical="center")
        curr_row += 1

    last_item_row = max(start_row, curr_row - 1)
    subtotal = round(sum(float(it["subtotal"]) for it in items), 2)
    ppn_val = round(subtotal * (float(ppn_persen or 0.0) / 100.0), 2)
    dp_val = round(float(jo.dp_masuk or 0.0), 2)
    grand_total = max(0.0, round(subtotal + ppn_val - dp_val, 2))

    # Ringkasan bawah mulai baris 22 (atau setelah item terakhir)
    sum_row = max(curr_row + 1, 22)
    for r in range(curr_row, sum_row):
        ws.row_dimensions[r].height = 17

    ws.row_dimensions[sum_row].height = 17
    ws.row_dimensions[sum_row + 1].height = 17
    ws.row_dimensions[sum_row + 2].height = 17
    ws.row_dimensions[sum_row + 3].height = 17
    ws.row_dimensions[sum_row + 4].height = 18

    # Kolom Kanan: Subtotal, PPN, DP, Total / Sisa Tagihan (pakai formula Excel aktif!)
    c_sub = ws.cell(row=sum_row, column=5, value=f"=SUM(E{start_row}:E{last_item_row})")
    c_sub.font = font_reg
    c_sub.number_format = "#,##0"
    c_sub.alignment = Alignment(horizontal="right", vertical="center")

    if ppn_persen and float(ppn_persen) > 0:
        c_ppn = ws.cell(row=sum_row + 1, column=5, value=f"=ROUND(E{sum_row}*{float(ppn_persen) / 100.0},0)")
        c_ppn.font = font_reg
        c_ppn.number_format = "#,##0"
        c_ppn.alignment = Alignment(horizontal="right", vertical="center")

    if dp_val > 0:
        c_dp = ws.cell(row=sum_row + 2, column=5, value=dp_val)
        c_dp.font = font_reg
        c_dp.number_format = "#,##0"
        c_dp.alignment = Alignment(horizontal="right", vertical="center")

    total_formula_parts = [f"E{sum_row}"]
    if ppn_persen and float(ppn_persen) > 0:
        total_formula_parts.append(f"+E{sum_row + 1}")
    if dp_val > 0:
        total_formula_parts.append(f"-E{sum_row + 2}")
    c_grand = ws.cell(row=sum_row + 4, column=5, value="=" + "".join(total_formula_parts))
    c_grand.font = font_bold
    c_grand.number_format = "#,##0"
    c_grand.alignment = Alignment(horizontal="right", vertical="center")

    # Kolom Kiri: Catatan Rekening Bank, Ref. PO, dan Terbilang
    rekening = (getattr(profile, "rekening_bank", "") or "").strip()
    if rekening:
        ws.merge_cells(start_row=sum_row + 1, start_column=1, end_row=sum_row + 2, end_column=3)
        c_rek = ws.cell(row=sum_row + 1, column=1, value=f"Pembayaran via Transfer:\n{rekening}")
        c_rek.font = font_sm
        c_rek.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    ws.merge_cells(start_row=sum_row + 4, start_column=1, end_row=sum_row + 4, end_column=3)
    c_ref = ws.cell(row=sum_row + 4, column=1, value=f"PO: {jo.no_po}")
    c_ref.font = font_reg
    c_ref.alignment = Alignment(horizontal="left", vertical="center")

    terb_row = sum_row + 5
    ws.row_dimensions[terb_row].height = 28
    ws.merge_cells(start_row=terb_row, start_column=1, end_row=terb_row, end_column=5)
    c_terb = ws.cell(row=terb_row, column=1, value=f"# {_excel_terbilang_rupiah(grand_total)} #")
    c_terb.font = font_italic
    c_terb.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_BULAN_ID_XLSX = (
    "",
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)


def _fmt_date_id_long_excel(val) -> str:
    if hasattr(val, "date") and callable(val.date):
        d = val.date()
    elif isinstance(val, date):
        d = val
    else:
        try:
            d = date.fromisoformat(str(val).strip())
        except (TypeError, ValueError):
            d = date.today()
    return f"{d.day:02d} {_BULAN_ID_XLSX[d.month]} {d.year}"


def export_penawaran_excel(sq) -> bytes:
    """Export Surat Penawaran Harga format PT. MANNA ke Excel (.xlsx) agar mudah diedit manual.

    Menghormati seluruh 5 toggle Hide/Unhide kolom opsional:
    Item Number, NO CS, Drawing No, Material, dan Type of Work;
    menyertakan NO PR di bawah NO Penawaran, Kop Surat, Stempel/TTD, serta formula aktif.
    """
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    def _get(key: str, default=""):
        if isinstance(sq, dict):
            v = sq.get(key, default)
            return default if v is None else v
        v = getattr(sq, key, default)
        return default if v is None else v

    no_penawaran = str(_get("no_penawaran", "") or "-")
    no_pr = str(_get("no_pr", "") or "").strip()
    kota = str(_get("kota", "Bekasi") or "Bekasi")
    tgl_str = _fmt_date_id_long_excel(_get("tanggal", date.today()))
    nama_klien = str(_get("nama_klien", "") or "-")
    alamat_klien = str(_get("alamat_klien", "") or "").strip()
    if not alamat_klien and nama_klien and nama_klien != "-":
        alamat_klien = cari_alamat_klien(nama_klien)
    pic_klien = str(_get("pic_klien", "") or "").strip()
    departemen_klien = str(_get("departemen_klien", "") or "").strip()
    perkiraan = str(_get("perkiraan_penyerahan", "30 Hari setelah terima PO") or "30 Hari setelah terima PO")
    masa_berlaku = str(_get("masa_berlaku", "1 Minggu dari penawaran") or "1 Minggu dari penawaran")
    syarat_bayar = str(_get("syarat_pembayaran", "30 Hari") or "30 Hari")
    catatan_pajak = str(_get("catatan_pajak", "Harga belum termasuk PPN 11%") or "").strip()
    penandatangan = str(_get("nama_penandatangan", "Yohanes Susanto") or "Yohanes Susanto")
    tampilkan_ttd = bool(_get("tampilkan_ttd", True))

    show_item_number = bool(_get("show_item_number", True))
    show_no_cs = bool(_get("show_no_cs", True))
    show_drawing_no = bool(_get("show_drawing_no", True))
    show_material = bool(_get("show_material", True))
    show_type_of_work = bool(_get("show_type_of_work", True))

    items = get_quotation_items(sq)

    # Susun definisi kolom dinamis: (key, header_label, width)
    cols_def: list[tuple[str, str, float]] = [("no", "NO.", 5.5)]
    if show_item_number:
        cols_def.append(("item_number", "Item Number", 15.0))
    if show_no_cs:
        cols_def.append(("no_cs", "NO CS", 12.5))
    if show_drawing_no:
        cols_def.append(("drawing_no", "Drawing No", 14.5))

    # Lebar Part Name otomatis melebar saat kolom opsional disembunyikan
    hidden_bonus = (
        (0.0 if show_item_number else 10.0)
        + (0.0 if show_no_cs else 8.0)
        + (0.0 if show_drawing_no else 9.0)
        + (0.0 if show_material else 8.0)
        + (0.0 if show_type_of_work else 9.0)
    )
    cols_def.append(("part_name", "Part Name", min(52.0, 26.0 + hidden_bonus)))
    if show_material:
        cols_def.append(("material", "Material", 13.0))
    if show_type_of_work:
        cols_def.append(("type_of_work", "Type of Work", 14.5))
    cols_def.extend(
        [
            ("qty", "QTY", 6.5),
            ("satuan", "", 8.5),
            ("harga_satuan", "Prices", 14.5),
            ("amount", "Amount Price", 16.5),
        ]
    )

    total_cols = len(cols_def)
    col_idx = {key: idx + 1 for idx, (key, _, _) in enumerate(cols_def)}

    wb = Workbook()
    ws = wb.active
    ws.title = "Penawaran Harga"

    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = 0.5
    ws.page_margins.right = 0.5
    ws.page_margins.top = 0.4
    ws.page_margins.bottom = 0.4
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2
    ws.views.sheetView[0].showGridLines = True
    ws.print_options.gridLines = False

    for idx, (_, _, width) in enumerate(cols_def, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    font_reg = Font(name="Times New Roman", size=11)
    font_bold = Font(name="Times New Roman", size=11, bold=True)
    font_tbl_hdr = Font(name="Times New Roman", size=10, bold=True)
    font_tbl_row = Font(name="Times New Roman", size=9.5, bold=True)
    font_kop = Font(name="Times New Roman", size=14, bold=True, color="B91C1C")
    font_footer = Font(name="Times New Roman", size=9, bold=True, color="B91C1C")
    thin_side = Side(border_style="thin", color="000000")
    border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # --- Kop Surat PT. MANNA (Rows 1-4) ---
    for r in range(1, 5):
        ws.row_dimensions[r].height = 20

    kop_path = models.resolve_asset_path("kop_penawaran_header.png")
    if kop_path.is_file():
        img_hdr = XLImage(str(kop_path))
        img_hdr.width = 640
        img_hdr.height = int(640 * (img_hdr.height / max(1, img_hdr.width)))
        ws.add_image(img_hdr, "A1")
    else:
        ws.merge_cells(start_row=1, start_column=1, end_row=2, end_column=total_cols)
        c_kop = ws.cell(row=1, column=1, value="PT. MANNA ENGINEERING TEKNIK INDONESIA")
        c_kop.font = font_kop
        c_kop.alignment = Alignment(horizontal="center", vertical="center")

    # --- Tanggal (Row 6) ---
    ws.row_dimensions[5].height = 10
    ws.row_dimensions[6].height = 18
    ws.merge_cells(start_row=6, start_column=1, end_row=6, end_column=min(4, total_cols))
    ws.cell(row=6, column=1, value=f"{kota}, {tgl_str}").font = font_reg

    # --- Header 2 Kolom: Kiri (PENAWARAN HARGA, NO:, NO PR:) | Kanan (Klien & Alamat) ---
    left_end = max(2, total_cols // 2)
    right_start = min(total_cols, left_end + 1)

    ws.row_dimensions[8].height = 19
    ws.merge_cells(start_row=8, start_column=1, end_row=8, end_column=left_end)
    ws.cell(row=8, column=1, value="PENAWARAN HARGA").font = font_bold

    ws.row_dimensions[10].height = 18
    ws.merge_cells(start_row=10, start_column=1, end_row=10, end_column=left_end)
    ws.cell(row=10, column=1, value=f"NO: {no_penawaran}").font = font_reg

    ws.row_dimensions[11].height = 18
    ws.merge_cells(start_row=11, start_column=1, end_row=11, end_column=left_end)
    ws.cell(row=11, column=1, value=f"NO PR: {no_pr}" if no_pr else "NO PR: ").font = font_reg

    # Blok kanan (Klien, Alamat, Kepada, Departemen) mulai baris 8
    right_lines: list[tuple[str, bool]] = [(nama_klien, True)]
    if alamat_klien:
        for ln in alamat_klien.splitlines():
            if ln.strip():
                right_lines.append((ln.strip(), False))
    if pic_klien:
        right_lines.append((f"Kepada : {pic_klien}", False))
    if departemen_klien:
        right_lines.append((f"               {departemen_klien}" if pic_klien else departemen_klien, False))

    r_right = 8
    for txt, is_b in right_lines:
        ws.row_dimensions[r_right].height = 18
        ws.merge_cells(start_row=r_right, start_column=right_start, end_row=r_right, end_column=total_cols)
        c_rt = ws.cell(row=r_right, column=right_start, value=txt)
        c_rt.font = font_bold if is_b else font_reg
        c_rt.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        r_right += 1

    # --- Salam Pembuka ---
    salam_row = max(13, r_right + 1)
    ws.row_dimensions[salam_row].height = 18
    ws.merge_cells(start_row=salam_row, start_column=1, end_row=salam_row, end_column=total_cols)
    ws.cell(row=salam_row, column=1, value="Dengan hormat,").font = font_reg

    ws.row_dimensions[salam_row + 1].height = 18
    ws.merge_cells(start_row=salam_row + 1, start_column=1, end_row=salam_row + 1, end_column=total_cols)
    ws.cell(
        row=salam_row + 1,
        column=1,
        value="Dengan ini kami mengajukan penawaran harga, dengan perincian sebagai berikut:",
    ).font = font_reg

    # --- Header Tabel Multi-Item ---
    hdr_row = salam_row + 3
    ws.row_dimensions[hdr_row].height = 24
    qty_c = col_idx["qty"]
    sat_c = col_idx["satuan"]
    for idx, (key, title, _) in enumerate(cols_def, start=1):
        cell = ws.cell(row=hdr_row, column=idx, value=title if key != "satuan" else None)
        cell.font = font_tbl_hdr
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border_all
    ws.merge_cells(start_row=hdr_row, start_column=qty_c, end_row=hdr_row, end_column=sat_c)

    # --- Baris Item ---
    first_item_row = hdr_row + 1
    curr_row = first_item_row
    qty_ltr = get_column_letter(qty_c)
    price_ltr = get_column_letter(col_idx["harga_satuan"])
    amt_ltr = get_column_letter(col_idx["amount"])

    for idx_it, it in enumerate(items, start=1):
        qty_v = max(1, int(it.get("qty", 1) or 1))
        price_v = float(it.get("harga_satuan", 0.0) or 0.0)
        part_str = str(it.get("part_name", "") or "")
        ws.row_dimensions[curr_row].height = max(20, min(60, 16 + (len(part_str) // 26) * 13))

        row_values = {
            "no": idx_it,
            "item_number": str(it.get("item_number", "") or ""),
            "no_cs": str(it.get("no_cs", "") or ""),
            "drawing_no": str(it.get("drawing_no", "") or ""),
            "part_name": part_str,
            "material": str(it.get("material", "") or ""),
            "type_of_work": str(it.get("type_of_work", "") or ""),
            "qty": qty_v,
            "satuan": str(it.get("satuan", "UNIT") or "UNIT"),
            "harga_satuan": price_v,
            "amount": f"={qty_ltr}{curr_row}*{price_ltr}{curr_row}",
        }
        for c_pos, (key, _, _) in enumerate(cols_def, start=1):
            c = ws.cell(row=curr_row, column=c_pos, value=row_values[key])
            c.font = font_tbl_row
            c.border = border_all
            if key == "part_name":
                c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            elif key in ("harga_satuan", "amount"):
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.number_format = "#,##0"
            elif key == "qty":
                c.alignment = Alignment(horizontal="center", vertical="center")
                c.number_format = "#,##0"
            else:
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        curr_row += 1

    last_item_row = max(first_item_row, curr_row - 1)

    # --- Baris TOTAL : ---
    tot_row = curr_row
    ws.row_dimensions[tot_row].height = 22
    price_c = col_idx["harga_satuan"]
    amt_c = col_idx["amount"]
    for c_pos in range(1, total_cols + 1):
        c = ws.cell(row=tot_row, column=c_pos, value="")
        c.font = font_tbl_hdr
        c.border = border_all
    c_tot_lbl = ws.cell(row=tot_row, column=price_c, value="TOTAL :")
    c_tot_lbl.font = font_tbl_hdr
    c_tot_lbl.alignment = Alignment(horizontal="right", vertical="center")
    c_tot_lbl.border = border_all

    c_tot_val = ws.cell(row=tot_row, column=amt_c, value=f"=SUM({amt_ltr}{first_item_row}:{amt_ltr}{last_item_row})")
    c_tot_val.font = font_tbl_hdr
    c_tot_val.number_format = "#,##0"
    c_tot_val.alignment = Alignment(horizontal="right", vertical="center")
    c_tot_val.border = border_all

    # --- Syarat & Ketentuan ---
    term_row = tot_row + 2
    lbl_end = max(3, total_cols - 3)
    val_start = min(total_cols, lbl_end + 1)
    for lbl_txt, val_txt in (
        ("Perkiraan penyerahan barang", f": {perkiraan}"),
        ("Masa berlakunya penawaran", f": {masa_berlaku}"),
        ("Syarat pembayaran", f": {syarat_bayar}"),
    ):
        ws.row_dimensions[term_row].height = 18
        ws.merge_cells(start_row=term_row, start_column=1, end_row=term_row, end_column=lbl_end)
        ws.cell(row=term_row, column=1, value=lbl_txt).font = font_reg
        ws.merge_cells(start_row=term_row, start_column=val_start, end_row=term_row, end_column=total_cols)
        ws.cell(row=term_row, column=val_start, value=val_txt).font = font_reg
        term_row += 1

    if catatan_pajak:
        ws.row_dimensions[term_row].height = 18
        ws.merge_cells(start_row=term_row, start_column=1, end_row=term_row, end_column=total_cols)
        ws.cell(row=term_row, column=1, value=catatan_pajak).font = font_reg
        term_row += 1

    for close_ln in (
        "Demikian penawaran harga yang dapat kami sampaikan.",
        "Sambil menunggu kabar baik dari bapak kami ucapkan terima kasih.",
    ):
        ws.row_dimensions[term_row].height = 18
        ws.merge_cells(start_row=term_row, start_column=1, end_row=term_row, end_column=total_cols)
        ws.cell(row=term_row, column=1, value=close_ln).font = font_reg
        term_row += 1

    # --- Tanda Tangan & Stempel ---
    sig_start_row = term_row + 1
    sig_col = max(1, total_cols - 2)
    ws.row_dimensions[sig_start_row].height = 18
    ws.merge_cells(start_row=sig_start_row, start_column=sig_col, end_row=sig_start_row, end_column=total_cols)
    ws.cell(row=sig_start_row, column=sig_col, value="Hormat kami").font = font_reg

    for r_sp in range(sig_start_row + 1, sig_start_row + 5):
        ws.row_dimensions[r_sp].height = 20

    if tampilkan_ttd:
        ttd_path = models.resolve_asset_path("ttd_yohanes_susanto.png")
        if ttd_path.is_file():
            img_ttd = XLImage(str(ttd_path))
            img_ttd.width = 130
            img_ttd.height = int(130 * (img_ttd.height / max(1, img_ttd.width)))
            ws.add_image(img_ttd, f"{get_column_letter(sig_col)}{sig_start_row + 1}")

    name_row = sig_start_row + 5
    ws.row_dimensions[name_row].height = 18
    ws.merge_cells(start_row=name_row, start_column=sig_col, end_row=name_row, end_column=total_cols)
    ws.cell(row=name_row, column=sig_col, value=penandatangan).font = font_reg

    # --- Footer Alamat PT. MANNA ---
    foot_row = name_row + 2
    ws.row_dimensions[foot_row].height = 28
    ws.merge_cells(start_row=foot_row, start_column=1, end_row=foot_row, end_column=total_cols)
    c_ft = ws.cell(
        row=foot_row,
        column=1,
        value="Taman Galaxi Jl. Galaxi Raya Blok B 289B Bekasi Selatan — Telp. (021) 82436580",
    )
    c_ft.font = font_footer
    c_ft.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


