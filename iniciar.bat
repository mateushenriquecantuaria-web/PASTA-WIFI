@echo off
chcp 65001 >nul
title PastaWiFi
cd /d "%~dp0"
where py >nul 2>nul || (echo Instale o Python em https://www.python.org/downloads/ e rode de novo. & pause & exit /b 1)
if not exist venv\Scripts\python.exe py -3 -m venv venv
venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || (echo Falha ao instalar as dependencias. & pause & exit /b 1)
start "" venv\Scripts\pythonw.exe pastawifi.py
