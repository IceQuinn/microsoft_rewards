@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==================================================
echo   Microsoft Rewards 搜索助手 v5
echo ==================================================
echo   [1] 打开图形界面（推荐）
echo   [2] 命令行菜单（和 py auto.py 完全等价的执行方式）
echo ==================================================
set /p CH=请选择 [1/2]:
if "%CH%"=="2" goto cli
start "" "%~dp0RewardsSearchHelperV5.exe"
goto end
:cli
"%~dp0launcher\launcher.exe"
:end
