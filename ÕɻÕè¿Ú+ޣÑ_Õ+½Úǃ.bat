@echo off
chcp 65001 >nul
title AXI V2.6.17 - 快速启动（使用系统已装依赖，无需下载）
cd /d "%~dp0"
py -3.11 main.py
if errorlevel 1 pause
