import os
import shutil
from datetime import date
from nicegui import ui, app
from sqlmodel import Session, select
from models import engine, init_database, SalesQuotation, JobOrder, AuditLog
import services
import pdf_gen

init_database()

# Folder khusus menyimpan gambar kerja / lampiran PO
UPLOAD_DIR = "C:/DataERP/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.add_static_files('/uploads', UPLOAD_DIR)


@ui.page('/login')
def login_page():
    def handle_login():
        user = services.login_user(u_in.value, p_in.value)
        if user:
            app.storage.user.update({'auth': True, **user})
            ui.navigate.to('/')
        else:
            ui.notify('Username atau Password salah!', type='negative')

    with ui.column().classes('w-full h-screen items-center justify-center bg-slate-100'):
        with ui.card().classes('w-96 p-8 shadow-xl rounded-2xl'):
            ui.icon('precision_manufacturing', size='48px').classes('text-blue-600 self-center')
            ui.label('MINI-ERP MANUFAKTUR').classes('text-xl font-bold text-center w-full mt-2')
            ui.label('Sistem Job Order & Produksi').classes('text-xs text-gray-500 text-center w-full mb-4')
            u_in = ui.input('Username').classes('w-full').props('outlined dense')
            p_in = ui.input('Password', password=True, password_toggle_button=True).classes('w-full mt-2').props('outlined dense')
            p_in.on('keydown.enter', handle_login)
            ui.button('MASUK SISTEM', on_click=handle_login).classes('w-full mt-6 bg-blue-600 text-white font-bold')


@ui.page('/')
def main_app():
    if not app.storage.user.get('auth'):
        ui.navigate.to('/login')
        return

    user = dict(app.storage.user)
    role = user['role']

    with ui.header().classes('bg-slate-900 text-white items-center justify-between px-6'):
        ui.label('ERP JOB ORDER (SAP-FLOW)').classes('font-bold text-lg')
        with ui.row().classes('items-center gap-3'):
            ui.badge(role.upper(), color='blue')
            ui.label(user['nama']).classes('text-sm')
            ui.button('Logout', on_click=lambda: (app.storage.user.clear(), ui.navigate.to('/login'))).props('flat color=white size=sm')

    content_area = ui.column().classes('p-6 w-full')

    def render_page(page_name: str):
        content_area.clear()
        with content_area:
            if page_name == 'dashboard':
                tampil_dashboard(role, user)
            elif page_name == 'pajak_penawaran':
                tampil_modul_pajak(user, render_page)
            elif page_name == 'sales_po':
                tampil_modul_sales(user, render_page)
            elif page_name == 'ppic_schedule':
                tampil_modul_ppic(user, render_page)
            elif page_name == 'owner_report':
                tampil_modul_owner(user, render_page)

    with ui.left_drawer().classes('bg-slate-50 border-r p-4'):
        ui.label('MODUL ERP').classes('text-xs font-bold text-gray-400 mb-2')
        ui.button('Dashboard Utama', icon='dashboard', on_click=lambda: render_page('dashboard')).props('flat align=left').classes('w-full')
        if role in ['owner', 'pajak']:
            ui.button('Penawaran & Pajak', icon='request_quote', on_click=lambda: render_page('pajak_penawaran')).props('flat align=left').classes('w-full')
        if role in ['owner', 'sales']:
            ui.button('PO Masuk & Surat Jalan', icon='local_shipping', on_click=lambda: render_page('sales_po')).props('flat align=left').classes('w-full')
        if role in ['owner', 'ppic']:
            ui.button('Schedule PPIC & Gambar', icon='engineering', on_click=lambda: render_page('ppic_schedule')).props('flat align=left').classes('w-full')
        if role == 'owner':
            ui.button('Laba/Rugi & Audit Log', icon='analytics', on_click=lambda: render_page('owner_report')).props('flat align=left color=green').classes('w-full')

    render_page('dashboard')


