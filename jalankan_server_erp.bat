@echo off
setlocal
cd /d "%~dp0"
title Server Mini-ERP - PT MANNA ENGINEERING TEKNIK INDONESIA

echo ====================================================================
echo   SERVER MINI-ERP - PT MANNA ENGINEERING TEKNIK INDONESIA
echo ====================================================================
echo.
echo Alamat Akses di Komputer Induk:
echo   http://localhost:8080
echo.
echo Alamat Akses untuk Komputer Staf 1, Staf 2, dan PPIC (LAN):
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4"') do (
    for /f "tokens=* delims= " %%b in ("%%a") do (
        echo   http://%%b:8080
    )
)
echo.
echo Akun Default (Password: 123):
echo   - owner   (Direktur / Pemilik)
echo   - staf 1  (PO Masuk, Surat Jalan, Kas Harian)
echo   - staf 2  (Penawaran, Pajak, Akuntansi Global)
echo   - ppic    (Schedule Produksi & Gambar Kerja)
echo.
echo Jangan tutup jendela ini selama staf sedang mengakses aplikasi.
echo ====================================================================
echo.

if exist "MiniERP_Manufaktur.exe" (
    MiniERP_Manufaktur.exe
) else if exist ".venv\Scripts\python.exe" (
    .venv\Scripts\python.exe main.py
) else (
    python main.py
)

echo.
echo Server berhenti. Tekan tombol apa saja untuk menutup jendela...
pause
