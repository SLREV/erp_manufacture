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
echo   - staf 1  (PO Supplier, Rekap Piutang, Surat Jalan ^& Invoice, Kas Harian)
echo   - staf 2  (Penawaran, Pajak, Input PO Masuk, Akuntansi Global)
echo   - ppic    (Schedule Produksi ^& Gambar Kerja)
echo.
echo Jangan tutup jendela ini selama staf sedang mengakses aplikasi.
echo ====================================================================
echo.

:: Cek apakah port 8080 benar-benar sedang LISTENING
set "PORT8080_PID="
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /C:":8080 " ^| findstr /C:"LISTENING"') do (
    set "PORT8080_PID=%%p"
)
if defined PORT8080_PID (
    echo [PERINGATAN] Port 8080 sudah dipakai oleh proses PID %PORT8080_PID%.
    netstat -ano | findstr /C:":8080 " | findstr /C:"LISTENING"
    echo.
    choice /C YN /M "Tutup proses lama otomatis dan jalankan ulang server ERP"
    if errorlevel 2 goto :selesai
    taskkill /PID %PORT8080_PID% /F >nul 2>&1
    timeout /t 2 /nobreak >nul
    echo [INFO] Proses lama ditutup. Menyalakan server ERP baru...
    echo.
)

if exist "MiniERP_Manufaktur.exe" (
    MiniERP_Manufaktur.exe
    goto :selesai
)

:: Pilih .venv atau venv jika sudah ada; jika belum, buat .venv otomatis
set "PY_EXE="
if exist ".venv\Scripts\python.exe" set "PY_EXE=.venv\Scripts\python.exe"
if not defined PY_EXE if exist "venv\Scripts\python.exe" set "PY_EXE=venv\Scripts\python.exe"

if not defined PY_EXE (
    echo [INFO] Menyiapkan environment Python ^(.venv^) untuk pertama kali...
    python -m venv .venv
    if errorlevel 1 (
        echo [GAGAL] Python tidak ditemukan. Pastikan Python 3.10+ sudah terpasang dan masuk PATH.
        goto :selesai
    )
    set "PY_EXE=.venv\Scripts\python.exe"
)

:: Cek apakah library utama sudah terpasang, jika belum otomatis install requirements.txt
"%PY_EXE%" -c "import nicegui, sqlmodel, fpdf, openpyxl, PIL" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Memasang dependensi dari requirements.txt ^(hanya sekali di awal^)...
    "%PY_EXE%" -m pip install --upgrade pip
    "%PY_EXE%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [GAGAL] Gagal memasang library dari requirements.txt. Periksa koneksi internet Anda.
        goto :selesai
    )
)

"%PY_EXE%" main.py

:selesai
echo.
echo Server berhenti. Tekan tombol apa saja untuk menutup jendela...
pause
