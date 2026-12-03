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

:: Hapus rule lama jika ada agar tidak duplikat, lalu buat rule baru
netsh advfirewall firewall delete rule name="Mini-ERP Manufaktur (Port 8080)" >nul 2>&1
netsh advfirewall firewall add rule name="Mini-ERP Manufaktur (Port 8080)" dir=in action=allow protocol=TCP localport=8080 profile=private,domain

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
echo  1. Pastikan Wi-Fi / LAN Komputer Induk diatur ke "Private Network".
echo  2. Komputer Staf 1, Staf 2, dan PPIC harus di Wi-Fi / router yang sama.
echo  3. Jalankan "jalankan_server_erp.bat" atau "MiniERP_Manufaktur.exe".
echo.
pause
