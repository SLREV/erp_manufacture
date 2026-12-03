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


def generate_dokumen_pdf(jo, jenis: str, qty_kirim: int = 0, company: Optional[models.CompanyProfile] = None) -> bytes:
    jenis_norm = (jenis or "").strip().upper()
    if jenis_norm not in {"SURAT JALAN", "INVOICE"}:
        raise ValueError(f"Jenis dokumen tidak didukung: {jenis}")

    profile = _resolve_company(company)
    items = services.get_job_order_items(jo)
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    _render_header(pdf, jenis_norm, company=profile)

    # Informasi PO
    meta_rows = [
        ("Nomor PO / SPK", jo.no_po),
        ("Kepada Klien", jo.nama_klien),
        ("Tanggal PO", _fmt_date(getattr(jo, "tanggal_po", date.today()))),
        ("Deadline", _fmt_date(jo.deadline)),
    ]
    if jenis_norm == "INVOICE":
        meta_rows.append(("Status Bayar", getattr(jo, "status_bayar", "-")))

    for label, val in meta_rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(45, 7, _safe_text(label), border=0)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 7, _safe_text(f": {val}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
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


def generate_penawaran_pdf(sq, company: Optional[models.CompanyProfile] = None) -> bytes:
    """Cetak PDF Penawaran Harga (Sales Quotation) beserta Kop Surat, PPN & PPh 23."""
    profile = _resolve_company(company)
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    _render_header(pdf, "PENAWARAN HARGA (QUOTATION)", company=profile)

    meta_rows = [
        ("No. Penawaran", sq.no_penawaran),
        ("Tanggal", _fmt_date(getattr(sq, "tanggal", date.today()))),
        ("Kepada Klien", sq.nama_klien),
        ("Status", sq.status),
    ]
    for label, val in meta_rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(45, 7, _safe_text(label), border=0)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 7, _safe_text(f": {val}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)

    subtotal = round(sq.qty * sq.harga_satuan, 2)
    ppn = round(subtotal * (sq.ppn_persen / 100.0), 2)
    pph23 = round(subtotal * (sq.pph23_persen / 100.0), 2)

    pdf.set_fill_color(230, 235, 245)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(90, 8, "Deskripsi Pekerjaan / Jasa", border=1, align="L", fill=True)
    pdf.cell(25, 8, "Qty", border=1, align="C", fill=True)
    pdf.cell(35, 8, "Harga Satuan", border=1, align="R", fill=True)
    pdf.cell(40, 8, "Subtotal", border=1, align="R", fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", "", 10)
    _render_row_with_wrapping(
        pdf,
        sq.deskripsi_jasa,
        90,
        [
            (25, str(sq.qty), "C"),
            (35, f"{sq.harga_satuan:,.0f}", "R"),
            (40, f"{subtotal:,.0f}", "R"),
        ],
    )
    pdf.ln(5)

    summary_rows = [
        ("Subtotal :", _fmt_rp(subtotal)),
        (f"PPN ({sq.ppn_persen:g}%) :", _fmt_rp(ppn)),
        (f"Potongan PPh 23 ({sq.pph23_persen:g}%) :", f"- {_fmt_rp(pph23)}"),
        ("Total Netto :", _fmt_rp(sq.total_netto)),
    ]
    for idx, (lbl, val) in enumerate(summary_rows):
        pdf.set_font("Helvetica", "B" if idx == len(summary_rows) - 1 else "", 10)
        pdf.cell(150, 7, _safe_text(lbl), border=0, align="R")
        pdf.cell(40, 7, _safe_text(val), border=0, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(14)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(120, 6, "", border=0)
    pdf.cell(70, 6, "Hormat Kami,", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(16)
    pdf.cell(120, 6, "", border=0)
    pdf.cell(70, 6, "( ________________________ )", border=0, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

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

    meta_rows = [
        ("Nomor PO Supplier", po_sup.no_po_supplier),
        ("Tanggal PO", _fmt_date(po_sup.tanggal_po)),
        ("Jatuh Tempo", _fmt_date(po_sup.jatuh_tempo)),
        ("Kepada Supplier", po_sup.nama_supplier),
    ]
    if getattr(po_sup, "kontak_supplier", ""):
        meta_rows.append(("Kontak / Alamat", po_sup.kontak_supplier))
    if getattr(po_sup, "referensi_po_customer", ""):
        meta_rows.append(("Ref. PO Customer", po_sup.referensi_po_customer))
    meta_rows.append(("Status Bayar", po_sup.status_bayar))

    for label, val in meta_rows:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(45, 6.5, _safe_text(label), border=0)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6.5, _safe_text(f": {val}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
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
