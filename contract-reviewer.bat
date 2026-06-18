@echo off
chcp 65001 >nul 2>&1
setlocal

REM ===== 合同审查工具 v2.0 - Windows 启动脚本 =====
REM 支持文件格式: .txt, .doc, .docx, .pdf（含表格提取）
REM 使用方法:
REM   1. 直接拖拽两个文件到本脚本上: contract-reviewer.bat 模板.docx 待审.pdf
REM   2. 命令行调用: contract-reviewer.bat [参数]
REM   3. 查看帮助: contract-reviewer.bat --help
REM   4. 运行演示: contract-reviewer.bat --demo

REM 尝试查找 Python
set PYTHON_CMD=
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    set PYTHON_CMD=python
) else (
    where py >nul 2>&1
    if %ERRORLEVEL%==0 (
        set PYTHON_CMD=py
    )
)

REM 如果上面的查找失败，尝试常见安装路径
if "%PYTHON_CMD%"=="" (
    if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
        set PYTHON_CMD="%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    ) else if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" (
        set PYTHON_CMD="%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    ) else if exist "%LOCALAPPDATA%\Programs\Python\Python39\python.exe" (
        set PYTHON_CMD="%LOCALAPPDATA%\Programs\Python\Python39\python.exe"
    )
)

if "%PYTHON_CMD%"=="" (
    echo [错误] 未找到 Python，请先安装 Python 3.7+
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

REM 获取脚本所在目录
set SCRIPT_DIR=%~dp0

REM 运行模块
cd /d "%SCRIPT_DIR%"
%PYTHON_CMD% -m contract_reviewer %*

set EXIT_CODE=%ERRORLEVEL%
endlocal & exit /b %EXIT_CODE%