# --- 1. DASHBOARD ---
def tampil_dashboard(role, user):
    ui.label(f"Selamat Datang, {user['nama']}").classes('text-2xl font-bold text-slate-800')
    with Session(engine) as session:
        all_po = session.exec(select(JobOrder)).all()
        aktif = [p for p in all_po if p.open_qty > 0]
        total_omzet = sum(p.total_nilai_po for p in all_po)
        total_hpp = sum(p.hpp_aktual for p in all_po)

    with ui.row().classes('w-full gap-4 mt-4'):
        with ui.card().classes('p-4 w-64 border-l-4 border-blue-600'):
            ui.label('PO / Schedule Aktif').classes('text-xs text-gray-500')
            ui.label(f"{len(aktif)} Order").classes('text-2xl font-bold')
        if role in ['owner', 'sales', 'pajak']:
            with ui.card().classes('p-4 w-64 border-l-4 border-indigo-600'):
                ui.label('Total Nilai PO').classes('text-xs text-gray-500')
                ui.label(f"Rp {total_omzet:,.0f}").classes('text-2xl font-bold')
        if role == 'owner':
            with ui.card().classes('p-4 w-64 border-l-4 border-emerald-600'):
                ui.label('Laba Kotor (Omzet - HPP Aktual)').classes('text-xs text-gray-500')
                ui.label(f"Rp {(total_omzet - total_hpp):,.0f}").classes('text-2xl font-bold text-emerald-700')


# --- 2. MODUL PAJAK & PENAWARAN ---
def tampil_modul_pajak(user, refresh_fn):
    ui.label('Modul Administrasi Pajak & Penawaran').classes('text-xl font-bold mb-4')
    with ui.expansion('Buat Penawaran Baru (Hitung PPN 11% & PPh 23 2%)', icon='add').classes('w-full bg-white shadow mb-4'):
        with ui.row().classes('w-full gap-2'):
            no_sq = ui.input('No. Penawaran (SQ-001)').classes('w-48')
            klien = ui.input('Nama Klien').classes('w-64')
        jasa = ui.input('Deskripsi Jasa Manufaktur').classes('w-full')
        with ui.row().classes('w-full gap-2'):
            qty = ui.number('Qty', value=1, format='%.0f').classes('w-32')
            harga = ui.number('Harga Satuan (Rp)', value=0).classes('w-48')
            ppn = ui.number('PPN (%)', value=11.0).classes('w-28')
            pph23 = ui.number('PPh 23 (%)', value=2.0).classes('w-28')

        def simpan_sq():
            if not no_sq.value or not klien.value:
                ui.notify('Nomor Penawaran dan Nama Klien wajib diisi!', type='warning')
                return
            services.buat_penawaran(user, {
                'no_penawaran': no_sq.value,
                'nama_klien': klien.value,
                'deskripsi_jasa': jasa.value,
                'qty': int(qty.value),
                'harga_satuan': float(harga.value),
                'ppn_persen': float(ppn.value),
                'pph23_persen': float(pph23.value)
            })
            ui.notify('Penawaran tersimpan!', type='positive')
            refresh_fn('pajak_penawaran')

        ui.button('Simpan Penawaran', on_click=simpan_sq).classes('mt-3 bg-blue-600 text-white')

    with Session(engine) as session:
        sq_list = session.exec(select(SalesQuotation)).all()

    columns = [
        {'name': 'no_penawaran', 'label': 'No. Penawaran', 'field': 'no_penawaran', 'sortable': True, 'align': 'left'},
        {'name': 'nama_klien', 'label': 'Klien', 'field': 'nama_klien', 'sortable': True, 'align': 'left'},
        {'name': 'deskripsi_jasa', 'label': 'Deskripsi Jasa', 'field': 'deskripsi_jasa', 'align': 'left'},
        {'name': 'qty', 'label': 'Qty', 'field': 'qty', 'align': 'center'},
        {'name': 'total_netto', 'label': 'Total Netto (+PPN -PPh23)', 'field': 'total_netto', 'align': 'right'},
        {'name': 'status', 'label': 'Status', 'field': 'status', 'align': 'center'},
    ]
    rows = [{
        'no_penawaran': s.no_penawaran,
        'nama_klien': s.nama_klien,
        'deskripsi_jasa': s.deskripsi_jasa,
        'qty': s.qty,
        'total_netto': f"Rp {s.total_netto:,.0f}",
        'status': s.status
    } for s in sq_list]

    search_sq = ui.input('Cari Penawaran / Klien...').classes('w-72 mb-2').props('outlined dense clearable')
    tbl_sq = ui.table(columns=columns, rows=rows, row_key='no_penawaran', pagination=10).classes('w-full')
    search_sq.bind_value_to(tbl_sq, 'filter')


