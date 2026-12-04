from datetime import date
from typing import Optional

from fpdf import FPDF, XPos, YPos

import models
import services

_UNICODE_REPLACEMENTS = {
    "\u00d8": "Dia.",   # Ø
    "\u00f8": "dia.",   # ø
    "\u00d7": "x",      # ×
    "\u00b1": "+/-",    # ±
    "\u00b0": " deg",   # °
    "\u2013": "-",      # –
    "\u2014": "-",      # —
    "\u2018": "'",      # ‘
    "\u2019": "'",      # ’
    "\u201c": '"',      # “
    "\u201d": '"',      # ”
    "\u2022": "-",      # •
    "\u2264": "<=",     # ≤
    "\u2265": ">=",     # ≥
}


def _safe_text(value) -> str:
    """Konversi teks agar aman dirender oleh font Helvetica standar (Latin-1)."""
    text = str(value if value is not None else "")
    for src, dst in _UNICODE_REPLACEMENTS.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _fmt_date(value) -> str:
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")
    return _safe_text(value)


def _fmt_rp(amount: float) -> str:
    return f"Rp {float(amount or 0.0):,.0f}"


def _resolve_company(company=None):
    if company is not None:
        return company
    return services.get_company_profile()


def _render_header(pdf: FPDF, title: str, company=None) -> None:
    """Render Kop Surat perusahaan (Logo + Nama PT + Alamat + Kontak) diikuti judul dokumen."""
    profile = _resolve_company(company)
    logo_path = models.resolve_company_logo_path(profile)

    top_y = 10.0
    logo_w = 24.0
    logo_bottom_y = top_y

    if logo_path and logo_path.is_file():
        pdf.image(str(logo_path), x=10.0, y=top_y, w=logo_w)
        logo_bottom_y = top_y + logo_w
        text_x = 38.0
        text_w = 162.0
    else:
        text_x = 10.0
        text_w = 190.0

    # Nama Perusahaan
    pdf.set_xy(text_x, top_y + 1.0)
    pdf.set_font("Helvetica", "B", 13.5)
    pdf.set_text_color(20, 35, 65)
    pdf.multi_cell(text_w, 6, _safe_text(profile.nama_perusahaan), align="L")

    # Alamat Perusahaan
    pdf.set_x(text_x)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(60, 60, 60)
    pdf.multi_cell(text_w, 4.5, _safe_text(profile.alamat), align="L")

    # Kontak / NPWP (jika diisi)
    meta_parts = []
    if getattr(profile, "telepon", ""):
        meta_parts.append(f"Telp: {profile.telepon}")
    if getattr(profile, "email", ""):
        meta_parts.append(f"Email: {profile.email}")
    if getattr(profile, "npwp", ""):
        meta_parts.append(f"NPWP: {profile.npwp}")
    if meta_parts:
        pdf.set_x(text_x)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(text_w, 4.2, _safe_text("  |  ".join(meta_parts)), align="L")

    # Garis pemisah Kop Surat (double line)
    divider_y = max(pdf.get_y(), logo_bottom_y) + 3.0
    pdf.set_draw_color(30, 58, 138)
    pdf.set_line_width(0.7)
    pdf.line(10.0, divider_y, 200.0, divider_y)
    pdf.set_line_width(0.2)
    pdf.line(10.0, divider_y + 1.2, 200.0, divider_y + 1.2)

    # Reset warna & garis untuk isi dokumen
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_xy(10.0, divider_y + 5.0)

    # Judul Dokumen
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(
        0,
        8,
        _safe_text(title),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
        align="C",
    )
    pdf.set_font("Helvetica", "", 9.5)
    pdf.cell(
        0,
        5,
        f"Tanggal Cetak: {date.today().strftime('%d-%m-%Y')}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
        align="C",
    )
    pdf.ln(5)


def _render_row_with_wrapping(pdf: FPDF, desc: str, desc_w: float, rest_cells: list[tuple[float, str, str]]) -> None:
    """Render satu baris tabel dengan deskripsi yang otomatis membungkus (word-wrap)."""
    x_start = pdf.get_x()
    y_start = pdf.get_y()
    line_h = 6

    pdf.multi_cell(desc_w, line_h, _safe_text(desc), border=1, align="L")
    y_end = pdf.get_y()
    row_h = max(y_end - y_start, line_h)

    x_curr = x_start + desc_w
    for width, text_val, align in rest_cells:
        pdf.set_xy(x_curr, y_start)
        pdf.cell(width, row_h, _safe_text(text_val), border=1, align=align)
        x_curr += width

    pdf.set_xy(x_start, y_start + row_h)


def _render_multi_wrap_row(pdf: FPDF, col_specs: list[tuple[float, str, str]], line_h: float = 5.5) -> None:
    """Render satu baris tabel multi-kolom dengan word-wrap dan tinggi border seragam."""
    safe_cells = [(w, _safe_text(txt), align) for w, txt, align in col_specs]
    max_lines = 1
    for w, txt, align in safe_cells:
        lines = pdf.multi_cell(w, line_h, txt or " ", border=0, align=align, dry_run=True, output="LINES")
        max_lines = max(max_lines, len(lines) if lines else 1)

    row_h = max_lines * line_h
    if pdf.get_y() + row_h > pdf.page_break_trigger:
        pdf.add_page()

    x_start = pdf.get_x()
    y_start = pdf.get_y()
    x_curr = x_start
    for w, txt, align in safe_cells:
        pdf.rect(x_curr, y_start, w, row_h)
        pdf.set_xy(x_curr, y_start)
        pdf.multi_cell(w, line_h, txt, border=0, align=align)
        x_curr += w

    pdf.set_xy(x_start, y_start + row_h)


