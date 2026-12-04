import html
import os
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import HTTPException
from fastapi.responses import FileResponse
from nicegui import app, ui
from sqlmodel import Session, select

import models
import pdf_gen
import services
from models import (
    AuditLog,
    Customer,
    DEFAULT_COMPANY_NAME,
    JobOrder,
    MaterialOrder,
    PajakPPh21,
    PurchaseOrderSupplier,
    SalesQuotation,
    Supplier,
    User,
    VALID_KAS_JENIS,
    VALID_KAS_KATEGORI,
    VALID_KAS_METODE,
    VALID_PPH21_CATEGORIES,
    VALID_PPIC_STAGES,
    VALID_ROLES,
    VALID_SUPPLIER_DELIVERY_STATUS,
    get_storage_secret,
    init_database,
)

init_database()


# --- Endpoint Logo Perusahaan (untuk Halaman Login, Header & Preview Profil) ---
@app.get("/company-logo")
async def serve_company_logo():
    profile = services.get_company_profile()
    logo_path = models.resolve_company_logo_path(profile)
    if not logo_path or not logo_path.is_file():
        raise HTTPException(status_code=404, detail="Logo perusahaan tidak ditemukan")
    return FileResponse(logo_path, headers={"Cache-Control": "no-cache"})


# --- Endpoint Background Halaman Login ---
@app.get("/login-bg")
async def serve_login_bg():
    bg_path = models.resolve_asset_path(models.DEFAULT_LOGIN_BG_ASSET)
    if not bg_path.is_file():
        raise HTTPException(status_code=404, detail="Background halaman login tidak ditemukan")
    return FileResponse(bg_path, headers={"Cache-Control": "no-cache"})


# --- Endpoint Asset Penawaran Harga PT. MANNA (Kop, Footer Merah & TTD/Stempel) ---
@app.get("/quotation-asset/{kind}")
async def serve_quotation_asset(kind: str):
    asset_map = {
        "header": models.DEFAULT_QUOTATION_HEADER_ASSET,
        "footer": models.DEFAULT_QUOTATION_FOOTER_ASSET,
        "signature": models.DEFAULT_QUOTATION_SIG_ASSET,
    }
    filename = asset_map.get(kind)
    if not filename:
        raise HTTPException(status_code=404, detail="Asset penawaran tidak ditemukan")
    asset_path = models.resolve_asset_path(filename)
    if not asset_path.is_file():
        raise HTTPException(status_code=404, detail="File asset penawaran tidak ditemukan")
    return FileResponse(asset_path, headers={"Cache-Control": "no-cache"})


# --- Endpoint Aman untuk Gambar Kerja (Wajib Login & Bebas Path Traversal) ---
@app.get("/uploads/{filename}")
async def serve_upload(filename: str):
    if not app.storage.user.get("auth"):
        raise HTTPException(status_code=401, detail="Unauthorized")

    clean_name = os.path.basename(filename)
    if not clean_name or clean_name != filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Nama file tidak valid")

    upload_root = Path(models.UPLOAD_DIR).resolve()
    target = (upload_root / clean_name).resolve()
    if not target.is_relative_to(upload_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="File tidak ditemukan")

    return FileResponse(target)


def _download_filename(prefix: str, doc_no: str, ext: str = "pdf") -> str:
    safe_no = services.sanitize_filename_stem(doc_no)
    return f"{prefix}_{safe_no}.{ext}"


def _open_image_dialog(url: str, title: str) -> None:
    with ui.dialog() as dlg, ui.card().classes("p-4 w-full max-w-3xl"):
        with ui.row().classes("w-full justify-between items-center mb-2"):
            ui.label(f"Gambar Kerja: {title}").classes("font-bold text-base")
            ui.button(icon="close", on_click=dlg.close).props("flat round dense")
        ui.image(url).classes("w-full max-h-[70vh] object-contain rounded border")
        with ui.row().classes("w-full justify-end gap-2 mt-3"):
            ui.button(
                "Buka di Tab Baru",
                icon="open_in_new",
                on_click=lambda: ui.navigate.to(url, new_tab=True),
            ).props("flat color=primary")
            ui.button("Tutup", on_click=dlg.close).props("color=slate")
    dlg.open()


def _open_change_password_dialog(user: dict) -> None:
    with ui.dialog() as dlg, ui.card().classes("p-6 w-96"):
        ui.label("Ganti Password").classes("text-lg font-bold mb-3")
        old_p = ui.input("Password Lama", password=True, password_toggle_button=True).classes("w-full").props("outlined dense")
        new_p = ui.input("Password Baru (min. 4 karakter)", password=True, password_toggle_button=True).classes("w-full mt-2").props("outlined dense")
        conf_p = ui.input("Konfirmasi Password Baru", password=True, password_toggle_button=True).classes("w-full mt-2").props("outlined dense")

        def submit_pwd():
            if new_p.value != conf_p.value:
                ui.notify("Konfirmasi password baru tidak cocok!", type="warning")
                return
            ok, msg = services.ganti_password(user, old_p.value or "", new_p.value or "")
            ui.notify(msg, type="positive" if ok else "negative")
            if ok:
                dlg.close()

        with ui.row().classes("w-full justify-end gap-2 mt-4"):
            ui.button("Batal", on_click=dlg.close).props("flat")
            ui.button("Simpan", on_click=submit_pwd).props("color=primary")
    dlg.open()


# --- HALAMAN LOGIN ---
@ui.page("/login")
def login_page():
    if app.storage.user.get("auth"):
        ui.navigate.to("/")
        return

    def handle_login():
        user = services.login_user(u_in.value or "", p_in.value or "")
        if user:
            app.storage.user.clear()
            app.storage.user.update({"auth": True, **user})
            ui.navigate.to("/")
        else:
            ui.notify("Username atau Password salah!", type="negative")

    company = services.get_company_profile()
    ui.query(".nicegui-content").classes("p-0 m-0")
    ambient_bg_style = (
        "position: fixed; inset: 0; z-index: 0; "
        "background-color: #a83308; "
        "background-image: linear-gradient(rgba(15, 23, 42, 0.35), rgba(15, 23, 42, 0.50)), url('/login-bg'); "
        "background-size: cover; background-position: center; background-repeat: no-repeat; "
        "filter: blur(16px); transform: scale(1.08);"
    )
    ui.element("div").style(ambient_bg_style)

    with ui.element("div").classes(
        "relative z-10 w-full min-h-screen flex items-center justify-center p-4 md:p-8"
    ):
        with ui.element("div").classes(
            "w-full max-w-6xl flex flex-col lg:flex-row items-center justify-center gap-6"
        ):
            # Panel gambar background penuh (utuh 100%, tidak terpotong / tidak zoom berlebihan)
            with ui.element("div").classes("w-full lg:flex-1 flex items-center justify-center"):
                ui.element("img").props('src="/login-bg" alt="PT MANNA Background"').classes(
                    "w-full max-w-2xl max-h-[84vh] object-contain rounded-2xl shadow-2xl border-2 border-white/30"
                )

            # Kartu form login di sisi kanan (tetap bersih & kontras)
            with ui.card().classes(
                "w-full max-w-sm shrink-0 p-7 shadow-2xl rounded-2xl bg-white/95 backdrop-blur-md border border-white/60"
            ):
                ui.image("/company-logo").classes("w-24 h-24 self-center object-contain")
                ui.label(company.nama_perusahaan).classes("text-base font-bold text-center w-full mt-2 text-slate-800")
                ui.label("MANNA-ERP MANUFAKTUR").classes("text-sm font-semibold text-blue-700 text-center w-full")
                ui.label("Management Order, Pajak & Produksi").classes("text-xs text-gray-500 text-center w-full mb-4")
                u_in = ui.input("Username").classes("w-full").props("outlined dense autofocus")
                p_in = ui.input(
                    "Password",
                    password=True,
                    password_toggle_button=True,
                ).classes("w-full mt-2").props("outlined dense")
                u_in.on("keydown.enter", handle_login)
                p_in.on("keydown.enter", handle_login)
                ui.button("MASUK SISTEM", on_click=handle_login).classes("w-full mt-6 bg-blue-600 text-white font-bold")
            ui.label("By Anjar.s").classes("text-xs text-gray-500 text-center w-full mb-4")

# --- APLIKASI UTAMA ---
@ui.page("/")
def main_app():
    if not app.storage.user.get("auth"):
        ui.navigate.to("/login")
        return

    user = dict(app.storage.user)
    role = user.get("role", "")
    company = services.get_company_profile()

    drawer_ref: dict = {}

    with ui.header().classes("bg-slate-900 text-white items-center justify-between px-3 sm:px-6 gap-2"):
        with ui.row().classes("items-center gap-2 sm:gap-3 min-w-0 flex-nowrap"):
            ui.button(
                icon="menu",
                on_click=lambda: drawer_ref["el"].toggle() if "el" in drawer_ref else None,
            ).props("flat dense round color=white").tooltip("Buka / Tutup Menu")
            ui.image("/company-logo").classes("w-8 h-8 sm:w-9 sm:h-9 rounded-full bg-white p-0.5 object-contain shrink-0")
            ui.label(company.nama_perusahaan).classes(
                "font-bold text-sm sm:text-base truncate max-w-[150px] sm:max-w-xs md:max-w-md lg:max-w-none"
            )
        with ui.row().classes("items-center gap-1.5 sm:gap-3 shrink-0 flex-nowrap"):
            ui.badge(role.upper(), color="blue")
            ui.label(user.get("nama", user.get("username", ""))).classes("text-sm hidden md:inline truncate max-w-[180px]")
            ui.button(
                "Password",
                icon="key",
                on_click=lambda: _open_change_password_dialog(user),
            ).props("flat color=white size=sm dense")
            ui.button(
                "Logout",
                icon="logout",
                on_click=lambda: (app.storage.user.clear(), ui.navigate.to("/login")),
            ).props("flat color=white size=sm dense")

    content_area = ui.column().classes("p-3 sm:p-5 lg:p-6 w-full max-w-7xl mx-auto")

    page_permissions = {
        "dashboard": ("owner", "sales", "pajak", "ppic"),
        "master_klien": ("owner", "sales", "pajak"),
        "master_supplier": ("owner", "sales", "pajak"),
        "pajak_penawaran": ("owner", "pajak"),
        "input_po_masuk": ("owner", "pajak"),
        "akuntansi_global": ("owner", "pajak"),
        "order_material": ("owner", "sales", "ppic"),
        "po_supplier": ("owner", "sales"),
        "rekap_piutang": ("owner", "sales"),
        "surat_jalan_invoice": ("owner", "sales"),
        "kas_harian": ("owner", "sales"),
        "ppic_schedule": ("owner", "ppic"),
        "owner_report": ("owner",),
    }

    def render_page(page_name: str):
        allowed = page_permissions.get(page_name, ())
        if role not in allowed:
            ui.notify("Akses ditolak untuk modul ini.", type="negative")
            page_name = "dashboard"

        content_area.clear()
        with content_area:
            if page_name == "dashboard":
                tampil_dashboard(role, user, render_page)
            elif page_name == "master_klien":
                tampil_modul_klien(user, render_page)
            elif page_name == "master_supplier":
                tampil_modul_supplier(user, render_page)
            elif page_name == "pajak_penawaran":
                tampil_modul_pajak(user, render_page)
            elif page_name == "input_po_masuk":
                tampil_modul_input_po(user, render_page)
            elif page_name == "akuntansi_global":
                tampil_modul_akuntansi_global(user, render_page)
            elif page_name == "order_material":
                tampil_modul_order_material(user, render_page)
            elif page_name == "po_supplier":
                tampil_modul_po_supplier(user, render_page)
            elif page_name == "rekap_piutang":
                tampil_modul_rekap_piutang(user, render_page)
            elif page_name == "surat_jalan_invoice":
                tampil_modul_surat_jalan_invoice(user, render_page)
            elif page_name == "kas_harian":
                tampil_modul_kas_harian(user, render_page)
            elif page_name == "ppic_schedule":
                tampil_modul_ppic(user, render_page)
            elif page_name == "owner_report":
                tampil_modul_owner(user, render_page)

    with ui.left_drawer(value=True).props("bordered breakpoint=1024").classes("bg-slate-50 p-4") as drawer:
        drawer_ref["el"] = drawer
        ui.label("MODUL ERP").classes("text-xs font-bold text-gray-400 mb-2")
        ui.button(
            "Dashboard Utama",
            icon="dashboard",
            on_click=lambda: render_page("dashboard"),
        ).props("flat align=left").classes("w-full")
        if role in ("owner", "sales", "pajak"):
            ui.button(
                "Master Klien",
                icon="business",
                on_click=lambda: render_page("master_klien"),
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Master Supplier",
                icon="store",
                on_click=lambda: render_page("master_supplier"),
            ).props("flat align=left").classes("w-full")
        if role in ("owner", "pajak"):
            ui.button(
                "Penawaran & Pajak",
                icon="request_quote",
                on_click=lambda: render_page("pajak_penawaran"),
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Input PO Masuk",
                icon="post_add",
                on_click=lambda: render_page("input_po_masuk"),
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Akuntansi Global",
                icon="account_balance",
                on_click=lambda: render_page("akuntansi_global"),
            ).props("flat align=left").classes("w-full")
        if role in ("owner", "sales", "ppic"):
            ui.button(
                "Form Order Material",
                icon="inventory_2",
                on_click=lambda: render_page("order_material"),
            ).props("flat align=left").classes("w-full")
        if role in ("owner", "sales"):
            ui.button(
                "PO Supplier",
                icon="shopping_cart",
                on_click=lambda: render_page("po_supplier"),
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Rekap Piutang",
                icon="summarize",
                on_click=lambda: render_page("rekap_piutang"),
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Surat Jalan & Invoice",
                icon="local_shipping",
                on_click=lambda: render_page("surat_jalan_invoice"),
            ).props("flat align=left").classes("w-full")
            ui.button(
                "Kas Harian",
                icon="account_balance_wallet",
                on_click=lambda: render_page("kas_harian"),
            ).props("flat align=left").classes("w-full")
        if role in ("owner", "ppic"):
            ui.button(
                "Schedule PPIC & Gambar",
                icon="engineering",
                on_click=lambda: render_page("ppic_schedule"),
            ).props("flat align=left").classes("w-full")
        if role == "owner":
            ui.button(
                "Laba/Rugi & Audit Log",
                icon="analytics",
                on_click=lambda: render_page("owner_report"),
            ).props("flat align=left color=green").classes("w-full")

    render_page("dashboard")


# --- 1. DASHBOARD ---
def _sapaan_waktu_id() -> tuple[str, str]:
    """Kembalikan sapaan waktu Indonesia dan ikon Material yang sesuai."""
    jam = datetime.now().hour
    if 4 <= jam < 11:
        return "Selamat Pagi", "wb_sunny"
    if 11 <= jam < 15:
        return "Selamat Siang", "light_mode"
    if 15 <= jam < 18:
        return "Selamat Sore", "wb_twilight"
    return "Selamat Malam", "nights_stay"


