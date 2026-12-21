@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ========================================================
echo   PIPELINE ETL Y ANALITICA ACADEMICA (MEDALLION)
echo ========================================================
echo.

:: Asegurar ejecucion desde la carpeta raiz del proyecto
cd /d "%~dp0"

:: 1. Verificar Python
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python no esta instalado o no esta en el PATH.
    echo Instala Python 3.12+ marcando "Add Python to PATH" y vuelve a intentar.
    pause
    exit /b 1
)

:: 2. Verificar Docker y levantar API mock (si existe docker-compose.yml)
where docker >nul 2>nul
if %errorlevel% neq 0 (
    echo [AVISO] Docker no detectado en el PATH.
    echo Asegurate de que la API REST mock ya este corriendo antes de continuar.
) else (
    if exist "docker-compose.yml" (
        echo [1/5] Levantando API REST mock en Docker...
        docker compose up -d
        if %errorlevel% neq 0 (
            echo [ERROR] No se pudo ejecutar 'docker compose up -d'. Verifica que Docker Desktop este abierto.
            pause
            exit /b 1
        )
        timeout /t 4 /nobreak >nul
    ) else (
        echo [1/5] No se encontro docker-compose.yml. Omitiendo arranque de Docker.
    )
)

:: 3. Configurar .env y asegurar PII_SALT (funciona aunque .env ya exista sin PII_SALT)
echo [2/5] Verificando archivo .env y PII_SALT...
if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo       Archivo .env creado desde .env.example.
    ) else (
        echo [ERROR] No se encontro .env ni .env.example en la raiz del proyecto.
        pause
        exit /b 1
    )
)

python -c "import secrets, pathlib; p = pathlib.Path('.env'); txt = p.read_text(encoding='utf-8'); lines = [l.strip() for l in txt.splitlines() if l.strip() and not l.strip().startswith('#')]; has_salt = any(l.startswith('PII_SALT=') and len(l.split('=',1)[1].strip()) > 0 for l in lines); (None if has_salt else p.write_text(txt.rstrip() + '\nPII_SALT=' + secrets.token_hex(32) + '\n', encoding='utf-8')); print('      PII_SALT verificado.' if has_salt else '      PII_SALT de 256 bits generado y agregado a .env.')"
if %errorlevel% neq 0 (
    echo [ERROR] No se pudo verificar o generar PII_SALT en .env.
    pause
    exit /b 1
)

:: 4. Crear estructura de carpetas data_lake (si no existen)
if not exist "data_lake\bronze" mkdir "data_lake\bronze"
if not exist "data_lake\silver" mkdir "data_lake\silver"
if not exist "data_lake\silver_quarantine" mkdir "data_lake\silver_quarantine"
if not exist "data_lake\gold\powerbi_export" mkdir "data_lake\gold\powerbi_export"

:: 5. Crear entorno virtual e instalar dependencias
if not exist ".venv" (
    echo [3/5] Creando entorno virtual .venv...
    python -m venv .venv
    if %errorlevel% neq 0 (
        echo [ERROR] No se pudo crear el entorno virtual .venv.
        pause
        exit /b 1
    )
)

echo [3/5] Activando entorno virtual e instalando dependencias...
call ".venv\Scripts\activate.bat"
python -m pip install --no-cache-dir --upgrade pip --quiet

if exist "requirements.txt" (
    pip install --no-cache-dir -r requirements.txt --quiet
    if %errorlevel% neq 0 (
        echo [ERROR] Fallo la instalacion de dependencias en requirements.txt.
        pause
        exit /b 1
    )
) else (
    echo [ERROR] No se encontro requirements.txt en la raiz del proyecto.
    pause
    exit /b 1
)

:: 6. Ejecutar pipeline Medallion (Bronce -> Plata -> Oro)
echo.
echo [4/5] Ejecutando pipeline ETL...

echo   - Ingesta (Capa Bronce)...
python src\extract.py
if %errorlevel% neq 0 (
    echo [ERROR] Fallo en src\extract.py
    pause
    exit /b 1
)

echo   - Limpieza, validacion y cuarentena (Capa Plata)...
python src\transforma_plata.py
if %errorlevel% neq 0 (
    echo [ERROR] Fallo en src\transforma_plata.py
    pause
    exit /b 1
)

echo   - Modelado estrella y seudonimizacion Ley 1581 (Capa Oro)...
python src\transforma_oro.py
if %errorlevel% neq 0 (
    echo [ERROR] Fallo en src\transforma_oro.py
    pause
    exit /b 1
)

echo.
echo ========================================================
echo [5/5] Pipeline completado con exito!
echo   - Datos listos en: data_lake\gold\powerbi_export\
echo   - Siguiente paso: Abre reportes\reporte_academico.pbix
echo     en Power BI Desktop y presiona "Actualizar".
echo ========================================================
echo.
pause