# --- 3. MODUL SALES, PO MASUK, UPLOAD GAMBAR & SURAT JALAN ---
def tampil_modul_sales(user, refresh_fn):
    ui.label('Modul PO Masuk, Gambar Kerja & Surat Jalan').classes('text-xl font-bold mb-4')
    uploaded_filename = {'name': ''}

    def handle_upload(e):
        safe_name = f"{date.today().strftime('%Y%m%d')}_{e.name}"
        with open(os.path.join(UPLOAD_DIR, safe_name), 'wb') as f:
            f.write(e.content.read())
        uploaded_filename['name'] = safe_name
        ui.notify(f"Gambar {e.name} berhasil diunggah!", type='positive')

    with ui.expansion('Input PO Masuk Baru + Upload Gambar Kerja', icon='add_circle').classes('w-full bg-white shadow mb-4'):
        with ui.row().classes('w-full gap-2'):
            no_po = ui.input('No. PO (PO-001)').classes('w-44')
            no_sq = ui.input('Ref. No Penawaran').classes('w-44')
            klien = ui.input('Nama Klien').classes('w-60')
        jasa = ui.input('Spesifikasi Jasa / Produk').classes('w-full')
        with ui.row().classes('w-full gap-2'):
            qty = ui.number('Qty Order', value=1, format='%.0f').classes('w-32')
            harga = ui.number('Harga Satuan (Rp)', value=0).classes('w-48')
            dp = ui.number('DP Masuk (Rp)', value=0).classes('w-48')
            dl = ui.input('Deadline (YYYY-MM-DD)', value=str(date.today())).classes('w-44')

        ui.upload(
            label='Upload Gambar Kerja / Blueprint (JPG/PNG)',
            on_upload=handle_upload,
            auto_upload=True
        ).props('accept=".jpg,.jpeg,.png" flat bordered').classes('mt-2 max-w-md')

        def simpan_po():
            if not no_po.value or not klien.value:
                ui.notify('Nomor PO dan Nama Klien wajib diisi!', type='warning')
                return
            services.buat_job_order(user, {
                'no_po': no_po.value,
'no_penawaran_asal': no_sq.value, 
'nama_klien': klien.value, 
'deskripsi_jasa': jasa.value, 
'qty_order': int(qty.value), 
'harga_satuan': float(harga.value), 
'dp_masuk': float(dp.value), 
'deadline': date.fromisoformat(dl.value) 
}) 
if uploaded_filename['name']: 
src = os.path.join(UPLOAD_DIR, uploaded_filename['name']) 
ext = os.path.splitext(uploaded_filename['name'])[1] 
dst = os.path.join(UPLOAD_DIR, f"{no_po.value}{ext}") 
if os.path.exists(src): 
shutil.move(src, dst)
ui.notify('PO Masuk tersimpan & masuk jadwal PPIC!', type='positif') 
refresh_fn('sales_po')
ui.button('Simpan PO Masuk', on_click=simpan_po).classes('mt-3 bg-blue-600 text-white')
dengan Session(engine) sebagai session: 
orders = session.exec(select(JobOrder)).all()
kolom = [ 
{'nama': 'no_po', 'label': 'No. PO', 'field': 'no_po', 'sortable': Benar, 'align': 'left'}, 
{'name': 'nama_klien', 'label': 'Klien', 'field': 'nama_klien', 'sortable': True, 'align': 'left'}, 
{'name': 'deskripsi_jasa', 'label': 'Produk/Jasa', 'field': 'deskripsi_jasa', 'align': 'left'}, 
{'name': 'qty_order', 'label': 'Order', 'field': 'qty_order', 'align': 'center'}, 
{'name': 'open_qty', 'label': 'Sisa Kirim', 'field': 'open_qty', 'align': 'center'}, 
{'name': 'stage_ppic', 'label': 'Status PPIC', 'bidang': 'stage_ppic', 'sejajarkan': 'center'}, 
{'name': 'total_nilai_po', 'label': 'Nilai PO', 'field': 'total_nilai_po', 'align': 'right'}, 
] 
row = [{ 
'id': o.id, 
'no_po': o.no_po, 
'nama_klien': o.nama_klien, 
'deskripsi_jasa': o.deskripsi_jasa, 
'qty_order': o.qty_order, 
'open_qty': o.open_qty, 
'stage_ppic': o.stage_ppic, 
'total_nilai_po': f"Rp {o.total_nilai_po:,.0f}" 
} untuk o dalam pesanan]
search_po = ui.input('Cari No. PO / Klien...').classes('w-72 mb-2').props('outlined dense clearable') 
tbl_po = ui.table(columns=cols, rows=rows, row_key='id', pagination=10).classes('w-full mb-4') 
search_po.bind_value_to(tbl_po, 'filter')
ui.label('Aksi Dokumen & Preview Gambar Kerja').classes('font-bold mt-2 mb-2') 
for jo in orders: 
with ui.card().classes('w-full p-3 mb-2'): 
with ui.row().classes('w-full justify-between items-center'): 
ui.label(f"{jo.no_po} - {jo.nama_klien} (Sisa Kirim: {jo.open_qty}/{jo.qty_order})").classes('font-semibold text-sm') 
with ui.row().classes('gap-2 items-center'): 
img_url = None 
for ext in ['.jpg', '.jpeg', '.png']: 
if os.path.exists(os.path.join(UPLOAD_DIR, f"{jo.no_po}{ext}")): 
img_url = f"/uploads/{jo.no_po}{ext}" 
break 
if img_url: 
def buka_gambar(url=img_url, title=jo.no_po): 
with ui.dialog() as dlg, ui.card().classes('p-4 max-w-2xl'): 
ui.label(f"Gambar Kerja: {title}").classes('font-bold mb-2') 
ui.image(url).classes('w-full rounded') 
ui.button('Tutup', on_click=dlg.close).classes('mt-2') 
dlg.open() 
ui.button('Lihat Gambar', icon='image', on_click=buka_gambar).props('size=sm color=indigo')
qty_kirim_in = ui.number('Jumlah', value=max(1, jo.open_qty), min=1, max=max(1, jo.open_qty), format='%.0f').classes('w-20').props('garis luar padat')
def cetak_sj(item=jo, q_in=qty_kirim_in): 
updated_jo, msg = services.proses_surat_jalan(user, item.id, int(q_in.value)) 
if updated_jo: 
pdf_bytes = pdf_gen.generate_dokumen_pdf(updated_jo, "SURAT JALAN", int(q_in.value)) 
ui.download(pdf_bytes, f"SJ_{updated_jo.no_po}.pdf") 
ui.notify(msg, type='positive') 
refresh_fn('sales_po') 
else: 
ui.notify(msg, type='negative')
def cetak_inv(item=jo): 
pdf_bytes = pdf_gen.generate_dokumen_pdf(item, "INVOICE") 
ui.download(pdf_bytes, f"INV_{item.no_po}.pdf")
Jika jo.open_qty > 0: 
ui.button('Surat Jalan', icon='local_shipping', on_click=cetak_sj).props('size=sm color=amber') 
ui.button('Faktur', icon='receipt', on_click=cetak_inv).props('size=sm color=green')

