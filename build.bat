@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "OUTNAME=懒人爬虫助手 1.0 测试版.exe"

echo ============================================
echo   %OUTNAME% - 打包脚本
echo ============================================
echo.

rem 必须用带 tcl/tk 的完整 Python；需要指定时先 set PYTHON=完整路径\python.exe
if not defined PYTHON set "PYTHON=python"

"%PYTHON%" -c "import tkinter" >nul 2>nul
if errorlevel 1 (
    echo 当前 Python 缺 tkinter，请先 set PYTHON=完整版 python.exe 的路径
    pause
    exit /b 1
)

echo 正在打包（含 Scrapling 采集层 + 离线词典，约 1 分钟）...
"%PYTHON%" -m PyInstaller --noconfirm --clean --onefile --windowed --name CrawlerAssistant ^
  --version-file version_info.txt ^
  --hidden-import tkinter --hidden-import _tkinter --hidden-import winsound ^
  --hidden-import PIL._tkinter_finder ^
  --add-data "assets\en_zh.txt;assets" ^
  --collect-all tkinter --collect-all scrapling --collect-all curl_cffi --collect-all lxml ^
  --collect-all cssselect --collect-all w3lib --collect-all tld --collect-all orjson ^
  --collect-all browserforge --collect-all apify_fingerprint_datapoints ^
  --exclude-module playwright ^
  main.py

if exist "dist\CrawlerAssistant.exe" (
    copy /y "dist\CrawlerAssistant.exe" "%OUTNAME%" >nul
    echo.
    echo 打包完成：%OUTNAME%
) else (
    echo 打包失败，请查看上方日志。
)

pause