def _tanggal_lengkap_id(tgl: date) -> str:
    hari_id = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
    bulan_id = (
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
    return f"{hari_id[tgl.weekday()]}, {tgl.day:02d} {bulan_id[tgl.month]} {tgl.year}"


def tampil_dashboard(role: str, user: dict, refresh_fn=None):
    today = date.today()
    sapaan, ikon_waktu = _sapaan_waktu_id()

    with ui.card().classes(
        "w-full p-4 sm:p-5 mb-4 rounded-xl shadow-md border-0 text-white"
    ).style("background: linear-gradient(135deg, #1e293b 0%, #15803d 55%, #0f172a 100%);"):
        with ui.column().classes("w-full gap-1"):
            with ui.row().classes("items-center gap-2 flex-wrap"):
                ui.icon(ikon_waktu).classes("text-amber-300 text-lg shrink-0")
                ui.label(f"{sapaan} • {_tanggal_lengkap_id(today)}").classes(
                    "text-xs font-semibold uppercase tracking-wider text-emerald-100"
                )
            ui.label(f"Selamat Datang, {user['nama']}!").classes(
                "text-xl sm:text-2xl font-extrabold tracking-tight text-white break-words"
            )
            ui.label(
                "Selamat bekerja! Semoga hari Anda lancar, produktif, dan penuh semangat."
            ).classes("text-xs sm:text-sm text-emerald-50")

    with Session(models.engine) as session:
        all_po = session.exec(select(JobOrder)).all()
        open_sq = session.exec(select(SalesQuotation).where(SalesQuotation.status == "Open")).all()

    aktif = [p for p in all_po if p.open_qty > 0]
    selesai = [p for p in all_po if p.open_qty == 0]
    overdue = [p for p in aktif if p.deadline < today]
    total_omzet = sum(p.total_nilai_po for p in all_po)
    total_dp = sum(p.dp_masuk for p in all_po)
    total_hpp = sum(p.hpp_aktual for p in all_po)

    def _kpi_card(title: str, value: str, border_cls: str, icon_name: str, icon_cls: str, val_cls: str = "text-slate-900"):
        with ui.card().classes(
            f"w-full p-4 rounded-xl shadow-sm hover:shadow-md transition-shadow border-l-4 {border_cls}"
        ):
            with ui.row().classes("w-full items-start justify-between gap-2 flex-nowrap"):
                with ui.column().classes("gap-1 min-w-0 flex-1"):
                    ui.label(title).classes("text-xs font-medium text-gray-500 leading-snug")
                    ui.label(value).classes(f"text-xl sm:text-2xl font-bold break-words {val_cls}")
                ui.icon(icon_name).classes(f"text-2xl shrink-0 {icon_cls}")

    with ui.element("div").classes("w-full grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4"):
        _kpi_card("PO / Schedule Aktif", f"{len(aktif)} Order", "border-blue-600", "pending_actions", "text-blue-600")
        _kpi_card("PO Selesai Kirim", f"{len(selesai)} Order", "border-emerald-500", "check_circle", "text-emerald-500")
        _kpi_card(
            "Melewati Deadline",
            f"{len(overdue)} Order",
            "border-rose-500",
            "warning_amber",
            "text-rose-500",
            "text-rose-600" if overdue else "text-slate-900",
        )

        # Data harga/omzet & penawaran hanya untuk non-PPIC
        if role in ("owner", "sales", "pajak"):
            _kpi_card("Penawaran Status Open", f"{len(open_sq)} Dokumen", "border-amber-500", "request_quote", "text-amber-500")
            _kpi_card("Total Nilai PO", f"Rp {total_omzet:,.0f}", "border-indigo-600", "payments", "text-indigo-600")
            _kpi_card("Total Pembayaran Masuk", f"Rp {total_dp:,.0f}", "border-cyan-600", "account_balance_wallet", "text-cyan-600")
        if role == "owner":
            laba = total_omzet - total_hpp
            color_cls = "text-emerald-700" if laba >= 0 else "text-rose-700"
            _kpi_card(
                "Laba Kotor (Omzet - HPP Aktual)",
                f"Rp {laba:,.0f}",
                "border-emerald-700",
                "trending_up",
                "text-emerald-700" if laba >= 0 else "text-rose-700",
                color_cls,
            )

    if overdue:
        with ui.card().classes("w-full mt-5 p-4 rounded-xl bg-rose-50 border border-rose-200"):
            with ui.row().classes("items-center gap-2 mb-2"):
                ui.icon("error_outline", color="red")
                ui.label("Peringatan PO Melewati Deadline").classes("font-bold text-rose-700")
            for p in overdue:
                ui.label(
                    f"- {p.no_po} | {p.nama_klien} | {p.deskripsi_jasa} "
                    f"(Deadline: {p.deadline.strftime('%d-%m-%Y')}, Sisa: {p.open_qty}/{p.qty_order}, Tahap: {p.stage_ppic})"
                ).classes("text-xs sm:text-sm text-rose-800 break-words")

    if role == "owner":
        lan_urls = services.get_lan_urls()
        with ui.card().classes("w-full mt-5 p-4 rounded-xl bg-blue-50 border border-blue-200"):
            with ui.row().classes("items-center gap-2 mb-1 flex-wrap"):
                ui.icon("lan", color="primary")
                ui.label("Alamat Akses LAN (Untuk Komputer Staf 1, Staf 2 & PPIC)").classes(
                    "font-bold text-sm sm:text-base text-blue-900"
                )
            ui.label(
                "Buka alamat di bawah ini dari browser Chrome/Edge pada komputer Staf 1, Staf 2, atau PPIC "
                "dalam jaringan Wi-Fi / LAN yang sama:"
            ).classes("text-xs text-slate-700 mb-2")
            for url in lan_urls:
                with ui.row().classes("items-center gap-2 mb-1 flex-wrap"):
                    ui.label(url).classes(
                        "font-mono text-xs sm:text-sm font-bold text-blue-800 bg-white px-3 py-1 rounded border break-all"
                    )
                    ui.button(
                        "Salin Link",
                        icon="content_copy",
                        on_click=lambda u=url: (
                            ui.clipboard.write(u),
                            ui.notify(f"Alamat {u} disalin ke clipboard!", type="positive"),
                        ),
                    ).props("size=xs flat color=primary")
            ui.label(
                "Jika komputer staf belum bisa membuka link di atas, jalankan 'buka_firewall_lan.bat' "
                "(Klik Kanan -> Run as Administrator) 1x di Komputer Induk."
            ).classes("text-[11px] text-slate-600 mt-1")


# --- 2. MASTER KLIEN (CUSTOMER) ---
def tampil_modul_klien(user: dict, refresh_fn):
    ui.label("Master Business Partner (Data Klien)").classes("text-xl font-bold mb-4")

    with ui.expansion("Tambah Klien Baru", icon="person_add").classes("w-full bg-white shadow mb-4"):
        with ui.row().classes("w-full gap-2 flex-wrap"):
            kode_in = ui.input("Kode Klien (mis. CL-001)").classes("w-48").props("outlined dense")
            nama_in = ui.input("Nama Perusahaan").classes("w-72").props("outlined dense")
            npwp_in = ui.input("NPWP").classes("w-56").props("outlined dense")
            telp_in = ui.input("Telepon").classes("w-48").props("outlined dense")
        alamat_in = ui.input("Alamat Lengkap").classes("w-full mt-2").props("outlined dense")

        def simpan_klien():
            cust, msg = services.buat_customer(
                user,
                {
                    "kode_klien": kode_in.value or "",
                    "nama_perusahaan": nama_in.value or "",
                    "npwp": npwp_in.value or "",
                    "alamat": alamat_in.value or "",
                    "telepon": telp_in.value or "",
                },
            )
            ui.notify(msg, type="positive" if cust else "negative")
            if cust:
                refresh_fn("master_klien")

        ui.button("Simpan Klien", icon="save", on_click=simpan_klien).classes("mt-3 bg-blue-600 text-white")

    customers = services.daftar_customer()
    columns = [
        {"name": "kode_klien", "label": "Kode", "field": "kode_klien", "sortable": True, "align": "left"},
        {"name": "nama_perusahaan", "label": "Nama Perusahaan", "field": "nama_perusahaan", "sortable": True, "align": "left"},
        {"name": "npwp", "label": "NPWP", "field": "npwp", "align": "left"},
        {"name": "telepon", "label": "Telepon", "field": "telepon", "align": "left"},
        {"name": "alamat", "label": "Alamat", "field": "alamat", "align": "left"},
    ]
    rows = [
        {
            "id": c.id,
            "kode_klien": c.kode_klien,
            "nama_perusahaan": c.nama_perusahaan,
            "npwp": c.npwp or "-",
            "telepon": c.telepon or "-",
            "alamat": c.alamat or "-",
        }
        for c in customers
    ]
    search_c = ui.input("Cari Klien...").classes("w-72 mb-2").props("outlined dense clearable")
    tbl_c = ui.table(columns=columns, rows=rows, row_key="id", pagination=10).classes("w-full")
    search_c.bind_value_to(tbl_c, "filter")

    if customers:
        ui.label("Edit / Kelola Data Klien").classes("font-bold mt-4 mb-2 text-sm text-gray-700")
        for c in customers:
            with ui.row().classes("w-full items-center justify-between bg-white border rounded px-3 py-2 mb-1 flex-wrap gap-2"):
                with ui.column().classes("gap-0 min-w-0 flex-1"):
                    ui.label(f"{c.kode_klien} — {c.nama_perusahaan}").classes("text-sm font-semibold")
                    sub_info = " | ".join(p for p in (c.telepon, c.npwp, c.alamat) if p)
                    if sub_info:
                        ui.label(sub_info).classes("text-xs text-slate-500 break-words")
                with ui.row().classes("gap-2 shrink-0"):

                    def open_edit_klien(cust_item=c):
                        with ui.dialog() as edlg, ui.card().classes("p-5 w-[560px] max-w-[95vw]"):
                            ui.label(f"Edit Klien — {cust_item.kode_klien}").classes("font-bold text-base mb-2")
                            with ui.row().classes("w-full gap-2 flex-wrap"):
                                e_kode = ui.input("Kode Klien", value=cust_item.kode_klien).classes("w-40").props("outlined dense")
                                e_nama = ui.input("Nama Perusahaan", value=cust_item.nama_perusahaan).classes("flex-1 min-w-[200px]").props("outlined dense")
                            with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                                e_npwp = ui.input("NPWP", value=cust_item.npwp).classes("w-52").props("outlined dense")
                                e_telp = ui.input("Telepon", value=cust_item.telepon).classes("w-48").props("outlined dense")
                            e_alamat = ui.textarea("Alamat Lengkap", value=cust_item.alamat).classes("w-full mt-2").props("outlined dense rows=2")

                            def do_save_klien():
                                upd, msg = services.edit_customer(
                                    user,
                                    cust_item.id,
                                    {
                                        "kode_klien": e_kode.value or "",
                                        "nama_perusahaan": e_nama.value or "",
                                        "npwp": e_npwp.value or "",
                                        "telepon": e_telp.value or "",
                                        "alamat": e_alamat.value or "",
                                    },
                                )
                                ui.notify(msg, type="positive" if upd else "negative")
                                if upd:
                                    edlg.close()
                                    refresh_fn("master_klien")

                            with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                ui.button("Batal", on_click=edlg.close).props("flat")
                                ui.button("Simpan", icon="save", on_click=do_save_klien).props("color=primary")
                        edlg.open()

                    ui.button("Edit", icon="edit", on_click=open_edit_klien).props("size=xs outline color=primary")

                    if user.get("role") == "owner":

                        def confirm_del_klien(cust_item=c):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label(f"Hapus klien '{cust_item.nama_perusahaan}'?").classes("font-bold")
                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")

                                    def do_del():
                                        ok, msg = services.hapus_customer(user, cust_item.id)
                                        ui.notify(msg, type="positive" if ok else "negative")
                                        dlg.close()
                                        if ok:
                                            refresh_fn("master_klien")

                                    ui.button("Hapus", color="red", on_click=do_del)
                            dlg.open()

                        ui.button("Hapus", icon="delete", color="red", on_click=confirm_del_klien).props("size=xs flat")


# --- 2B. MASTER SUPPLIER ---
def tampil_modul_supplier(user: dict, refresh_fn):
    ui.label("Master Supplier (Data Alamat & Kontak Supplier)").classes("text-xl font-bold")
    ui.label(
        "Simpan data alamat & kontak supplier di sini agar otomatis terisi saat membuat PO Supplier dan mencetak Surat Jalan."
    ).classes("text-xs text-gray-500 mb-4")

    with ui.expansion("Tambah Supplier Baru", icon="add_business", value=True).classes("w-full bg-white shadow mb-4"):
        with ui.row().classes("w-full gap-2 flex-wrap"):
            kode_in = ui.input("Kode Supplier (mis. SUP-001)").classes("w-48").props("outlined dense")
            nama_in = ui.input("Nama Supplier").classes("w-72").props("outlined dense")
            pic_in = ui.input("PIC / Kontak Person").classes("w-52").props("outlined dense")
            telp_in = ui.input("Telepon / WA").classes("w-44").props("outlined dense")
            npwp_in = ui.input("NPWP (Opsional)").classes("w-52").props("outlined dense")
        alamat_in = ui.textarea("Alamat Lengkap Supplier").classes("w-full mt-2").props("outlined dense rows=2")

        def simpan_supplier():
            sup, msg = services.buat_supplier(
                user,
                {
                    "kode_supplier": kode_in.value or "",
                    "nama_supplier": nama_in.value or "",
                    "pic": pic_in.value or "",
                    "telepon": telp_in.value or "",
                    "npwp": npwp_in.value or "",
                    "alamat": alamat_in.value or "",
                },
            )
            ui.notify(msg, type="positive" if sup else "negative")
            if sup:
                refresh_fn("master_supplier")

        ui.button("Simpan Supplier", icon="save", on_click=simpan_supplier).classes("mt-3 bg-blue-600 text-white")

    suppliers = services.daftar_supplier()
    columns = [
        {"name": "kode_supplier", "label": "Kode", "field": "kode_supplier", "sortable": True, "align": "left"},
        {"name": "nama_supplier", "label": "Nama Supplier", "field": "nama_supplier", "sortable": True, "align": "left"},
        {"name": "pic", "label": "PIC", "field": "pic", "align": "left"},
        {"name": "telepon", "label": "Telepon", "field": "telepon", "align": "left"},
        {"name": "npwp", "label": "NPWP", "field": "npwp", "align": "left"},
        {"name": "alamat", "label": "Alamat", "field": "alamat", "align": "left"},
    ]
    rows = [
        {
            "id": s.id,
            "kode_supplier": s.kode_supplier,
            "nama_supplier": s.nama_supplier,
            "pic": s.pic or "-",
            "telepon": s.telepon or "-",
            "npwp": s.npwp or "-",
            "alamat": s.alamat or "-",
        }
        for s in suppliers
    ]
    search_s = ui.input("Cari Supplier / Alamat...").classes("w-72 mb-2").props("outlined dense clearable")
    tbl_s = ui.table(columns=columns, rows=rows, row_key="id", pagination=10).classes("w-full")
    search_s.bind_value_to(tbl_s, "filter")

    if suppliers:
        ui.label("Edit / Kelola Data Supplier").classes("font-bold mt-4 mb-2 text-sm text-gray-700")
        for s in suppliers:
            with ui.row().classes("w-full items-center justify-between bg-white border rounded px-3 py-2 mb-1 flex-wrap gap-2"):
                with ui.column().classes("gap-0 min-w-0 flex-1"):
                    ui.label(f"{s.kode_supplier} — {s.nama_supplier}").classes("text-sm font-semibold")
                    sub_info = " | ".join(p for p in (s.pic, s.telepon, s.alamat) if p)
                    if sub_info:
                        ui.label(sub_info).classes("text-xs text-slate-500 break-words")
                with ui.row().classes("gap-2 shrink-0"):

                    def open_edit_sup(sup_item=s):
                        with ui.dialog() as edlg, ui.card().classes("p-5 w-[560px] max-w-[95vw]"):
                            ui.label(f"Edit Supplier — {sup_item.kode_supplier}").classes("font-bold text-base mb-2")
                            with ui.row().classes("w-full gap-2 flex-wrap"):
                                e_kode = ui.input("Kode Supplier", value=sup_item.kode_supplier).classes("w-40").props("outlined dense")
                                e_nama = ui.input("Nama Supplier", value=sup_item.nama_supplier).classes("flex-1 min-w-[200px]").props("outlined dense")
                            with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                                e_pic = ui.input("PIC / Kontak", value=sup_item.pic).classes("w-44").props("outlined dense")
                                e_telp = ui.input("Telepon / WA", value=sup_item.telepon).classes("w-44").props("outlined dense")
                                e_npwp = ui.input("NPWP", value=sup_item.npwp).classes("w-44").props("outlined dense")
                            e_alamat = ui.textarea("Alamat Lengkap", value=sup_item.alamat).classes("w-full mt-2").props("outlined dense rows=2")

                            def do_save_sup():
                                upd, msg = services.edit_supplier(
                                    user,
                                    sup_item.id,
                                    {
                                        "kode_supplier": e_kode.value or "",
                                        "nama_supplier": e_nama.value or "",
                                        "pic": e_pic.value or "",
                                        "telepon": e_telp.value or "",
                                        "npwp": e_npwp.value or "",
                                        "alamat": e_alamat.value or "",
                                    },
                                )
                                ui.notify(msg, type="positive" if upd else "negative")
                                if upd:
                                    edlg.close()
                                    refresh_fn("master_supplier")

                            with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                ui.button("Batal", on_click=edlg.close).props("flat")
                                ui.button("Simpan", icon="save", on_click=do_save_sup).props("color=primary")
                        edlg.open()

                    ui.button("Edit", icon="edit", on_click=open_edit_sup).props("size=xs outline color=primary")

                    if user.get("role") == "owner":

                        def confirm_del_sup(sup_item=s):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label(f"Hapus supplier '{sup_item.nama_supplier}'?").classes("font-bold")
                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")

                                    def do_del():
                                        ok, msg = services.hapus_supplier(user, sup_item.id)
                                        ui.notify(msg, type="positive" if ok else "negative")
                                        dlg.close()
                                        if ok:
                                            refresh_fn("master_supplier")

                                    ui.button("Hapus", color="red", on_click=do_del)
                            dlg.open()

                        ui.button("Hapus", icon="delete", color="red", on_click=confirm_del_sup).props("size=xs flat")


# --- 3. MODUL PAJAK & PENAWARAN ---
def _sq_to_payload(sq) -> dict:
    """Konversi objek SalesQuotation ORM menjadi dict payload seragam untuk Preview / Edit / PDF / Excel."""
    if isinstance(sq, dict):
        return sq
    return {
        "no_penawaran": sq.no_penawaran,
        "no_pr": getattr(sq, "no_pr", "") or "",
        "tanggal": sq.tanggal,
        "kota": getattr(sq, "kota", "Bekasi") or "Bekasi",
        "nama_klien": sq.nama_klien,
        "alamat_klien": getattr(sq, "alamat_klien", "") or services.cari_alamat_klien(sq.nama_klien),
        "pic_klien": getattr(sq, "pic_klien", "") or "",
        "departemen_klien": getattr(sq, "departemen_klien", "") or "",
        "items": services.get_quotation_items(sq),
        "ppn_persen": sq.ppn_persen,
        "pph23_persen": sq.pph23_persen,
        "perkiraan_penyerahan": getattr(sq, "perkiraan_penyerahan", "30 Hari setelah terima PO")
        or "30 Hari setelah terima PO",
        "masa_berlaku": getattr(sq, "masa_berlaku", "1 Minggu dari penawaran") or "1 Minggu dari penawaran",
        "syarat_pembayaran": getattr(sq, "syarat_pembayaran", "30 Hari") or "30 Hari",
        "catatan_pajak": getattr(sq, "catatan_pajak", "Harga belum termasuk PPN 11%") or "",
        "nama_penandatangan": getattr(sq, "nama_penandatangan", "Yohanes Susanto") or "Yohanes Susanto",
        "tampilkan_ttd": bool(getattr(sq, "tampilkan_ttd", True)),
        "show_item_number": bool(getattr(sq, "show_item_number", True)),
        "show_no_cs": bool(getattr(sq, "show_no_cs", True)),
        "show_drawing_no": bool(getattr(sq, "show_drawing_no", True)),
        "show_material": bool(getattr(sq, "show_material", True)),
        "show_type_of_work": bool(getattr(sq, "show_type_of_work", True)),
    }


def _build_quotation_preview_html(payload: dict) -> str:
    """Render HTML Preview Surat Penawaran A4 persis format PDF PT. MANNA Engineering Teknik Indonesia."""
    esc = html.escape
    no_penawaran = esc(str(payload.get("no_penawaran", "") or "-"))
    no_pr_raw = str(payload.get("no_pr", "") or "").strip()
    no_pr_html = f"<div style='font-size:13.5px;margin-top:2px;'>NO PR: {esc(no_pr_raw)}</div>" if no_pr_raw else ""
    kota = esc(str(payload.get("kota", "Bekasi") or "Bekasi"))
    tgl_str = esc(pdf_gen._fmt_date_id_long(payload.get("tanggal", date.today())))
    nama_klien = esc(str(payload.get("nama_klien", "") or "-"))
    alamat_raw = str(payload.get("alamat_klien", "") or "").strip()
    alamat_html = "<br>".join(esc(ln) for ln in alamat_raw.splitlines() if ln.strip()) if alamat_raw else ""
    pic_klien = esc(str(payload.get("pic_klien", "") or "").strip())
    departemen_klien = esc(str(payload.get("departemen_klien", "") or "").strip())
    perkiraan = esc(str(payload.get("perkiraan_penyerahan", "30 Hari setelah terima PO") or "30 Hari setelah terima PO"))
    masa_berlaku = esc(str(payload.get("masa_berlaku", "1 Minggu dari penawaran") or "1 Minggu dari penawaran"))
    syarat_bayar = esc(str(payload.get("syarat_pembayaran", "30 Hari") or "30 Hari"))
    catatan_pajak = esc(str(payload.get("catatan_pajak", "Harga belum termasuk PPN 11%") or "").strip())
    penandatangan = esc(str(payload.get("nama_penandatangan", "Yohanes Susanto") or "Yohanes Susanto"))
    tampilkan_ttd = bool(payload.get("tampilkan_ttd", True))
    show_item_number = bool(payload.get("show_item_number", True))
    show_no_cs = bool(payload.get("show_no_cs", True))
    show_drawing_no = bool(payload.get("show_drawing_no", True))
    show_material = bool(payload.get("show_material", True))
    show_type_of_work = bool(payload.get("show_type_of_work", True))

    total_cols = (
        6
        + int(show_item_number)
        + int(show_no_cs)
        + int(show_drawing_no)
        + int(show_material)
        + int(show_type_of_work)
    )

    header_cells = ["<th style='border:1px solid #000;padding:6px 4px;text-align:center;width:26px;'>NO.</th>"]
    if show_item_number:
        header_cells.append("<th style='border:1px solid #000;padding:6px 4px;text-align:center;width:82px;'>Item Number</th>")
    if show_no_cs:
        header_cells.append("<th style='border:1px solid #000;padding:6px 4px;text-align:center;width:66px;'>NO CS</th>")
    if show_drawing_no:
        header_cells.append("<th style='border:1px solid #000;padding:6px 4px;text-align:center;width:76px;'>Drawing No</th>")
    header_cells.append("<th style='border:1px solid #000;padding:6px 6px;text-align:center;'>Part Name</th>")
    if show_material:
        header_cells.append("<th style='border:1px solid #000;padding:6px 4px;text-align:center;width:68px;'>Material</th>")
    if show_type_of_work:
        header_cells.append("<th style='border:1px solid #000;padding:6px 4px;text-align:center;width:74px;'>Type of Work</th>")
    header_cells.extend(
        [
            "<th colspan='2' style='border:1px solid #000;padding:6px 4px;text-align:center;width:72px;'>QTY</th>",
            "<th style='border:1px solid #000;padding:6px 5px;text-align:center;width:72px;'>Prices</th>",
            "<th style='border:1px solid #000;padding:6px 5px;text-align:center;width:80px;'>Amount Price</th>",
        ]
    )
    header_html = "".join(header_cells)

    items = payload.get("items") or []
    rows_html = []
    grand_total = 0.0
    for idx, it in enumerate(items, start=1):
        qty_v = max(1, int(it.get("qty", 1) or 1))
        price_v = float(it.get("harga_satuan", 0.0) or 0.0)
        amt_v = round(qty_v * price_v, 2)
        grand_total += amt_v
        row_cells = [
            f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;'>{idx}</td>"
        ]
        if show_item_number:
            row_cells.append(
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;'>{esc(str(it.get('item_number', '')))}</td>"
            )
        if show_no_cs:
            row_cells.append(
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;'>{esc(str(it.get('no_cs', '')))}</td>"
            )
        if show_drawing_no:
            row_cells.append(
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;'>{esc(str(it.get('drawing_no', '')))}</td>"
            )
        row_cells.append(
            f"<td style='border:1px solid #000;padding:5px 6px;text-align:left;font-weight:bold;'>{esc(str(it.get('part_name', '')))}</td>"
        )
        if show_material:
            row_cells.append(
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;'>{esc(str(it.get('material', '')))}</td>"
            )
        if show_type_of_work:
            row_cells.append(
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;'>{esc(str(it.get('type_of_work', '')))}</td>"
            )
        row_cells.extend(
            [
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;width:30px;'>{qty_v:,}</td>",
                f"<td style='border:1px solid #000;padding:5px 4px;text-align:center;font-weight:bold;width:42px;'>{esc(str(it.get('satuan', 'UNIT') or 'UNIT'))}</td>",
                f"<td style='border:1px solid #000;padding:5px 5px;text-align:right;font-weight:bold;'>{price_v:,.0f}</td>",
                f"<td style='border:1px solid #000;padding:5px 5px;text-align:right;font-weight:bold;'>{amt_v:,.0f}</td>",
            ]
        )
        rows_html.append("<tr>" + "".join(row_cells) + "</tr>")

    if not rows_html:
        rows_html.append(
            f"<tr><td colspan='{total_cols}' style='border:1px solid #000;padding:8px;text-align:center;color:#666;'>"
            "(Belum ada item Part Name)</td></tr>"
        )

    empty_total_cells = "".join(
        "<td style='border:1px solid #000;padding:5px 4px;'>&nbsp;</td>"
        for _ in range(total_cols - 2)
    )

    kepada_block = ""
    if pic_klien:
        kepada_block += (
            "<div style='display:flex;margin-left:18px;'>"
            "<span style='min-width:62px;'>Kepada :</span>"
            f"<span>{pic_klien}</span>"
            "</div>"
        )
    if departemen_klien:
        indent = "80px" if pic_klien else "18px"
        kepada_block += f"<div style='margin-left:{indent};'>{departemen_klien}</div>"

    pajak_line = f"<div>{catatan_pajak}</div>" if catatan_pajak else ""
    sig_img_html = (
        "<img src='/quotation-asset/signature' alt='TTD & Stempel' "
        "style='position:absolute;left:12px;top:12px;width:128px;height:auto;pointer-events:none;'/>"
        if tampilkan_ttd
        else ""
    )

    return f"""
    <div style="
        background:#ffffff;
        color:#000000;
        font-family:'Times New Roman', Times, Georgia, serif;
        width:100%;
        max-width:794px;
        min-height:1060px;
        margin:0 auto;
        padding:36px 52px 32px 52px;
        box-shadow:0 4px 20px rgba(0,0,0,0.18);
        border:1px solid #d1d5db;
        display:flex;
        flex-direction:column;
        justify-content:space-between;
        box-sizing:border-box;
    ">
      <div>
        <!-- Kop Surat PT. MANNA Engineering Teknik Indonesia -->
        <div style="text-align:center;margin-bottom:18px;">
          <img src="/quotation-asset/header" alt="PT. MANNA ENGINEERING TEKNIK INDONESIA"
               style="width:94%;max-width:660px;height:auto;display:inline-block;" />
        </div>

        <!-- Tanggal -->
        <div style="font-size:14px;margin-bottom:24px;">{kota}, {tgl_str}</div>

        <!-- Blok 2 Kolom: Judul + No. Penawaran + No. PR & Tujuan Klien -->
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:24px;margin-bottom:28px;">
          <div style="width:46%;">
            <div style="font-size:14.5px;font-weight:bold;margin-bottom:28px;">PENAWARAN HARGA</div>
            <div style="font-size:13.5px;">NO: {no_penawaran}</div>
            {no_pr_html}
          </div>
          <div style="width:48%;font-size:13.5px;line-height:1.45;">
            <div style="font-weight:bold;">{nama_klien}</div>
            {f"<div>{alamat_html}</div>" if alamat_html else ""}
            {kepada_block}
          </div>
        </div>

        <!-- Salam Pembuka -->
        <div style="font-size:14.5px;line-height:1.5;margin-bottom:8px;">
          <div>Dengan hormat,</div>
          <div>Dengan ini kami mengajukan penawaran harga, dengan perincian sebagai berikut:</div>
        </div>

        <!-- Tabel Multi-Item Part Name -->
        <table style="width:100%;border-collapse:collapse;font-size:10.5px;margin-bottom:34px;">
          <thead>
            <tr>
              {header_html}
            </tr>
          </thead>
          <tbody>
            {"".join(rows_html)}
            <tr>
              {empty_total_cells}
              <td style="border:1px solid #000;padding:5px 6px;text-align:right;font-weight:bold;">TOTAL :</td>
              <td style="border:1px solid #000;padding:5px 6px;text-align:right;font-weight:bold;">{grand_total:,.0f}</td>
            </tr>
          </tbody>
        </table>

        <!-- Syarat & Penutup -->
        <div style="font-size:14.5px;line-height:1.6;margin-bottom:26px;">
          <table style="width:100%;border-collapse:collapse;font-size:14.5px;">
            <tr><td style="width:62%;padding:1px 0;">Perkiraan penyerahan barang</td><td style="padding:1px 0;">: {perkiraan}</td></tr>
            <tr><td style="padding:1px 0;">Masa berlakunya penawaran</td><td style="padding:1px 0;">: {masa_berlaku}</td></tr>
            <tr><td style="padding:1px 0;">Syarat pembayaran</td><td style="padding:1px 0;">: {syarat_bayar}</td></tr>
          </table>
          {pajak_line}
          <div>Demikian penawaran harga yang dapat kami sampaikan.</div>
          <div>Sambil menunggu kabar baik dari bapak kami ucapkan terima kasih.</div>
        </div>

        <!-- Tanda Tangan & Stempel -->
        <div style="display:flex;justify-content:flex-end;padding-right:52px;margin-bottom:28px;">
          <div style="position:relative;width:190px;min-height:142px;font-size:15px;">
            <div>Hormat kami</div>
            {sig_img_html}
            <div style="position:absolute;bottom:0;left:0;">{penandatangan}</div>
          </div>
        </div>
      </div>

      <!-- Footer Alamat Merah PT. MANNA -->
      <div style="text-align:center;margin-top:20px;">
        <img src="/quotation-asset/footer" alt="Taman Galaxi Bekasi Selatan"
             style="width:86%;max-width:590px;height:auto;display:inline-block;" />
      </div>
    </div>
    """


def _open_quotation_preview_dialog(payload: dict):
    """Buka modal Preview Surat Penawaran A4 sebelum Export PDF atau Export Excel."""
    with ui.dialog().props("maximized") as dlg, ui.card().classes("w-full h-full p-0 bg-slate-200 flex flex-col"):
        with ui.row().classes("w-full bg-slate-800 text-white px-5 py-3 items-center justify-between flex-wrap gap-2"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("visibility").classes("text-emerald-400 text-xl")
                ui.label(
                    f"Preview Penawaran Harga — {payload.get('no_penawaran') or '(Draft)'}"
                ).classes("font-bold text-base")
            with ui.row().classes("gap-2"):

                def do_export_pdf():
                    pdf_bytes = pdf_gen.generate_penawaran_pdf(payload)
                    ui.download(pdf_bytes, _download_filename("PENAWARAN", str(payload.get("no_penawaran") or "DRAFT")))
                    ui.notify("PDF Penawaran berhasil diunduh!", type="positive")

                def do_export_excel():
                    xlsx_bytes = services.export_penawaran_excel(payload)
                    ui.download(
                        xlsx_bytes,
                        _download_filename("PENAWARAN", str(payload.get("no_penawaran") or "DRAFT"), ext="xlsx"),
                    )
                    ui.notify("Excel Penawaran (.xlsx) berhasil diunduh!", type="positive")

                ui.button("Export PDF", icon="picture_as_pdf", on_click=do_export_pdf).props("color=primary")
                ui.button("Export Excel", icon="table_view", on_click=do_export_excel).props("color=positive")
                ui.button("Tutup Preview", icon="close", on_click=dlg.close).props("flat color=white")

        with ui.scroll_area().classes("w-full flex-1 p-6"):
            ui.html(_build_quotation_preview_html(payload), sanitize=False).classes("w-full")
    dlg.open()


def _create_quotation_items_editor(
    initial_items: Optional[list[dict]] = None,
    on_change=None,
    show_item_number: bool = True,
    show_no_cs: bool = True,
    show_drawing_no: bool = True,
    show_material: bool = True,
    show_type_of_work: bool = True,
) -> dict:
    """Editor multi-item khusus Penawaran Harga PT. MANNA (area kolom Part Name bisa ditambah banyak baris)."""
    rows_state: list[dict] = []
    vis_state = {
        "item_number": bool(show_item_number),
        "no_cs": bool(show_no_cs),
        "drawing_no": bool(show_drawing_no),
        "material": bool(show_material),
        "type_of_work": bool(show_type_of_work),
    }
    container = ui.column().classes("w-full gap-2")

    def notify_change():
        if on_change:
            on_change()

    def _apply_vis_to_row(r: dict):
        r["item_number"].set_visibility(vis_state["item_number"])
        r["no_cs"].set_visibility(vis_state["no_cs"])
        r["drawing_no"].set_visibility(vis_state["drawing_no"])
        r["material"].set_visibility(vis_state["material"])
        r["type_of_work"].set_visibility(vis_state["type_of_work"])

    def set_visibility(
        item_num: bool,
        no_cs: bool,
        drawing_no: bool,
        material: bool,
        type_of_work: bool,
    ):
        vis_state["item_number"] = bool(item_num)
        vis_state["no_cs"] = bool(no_cs)
        vis_state["drawing_no"] = bool(drawing_no)
        vis_state["material"] = bool(material)
        vis_state["type_of_work"] = bool(type_of_work)
        for r in rows_state:
            _apply_vis_to_row(r)
        notify_change()

    def get_items() -> list[dict]:
        result: list[dict] = []
        for r in rows_state:
            qty_val = int(r["qty"].value or 0)
            harga_val = float(r["harga"].value or 0)
            result.append(
                {
                    "item_number": (r["item_number"].value or "").strip(),
                    "no_cs": (r["no_cs"].value or "").strip(),
                    "drawing_no": (r["drawing_no"].value or "").strip(),
                    "part_name": (r["part_name"].value or "").strip(),
                    "material": (r["material"].value or "").strip(),
                    "type_of_work": (r["type_of_work"].value or "").strip(),
                    "qty": qty_val,
                    "satuan": (r["satuan"].value or "UNIT").strip() or "UNIT",
                    "harga_satuan": harga_val,
                    "subtotal": round(qty_val * harga_val, 2),
                }
            )
        return result

    def renumber_rows():
        for idx, r in enumerate(rows_state, start=1):
            r["badge"].set_text(f"#{idx}")

    def add_row(data: Optional[dict] = None):
        d = data or {}
        with container:
            card = ui.card().classes("w-full p-3 bg-slate-50 border border-slate-200 shadow-none")
            with card:
                with ui.row().classes("w-full gap-2 items-center flex-wrap"):
                    badge = ui.label(f"#{len(rows_state) + 1}").classes(
                        "text-xs font-bold text-white bg-red-600 px-2 py-1 rounded"
                    )
                    item_num_in = ui.input(
                        "Item Number",
                        value=str(d.get("item_number", "")),
                        placeholder="B0038/ENG/03/26",
                    ).classes("w-36").props("outlined dense")
                    no_cs_in = ui.input(
                        "NO CS",
                        value=str(d.get("no_cs", "")),
                        placeholder="CS 0449 C 26",
                    ).classes("w-32").props("outlined dense")
                    dwg_in = ui.input(
                        "Drawing No",
                        value=str(d.get("drawing_no", "")),
                        placeholder="DWG-001/REV-A",
                    ).classes("w-36").props("outlined dense")
                    part_in = ui.input(
                        "Part Name *",
                        value=str(d.get("part_name", "")),
                        placeholder="MACHINE AUTO BOOT INSTALL",
                    ).classes("flex-1 min-w-[200px]").props("outlined dense")
                    mat_in = ui.input(
                        "Material",
                        value=str(d.get("material", "")),
                        placeholder="SUS304 / S45C",
                    ).classes("w-32").props("outlined dense")
                    work_in = ui.input(
                        "Type of Work",
                        value=str(d.get("type_of_work", "")),
                        placeholder="ASSY PART",
                    ).classes("w-36").props("outlined dense")

                with ui.row().classes("w-full gap-2 items-center mt-2 flex-wrap"):
                    qty_in = ui.number(
                        "QTY",
                        value=int(d.get("qty", 1) or 1),
                        min=1,
                        format="%.0f",
                    ).classes("w-24").props("outlined dense")
                    sat_in = ui.input(
                        "Satuan",
                        value=str(d.get("satuan", "UNIT") or "UNIT"),
                        placeholder="UNIT / PCS / SET",
                    ).classes("w-28").props("outlined dense")
                    harga_in = ui.number(
                        "Prices (Rp)",
                        value=float(d.get("harga_satuan", 0) or 0),
                        min=0,
                    ).classes("w-44").props("outlined dense")
                    amt_lbl = ui.label("Amount Price: Rp 0").classes("text-xs font-bold text-slate-700 ml-2")

                    def update_row_amt():
                        try:
                            am = int(qty_in.value or 0) * float(harga_in.value or 0)
                            amt_lbl.set_text(f"Amount Price: Rp {am:,.0f}")
                        except (TypeError, ValueError):
                            amt_lbl.set_text("Amount Price: -")
                        notify_change()

                    qty_in.on_value_change(lambda _: update_row_amt())
                    harga_in.on_value_change(lambda _: update_row_amt())
                    for ctrl in (item_num_in, no_cs_in, dwg_in, part_in, mat_in, work_in, sat_in):
                        ctrl.on_value_change(lambda _: notify_change())

                    entry = {
                        "card": card,
                        "badge": badge,
                        "item_number": item_num_in,
                        "no_cs": no_cs_in,
                        "drawing_no": dwg_in,
                        "part_name": part_in,
                        "material": mat_in,
                        "type_of_work": work_in,
                        "qty": qty_in,
                        "satuan": sat_in,
                        "harga": harga_in,
                    }
                    rows_state.append(entry)
                    _apply_vis_to_row(entry)

                    def remove_this(e=entry):
                        if len(rows_state) <= 1:
                            ui.notify("Minimal harus ada 1 baris Part Name.", type="warning")
                            return
                        rows_state.remove(e)
                        e["card"].delete()
                        renumber_rows()
                        notify_change()

                    ui.button(icon="delete", color="red", on_click=remove_this).props(
                        "flat dense round size=sm"
                    ).tooltip("Hapus baris part ini").classes("ml-auto")

                    update_row_amt()

    def set_items(items_list: list[dict]):
        for r in list(rows_state):
            r["card"].delete()
        rows_state.clear()
        for it in (items_list or [{}]):
            add_row(it)
        renumber_rows()
        notify_change()

    ui.button("+ Tambah Part / Item", icon="add_circle", on_click=lambda: add_row()).props(
        "outline size=sm color=primary"
    ).classes("mt-2")

    set_items(initial_items or [{}])
    return {
        "get_items": get_items,
        "set_items": set_items,
        "add_row": add_row,
        "set_visibility": set_visibility,
    }


def tampil_modul_pajak(user: dict, refresh_fn):
    ui.label("Modul Administrasi Pajak & Penawaran").classes("text-xl font-bold mb-4")

    with ui.tabs().classes("w-full") as tabs:
        tab_sq = ui.tab("Penawaran Harga (Format PT. MANNA)", icon="request_quote")
        tab_pph21 = ui.tab("Pajak PPh 21", icon="receipt_long")

    with ui.tab_panels(tabs, value=tab_sq).classes("w-full bg-transparent"):
        # --- TAB 1: SALES QUOTATION (FORMAT RESMI PT. MANNA + MULTI-ITEM PART NAME + PREVIEW) ---
        with ui.tab_panel(tab_sq).classes("p-0 pt-4"):
            customers = services.daftar_customer()
            cust_by_name = {c.nama_perusahaan: c for c in customers}
            client_names = list(cust_by_name.keys())

            with ui.expansion(
                "Buat Penawaran Harga Baru (Multi-Item Part Name + Preview, Export PDF & Excel)",
                icon="add",
                value=True,
            ).classes("w-full bg-white shadow mb-4"):
                with ui.row().classes("w-full gap-2 flex-wrap"):
                    no_sq = ui.input(
                        "No. Penawaran *",
                        placeholder="Ph-MANNA/0204 - VI/2026",
                    ).classes("w-60").props("outlined dense")
                    no_pr_sq = ui.input(
                        "No. PR (di bawah NO: Ph)",
                        placeholder="PR-2026/001 (opsional)",
                    ).classes("w-52").props("outlined dense")
                    tgl_sq = ui.input(
                        "Tanggal Penawaran",
                        value=str(date.today()),
                    ).classes("w-44").props("outlined dense type=date")
                    kota_sq = ui.input("Kota", value="Bekasi").classes("w-36").props("outlined dense")

                with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                    klien = ui.input(
                        "Nama Perusahaan Klien *",
                        placeholder="PT. AKEBONO BRAKE ASTRA IND",
                    ).classes("w-72").props("outlined dense")
                    if client_names:
                        def on_pick_client(e):
                            nm = e.value or ""
                            klien.set_value(nm)
                            c_obj = cust_by_name.get(nm)
                            if c_obj and c_obj.alamat:
                                alamat_sq.set_value(c_obj.alamat)

                        ui.select(
                            options=client_names,
                            label="Pilih dari Master Klien",
                            on_change=on_pick_client,
                        ).classes("w-64").props("outlined dense clearable")
                    pic_sq = ui.input("Kepada (PIC)", placeholder="Bp. Kusnadi").classes("w-48").props("outlined dense")
                    dept_sq = ui.input("Departemen / Bagian", placeholder="Purchasing").classes("w-44").props("outlined dense")

                alamat_sq = ui.textarea(
                    "Alamat Klien (bisa 2 baris seperti surat resmi)",
                    placeholder="Jl. Pegangsaan II Blok A1 Km 1,6\nKelapa Gading Jakarta Utara",
                ).classes("w-full mt-2").props("outlined dense rows=2")

                ui.separator().classes("my-3")
                ui.label("Daftar Part / Item Penawaran (Klik '+ Tambah Part / Item' untuk menambah banyak item)").classes(
                    "font-bold text-sm text-slate-800 mb-1"
                )
                with ui.row().classes("w-full gap-4 items-center flex-wrap bg-slate-50 border border-slate-200 rounded px-3 py-1.5 mb-2"):
                    ui.label("Tampilkan / Sembunyikan Kolom Opsional (Form, Preview, PDF & Excel):").classes(
                        "text-xs font-semibold text-slate-600"
                    )
                    cb_show_item_num = ui.checkbox("Item Number", value=True).props("dense")
                    cb_show_no_cs = ui.checkbox("NO CS", value=True).props("dense")
                    cb_show_dwg = ui.checkbox("Drawing No", value=True).props("dense")
                    cb_show_mat = ui.checkbox("Material", value=True).props("dense")
                    cb_show_work = ui.checkbox("Type of Work", value=True).props("dense")

                preview_lbl = ui.label("TOTAL Penawaran: Rp 0 | Estimasi Netto (+PPN -PPh23): Rp 0").classes(
                    "text-sm font-semibold text-blue-700 mt-2"
                )
                ppn_box: dict = {}
                pph_box: dict = {}
                sq_items_editor_ref: dict = {}

                def update_sq_summary():
                    try:
                        ed = sq_items_editor_ref.get("ed")
                        items_now = ed["get_items"]() if ed else []
                        sub = sum(it["subtotal"] for it in items_now)
                        c = services.hitung_penawaran_subtotal(
                            sub,
                            float(ppn_box["el"].value or 0) if "el" in ppn_box else 11.0,
                            float(pph_box["el"].value or 0) if "el" in pph_box else 2.0,
                        )
                        preview_lbl.set_text(
                            f"Jumlah Item: {len(items_now)} | TOTAL Penawaran (Tabel PDF/Excel): Rp {c['subtotal']:,.0f} | "
                            f"+PPN: Rp {c['ppn']:,.0f} | -PPh 23: Rp {c['pph23']:,.0f} => Estimasi Netto: Rp {c['total_netto']:,.0f}"
                        )
                    except (TypeError, ValueError):
                        preview_lbl.set_text("TOTAL Penawaran: -")

                sq_items_editor = _create_quotation_items_editor(on_change=update_sq_summary)
                sq_items_editor_ref["ed"] = sq_items_editor

                def _sync_create_col_vis():
                    sq_items_editor["set_visibility"](
                        bool(cb_show_item_num.value),
                        bool(cb_show_no_cs.value),
                        bool(cb_show_dwg.value),
                        bool(cb_show_mat.value),
                        bool(cb_show_work.value),
                    )

                for _cb in (cb_show_item_num, cb_show_no_cs, cb_show_dwg, cb_show_mat, cb_show_work):
                    _cb.on_value_change(lambda _: _sync_create_col_vis())

                with ui.row().classes("w-full gap-2 mt-3 flex-wrap items-center"):
                    ppn = ui.number("PPN Catatan Internal (%)", value=11.0, min=0, max=100).classes("w-44").props("outlined dense")
                    pph23 = ui.number("PPh 23 Catatan Internal (%)", value=2.0, min=0, max=100).classes("w-48").props("outlined dense")
                    ppn_box["el"] = ppn
                    pph_box["el"] = pph23
                    ppn.on_value_change(lambda _: update_sq_summary())
                    pph23.on_value_change(lambda _: update_sq_summary())

                preview_lbl.move(target_index=-1)

                with ui.expansion("Syarat Penawaran & Tanda Tangan (Default sesuai format PT. MANNA)", icon="tune").classes(
                    "w-full bg-slate-50 border border-slate-200 mt-3"
                ):
                    with ui.row().classes("w-full gap-2 flex-wrap"):
                        penyerahan_sq = ui.input(
                            "Perkiraan penyerahan barang",
                            value="30 Hari setelah terima PO",
                        ).classes("w-64").props("outlined dense")
                        masa_sq = ui.input(
                            "Masa berlakunya penawaran",
                            value="1 Minggu dari penawaran",
                        ).classes("w-64").props("outlined dense")
                        bayar_sq = ui.input(
                            "Syarat pembayaran",
                            value="30 Hari",
                        ).classes("w-48").props("outlined dense")
                    with ui.row().classes("w-full gap-2 mt-2 flex-wrap items-center"):
                        catatan_pajak_sq = ui.input(
                            "Catatan Pajak / PPN di Surat",
                            value="Harga belum termasuk PPN 11%",
                        ).classes("w-72").props("outlined dense")
                        ttd_nama_sq = ui.input(
                            "Nama Penandatangan",
                            value="Yohanes Susanto",
                        ).classes("w-56").props("outlined dense")
                        tampilkan_ttd_sq = ui.checkbox(
                            "Sertakan Stempel MANNA CORP & TTD Yohanes Susanto",
                            value=True,
                        )

                def _collect_draft_payload() -> dict:
                    return {
                        "no_penawaran": (no_sq.value or "").strip(),
                        "no_pr": (no_pr_sq.value or "").strip(),
                        "tanggal": (tgl_sq.value or str(date.today())).strip(),
                        "kota": (kota_sq.value or "Bekasi").strip() or "Bekasi",
                        "nama_klien": (klien.value or "").strip(),
                        "alamat_klien": (alamat_sq.value or "").strip(),
                        "pic_klien": (pic_sq.value or "").strip(),
                        "departemen_klien": (dept_sq.value or "").strip(),
                        "items": sq_items_editor["get_items"](),
                        "ppn_persen": ppn.value if ppn.value is not None else 11.0,
                        "pph23_persen": pph23.value if pph23.value is not None else 2.0,
                        "perkiraan_penyerahan": (penyerahan_sq.value or "30 Hari setelah terima PO").strip(),
                        "masa_berlaku": (masa_sq.value or "1 Minggu dari penawaran").strip(),
                        "syarat_pembayaran": (bayar_sq.value or "30 Hari").strip(),
                        "catatan_pajak": (catatan_pajak_sq.value or "").strip(),
                        "nama_penandatangan": (ttd_nama_sq.value or "Yohanes Susanto").strip(),
                        "tampilkan_ttd": bool(tampilkan_ttd_sq.value),
                        "show_item_number": bool(cb_show_item_num.value),
                        "show_no_cs": bool(cb_show_no_cs.value),
                        "show_drawing_no": bool(cb_show_dwg.value),
                        "show_material": bool(cb_show_mat.value),
                        "show_type_of_work": bool(cb_show_work.value),
                    }

                def preview_draft_sq():
                    payload = _collect_draft_payload()
                    _open_quotation_preview_dialog(payload)

                def export_draft_excel():
                    payload = _collect_draft_payload()
                    xlsx_bytes = services.export_penawaran_excel(payload)
                    ui.download(
                        xlsx_bytes,
                        _download_filename("PENAWARAN", payload.get("no_penawaran") or "DRAFT", ext="xlsx"),
                    )
                    ui.notify("Excel Penawaran (.xlsx) berhasil diunduh!", type="positive")

                def simpan_sq():
                    sq, msg = services.buat_penawaran(user, _collect_draft_payload())
                    ui.notify(msg, type="positive" if sq else "negative")
                    if sq:
                        refresh_fn("pajak_penawaran")

                with ui.row().classes("gap-3 mt-4 flex-wrap"):
                    ui.button("Preview Penawaran", icon="visibility", on_click=preview_draft_sq).props(
                        "color=deep-purple outline"
                    )
                    ui.button("Export Excel", icon="table_view", on_click=export_draft_excel).props(
                        "color=positive outline"
                    )
                    ui.button("Simpan Penawaran", icon="save", on_click=simpan_sq).classes("bg-blue-600 text-white")

            with Session(models.engine) as session:
                sq_list = session.exec(select(SalesQuotation).order_by(SalesQuotation.id.desc())).all()

            columns = [
                {"name": "no_penawaran", "label": "No. Penawaran", "field": "no_penawaran", "sortable": True, "align": "left"},
                {"name": "no_pr", "label": "No. PR", "field": "no_pr", "sortable": True, "align": "left"},
                {"name": "tanggal", "label": "Tanggal", "field": "tanggal", "sortable": True, "align": "center"},
                {"name": "nama_klien", "label": "Klien", "field": "nama_klien", "sortable": True, "align": "left"},
                {"name": "jml_item", "label": "Item", "field": "jml_item", "align": "center"},
                {"name": "deskripsi_jasa", "label": "Part Name / Deskripsi", "field": "deskripsi_jasa", "align": "left"},
                {"name": "total_penawaran", "label": "Total Penawaran", "field": "total_penawaran", "align": "right"},
                {"name": "status", "label": "Status", "field": "status", "align": "center"},
            ]
            rows = []
            for s in sq_list:
                s_items = services.get_quotation_items(s)
                s_sub = sum(it["subtotal"] for it in s_items)
                rows.append(
                    {
                        "no_penawaran": s.no_penawaran,
                        "no_pr": getattr(s, "no_pr", "") or "-",
                        "tanggal": s.tanggal.strftime("%d-%m-%Y"),
                        "nama_klien": s.nama_klien,
                        "jml_item": f"{len(s_items)} item",
                        "deskripsi_jasa": s.deskripsi_jasa,
                        "total_penawaran": f"Rp {s_sub:,.0f}",
                        "status": s.status,
                    }
                )

            search_sq = ui.input("Cari Penawaran / No. PR / Klien...").classes("w-72 mb-2").props("outlined dense clearable")
            tbl_sq = ui.table(columns=columns, rows=rows, row_key="no_penawaran", pagination=10).classes("w-full mb-4")
            search_sq.bind_value_to(tbl_sq, "filter")

            if sq_list:
                ui.label("Aksi Penawaran (Preview, Edit Part, Export PDF / Excel & Status)").classes("font-bold mt-2 mb-2")
                for sq_item in sq_list:
                    sq_items_now = services.get_quotation_items(sq_item)
                    sq_sub_now = sum(it["subtotal"] for it in sq_items_now)
                    with ui.card().classes("w-full p-3 mb-2"):
                        with ui.row().classes("w-full justify-between items-center flex-wrap gap-2"):
                            with ui.column().classes("gap-0"):
                                pr_badge = f" | PR: {sq_item.no_pr}" if getattr(sq_item, "no_pr", "") else ""
                                ui.label(
                                    f"{sq_item.no_penawaran}{pr_badge} - {sq_item.nama_klien} "
                                    f"({len(sq_items_now)} item | Total Rp {sq_sub_now:,.0f}) [{sq_item.status}]"
                                ).classes("font-semibold text-sm")
                                if getattr(sq_item, "pic_klien", ""):
                                    ui.label(
                                        f"Kepada: {sq_item.pic_klien}"
                                        + (f" ({sq_item.departemen_klien})" if getattr(sq_item, "departemen_klien", "") else "")
                                    ).classes("text-xs text-slate-500")
                            with ui.row().classes("gap-2 flex-wrap"):

                                def preview_saved_sq(item=sq_item):
                                    _open_quotation_preview_dialog(_sq_to_payload(item))

                                def cetak_sq_pdf(item=sq_item):
                                    pdf_bytes = pdf_gen.generate_penawaran_pdf(item)
                                    ui.download(pdf_bytes, _download_filename("PENAWARAN", item.no_penawaran))

                                def cetak_sq_excel(item=sq_item):
                                    xlsx_bytes = services.export_penawaran_excel(item)
                                    ui.download(xlsx_bytes, _download_filename("PENAWARAN", item.no_penawaran, ext="xlsx"))

                                def edit_saved_sq(item=sq_item):
                                    pl = _sq_to_payload(item)
                                    with ui.dialog().props("maximized") as edlg, ui.card().classes("w-full h-full p-0 flex flex-col"):
                                        with ui.row().classes("w-full bg-slate-800 text-white px-5 py-3 justify-between items-center"):
                                            ui.label(f"Edit Penawaran — {item.no_penawaran}").classes("font-bold text-base")
                                            ui.button(icon="close", on_click=edlg.close).props("flat round color=white")

                                        with ui.scroll_area().classes("w-full flex-1 p-5"):
                                            with ui.row().classes("w-full gap-2 flex-wrap"):
                                                e_no = ui.input("No. Penawaran *", value=pl["no_penawaran"]).classes("w-60").props("outlined dense")
                                                e_no_pr = ui.input("No. PR (di bawah NO: Ph)", value=pl.get("no_pr", "")).classes("w-52").props("outlined dense")
                                                e_tgl = ui.input("Tanggal", value=str(pl["tanggal"])).classes("w-44").props("outlined dense type=date")
                                                e_kota = ui.input("Kota", value=pl["kota"]).classes("w-36").props("outlined dense")
                                            with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                                                e_klien = ui.input("Nama Perusahaan Klien *", value=pl["nama_klien"]).classes("w-72").props("outlined dense")
                                                e_pic = ui.input("Kepada (PIC)", value=pl["pic_klien"]).classes("w-48").props("outlined dense")
                                                e_dept = ui.input("Departemen", value=pl["departemen_klien"]).classes("w-44").props("outlined dense")
                                            e_alamat = ui.textarea("Alamat Klien", value=pl["alamat_klien"]).classes("w-full mt-2").props("outlined dense rows=2")

                                            ui.separator().classes("my-3")
                                            ui.label("Daftar Part / Item Penawaran").classes("font-bold text-sm mb-1")
                                            with ui.row().classes("w-full gap-4 items-center flex-wrap bg-slate-50 border border-slate-200 rounded px-3 py-1.5 mb-2"):
                                                ui.label("Tampilkan / Sembunyikan Kolom Opsional (Form, Preview, PDF & Excel):").classes(
                                                    "text-xs font-semibold text-slate-600"
                                                )
                                                e_show_item_num = ui.checkbox("Item Number", value=pl.get("show_item_number", True)).props("dense")
                                                e_show_no_cs = ui.checkbox("NO CS", value=pl.get("show_no_cs", True)).props("dense")
                                                e_show_dwg = ui.checkbox("Drawing No", value=pl.get("show_drawing_no", True)).props("dense")
                                                e_show_mat = ui.checkbox("Material", value=pl.get("show_material", True)).props("dense")
                                                e_show_work = ui.checkbox("Type of Work", value=pl.get("show_type_of_work", True)).props("dense")

                                            e_items_ed = _create_quotation_items_editor(
                                                initial_items=pl["items"],
                                                show_item_number=bool(pl.get("show_item_number", True)),
                                                show_no_cs=bool(pl.get("show_no_cs", True)),
                                                show_drawing_no=bool(pl.get("show_drawing_no", True)),
                                                show_material=bool(pl.get("show_material", True)),
                                                show_type_of_work=bool(pl.get("show_type_of_work", True)),
                                            )

                                            def _sync_edit_col_vis():
                                                e_items_ed["set_visibility"](
                                                    bool(e_show_item_num.value),
                                                    bool(e_show_no_cs.value),
                                                    bool(e_show_dwg.value),
                                                    bool(e_show_mat.value),
                                                    bool(e_show_work.value),
                                                )

                                            for _ecb in (e_show_item_num, e_show_no_cs, e_show_dwg, e_show_mat, e_show_work):
                                                _ecb.on_value_change(lambda _: _sync_edit_col_vis())

                                            with ui.row().classes("w-full gap-2 mt-3 flex-wrap"):
                                                e_ppn = ui.number("PPN (%)", value=pl["ppn_persen"], min=0, max=100).classes("w-36").props("outlined dense")
                                                e_pph = ui.number("PPh 23 (%)", value=pl["pph23_persen"], min=0, max=100).classes("w-36").props("outlined dense")
                                                e_serah = ui.input("Perkiraan penyerahan", value=pl["perkiraan_penyerahan"]).classes("w-60").props("outlined dense")
                                                e_masa = ui.input("Masa berlaku", value=pl["masa_berlaku"]).classes("w-56").props("outlined dense")
                                                e_bayar = ui.input("Syarat pembayaran", value=pl["syarat_pembayaran"]).classes("w-40").props("outlined dense")
                                            with ui.row().classes("w-full gap-2 mt-2 flex-wrap items-center"):
                                                e_pajak_txt = ui.input("Catatan Pajak / PPN", value=pl["catatan_pajak"]).classes("w-64").props("outlined dense")
                                                e_ttd_nama = ui.input("Nama Penandatangan", value=pl["nama_penandatangan"]).classes("w-52").props("outlined dense")
                                                e_ttd_on = ui.checkbox("Sertakan Stempel & TTD", value=pl["tampilkan_ttd"])

                                            def _collect_edit_pl():
                                                return {
                                                    "no_penawaran": (e_no.value or "").strip(),
                                                    "no_pr": (e_no_pr.value or "").strip(),
                                                    "tanggal": (e_tgl.value or str(date.today())).strip(),
                                                    "kota": (e_kota.value or "Bekasi").strip() or "Bekasi",
                                                    "nama_klien": (e_klien.value or "").strip(),
                                                    "alamat_klien": (e_alamat.value or "").strip(),
                                                    "pic_klien": (e_pic.value or "").strip(),
                                                    "departemen_klien": (e_dept.value or "").strip(),
                                                    "items": e_items_ed["get_items"](),
                                                    "ppn_persen": e_ppn.value if e_ppn.value is not None else 11.0,
                                                    "pph23_persen": e_pph.value if e_pph.value is not None else 2.0,
                                                    "perkiraan_penyerahan": (e_serah.value or "30 Hari setelah terima PO").strip(),
                                                    "masa_berlaku": (e_masa.value or "1 Minggu dari penawaran").strip(),
                                                    "syarat_pembayaran": (e_bayar.value or "30 Hari").strip(),
                                                    "catatan_pajak": (e_pajak_txt.value or "").strip(),
                                                    "nama_penandatangan": (e_ttd_nama.value or "Yohanes Susanto").strip(),
                                                    "tampilkan_ttd": bool(e_ttd_on.value),
                                                    "show_item_number": bool(e_show_item_num.value),
                                                    "show_no_cs": bool(e_show_no_cs.value),
                                                    "show_drawing_no": bool(e_show_dwg.value),
                                                    "show_material": bool(e_show_mat.value),
                                                    "show_type_of_work": bool(e_show_work.value),
                                                }

                                            def do_save_edit():
                                                updated, msg = services.update_penawaran(user, item.id, _collect_edit_pl())
                                                ui.notify(msg, type="positive" if updated else "negative")
                                                if updated:
                                                    edlg.close()
                                                    refresh_fn("pajak_penawaran")

                                            def do_edit_export_excel():
                                                epl = _collect_edit_pl()
                                                xlsx_bytes = services.export_penawaran_excel(epl)
                                                ui.download(
                                                    xlsx_bytes,
                                                    _download_filename("PENAWARAN", epl.get("no_penawaran") or item.no_penawaran, ext="xlsx"),
                                                )

                                            with ui.row().classes("gap-2 mt-4 justify-end flex-wrap"):
                                                ui.button(
                                                    "Preview",
                                                    icon="visibility",
                                                    on_click=lambda: _open_quotation_preview_dialog(_collect_edit_pl()),
                                                ).props("color=deep-purple outline")
                                                ui.button(
                                                    "Export Excel",
                                                    icon="table_view",
                                                    on_click=do_edit_export_excel,
                                                ).props("color=positive outline")
                                                ui.button("Batal", on_click=edlg.close).props("flat")
                                                ui.button("Simpan Perubahan", icon="save", on_click=do_save_edit).props("color=primary")
                                    edlg.open()

                                ui.button("Preview", icon="visibility", on_click=preview_saved_sq).props("size=sm color=deep-purple outline")
                                ui.button("Export PDF", icon="picture_as_pdf", on_click=cetak_sq_pdf).props("size=sm color=primary")
                                ui.button("Export Excel", icon="table_view", on_click=cetak_sq_excel).props("size=sm color=positive")
                                ui.button("Edit", icon="edit", on_click=edit_saved_sq).props("size=sm color=amber-8 outline")

                                if sq_item.status == "Open":

                                    def batal_sq(item=sq_item):
                                        ok, msg = services.batalkan_penawaran(user, item.id)
                                        ui.notify(msg, type="positive" if ok else "negative")
                                        if ok:
                                            refresh_fn("pajak_penawaran")

                                    ui.button("Batalkan", icon="cancel", on_click=batal_sq).props("size=sm color=orange flat")

                                def confirm_del_sq(item=sq_item):
                                    with ui.dialog() as ddlg, ui.card().classes("p-5 w-96"):
                                        ui.label(f"Hapus penawaran '{item.no_penawaran}'?").classes("font-bold")
                                        with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                            ui.button("Batal", on_click=ddlg.close).props("flat")

                                            def do_del_sq():
                                                ok, msg = services.hapus_penawaran(user, item.id)
                                                ui.notify(msg, type="positive" if ok else "negative")
                                                ddlg.close()
                                                if ok:
                                                    refresh_fn("pajak_penawaran")

                                            ui.button("Hapus", color="red", on_click=do_del_sq)
                                    ddlg.open()

                                ui.button("Hapus", icon="delete", color="red", on_click=confirm_del_sq).props("size=sm flat")

        # --- TAB 2: PAJAK PPh 21 ---
        with ui.tab_panel(tab_pph21).classes("p-0 pt-4"):
            with ui.expansion("Input Potongan Pajak PPh 21", icon="add").classes("w-full bg-white shadow mb-4"):
                with ui.row().classes("w-full gap-2 flex-wrap"):
                    periode_in = ui.input(
                        "Periode (YYYY-MM)",
                        value=date.today().strftime("%Y-%m"),
                    ).classes("w-40").props("outlined dense")
                    penerima_in = ui.input("Nama Penerima").classes("w-60").props("outlined dense")
                    kat_sel = ui.select(
                        list(VALID_PPH21_CATEGORIES),
                        value=VALID_PPH21_CATEGORIES[0],
                        label="Kategori",
                    ).classes("w-56").props("outlined dense")
                    bruto_in = ui.number("Penghasilan Bruto (Rp)", value=0, min=0).classes("w-48").props("outlined dense")
                    potongan_in = ui.number("Potongan PPh 21 (Rp)", value=0, min=0).classes("w-48").props("outlined dense")

                def simpan_pph21():
                    rec, msg = services.buat_pph21(
                        user,
                        {
                            "periode": periode_in.value or "",
                            "nama_penerima": penerima_in.value or "",
                            "kategori": kat_sel.value or "",
                            "penghasilan_bruto": bruto_in.value,
                            "potongan_pph21": potongan_in.value,
                        },
                    )
                    ui.notify(msg, type="positive" if rec else "negative")
                    if rec:
                        refresh_fn("pajak_penawaran")

                ui.button("Simpan PPh 21", icon="save", on_click=simpan_pph21).classes("mt-3 bg-blue-600 text-white")

            with Session(models.engine) as session:
                pph_list = session.exec(select(PajakPPh21).order_by(PajakPPh21.periode.desc(), PajakPPh21.id.desc())).all()

            total_bruto = sum(r.penghasilan_bruto for r in pph_list)
            total_pot = sum(r.potongan_pph21 for r in pph_list)
            with ui.row().classes("gap-4 mb-3"):
                with ui.card().classes("p-3 border-l-4 border-indigo-500"):
                    ui.label("Total Penghasilan Bruto").classes("text-xs text-gray-500")
                    ui.label(f"Rp {total_bruto:,.0f}").classes("text-lg font-bold")
                with ui.card().classes("p-3 border-l-4 border-amber-500"):
                    ui.label("Total Potongan PPh 21").classes("text-xs text-gray-500")
                    ui.label(f"Rp {total_pot:,.0f}").classes("text-lg font-bold")

            pph_cols = [
                {"name": "periode", "label": "Periode", "field": "periode", "sortable": True, "align": "center"},
                {"name": "nama_penerima", "label": "Nama Penerima", "field": "nama_penerima", "sortable": True, "align": "left"},
                {"name": "kategori", "label": "Kategori", "field": "kategori", "align": "left"},
                {"name": "bruto", "label": "Penghasilan Bruto", "field": "bruto", "align": "right"},
                {"name": "potongan", "label": "Potongan PPh 21", "field": "potongan", "align": "right"},
            ]
            pph_rows = [
                {
                    "id": r.id,
                    "periode": r.periode,
                    "nama_penerima": r.nama_penerima,
                    "kategori": r.kategori,
                    "bruto": f"Rp {r.penghasilan_bruto:,.0f}",
                    "potongan": f"Rp {r.potongan_pph21:,.0f}",
                }
                for r in pph_list
            ]
            search_pph = ui.input("Cari Periode / Penerima...").classes("w-72 mb-2").props("outlined dense clearable")
            tbl_pph = ui.table(columns=pph_cols, rows=pph_rows, row_key="id", pagination=10).classes("w-full mb-3")
            search_pph.bind_value_to(tbl_pph, "filter")

            for rec in pph_list:
                with ui.row().classes("items-center gap-2 mb-1"):
                    ui.label(f"[{rec.periode}] {rec.nama_penerima} ({rec.kategori}) - Potongan Rp {rec.potongan_pph21:,.0f}").classes("text-xs")

                    def del_pph(rec_id=rec.id):
                        ok, msg = services.hapus_pph21(user, rec_id)
                        ui.notify(msg, type="positive" if ok else "negative")
                        if ok:
                            refresh_fn("pajak_penawaran")

                    ui.button("Hapus", icon="delete", color="red", on_click=del_pph).props("size=xs flat")


# --- HELPER UI MULTI-ITEM & SPESIFIKASI PRODUK PO ---
def _build_po_items_editor(
    initial_items: Optional[list[dict]] = None,
    on_change=None,
    item_label: str = "Nama Produk / Jasa",
) -> dict:
    """Komponen editor baris item dinamis untuk 1 PO dengan banyak item + kolom Spesifikasi Produk."""
    rows_state: list[dict] = []
    if initial_items:
        for it in initial_items:
            rows_state.append(
                {
                    "nama_item": str(it.get("nama_item", "")),
                    "spesifikasi": str(it.get("spesifikasi", "")),
                    "qty": int(it.get("qty", 1) or 1),
                    "satuan": str(it.get("satuan", "pcs") or "pcs"),
                    "harga_satuan": float(it.get("harga_satuan", 0.0) or 0.0),
                }
            )
    if not rows_state:
        rows_state.append({"nama_item": "", "spesifikasi": "", "qty": 1, "satuan": "pcs", "harga_satuan": 0.0})

    def _notify_change():
        if on_change:
            on_change()

    with ui.row().classes("w-full justify-between items-center mt-2 mb-1"):
        ui.label("Daftar Item & Spesifikasi Produk (bisa lebih dari 1 item dalam 1 PO)").classes(
            "text-xs font-bold text-slate-700"
        )

        def tambah_baris():
            rows_state.append({"nama_item": "", "spesifikasi": "", "qty": 1, "satuan": "pcs", "harga_satuan": 0.0})
            render_rows()
            _notify_change()

        ui.button("+ Tambah Item", icon="add", on_click=tambah_baris).props("size=xs color=indigo outline")

    container = ui.column().classes("w-full gap-2")

    def render_rows():
        container.clear()
        with container:
            for idx, row in enumerate(rows_state):
                with ui.card().classes("w-full p-2 bg-slate-50 border border-slate-200"):
                    with ui.row().classes("w-full items-center gap-2 flex-wrap"):
                        ui.badge(f"#{idx + 1}", color="indigo")
                        in_nama = (
                            ui.input(item_label, value=row["nama_item"])
                            .classes("w-52")
                            .props("outlined dense bg-color=white")
                        )
                        in_spec = (
                            ui.input("Spesifikasi Produk (ukuran/material/ket.)", value=row["spesifikasi"])
                            .classes("flex-1 min-w-[200px]")
                            .props("outlined dense bg-color=white")
                        )
                        in_qty = (
                            ui.number("Qty", value=row["qty"], min=1, format="%.0f")
                            .classes("w-20")
                            .props("outlined dense bg-color=white")
                        )
                        in_sat = (
                            ui.input("Satuan", value=row["satuan"])
                            .classes("w-20")
                            .props("outlined dense bg-color=white")
                        )
                        in_harga = (
                            ui.number("Harga Satuan (Rp)", value=row["harga_satuan"], min=0)
                            .classes("w-36")
                            .props("outlined dense bg-color=white")
                        )
                        sub_init = round(int(row["qty"] or 0) * float(row["harga_satuan"] or 0), 2)
                        lbl_sub = ui.label(f"Rp {sub_init:,.0f}").classes("text-xs font-semibold text-blue-700 w-28 text-right")

                        def _sync_row(r=row, n_el=in_nama, s_el=in_spec, q_el=in_qty, sat_el=in_sat, h_el=in_harga, l_sub=lbl_sub):
                            r["nama_item"] = n_el.value or ""
                            r["spesifikasi"] = s_el.value or ""
                            try:
                                q_val = int(q_el.value or 0)
                            except (TypeError, ValueError):
                                q_val = 0
                            try:
                                h_val = float(h_el.value or 0.0)
                            except (TypeError, ValueError):
                                h_val = 0.0
                            r["qty"] = q_val
                            r["satuan"] = (sat_el.value or "pcs").strip() or "pcs"
                            r["harga_satuan"] = h_val
                            l_sub.set_text(f"Rp {max(0.0, q_val * h_val):,.0f}")
                            _notify_change()

                        for el in (in_nama, in_spec, in_qty, in_sat, in_harga):
                            el.on_value_change(lambda _e, fn=_sync_row: fn())

                        if len(rows_state) > 1:
                            def _hapus_baris(i=idx):
                                rows_state.pop(i)
                                render_rows()
                                _notify_change()

                            ui.button(icon="delete", color="red", on_click=_hapus_baris).props("size=xs flat round")

    render_rows()

    def get_items() -> list[dict]:
        return [dict(r) for r in rows_state]

    def set_items(new_items: list[dict]):
        rows_state.clear()
        for it in new_items:
            rows_state.append(
                {
                    "nama_item": str(it.get("nama_item", "")),
                    "spesifikasi": str(it.get("spesifikasi", "")),
                    "qty": int(it.get("qty", 1) or 1),
                    "satuan": str(it.get("satuan", "pcs") or "pcs"),
                    "harga_satuan": float(it.get("harga_satuan", 0.0) or 0.0),
                }
            )
        if not rows_state:
            rows_state.append({"nama_item": "", "spesifikasi": "", "qty": 1, "satuan": "pcs", "harga_satuan": 0.0})
        render_rows()
        _notify_change()

    def get_totals() -> dict:
        total_qty = sum(int(r.get("qty") or 0) for r in rows_state)
        subtotal = round(
            sum(max(0, int(r.get("qty") or 0)) * max(0.0, float(r.get("harga_satuan") or 0.0)) for r in rows_state),
            2,
        )
        return {"count": len(rows_state), "total_qty": total_qty, "subtotal": subtotal}

    return {"get_items": get_items, "set_items": set_items, "get_totals": get_totals}


def _render_po_items_preview(items: list[dict], show_prices: bool = True):
    """Tampilkan ringkasan daftar item + spesifikasi produk secara rapi di dalam kartu PO."""
    if not items:
        return
    with ui.column().classes("w-full gap-0.5 mt-1 pl-2 border-l-2 border-slate-200"):
        for idx, it in enumerate(items, start=1):
            spec_txt = f" | Spek: {it['spesifikasi']}" if it.get("spesifikasi") else ""
            qty_txt = f"{it['qty']} {it.get('satuan', 'pcs')}"
            price_txt = (
                f" @ Rp {float(it['harga_satuan']):,.0f} = Rp {float(it['subtotal']):,.0f}"
                if show_prices
                else ""
            )
            ui.label(f"{idx}. {it['nama_item']}{spec_txt} — {qty_txt}{price_txt}").classes("text-xs text-slate-600")


# --- 4A. MODUL INPUT PO MASUK / DATA PO (STAF 2 & OWNER) ---
def tampil_modul_input_po(user: dict, refresh_fn):
    ui.label("Modul Input PO Masuk (Data PO & Gambar Kerja — Staf 2)").classes("text-xl font-bold")
    ui.label(
        "PO Masuk yang disimpan otomatis masuk ke Schedule PPIC, Surat Jalan & Invoice (Staf 1), dan Rekap Piutang Customer."
    ).classes("text-xs text-gray-500 mb-4")
    pending_upload: dict = {"name": "", "content": b""}

    async def handle_upload(e):
        if hasattr(e, "file"):
            orig_name = e.file.name
            raw_bytes = await e.file.read()
        else:
            orig_name = e.name
            raw_bytes = e.content.read()

        ext = Path(os.path.basename(orig_name or "")).suffix.lower()
        if ext not in services.ALLOWED_IMAGE_EXTS:
            ui.notify("Format file harus JPG, JPEG, atau PNG!", type="negative")
            return
        if len(raw_bytes) > services.MAX_UPLOAD_BYTES:
            ui.notify("Ukuran gambar maksimal 10 MB!", type="negative")
            return
        if not services._is_valid_image_bytes(ext, raw_bytes):
            ui.notify("Isi file bukan gambar JPG/PNG yang valid!", type="negative")
            return

        pending_upload["name"] = orig_name
        pending_upload["content"] = raw_bytes
        upload_status.set_text(f"Gambar siap disimpan: {orig_name}")
        ui.notify(f"Gambar '{orig_name}' siap dilampirkan ke PO.", type="positive")

    with Session(models.engine) as session:
        open_quotations = session.exec(
            select(SalesQuotation).where(SalesQuotation.status == "Open").order_by(SalesQuotation.id.desc())
        ).all()
        orders = session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()

    sq_map = {sq.no_penawaran: sq for sq in open_quotations}
    customers = services.daftar_customer()
    client_names = [c.nama_perusahaan for c in customers]

    with ui.expansion("Input PO Masuk Baru + Upload Gambar Kerja", icon="add_circle", value=True).classes("w-full bg-white shadow mb-4"):
        if sq_map:
            def copy_from_sq(e):
                selected = sq_map.get(e.value)
                if selected:
                    no_sq.set_value(selected.no_penawaran)
                    klien.set_value(selected.nama_klien)
                    sq_items = services.get_quotation_items(selected)
                    po_rows = []
                    for it in sq_items:
                        spec_parts = [
                            p
                            for p in (
                                f"Item: {it['item_number']}" if it.get("item_number") else "",
                                f"CS: {it['no_cs']}" if it.get("no_cs") else "",
                                it.get("type_of_work", ""),
                            )
                            if p
                        ]
                        po_rows.append(
                            {
                                "nama_item": it["part_name"],
                                "spesifikasi": " | ".join(spec_parts),
                                "qty": it["qty"],
                                "satuan": it.get("satuan", "UNIT") or "UNIT",
                                "harga_satuan": it["harga_satuan"],
                            }
                        )
                    po_items_editor["set_items"](po_rows)
                    ui.notify(
                        f"Data ({len(po_rows)} item) disalin dari Penawaran {selected.no_penawaran}",
                        type="info",
                    )

            ui.select(
                options=list(sq_map.keys()),
                label="SAP Copy-To: Salin dari Penawaran Open (Opsional)",
                on_change=copy_from_sq,
            ).classes("w-full max-w-md mb-2").props("outlined dense clearable")

        with ui.row().classes("w-full gap-2 flex-wrap"):
            no_po = ui.input("No. PO (PO-001)").classes("w-48").props("outlined dense")
            no_sq = ui.input("Ref. No Penawaran").classes("w-48").props("outlined dense")
            klien = ui.input("Nama Klien").classes("w-60").props("outlined dense")
            if client_names:
                ui.select(
                    options=client_names,
                    label="Pilih Master Klien",
                    on_change=lambda e: klien.set_value(e.value or ""),
                ).classes("w-56").props("outlined dense clearable")

        preview_total_po = ui.label("Total PO: 1 item | Total Qty: 1 | Grand Total: Rp 0").classes(
            "text-sm font-semibold text-blue-700 mt-1"
        )

        def update_po_preview():
            t = po_items_editor["get_totals"]()
            preview_total_po.set_text(
                f"Total PO: {t['count']} item | Total Qty: {t['total_qty']} | Grand Total: Rp {t['subtotal']:,.0f}"
            )

        po_items_editor = _build_po_items_editor(on_change=update_po_preview, item_label="Nama Produk / Jasa")

        with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
            dp = ui.number("DP Masuk (Rp)", value=0, min=0).classes("w-48").props("outlined dense")
            est_hpp = ui.number("Estimasi HPP (Rp)", value=0, min=0).classes("w-48").props("outlined dense")
            dl = ui.input("Deadline (YYYY-MM-DD)", value=str(date.today())).classes("w-44").props("outlined dense")

        ui.upload(
            label="Upload Gambar Kerja / Blueprint (JPG/PNG, maks 10MB)",
            on_upload=handle_upload,
            auto_upload=True,
            max_file_size=services.MAX_UPLOAD_BYTES,
        ).props('accept=".jpg,.jpeg,.png" flat bordered').classes("mt-2 max-w-md")
        upload_status = ui.label("Belum ada gambar kerja yang diunggah.").classes("text-xs text-gray-500 mt-1")

        def simpan_po():
            saved_img_name = ""
            if pending_upload["content"]:
                img_name, img_msg = services.simpan_gambar_kerja(
                    no_po.value or "",
                    pending_upload["name"],
                    pending_upload["content"],
                )
                if not img_name:
                    ui.notify(img_msg, type="negative")
                    return
                saved_img_name = img_name

            jo, msg = services.buat_job_order(
                user,
                {
                    "no_po": no_po.value or "",
                    "no_penawaran_asal": no_sq.value or "",
                    "nama_klien": klien.value or "",
                    "items": po_items_editor["get_items"](),
                    "dp_masuk": dp.value if dp.value is not None else 0.0,
                    "estimasi_hpp": est_hpp.value if est_hpp.value is not None else 0.0,
                    "deadline": dl.value or "",
                    "gambar_kerja": saved_img_name,
                },
            )
            if not jo:
                if saved_img_name:
                    cleanup_path = (Path(models.UPLOAD_DIR).resolve() / saved_img_name).resolve()
                    if cleanup_path.is_relative_to(Path(models.UPLOAD_DIR).resolve()) and cleanup_path.is_file():
                        try:
                            cleanup_path.unlink()
                        except OSError:
                            pass
                ui.notify(msg, type="negative")
                return

            pending_upload["name"] = ""
            pending_upload["content"] = b""
            ui.notify(msg, type="positive")
            refresh_fn("input_po_masuk")

        ui.button("Simpan PO Masuk", icon="save", on_click=simpan_po).classes("mt-3 bg-blue-600 text-white")

    cols = [
        {"name": "no_po", "label": "No. PO", "field": "no_po", "sortable": True, "align": "left"},
        {"name": "tanggal_po", "label": "Tgl PO", "field": "tanggal_po", "sortable": True, "align": "center"},
        {"name": "deadline", "label": "Deadline", "field": "deadline", "sortable": True, "align": "center"},
        {"name": "nama_klien", "label": "Klien", "field": "nama_klien", "sortable": True, "align": "left"},
        {"name": "deskripsi_jasa", "label": "Produk/Jasa", "field": "deskripsi_jasa", "align": "left"},
        {"name": "spesifikasi_produk", "label": "Spesifikasi Produk", "field": "spesifikasi_produk", "align": "left"},
        {"name": "jml_item", "label": "Item", "field": "jml_item", "align": "center"},
        {"name": "qty_order", "label": "Total Qty", "field": "qty_order", "align": "center"},
        {"name": "open_qty", "label": "Sisa Kirim", "field": "open_qty", "align": "center"},
        {"name": "stage_ppic", "label": "Status PPIC", "field": "stage_ppic", "align": "center"},
        {"name": "status_bayar", "label": "Pembayaran", "field": "status_bayar", "align": "center"},
        {"name": "total_nilai_po", "label": "Nilai PO", "field": "total_nilai_po", "align": "right"},
    ]
    rows = [
        {
            "id": o.id,
            "no_po": o.no_po,
            "tanggal_po": o.tanggal_po.strftime("%d-%m-%Y"),
            "deadline": o.deadline.strftime("%d-%m-%Y"),
            "nama_klien": o.nama_klien,
            "deskripsi_jasa": o.deskripsi_jasa,
            "spesifikasi_produk": o.spesifikasi_produk or "-",
            "jml_item": f"{len(services.get_job_order_items(o))} item",
            "qty_order": o.qty_order,
            "open_qty": o.open_qty,
            "stage_ppic": o.stage_ppic,
            "status_bayar": o.status_bayar,
            "total_nilai_po": f"Rp {o.total_nilai_po:,.0f}",
        }
        for o in orders
    ]
    search_po = ui.input("Cari No. PO / Klien / Spesifikasi...").classes("w-80 mb-2").props("outlined dense clearable")
    tbl_po = ui.table(columns=cols, rows=rows, row_key="id", pagination=10).classes("w-full mb-4")
    search_po.bind_value_to(tbl_po, "filter")

    if orders:
        ui.label("Kelola, Edit & Hapus PO Masuk").classes("font-bold mt-2 mb-2 text-base text-slate-800")
        for jo in orders:
            jo_items = services.get_job_order_items(jo)
            with ui.card().classes("w-full p-3 mb-2"):
                with ui.row().classes("w-full justify-between items-start flex-wrap gap-2"):
                    with ui.column().classes("gap-0 flex-1 min-w-[260px]"):
                        ui.label(
                            f"{jo.no_po} - {jo.nama_klien} ({len(jo_items)} item, Total Qty: {jo.qty_order}, Sisa Kirim: {jo.open_qty})"
                        ).classes("font-semibold text-sm")
                        ui.label(
                            f"Nilai PO: Rp {jo.total_nilai_po:,.0f} | DP/Bayar: Rp {jo.dp_masuk:,.0f} ({jo.status_bayar}) | "
                            f"Deadline: {jo.deadline.strftime('%d-%m-%Y')} | PPIC: {jo.stage_ppic}"
                        ).classes("text-xs text-gray-500")
                        _render_po_items_preview(jo_items, show_prices=True)

                    with ui.row().classes("gap-2 items-center flex-wrap"):
                        gambar_fname = services.cari_gambar_kerja(jo)
                        if gambar_fname:
                            img_url = f"/uploads/{gambar_fname}"
                            ui.button(
                                "Lihat Gambar",
                                icon="image",
                                on_click=lambda u=img_url, title=jo.no_po: _open_image_dialog(u, title),
                            ).props("size=sm color=indigo")

                        def buka_dialog_edit_po(item=jo):
                            edit_upload: dict = {"name": "", "content": b""}
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-[920px] max-w-[95vw] max-h-[90vh] overflow-y-auto"):
                                ui.label(f"Edit PO Masuk — {item.no_po}").classes("text-lg font-bold mb-2")
                                with ui.row().classes("w-full gap-2 flex-wrap"):
                                    e_no_po = ui.input("No. PO", value=item.no_po).classes("w-48").props("outlined dense")
                                    e_no_sq = ui.input("Ref. No Penawaran", value=item.no_penawaran_asal).classes("w-48").props("outlined dense")
                                    e_klien = ui.input("Nama Klien", value=item.nama_klien).classes("w-60").props("outlined dense")
                                    e_dl = ui.input("Deadline (YYYY-MM-DD)", value=str(item.deadline)).classes("w-44").props("outlined dense")

                                e_preview = ui.label("").classes("text-sm font-semibold text-blue-700 mt-1")

                                def _upd_e_prev():
                                    t = e_editor["get_totals"]()
                                    e_preview.set_text(
                                        f"Total PO: {t['count']} item | Total Qty: {t['total_qty']} | Grand Total: Rp {t['subtotal']:,.0f}"
                                    )

                                e_editor = _build_po_items_editor(
                                    initial_items=services.get_job_order_items(item),
                                    on_change=_upd_e_prev,
                                    item_label="Nama Produk / Jasa",
                                )
                                _upd_e_prev()

                                with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                                    e_dp = ui.number("DP / Sudah Dibayar (Rp)", value=item.dp_masuk, min=0).classes("w-52").props("outlined dense")
                                    e_hpp = ui.number("Estimasi HPP (Rp)", value=item.estimasi_hpp, min=0).classes("w-52").props("outlined dense")

                                e_up_lbl = ui.label("Ganti Gambar Kerja (opsional — biarkan kosong jika tidak diganti)").classes("text-xs text-gray-500 mt-1")

                                async def _on_edit_upload(ev):
                                    if hasattr(ev, "file"):
                                        fname = ev.file.name
                                        raw = await ev.file.read()
                                    else:
                                        fname = ev.name
                                        raw = ev.content.read()
                                    ext = Path(os.path.basename(fname or "")).suffix.lower()
                                    if ext not in services.ALLOWED_IMAGE_EXTS or len(raw) > services.MAX_UPLOAD_BYTES or not services._is_valid_image_bytes(ext, raw):
                                        ui.notify("File gambar tidak valid (JPG/PNG, maks 10MB).", type="negative")
                                        return
                                    edit_upload["name"] = fname
                                    edit_upload["content"] = raw
                                    e_up_lbl.set_text(f"Gambar baru siap disimpan: {fname}")

                                ui.upload(
                                    label="Upload Gambar Kerja Baru (Opsional)",
                                    on_upload=_on_edit_upload,
                                    auto_upload=True,
                                    max_file_size=services.MAX_UPLOAD_BYTES,
                                ).props('accept=".jpg,.jpeg,.png" flat bordered').classes("mt-1 max-w-md")

                                def simpan_edit_po():
                                    payload = {
                                        "no_po": e_no_po.value or "",
                                        "no_penawaran_asal": e_no_sq.value or "",
                                        "nama_klien": e_klien.value or "",
                                        "deadline": e_dl.value or "",
                                        "items": e_editor["get_items"](),
                                        "dp_masuk": e_dp.value if e_dp.value is not None else 0.0,
                                        "estimasi_hpp": e_hpp.value if e_hpp.value is not None else 0.0,
                                    }
                                    if edit_upload["content"]:
                                        img_name, img_msg = services.simpan_gambar_kerja(
                                            e_no_po.value or item.no_po,
                                            edit_upload["name"],
                                            edit_upload["content"],
                                        )
                                        if not img_name:
                                            ui.notify(img_msg, type="negative")
                                            return
                                        payload["gambar_kerja"] = img_name

                                    updated, msg = services.edit_job_order(user, item.id, payload)
                                    ui.notify(msg, type="positive" if updated else "negative")
                                    if updated:
                                        dlg.close()
                                        refresh_fn("input_po_masuk")

                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")
                                    ui.button("Simpan Perubahan", icon="save", color="primary", on_click=simpan_edit_po)
                            dlg.open()

                        ui.button("Edit PO", icon="edit", color="amber", on_click=buka_dialog_edit_po).props("size=sm")

                        def buka_hapus_po(item=jo):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label("Konfirmasi Hapus PO Masuk").classes("text-lg font-bold text-rose-700")
                                ui.label(
                                    f"Anda yakin ingin menghapus PO '{item.no_po}' ({item.nama_klien}) secara permanen? "
                                    "Gambar kerja terkait juga akan dihapus."
                                ).classes("text-sm mt-2")
                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")

                                    def do_del():
                                        ok, msg = services.hapus_job_order(user, item.id)
                                        ui.notify(msg, type="positive" if ok else "negative")
                                        dlg.close()
                                        if ok:
                                            refresh_fn("input_po_masuk")

                                    ui.button("Hapus Permanen", color="red", on_click=do_del)
                            dlg.open()

                        ui.button("Hapus PO", icon="delete", color="red", on_click=buka_hapus_po).props("size=sm outline")


# --- 4B. MODUL SURAT JALAN & INVOICE (STAF 1 & OWNER) ---
def tampil_modul_surat_jalan_invoice(user: dict, refresh_fn):
    ui.label("Modul Surat Jalan, Invoice & Pembayaran Customer (Staf 1)").classes("text-xl font-bold")
    ui.label(
        "Data PO Masuk diinput oleh Staf 2 / Owner. Cetak Surat Jalan otomatis mengurangi target Schedule PPIC."
    ).classes("text-xs text-gray-500 mb-4")

    with Session(models.engine) as session:
        orders = session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()

    cols = [
        {"name": "no_po", "label": "No. PO", "field": "no_po", "sortable": True, "align": "left"},
        {"name": "nama_klien", "label": "Klien", "field": "nama_klien", "sortable": True, "align": "left"},
        {"name": "deskripsi_jasa", "label": "Produk/Jasa", "field": "deskripsi_jasa", "align": "left"},
        {"name": "spesifikasi_produk", "label": "Spesifikasi Produk", "field": "spesifikasi_produk", "align": "left"},
        {"name": "qty_order", "label": "Order", "field": "qty_order", "align": "center"},
        {"name": "open_qty", "label": "Sisa Kirim", "field": "open_qty", "align": "center"},
        {"name": "stage_ppic", "label": "Status PPIC", "field": "stage_ppic", "align": "center"},
        {"name": "status_bayar", "label": "Pembayaran", "field": "status_bayar", "align": "center"},
        {"name": "total_nilai_po", "label": "Nilai PO", "field": "total_nilai_po", "align": "right"},
    ]
    rows = [
        {
            "id": o.id,
            "no_po": o.no_po,
            "nama_klien": o.nama_klien,
            "deskripsi_jasa": o.deskripsi_jasa,
            "spesifikasi_produk": o.spesifikasi_produk or "-",
            "qty_order": o.qty_order,
            "open_qty": o.open_qty,
            "stage_ppic": o.stage_ppic,
            "status_bayar": o.status_bayar,
            "total_nilai_po": f"Rp {o.total_nilai_po:,.0f}",
        }
        for o in orders
    ]

    search_po = ui.input("Cari No. PO / Klien / Spesifikasi...").classes("w-80 mb-2").props("outlined dense clearable")
    tbl_po = ui.table(columns=cols, rows=rows, row_key="id", pagination=10).classes("w-full mb-4")
    search_po.bind_value_to(tbl_po, "filter")

    ui.label("Aksi Surat Jalan, Invoice, Pembayaran & Preview Gambar Kerja").classes("font-bold mt-2 mb-2")
    suppliers_sj = services.daftar_supplier()
    sup_sj_map = {s.nama_supplier: s for s in suppliers_sj}
    sup_sj_names = list(sup_sj_map.keys())
    if not orders:
        ui.label("Belum ada data PO Masuk. Silakan tunggu Staf 2 / Owner menginput PO Masuk.").classes("text-sm text-gray-500")
    for jo in orders:
        sisa_bayar = max(0.0, round(jo.total_nilai_po - jo.dp_masuk, 2))
        jo_items = services.get_job_order_items(jo)
        with ui.card().classes("w-full p-3 mb-2"):
            with ui.row().classes("w-full justify-between items-start flex-wrap gap-2"):
                with ui.column().classes("gap-0 flex-1 min-w-[260px]"):
                    ui.label(
                        f"{jo.no_po} - {jo.nama_klien} ({len(jo_items)} item, Sisa Kirim: {jo.open_qty}/{jo.qty_order})"
                    ).classes("font-semibold text-sm")
                    ui.label(
                        f"Status Bayar: {jo.status_bayar} | Terbayar: Rp {jo.dp_masuk:,.0f} | Sisa Tagihan: Rp {sisa_bayar:,.0f}"
                    ).classes("text-xs text-gray-500")
                    _render_po_items_preview(jo_items, show_prices=True)

                with ui.row().classes("gap-2 items-center flex-wrap"):
                    gambar_fname = services.cari_gambar_kerja(jo)
                    if gambar_fname:
                        img_url = f"/uploads/{gambar_fname}"
                        ui.button(
                            "Lihat Gambar",
                            icon="image",
                            on_click=lambda u=img_url, title=jo.no_po: _open_image_dialog(u, title),
                        ).props("size=sm color=indigo")

                    if sisa_bayar > 0:
                        def buka_dialog_bayar(item=jo, sisa=sisa_bayar):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label(f"Catat Pembayaran - {item.no_po}").classes("font-bold text-base mb-1")
                                ui.label(f"Sisa tagihan: Rp {sisa:,.0f}").classes("text-xs text-gray-600 mb-3")
                                nom_in = ui.number("Nominal Pembayaran (Rp)", value=sisa, min=1, max=sisa).classes("w-full").props("outlined dense")

                                def submit_bayar():
                                    updated, msg = services.catat_pembayaran(user, item.id, nom_in.value)
                                    ui.notify(msg, type="positive" if updated else "negative")
                                    if updated:
                                        dlg.close()
                                        refresh_fn("surat_jalan_invoice")

                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")
                                    ui.button("Simpan", color="primary", on_click=submit_bayar)
                            dlg.open()

                        ui.button("Bayar / Pelunasan", icon="payments", on_click=buka_dialog_bayar).props("size=sm color=teal")

                    if jo.open_qty > 0:
                        qty_kirim_in = ui.number(
                            "Qty Kirim",
                            value=jo.open_qty,
                            min=1,
                            max=jo.open_qty,
                            format="%.0f",
                        ).classes("w-24").props("outlined dense")
                        nopol_in = ui.input("No. Pol (opsional)").classes("w-32").props("outlined dense")
                        sup_sel_in = (
                            ui.select(
                                options=sup_sj_names,
                                label="Tujuan Supplier (opsional)",
                                clearable=True,
                            )
                            .classes("w-52")
                            .props("outlined dense")
                            if sup_sj_names
                            else None
                        )

                        def _resolve_sj_tujuan(sel=sup_sel_in):
                            if sel and sel.value:
                                s_obj = sup_sj_map.get(sel.value)
                                if s_obj:
                                    return s_obj.nama_supplier, s_obj.alamat
                            return "", ""

                        def cetak_sj_form(item=jo, q_in=qty_kirim_in, np_in=nopol_in, s_in=sup_sel_in):
                            t_nama, t_alamat = _resolve_sj_tujuan(s_in)
                            updated_jo, msg = services.proses_surat_jalan(user, item.id, q_in.value)
                            if updated_jo:
                                xlsx_bytes = services.export_surat_jalan_form_excel(
                                    updated_jo,
                                    int(q_in.value),
                                    no_pol=np_in.value or "",
                                    tujuan_nama=t_nama,
                                    tujuan_alamat=t_alamat,
                                )
                                ui.download(xlsx_bytes, _download_filename("SJ_FORM", updated_jo.no_po, ext="xlsx"))
                                ui.notify(msg, type="positive")
                                refresh_fn("surat_jalan_invoice")
                            else:
                                ui.notify(msg, type="negative")

                        def cetak_sj_kop(item=jo, q_in=qty_kirim_in, s_in=sup_sel_in):
                            t_nama, t_alamat = _resolve_sj_tujuan(s_in)
                            updated_jo, msg = services.proses_surat_jalan(user, item.id, q_in.value)
                            if updated_jo:
                                pdf_bytes = pdf_gen.generate_dokumen_pdf(
                                    updated_jo,
                                    "SURAT JALAN",
                                    int(q_in.value),
                                    tujuan_nama=t_nama,
                                    tujuan_alamat=t_alamat,
                                )
                                ui.download(pdf_bytes, _download_filename("SJ_KOP", updated_jo.no_po))
                                ui.notify(msg, type="positive")
                                refresh_fn("surat_jalan_invoice")
                            else:
                                ui.notify(msg, type="negative")

                        ui.button("Surat Jalan (Excel)", icon="table_view", on_click=cetak_sj_form).props("size=sm color=amber")
                        ui.button("SJ Kop", icon="picture_as_pdf", on_click=cetak_sj_kop).props("size=sm flat color=amber")

                    ppn_inv_cb = ui.checkbox("PPN 11%", value=False).props("dense")

                    def cetak_inv_form(item=jo, cb=ppn_inv_cb):
                        xlsx_bytes = services.export_invoice_form_excel(
                            item,
                            ppn_persen=11.0 if cb.value else 0.0,
                        )
                        ui.download(xlsx_bytes, _download_filename("INV_FORM", item.no_po, ext="xlsx"))

                    def cetak_inv_kop(item=jo):
                        pdf_bytes = pdf_gen.generate_dokumen_pdf(item, "INVOICE")
                        ui.download(pdf_bytes, _download_filename("INV_KOP", item.no_po))

                    ui.button("Invoice (Excel)", icon="table_view", on_click=cetak_inv_form).props("size=sm color=green")
                    ui.button("Inv Kop", icon="picture_as_pdf", on_click=cetak_inv_kop).props("size=sm flat color=green")


# --- 4B2. MODUL FORM ORDER MATERIAL (PPIC BUAT PERMINTAAN, STAF 1 & OWNER EDIT & PROSES KE PO SUPPLIER) ---
def _mo_to_payload(mo) -> dict:
    if isinstance(mo, dict):
        return mo
    return {
        "no_order": mo.no_order,
        "tanggal": mo.tanggal,
        "kota": getattr(mo, "kota", "Bekasi") or "Bekasi",
        "referensi_po_customer": getattr(mo, "referensi_po_customer", "") or "",
        "keterangan": getattr(mo, "keterangan", "") or "",
        "items": services.get_material_order_items(mo),
        "show_urgent": bool(getattr(mo, "show_urgent", False)),
        "nama_pemohon": getattr(mo, "nama_pemohon", "") or "Engineering & PPIC",
        "jabatan_pemohon": getattr(mo, "jabatan_pemohon", "Engineering & PPIC") or "Engineering & PPIC",
    }


def _build_material_order_preview_html(payload: dict) -> str:
    """Render HTML Preview Form Order Material A4 dengan Logo PT MANNA & Hide/Unhide Watermark URGENT."""
    esc = html.escape
    profile = services.get_company_profile()
    no_order = esc(str(payload.get("no_order", "") or "-"))
    kota = esc(str(payload.get("kota", "Bekasi") or "Bekasi"))
    tgl_str = esc(pdf_gen._fmt_date_id_long(payload.get("tanggal", date.today())))
    ref_po = esc(str(payload.get("referensi_po_customer", "") or "").strip())
    keterangan = esc(str(payload.get("keterangan", "") or "").strip())
    show_urgent = bool(payload.get("show_urgent", False))
    nama_pemohon = esc(str(payload.get("nama_pemohon", "") or "Engineering & PPIC"))
    jabatan_pemohon = esc(str(payload.get("jabatan_pemohon", "Engineering & PPIC") or "Engineering & PPIC"))

    items = payload.get("items") or []
    rows_html = []
    for idx, it in enumerate(items, start=1):
        dim = esc(str(it.get("dimensi", "") or "-"))
        spek = esc(str(it.get("spek_material", "") or "-"))
        qty_v = max(1, int(it.get("qty", 1) or 1))
        sat = esc(str(it.get("satuan", "pcs") or "pcs"))
        rows_html.append(
            "<tr>"
            f"<td style='border:1px solid #000;padding:7px 6px;text-align:center;'>{idx}</td>"
            f"<td style='border:1px solid #000;padding:7px 8px;text-align:left;'>{dim}</td>"
            f"<td style='border:1px solid #000;padding:7px 8px;text-align:left;'>{spek}</td>"
            f"<td style='border:1px solid #000;padding:7px 6px;text-align:center;font-weight:bold;'>{qty_v:,} {sat}</td>"
            "</tr>"
        )
    while len(rows_html) < 8:
        rows_html.append(
            "<tr>"
            "<td style='border:1px solid #000;padding:11px 6px;'>&nbsp;</td>"
            "<td style='border:1px solid #000;padding:11px 8px;'>&nbsp;</td>"
            "<td style='border:1px solid #000;padding:11px 8px;'>&nbsp;</td>"
            "<td style='border:1px solid #000;padding:11px 6px;'>&nbsp;</td>"
            "</tr>"
        )

    watermark_html = (
        "<div style='position:absolute;top:46%;left:50%;transform:translate(-50%,-50%) rotate(-35deg);"
        "font-size:108px;font-weight:900;color:rgba(220,38,38,0.14);letter-spacing:12px;"
        "pointer-events:none;user-select:none;z-index:1;'>URGENT</div>"
        "<div style='position:absolute;top:126px;right:48px;border:3px solid #dc2626;color:#dc2626;"
        "font-weight:900;font-size:18px;padding:3px 14px;letter-spacing:2px;z-index:2;'>URGENT</div>"
        if show_urgent
        else ""
    )

    meta_extra = ""
    if ref_po:
        meta_extra += f"<tr><td style='font-weight:bold;padding:2px 0;width:155px;'>Ref. PO Customer</td><td style='width:14px;'>:</td><td>{ref_po}</td></tr>"
    if keterangan:
        meta_extra += f"<tr><td style='font-weight:bold;padding:2px 0;width:155px;'>Keterangan</td><td style='width:14px;'>:</td><td>{keterangan}</td></tr>"

    return f"""
    <div style="
        position:relative;
        overflow:hidden;
        background:#ffffff;
        color:#000000;
        font-family:Arial, Helvetica, sans-serif;
        width:100%;
        max-width:794px;
        min-height:1060px;
        margin:0 auto;
        padding:36px 48px;
        box-shadow:0 4px 20px rgba(0,0,0,0.18);
        border:1px solid #d1d5db;
        display:flex;
        flex-direction:column;
        justify-content:space-between;
        box-sizing:border-box;
    ">
      {watermark_html}
      <div style="position:relative;z-index:2;">
        <!-- Kop Surat & Logo PT MANNA -->
        <div style="display:flex;align-items:center;gap:16px;padding-bottom:10px;border-bottom:3px solid #1e3a8a;">
          <img src="/company-logo" alt="Logo PT MANNA" style="width:76px;height:76px;object-fit:contain;" />
          <div>
            <div style="font-size:18px;font-weight:800;color:#142341;">{esc(profile.nama_perusahaan)}</div>
            <div style="font-size:11.5px;color:#475569;margin-top:2px;line-height:1.4;">{esc(profile.alamat)}</div>
          </div>
        </div>
        <div style="border-bottom:1px solid #1e3a8a;margin-top:3px;margin-bottom:20px;"></div>

        <!-- Judul -->
        <div style="text-align:center;font-size:20px;font-weight:800;letter-spacing:1px;color:#0f172a;margin-bottom:18px;">
          FORM ORDER MATERIAL
        </div>

        <!-- Metadata -->
        <table style="width:100%;font-size:13px;margin-bottom:18px;border-collapse:collapse;">
          <tr><td style="font-weight:bold;padding:2px 0;width:155px;">No. Order Material</td><td style="width:14px;">:</td><td>{no_order}</td></tr>
          <tr><td style="font-weight:bold;padding:2px 0;">Tanggal</td><td>:</td><td>{tgl_str}</td></tr>
          {meta_extra}
        </table>

        <!-- Tabel Material -->
        <table style="width:100%;border-collapse:collapse;font-size:12.5px;">
          <thead>
            <tr style="background:#ebf0f8;">
              <th style="border:1px solid #000;padding:8px 6px;text-align:center;width:46px;">NO</th>
              <th style="border:1px solid #000;padding:8px 8px;text-align:center;width:30%;">DIMENSI</th>
              <th style="border:1px solid #000;padding:8px 8px;text-align:center;">SPEK MAT.</th>
              <th style="border:1px solid #000;padding:8px 6px;text-align:center;width:115px;">QTY</th>
            </tr>
          </thead>
          <tbody>
            {"".join(rows_html)}
          </tbody>
        </table>
      </div>

      <!-- Tanggal, Tanda Tangan & Nama (Engineering & PPIC) -->
      <div style="position:relative;z-index:2;display:flex;justify-content:flex-end;margin-top:36px;">
        <div style="width:240px;text-align:center;font-size:13px;">
          <div>{kota}, {tgl_str}</div>
          <div style="margin-top:4px;">Diajukan oleh,</div>
          <div style="height:68px;"></div>
          <div style="border-bottom:1px solid #334155;width:190px;margin:0 auto 4px auto;"></div>
          <div style="font-weight:bold;">{nama_pemohon}</div>
          <div style="font-size:12px;color:#475569;">{jabatan_pemohon}</div>
        </div>
      </div>
    </div>
    """


def _open_material_order_preview_dialog(payload: dict):
    with ui.dialog().props("maximized") as dlg, ui.card().classes("w-full h-full p-0 bg-slate-200 flex flex-col"):
        with ui.row().classes("w-full bg-slate-800 text-white px-5 py-3 items-center justify-between flex-wrap gap-2"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("inventory_2").classes("text-emerald-400 text-xl")
                ui.label(
                    f"Preview Form Order Material A4 — {payload.get('no_order') or '(Draft)'}"
                ).classes("font-bold text-base")
            with ui.row().classes("gap-2"):

                def do_export_pdf():
                    pdf_bytes = pdf_gen.generate_order_material_pdf(payload)
                    ui.download(pdf_bytes, _download_filename("ORDER_MATERIAL", str(payload.get("no_order") or "DRAFT")))
                    ui.notify("PDF Form Order Material A4 berhasil diunduh!", type="positive")

                ui.button("Export PDF A4", icon="picture_as_pdf", on_click=do_export_pdf).props("color=positive")
                ui.button("Tutup Preview", icon="close", on_click=dlg.close).props("flat color=white")

        with ui.scroll_area().classes("w-full flex-1 p-6"):
            ui.html(_build_material_order_preview_html(payload), sanitize=False).classes("w-full")
    dlg.open()


def _create_material_order_items_editor(initial_items: Optional[list[dict]] = None) -> dict:
    """Editor multi-item Form Order Material: (DIMENSI, SPEK MAT., QTY, SATUAN)."""
    rows_state: list[dict] = []
    container = ui.column().classes("w-full gap-2")

    def renumber():
        for idx, r in enumerate(rows_state, start=1):
            r["badge"].set_text(f"#{idx}")

    def get_items() -> list[dict]:
        return [
            {
                "dimensi": (r["dimensi"].value or "").strip(),
                "spek_material": (r["spek"].value or "").strip(),
                "qty": int(r["qty"].value or 0),
                "satuan": (r["satuan"].value or "pcs").strip() or "pcs",
            }
            for r in rows_state
        ]

    def add_row(data: Optional[dict] = None):
        d = data or {}
        with container:
            card = ui.card().classes("w-full p-2.5 bg-slate-50 border border-slate-200 shadow-none")
            with card, ui.row().classes("w-full gap-2 items-center flex-wrap"):
                badge = ui.label(f"#{len(rows_state) + 1}").classes(
                    "text-xs font-bold text-white bg-indigo-600 px-2 py-1 rounded"
                )
                dim_in = ui.input(
                    "DIMENSI",
                    value=str(d.get("dimensi", "")),
                    placeholder="Dia. 50 x 300 mm / 12 x 1000 x 2000 mm",
                ).classes("w-64 flex-1 min-w-[180px]").props("outlined dense")
                spek_in = ui.input(
                    "SPEK MAT.",
                    value=str(d.get("spek_material", "")),
                    placeholder="SUS304 / S45C / SS400 / SKD11",
                ).classes("w-64 flex-1 min-w-[180px]").props("outlined dense")
                qty_in = ui.number(
                    "QTY",
                    value=int(d.get("qty", 1) or 1),
                    min=1,
                    format="%.0f",
                ).classes("w-24").props("outlined dense")
                sat_in = ui.input(
                    "Satuan",
                    value=str(d.get("satuan", "pcs") or "pcs"),
                    placeholder="pcs / btg / lbr",
                ).classes("w-28").props("outlined dense")

                entry = {
                    "card": card,
                    "badge": badge,
                    "dimensi": dim_in,
                    "spek": spek_in,
                    "qty": qty_in,
                    "satuan": sat_in,
                }
                rows_state.append(entry)

                def remove_this(e=entry):
                    if len(rows_state) <= 1:
                        ui.notify("Minimal harus ada 1 baris material.", type="warning")
                        return
                    rows_state.remove(e)
                    e["card"].delete()
                    renumber()

                ui.button(icon="delete", color="red", on_click=remove_this).props("flat dense round size=sm")

    def set_items(items_list: list[dict]):
        for r in list(rows_state):
            r["card"].delete()
        rows_state.clear()
        for it in (items_list or [{}]):
            add_row(it)
        renumber()

    ui.button("+ Tambah Material", icon="add_circle", on_click=lambda: add_row()).props(
        "outline size=sm color=primary"
    ).classes("mt-2")

    set_items(initial_items or [{}])
    return {"get_items": get_items, "set_items": set_items, "add_row": add_row}


def tampil_modul_order_material(user: dict, refresh_fn):
    role = user.get("role", "")
    can_convert_po = role in ("owner", "sales")

    ui.label("Modul Form Order Material (Engineering & PPIC ↔ Staf 1)").classes("text-xl font-bold")
    ui.label(
        "Engineering & PPIC membuat permintaan material (A4 berlogo PT MANNA); Staf 1 dapat mengedit dan langsung memproses ke PO Supplier & Rekap Piutang."
    ).classes("text-xs text-gray-500 mb-4")

    with Session(models.engine) as session:
        cust_po_list = [p.no_po for p in session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()]

    master_suppliers = services.daftar_supplier()
    master_sup_map = {ms.nama_supplier: ms for ms in master_suppliers}
    master_sup_names = list(master_sup_map.keys())

    with ui.expansion("Buat Form Order Material Baru", icon="add_box", value=True).classes("w-full bg-white shadow mb-4"):
        with ui.row().classes("w-full gap-2 flex-wrap"):
            no_om = ui.input(
                "No. Order Material *",
                value=services.sarankan_no_order_material(),
            ).classes("w-56").props("outlined dense")
            tgl_om = ui.input(
                "Tanggal",
                value=str(date.today()),
            ).classes("w-44").props("outlined dense type=date")
            kota_om = ui.input("Kota", value="Bekasi").classes("w-36").props("outlined dense")
            if cust_po_list:
                ref_po_om = ui.select(
                    options=cust_po_list,
                    label="Ref. PO Customer (Opsional)",
                    clearable=True,
                ).classes("w-56").props("outlined dense")
            else:
                ref_po_om = ui.input("Ref. PO Customer (Opsional)").classes("w-56").props("outlined dense")

        ket_om = ui.input("Keterangan / Project (Opsional)").classes("w-full mt-2").props("outlined dense")

        with ui.row().classes("w-full items-center gap-3 mt-2 bg-rose-50 border border-rose-200 rounded px-3 py-1.5 flex-wrap"):
            cb_urgent_om = ui.checkbox(
                "Tampilkan Watermark URGENT (Hide / Unhide)",
                value=False,
            ).props("dense color=red")
            ui.label(
                "Centang untuk memunculkan watermark merah URGENT pada Preview & PDF A4; kosongkan untuk menyembunyikan."
            ).classes("text-xs text-rose-700")

        ui.separator().classes("my-3")
        ui.label("Daftar Material Diminta (Kolom: NO, DIMENSI, SPEK MAT., QTY)").classes("font-bold text-sm mb-1")
        om_items_editor = _create_material_order_items_editor()

        with ui.row().classes("w-full gap-2 mt-3 flex-wrap"):
            pemohon_om = ui.input(
                "Nama Pemohon (Tanda Tangan Bawah)",
                value=user.get("nama", "Engineering & PPIC"),
            ).classes("w-64").props("outlined dense")
            jabatan_om = ui.input(
                "Jabatan",
                value="Engineering & PPIC",
            ).classes("w-56").props("outlined dense")

        def _collect_om_draft() -> dict:
            return {
                "no_order": (no_om.value or "").strip(),
                "tanggal": (tgl_om.value or str(date.today())).strip(),
                "kota": (kota_om.value or "Bekasi").strip() or "Bekasi",
                "referensi_po_customer": (ref_po_om.value or "").strip(),
                "keterangan": (ket_om.value or "").strip(),
                "items": om_items_editor["get_items"](),
                "show_urgent": bool(cb_urgent_om.value),
                "nama_pemohon": (pemohon_om.value or "").strip() or "Engineering & PPIC",
                "jabatan_pemohon": (jabatan_om.value or "").strip() or "Engineering & PPIC",
            }

        def preview_draft_om():
            _open_material_order_preview_dialog(_collect_om_draft())

        def export_draft_om_pdf():
            pl = _collect_om_draft()
            pdf_bytes = pdf_gen.generate_order_material_pdf(pl)
            ui.download(pdf_bytes, _download_filename("ORDER_MATERIAL", pl.get("no_order") or "DRAFT"))

        def simpan_om():
            created, msg = services.buat_order_material(user, _collect_om_draft())
            ui.notify(msg, type="positive" if created else "negative")
            if created:
                refresh_fn("order_material")

        with ui.row().classes("gap-2 mt-4 flex-wrap"):
            ui.button("Preview A4", icon="visibility", on_click=preview_draft_om).props("color=deep-purple outline")
            ui.button("Export PDF A4", icon="picture_as_pdf", on_click=export_draft_om_pdf).props("color=primary outline")
            ui.button("Simpan Order Material", icon="save", on_click=simpan_om).classes("bg-blue-600 text-white")

    mo_list = services.daftar_order_material()
    cols = [
        {"name": "no_order", "label": "No. Order Material", "field": "no_order", "sortable": True, "align": "left"},
        {"name": "tanggal", "label": "Tanggal", "field": "tanggal", "sortable": True, "align": "center"},
        {"name": "urgent", "label": "Prioritas", "field": "urgent", "align": "center"},
        {"name": "ref_po", "label": "Ref. PO Cust", "field": "ref_po", "align": "left"},
        {"name": "ringkasan", "label": "Material Diminta", "field": "ringkasan", "align": "left"},
        {"name": "total_qty", "label": "Total Qty", "field": "total_qty", "align": "center"},
        {"name": "pemohon", "label": "Pemohon (Eng & PPIC)", "field": "pemohon", "align": "left"},
        {"name": "status", "label": "Status", "field": "status", "align": "center"},
        {"name": "po_sup", "label": "PO Supplier", "field": "po_sup", "align": "left"},
    ]
    rows = [
        {
            "id": m.id,
            "no_order": m.no_order,
            "tanggal": m.tanggal.strftime("%d-%m-%Y"),
            "urgent": "URGENT" if m.show_urgent else "Normal",
            "ref_po": m.referensi_po_customer or "-",
            "ringkasan": m.ringkasan_material,
            "total_qty": m.total_qty,
            "pemohon": m.nama_pemohon or "-",
            "status": m.status,
            "po_sup": m.no_po_supplier_terkait or "-",
        }
        for m in mo_list
    ]

    search_om = ui.input("Cari No. Order / Material / Ref. PO / Pemohon...").classes("w-80 mb-2").props("outlined dense clearable")
    tbl_om = ui.table(columns=cols, rows=rows, row_key="id", pagination=10).classes("w-full mb-4")
    search_om.bind_value_to(tbl_om, "filter")

    if mo_list:
        aksi_title = (
            "Aksi Form Order Material (Preview A4, PDF, Edit & Proses ke PO Supplier)"
            if can_convert_po
            else "Aksi Form Order Material (Preview A4, PDF & Edit)"
        )
        ui.label(aksi_title).classes("font-bold mt-2 mb-2")
        for mo_item in mo_list:
            mo_items = services.get_material_order_items(mo_item)
            with ui.card().classes("w-full p-3 mb-2"):
                with ui.row().classes("w-full justify-between items-start flex-wrap gap-2"):
                    with ui.column().classes("gap-0 flex-1 min-w-[260px]"):
                        with ui.row().classes("items-center gap-2 flex-wrap"):
                            ui.label(
                                f"{mo_item.no_order} — {len(mo_items)} item (Total Qty: {mo_item.total_qty}) [{mo_item.status}]"
                            ).classes("font-semibold text-sm")
                            if mo_item.show_urgent:
                                ui.badge("URGENT", color="red").props("dense")
                            if mo_item.no_po_supplier_terkait:
                                ui.badge(f"PO: {mo_item.no_po_supplier_terkait}", color="green").props("dense")
                        ui.label(
                            f"Pemohon: {mo_item.nama_pemohon} ({mo_item.jabatan_pemohon}) | Tanggal: {mo_item.tanggal.strftime('%d-%m-%Y')}"
                            + (f" | Ref. PO: {mo_item.referensi_po_customer}" if mo_item.referensi_po_customer else "")
                        ).classes("text-xs text-slate-500")
                        for idx_m, it_m in enumerate(mo_items, start=1):
                            ui.label(
                                f"  {idx_m}. Dimensi: {it_m['dimensi'] or '-'} | Spek: {it_m['spek_material'] or '-'} | Qty: {it_m['qty']} {it_m['satuan']}"
                            ).classes("text-xs text-slate-700")

                    with ui.row().classes("gap-2 items-center flex-wrap"):

                        def preview_saved_om(item=mo_item):
                            _open_material_order_preview_dialog(_mo_to_payload(item))

                        def cetak_saved_om_pdf(item=mo_item):
                            pdf_bytes = pdf_gen.generate_order_material_pdf(item)
                            ui.download(pdf_bytes, _download_filename("ORDER_MATERIAL", item.no_order))

                        def edit_saved_om(item=mo_item):
                            pl = _mo_to_payload(item)
                            with ui.dialog().props("maximized") as edlg, ui.card().classes("w-full h-full p-0 flex flex-col"):
                                with ui.row().classes("w-full bg-slate-800 text-white px-5 py-3 justify-between items-center"):
                                    ui.label(f"Edit Form Order Material — {item.no_order}").classes("font-bold text-base")
                                    ui.button(icon="close", on_click=edlg.close).props("flat round color=white")

                                with ui.scroll_area().classes("w-full flex-1 p-5"):
                                    with ui.row().classes("w-full gap-2 flex-wrap"):
                                        e_no = ui.input("No. Order Material *", value=pl["no_order"]).classes("w-56").props("outlined dense")
                                        e_tgl = ui.input("Tanggal", value=str(pl["tanggal"])).classes("w-44").props("outlined dense type=date")
                                        e_kota = ui.input("Kota", value=pl["kota"]).classes("w-36").props("outlined dense")
                                        e_ref = ui.input("Ref. PO Customer", value=pl["referensi_po_customer"]).classes("w-56").props("outlined dense")
                                    e_ket = ui.input("Keterangan", value=pl["keterangan"]).classes("w-full mt-2").props("outlined dense")
                                    e_urg = ui.checkbox("Tampilkan Watermark URGENT (Hide / Unhide)", value=pl["show_urgent"]).props("dense color=red").classes("mt-2")

                                    ui.separator().classes("my-3")
                                    ui.label("Daftar Material (NO, DIMENSI, SPEK MAT., QTY)").classes("font-bold text-sm mb-1")
                                    e_items_ed = _create_material_order_items_editor(initial_items=pl["items"])

                                    with ui.row().classes("w-full gap-2 mt-3 flex-wrap"):
                                        e_pemohon = ui.input("Nama Pemohon", value=pl["nama_pemohon"]).classes("w-64").props("outlined dense")
                                        e_jabatan = ui.input("Jabatan", value=pl["jabatan_pemohon"]).classes("w-56").props("outlined dense")

                                    def _collect_edit_om() -> dict:
                                        return {
                                            "no_order": (e_no.value or "").strip(),
                                            "tanggal": (e_tgl.value or str(date.today())).strip(),
                                            "kota": (e_kota.value or "Bekasi").strip() or "Bekasi",
                                            "referensi_po_customer": (e_ref.value or "").strip(),
                                            "keterangan": (e_ket.value or "").strip(),
                                            "items": e_items_ed["get_items"](),
                                            "show_urgent": bool(e_urg.value),
                                            "nama_pemohon": (e_pemohon.value or "").strip() or "Engineering & PPIC",
                                            "jabatan_pemohon": (e_jabatan.value or "").strip() or "Engineering & PPIC",
                                        }

                                    def do_save_om():
                                        upd, msg = services.edit_order_material(user, item.id, _collect_edit_om())
                                        ui.notify(msg, type="positive" if upd else "negative")
                                        if upd:
                                            edlg.close()
                                            refresh_fn("order_material")

                                    with ui.row().classes("gap-2 mt-4 justify-end flex-wrap"):
                                        ui.button(
                                            "Preview A4",
                                            icon="visibility",
                                            on_click=lambda: _open_material_order_preview_dialog(_collect_edit_om()),
                                        ).props("color=deep-purple outline")
                                        ui.button("Batal", on_click=edlg.close).props("flat")
                                        ui.button("Simpan Perubahan", icon="save", on_click=do_save_om).props("color=primary")
                            edlg.open()

                        ui.button("Preview A4", icon="visibility", on_click=preview_saved_om).props("size=sm color=deep-purple outline")
                        ui.button("Export PDF", icon="picture_as_pdf", on_click=cetak_saved_om_pdf).props("size=sm color=primary")
                        ui.button("Edit", icon="edit", on_click=edit_saved_om).props("size=sm color=amber-8 outline")

                        if can_convert_po and mo_item.status == "Diminta":

                            def buka_proses_po_supplier(item=mo_item):
                                with ui.dialog() as pdlg, ui.card().classes("p-5 w-[920px] max-w-[95vw] max-h-[90vh] overflow-y-auto"):
                                    ui.label(f"Proses ke PO Supplier — dari {item.no_order}").classes("text-lg font-bold text-indigo-800")
                                    ui.label(
                                        "Otomatis tersimpan ke modul PO Supplier & Rekap Piutang Supplier serta mengubah status Order Material menjadi 'Diproses PO'."
                                    ).classes("text-xs text-slate-500 mb-3")

                                    with ui.row().classes("w-full gap-2 flex-wrap"):
                                        p_no_po = ui.input(
                                            "No. PO Supplier *",
                                            placeholder="PO-SUP-001",
                                        ).classes("w-52").props("outlined dense")
                                        if master_sup_names:
                                            def on_pick_psup(e):
                                                ms = master_sup_map.get(e.value or "")
                                                if ms:
                                                    p_sup.set_value(ms.nama_supplier)
                                                    p_kontak.set_value(" / ".join(x for x in (ms.pic, ms.telepon) if x))
                                                    p_alamat.set_value(ms.alamat or "")

                                            ui.select(
                                                options=master_sup_names,
                                                label="Pilih dari Master Supplier",
                                                on_change=on_pick_psup,
                                                clearable=True,
                                            ).classes("w-60").props("outlined dense")
                                        p_sup = ui.input("Nama Supplier *").classes("w-60").props("outlined dense")
                                        p_kontak = ui.input("Kontak / PIC Supplier").classes("w-52").props("outlined dense")
                                    p_alamat = ui.input("Alamat Supplier").classes("w-full mt-2").props("outlined dense")

                                    p_prev = ui.label("Total PO Supplier: Rp 0").classes("text-sm font-semibold text-blue-700 mt-2")

                                    def _upd_p_prev():
                                        try:
                                            t = p_items_ed["get_totals"]()
                                            sub = t["subtotal"]
                                            ppn_v = round(sub * (float(p_ppn.value or 0.0) / 100.0), 2)
                                            p_prev.set_text(
                                                f"{t['count']} item (Qty {t['total_qty']}) | Subtotal: Rp {sub:,.0f} | +PPN: Rp {ppn_v:,.0f} => Total PO: Rp {sub + ppn_v:,.0f}"
                                            )
                                        except (TypeError, ValueError):
                                            p_prev.set_text("Total PO Supplier: -")

                                    p_items_ed = _build_po_items_editor(
                                        initial_items=services.order_material_ke_po_items(item),
                                        on_change=_upd_p_prev,
                                        item_label="Material / Barang",
                                    )

                                    with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                                        p_ppn = ui.number("PPN (%)", value=0.0, min=0, max=100).classes("w-28").props("outlined dense")
                                        p_dp = ui.number("DP / Bayar Awal (Rp)", value=0, min=0).classes("w-44").props("outlined dense")
                                        p_jt = ui.input("Jatuh Tempo (YYYY-MM-DD)", value=str(date.today())).classes("w-44").props("outlined dense")
                                    p_ppn.on_value_change(lambda _: _upd_p_prev())
                                    _upd_p_prev()

                                    def submit_proses_po():
                                        po_sup, msg = services.buat_po_supplier(
                                            user,
                                            {
                                                "no_po_supplier": p_no_po.value or "",
                                                "no_order_material_asal": item.no_order,
                                                "nama_supplier": p_sup.value or "",
                                                "kontak_supplier": p_kontak.value or "",
                                                "alamat_supplier": p_alamat.value or "",
                                                "referensi_po_customer": item.referensi_po_customer or "",
                                                "items": p_items_ed["get_items"](),
                                                "ppn_persen": p_ppn.value if p_ppn.value is not None else 0.0,
                                                "dibayar": p_dp.value if p_dp.value is not None else 0.0,
                                                "jatuh_tempo": p_jt.value or "",
                                            },
                                        )
                                        ui.notify(msg, type="positive" if po_sup else "negative")
                                        if po_sup:
                                            pdlg.close()
                                            refresh_fn("order_material")

                                    with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                        ui.button("Batal", on_click=pdlg.close).props("flat")
                                        ui.button("Buat PO Supplier", icon="shopping_cart", color="positive", on_click=submit_proses_po)
                                pdlg.open()

                            ui.button("Proses ke PO Supplier", icon="shopping_cart", on_click=buka_proses_po_supplier).props(
                                "size=sm color=positive"
                            )

                        def confirm_del_om(item=mo_item):
                            with ui.dialog() as ddlg, ui.card().classes("p-5 w-96"):
                                ui.label(f"Hapus Form Order Material '{item.no_order}'?").classes("font-bold")
                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=ddlg.close).props("flat")

                                    def do_del_om():
                                        ok, msg = services.hapus_order_material(user, item.id)
                                        ui.notify(msg, type="positive" if ok else "negative")
                                        ddlg.close()
                                        if ok:
                                            refresh_fn("order_material")

                                    ui.button("Hapus", color="red", on_click=do_del_om)
                            ddlg.open()

                        ui.button("Hapus", icon="delete", color="red", on_click=confirm_del_om).props("size=sm flat")


# --- 4C. MODUL PO SUPPLIER (STAF 1 & OWNER) ---
def tampil_modul_po_supplier(user: dict, refresh_fn):
    ui.label("Modul Purchase Order (PO) ke Supplier (Staf 1)").classes("text-xl font-bold")
    ui.label("Buat PO pembelian material/jasa kepada supplier, export Form Jadi (Excel .xlsx) / PDF Kop, dan pantau pembayaran & pengiriman.").classes("text-xs text-gray-500 mb-4")

    with Session(models.engine) as session:
        sup_orders = session.exec(select(PurchaseOrderSupplier).order_by(PurchaseOrderSupplier.id.desc())).all()
        cust_po_list = [p.no_po for p in session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()]

    master_suppliers = services.daftar_supplier()
    master_sup_map = {ms.nama_supplier: ms for ms in master_suppliers}
    master_sup_names = list(master_sup_map.keys())
    open_material_orders = services.daftar_order_material(status="Diminta")
    mo_by_label = {
        f"{m.no_order}{' [URGENT]' if m.show_urgent else ''} — {m.ringkasan_material}": m
        for m in open_material_orders
    }

    with ui.expansion("Buat PO Baru ke Supplier", icon="add_shopping_cart", value=True).classes("w-full bg-white shadow mb-4"):
        selected_mo_ref = {"no_order": ""}
        if mo_by_label:
            with ui.row().classes("w-full items-center gap-2 mb-3 bg-indigo-50 border border-indigo-200 rounded p-2.5 flex-wrap"):
                ui.icon("inventory_2").classes("text-indigo-700 text-lg")
                ui.label("Salin dari Form Order Material (PPIC):").classes("text-xs font-bold text-indigo-900")
                mo_copy_sel = ui.select(
                    options=list(mo_by_label.keys()),
                    label="Pilih Form Order Material (Diminta)",
                    clearable=True,
                ).classes("w-96").props("outlined dense bg-white")

                def do_copy_from_mo():
                    mo_obj = mo_by_label.get(mo_copy_sel.value or "")
                    if not mo_obj:
                        ui.notify("Pilih Form Order Material terlebih dahulu.", type="warning")
                        return
                    selected_mo_ref["no_order"] = mo_obj.no_order
                    no_om_asal_in.set_value(mo_obj.no_order)
                    if mo_obj.referensi_po_customer:
                        if not cust_po_list or mo_obj.referensi_po_customer in cust_po_list:
                            ref_po_c.set_value(mo_obj.referensi_po_customer)
                    sup_items_editor["set_items"](services.order_material_ke_po_items(mo_obj))
                    update_preview_sup()
                    ui.notify(
                        f"Material dari '{mo_obj.no_order}' disalin! Silakan pilih Supplier & isi harga satuan.",
                        type="positive",
                    )

                ui.button("Salin Item Material", icon="content_copy", on_click=do_copy_from_mo).props(
                    "size=sm color=indigo"
                )

        with ui.row().classes("w-full gap-2 flex-wrap"):
            no_po_sup = ui.input("No. PO Supplier (mis. PO-SUP-001)").classes("w-56").props("outlined dense")
            no_om_asal_in = ui.input("Ref. Order Material (Opsional)").classes("w-52").props("outlined dense")
            if master_sup_names:
                def on_pick_master_sup(e):
                    ms = master_sup_map.get(e.value or "")
                    if ms:
                        nama_sup.set_value(ms.nama_supplier)
                        kontak_txt = " / ".join(p for p in (ms.pic, ms.telepon) if p)
                        kontak_sup.set_value(kontak_txt)
                        alamat_sup_in.set_value(ms.alamat or "")

                ui.select(
                    options=master_sup_names,
                    label="Pilih dari Master Supplier",
                    on_change=on_pick_master_sup,
                    clearable=True,
                ).classes("w-64").props("outlined dense")
            nama_sup = ui.input("Nama Supplier").classes("w-60").props("outlined dense")
            kontak_sup = ui.input("Kontak / PIC / Telp Supplier").classes("w-56").props("outlined dense")
            if cust_po_list:
                ref_po_c = ui.select(options=cust_po_list, label="Ref. PO Customer (Opsional)", clearable=True).classes("w-52").props("outlined dense")
            else:
                ref_po_c = ui.input("Ref. PO Customer (Opsional)").classes("w-52").props("outlined dense")

        alamat_sup_in = ui.input("Alamat Supplier (otomatis dari Master Supplier)").classes("w-full mt-2").props("outlined dense")

        preview_sup = ui.label("Subtotal: Rp 0 | +PPN: Rp 0 => Total PO Supplier: Rp 0").classes(
            "text-sm font-semibold text-blue-700 mt-1"
        )

        def update_preview_sup():
            try:
                t = sup_items_editor["get_totals"]()
                sub = t["subtotal"]
                ppn_p = float(ppn_s.value or 0.0)
                ppn_v = round(sub * (ppn_p / 100.0), 2)
                tot_v = round(sub + ppn_v, 2)
                preview_sup.set_text(
                    f"{t['count']} item (Qty {t['total_qty']}) | Subtotal: Rp {sub:,.0f} | +PPN: Rp {ppn_v:,.0f} => Total PO Supplier: Rp {tot_v:,.0f}"
                )
            except (TypeError, ValueError):
                preview_sup.set_text("Estimasi Total PO Supplier: -")

        sup_items_editor = _build_po_items_editor(on_change=update_preview_sup, item_label="Nama Barang / Material / Jasa")

        with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
            ppn_s = ui.number("PPN (%)", value=0.0, min=0, max=100).classes("w-28").props("outlined dense")
            bayar_s = ui.number("DP / Bayar Awal (Rp)", value=0, min=0).classes("w-44").props("outlined dense")
            jt_s = ui.input("Jatuh Tempo (YYYY-MM-DD)", value=str(date.today())).classes("w-44").props("outlined dense")

        ppn_s.on_value_change(lambda _: update_preview_sup())

        def simpan_po_sup():
            po_sup, msg = services.buat_po_supplier(
                user,
                {
                    "no_po_supplier": no_po_sup.value or "",
                    "no_order_material_asal": (no_om_asal_in.value or selected_mo_ref["no_order"] or "").strip(),
                    "nama_supplier": nama_sup.value or "",
                    "kontak_supplier": kontak_sup.value or "",
                    "alamat_supplier": alamat_sup_in.value or "",
                    "referensi_po_customer": ref_po_c.value or "",
                    "items": sup_items_editor["get_items"](),
                    "ppn_persen": ppn_s.value if ppn_s.value is not None else 0.0,
                    "dibayar": bayar_s.value if bayar_s.value is not None else 0.0,
                    "jatuh_tempo": jt_s.value or "",
                },
            )
            ui.notify(msg, type="positive" if po_sup else "negative")
            if po_sup:
                refresh_fn("po_supplier")

        ui.button("Simpan PO Supplier", icon="save", on_click=simpan_po_sup).classes("mt-3 bg-blue-600 text-white")

    cols = [
        {"name": "no_po_supplier", "label": "No. PO Supplier", "field": "no_po_supplier", "sortable": True, "align": "left"},
        {"name": "no_order_material_asal", "label": "Ref. Order Material", "field": "no_order_material_asal", "sortable": True, "align": "left"},
        {"name": "nama_supplier", "label": "Supplier", "field": "nama_supplier", "sortable": True, "align": "left"},
        {"name": "deskripsi_barang", "label": "Barang / Material", "field": "deskripsi_barang", "align": "left"},
        {"name": "spesifikasi_produk", "label": "Spesifikasi Produk", "field": "spesifikasi_produk", "align": "left"},
        {"name": "jml_item", "label": "Item", "field": "jml_item", "align": "center"},
        {"name": "qty", "label": "Total Qty", "field": "qty", "align": "center"},
        {"name": "jatuh_tempo", "label": "Jatuh Tempo", "field": "jatuh_tempo", "sortable": True, "align": "center"},
        {"name": "total_nilai", "label": "Total PO", "field": "total_nilai", "align": "right"},
        {"name": "sisa", "label": "Sisa Tagihan", "field": "sisa", "align": "right"},
        {"name": "status_bayar", "label": "Bayar", "field": "status_bayar", "align": "center"},
        {"name": "status_barang", "label": "Barang", "field": "status_barang", "align": "center"},
    ]
    rows = [
        {
            "id": s.id,
            "no_po_supplier": s.no_po_supplier,
            "no_order_material_asal": getattr(s, "no_order_material_asal", "") or "-",
            "nama_supplier": s.nama_supplier,
            "deskripsi_barang": s.deskripsi_barang,
            "spesifikasi_produk": s.spesifikasi_produk or "-",
            "jml_item": f"{len(services.get_po_supplier_items(s))} item",
            "qty": f"{s.qty} {s.satuan}",
            "jatuh_tempo": s.jatuh_tempo.strftime("%d-%m-%Y"),
            "total_nilai": f"Rp {s.total_nilai:,.0f}",
            "sisa": f"Rp {max(0.0, s.total_nilai - s.dibayar):,.0f}",
            "status_bayar": s.status_bayar,
            "status_barang": s.status_barang,
        }
        for s in sup_orders
    ]
    search_sup = ui.input("Cari PO Supplier / Nama Supplier / Spesifikasi...").classes("w-80 mb-2").props("outlined dense clearable")
    tbl_sup = ui.table(columns=cols, rows=rows, row_key="id", pagination=10).classes("w-full mb-4")
    search_sup.bind_value_to(tbl_sup, "filter")

    if sup_orders:
        ui.label("Aksi PO Supplier (Cetak PDF, Edit, Hapus, Pembayaran & Status Penerimaan)").classes("font-bold mt-2 mb-2")
        for s in sup_orders:
            sisa_s = max(0.0, round(s.total_nilai - s.dibayar, 2))
            s_items = services.get_po_supplier_items(s)
            with ui.card().classes("w-full p-3 mb-2"):
                with ui.row().classes("w-full justify-between items-start flex-wrap gap-2"):
                    with ui.column().classes("gap-0 flex-1 min-w-[260px]"):
                        ui.label(
                            f"{s.no_po_supplier} - {s.nama_supplier} ({len(s_items)} item, Total Qty: {s.qty} {s.satuan})"
                        ).classes("font-semibold text-sm")
                        ui.label(
                            f"Total: Rp {s.total_nilai:,.0f} (PPN {s.ppn_persen:g}%) | Dibayar: Rp {s.dibayar:,.0f} | Sisa: Rp {sisa_s:,.0f} | "
                            f"Jatuh Tempo: {s.jatuh_tempo.strftime('%d-%m-%Y')}"
                        ).classes("text-xs text-gray-500")
                        _render_po_items_preview(s_items, show_prices=True)

                    with ui.row().classes("items-center gap-2 flex-wrap"):
                        def cetak_po_sup_form(item=s):
                            xlsx_bytes = services.export_po_supplier_form_excel(item)
                            ui.download(xlsx_bytes, _download_filename("PO_SUP_FORM", item.no_po_supplier, ext="xlsx"))

                        def cetak_po_sup_pdf(item=s):
                            pdf_bytes = pdf_gen.generate_po_supplier_pdf(item)
                            ui.download(pdf_bytes, _download_filename("PO_SUP_KOP", item.no_po_supplier))

                        def cetak_sj_sup_form(item=s):
                            xlsx_bytes = services.export_surat_jalan_po_supplier_excel(item)
                            ui.download(xlsx_bytes, _download_filename("SJ_SUP_FORM", item.no_po_supplier, ext="xlsx"))

                        def cetak_sj_sup_kop(item=s):
                            pdf_bytes = pdf_gen.generate_surat_jalan_po_supplier_pdf(item, preprinted=False)
                            ui.download(pdf_bytes, _download_filename("SJ_SUP_KOP", item.no_po_supplier))

                        ui.button("Form Jadi (Excel)", icon="table_view", on_click=cetak_po_sup_form).props("size=sm color=primary")
                        ui.button("PDF Kop", icon="picture_as_pdf", on_click=cetak_po_sup_pdf).props("size=sm flat color=primary")
                        ui.button("SJ Form (Excel)", icon="local_shipping", on_click=cetak_sj_sup_form).props("size=sm color=amber")
                        ui.button("SJ Kop", icon="picture_as_pdf", on_click=cetak_sj_sup_kop).props("size=sm flat color=amber")

                        def buka_edit_sup(item=s):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-[920px] max-w-[95vw] max-h-[90vh] overflow-y-auto"):
                                ui.label(f"Edit PO Supplier — {item.no_po_supplier}").classes("text-lg font-bold mb-2")
                                with ui.row().classes("w-full gap-2 flex-wrap"):
                                    es_no = ui.input("No. PO Supplier", value=item.no_po_supplier).classes("w-52").props("outlined dense")
                                    if master_sup_names:
                                        def on_pick_edit_ms(e):
                                            ms = master_sup_map.get(e.value or "")
                                            if ms:
                                                es_sup.set_value(ms.nama_supplier)
                                                es_kontak.set_value(" / ".join(p for p in (ms.pic, ms.telepon) if p))
                                                es_alamat.set_value(ms.alamat or "")

                                        ui.select(
                                            options=master_sup_names,
                                            label="Pilih dari Master Supplier",
                                            on_change=on_pick_edit_ms,
                                            clearable=True,
                                        ).classes("w-60").props("outlined dense")
                                    es_sup = ui.input("Nama Supplier", value=item.nama_supplier).classes("w-60").props("outlined dense")
                                    es_kontak = ui.input("Kontak / PIC / Telp Supplier", value=item.kontak_supplier).classes("w-56").props("outlined dense")
                                    es_ref = ui.input("Ref. PO Customer", value=item.referensi_po_customer).classes("w-48").props("outlined dense")

                                es_alamat = ui.input(
                                    "Alamat Supplier",
                                    value=getattr(item, "alamat_supplier", "") or services.cari_alamat_supplier(item.nama_supplier),
                                ).classes("w-full mt-2").props("outlined dense")

                                es_prev = ui.label("").classes("text-sm font-semibold text-blue-700 mt-1")

                                def _upd_es_prev():
                                    t = es_editor["get_totals"]()
                                    sub = t["subtotal"]
                                    ppn_v = round(sub * (float(es_ppn.value or 0.0) / 100.0), 2)
                                    es_prev.set_text(
                                        f"{t['count']} item (Qty {t['total_qty']}) | Subtotal: Rp {sub:,.0f} | +PPN: Rp {ppn_v:,.0f} => Total: Rp {sub + ppn_v:,.0f}"
                                    )

                                es_editor = _build_po_items_editor(
                                    initial_items=services.get_po_supplier_items(item),
                                    on_change=_upd_es_prev,
                                    item_label="Nama Barang / Material / Jasa",
                                )

                                with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                                    es_ppn = ui.number("PPN (%)", value=item.ppn_persen, min=0, max=100).classes("w-28").props("outlined dense")
                                    es_bayar = ui.number("Sudah Dibayar (Rp)", value=item.dibayar, min=0).classes("w-48").props("outlined dense")
                                    es_jt = ui.input("Jatuh Tempo (YYYY-MM-DD)", value=str(item.jatuh_tempo)).classes("w-44").props("outlined dense")
                                    es_brg = ui.select(
                                        list(VALID_SUPPLIER_DELIVERY_STATUS),
                                        value=item.status_barang if item.status_barang in VALID_SUPPLIER_DELIVERY_STATUS else VALID_SUPPLIER_DELIVERY_STATUS[0],
                                        label="Status Barang",
                                    ).classes("w-44").props("outlined dense")

                                es_ppn.on_value_change(lambda _: _upd_es_prev())
                                _upd_es_prev()

                                def simpan_edit_sup():
                                    upd, msg = services.edit_po_supplier(
                                        user,
                                        item.id,
                                        {
                                            "no_po_supplier": es_no.value or "",
                                            "nama_supplier": es_sup.value or "",
                                            "kontak_supplier": es_kontak.value or "",
                                            "alamat_supplier": es_alamat.value or "",
                                            "referensi_po_customer": es_ref.value or "",
                                            "items": es_editor["get_items"](),
                                            "ppn_persen": es_ppn.value if es_ppn.value is not None else 0.0,
                                            "dibayar": es_bayar.value if es_bayar.value is not None else 0.0,
                                            "jatuh_tempo": es_jt.value or "",
                                            "status_barang": es_brg.value or item.status_barang,
                                        },
                                    )
                                    ui.notify(msg, type="positive" if upd else "negative")
                                    if upd:
                                        dlg.close()
                                        refresh_fn("po_supplier")

                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")
                                    ui.button("Simpan Perubahan", icon="save", color="primary", on_click=simpan_edit_sup)
                            dlg.open()

                        ui.button("Edit PO", icon="edit", color="amber", on_click=buka_edit_sup).props("size=sm")

                        if sisa_s > 0:
                            def buka_bayar_sup(item=s, sisa_val=sisa_s):
                                with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                    ui.label(f"Catat Bayar PO Supplier - {item.no_po_supplier}").classes("font-bold mb-1")
                                    ui.label(f"Supplier: {item.nama_supplier} | Sisa: Rp {sisa_val:,.0f}").classes("text-xs text-gray-600 mb-3")
                                    nom_b = ui.number("Nominal Bayar (Rp)", value=sisa_val, min=1, max=sisa_val).classes("w-full").props("outlined dense")

                                    def submit_bayar_sup():
                                        upd, msg = services.catat_pembayaran_supplier(user, item.id, nom_b.value)
                                        ui.notify(msg, type="positive" if upd else "negative")
                                        if upd:
                                            dlg.close()
                                            refresh_fn("po_supplier")

                                    with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                        ui.button("Batal", on_click=dlg.close).props("flat")
                                        ui.button("Simpan", color="primary", on_click=submit_bayar_sup)
                                dlg.open()

                            ui.button("Bayar Supplier", icon="payments", on_click=buka_bayar_sup).props("size=sm color=teal")

                        st_sel = ui.select(
                            list(VALID_SUPPLIER_DELIVERY_STATUS),
                            value=s.status_barang if s.status_barang in VALID_SUPPLIER_DELIVERY_STATUS else VALID_SUPPLIER_DELIVERY_STATUS[0],
                            label="Penerimaan",
                        ).classes("w-40").props("dense outlined")

                        def simpan_st_brg(item=s, sel=st_sel):
                            upd, msg = services.update_status_barang_supplier(user, item.id, sel.value)
                            ui.notify(msg, type="positive" if upd else "negative")
                            if upd:
                                refresh_fn("po_supplier")

                        ui.button("Update", icon="check", on_click=simpan_st_brg).props("size=sm color=indigo")

                        def confirm_del_sup(item=s):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label("Konfirmasi Hapus PO Supplier").classes("text-lg font-bold text-rose-700")
                                ui.label(
                                    f"Anda yakin ingin menghapus PO Supplier '{item.no_po_supplier}' ({item.nama_supplier}) secara permanen?"
                                ).classes("text-sm mt-2")
                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")

                                    def do_del_sup():
                                        ok, msg = services.hapus_po_supplier(user, item.id)
                                        ui.notify(msg, type="positive" if ok else "negative")
                                        dlg.close()
                                        if ok:
                                            refresh_fn("po_supplier")

                                    ui.button("Hapus Permanen", color="red", on_click=do_del_sup)
                            dlg.open()

                        ui.button("Hapus PO", icon="delete", color="red", on_click=confirm_del_sup).props("size=sm outline")


# --- 4D. MODUL REKAP PIUTANG SUPPLIER & CUSTOMER (STAF 1 & OWNER) ---
def tampil_modul_rekap_piutang(user: dict, refresh_fn):
    ui.label("Rekap Piutang Supplier & Piutang Customer (Staf 1)").classes("text-xl font-bold")
    ui.label(
        "Rekap tagihan supplier berdasarkan PO Supplier serta rekap piutang customer berdasarkan PO Masuk & Invoice."
    ).classes("text-xs text-gray-500 mb-4")

    rekap_sup = services.rekap_piutang_supplier()
    rekap_cust = services.rekap_piutang_customer()

    with ui.tabs().classes("w-full") as tabs:
        tab_sup = ui.tab(f"Rekap Piutang Supplier ({rekap_sup['belum_lunas_count']} Belum Lunas)", icon="store")
        tab_cust = ui.tab(f"Rekap Piutang Customer ({rekap_cust['belum_lunas_count']} Belum Lunas)", icon="groups")

    with ui.tab_panels(tabs, value=tab_sup).classes("w-full bg-transparent"):
        # --- TAB 1: REKAP PIUTANG SUPPLIER (BERDASARKAN PO SUPPLIER) ---
        with ui.tab_panel(tab_sup).classes("p-0 pt-4"):
            with ui.row().classes("w-full gap-4 mb-4 flex-wrap"):
                with ui.card().classes("p-4 w-56 border-l-4 border-indigo-600"):
                    ui.label("Total Nilai PO Supplier").classes("text-xs text-gray-500")
                    ui.label(f"Rp {rekap_sup['total_nilai']:,.0f}").classes("text-xl font-bold")
                with ui.card().classes("p-4 w-56 border-l-4 border-emerald-600"):
                    ui.label("Sudah Dibayar ke Supplier").classes("text-xs text-gray-500")
                    ui.label(f"Rp {rekap_sup['total_dibayar']:,.0f}").classes("text-xl font-bold text-emerald-700")
                with ui.card().classes("p-4 w-60 border-l-4 border-amber-600"):
                    ui.label("Sisa Tagihan Supplier").classes("text-xs text-gray-500")
                    ui.label(f"Rp {rekap_sup['total_sisa']:,.0f}").classes("text-xl font-bold text-amber-700")
                with ui.card().classes("p-4 w-52 border-l-4 border-rose-600"):
                    ui.label("PO Supplier Jatuh Tempo").classes("text-xs text-gray-500")
                    ui.label(f"{rekap_sup['overdue_count']} PO").classes("text-xl font-bold text-rose-700" if rekap_sup["overdue_count"] else "text-xl font-bold")

            ui.label("Ringkasan per Supplier").classes("font-bold mb-2")
            sup_agg_cols = [
                {"name": "nama_supplier", "label": "Nama Supplier", "field": "nama_supplier", "sortable": True, "align": "left"},
                {"name": "jumlah_po", "label": "Jumlah PO", "field": "jumlah_po", "align": "center"},
                {"name": "total_nilai", "label": "Total PO", "field": "total_nilai", "align": "right"},
                {"name": "dibayar", "label": "Sudah Dibayar", "field": "dibayar", "align": "right"},
                {"name": "sisa", "label": "Sisa Tagihan", "field": "sisa", "align": "right"},
            ]
            sup_agg_rows = [
                {
                    "nama_supplier": r["nama_supplier"],
                    "jumlah_po": r["jumlah_po"],
                    "total_nilai": f"Rp {r['total_nilai']:,.0f}",
                    "dibayar": f"Rp {r['dibayar']:,.0f}",
                    "sisa": f"Rp {r['sisa']:,.0f}",
                }
                for r in rekap_sup["per_supplier"]
            ]
            ui.table(columns=sup_agg_cols, rows=sup_agg_rows, row_key="nama_supplier", pagination=10).classes("w-full mb-5")

            ui.label("Rincian PO Supplier").classes("font-bold mb-2")
            sup_det_cols = [
                {"name": "no_po_supplier", "label": "No. PO Supplier", "field": "no_po_supplier", "sortable": True, "align": "left"},
                {"name": "no_order_material_asal", "label": "Ref. Order Material", "field": "no_order_material_asal", "sortable": True, "align": "left"},
                {"name": "nama_supplier", "label": "Supplier", "field": "nama_supplier", "sortable": True, "align": "left"},
                {"name": "jatuh_tempo", "label": "Jatuh Tempo", "field": "jatuh_tempo", "sortable": True, "align": "center"},
                {"name": "total_nilai", "label": "Total PO", "field": "total_nilai", "align": "right"},
                {"name": "dibayar", "label": "Dibayar", "field": "dibayar", "align": "right"},
                {"name": "sisa", "label": "Sisa Tagihan", "field": "sisa", "align": "right"},
                {"name": "status_bayar", "label": "Status", "field": "status_bayar", "align": "center"},
            ]
            sup_det_rows = [
                {
                    "id": d["id"],
                    "no_po_supplier": d["no_po_supplier"],
                    "no_order_material_asal": d.get("no_order_material_asal") or "-",
                    "nama_supplier": d["nama_supplier"],
                    "jatuh_tempo": d["jatuh_tempo"] + (" [JT]" if d["overdue"] else ""),
                    "total_nilai": f"Rp {d['total_nilai']:,.0f}",
                    "dibayar": f"Rp {d['dibayar']:,.0f}",
                    "sisa": f"Rp {d['sisa']:,.0f}",
                    "status_bayar": d["status_bayar"],
                }
                for d in rekap_sup["details"]
            ]
            search_rs = ui.input("Cari PO Supplier / Order Material / Supplier...").classes("w-80 mb-2").props("outlined dense clearable")
            tbl_rs = ui.table(columns=sup_det_cols, rows=sup_det_rows, row_key="id", pagination=10).classes("w-full mb-4")
            search_rs.bind_value_to(tbl_rs, "filter")

            for d in [x for x in rekap_sup["details"] if x["sisa"] > 0]:
                with ui.row().classes("w-full justify-between items-center border-b py-1.5 flex-wrap gap-2"):
                    om_tag = f" | OM: {d['no_order_material_asal']}" if d.get("no_order_material_asal") else ""
                    ui.label(
                        f"{d['no_po_supplier']}{om_tag} ({d['nama_supplier']}) | Sisa: Rp {d['sisa']:,.0f} | Jatuh Tempo: {d['jatuh_tempo']}"
                    ).classes("text-xs font-semibold text-rose-700" if d["overdue"] else "text-xs")
                    with ui.row().classes("gap-1"):
                        def bayar_cepat_sup(item=d["obj"], sisa_val=d["sisa"]):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label(f"Catat Pembayaran - {item.no_po_supplier}").classes("font-bold mb-1")
                                nom = ui.number("Nominal Bayar (Rp)", value=sisa_val, min=1, max=sisa_val).classes("w-full").props("outlined dense")

                                def go_pay():
                                    upd, msg = services.catat_pembayaran_supplier(user, item.id, nom.value)
                                    ui.notify(msg, type="positive" if upd else "negative")
                                    if upd:
                                        dlg.close()
                                        refresh_fn("rekap_piutang")

                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")
                                    ui.button("Simpan", color="primary", on_click=go_pay)
                            dlg.open()

                        ui.button("Bayar", icon="payments", color="teal", on_click=bayar_cepat_sup).props("size=xs")
                        ui.button(
                            "Form Excel",
                            icon="table_view",
                            on_click=lambda it=d["obj"]: ui.download(
                                services.export_po_supplier_form_excel(it), _download_filename("PO_SUP_FORM", it.no_po_supplier, ext="xlsx")
                            ),
                        ).props("size=xs color=primary")
                        ui.button(
                            "PDF Kop",
                            icon="picture_as_pdf",
                            on_click=lambda it=d["obj"]: ui.download(
                                pdf_gen.generate_po_supplier_pdf(it), _download_filename("PO_SUP_KOP", it.no_po_supplier)
                            ),
                        ).props("size=xs flat color=primary")

        # --- TAB 2: REKAP PIUTANG CUSTOMER (BERDASARKAN PO MASUK & INVOICE) ---
        with ui.tab_panel(tab_cust).classes("p-0 pt-4"):
            with ui.row().classes("w-full gap-4 mb-4 flex-wrap"):
                with ui.card().classes("p-4 w-56 border-l-4 border-indigo-600"):
                    ui.label("Total Nilai PO Customer").classes("text-xs text-gray-500")
                    ui.label(f"Rp {rekap_cust['total_nilai']:,.0f}").classes("text-xl font-bold")
                with ui.card().classes("p-4 w-56 border-l-4 border-emerald-600"):
                    ui.label("Sudah Terbayar (DP/Lunas)").classes("text-xs text-gray-500")
                    ui.label(f"Rp {rekap_cust['total_terbayar']:,.0f}").classes("text-xl font-bold text-emerald-700")
                with ui.card().classes("p-4 w-60 border-l-4 border-amber-600"):
                    ui.label("Total Sisa Piutang Customer").classes("text-xs text-gray-500")
                    ui.label(f"Rp {rekap_cust['total_piutang']:,.0f}").classes("text-xl font-bold text-amber-700")
                with ui.card().classes("p-4 w-52 border-l-4 border-rose-600"):
                    ui.label("PO Lewat Deadline (Belum Lunas)").classes("text-xs text-gray-500")
                    ui.label(f"{rekap_cust['overdue_count']} PO").classes("text-xl font-bold text-rose-700" if rekap_cust["overdue_count"] else "text-xl font-bold")

            ui.label("Ringkasan Piutang per Customer").classes("font-bold mb-2")
            cust_agg_cols = [
                {"name": "nama_klien", "label": "Nama Customer / Klien", "field": "nama_klien", "sortable": True, "align": "left"},
                {"name": "jumlah_po", "label": "Jumlah PO", "field": "jumlah_po", "align": "center"},
                {"name": "total_nilai", "label": "Total Nilai PO", "field": "total_nilai", "align": "right"},
                {"name": "terbayar", "label": "Terbayar", "field": "terbayar", "align": "right"},
                {"name": "sisa_piutang", "label": "Sisa Piutang", "field": "sisa_piutang", "align": "right"},
            ]
            cust_agg_rows = [
                {
                    "nama_klien": r["nama_klien"],
                    "jumlah_po": r["jumlah_po"],
                    "total_nilai": f"Rp {r['total_nilai']:,.0f}",
                    "terbayar": f"Rp {r['terbayar']:,.0f}",
                    "sisa_piutang": f"Rp {r['sisa_piutang']:,.0f}",
                }
                for r in rekap_cust["per_customer"]
            ]
            ui.table(columns=cust_agg_cols, rows=cust_agg_rows, row_key="nama_klien", pagination=10).classes("w-full mb-5")

            ui.label("Rincian Piutang PO Masuk & Invoice").classes("font-bold mb-2")
            cust_det_cols = [
                {"name": "no_po", "label": "No. PO", "field": "no_po", "sortable": True, "align": "left"},
                {"name": "nama_klien", "label": "Customer", "field": "nama_klien", "sortable": True, "align": "left"},
                {"name": "deadline", "label": "Deadline", "field": "deadline", "sortable": True, "align": "center"},
                {"name": "total_nilai", "label": "Nilai PO", "field": "total_nilai", "align": "right"},
                {"name": "terbayar", "label": "Terbayar", "field": "terbayar", "align": "right"},
                {"name": "sisa_piutang", "label": "Sisa Piutang", "field": "sisa_piutang", "align": "right"},
                {"name": "status_bayar", "label": "Status", "field": "status_bayar", "align": "center"},
            ]
            cust_det_rows = [
                {
                    "id": d["id"],
                    "no_po": d["no_po"],
                    "nama_klien": d["nama_klien"],
                    "deadline": d["deadline"] + (" [OVERDUE]" if d["overdue"] else ""),
                    "total_nilai": f"Rp {d['total_nilai']:,.0f}",
                    "terbayar": f"Rp {d['terbayar']:,.0f}",
                    "sisa_piutang": f"Rp {d['sisa_piutang']:,.0f}",
                    "status_bayar": d["status_bayar"],
                }
                for d in rekap_cust["details"]
            ]
            search_rc = ui.input("Cari No. PO / Customer...").classes("w-72 mb-2").props("outlined dense clearable")
            tbl_rc = ui.table(columns=cust_det_cols, rows=cust_det_rows, row_key="id", pagination=10).classes("w-full mb-4")
            search_rc.bind_value_to(tbl_rc, "filter")

            for d in [x for x in rekap_cust["details"] if x["sisa_piutang"] > 0]:
                with ui.row().classes("w-full justify-between items-center border-b py-1.5 flex-wrap gap-2"):
                    ui.label(
                        f"{d['no_po']} ({d['nama_klien']}) | Sisa Piutang: Rp {d['sisa_piutang']:,.0f} | Deadline: {d['deadline']}"
                    ).classes("text-xs font-semibold text-rose-700" if d["overdue"] else "text-xs")
                    with ui.row().classes("gap-1"):
                        def bayar_cepat_cust(item=d["obj"], sisa_val=d["sisa_piutang"]):
                            with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                                ui.label(f"Catat Pelunasan Customer - {item.no_po}").classes("font-bold mb-1")
                                nom = ui.number("Nominal Pembayaran (Rp)", value=sisa_val, min=1, max=sisa_val).classes("w-full").props("outlined dense")

                                def go_pay_c():
                                    upd, msg = services.catat_pembayaran(user, item.id, nom.value)
                                    ui.notify(msg, type="positive" if upd else "negative")
                                    if upd:
                                        dlg.close()
                                        refresh_fn("rekap_piutang")

                                with ui.row().classes("w-full justify-end gap-2 mt-4"):
                                    ui.button("Batal", on_click=dlg.close).props("flat")
                                    ui.button("Simpan", color="primary", on_click=go_pay_c)
                            dlg.open()

                        ui.button("Catat Bayar", icon="payments", color="teal", on_click=bayar_cepat_cust).props("size=xs")
                        ui.button(
                            "Inv Excel",
                            icon="table_view",
                            on_click=lambda it=d["obj"]: ui.download(
                                services.export_invoice_form_excel(it), _download_filename("INV_FORM", it.no_po, ext="xlsx")
                            ),
                        ).props("size=xs color=green")
                        ui.button(
                            "Inv Kop",
                            icon="receipt",
                            on_click=lambda it=d["obj"]: ui.download(
                                pdf_gen.generate_dokumen_pdf(it, "INVOICE"), _download_filename("INV_KOP", it.no_po)
                            ),
                        ).props("size=xs flat color=green")


# --- 4B. MODUL KAS HARIAN (STAF 1 / SALES & OWNER) ---
def tampil_modul_kas_harian(user: dict, refresh_fn):
    summary = services.ringkasan_akuntansi_global()
    tx_list = services.daftar_transaksi_kas()

    with ui.row().classes("w-full justify-between items-center mb-4 flex-wrap gap-2"):
        with ui.column().classes("gap-0"):
            ui.label("Manajemen Akuntansi — Kas Harian (Staf 1)").classes("text-xl font-bold")
            ui.label("Pencatatan pemasukan dan pengeluaran uang kas harian; otomatis tersinkron ke Akuntansi Global (Staf 2).").classes("text-xs text-gray-500")

        def cetak_pdf_kas():
            pdf_bytes = pdf_gen.generate_laporan_kas_pdf(tx_list, summary, judul="BUKU KAS HARIAN")
            ui.download(pdf_bytes, f"Buku_Kas_Harian_{date.today().strftime('%Y%m%d')}.pdf")

        ui.button("Cetak PDF Buku Kas", icon="picture_as_pdf", on_click=cetak_pdf_kas).props("color=primary size=sm")

    # KPI Kas Harian
    with ui.row().classes("w-full gap-4 mb-4 flex-wrap"):
        with ui.card().classes("p-4 w-56 border-l-4 border-emerald-600"):
            ui.label("Pemasukan Hari Ini").classes("text-xs text-gray-500")
            ui.label(f"Rp {summary['pemasukan_hari_ini']:,.0f}").classes("text-xl font-bold text-emerald-700")
        with ui.card().classes("p-4 w-56 border-l-4 border-rose-600"):
            ui.label("Pengeluaran Hari Ini").classes("text-xs text-gray-500")
            ui.label(f"Rp {summary['pengeluaran_hari_ini']:,.0f}").classes("text-xl font-bold text-rose-700")
        with ui.card().classes("p-4 w-60 border-l-4 border-blue-600"):
            ui.label("Saldo Kas Berjalan").classes("text-xs text-gray-500")
            saldo_cls = "text-blue-700" if summary["saldo_bersih"] >= 0 else "text-rose-700"
            ui.label(f"Rp {summary['saldo_bersih']:,.0f}").classes(f"text-xl font-bold {saldo_cls}")
        with ui.card().classes("p-4 w-56 border-l-4 border-amber-500"):
            ui.label("Menunggu Verifikasi Staf 2").classes("text-xs text-gray-500")
            ui.label(f"{summary['pending_verifikasi']} Transaksi").classes("text-xl font-bold")

    with Session(models.engine) as session:
        po_numbers = [p.no_po for p in session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()]

    # Form Input Kas Harian
    with ui.expansion("Catat Pemasukan / Pengeluaran Kas Harian", icon="add_card", value=True).classes("w-full bg-white shadow mb-4"):
        with ui.row().classes("w-full gap-2 flex-wrap"):
            tgl_in = ui.input("Tanggal (YYYY-MM-DD)", value=str(date.today())).classes("w-44").props("outlined dense")
            jenis_sel = ui.select(list(VALID_KAS_JENIS), value="Pengeluaran", label="Jenis Transaksi").classes("w-44").props("outlined dense")
            kat_sel = ui.select(list(VALID_KAS_KATEGORI), value="Operasional Harian", label="Kategori").classes("w-60").props("outlined dense")
            metode_sel = ui.select(list(VALID_KAS_METODE), value="Tunai / Kas", label="Metode Bayar").classes("w-44").props("outlined dense")
            nom_in = ui.number("Nominal (Rp)", value=0, min=0).classes("w-48").props("outlined dense")
        with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
            ket_in = ui.input("Keterangan Transaksi (mis. Beli bahan baku, ongkir, terima uang muka tunai)").classes("flex-1 min-w-[260px]").props("outlined dense")
            ref_po_in = ui.select(options=po_numbers, label="Ref. No. PO (Opsional)", clearable=True).classes("w-56").props("outlined dense") if po_numbers else ui.input("Ref. No. PO (Opsional)").classes("w-56").props("outlined dense")

        def simpan_kas():
            tx, msg = services.buat_transaksi_kas(
                user,
                {
                    "tanggal": tgl_in.value or "",
                    "jenis": jenis_sel.value or "",
                    "kategori": kat_sel.value or "",
                    "metode_bayar": metode_sel.value or "Tunai / Kas",
                    "nominal": nom_in.value,
                    "keterangan": ket_in.value or "",
                    "referensi_po": ref_po_in.value or "",
                    "sumber": "Kas Harian",
                },
            )
            ui.notify(msg, type="positive" if tx else "negative")
            if tx:
                refresh_fn("kas_harian")

        ui.button("Simpan Transaksi Kas", icon="save", on_click=simpan_kas).classes("mt-3 bg-blue-600 text-white")

    cols = [
        {"name": "tanggal_str", "label": "Tanggal", "field": "tanggal_str", "sortable": True, "align": "center"},
        {"name": "jenis", "label": "Jenis", "field": "jenis", "sortable": True, "align": "center"},
        {"name": "kategori", "label": "Kategori", "field": "kategori", "sortable": True, "align": "left"},
        {"name": "metode_bayar", "label": "Metode", "field": "metode_bayar", "align": "center"},
        {"name": "keterangan", "label": "Keterangan", "field": "keterangan", "align": "left"},
        {"name": "pemasukan", "label": "Pemasukan", "field": "pemasukan", "align": "right"},
        {"name": "pengeluaran", "label": "Pengeluaran", "field": "pengeluaran", "align": "right"},
        {"name": "saldo_berjalan", "label": "Saldo", "field": "saldo_berjalan", "align": "right"},
        {"name": "status_verifikasi", "label": "Verifikasi", "field": "status_verifikasi", "align": "center"},
    ]
    rows = [
        {
            "id": t["id"],
            "tanggal_str": t["tanggal_str"],
            "jenis": t["jenis"],
            "kategori": t["kategori"],
            "metode_bayar": t["metode_bayar"],
            "keterangan": t["keterangan"] + (f" [PO: {t['referensi_po']}]" if t["referensi_po"] != "-" else ""),
            "pemasukan": f"Rp {t['pemasukan']:,.0f}" if t["pemasukan"] else "-",
            "pengeluaran": f"Rp {t['pengeluaran']:,.0f}" if t["pengeluaran"] else "-",
            "saldo_berjalan": f"Rp {t['saldo_berjalan']:,.0f}",
            "status_verifikasi": t["status_verifikasi"],
        }
        for t in tx_list
    ]
    search_kas = ui.input("Cari transaksi kas (keterangan / kategori / jenis)...").classes("w-80 mb-2").props("outlined dense clearable")
    tbl_kas = ui.table(columns=cols, rows=rows, row_key="id", pagination=15).classes("w-full mb-4")
    search_kas.bind_value_to(tbl_kas, "filter")

    deletable = [
        t for t in tx_list
        if user.get("role") == "owner"
        or (t["status_verifikasi"] == "Pending" and t["dicatat_oleh"] == user.get("username"))
    ]
    if deletable:
        ui.label("Kelola Transaksi Pending (Belum Diverifikasi Staf 2)").classes("font-bold mt-2 mb-2 text-sm text-gray-700")
        for t in deletable[:15]:
            with ui.row().classes("items-center gap-2 mb-1"):
                ui.label(
                    f"[{t['tanggal_str']}] {t['jenis']} Rp {t['nominal']:,.0f} - {t['keterangan']} ({t['status_verifikasi']})"
                ).classes("text-xs")

                def hapus_tx(tx_id=t["id"]):
                    ok, msg = services.hapus_transaksi_kas(user, tx_id)
                    ui.notify(msg, type="positive" if ok else "negative")
                    if ok:
                        refresh_fn("kas_harian")

                ui.button("Hapus", icon="delete", color="red", on_click=hapus_tx).props("size=xs flat")


# --- 4C. MODUL AKUNTANSI GLOBAL (STAF 2 / ADMIN 2 & OWNER) ---
def tampil_modul_akuntansi_global(user: dict, refresh_fn):
    periode_state = {"value": "Semua"}

    ui.label("Manajemen Akuntansi Global (Admin / Staf 2)").classes("text-xl font-bold")
    ui.label("Konsolidasi seluruh Kas Harian Staf 1, Jurnal Global, Piutang PO, HPP Produksi, dan Pajak PPh 21.").classes("text-xs text-gray-500 mb-4")

    # Ambil daftar periode tersedia dari transaksi & PO
    all_tx_raw = services.daftar_transaksi_kas()
    available_periods = sorted({t["periode"] for t in all_tx_raw} | {date.today().strftime("%Y-%m")}, reverse=True)
    period_options = ["Semua"] + available_periods

    body_container = ui.column().classes("w-full")

    def render_body():
        body_container.clear()
        cur_periode = periode_state["value"]
        filter_arg = None if cur_periode == "Semua" else cur_periode
        summary = services.ringkasan_akuntansi_global(filter_arg)
        tx_list = services.daftar_transaksi_kas(filter_arg)

        with body_container:
            # Toolbar Periode & Export
            with ui.row().classes("w-full justify-between items-center mb-4 flex-wrap gap-2"):
                ui.select(
                    options=period_options,
                    value=cur_periode,
                    label="Filter Periode Akuntansi",
                    on_change=lambda e: (periode_state.update({"value": e.value or "Semua"}), render_body()),
                ).classes("w-56").props("outlined dense")

                with ui.row().classes("gap-2 flex-wrap"):
                    def dl_excel_global():
                        xlsx_bytes, msg = services.export_akuntansi_global_excel(user, filter_arg)
                        if xlsx_bytes:
                            fname_p = (filter_arg or "Semua").replace("-", "")
                            ui.download(xlsx_bytes, f"Akuntansi_Global_{fname_p}.xlsx")
                            ui.notify(msg, type="positive")
                        else:
                            ui.notify(msg, type="negative")

                    def dl_pdf_global():
                        pdf_bytes = pdf_gen.generate_laporan_kas_pdf(tx_list, summary, judul="LAPORAN AKUNTANSI GLOBAL")
                        fname_p = (filter_arg or "Semua").replace("-", "")
                        ui.download(pdf_bytes, f"Akuntansi_Global_{fname_p}.pdf")

                    ui.button("Export Excel (.xlsx)", icon="download", on_click=dl_excel_global).props("color=green size=sm")
                    ui.button("Cetak PDF Laporan", icon="picture_as_pdf", on_click=dl_pdf_global).props("color=primary size=sm")

            # KPI Ringkasan Arus Kas & Keuangan Global
            with ui.row().classes("w-full gap-3 mb-4 flex-wrap"):
                with ui.card().classes("p-3 w-52 border-l-4 border-emerald-600"):
                    ui.label("Total Pemasukan Kas/Bank").classes("text-xs text-gray-500")
                    ui.label(f"Rp {summary['total_pemasukan']:,.0f}").classes("text-lg font-bold text-emerald-700")
                with ui.card().classes("p-3 w-52 border-l-4 border-rose-600"):
                    ui.label("Total Pengeluaran Kas/Bank").classes("text-xs text-gray-500")
                    ui.label(f"Rp {summary['total_pengeluaran']:,.0f}").classes("text-lg font-bold text-rose-700")
                with ui.card().classes("p-3 w-56 border-l-4 border-blue-700"):
                    ui.label("Saldo Bersih (Tunai + Bank)").classes("text-xs text-gray-500")
                    ui.label(f"Rp {summary['saldo_bersih']:,.0f}").classes("text-lg font-bold text-blue-700")
                    ui.label(f"Tunai: Rp {summary['saldo_tunai']:,.0f} | Bank: Rp {summary['saldo_bank']:,.0f}").classes("text-[11px] text-gray-500")
                with ui.card().classes("p-3 w-52 border-l-4 border-indigo-600"):
                    ui.label("Omzet PO / Piutang Customer").classes("text-xs text-gray-500")
                    ui.label(f"Rp {summary['total_omzet_po']:,.0f}").classes("text-lg font-bold")
                    ui.label(f"Piutang: Rp {summary['total_piutang_po']:,.0f}").classes("text-[11px] text-amber-700 font-semibold")
                with ui.card().classes("p-3 w-52 border-l-4 border-orange-500"):
                    ui.label("PO Supplier / Sisa Tagihan").classes("text-xs text-gray-500")
                    ui.label(f"Rp {summary['total_po_supplier']:,.0f}").classes("text-lg font-bold")
                    ui.label(f"Sisa: Rp {summary['total_sisa_supplier']:,.0f}").classes("text-[11px] text-rose-700 font-semibold")
                with ui.card().classes("p-3 w-52 border-l-4 border-amber-500"):
                    ui.label("HPP Aktual & PPh 21").classes("text-xs text-gray-500")
                    ui.label(f"HPP: Rp {summary['total_hpp_aktual']:,.0f}").classes("text-sm font-bold")
                    ui.label(f"PPh 21: Rp {summary['total_pph21']:,.0f}").classes("text-xs text-gray-600")

            with ui.tabs().classes("w-full") as tabs:
                tab_jurnal = ui.tab(f"Buku Kas & Verifikasi ({summary['pending_verifikasi']} Pending)", icon="fact_check")
                tab_rekap = ui.tab("Rekap Kategori & Piutang PO", icon="pie_chart")

            with ui.tab_panels(tabs, value=tab_jurnal).classes("w-full bg-transparent"):
                # --- TAB 1: JURNAL GLOBAL & VERIFIKASI KAS STAF 1 ---
                with ui.tab_panel(tab_jurnal).classes("p-0 pt-4"):
                    with Session(models.engine) as session:
                        po_numbers = [p.no_po for p in session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()]

                    with ui.expansion("Input Transaksi Akuntansi / Jurnal Global (Otomatis Terverifikasi)", icon="post_add").classes("w-full bg-white shadow mb-4"):
                        with ui.row().classes("w-full gap-2 flex-wrap"):
                            tgl_g = ui.input("Tanggal (YYYY-MM-DD)", value=str(date.today())).classes("w-44").props("outlined dense")
                            jenis_g = ui.select(list(VALID_KAS_JENIS), value="Pengeluaran", label="Jenis").classes("w-40").props("outlined dense")
                            kat_g = ui.select(list(VALID_KAS_KATEGORI), value="Pajak & Administrasi", label="Kategori").classes("w-60").props("outlined dense")
                            met_g = ui.select(list(VALID_KAS_METODE), value="Transfer Bank", label="Metode").classes("w-44").props("outlined dense")
                            nom_g = ui.number("Nominal (Rp)", value=0, min=0).classes("w-48").props("outlined dense")
                        with ui.row().classes("w-full gap-2 mt-2 flex-wrap"):
                            ket_g = ui.input("Keterangan Jurnal Global (mis. Setor pajak, transfer gaji, bayar supplier)").classes("flex-1 min-w-[260px]").props("outlined dense")
                            ref_g = ui.select(options=po_numbers, label="Ref. No. PO (Opsional)", clearable=True).classes("w-56").props("outlined dense") if po_numbers else ui.input("Ref. No. PO (Opsional)").classes("w-56").props("outlined dense")

                        def simpan_jurnal_global():
                            tx, msg = services.buat_transaksi_kas(
                                user,
                                {
                                    "tanggal": tgl_g.value or "",
                                    "jenis": jenis_g.value or "",
                                    "kategori": kat_g.value or "",
                                    "metode_bayar": met_g.value or "Transfer Bank",
                                    "nominal": nom_g.value,
                                    "keterangan": ket_g.value or "",
                                    "referensi_po": ref_g.value or "",
                                    "sumber": "Akuntansi Global",
                                },
                            )
                            ui.notify(msg, type="positive" if tx else "negative")
                            if tx:
                                refresh_fn("akuntansi_global")

                        ui.button("Simpan Jurnal Global", icon="save", on_click=simpan_jurnal_global).classes("mt-3 bg-blue-600 text-white")

                    # Antrean Verifikasi Kas Harian dari Staf 1
                    pending_rows = [t for t in tx_list if t["status_verifikasi"] == "Pending"]
                    if pending_rows:
                        with ui.card().classes("w-full p-4 mb-4 bg-amber-50 border border-amber-200"):
                            ui.label(f"Antrean Verifikasi Kas Harian ({len(pending_rows)} transaksi)").classes("font-bold text-amber-900 mb-2")
                            for t in pending_rows:
                                with ui.row().classes("w-full justify-between items-center border-b border-amber-200 py-1.5 flex-wrap gap-2"):
                                    ui.label(
                                        f"[{t['tanggal_str']}] ({t['dicatat_oleh']}) {t['jenis']} Rp {t['nominal']:,.0f} | "
                                        f"{t['kategori']} ({t['metode_bayar']}) — {t['keterangan']}"
                                    ).classes("text-xs text-slate-800")
                                    with ui.row().classes("gap-1"):
                                        def do_verify(tx_id=t["id"]):
                                            res, msg = services.verifikasi_transaksi_kas(user, tx_id)
                                            ui.notify(msg, type="positive" if res else "negative")
                                            if res:
                                                render_body()

                                        def do_del_pending(tx_id=t["id"]):
                                            ok, msg = services.hapus_transaksi_kas(user, tx_id)
                                            ui.notify(msg, type="positive" if ok else "negative")
                                            if ok:
                                                render_body()

                                        ui.button("Verifikasi", icon="check_circle", color="green", on_click=do_verify).props("size=xs")
                                        ui.button("Hapus", icon="delete", color="red", on_click=do_del_pending).props("size=xs flat")

                    cols = [
                        {"name": "tanggal_str", "label": "Tanggal", "field": "tanggal_str", "sortable": True, "align": "center"},
                        {"name": "sumber", "label": "Sumber", "field": "sumber", "sortable": True, "align": "center"},
                        {"name": "kategori", "label": "Kategori", "field": "kategori", "sortable": True, "align": "left"},
                        {"name": "metode_bayar", "label": "Metode", "field": "metode_bayar", "align": "center"},
                        {"name": "keterangan", "label": "Keterangan", "field": "keterangan", "align": "left"},
                        {"name": "pemasukan", "label": "Pemasukan", "field": "pemasukan", "align": "right"},
                        {"name": "pengeluaran", "label": "Pengeluaran", "field": "pengeluaran", "align": "right"},
                        {"name": "saldo_berjalan", "label": "Saldo", "field": "saldo_berjalan", "align": "right"},
                        {"name": "dicatat_oleh", "label": "Pencatat", "field": "dicatat_oleh", "align": "center"},
                        {"name": "status_verifikasi", "label": "Status", "field": "status_verifikasi", "align": "center"},
                    ]
                    rows = [
                        {
                            "id": t["id"],
                            "tanggal_str": t["tanggal_str"],
                            "sumber": t["sumber"],
                            "kategori": t["kategori"],
                            "metode_bayar": t["metode_bayar"],
                            "keterangan": t["keterangan"],
                            "pemasukan": f"Rp {t['pemasukan']:,.0f}" if t["pemasukan"] else "-",
                            "pengeluaran": f"Rp {t['pengeluaran']:,.0f}" if t["pengeluaran"] else "-",
                            "saldo_berjalan": f"Rp {t['saldo_berjalan']:,.0f}",
                            "dicatat_oleh": t["dicatat_oleh"],
                            "status_verifikasi": t["status_verifikasi"],
                        }
                        for t in tx_list
                    ]
                    search_g = ui.input("Cari Buku Kas Global...").classes("w-80 mb-2").props("outlined dense clearable")
                    tbl_g = ui.table(columns=cols, rows=rows, row_key="id", pagination=15).classes("w-full")
                    search_g.bind_value_to(tbl_g, "filter")

                # --- TAB 2: REKAP PER KATEGORI & MONITORING PIUTANG PO ---
                with ui.tab_panel(tab_rekap).classes("p-0 pt-4"):
                    ui.label("Rekap Pemasukan & Pengeluaran per Kategori").classes("font-bold mb-2")
                    kat_cols = [
                        {"name": "kategori", "label": "Kategori", "field": "kategori", "sortable": True, "align": "left"},
                        {"name": "pemasukan", "label": "Total Pemasukan", "field": "pemasukan", "align": "right"},
                        {"name": "pengeluaran", "label": "Total Pengeluaran", "field": "pengeluaran", "align": "right"},
                        {"name": "netto", "label": "Selisih Netto", "field": "netto", "align": "right"},
                    ]
                    kat_rows = [
                        {
                            "kategori": k["kategori"],
                            "pemasukan": f"Rp {k['pemasukan']:,.0f}",
                            "pengeluaran": f"Rp {k['pengeluaran']:,.0f}",
                            "netto": f"Rp {k['netto']:,.0f}",
                        }
                        for k in summary["rekap_kategori"]
                    ]
                    ui.table(columns=kat_cols, rows=kat_rows, row_key="kategori").classes("w-full mb-6")

                    ui.label("Monitoring Piutang Job Order (Belum Lunas)").classes("font-bold mb-2")
                    with Session(models.engine) as session:
                        po_all = session.exec(select(JobOrder).order_by(JobOrder.deadline.asc())).all()
                    if filter_arg:
                        po_all = [p for p in po_all if p.tanggal_po.strftime("%Y-%m") == filter_arg]
                    unpaid = [p for p in po_all if (p.total_nilai_po - p.dp_masuk) > 0]

                    ar_cols = [
                        {"name": "no_po", "label": "No. PO", "field": "no_po", "sortable": True, "align": "left"},
                        {"name": "nama_klien", "label": "Klien", "field": "nama_klien", "sortable": True, "align": "left"},
                        {"name": "status_bayar", "label": "Status", "field": "status_bayar", "align": "center"},
                        {"name": "total", "label": "Nilai PO", "field": "total", "align": "right"},
                        {"name": "terbayar", "label": "Terbayar", "field": "terbayar", "align": "right"},
                        {"name": "sisa", "label": "Sisa Piutang", "field": "sisa", "align": "right"},
                    ]
                    ar_rows = [
                        {
                            "no_po": p.no_po,
                            "nama_klien": p.nama_klien,
                            "status_bayar": p.status_bayar,
                            "total": f"Rp {p.total_nilai_po:,.0f}",
                            "terbayar": f"Rp {p.dp_masuk:,.0f}",
                            "sisa": f"Rp {(p.total_nilai_po - p.dp_masuk):,.0f}",
                        }
                        for p in unpaid
                    ]
                    ui.table(columns=ar_cols, rows=ar_rows, row_key="no_po", pagination=10).classes("w-full")

    render_body()


# --- 5. MODUL PPIC (PROGRESS SCHEDULE PER CUSTOMER + EXPORT PDF A4 LANDSCAPE + GAMBAR KERJA) ---
def tampil_modul_ppic(user: dict, refresh_fn):
    ui.label("Jadwal Produksi & Engineering (PPIC)").classes("text-xl font-bold mb-1")
    ui.label(
        "PO dikelompokkan otomatis per Customer dari data PO Masuk (Staf 2), tanpa informasi harga jual. "
        "Isi manual Re Schedule, Persentase Progres (%), dan Keterangan lalu Export PDF A4 Landscape."
    ).classes("text-xs text-gray-500 mb-3")

    today = date.today()
    default_tgl_lap = f"{today.day:02d} {pdf_gen._BULAN_ID[today.month]} {today.year}"

    with ui.tabs().classes("w-full") as ppic_tabs:
        tab_sched = ui.tab("Progress Schedule per Customer (PDF A4 Landscape)", icon="table_chart")
        tab_stage = ui.tab("Update Tahap Produksi, Gambar Kerja & HPP", icon="engineering")

    with ui.tab_panels(ppic_tabs, value=tab_sched).classes("w-full bg-transparent p-0"):
        # --- TAB 1: PROGRESS SCHEDULE PER CUSTOMER ---
        with ui.tab_panel(tab_sched).classes("p-0 pt-3"):
            state_ppic = {"customer": "Semua Customer", "include_selesai": False}

            with ui.expansion("Pengaturan Tanggal & Penandatangan PDF Schedule", icon="edit_note", value=False).classes(
                "w-full bg-white shadow mb-3"
            ):
                with ui.row().classes("w-full gap-2 flex-wrap"):
                    tgl_lap_in = ui.input("Tanggal Laporan PDF", value=default_tgl_lap).classes("w-52").props("outlined dense")
                    ttd_gm_in = ui.input("GM. Engineering", value="Y.Susanto Dwi W").classes("w-52").props("outlined dense")
                    ttd_ppic_in = ui.input("Engineering & PPIC", value="Anjar.S").classes("w-52").props("outlined dense")
                    ttd_qa_in = ui.input("Quality assurance", value="Yudiamoko").classes("w-52").props("outlined dense")

            filter_row = ui.row().classes("w-full items-center gap-3 mb-3 flex-wrap")
            sched_container = ui.column().classes("w-full gap-4")

            def render_schedule_groups():
                grouped = services.daftar_schedule_per_customer(include_selesai=state_ppic["include_selesai"])
                cust_options = ["Semua Customer"] + list(grouped.keys())
                if state_ppic["customer"] not in cust_options:
                    state_ppic["customer"] = "Semua Customer"

                filter_row.clear()
                with filter_row:
                    cust_sel = ui.select(
                        options=cust_options,
                        value=state_ppic["customer"],
                        label="Filter Customer / Perusahaan",
                    ).classes("w-80").props("outlined dense")

                    def on_cust_change(e):
                        state_ppic["customer"] = e.value or "Semua Customer"
                        render_schedule_groups()

                    cust_sel.on_value_change(on_cust_change)

                    inc_cb = ui.checkbox("Tampilkan juga PO Selesai", value=state_ppic["include_selesai"])

                    def on_inc_change(e):
                        state_ppic["include_selesai"] = bool(e.value)
                        render_schedule_groups()

                    inc_cb.on_value_change(on_inc_change)

                sched_container.clear()
                with sched_container:
                    if not grouped:
                        ui.label(
                            "Belum ada PO aktif dari Staf 2. Centang 'Tampilkan juga PO Selesai' atau tunggu input PO Masuk."
                        ).classes("text-sm text-gray-500 p-4 bg-white rounded shadow")
                        return

                    target_customers = (
                        list(grouped.keys())
                        if state_ppic["customer"] == "Semua Customer"
                        else [state_ppic["customer"]]
                    )

                    for cust_name in target_customers:
                        cust_orders = grouped.get(cust_name, [])
                        if not cust_orders:
                            continue

                        total_items_cust = sum(len(services.get_job_order_items(o)) for o in cust_orders)
                        # Simpan referensi input manual per PO untuk customer ini: {po_id: [(re_in, pct_in, ket_in), ...]}
                        po_input_refs: dict[int, list[tuple]] = {}

                        with ui.card().classes("w-full p-4 shadow border-t-4 border-emerald-700"):
                            with ui.row().classes("w-full justify-between items-center flex-wrap gap-2 mb-3"):
                                with ui.column().classes("gap-0"):
                                    ui.label(cust_name.upper()).classes("text-base font-bold text-slate-800")
                                    ui.label(
                                        f"SCHEDULE PROCESS PRODUCTION AND DELIVERY TIME — {len(cust_orders)} PO ({total_items_cust} item)"
                                    ).classes("text-xs text-emerald-700 font-semibold")

                                with ui.row().classes("gap-2 flex-wrap"):
                                    def _save_customer_inputs(refs=po_input_refs, orders_ref=cust_orders) -> tuple[bool, list]:
                                        saved_orders = []
                                        for jo_obj in orders_ref:
                                            ctrl_list = refs.get(jo_obj.id, [])
                                            updates = [
                                                {
                                                    "re_schedule": r_in.value or "",
                                                    "progress_persen": p_in.value,
                                                    "keterangan": k_in.value or "",
                                                }
                                                for (r_in, p_in, k_in) in ctrl_list
                                            ]
                                            upd_jo, msg = services.update_ppic_item_progress(user, jo_obj.id, updates)
                                            if not upd_jo:
                                                ui.notify(msg, type="negative")
                                                return False, []
                                            saved_orders.append(upd_jo)
                                        return True, saved_orders

                                    def klik_simpan_cust(fn=_save_customer_inputs, cname=cust_name):
                                        ok, _ = fn()
                                        if ok:
                                            ui.notify(f"Progres schedule '{cname}' tersimpan!", type="positive")

                                    def klik_export_pdf(fn=_save_customer_inputs, cname=cust_name):
                                        ok, fresh_orders = fn()
                                        if not ok:
                                            return
                                        pdf_bytes = pdf_gen.generate_ppic_progress_schedule_pdf(
                                            nama_customer=cname,
                                            job_orders=fresh_orders,
                                            tanggal_laporan=tgl_lap_in.value or default_tgl_lap,
                                            ttd_gm=ttd_gm_in.value or "Y.Susanto Dwi W",
                                            ttd_ppic=ttd_ppic_in.value or "Anjar.S",
                                            ttd_qa=ttd_qa_in.value or "Yudiamoko",
                                        )
                                        safe_c = services.sanitize_filename_stem(cname)
                                        ui.download(pdf_bytes, f"PROGRESS_{safe_c}_{today.strftime('%Y%m%d')}.pdf")
                                        ui.notify(f"PDF Progress Schedule '{cname}' (A4 Landscape) berhasil diunduh!", type="positive")

                                    ui.button("Simpan Progres", icon="save", color="primary", on_click=klik_simpan_cust).props("size=sm")
                                    ui.button(
                                        "Export PDF A4 Landscape",
                                        icon="picture_as_pdf",
                                        color="green",
                                        on_click=klik_export_pdf,
                                    ).props("size=sm")

                            # Header kolom tabel schedule
                            with ui.row().classes(
                                "w-full items-center bg-emerald-100 text-slate-800 font-bold text-xs px-2 py-1.5 rounded-t border border-slate-300 flex-nowrap overflow-x-auto gap-2"
                            ):
                                ui.label("NO").classes("w-8 text-center shrink-0")
                                ui.label("DATE OF PO").classes("w-24 text-center shrink-0")
                                ui.label("PURCHASE ORDER").classes("w-32 text-center shrink-0")
                                ui.label("ITEM NAME & SPESIFIKASI").classes("flex-1 min-w-[200px]")
                                ui.label("QTY").classes("w-20 text-center shrink-0")
                                ui.label("SCHEDULE").classes("w-24 text-center shrink-0")
                                ui.label("RE SCHEDULE (Manual)").classes("w-32 text-center shrink-0")
                                ui.label("PROGRES %").classes("w-24 text-center shrink-0")
                                ui.label("KETERANGAN (Manual)").classes("w-48 shrink-0")

                            # Baris PO & Item
                            for po_idx, jo in enumerate(cust_orders, start=1):
                                jo_items = services.get_job_order_items(jo)
                                po_ctrls = []
                                for item_i, it in enumerate(jo_items):
                                    is_first = item_i == 0
                                    spec_txt = f" — {it['spesifikasi']}" if it.get("spesifikasi") else ""
                                    sat_txt = (it.get("satuan", "pcs") or "pcs").upper()
                                    bg_row = "bg-white" if (po_idx % 2 == 1) else "bg-slate-50"

                                    with ui.row().classes(
                                        f"w-full items-center {bg_row} text-xs px-2 py-1.5 border-x border-b border-slate-300 flex-nowrap overflow-x-auto gap-2"
                                    ):
                                        ui.label(str(po_idx) if is_first else "").classes("w-8 text-center font-semibold shrink-0")
                                        ui.label(
                                            pdf_gen._fmt_schedule_date(jo.tanggal_po) if is_first else ""
                                        ).classes("w-24 text-center shrink-0")
                                        ui.label(jo.no_po if is_first else "").classes("w-32 text-center font-semibold shrink-0")
                                        ui.label(f"{it['nama_item']}{spec_txt}").classes("flex-1 min-w-[200px]")
                                        ui.label(f"{it['qty']} {sat_txt}").classes("w-20 text-center shrink-0")
                                        ui.label(pdf_gen._fmt_schedule_date(jo.deadline)).classes("w-24 text-center shrink-0")

                                        re_in = ui.input(
                                            placeholder="mis. 11-Dec-26",
                                            value=it.get("re_schedule", ""),
                                        ).classes("w-32 shrink-0").props("outlined dense bg-color=white")
                                        pct_in = ui.number(
                                            placeholder="0-100",
                                            value=it.get("progress_persen", None),
                                            min=0,
                                            max=100,
                                            suffix="%",
                                            format="%.0f",
                                        ).classes("w-24 shrink-0").props("outlined dense bg-color=white")
                                        ket_in = ui.input(
                                            placeholder="Keterangan...",
                                            value=it.get("keterangan", ""),
                                        ).classes("w-48 shrink-0").props("outlined dense bg-color=white")
                                        po_ctrls.append((re_in, pct_in, ket_in))

                                po_input_refs[jo.id] = po_ctrls

            render_schedule_groups()

        # --- TAB 2: UPDATE TAHAP PRODUKSI, GAMBAR KERJA & HPP ---
        with ui.tab_panel(tab_stage).classes("p-0 pt-3"):
            with Session(models.engine) as session:
                schedules = session.exec(
                    select(JobOrder).where(JobOrder.open_qty > 0).order_by(JobOrder.deadline.asc())
                ).all()

            cols = [
                {"name": "no_po", "label": "No. PO", "field": "no_po", "sortable": True, "align": "left"},
                {"name": "nama_klien", "label": "Klien", "field": "nama_klien", "sortable": True, "align": "left"},
                {"name": "deskripsi_jasa", "label": "Item Pekerjaan", "field": "deskripsi_jasa", "align": "left"},
                {"name": "spesifikasi_produk", "label": "Spesifikasi Produk", "field": "spesifikasi_produk", "align": "left"},
                {"name": "sisa", "label": "Sisa Target / Order", "field": "sisa", "align": "center"},
                {"name": "deadline", "label": "Deadline", "field": "deadline", "sortable": True, "align": "center"},
                {"name": "stage_ppic", "label": "Tahap Saat Ini", "field": "stage_ppic", "align": "center"},
                {"name": "hpp_aktual", "label": "HPP Aktual Tercatat", "field": "hpp_aktual", "align": "right"},
            ]
            rows = [
                {
                    "no_po": s.no_po,
                    "nama_klien": s.nama_klien,
                    "deskripsi_jasa": s.deskripsi_jasa,
                    "spesifikasi_produk": s.spesifikasi_produk or "-",
                    "sisa": f"{s.open_qty} / {s.qty_order}",
                    "deadline": s.deadline.strftime("%d-%m-%Y"),
                    "stage_ppic": s.stage_ppic,
                    "hpp_aktual": f"Rp {s.hpp_aktual:,.0f}",
                }
                for s in schedules
            ]

            search_ppic = ui.input("Cari No. PO / Item / Spesifikasi...").classes("w-80 mb-2").props("outlined dense clearable")
            tbl_ppic = ui.table(columns=cols, rows=rows, row_key="no_po", pagination=10).classes("w-full mb-4")
            search_ppic.bind_value_to(tbl_ppic, "filter")

            for s in schedules:
                is_overdue = s.deadline < today
                border_cls = "border-rose-600" if is_overdue else "border-amber-500"
                s_items = services.get_job_order_items(s)
                with ui.card().classes(f"w-full p-3 mb-2 border-l-4 {border_cls}"):
                    with ui.row().classes("w-full justify-between items-start flex-wrap gap-2"):
                        with ui.column().classes("gap-0 flex-1 min-w-[260px]"):
                            ui.label(
                                f"{s.no_po} - {s.deskripsi_jasa} (Sisa Target: {s.open_qty}/{s.qty_order} unit)"
                            ).classes("font-semibold text-sm")
                            dl_txt = f"Deadline: {s.deadline.strftime('%d-%m-%Y')}" + (" [TERLAMBAT]" if is_overdue else "")
                            ui.label(dl_txt).classes("text-xs text-rose-600 font-semibold" if is_overdue else "text-xs text-gray-500")
                            _render_po_items_preview(s_items, show_prices=False)

                        with ui.row().classes("items-center gap-2 flex-wrap"):
                            gambar_fname = services.cari_gambar_kerja(s)
                            if gambar_fname:
                                img_url = f"/uploads/{gambar_fname}"
                                ui.button(
                                    "Gambar Kerja",
                                    icon="image",
                                    on_click=lambda u=img_url, title=s.no_po: _open_image_dialog(u, title),
                                ).props("size=sm color=indigo")

                            stage_sel = ui.select(
                                list(VALID_PPIC_STAGES),
                                value=s.stage_ppic if s.stage_ppic in VALID_PPIC_STAGES else VALID_PPIC_STAGES[0],
                                label="Tahap",
                            ).classes("w-36").props("dense outlined")
                            hpp_in = ui.number("Tambah Biaya HPP (Rp)", value=0, min=0).classes("w-44").props("dense outlined")

                            def simpan_ppic(item=s, stg=stage_sel, hpp=hpp_in):
                                updated, msg = services.update_progress_ppic(
                                    user,
                                    item.id,
                                    stg.value,
                                    hpp.value if hpp.value is not None else 0.0,
                                )
                                ui.notify(msg, type="positive" if updated else "negative")
                                if updated:
                                    refresh_fn("ppic_schedule")

                            ui.button("Simpan", icon="save", on_click=simpan_ppic).props("size=sm color=primary")


# --- 6. MODUL OWNER: LABA/RUGI, EXPORT EXCEL, USER & AUDIT LOG ---
def tampil_modul_owner(user: dict, refresh_fn):
    with ui.row().classes("w-full justify-between items-center mb-4 flex-wrap gap-2"):
        ui.label("Laporan Laba/Rugi per Job Order & Audit Log").classes("text-xl font-bold")

        def download_excel():
            xlsx_bytes, msg = services.export_laporan_excel(user)
            if xlsx_bytes:
                ui.download(xlsx_bytes, f"Laporan_ERP_{date.today().strftime('%Y%m%d')}.xlsx")
                ui.notify(msg, type="positive")
            else:
                ui.notify(msg, type="negative")

        ui.button("Export Laporan Excel (.xlsx)", icon="download", on_click=download_excel).props("color=green")

    with Session(models.engine) as session:
        orders = session.exec(select(JobOrder).order_by(JobOrder.id.desc())).all()
        users = session.exec(select(User).order_by(User.id.asc())).all()
        logs = session.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(200)).all()

    cols = [
        {"name": "no_po", "label": "No. PO", "field": "no_po", "sortable": True, "align": "left"},
        {"name": "nama_klien", "label": "Klien", "field": "nama_klien", "sortable": True, "align": "left"},
        {"name": "status_bayar", "label": "Bayar", "field": "status_bayar", "align": "center"},
        {"name": "stage_ppic", "label": "Stage", "field": "stage_ppic", "align": "center"},
        {"name": "omzet", "label": "Nilai PO", "field": "omzet", "align": "right"},
        {"name": "hpp", "label": "HPP Aktual", "field": "hpp", "align": "right"},
        {"name": "laba", "label": "Laba Kotor", "field": "laba", "align": "right"},
    ]
    rows = [
        {
            "no_po": o.no_po,
            "nama_klien": o.nama_klien,
            "status_bayar": o.status_bayar,
            "stage_ppic": o.stage_ppic,
            "omzet": f"Rp {o.total_nilai_po:,.0f}",
            "hpp": f"Rp {o.hpp_aktual:,.0f}",
            "laba": f"Rp {(o.total_nilai_po - o.hpp_aktual):,.0f}",
        }
        for o in orders
    ]
    ui.table(columns=cols, rows=rows, row_key="no_po", pagination=10).classes("w-full mb-4")

    if orders:
        ui.label("Manajemen Hapus PO (Dengan Konfirmasi)").classes("font-bold mt-2 mb-2 text-sm text-gray-700")
        for jo in orders:
            with ui.row().classes("items-center gap-2 mb-1"):
                ui.label(f"{jo.no_po} ({jo.nama_klien}) - Rp {jo.total_nilai_po:,.0f}").classes("text-sm")

                def confirm_delete_po(item=jo):
                    with ui.dialog() as dlg, ui.card().classes("p-5 w-96"):
                        ui.label("Konfirmasi Hapus Job Order").classes("text-lg font-bold text-rose-700")
                        ui.label(
                            f"Anda yakin ingin menghapus PO '{item.no_po}' ({item.nama_klien}) secara permanen? "
                            "Gambar kerja terkait juga akan dihapus."
                        ).classes("text-sm mt-2")
                        with ui.row().classes("w-full justify-end gap-2 mt-4"):
                            ui.button("Batal", on_click=dlg.close).props("flat")

                            def do_delete():
                                ok, msg = services.hapus_job_order(user, item.id)
                                ui.notify(msg, type="positive" if ok else "negative")
                                dlg.close()
                                if ok:
                                    refresh_fn("owner_report")

                            ui.button("Hapus Permanen", color="red", on_click=do_delete)
                    dlg.open()

                ui.button("Hapus PO", icon="delete", color="red", on_click=confirm_delete_po).props("size=xs flat")

    # Profil Perusahaan & Kop Surat PDF
    company = services.get_company_profile()
    with ui.expansion("Profil Perusahaan & Logo Kop Surat PDF", icon="business").classes("w-full bg-white shadow mt-6"):
        with ui.row().classes("w-full items-start gap-6 flex-wrap"):
            with ui.column().classes("items-center gap-2"):
                ui.image("/company-logo").classes("w-24 h-24 rounded-lg border p-1 object-contain bg-slate-50")

                async def handle_logo_upload(e):
                    if hasattr(e, "file"):
                        orig_name = e.file.name
                        raw_bytes = await e.file.read()
                    else:
                        orig_name = e.name
                        raw_bytes = e.content.read()
                    saved, msg = services.simpan_logo_perusahaan(user, orig_name or "", raw_bytes)
                    ui.notify(msg, type="positive" if saved else "negative")
                    if saved:
                        refresh_fn("owner_report")

                ui.upload(
                    label="Ganti Logo (PNG/JPG)",
                    on_upload=handle_logo_upload,
                    auto_upload=True,
                    max_file_size=services.MAX_UPLOAD_BYTES,
                ).props('accept=".jpg,.jpeg,.png" flat bordered').classes("w-60")

            with ui.column().classes("flex-1 min-w-[280px] gap-2"):
                comp_nama = ui.input("Nama Perusahaan", value=company.nama_perusahaan).classes("w-full").props("outlined dense")
                comp_alamat = ui.textarea("Alamat Lengkap (Kop Surat PDF)", value=company.alamat).classes("w-full").props("outlined dense rows=2")
                with ui.row().classes("w-full gap-2 flex-wrap"):
                    comp_telp = ui.input("Telepon", value=company.telepon).classes("w-48").props("outlined dense")
                    comp_email = ui.input("Email", value=company.email).classes("w-56").props("outlined dense")
                    comp_npwp = ui.input("NPWP Perusahaan", value=company.npwp).classes("w-56").props("outlined dense")
                comp_bank = ui.input(
                    "Info Rekening Bank (tampil di Invoice PDF)",
                    value=company.rekening_bank,
                ).classes("w-full").props("outlined dense")

                ui.separator().classes("my-2")
                ui.label("Kalibrasi Geser Posisi Cetak Form Jadi (mm) — Opsional").classes("text-xs font-bold text-slate-700")
                ui.label(
                    "Default sudah dikalibrasi pas di tengah A4 (Invoice otomatis +24.5 mm). "
                    "Saat cetak dari browser/PDF, pilih Skala: 100% (Actual Size). Geser angka di bawah jika printer sedikit miring/meleset."
                ).classes("text-[11px] text-gray-500")
                with ui.row().classes("w-full gap-2 flex-wrap"):
                    off_po_x = ui.number("PO Supplier X (mm)", value=company.offset_po_x, min=-50, max=50, step=0.5).classes("w-36").props("outlined dense")
                    off_po_y = ui.number("PO Supplier Y (mm)", value=company.offset_po_y, min=-50, max=50, step=0.5).classes("w-36").props("outlined dense")
                    off_sj_x = ui.number("Surat Jalan X (mm)", value=company.offset_sj_x, min=-50, max=50, step=0.5).classes("w-36").props("outlined dense")
                    off_sj_y = ui.number("Surat Jalan Y (mm)", value=company.offset_sj_y, min=-50, max=50, step=0.5).classes("w-36").props("outlined dense")
                    off_inv_x = ui.number("Invoice X (mm)", value=company.offset_inv_x, min=-50, max=50, step=0.5).classes("w-36").props("outlined dense")
                    off_inv_y = ui.number("Invoice Y (mm)", value=company.offset_inv_y, min=-50, max=50, step=0.5).classes("w-36").props("outlined dense")

                def simpan_profil():
                    updated, msg = services.update_company_profile(
                        user,
                        {
                            "nama_perusahaan": comp_nama.value or "",
                            "alamat": comp_alamat.value or "",
                            "telepon": comp_telp.value or "",
                            "email": comp_email.value or "",
                            "npwp": comp_npwp.value or "",
                            "rekening_bank": comp_bank.value or "",
                            "offset_po_x": off_po_x.value if off_po_x.value is not None else 0.0,
                            "offset_po_y": off_po_y.value if off_po_y.value is not None else 0.0,
                            "offset_sj_x": off_sj_x.value if off_sj_x.value is not None else 0.0,
                            "offset_sj_y": off_sj_y.value if off_sj_y.value is not None else 0.0,
                            "offset_inv_x": off_inv_x.value if off_inv_x.value is not None else 0.0,
                            "offset_inv_y": off_inv_y.value if off_inv_y.value is not None else 0.0,
                        },
                    )
                    ui.notify(msg, type="positive" if updated else "negative")
                    if updated:
                        refresh_fn("owner_report")

                ui.button("Simpan Profil & Kalibrasi", icon="save", on_click=simpan_profil).classes("mt-2 bg-blue-600 text-white")

    # Manajemen Pengguna
    with ui.expansion("Manajemen Pengguna (Tambah Staf)", icon="group_add").classes("w-full bg-white shadow mt-6"):
        with ui.row().classes("w-full gap-2 flex-wrap"):
            u_new = ui.input("Username").classes("w-44").props("outlined dense")
            n_new = ui.input("Nama Lengkap").classes("w-56").props("outlined dense")
            p_new = ui.input("Password", password=True, password_toggle_button=True).classes("w-44").props("outlined dense")
            r_new = ui.select(list(VALID_ROLES), value="sales", label="Role").classes("w-36").props("outlined dense")

        def tambah_user():
            created, msg = services.buat_user(
                user,
                u_new.value or "",
                p_new.value or "",
                n_new.value or "",
                r_new.value or "",
            )
            ui.notify(msg, type="positive" if created else "negative")
            if created:
                refresh_fn("owner_report")

        ui.button("Tambah Pengguna", icon="person_add", on_click=tambah_user).classes("mt-2 bg-blue-600 text-white")

        user_cols = [
            {"name": "username", "label": "Username", "field": "username", "align": "left"},
            {"name": "nama_lengkap", "label": "Nama Lengkap", "field": "nama_lengkap", "align": "left"},
            {"name": "role", "label": "Role", "field": "role", "align": "center"},
        ]
        user_rows = [{"username": u.username, "nama_lengkap": u.nama_lengkap, "role": u.role.upper()} for u in users]
        ui.table(columns=user_cols, rows=user_rows, row_key="username").classes("w-full mt-3")

        ui.label("Ubah Nama Tampilan / Operator Akun").classes("font-semibold text-sm text-slate-700 mt-4 mb-2")
        for u_item in users:
            with ui.row().classes("w-full items-center justify-between bg-slate-50 px-3 py-2 rounded mb-1 flex-wrap gap-2"):
                ui.label(f"{u_item.username} ({u_item.role.upper()}) — {u_item.nama_lengkap}").classes("text-sm")

                def open_rename_user(target_u=u_item):
                    with ui.dialog() as udlg, ui.card().classes("p-5 w-96"):
                        ui.label(f"Ubah Nama Operator: {target_u.username}").classes("font-bold text-base")
                        n_edit = ui.input("Nama Lengkap / Operator", value=target_u.nama_lengkap).classes("w-full mt-2").props(
                            "outlined dense autofocus"
                        )

                        def do_rename():
                            upd, msg = services.ubah_nama_user(user, target_u.id, n_edit.value or "")
                            ui.notify(msg, type="positive" if upd else "negative")
                            if upd:
                                if target_u.id == user.get("id"):
                                    user["nama"] = upd.nama_lengkap
                                    app.storage.user["nama"] = upd.nama_lengkap
                                udlg.close()
                                refresh_fn("owner_report")

                        with ui.row().classes("w-full justify-end gap-2 mt-4"):
                            ui.button("Batal", on_click=udlg.close).props("flat")
                            ui.button("Simpan", icon="save", on_click=do_rename).props("color=primary")
                    udlg.open()

                ui.button("Edit Nama", icon="edit", on_click=open_rename_user).props("size=xs outline color=primary")

    # Audit Trail (Searchable & Paginated)
    ui.label("Audit Trail (200 Aktivitas Terbaru)").classes("font-bold mt-6 mb-2")
    log_cols = [
        {"name": "waktu", "label": "Waktu", "field": "waktu", "sortable": True, "align": "left"},
        {"name": "role", "label": "Role", "field": "role", "sortable": True, "align": "center"},
        {"name": "username", "label": "User", "field": "username", "sortable": True, "align": "left"},
        {"name": "aktivitas", "label": "Aktivitas", "field": "aktivitas", "align": "left"},
    ]
    log_rows = [
        {
            "id": l.id,
            "waktu": (l.waktu.astimezone() if l.waktu.tzinfo else l.waktu).strftime("%d-%m-%Y %H:%M:%S"),
            "role": l.role.upper(),
            "username": l.username,
            "aktivitas": l.aktivitas,
        }
        for l in logs
    ]
    search_log = ui.input("Cari Audit Log (user / role / aktivitas)...").classes("w-80 mb-2").props("outlined dense clearable")
    tbl_log = ui.table(columns=log_cols, rows=log_rows, row_key="id", pagination=15).classes("w-full")
    search_log.bind_value_to(tbl_log, "filter")


if __name__ in {"__main__", "__mp_main__"}:
    host = os.environ.get("ERP_HOST", "0.0.0.0")
    port = int(os.environ.get("ERP_PORT", "8080"))
    lan_urls = services.get_lan_urls(port)
    print("=" * 64)
    print(f"MINI-ERP {DEFAULT_COMPANY_NAME}")
    print(f"Akses di Komputer Induk     : http://localhost:{port}")
    for u in lan_urls:
        print(f"Akses Staf 1 / Staf 2 / PPIC: {u}")
    print("=" * 64)

    ui.run(
        host=host,
        port=port,
        title=f"Mini-ERP | {DEFAULT_COMPANY_NAME}",
        storage_secret=get_storage_secret(),
        reload=False,
        show=os.environ.get("ERP_OPEN_BROWSER", "0") == "1",
    )
