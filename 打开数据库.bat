@echo off
title cargo.db - SQLite 交互会话
mode con: cols=140 lines=45
color 0A
cd /d "%~dp0"
echo 已打开数据库: backend\data\cargo.db （SQLite 3）
echo 常用命令:
echo   .tables                 查看所有表
echo   .schema waybills        看某表建表语句
echo   .headers on             显示列名
echo   .mode column            表格对齐
echo   SELECT COUNT(*) FROM waybills;   查运单数
echo   SELECT * FROM fleet;             看车队快照
echo   .quit                   退出
echo ============================================
"tmp\sqltools\sqlite3.exe" "backend\data\cargo.db"