def generate_dokumen_pdf(
    jo,
    jenis: str,
    qty_kirim: int = 0,
    company: Optional[models.CompanyProfile] = None,
    tujuan_nama: str = "",
    tujuan_alamat: str = "",
) -> bytes:
    jenis_norm = (jenis or "").strip().upper()
    if jenis_norm not in {"SURAT JALAN", "INVOICE"}:
        raise ValueError(f"Jenis dokumen tidak didukung: {jenis}")

    profile = _resolve_company(company)
    items = services.get_job_order_items(jo)
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    _render_header(pdf, jenis_norm, company=profile)

    nama_tujuan_final = (tujuan_nama or "").strip() or jo.nama_klien
    alamat_tujuan_final = (tujuan_alamat or "").strip()
    if not alamat_tujuan_final:
        if (tujuan_nama or "").strip():
            alamat_tujuan_final = (
                services.cari_alamat_supplier(nama_tujuan_final)
                or services.cari_alamat_klien(nama_tujuan_final)
            )
        else:
            alamat_tujuan_final = services.cari_alamat_klien(jo.nama_klien)

    # Informasi PO
    meta_rows = [
        ("Nomor PO / SPK", jo.no_po),
        ("Kepada", nama_tujuan_final),
    ]
    if alamat_tujuan_final:
        meta_rows.append(("Alamat", alamat_tujuan_final))
    meta_rows.extend(
        [
            ("Tanggal PO", _fmt_date(getattr(jo, "tanggal_po", date.today()))),
            ("Deadline", _fmt_date(jo.deadline)),
        ]
    )
    if jenis_norm == "INVOICE":
        meta_rows.append(("Status Bayar", getattr(jo, "status_bayar", "-")))

    for label, val in meta_rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(45, 7, _safe_text(label), border=0)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 7, _safe_text(f": {val}"), border=0, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)

    # Header Tabel (Total Lebar = 190mm)
    pdf.set_fill_color(230, 235, 245)
    pdf.set_font("Helvetica", "B", 9)
    if jenis_norm == "INVOICE":
        pdf.cell(10, 8, "No", border=1, align="C", fill=True)
        pdf.cell(50, 8, "Nama Produk / Jasa", border=1, align="L", fill=True)
        pdf.cell(50, 8, "Spesifikasi Produk", border=1, align="L", fill=True)
        pdf.cell(20, 8, "Qty", border=1, align="C", fill=True)
        pdf.cell(28, 8, "Harga Satuan", border=1, align="R", fill=True)
        pdf.cell(32, 8, "Subtotal", border=1, align="R", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        pdf.cell(10, 8, "No", border=1, align="C", fill=True)
        pdf.cell(55, 8, "Nama Produk / Jasa", border=1, align="L", fill=True)
        pdf.cell(65, 8, "Spesifikasi Produk", border=1, align="L", fill=True)
        pdf.cell(22, 8, "Qty", border=1, align="C", fill=True)
        pdf.cell(38, 8, "Keterangan", border=1, align="C", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Isi Tabel Multi-Item
    pdf.set_font("Helvetica", "", 9)
    if jenis_norm == "INVOICE":
        for idx, it in enumerate(items, start=1):
            _render_multi_wrap_row(
                pdf,
                [
                    (10, str(idx), "C"),
                    (50, it["nama_item"], "L"),
                    (50, it.get("spesifikasi", "") or "-", "L"),
                    (20, f"{it['qty']} {it.get('satuan', 'pcs')}", "C"),
                    (28, f"{float(it['harga_satuan']):,.0f}", "R"),
                    (32, f"{float(it['subtotal']):,.0f}", "R"),
                ],
            )
        pdf.ln(5)
        sisa_tagihan = max(0.0, float(jo.total_nilai_po) - float(jo.dp_masuk))
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(150, 7, "Total Nilai PO :", border=0, align="R")
        pdf.cell(40, 7, _fmt_rp(jo.total_nilai_po), border=0, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(150, 7, "Pembayaran / DP Masuk :", border=0, align="R")
        pdf.cell(40, 7, _fmt_rp(jo.dp_masuk), border=0, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.cell(150, 7, "Sisa Tagihan :", border=0, align="R")
        pdf.cell(40, 7, _fmt_rp(sisa_tagihan), border=0, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        if getattr(profile, "rekening_bank", ""):
            pdf.ln(4)
            pdf.set_font("Helvetica", "B", 9.5)
            pdf.cell(0, 6, "Informasi Pembayaran / Transfer:", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font("Helvetica", "", 9.5)
            pdf.multi_cell(0, 5, _safe_text(profile.rekening_bank))

        pdf.ln(12)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(120, 6, "", border=0)
        pdf.cell(70, 6, "Hormat Kami,", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(16)
        pdf.cell(120, 6, "", border=0)
        pdf.cell(70, 6, "( ________________________ )", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        qty_tampil = int(qty_kirim) if qty_kirim > 0 else int(jo.qty_order)
        for idx, it in enumerate(items, start=1):
            sat = it.get("satuan", "pcs") or "pcs"
            if len(items) == 1:
                qty_col = f"{qty_tampil} {sat}"
                ket_col = f"Order: {jo.qty_order} | Sisa: {jo.open_qty}"
            else:
                qty_col = f"{it['qty']} {sat}"
                ket_col = f"Item {idx}/{len(items)}"
            _render_multi_wrap_row(
                pdf,
                [
                    (10, str(idx), "C"),
                    (55, it["nama_item"], "L"),
                    (65, it.get("spesifikasi", "") or "-", "L"),
                    (22, qty_col, "C"),
                    (38, ket_col, "C"),
                ],
            )
        if len(items) > 1:
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 9.5)
            pdf.cell(
                0,
                6,
                _safe_text(
                    f"Ringkasan Pengiriman: Dikirim saat ini = {qty_tampil} unit | Total Order = {jo.qty_order} unit | Sisa Belum Kirim = {jo.open_qty} unit"
                ),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )

        pdf.ln(14)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(95, 6, "Diserahkan Oleh (Pengirim),", border=0, align="C")
        pdf.cell(95, 6, "Diterima Oleh (Klien),", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(18)
        pdf.cell(95, 6, "( ________________________ )", border=0, align="C")
        pdf.cell(95, 6, "( ________________________ )", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())


def _wrap_text_lines(pdf: FPDF, text: str, max_w: float) -> list[str]:
    """Pecah teks menjadi beberapa baris yang muat dalam lebar max_w (mm)."""
    safe = _safe_text(text)
    if not safe:
        return [""]
    lines: list[str] = []
    for raw_para in safe.splitlines():
        words = raw_para.split()
        if not words:
            lines.append("")
            continue
        cur = ""
        for word in words:
            candidate = f"{cur} {word}".strip() if cur else word
            if pdf.get_string_width(candidate) <= max_w:
                cur = candidate
            else:
                if cur:
                    lines.append(cur)
                if pdf.get_string_width(word) <= max_w:
                    cur = word
                else:
                    # Potong kata super panjang agar tidak keluar kolom
                    chunk = ""
                    for ch in word:
                        if pdf.get_string_width(chunk + ch) <= max_w:
                            chunk += ch
                        else:
                            if chunk:
                                lines.append(chunk)
                            chunk = ch
                    cur = chunk
        if cur:
            lines.append(cur)
    return lines or [""]


def _fmt_date_id_long(value) -> str:
    """Format tanggal Indonesia panjang, misal: '12 Juni 2026'."""
    if isinstance(value, date):
        return f"{value.day} {_BULAN_ID[value.month]} {value.year}"
    raw = str(value or "").strip()
    if raw:
        try:
            d = date.fromisoformat(raw[:10])
            return f"{d.day} {_BULAN_ID[d.month]} {d.year}"
        except ValueError:
            return _safe_text(raw)
    today = date.today()
    return f"{today.day} {_BULAN_ID[today.month]} {today.year}"


def _sq_attr(sq, name: str, default=""):
    if isinstance(sq, dict):
        return sq.get(name, default)
    return getattr(sq, name, default)


def generate_penawaran_pdf(sq, company: Optional[models.CompanyProfile] = None) -> bytes:
    """Cetak PDF Penawaran Harga (Sales Quotation) persis format resmi PT. MANNA
    Engineering Teknik Indonesia (multi-item Part Name, Kop Surat merah-hijau,
    stempel & tanda tangan Yohanes Susanto, serta footer alamat merah).
    """
    _resolve_company(company)

    # Ekstrak daftar item (mendukung objek SalesQuotation maupun dict draft untuk preview)
    if isinstance(sq, dict):
        raw_items = sq.get("items")
        items, _ = services.normalize_quotation_items(
            raw_items if isinstance(raw_items, list) and len(raw_items) > 0 else None,
            fallback_desc=str(sq.get("deskripsi_jasa", "")),
            fallback_qty=sq.get("qty", 1) or 1,
            fallback_harga=sq.get("harga_satuan", 0.0) or 0.0,
        )
        if not items:
            items = [
                {
                    "item_number": "",
                    "no_cs": "",
                    "drawing_no": "",
                    "part_name": str(sq.get("deskripsi_jasa", "")).strip(),
                    "material": "",
                    "type_of_work": "",
                    "qty": 1,
                    "satuan": "UNIT",
                    "harga_satuan": 0.0,
                    "subtotal": 0.0,
                }
            ]
    else:
        items = services.get_quotation_items(sq)

    no_penawaran = str(_sq_attr(sq, "no_penawaran", "")).strip()
    no_pr = str(_sq_attr(sq, "no_pr", "") or "").strip()
    tanggal_val = _sq_attr(sq, "tanggal", date.today())
    kota = str(_sq_attr(sq, "kota", "Bekasi") or "Bekasi").strip()
    nama_klien = str(_sq_attr(sq, "nama_klien", "")).strip()
    alamat_klien = str(_sq_attr(sq, "alamat_klien", "") or "").strip()
    if not alamat_klien and nama_klien:
        alamat_klien = services.cari_alamat_klien(nama_klien)
    pic_klien = str(_sq_attr(sq, "pic_klien", "") or "").strip()
    departemen_klien = str(_sq_attr(sq, "departemen_klien", "") or "").strip()
    perkiraan_penyerahan = (
        str(_sq_attr(sq, "perkiraan_penyerahan", "30 Hari setelah terima PO") or "").strip()
        or "30 Hari setelah terima PO"
    )
    masa_berlaku = (
        str(_sq_attr(sq, "masa_berlaku", "1 Minggu dari penawaran") or "").strip()
        or "1 Minggu dari penawaran"
    )
    syarat_pembayaran = (
        str(_sq_attr(sq, "syarat_pembayaran", "30 Hari") or "").strip()
        or "30 Hari"
    )
    catatan_pajak = str(_sq_attr(sq, "catatan_pajak", "Harga belum termasuk PPN 11%") or "").strip()
    nama_penandatangan = (
        str(_sq_attr(sq, "nama_penandatangan", "Yohanes Susanto") or "").strip()
        or "Yohanes Susanto"
    )
    tampilkan_ttd = bool(_sq_attr(sq, "tampilkan_ttd", True))
    show_item_number = bool(_sq_attr(sq, "show_item_number", True))
    show_no_cs = bool(_sq_attr(sq, "show_no_cs", True))
    show_drawing_no = bool(_sq_attr(sq, "show_drawing_no", True))
    show_material = bool(_sq_attr(sq, "show_material", True))
    show_type_of_work = bool(_sq_attr(sq, "show_type_of_work", True))

    header_img = models.resolve_asset_path(models.DEFAULT_QUOTATION_HEADER_ASSET)
    footer_img = models.resolve_asset_path(models.DEFAULT_QUOTATION_FOOTER_ASSET)
    sig_img = models.resolve_asset_path(models.DEFAULT_QUOTATION_SIG_ASSET)

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(15.0, 12.0, 15.0)

    def _draw_page_chrome() -> None:
        # 1) Kop Surat Header PT. MANNA (merah #E6232A & hijau #B2D027 + double line)
        if header_img.is_file():
            pdf.image(str(header_img), x=21.0, y=13.5, w=168.0)
        else:
            pdf.set_text_color(230, 35, 42)
            pdf.set_font("Times", "B", 28)
            pdf.set_xy(58.0, 16.0)
            pdf.cell(128.0, 11.0, "PT. MANNA", align="C")
            pdf.set_fill_color(178, 208, 39)
            pdf.rect(62.0, 29.0, 120.0, 7.5, style="F")
            pdf.set_font("Times", "B", 11)
            pdf.set_xy(62.0, 29.3)
            pdf.cell(120.0, 7.0, "E N G I N E E R I N G   T E K N I K   I N D O N E S I A", align="C")
            pdf.set_draw_color(178, 208, 39)
            pdf.set_line_width(0.6)
            pdf.line(21.0, 44.0, 189.0, 44.0)
            pdf.line(21.0, 45.4, 189.0, 45.4)
            pdf.set_text_color(0, 0, 0)
            pdf.set_draw_color(0, 0, 0)

        # 2) Footer Alamat Merah PT. MANNA
        if footer_img.is_file():
            pdf.image(str(footer_img), x=31.0, y=272.5, w=148.0)
        else:
            pdf.set_text_color(230, 35, 42)
            pdf.set_font("Helvetica", "", 8.5)
            pdf.set_xy(15.0, 272.5)
            pdf.cell(180.0, 4.3, "Taman Galaxi. Jl.Galaxi raya I. Blok B. No.289 - B. Jaka setia,", align="C")
            pdf.set_xy(15.0, 276.8)
            pdf.cell(180.0, 4.3, "Bekasi Selatan, Kota bekasi. (17147)", align="C")
            pdf.set_xy(15.0, 281.1)
            pdf.cell(
                180.0,
                4.3,
                "Telp : 021-82419682, 021-82747921, Fax : 021-82419654  |  Email: santo.mannaindonesia@yahoo.com",
                align="C",
            )
            pdf.set_text_color(0, 0, 0)

        pdf.set_text_color(0, 0, 0)
        pdf.set_draw_color(0, 0, 0)

    # Lebar kolom tabel (total selalu = 180.0 mm pada A4 margin 15 mm; kolom opsional yang di-hide meluaskan Part Name)
    col_x0 = 15.0
    opt_count = sum(int(flag) for flag in (show_item_number, show_no_cs, show_drawing_no, show_material, show_type_of_work))
    compact = opt_count >= 4

    w_no = 6.5 if compact else 7.0
    w_item = (19.5 if compact else 24.0) if show_item_number else 0.0
    w_cs = (15.0 if compact else 18.5) if show_no_cs else 0.0
    w_dwg = (17.5 if compact else 20.5) if show_drawing_no else 0.0
    w_mat = (15.5 if compact else 18.5) if show_material else 0.0
    w_work = (18.5 if compact else 20.0) if show_type_of_work else 0.0
    w_qty_num = 6.5 if compact else 7.5
    w_qty_unit = 9.5 if compact else 11.0
    w_price = 17.5 if compact else 19.0
    w_amount = 19.5 if compact else 21.0
    w_part = 180.0 - (w_no + w_item + w_cs + w_dwg + w_mat + w_work + w_qty_num + w_qty_unit + w_price + w_amount)
    hdr_font_size = 7.4 if compact else 8.5

    def _draw_table_header(y_pos: float) -> float:
        hdr_h = 6.8
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.32)
        pdf.set_text_color(0, 0, 0)
        pdf.set_font("Times", "B", hdr_font_size)

        headers = [(w_no, "NO.")]
        if show_item_number:
            headers.append((w_item, "Item Number"))
        if show_no_cs:
            headers.append((w_cs, "NO CS"))
        if show_drawing_no:
            headers.append((w_dwg, "Drawing No"))
        headers.append((w_part, "Part Name"))
        if show_material:
            headers.append((w_mat, "Material"))
        if show_type_of_work:
            headers.append((w_work, "Type of Work"))
        headers.extend(
            [
                (w_qty_num + w_qty_unit, "QTY"),
                (w_price, "Prices"),
                (w_amount, "Amount Price"),
            ]
        )
        cx = col_x0
        for cw, title in headers:
            pdf.rect(cx, y_pos, cw, hdr_h)
            pdf.set_xy(cx, y_pos + 0.3)
            pdf.cell(cw, hdr_h - 0.6, title, border=0, align="C")
            cx += cw
        return y_pos + hdr_h

    pdf.add_page()
    _draw_page_chrome()

    # --- Baris Tanggal (Kiri Atas) ---
    pdf.set_font("Times", "", 10.5)
    pdf.set_xy(15.0, 56.5)
    pdf.cell(100.0, 5.5, _safe_text(f"{kota}, {_fmt_date_id_long(tanggal_val)}"), border=0, align="L")

    # --- Blok 2 Kolom: Judul + No. Penawaran + No. PR (Kiri) & Data Klien (Kanan) ---
    meta_y = 68.5
    pdf.set_font("Times", "B", 10.5)
    pdf.set_xy(15.0, meta_y)
    pdf.cell(90.0, 5.5, "PENAWARAN HARGA", border=0, align="L")

    pdf.set_font("Times", "", 10.0)
    pdf.set_xy(15.0, meta_y + 12.5)
    pdf.cell(95.0, 5.5, _safe_text(f"NO: {no_penawaran}"), border=0, align="L")
    if no_pr:
        pdf.set_xy(15.0, meta_y + 18.0)
        pdf.cell(95.0, 5.5, _safe_text(f"NO PR: {no_pr}"), border=0, align="L")
        left_end_y = meta_y + 24.5
    else:
        left_end_y = meta_y + 19.0

    # Kolom Kanan: Nama PT Klien, Alamat, Kepada, Departemen
    rx = 127.0
    rw = 68.0
    ry = meta_y
    pdf.set_font("Times", "B", 10.0)
    for ln in _wrap_text_lines(pdf, nama_klien, rw):
        pdf.set_xy(rx, ry)
        pdf.cell(rw, 5.2, ln, border=0, align="L")
        ry += 5.2

    pdf.set_font("Times", "", 10.0)
    if alamat_klien:
        for ln in _wrap_text_lines(pdf, alamat_klien, rw):
            pdf.set_xy(rx, ry)
            pdf.cell(rw, 5.2, ln, border=0, align="L")
            ry += 5.2

    if pic_klien:
        pdf.set_xy(rx + 4.5, ry)
        pdf.cell(16.5, 5.2, "Kepada :", border=0, align="L")
        pic_lines = _wrap_text_lines(pdf, pic_klien, rw - 21.0)
        for p_idx, pln in enumerate(pic_lines):
            pdf.set_xy(rx + 21.0, ry + p_idx * 5.2)
            pdf.cell(rw - 21.0, 5.2, pln, border=0, align="L")
        ry += max(1, len(pic_lines)) * 5.2

    if departemen_klien:
        dept_x = rx + 21.0 if pic_klien else rx + 4.5
        for dln in _wrap_text_lines(pdf, departemen_klien, (rx + rw) - dept_x):
            pdf.set_xy(dept_x, ry)
            pdf.cell((rx + rw) - dept_x, 5.2, dln, border=0, align="L")
            ry += 5.2

    # --- Salam Pembuka ---
    y = max(left_end_y + 13.0, ry + 7.0, 102.0)
    pdf.set_font("Times", "", 11.0)
    pdf.set_xy(15.0, y)
    pdf.cell(180.0, 5.8, "Dengan hormat,", border=0, align="L")
    y += 5.8
    pdf.set_xy(15.0, y)
    pdf.cell(
        180.0,
        5.8,
        "Dengan ini kami mengajukan penawaran harga, dengan perincian sebagai berikut:",
        border=0,
        align="L",
    )
    y += 6.6

    # --- Tabel Multi-Item Part Name ---
    y = _draw_table_header(y)
    max_body_y = 264.0
    line_h = 4.2
    grand_total = 0.0

    for idx, it in enumerate(items, start=1):
        qty_val = int(it.get("qty", 1) or 1)
        price_val = float(it.get("harga_satuan", 0.0) or 0.0)
        amt_val = round(float(it.get("subtotal", qty_val * price_val)), 2)
        grand_total += amt_val

        row_font_size = 6.9 if compact else 7.3
        pdf.set_font("Times", "B", row_font_size)
        item_lines = _wrap_text_lines(pdf, str(it.get("item_number", "")), w_item - 1.2) if show_item_number else []
        cs_lines = _wrap_text_lines(pdf, str(it.get("no_cs", "")), w_cs - 1.2) if show_no_cs else []
        dwg_lines = _wrap_text_lines(pdf, str(it.get("drawing_no", "")), w_dwg - 1.2) if show_drawing_no else []
        part_lines = _wrap_text_lines(pdf, str(it.get("part_name", "")), w_part - 2.0)
        mat_lines = _wrap_text_lines(pdf, str(it.get("material", "")), w_mat - 1.2) if show_material else []
        work_lines = _wrap_text_lines(pdf, str(it.get("type_of_work", "")), w_work - 1.2) if show_type_of_work else []
        unit_lines = _wrap_text_lines(pdf, str(it.get("satuan", "UNIT")), w_qty_unit - 0.8)

        max_lines = max(
            len(item_lines),
            len(cs_lines),
            len(dwg_lines),
            len(part_lines),
            len(mat_lines),
            len(work_lines),
            len(unit_lines),
            1,
        )
        row_h = max(6.8, max_lines * line_h + 2.4)

        if y + row_h > max_body_y:
            pdf.add_page()
            _draw_page_chrome()
            y = _draw_table_header(54.0)

        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.32)
        pdf.set_font("Times", "B", row_font_size)

        cell_specs = [(w_no, [str(idx)], "C", 0.0)]
        if show_item_number:
            cell_specs.append((w_item, item_lines, "C", 0.9))
        if show_no_cs:
            cell_specs.append((w_cs, cs_lines, "C", 0.9))
        if show_drawing_no:
            cell_specs.append((w_dwg, dwg_lines, "C", 0.9))
        cell_specs.append((w_part, part_lines, "L", 1.2))
        if show_material:
            cell_specs.append((w_mat, mat_lines, "C", 0.9))
        if show_type_of_work:
            cell_specs.append((w_work, work_lines, "C", 0.9))
        cell_specs.extend(
            [
                (w_qty_num, [f"{qty_val:,}"], "C", 0.4),
                (w_qty_unit, unit_lines, "C", 0.4),
                (w_price, [f"{price_val:,.0f}"], "R", 1.2),
                (w_amount, [f"{amt_val:,.0f}"], "R", 1.2),
            ]
        )
        cx = col_x0
        for cw, lines, align, pad in cell_specs:
            pdf.rect(cx, y, cw, row_h)
            text_block_h = len(lines) * line_h
            ty = y + (row_h - text_block_h) / 2.0
            for ln in lines:
                if align == "L":
                    pdf.set_xy(cx + pad, ty)
                    pdf.cell(cw - 2 * pad, line_h, ln, border=0, align="L")
                elif align == "R":
                    pdf.set_xy(cx + pad, ty)
                    pdf.cell(cw - 2 * pad, line_h, ln, border=0, align="R")
                else:
                    pdf.set_xy(cx, ty)
                    pdf.cell(cw, line_h, ln, border=0, align="C")
                ty += line_h
            cx += cw

        y += row_h

    # --- Baris TOTAL : di dalam tabel (garis vertikal tetap lurus sampai bawah) ---
    tot_h = 6.8
    if y + tot_h > max_body_y:
        pdf.add_page()
        _draw_page_chrome()
        y = _draw_table_header(54.0)

    pdf.set_draw_color(0, 0, 0)
    pdf.set_line_width(0.32)
    pdf.set_font("Times", "B", hdr_font_size)
    tot_cols = [(w_no, "")]
    if show_item_number:
        tot_cols.append((w_item, ""))
    if show_no_cs:
        tot_cols.append((w_cs, ""))
    if show_drawing_no:
        tot_cols.append((w_dwg, ""))
    tot_cols.append((w_part, ""))
    if show_material:
        tot_cols.append((w_mat, ""))
    if show_type_of_work:
        tot_cols.append((w_work, ""))
    tot_cols.extend(
        [
            (w_qty_num, ""),
            (w_qty_unit, ""),
            (w_price, "TOTAL :"),
            (w_amount, f"{grand_total:,.0f}"),
        ]
    )
    cx = col_x0
    for cw, txt in tot_cols:
        pdf.rect(cx, y, cw, tot_h)
        if txt:
            pdf.set_xy(cx + 1.0, y + 0.3)
            pdf.cell(cw - 2.4, tot_h - 0.6, txt, border=0, align="R")
        cx += cw
    y += tot_h

    # --- Syarat Penawaran + Penutup + Tanda Tangan & Stempel ---
    # Pastikan blok syarat + tanda tangan tidak bertabrakan dengan footer merah (y=272.5)
    terms_and_sig_need = 92.0
    if y + terms_and_sig_need > 268.0:
        pdf.add_page()
        _draw_page_chrome()
        y = 56.0
    else:
        y += 16.0 if len(items) <= 4 else 10.0

    pdf.set_font("Times", "", 11.0)
    terms = [
        ("Perkiraan penyerahan barang", perkiraan_penyerahan),
        ("Masa berlakunya penawaran", masa_berlaku),
        ("Syarat pembayaran", syarat_pembayaran),
    ]
    for lbl, val in terms:
        pdf.set_xy(15.0, y)
        pdf.cell(112.0, 6.2, _safe_text(lbl), border=0, align="L")
        pdf.set_xy(128.0, y)
        pdf.cell(67.0, 6.2, _safe_text(f": {val}"), border=0, align="L")
        y += 6.2

    if catatan_pajak:
        pdf.set_xy(15.0, y)
        pdf.cell(180.0, 6.2, _safe_text(catatan_pajak), border=0, align="L")
        y += 6.2

    pdf.set_xy(15.0, y)
    pdf.cell(180.0, 6.2, "Demikian penawaran harga yang dapat kami sampaikan.", border=0, align="L")
    y += 6.2
    pdf.set_xy(15.0, y)
    pdf.cell(
        180.0,
        6.2,
        "Sambil menunggu kabar baik dari bapak kami ucapkan terima kasih.",
        border=0,
        align="L",
    )
    y += 11.5

    # Blok Tanda Tangan Kanan (Hormat kami + stempel/TTD + Yohanes Susanto)
    sig_x = 128.0
    sig_w = 50.0
    pdf.set_font("Times", "", 11.5)
    pdf.set_xy(sig_x, y)
    pdf.cell(sig_w, 6.0, "Hormat kami", border=0, align="L")

    if tampilkan_ttd and sig_img.is_file():
        # Posisi stempel & tanda tangan tumpang tindih ringan seperti dokumen asli
        pdf.image(str(sig_img), x=sig_x + 3.0, y=y + 2.5, w=34.0)

    pdf.set_xy(sig_x, y + 31.0)
    pdf.cell(sig_w, 6.0, _safe_text(nama_penandatangan), border=0, align="L")

    return bytes(pdf.output())


def generate_laporan_kas_pdf(
    transaksi_rows: list[dict],
    ringkasan: dict,
    judul: str = "LAPORAN AKUNTANSI & BUKU KAS",
    company: Optional[models.CompanyProfile] = None,
) -> bytes:
    """Cetak PDF Buku Kas Harian / Laporan Akuntansi Global dengan Kop Surat & Logo perusahaan."""
    profile = _resolve_company(company)
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    _render_header(pdf, f"{judul} ({ringkasan.get('periode', 'Semua Periode')})", company=profile)

    # Ringkasan Keuangan
    pdf.set_fill_color(240, 244, 252)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(63, 7, f"Total Pemasukan: {_fmt_rp(ringkasan.get('total_pemasukan', 0))}", border=1, fill=True)
    pdf.cell(63, 7, f"Total Pengeluaran: {_fmt_rp(ringkasan.get('total_pengeluaran', 0))}", border=1, fill=True)
    pdf.cell(
        64,
        7,
        f"Saldo Bersih: {_fmt_rp(ringkasan.get('saldo_bersih', 0))}",
        border=1,
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(95, 6, f"Saldo Kas Tunai: {_fmt_rp(ringkasan.get('saldo_tunai', 0))}", border=1)
    pdf.cell(
        95,
        6,
        f"Saldo Transfer Bank: {_fmt_rp(ringkasan.get('saldo_bank', 0))}",
        border=1,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    # Tabel Buku Kas (kronologis)
    pdf.set_fill_color(230, 235, 245)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(21, 7, "Tanggal", border=1, align="C", fill=True)
    pdf.cell(32, 7, "Kategori", border=1, align="L", fill=True)
    pdf.cell(57, 7, "Keterangan", border=1, align="L", fill=True)
    pdf.cell(26, 7, "Pemasukan", border=1, align="R", fill=True)
    pdf.cell(26, 7, "Pengeluaran", border=1, align="R", fill=True)
    pdf.cell(28, 7, "Saldo", border=1, align="R", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 8)
    kronologis = list(reversed(transaksi_rows))
    if not kronologis:
        pdf.cell(190, 7, "Belum ada transaksi kas pada periode ini.", border=1, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for t in kronologis:
            ket = _safe_text(t.get("keterangan", ""))
            if len(ket) > 36:
                ket = ket[:33] + "..."
            kat = _safe_text(t.get("kategori", ""))
            if len(kat) > 20:
                kat = kat[:17] + "..."
            pdf.cell(21, 6.5, _safe_text(t.get("tanggal_str", "")), border=1, align="C")
            pdf.cell(32, 6.5, kat, border=1, align="L")
            pdf.cell(57, 6.5, ket, border=1, align="L")
            pdf.cell(26, 6.5, f"{t.get('pemasukan', 0):,.0f}" if t.get("pemasukan", 0) else "-", border=1, align="R")
            pdf.cell(26, 6.5, f"{t.get('pengeluaran', 0):,.0f}" if t.get("pengeluaran", 0) else "-", border=1, align="R")
            pdf.cell(
                28,
                6.5,
                f"{t.get('saldo_berjalan', 0):,.0f}",
                border=1,
                align="R",
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )

    pdf.ln(10)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.cell(95, 6, "Disiapkan Oleh,", border=0, align="C")
    pdf.cell(95, 6, "Disetujui Oleh (Akuntansi / Owner),", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(16)
    pdf.cell(95, 6, "( ________________________ )", border=0, align="C")
    pdf.cell(95, 6, "( ________________________ )", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())


def generate_po_supplier_pdf(po_sup, company: Optional[models.CompanyProfile] = None) -> bytes:
    """Cetak PDF Purchase Order (PO) ke Supplier (mendukung multi-item & spesifikasi produk)."""
    profile = _resolve_company(company)
    items = services.get_po_supplier_items(po_sup)
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    _render_header(pdf, "PURCHASE ORDER (PO SUPPLIER)", company=profile)

    alamat_sup = (getattr(po_sup, "alamat_supplier", "") or "").strip() or services.cari_alamat_supplier(
        po_sup.nama_supplier
    )
    meta_rows = [
        ("Nomor PO Supplier", po_sup.no_po_supplier),
        ("Tanggal PO", _fmt_date(po_sup.tanggal_po)),
        ("Jatuh Tempo", _fmt_date(po_sup.jatuh_tempo)),
        ("Kepada Supplier", po_sup.nama_supplier),
    ]
    if alamat_sup:
        meta_rows.append(("Alamat Supplier", alamat_sup))
    if getattr(po_sup, "kontak_supplier", ""):
        meta_rows.append(("Kontak / PIC", po_sup.kontak_supplier))
    if getattr(po_sup, "referensi_po_customer", ""):
        meta_rows.append(("Ref. PO Customer", po_sup.referensi_po_customer))
    meta_rows.append(("Status Bayar", po_sup.status_bayar))

    for label, val in meta_rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(45, 6.5, _safe_text(label), border=0)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6.5, _safe_text(f": {val}"), border=0, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)

    subtotal = round(sum(float(it["subtotal"]) for it in items), 2)
    ppn = round(subtotal * (po_sup.ppn_persen / 100.0), 2)
    sisa_bayar = max(0.0, round(po_sup.total_nilai - po_sup.dibayar, 2))

    # Header Tabel (Total Lebar = 190mm)
    pdf.set_fill_color(230, 235, 245)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(10, 8, "No", border=1, align="C", fill=True)
    pdf.cell(50, 8, "Nama Barang / Jasa", border=1, align="L", fill=True)
    pdf.cell(50, 8, "Spesifikasi Produk", border=1, align="L", fill=True)
    pdf.cell(20, 8, "Qty", border=1, align="C", fill=True)
    pdf.cell(28, 8, "Harga Satuan", border=1, align="R", fill=True)
    pdf.cell(32, 8, "Subtotal", border=1, align="R", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 9)
    for idx, it in enumerate(items, start=1):
        _render_multi_wrap_row(
            pdf,
            [
                (10, str(idx), "C"),
                (50, it["nama_item"], "L"),
                (50, it.get("spesifikasi", "") or "-", "L"),
                (20, f"{it['qty']} {it.get('satuan', 'pcs')}", "C"),
                (28, f"{float(it['harga_satuan']):,.0f}", "R"),
                (32, f"{float(it['subtotal']):,.0f}", "R"),
            ],
        )
    pdf.ln(5)

    summary_rows = [
        ("Subtotal :", _fmt_rp(subtotal)),
        (f"PPN ({po_sup.ppn_persen:g}%) :", _fmt_rp(ppn)),
        ("Total Nilai PO :", _fmt_rp(po_sup.total_nilai)),
        ("Sudah Dibayar :", _fmt_rp(po_sup.dibayar)),
        ("Sisa Tagihan Supplier :", _fmt_rp(sisa_bayar)),
    ]
    for idx, (lbl, val) in enumerate(summary_rows):
        is_bold = idx in (2, 4)
        pdf.set_font("Helvetica", "B" if is_bold else "", 10)
        pdf.cell(150, 6.8, _safe_text(lbl), border=0, align="R")
        pdf.cell(40, 6.8, _safe_text(val), border=0, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(14)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(95, 6, "Dipesan Oleh (Purchasing / Staf 1),", border=0, align="C")
    pdf.cell(95, 6, "Disetujui Oleh (Pimpinan / Supplier),", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(18)
    pdf.cell(95, 6, "( ________________________ )", border=0, align="C")
    pdf.cell(95, 6, "( ________________________ )", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    return bytes(pdf.output())


# ==============================================================================
# CETAK FORM JADI (PRE-PRINTED) PT MANNA — POSISI PAS DI TENGAH KERTAS A4
# ==============================================================================
_BULAN_ID = (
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

_ANGKA_ID = (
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


def _terbilang_int(n: int) -> str:
    if n < 0:
        return "Minus " + _terbilang_int(-n)
    if n < 12:
        return _ANGKA_ID[n]
    if n < 20:
        return _terbilang_int(n - 10) + " Belas"
    if n < 100:
        sisa = n % 10
        return _terbilang_int(n // 10) + " Puluh" + (f" {_terbilang_int(sisa)}" if sisa else "")
    if n < 200:
        sisa = n - 100
        return "Seratus" + (f" {_terbilang_int(sisa)}" if sisa else "")
    if n < 1000:
        sisa = n % 100
        return _terbilang_int(n // 100) + " Ratus" + (f" {_terbilang_int(sisa)}" if sisa else "")
    if n < 2000:
        sisa = n - 1000
        return "Seribu" + (f" {_terbilang_int(sisa)}" if sisa else "")
    if n < 1_000_000:
        sisa = n % 1000
        return _terbilang_int(n // 1000) + " Ribu" + (f" {_terbilang_int(sisa)}" if sisa else "")
    if n < 1_000_000_000:
        sisa = n % 1_000_000
        return _terbilang_int(n // 1_000_000) + " Juta" + (f" {_terbilang_int(sisa)}" if sisa else "")
    if n < 1_000_000_000_000:
        sisa = n % 1_000_000_000
        return _terbilang_int(n // 1_000_000_000) + " Miliar" + (f" {_terbilang_int(sisa)}" if sisa else "")
    sisa = n % 1_000_000_000_000
    return _terbilang_int(n // 1_000_000_000_000) + " Triliun" + (f" {_terbilang_int(sisa)}" if sisa else "")


def terbilang_rupiah(amount: float) -> str:
    """Konversi nominal Rupiah menjadi kalimat Terbilang Bahasa Indonesia."""
    angka = int(round(float(amount or 0.0)))
    if angka == 0:
        return "Nol Rupiah"
    return f"{_terbilang_int(angka)} Rupiah"


def _new_a4_preprinted_pdf() -> FPDF:
    """Siapkan kanvas A4 (210x297 mm) tanpa margin & tanpa auto page break untuk cetak overlay form jadi."""
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(0.0, 0.0, 0.0)
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()
    pdf.set_text_color(0, 0, 0)
    return pdf


def _wrap_text_lines(pdf: FPDF, text: str, max_w: float, line_h: float = 4.5) -> list[str]:
    clean = _safe_text(text).strip()
    if not clean:
        return []
    lines = pdf.multi_cell(max_w, line_h, clean, border=0, align="L", dry_run=True, output="LINES")
    return [ln for ln in (lines or []) if ln is not None]


def generate_po_supplier_preprinted_pdf(po_sup, company: Optional[models.CompanyProfile] = None) -> bytes:
    """Cetak overlay teks saja untuk Form Jadi PURCHASE ORDER PT MANNA (211x161mm, pas di tengah A4)."""
    profile = _resolve_company(company)
    items = services.get_po_supplier_items(po_sup)
    pdf = _new_a4_preprinted_pdf()

    # Form fisik 211x161 mm -> pas di tengah lebar A4 (210mm): base_x = -0.5mm, base_y = 0mm
    ox = -0.5 + float(getattr(profile, "offset_po_x", 0.0) or 0.0)
    oy = 0.0 + float(getattr(profile, "offset_po_y", 0.0) or 0.0)

    # NO. (kotak x=29..72, y=51..60)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(ox + 31.0, oy + 53.0)
    pdf.cell(40.0, 5.5, _safe_text(po_sup.no_po_supplier), border=0, align="L")

    # DATE (sejajar label DATE : y=64..69)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_xy(ox + 31.0, oy + 64.0)
    pdf.cell(45.0, 5.0, _fmt_date(po_sup.tanggal_po), border=0, align="L")

    # TO. (kotak x=107..196, y=42..66)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_xy(ox + 126.0, oy + 44.0)
    pdf.cell(68.0, 5.0, _safe_text(po_sup.nama_supplier), border=0, align="L")

    alamat_sup = (getattr(po_sup, "alamat_supplier", "") or "").strip() or services.cari_alamat_supplier(
        po_sup.nama_supplier
    )
    kontak = (getattr(po_sup, "kontak_supplier", "") or "").strip()
    detail_parts = [p for p in (alamat_sup, kontak) if p]
    if detail_parts:
        detail_txt = "\n".join(detail_parts)
        pdf.set_font("Helvetica", "", 8.0)
        pdf.set_xy(ox + 111.0, oy + 49.5)
        pdf.multi_cell(83.0, 3.8, _safe_text(detail_txt), border=0, align="L")

    ref_po = (getattr(po_sup, "referensi_po_customer", "") or "").strip()
    if ref_po:
        pdf.set_font("Helvetica", "I", 8)
        pdf.set_xy(ox + 111.0, oy + 60.5)
        pdf.cell(83.0, 4.2, _safe_text(f"Ref. PO: {ref_po}"), border=0, align="L")

    # Tabel item (area isi y=78..125.5; kolom: QTY 10..30, DESC 30..120, UNIT PRICE 120..154, AMOUNT 154..200)
    y_curr = oy + 80.0
    max_body_y = oy + (119.0 if float(po_sup.ppn_persen or 0.0) > 0 else 124.5)
    pdf.set_font("Helvetica", "", 8.8)

    subtotal = 0.0
    for it in items:
        subtotal = round(subtotal + float(it["subtotal"]), 2)
        if y_curr >= max_body_y:
            break
        desc_text = it["nama_item"]
        spec_text = (it.get("spesifikasi", "") or "").strip()
        full_desc = f"{desc_text}\nSpek: {spec_text}" if spec_text else desc_text

        lines = _wrap_text_lines(pdf, full_desc, 86.0, 4.3)
        if not lines:
            lines = [desc_text]
        row_h = max(len(lines) * 4.3, 4.5)
        if y_curr + row_h > max_body_y:
            avail_lines = max(1, int((max_body_y - y_curr) // 4.3))
            lines = lines[:avail_lines]
            row_h = len(lines) * 4.3

        pdf.set_xy(ox + 11.0, y_curr)
        pdf.cell(18.0, 4.5, _safe_text(f"{it['qty']} {it.get('satuan', 'pcs')}"), border=0, align="C")

        pdf.set_xy(ox + 32.0, y_curr)
        pdf.multi_cell(86.0, 4.3, _safe_text("\n".join(lines)), border=0, align="L")

        pdf.set_xy(ox + 121.0, y_curr)
        pdf.cell(31.0, 4.5, f"{float(it['harga_satuan']):,.0f}", border=0, align="R")

        pdf.set_xy(ox + 155.0, y_curr)
        pdf.cell(43.0, 4.5, f"{float(it['subtotal']):,.0f}", border=0, align="R")

        y_curr += row_h + 1.5

    # Baris PPN di bawah item bila ada PPN
    ppn_persen = float(po_sup.ppn_persen or 0.0)
    if ppn_persen > 0:
        ppn_val = round(subtotal * (ppn_persen / 100.0), 2)
        y_ppn = max(y_curr, oy + 120.0)
        pdf.set_font("Helvetica", "I", 8.5)
        pdf.set_xy(ox + 32.0, y_ppn)
        pdf.cell(86.0, 4.5, _safe_text(f"PPN ({ppn_persen:g}%)"), border=0, align="R")
        pdf.set_xy(ox + 155.0, y_ppn)
        pdf.cell(43.0, 4.5, f"{ppn_val:,.0f}", border=0, align="R")

    # TOTAL (kotak x=154..200, y=126..135)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(ox + 155.0, oy + 128.0)
    pdf.cell(43.0, 5.5, _fmt_rp(po_sup.total_nilai), border=0, align="R")

    # SAY : (Terbilang, kotak x=120..200, y=137..156)
    terbilang_txt = terbilang_rupiah(po_sup.total_nilai)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_xy(ox + 122.0, oy + 139.0)
    pdf.multi_cell(76.0, 4.2, _safe_text(f"              {terbilang_txt}"), border=0, align="L")

    return bytes(pdf.output())


def generate_surat_jalan_preprinted_pdf(
    jo,
    qty_kirim: int = 0,
    no_pol: str = "",
    company: Optional[models.CompanyProfile] = None,
    tujuan_nama: str = "",
    tujuan_alamat: str = "",
) -> bytes:
    """Cetak overlay teks saja untuk Form Jadi SURAT JALAN PT MANNA (211x161mm, pas di tengah A4)."""
    profile = _resolve_company(company)
    items = services.get_job_order_items(jo)
    pdf = _new_a4_preprinted_pdf()

    # Form fisik 211x161 mm -> pas di tengah lebar A4 (210mm): base_x = -0.5mm, base_y = 0mm
    ox = -0.5 + float(getattr(profile, "offset_sj_x", 0.0) or 0.0)
    oy = 0.0 + float(getattr(profile, "offset_sj_y", 0.0) or 0.0)

    today = date.today()
    # Bekasi, <DD Bulan> 20<YY> (y=3..8)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(ox + 157.0, oy + 2.6)
    pdf.cell(28.0, 4.5, _safe_text(f"{today.day:02d} {_BULAN_ID[today.month]}"), border=0, align="C")
    pdf.set_xy(ox + 190.5, oy + 2.6)
    pdf.cell(10.0, 4.5, today.strftime("%y"), border=0, align="L")

    nama_tujuan_final = (tujuan_nama or "").strip() or jo.nama_klien
    alamat_tujuan_final = (tujuan_alamat or "").strip()
    if not alamat_tujuan_final:
        if (tujuan_nama or "").strip():
            alamat_tujuan_final = (
                services.cari_alamat_supplier(nama_tujuan_final)
                or services.cari_alamat_klien(nama_tujuan_final)
            )
        else:
            alamat_tujuan_final = services.cari_alamat_klien(jo.nama_klien)

    # Customer / Tujuan : (kotak x=126..203, 3 baris titik-titik di y=23.5, 30.0, 36.2)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_xy(ox + 130.0, oy + 22.8)
    pdf.cell(70.0, 4.8, _safe_text(nama_tujuan_final), border=0, align="L")

    pdf.set_font("Helvetica", "", 8.5)
    addr_lines = _wrap_text_lines(pdf, alamat_tujuan_final, 70.0, 4.5) if alamat_tujuan_final else []
    if addr_lines:
        pdf.set_xy(ox + 130.0, oy + 29.5)
        pdf.cell(70.0, 4.5, _safe_text(addr_lines[0]), border=0, align="L")
        baris3 = addr_lines[1] if len(addr_lines) > 1 else f"Ref. PO: {jo.no_po}"
        pdf.set_xy(ox + 130.0, oy + 35.7)
        pdf.cell(70.0, 4.5, _safe_text(baris3), border=0, align="L")
    else:
        pdf.set_xy(ox + 130.0, oy + 29.5)
        pdf.cell(70.0, 4.5, _safe_text(f"Ref. PO: {jo.no_po}"), border=0, align="L")

    # SURAT JALAN No. : (mulai x=53, y=39.5)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_xy(ox + 53.0, oy + 39.5)
    pdf.cell(68.0, 4.5, _safe_text(f"SJ/{jo.no_po}"), border=0, align="L")

    # No. Pol (mulai x=88, y=44.4)
    if (no_pol or "").strip():
        pdf.set_font("Helvetica", "", 8.5)
        pdf.set_xy(ox + 88.0, oy + 44.4)
        pdf.cell(36.0, 4.2, _safe_text(no_pol.strip()), border=0, align="L")

    # 10 baris bergaris tetap (Banyaknya: x=11..37, Nama Barang: x=37..202)
    row_ys = [59.3, 66.3, 73.3, 80.3, 87.3, 94.2, 101.0, 107.6, 114.1, 120.6]
    pdf.set_font("Helvetica", "", 9)
    qty_tampil = int(qty_kirim) if qty_kirim > 0 else int(jo.qty_order)

    row_idx = 0
    for it in items:
        if row_idx >= len(row_ys):
            break
        sat = it.get("satuan", "pcs") or "pcs"
        qty_str = f"{qty_tampil} {sat}" if len(items) == 1 else f"{it['qty']} {sat}"
        spec = (it.get("spesifikasi", "") or "").strip()
        desc_full = f"{it['nama_item']} - {spec}" if spec else it["nama_item"]

        wrapped = _wrap_text_lines(pdf, desc_full, 160.0, 4.5) or [desc_full]
        pdf.set_xy(ox + 12.0, oy + row_ys[row_idx])
        pdf.cell(24.0, 4.8, _safe_text(qty_str), border=0, align="C")

        for line in wrapped:
            if row_idx >= len(row_ys):
                break
            pdf.set_xy(ox + 39.0, oy + row_ys[row_idx])
            pdf.cell(161.0, 4.8, _safe_text(line), border=0, align="L")
            row_idx += 1

    # Catatan pengiriman parsial di baris kosong berikutnya bila masih muat
    if row_idx < len(row_ys) and (len(items) > 1 or int(jo.open_qty) > 0):
        pdf.set_font("Helvetica", "I", 8.2)
        note_txt = f"PO: {jo.no_po} | Kirim saat ini: {qty_tampil} unit | Total Order: {jo.qty_order} | Sisa: {jo.open_qty}"
        pdf.set_xy(ox + 39.0, oy + row_ys[row_idx])
        pdf.cell(161.0, 4.5, _safe_text(note_txt), border=0, align="L")

    return bytes(pdf.output())


def generate_surat_jalan_po_supplier_pdf(
    po_sup,
    no_pol: str = "",
    preprinted: bool = True,
    company: Optional[models.CompanyProfile] = None,
) -> bytes:
    """Cetak Surat Jalan yang ditujukan ke Supplier berdasarkan data PO Supplier & Master Supplier."""
    from types import SimpleNamespace

    alamat_sup = (getattr(po_sup, "alamat_supplier", "") or "").strip() or services.cari_alamat_supplier(
        po_sup.nama_supplier
    )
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
    if preprinted:
        return generate_surat_jalan_preprinted_pdf(
            adapter,
            qty_kirim=int(po_sup.qty),
            no_pol=no_pol,
            company=company,
            tujuan_nama=po_sup.nama_supplier,
            tujuan_alamat=alamat_sup,
        )
    return generate_dokumen_pdf(
        adapter,
        "SURAT JALAN",
        qty_kirim=int(po_sup.qty),
        company=company,
        tujuan_nama=po_sup.nama_supplier,
        tujuan_alamat=alamat_sup,
    )


def generate_invoice_preprinted_pdf(
    jo,
    ppn_persen: float = 0.0,
    diskon: float = 0.0,
    others: float = 0.0,
    company: Optional[models.CompanyProfile] = None,
) -> bytes:
    """Cetak overlay teks saja untuk Form Jadi INVOICE PT MANNA (161x211mm, pas di tengah kertas A4)."""
    profile = _resolve_company(company)
    items = services.get_job_order_items(jo)
    pdf = _new_a4_preprinted_pdf()

    # Form fisik 161x211 mm -> pas di tengah lebar A4 (210mm): base_x = (210 - 161) / 2 = +24.5 mm
    ox = 24.5 + float(getattr(profile, "offset_inv_x", 0.0) or 0.0)
    oy = 0.0 + float(getattr(profile, "offset_inv_y", 0.0) or 0.0)

    # Kepada Yth. (kotak fx=90..152, fy=45..71)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(ox + 92.0, oy + 51.5)
    pdf.cell(58.0, 4.5, _safe_text(jo.nama_klien), border=0, align="L")

    alamat_klien = services.cari_alamat_klien(jo.nama_klien)
    if alamat_klien:
        pdf.set_font("Helvetica", "", 7.8)
        pdf.set_xy(ox + 92.0, oy + 56.3)
        pdf.multi_cell(58.0, 3.8, _safe_text(alamat_klien), border=0, align="L")

    # Invoice No. (fx=30.5..90, fy=59.5..65.5)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(ox + 32.0, oy + 60.5)
    pdf.cell(56.0, 4.5, _safe_text(f"INV/{jo.no_po}"), border=0, align="L")

    # Tanggal (fx=30.5..90, fy=65.5..71.5)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(ox + 32.0, oy + 66.5)
    pdf.cell(56.0, 4.5, date.today().strftime("%d-%m-%Y"), border=0, align="L")

    # 8 baris item bergaris tetap (pitch 6.0mm mulai fy=78.5)
    # Kolom: Jumlah (11..30.5), Nama Barang (30.5..101), Harga Satuan (101..126.5), Total Harga (126.5..152)
    row_ys = [79.5, 85.5, 91.5, 97.5, 103.5, 109.5, 115.5, 121.5]
    pdf.set_font("Helvetica", "", 8)

    subtotal = 0.0
    row_idx = 0
    for it in items:
        subtotal = round(subtotal + float(it["subtotal"]), 2)
        if row_idx >= len(row_ys):
            continue
        sat = it.get("satuan", "pcs") or "pcs"
        spec = (it.get("spesifikasi", "") or "").strip()
        desc_full = f"{it['nama_item']} ({spec})" if spec else it["nama_item"]
        wrapped = _wrap_text_lines(pdf, desc_full, 67.0, 4.0) or [desc_full]

        y_r = oy + row_ys[row_idx]
        pdf.set_xy(ox + 11.5, y_r)
        pdf.cell(18.5, 4.2, _safe_text(f"{it['qty']} {sat}"), border=0, align="C")

        pdf.set_xy(ox + 101.5, y_r)
        pdf.cell(24.0, 4.2, f"{float(it['harga_satuan']):,.0f}", border=0, align="R")

        pdf.set_xy(ox + 127.0, y_r)
        pdf.cell(24.0, 4.2, f"{float(it['subtotal']):,.0f}", border=0, align="R")

        for line in wrapped:
            if row_idx >= len(row_ys):
                break
            pdf.set_xy(ox + 32.0, oy + row_ys[row_idx])
            pdf.cell(67.5, 4.2, _safe_text(line), border=0, align="L")
            row_idx += 1

    # Hitung ringkasan kanan (fx=127..151)
    disc_val = max(0.0, round(float(diskon or 0.0), 2))
    dpp = max(0.0, round(subtotal - disc_val, 2))
    ppn_p = max(0.0, float(ppn_persen or 0.0))
    ppn_val = round(dpp * (ppn_p / 100.0), 2) if ppn_p > 0 else 0.0
    others_val = round(float(others or 0.0), 2)
    total_akhir = round(dpp + ppn_val + others_val, 2)

    pdf.set_font("Helvetica", "", 8.2)
    pdf.set_xy(ox + 127.0, oy + 129.8)
    pdf.cell(24.0, 4.2, f"{subtotal:,.0f}", border=0, align="R")

    pdf.set_xy(ox + 127.0, oy + 135.5)
    pdf.cell(24.0, 4.2, f"{disc_val:,.0f}" if disc_val > 0 else "-", border=0, align="R")

    pdf.set_xy(ox + 127.0, oy + 141.1)
    pdf.cell(24.0, 4.2, f"{dpp:,.0f}", border=0, align="R")

    pdf.set_xy(ox + 127.0, oy + 146.7)
    pdf.cell(24.0, 4.2, f"{ppn_val:,.0f}" if ppn_val > 0 else "-", border=0, align="R")

    pdf.set_xy(ox + 127.0, oy + 152.2)
    pdf.cell(24.0, 4.2, f"{others_val:,.0f}" if others_val != 0 else "-", border=0, align="R")

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(ox + 127.0, oy + 158.0)
    pdf.cell(24.0, 4.5, f"{total_akhir:,.0f}", border=0, align="R")

    # Catatan : (kotak fx=11..101, fy=133..154)
    sisa_bayar = max(0.0, round(total_akhir - float(jo.dp_masuk or 0.0), 2))
    catatan_parts = [f"Status: {jo.status_bayar} | DP/Bayar: Rp {float(jo.dp_masuk or 0.0):,.0f} | Sisa: Rp {sisa_bayar:,.0f}"]
    if getattr(profile, "rekening_bank", ""):
        catatan_parts.append(f"Transfer: {profile.rekening_bank}")
    pdf.set_font("Helvetica", "", 7.2)
    pdf.set_xy(ox + 13.0, oy + 135.2)
    pdf.multi_cell(86.0, 3.6, _safe_text("\n".join(catatan_parts)), border=0, align="L")

    # Ref. (fx=22..99, fy=156.5..161)
    pdf.set_font("Helvetica", "", 8.2)
    pdf.set_xy(ox + 23.0, oy + 158.0)
    pdf.cell(76.0, 4.2, _safe_text(f"PO: {jo.no_po}"), border=0, align="L")

    # Terbilang # (fx=31..99, fy=162..168)
    pdf.set_font("Helvetica", "I", 7.2)
    pdf.set_xy(ox + 32.0, oy + 163.2)
    pdf.multi_cell(67.5, 2.9, _safe_text(terbilang_rupiah(total_akhir)), border=0, align="L")

    return bytes(pdf.output())


# ==============================================================================
# LAPORAN PROGRESS SCHEDULE PPIC / ENGINEERING PER CUSTOMER (A4 LANDSCAPE)
# ==============================================================================
_BULAN_EN_SHORT = ("", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _fmt_schedule_date(value) -> str:
    """Format tanggal gaya schedule pabrik: DD-Mon-YY (contoh: 17-Nov-26)."""
    if isinstance(value, date):
        return f"{value.day:02d}-{_BULAN_EN_SHORT[value.month]}-{value.strftime('%y')}"
    raw = str(value or "").strip()
    if not raw or raw == "-":
        return "-"
    try:
        parsed = date.fromisoformat(raw)
        return f"{parsed.day:02d}-{_BULAN_EN_SHORT[parsed.month]}-{parsed.strftime('%y')}"
    except ValueError:
        return _safe_text(raw)


def generate_ppic_progress_schedule_pdf(
    nama_customer: str,
    job_orders: list,
    tanggal_laporan: Optional[str] = None,
    ttd_gm: str = "Y.Susanto Dwi W",
    ttd_ppic: str = "Anjar.S",
    ttd_qa: str = "Yudiamoko",
    company: Optional[models.CompanyProfile] = None,
) -> bytes:
    """Export Progress Schedule PPIC per Customer ke PDF A4 Landscape (297x210 mm)."""
    profile = _resolve_company(company)
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_margins(10.0, 10.0, 10.0)
    pdf.set_auto_page_break(auto=False)

    # Lebar total tabel = 277 mm (A4 Landscape 297mm - 10mm kiri - 10mm kanan)
    col_defs = [
        ("NO", 10.0, "C"),
        ("DATE OF PO", 22.0, "C"),
        ("PURCHASE ORDER", 28.0, "C"),
        ("ITEM NAME", 82.0, "L"),
        ("QTY", 22.0, "C"),
        ("SCHEDULE", 23.0, "C"),
        ("RE SCHEDULE", 25.0, "C"),
        ("100%", 16.0, "C"),
        ("KETERANGAN", 49.0, "L"),
    ]
    total_w = sum(w for _, w, _ in col_defs)  # 277.0 mm

    def _draw_page_header():
        pdf.add_page()
        # Kotak Header Utama (matching format factory schedule PT MANNA)
        box_x, box_y = 10.0, 10.0
        box_h = 19.5
        pdf.set_draw_color(30, 41, 59)
        pdf.set_line_width(0.35)
        pdf.rect(box_x, box_y, total_w, box_h)

        # Baris 1: Nama Perusahaan (Merah tegas)
        pdf.set_xy(box_x, box_y + 1.5)
        pdf.set_font("Times", "B", 14)
        pdf.set_text_color(190, 24, 24)
        pdf.cell(total_w, 6.0, _safe_text(profile.nama_perusahaan), border=0, align="C")

        # Baris 2: Subjudul Schedule (Hijau/Teal tegas)
        pdf.set_xy(box_x, box_y + 7.5)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(15, 118, 110)
        pdf.cell(total_w, 5.2, "SCHEDULE PROCESS PRODUCTION AND DELIVERY TIME", border=0, align="C")

        # Baris 3: Nama Customer / Perusahaan
        pdf.set_xy(box_x, box_y + 13.0)
        pdf.set_font("Helvetica", "B", 10.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(total_w, 5.5, _safe_text(nama_customer.upper()), border=0, align="C")

        # Baris Header Tabel (fill hijau muda lembut seperti contoh pabrik)
        pdf.set_xy(box_x, box_y + box_h)
        pdf.set_fill_color(220, 232, 216)
        pdf.set_text_color(15, 23, 42)
        pdf.set_font("Helvetica", "B", 8.2)
        pdf.set_line_width(0.25)
        for label, w, _ in col_defs:
            pdf.cell(w, 7.0, _safe_text(label), border=1, align="C", fill=True)
        pdf.set_xy(box_x, box_y + box_h + 7.0)

    _draw_page_header()

    # Bangun seluruh baris item dari PO Masuk milik customer ini
    data_rows: list[list[str]] = []
    for po_idx, jo in enumerate(job_orders, start=1):
        items = services.get_job_order_items(jo)
        for item_i, it in enumerate(items):
            is_first = item_i == 0
            no_txt = str(po_idx) if is_first else ""
            date_txt = _fmt_schedule_date(getattr(jo, "tanggal_po", date.today())) if is_first else ""
            po_txt = jo.no_po if is_first else ""

            nama_item = it["nama_item"]
            spec = (it.get("spesifikasi", "") or "").strip()
            item_name_txt = f"{nama_item} - {spec}" if spec else nama_item

            sat = (it.get("satuan", "pcs") or "pcs").upper()
            qty_txt = f"{it['qty']} {sat}"
            sched_txt = _fmt_schedule_date(getattr(jo, "deadline", ""))
            resched_raw = (it.get("re_schedule", "") or "").strip()
            resched_txt = _fmt_schedule_date(resched_raw) if resched_raw else "-"
            pct_val = it.get("progress_persen", None)
            pct_txt = f"{int(pct_val)}%" if pct_val not in (None, "") else "-"
            ket_txt = (it.get("keterangan", "") or "").strip()

            data_rows.append([no_txt, date_txt, po_txt, item_name_txt, qty_txt, sched_txt, resched_txt, pct_txt, ket_txt])

    # Render baris data (otomatis word-wrap & page break rapi, menyisakan ruang untuk blok tanda tangan)
    footer_reserve_y = 172.0
    line_h = 4.6
    min_row_h = 5.6
    pdf.set_font("Helvetica", "", 8.0)
    pdf.set_text_color(15, 23, 42)

    rendered_rows_on_last_page = 0
    for row_vals in data_rows:
        col_specs = [
            (col_defs[i][1], row_vals[i], col_defs[i][2])
            for i in range(len(col_defs))
        ]
        # Hitung tinggi baris
        max_lines = 1
        for w, txt, align in col_specs:
            lines = pdf.multi_cell(w, line_h, _safe_text(txt) or " ", border=0, align=align, dry_run=True, output="LINES")
            max_lines = max(max_lines, len(lines) if lines else 1)
        row_h = max(min_row_h, max_lines * line_h)

        if pdf.get_y() + row_h > footer_reserve_y:
            _draw_page_header()
            pdf.set_font("Helvetica", "", 8.0)
            rendered_rows_on_last_page = 0

        x_start = 10.0
        y_start = pdf.get_y()
        x_curr = x_start
        for w, txt, align in col_specs:
            pdf.rect(x_curr, y_start, w, row_h)
            pdf.set_xy(x_curr, y_start + (0.5 if max_lines == 1 else 0.0))
            pdf.multi_cell(w, line_h, _safe_text(txt), border=0, align=align)
            x_curr += w
        pdf.set_xy(x_start, y_start + row_h)
        rendered_rows_on_last_page += 1

    # Tambahkan baris kosong secukupnya agar tampilan jadwal pabrik rapi hingga mendekati footer
    while pdf.get_y() + min_row_h <= 168.0:
        y_curr = pdf.get_y()
        x_curr = 10.0
        for _, w, _ in col_defs:
            pdf.rect(x_curr, y_curr, w, min_row_h)
            x_curr += w
        pdf.set_xy(10.0, y_curr + min_row_h)

    # Blok Tanda Tangan di kanan bawah (persis layout PT MANNA)
    today = date.today()
    tgl_str = (tanggal_laporan or "").strip() or f"{today.day:02d} {_BULAN_ID[today.month]} {today.year}"
    sig_y = max(pdf.get_y() + 6.0, 174.0)
    sig_w1, sig_w2, sig_w3 = 48.0, 56.0, 68.0
    sig_x = 10.0 + total_w - (sig_w1 + sig_w2 + sig_w3)

    # Baris tanggal di atas kolom kanan
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(sig_x + sig_w1 + sig_w2, sig_y)
    pdf.cell(sig_w3, 5.5, _safe_text(tgl_str), border=1, align="L")

    # Baris nama penandatangan
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_xy(sig_x, sig_y + 5.5)
    pdf.cell(sig_w1, 6.0, _safe_text(ttd_gm or "Y.Susanto Dwi W"), border=1, align="C")
    pdf.cell(sig_w2, 6.0, _safe_text(ttd_ppic or "Anjar.S"), border=1, align="C")
    pdf.cell(sig_w3, 6.0, _safe_text(ttd_qa or "Yudiamoko"), border=1, align="C")

    # Baris jabatan
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(sig_x, sig_y + 11.5)
    pdf.cell(sig_w1, 6.0, "GM. Engineering", border=1, align="C")
    pdf.cell(sig_w2, 6.0, "Engineering & PPIC", border=1, align="C")
    pdf.cell(sig_w3, 6.0, "Quality assurance", border=1, align="C")

    return bytes(pdf.output())


# ==============================================================================
# FORM ORDER MATERIAL — A4 PORTRAIT DENGAN LOGO PT MANNA & WATERMARK URGENT
# ==============================================================================
def generate_order_material_pdf(mo, company=None) -> bytes:
    """Generate Form Order Material ukuran A4 Portrait dengan Logo PT MANNA.

    Kolom tabel: NO | DIMENSI | SPEK MAT. | QTY.
    Mendukung Hide/Unhide Watermark 'URGENT' serta blok Tanggal, Tanda Tangan,
    dan Nama (Engineering & PPIC) di bagian bawah dokumen.
    """
    profile = _resolve_company(company)
    logo_path = models.resolve_company_logo_path(profile)

    def _get(key: str, default=""):
        if isinstance(mo, dict):
            v = mo.get(key, default)
            return default if v is None else v
        v = getattr(mo, key, default)
        return default if v is None else v

    no_order = str(_get("no_order", "") or "-").strip()
    tanggal_val = _get("tanggal", date.today())
    kota = str(_get("kota", "Bekasi") or "Bekasi").strip()
    ref_po = str(_get("referensi_po_customer", "") or "").strip()
    keterangan = str(_get("keterangan", "") or "").strip()
    show_urgent = bool(_get("show_urgent", False))
    nama_pemohon = str(_get("nama_pemohon", "") or "").strip() or "Engineering & PPIC"
    jabatan_pemohon = str(_get("jabatan_pemohon", "Engineering & PPIC") or "Engineering & PPIC").strip()

    items = services.get_material_order_items(mo)
    if not items:
        items = [{"dimensi": "-", "spek_material": "-", "qty": 1, "satuan": "pcs"}]

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(15.0, 12.0, 15.0)

    # Lebar kolom tabel (total = 180.0 mm pada A4 margin 15 mm)
    col_x0 = 15.0
    w_no = 14.0
    w_dim = 56.0
    w_spek = 80.0
    w_qty = 30.0
    total_w = w_no + w_dim + w_spek + w_qty

    def _draw_urgent_watermark() -> None:
        if not show_urgent:
            return
        # Watermark diagonal besar di tengah halaman A4 (transparan merah)
        with pdf.local_context(fill_opacity=0.14):
            pdf.set_text_color(220, 38, 38)
            pdf.set_font("Helvetica", "B", 72)
            with pdf.rotation(35, x=105.0, y=155.0):
                pdf.set_xy(25.0, 138.0)
                pdf.cell(160.0, 32.0, "URGENT", border=0, align="C")
        # Stempel kotak URGENT di pojok kanan atas
        pdf.set_draw_color(220, 38, 38)
        pdf.set_text_color(220, 38, 38)
        pdf.set_line_width(0.8)
        pdf.rect(162.0, 44.0, 33.0, 10.0)
        pdf.set_font("Helvetica", "B", 13)
        pdf.set_xy(162.0, 45.2)
        pdf.cell(33.0, 7.6, "URGENT", border=0, align="C")
        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
        pdf.set_line_width(0.3)

    def _draw_kop_header() -> float:
        top_y = 12.0
        logo_w = 22.0
        logo_bottom = top_y
        if logo_path and logo_path.is_file():
            pdf.image(str(logo_path), x=15.0, y=top_y, w=logo_w)
            logo_bottom = top_y + logo_w
            tx = 41.0
            tw = 154.0
        else:
            tx = 15.0
            tw = 180.0

        pdf.set_xy(tx, top_y + 1.0)
        pdf.set_font("Helvetica", "B", 13.5)
        pdf.set_text_color(20, 35, 65)
        pdf.multi_cell(tw, 5.8, _safe_text(profile.nama_perusahaan), align="L")

        pdf.set_x(tx)
        pdf.set_font("Helvetica", "", 8.5)
        pdf.set_text_color(60, 60, 60)
        pdf.multi_cell(tw, 4.3, _safe_text(profile.alamat), align="L")

        meta_parts = []
        if getattr(profile, "telepon", ""):
            meta_parts.append(f"Telp: {profile.telepon}")
        if getattr(profile, "email", ""):
            meta_parts.append(f"Email: {profile.email}")
        if meta_parts:
            pdf.set_x(tx)
            pdf.set_font("Helvetica", "", 8.0)
            pdf.multi_cell(tw, 4.0, _safe_text("  |  ".join(meta_parts)), align="L")

        div_y = max(pdf.get_y(), logo_bottom) + 2.5
        pdf.set_draw_color(30, 58, 138)
        pdf.set_line_width(0.75)
        pdf.line(15.0, div_y, 195.0, div_y)
        pdf.set_line_width(0.22)
        pdf.line(15.0, div_y + 1.3, 195.0, div_y + 1.3)

        pdf.set_draw_color(0, 0, 0)
        pdf.set_text_color(0, 0, 0)
        pdf.set_line_width(0.3)
        return div_y + 5.0

    def _draw_table_header(y_pos: float) -> float:
        hdr_h = 8.5
        pdf.set_fill_color(235, 240, 248)
        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.35)
        pdf.set_text_color(15, 23, 42)
        pdf.set_font("Helvetica", "B", 9.5)
        cols = [
            (w_no, "NO"),
            (w_dim, "DIMENSI"),
            (w_spek, "SPEK MAT."),
            (w_qty, "QTY"),
        ]
        cx = col_x0
        for cw, lbl in cols:
            pdf.rect(cx, y_pos, cw, hdr_h, style="DF")
            pdf.set_xy(cx, y_pos + 1.0)
            pdf.cell(cw, hdr_h - 2.0, lbl, border=0, align="C")
            cx += cw
        return y_pos + hdr_h

    pdf.add_page()
    y = _draw_kop_header()
    _draw_urgent_watermark()

    # Judul Dokumen
    pdf.set_font("Helvetica", "B", 14.5)
    pdf.set_text_color(15, 23, 42)
    pdf.set_xy(15.0, y)
    pdf.cell(total_w, 8.0, "FORM ORDER MATERIAL", border=0, align="C")
    y += 10.5

    # Metadata blok
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(0, 0, 0)
    meta_rows = [
        ("No. Order Material", no_order),
        ("Tanggal", _fmt_date_id_long(tanggal_val)),
    ]
    if ref_po:
        meta_rows.append(("Ref. PO Customer", ref_po))
    if keterangan:
        meta_rows.append(("Keterangan", keterangan))

    for lbl, val in meta_rows:
        pdf.set_xy(15.0, y)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(38.0, 5.4, f"{lbl}", border=0, align="L")
        pdf.set_font("Helvetica", "", 9.5)
        pdf.cell(4.0, 5.4, ":", border=0, align="C")
        pdf.multi_cell(total_w - 42.0, 5.4, _safe_text(val), border=0, align="L")
        y = max(y + 5.4, pdf.get_y())

    y += 3.5
    y = _draw_table_header(y)

    # Render baris item material
    max_body_y = 228.0
    line_h = 5.0
    min_row_h = 8.0
    pdf.set_font("Helvetica", "", 9.2)

    for idx, it in enumerate(items, start=1):
        dim_txt = str(it.get("dimensi", "") or "-")
        spek_txt = str(it.get("spek_material", "") or "-")
        qty_v = int(it.get("qty", 1) or 1)
        sat_txt = str(it.get("satuan", "pcs") or "pcs").strip()
        qty_disp = f"{qty_v:,} {sat_txt}".strip()

        pdf.set_font("Helvetica", "", 9.2)
        dim_lines = _wrap_text_lines(pdf, dim_txt, w_dim - 3.0)
        spek_lines = _wrap_text_lines(pdf, spek_txt, w_spek - 3.0)
        qty_lines = _wrap_text_lines(pdf, qty_disp, w_qty - 2.0)

        max_ln = max(len(dim_lines), len(spek_lines), len(qty_lines), 1)
        row_h = max(min_row_h, max_ln * line_h + 2.6)

        if y + row_h > max_body_y:
            pdf.add_page()
            y = _draw_kop_header()
            _draw_urgent_watermark()
            y = _draw_table_header(y + 2.0)

        pdf.set_draw_color(0, 0, 0)
        pdf.set_line_width(0.32)
        pdf.set_font("Helvetica", "", 9.2)
        specs = [
            (w_no, [str(idx)], "C", 0.0),
            (w_dim, dim_lines, "L", 1.8),
            (w_spek, spek_lines, "L", 1.8),
            (w_qty, qty_lines, "C", 1.0),
        ]
        cx = col_x0
        for cw, lines, align, pad in specs:
            pdf.rect(cx, y, cw, row_h)
            blk_h = len(lines) * line_h
            ty = y + (row_h - blk_h) / 2.0
            for ln in lines:
                if align == "L":
                    pdf.set_xy(cx + pad, ty)
                    pdf.cell(cw - 2 * pad, line_h, ln, border=0, align="L")
                else:
                    pdf.set_xy(cx, ty)
                    pdf.cell(cw, line_h, ln, border=0, align="C")
                ty += line_h
            cx += cw
        y += row_h

    # Baris kosong tambahan agar form A4 tampak proporsional (minimal 10 baris di halaman)
    blank_target_y = min(max_body_y - 6.0, max(y, 178.0))
    while y + min_row_h <= blank_target_y:
        cx = col_x0
        for cw in (w_no, w_dim, w_spek, w_qty):
            pdf.rect(cx, y, cw, min_row_h)
            cx += cw
        y += min_row_h

    # Blok Bawah: Tanggal, Tanda Tangan, Nama (Engineering & PPIC)
    sig_y = max(y + 12.0, 232.0)
    if sig_y > 250.0:
        pdf.add_page()
        _draw_kop_header()
        _draw_urgent_watermark()
        sig_y = 60.0

    sig_w = 72.0
    sig_x = 195.0 - sig_w
    tgl_long = _fmt_date_id_long(tanggal_val)

    pdf.set_font("Helvetica", "", 10.0)
    pdf.set_text_color(0, 0, 0)
    pdf.set_xy(sig_x, sig_y)
    pdf.cell(sig_w, 5.5, _safe_text(f"{kota}, {tgl_long}"), border=0, align="C")

    pdf.set_xy(sig_x, sig_y + 6.0)
    pdf.cell(sig_w, 5.5, "Diajukan oleh,", border=0, align="C")

    # Ruang tanda tangan basah (20 mm)
    pdf.set_draw_color(80, 80, 80)
    pdf.set_line_width(0.3)
    pdf.line(sig_x + 8.0, sig_y + 32.0, sig_x + sig_w - 8.0, sig_y + 32.0)

    pdf.set_font("Helvetica", "B", 10.0)
    pdf.set_xy(sig_x, sig_y + 33.0)
    pdf.cell(sig_w, 5.5, _safe_text(nama_pemohon), border=0, align="C")

    pdf.set_font("Helvetica", "", 9.0)
    pdf.set_text_color(60, 60, 60)
    pdf.set_xy(sig_x, sig_y + 38.5)
    pdf.cell(sig_w, 5.0, _safe_text(jabatan_pemohon), border=0, align="C")

    return bytes(pdf.output())

