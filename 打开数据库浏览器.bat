﻿@echo off
title Database-Browser (cargo.db)
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
backend\.venv\Scripts\datasette.exe backend\data\cargo.db --host 127.0.0.1 --port 8001 --metadata backend\etc\datasette\metadata.json --static static:backend\etc\datasette
pause
