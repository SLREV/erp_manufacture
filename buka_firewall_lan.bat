@echo off
setlocal
title Buka Firewall LAN - Mini-ERP PT MANNA ENGINEERING TEKNIK INDONESIA

echo ====================================================================
echo   PENGATURAN FIREWALL LAN - MINI-ERP MANUFAKTUR (PORT 8080)
echo ====================================================================
echo.

:: Cek hak akses Administrator
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [PERINGATAN] Script ini harus dijalankan sebagai Administrator!
    echo Cara: Klik kanan file "buka_firewall_lan.bat" lalu pilih
    echo       "Run as administrator".
    echo.
    pause
    exit /b 1
)

:: 1. Hapus aturan BLOCK otomatis Python yang sering menghalangi koneksi LAN
powershell -NoProfile -Command "Get-NetFirewallRule -Action Block -Direction Inbound -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like '*python*' } | Remove-NetFirewallRule -ErrorAction SilentlyContinue"

:: 2. Atur profil jaringan aktif menjadi Private Network
powershell -NoProfile -Command "Get-NetConnectionProfile -ErrorAction SilentlyContinue | Set-NetConnectionProfile -NetworkCategory Private -ErrorAction SilentlyContinue"

:: 3. Hapus rule lama lalu buka port 8080 untuk seluruh profil jaringan lokal
netsh advfirewall firewall delete rule name="Mini-ERP Manufaktur (Port 8080)" >nul 2>&1
netsh advfirewall firewall add rule name="Mini-ERP Manufaktur (Port 8080)" dir=in action=allow protocol=TCP localport=8080 profile=any

if %errorlevel% equ 0 (
    echo [BERHASIL] Port 8080 sudah dibuka di Windows Firewall untuk jaringan LAN!
) else (
    echo [GAGAL] Tidak dapat menambahkan aturan Firewall.
    pause
    exit /b 1
)

echo.
echo Alamat IPv4 Komputer Induk saat ini:
echo --------------------------------------------------------------------
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4"') do (
    for /f "tokens=* delims= " %%b in ("%%a") do (
        echo   Buka di Komputer Staf 1 / Staf 2 / PPIC:  http://%%b:8080
    )
)
echo --------------------------------------------------------------------
echo.
echo Catatan:
echo  1. Komputer Staf 1, Staf 2, dan PPIC harus di Wi-Fi / router yang sama.
echo  2. Jalankan "jalankan_server_erp.bat" atau "MiniERP_Manufaktur.exe".
echo  3. Jika memakai antivirus pihak ketiga ^(Avast/Kaspersky/ESET^), izinkan port 8080.
echo.
pause