--- 4. MODUL PPIC (TANPA HARGA + BISA Lihat GAMBAR KERJA) ---

def tampil_modul_ppic(user, refresh_fn): 
ui.label('Jadwal Produksi & Teknik (PPIC)').classes('text-xl font-bold mb-2') 
with Session(engine) as session: 
schedules = session.exec(select(JobOrder).where(JobOrder.open_qty > 0)).all()
kolom = [ 
{'nama': 'no_po', 'label': 'No. PO', 'field': 'no_po', 'sortable': Benar, 'align': 'left'}, 
{'name': 'nama_klien', 'label': 'Klien', 'field': 'nama_klien', 'align': 'left'}, 
{'name': 'deskripsi_jasa', 'label': 'Item Pekerjaan', 'field': 'deskripsi_jasa', 'align': 'left'}, 
{'name': 'sisa', 'label': 'Sisa Target/Order', 'field': 'sisa', 'align': 'center'}, 
{'name': 'deadline', 'label': 'Deadline', 'field': 'deadline', 'sortable': Benar, 'align': 'center'}, 
{'name': 'stage_ppic', 'label': 'Tahap Saat Ini', 'field': 'stage_ppic', 'align': 'center'}, 
] 
baris = [{ 
'no_po': s.no_po, 
'nama_klien': s.nama_klien, 
'deskripsi_jasa': s.deskripsi_jasa, 
'sisa': f"{s.open_qty} / {s.qty_order}", 
'deadline': str(s.deadline), 
'stage_ppic': s.stage_ppic 
} untuk s dalam jadwal]
ui.table(columns=cols, rows=rows, row_key='no_po', pagination=10).classes('w-full mb-4')
untuk setiap s dalam jadwal: 
dengan ui.card().classes('w-full p-3 mb-2 border-l-4 border-amber-500'): 
dengan ui.row().classes('w-full justify-between items-center'): 
ui.label(f"{s.no_po} - {s.deskripsi_jasa} (Target: {s.open_qty} unit)").classes('font-semibold text-sm') 
dengan ui.row().classes('items-center gap-2'): 
untuk setiap ext dalam ['.jpg', '.jpeg', '.png']: 
jika os.path.exists(os.path.join(UPLOAD_DIR, f"{s.no_po}{ext}")): 
url = f"/uploads/{s.no_po}{ext}" 
ui.button('Gambar Kerja', icon='image', on_click=lambda u=url: ui.navigate.to(u, new_tab=True)).props('size=sm color=indigo') 
break 
stage_sel = ui.select(['Antrean', 'Engineering', 'Produksi', 'QC', 'Selesai'], value=s.stage_ppic).classes('w-36').props('dense outlined') 
hpp_in = ui.number('Biaya Bahan (Rp)', value=0).classes('w-36').props('dense outlined')
def simpan_ppic(item=s, stg=stage_sel, hpp=hpp_in): 
services.update_progress_ppic(user, item.id, stg.value, float(hpp.value)) 
ui.notify('PPIC Kemajuan diperbarui!', type='positive') 
refresh_fn('ppic_schedule')
ui.button('Simpan', on_click=simpan_ppic).props('size=sm color=primary')

