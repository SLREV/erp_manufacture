from fpdf import FPDF
from datetime import date

def generate_dokumen_pdf(jo, jenis: str, qty_kirim: int = 0) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, f"{jenis.upper()} - PT JASA MANUFAKTUR PRESISI", ln=True, align="C")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Tanggal Cetak: {date.today().strftime('%d-%m-%Y')}", ln=True, align="C")
    pdf.ln(8)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(45, 7, "Nomor PO / SPK", 0)
    pdf.cell(0, 7, f": {jo.no_po}", ln=True)
    pdf.cell(45, 7, "Kepada Klien", 0)
    pdf.cell(0, 7, f": {jo.nama_klien}", ln=True)
    pdf.cell(45, 7, "Deadline", 0)
    pdf.cell(0, 7, f": {jo.deadline}", ln=True)
    pdf.ln(6)

    # Header Tabel
    pdf.set_fill_color(230, 235, 245)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(95, 8, "Deskripsi Pekerjaan / Jasa", 1, 0, "L", True)
    pdf.cell(30, 8, "Qty", 1, 0, "C", True)
    if jenis == "INVOICE":
        pdf.cell(30, 8, "Harga Satuan", 1, 0, "R", True)
        pdf.cell(35, 8, "Total", 1, 1, "R", True)
    else:
        pdf.cell(65, 8, "Keterangan", 1, 1, "C", True)

    # Isi Tabel
    pdf.set_font("Helvetica", "", 10)
    qty_tampil = qty_kirim if jenis == "SURAT JALAN" else jo.qty_order
    pdf.cell(95, 8, jo.deskripsi_jasa[:45], 1)
    pdf.cell(30, 8, str(qty_tampil), 1, 0, "C")
    if jenis == "INVOICE":
        pdf.cell(30, 8, f"{jo.harga_satuan:,.0f}", 1, 0, "R")
        pdf.cell(35, 8, f"{jo.total_nilai_po:,.0f}", 1, 1, "R")
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 10)
        sisa_tagihan = jo.total_nilai_po - jo.dp_masuk
        pdf.cell(155, 7, "DP Masuk :", 0, 0, "R")
        pdf.cell(35, 7, f"Rp {jo.dp_masuk:,.0f}", 0, 1, "R")
        pdf.cell(155, 7, "Sisa Tagihan :", 0, 0, "R")
        pdf.cell(35, 7, f"Rp {sisa_tagihan:,.0f}", 0, 1, "R")
    else:
        pdf.cell(65, 8, f"Sisa Belum Kirim: {jo.open_qty} unit", 1, 1, "C")

    return bytes(pdf.output())
