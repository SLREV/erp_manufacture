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
echo   - ppic    (Schedule Produksi ^& Gambar Kerja)
echo.
echo Jangan tutup jendela ini selama staf sedang mengakses aplikasi.
echo ====================================================================
echo.

if exist "MiniERP_Manufaktur.exe" (
    MiniERP_Manufaktur.exe
    goto :selesai
)

:: Buat virtual environment otomatis jika belum ada
if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Menyiapkan environment Python ^(.venv^) untuk pertama kali...
    python -m venv .venv
    if errorlevel 1 (
        echo [GAGAL] Python tidak ditemukan. Pastikan Python 3.10+ sudah terpasang dan masuk PATH.
        goto :selesai
    )
)

:: Cek apakah library utama sudah terpasang, jika belum otomatis install requirements.txt
.venv\Scripts\python.exe -c "import nicegui, sqlmodel, fpdf, openpyxl, PIL" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Memasang dependensi dari requirements.txt ^(hanya sekali di awal^)...
    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [GAGAL] Gagal memasang library dari requirements.txt. Periksa koneksi internet Anda.
        goto :selesai
    )
)

.venv\Scripts\python.exe main.py

:selesai
echo.
echo Server berhenti. Tekan tombol apa saja untuk menutup jendela...
pause