--- 5. PEMILIK MODUL ---

def tampil_modul_owner(user, refresh_fn): 
ui.label('Laporan Laba/Rugi per Job Order & Audit Log').classes('text-xl font-bold mb-4') 
with Session(engine) as session: 
orders = session.exec(select(JobOrder)).all() 
logs = session.exec(select(AuditLog).order_by(AuditLog.id.desc()).limit(15)).all()
kolom = [ 
{'nama': 'no_po', 'label': 'No. PO', 'field': 'no_po', 'align': 'left'}, 
{'name': 'nama_klien', 'label': 'Klien', 'field': 'nama_klien', 'align': 'left'}, 
{'name': 'omzet', 'label': 'Nilai PO', 'field': 'omzet', 'align': 'right'}, 
{'name': 'hpp', 'label': 'HPP Aktual', 'field': 'hpp', 'align': 'right'}, 
{'name': 'laba', 'label': 'Laba Kotor', 'field': 'laba', 'align': 'right'}, 
] 
baris = [{ 
'no_po': o.no_po, 
'nama_klien': o.nama_klien, 
'omzet': f"Rp {o.total_nilai_po:,.0f}", 
'hpp': f"Rp {o.hpp_aktual:,.0f}", 
'laba': f"Rp {(o.total_nilai_po - o.hpp_aktual):,.0f}" 
} for o in orders] 
ui.table(columns=cols, rows=rows, row_key='no_po').classes('w-full mb-4')
for jo in orders: 
with ui.row().classes('items-center gap-2 mb-1'): 
ui.label(f"{jo.no_po} ({jo.nama_klien})").classes('text-sm') 
ui.button('Hapus PO', icon='delete', color='red', on_click=lambda i=jo.id: (services.hapus_job_order(user, i), refresh_fn('owner_report'))).props('size=xs flat')
ui.label('Audit Trail (Aktivitas Staf)').classes('font-bold mt-6 mb-2') 
for l in logs: 
ui.label(f"[{l.waktu.strftime('%d-%m %H:%M')}] ({l.role.upper()}) {l.username}: {l.aktivitas}").classes('text-xs text-gray-600 border-b py-1')
Jika nama ada di {" main " dan " mp_main "}, maka 
jalankan ui.run(host='0.0.0.0', port=8080, title='Mini-ERP Manufaktur', storage_secret='erp_rahasia_2026', dan reload=False)