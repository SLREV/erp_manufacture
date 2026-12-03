from sqlmodel import Session, select
from models import engine, User, SalesQuotation, JobOrder, PajakPPh21, AuditLog, hash_pwd

def catat_log(session: Session, user: dict, pesan: str):
    log = AuditLog(username=user['username'], role=user['role'], aktivitas=pesan)
    session.add(log)

def login_user(username: str, password: str):
    with Session(engine) as session:
        stmt = select(User).where(User.username == username, User.password_hash == hash_pwd(password))
        user = session.exec(stmt).first()
        if user:
            return {"username": user.username, "nama": user.nama_lengkap, "role": user.role}
        return None

# STAF 2: Buat Penawaran + Hitung PPN & PPh 23
def buat_penawaran(user: dict, data: dict):
    subtotal = data['qty'] * data['harga_satuan']
    ppn = subtotal * (data['ppn_persen'] / 100)
    pph23 = subtotal * (data['pph23_persen'] / 100)
    total_netto = subtotal + ppn - pph23

    with Session(engine) as session:
        sq = SalesQuotation(
            no_penawaran=data['no_penawaran'],
            nama_klien=data['nama_klien'],
            deskripsi_jasa=data['deskripsi_jasa'],
            qty=data['qty'],
            harga_satuan=data['harga_satuan'],
            ppn_persen=data['ppn_persen'],
            pph23_persen=data['pph23_persen'],
            total_netto=total_netto
        )
        session.add(sq)
        catat_log(session, user, f"Membuat Penawaran {sq.no_penawaran} untuk {sq.nama_klien}")
        session.commit()

# STAF 1: Input PO Masuk (Otomatis muncul di Schedule PPIC)
def buat_job_order(user: dict, data: dict):
    total_po = data['qty_order'] * data['harga_satuan']
    status_bayar = "DP Masuk" if data['dp_masuk'] > 0 else "Belum DP"

    with Session(engine) as session:
        jo = JobOrder(
            no_po=data['no_po'],
            no_penawaran_asal=data.get('no_penawaran_asal', ''),
            deadline=data['deadline'],
            nama_klien=data['nama_klien'],
            deskripsi_jasa=data['deskripsi_jasa'],
            qty_order=data['qty_order'],
            open_qty=data['qty_order'],  # Awal masuk, sisa schedule = total order
            harga_satuan=data['harga_satuan'],
            total_nilai_po=total_po,
            dp_masuk=data['dp_masuk'],
            status_bayar=status_bayar,
            estimasi_hpp=data.get('estimasi_hpp', 0.0)
        )
        session.add(jo)
        # Jika berasal dari penawaran, tutup status penawaran (SAP Copy-To)
        if jo.no_penawaran_asal:
            sq = session.exec(select(SalesQuotation).where(SalesQuotation.no_penawaran == jo.no_penawaran_asal)).first()
            if sq:
                sq.status = "Converted to PO"
        catat_log(session, user, f"Input PO Masuk {jo.no_po} ({jo.nama_klien}) - Otomatis masuk Schedule PPIC")
        session.commit()

# STAF 1: Cetak Surat Jalan -> Otomatis Kurangi Schedule PPIC
def proses_surat_jalan(user: dict, po_id: int, qty_kirim: int):
    with Session(engine) as session:
        jo = session.get(JobOrder, po_id)
        if not jo or qty_kirim <= 0 or qty_kirim > jo.open_qty:
            return None, "Jumlah kirim tidak valid atau melebihi sisa order!"
        
        jo.open_qty -= qty_kirim
        if jo.open_qty == 0:
            jo.stage_ppic = "Selesai"
        
        catat_log(session, user, f"Cetak Surat Jalan PO {jo.no_po} sebanyak {qty_kirim} unit (Sisa schedule: {jo.open_qty})")
        session.commit()
        session.refresh(jo)
        return jo, "Surat Jalan berhasil diproses & Schedule PPIC otomatis berkurang!"

# STAF 3: Update Stage PPIC & HPP Aktual (Tanpa akses harga jual)
def update_progress_ppic(user: dict, po_id: int, stage_baru: str, tambahan_biaya_hpp: float = 0.0):
    with Session(engine) as session:
        jo = session.get(JobOrder, po_id)
        if jo:
            jo.stage_ppic = stage_baru
            jo.hpp_aktual += tambahan_biaya_hpp
            catat_log(session, user, f"PPIC update PO {jo.no_po} ke tahap '{stage_baru}'")
            session.commit()

# OWNER: Hapus Data (Khusus Komputer Induk)
def hapus_job_order(user: dict, po_id: int):
    if user['role'] != 'owner':
        return False
    with Session(engine) as session:
        jo = session.get(JobOrder, po_id)
        if jo:
            catat_log(session, user, f"OWNER menghapus PO {jo.no_po}")
            session.delete(jo)
            session.commit()
            return True
    return False
