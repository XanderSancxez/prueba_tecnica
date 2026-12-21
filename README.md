# Pipeline ETL y Analítica Académica (Arquitectura Medallion)

Solución integral de ingeniería de datos que extrae información académica desde una API REST mock (Docker), la procesa bajo una arquitectura **Medallion (Bronce · Plata · Oro)** con validación de calidad en cuarentena y seudonimización conforme a la **Ley 1581 de 2012** y el **Decreto 1377 de 2013** (HMAC-SHA256 con salt hexadecimal de 256 bits), y expone un esquema estrella optimizado en **Power BI Desktop**.

---

## Tabla de Contenidos
- [Pipeline ETL y Analítica Académica (Arquitectura Medallion)](#pipeline-etl-y-analítica-académica-arquitectura-medallion)
  - [Tabla de Contenidos](#tabla-de-contenidos)
  - [Estructura del Repositorio](#estructura-del-repositorio)
  - [Arquitectura General](#arquitectura-general)
  - [Requisitos Previos](#requisitos-previos)
  - [Reproducción-rápida-15-minutos](#reproducción-rápida-15-minutos)
  - [Opción A: Automática en Windows (`run.bat`)](#opción-a-automática-en-windows-runbat)
  - [Opción B: Ejecución Manual (Paso a paso)](#opción-b-ejecución-manual-paso-a-paso)
- [Guía-paso-a-paso-configurar-y-actualizar-power-bi-desktop](#guía-paso-a-paso-configurar-y-actualizar-power-bi-desktop)
- [5. Guía Paso a Paso: Configurar y Actualizar Power BI Desktop](#5-guía-paso-a-paso-configurar-y-actualizar-power-bi-desktop)
  - [5.1. Abrir el tablero y cambiar la ruta de los CSV](#51-abrir-el-tablero-y-cambiar-la-ruta-de-los-csv)
  - [5.2. Verificar tipos de datos y separador decimal (Power Query)](#52-verificar-tipos-de-datos-y-separador-decimal-power-query)
  - [5.3. Actualizar y verificar relaciones del modelo](#53-actualizar-y-verificar-relaciones-del-modelo)
  - [5.4. Qué revisar en cada una de las 4 páginas](#54-qué-revisar-en-cada-una-de-las-4-páginas)
    - [Página 1 — Matrícula](#página-1--matrícula)
    - [Página 2 — Rendimiento](#página-2--rendimiento)
    - [Página 3 — Deserción](#página-3--deserción)
    - [Página 4 — Calidad de Datos](#página-4--calidad-de-datos)
- [6. Reglas de Calidad y Cuarentena](#6-reglas-de-calidad-y-cuarentena)
- [7. Seguridad y Cumplimiento Normativo (Ley 1581 de 2012)](#7-seguridad-y-cumplimiento-normativo-ley-1581-de-2012)
  - [7.1. Seudonimización determinística](#71-seudonimización-determinística)
  - [7.2. Enmascaramiento y minimización](#72-enmascaramiento-y-minimización)
  - [7.3. Gestión de secretos](#73-gestión-de-secretos)
  - [7.4. Controles recomendados para producción](#74-controles-recomendados-para-producción)
- [8. Validación Local y Checklist](#8-validación-local-y-checklist)
- [9. Solución de Problemas Frecuentes](#9-solución-de-problemas-frecuentes)
- [10. Documentación Técnica y Declaración de Uso de IA](#10-documentación-técnica-y-declaración-de-uso-de-ia)
  - [10.1. Documento de diseño completo](#101-documento-de-diseño-completo)
  - [10.2. Declaración de uso de IA](#102-declaración-de-uso-de-ia)

---

## Estructura del Repositorio

```text
├── docs/
│   ├── documento_diseno.tex        # Documento técnico fuente en LaTeX
│   ├── documento_diseno.pdf        # Documento técnico compilado (4 páginas)
│   └── diagramaArquitectura.jpeg   # Diagrama de arquitectura Medallion
├── reportes/
│   └── reporte_academico.pbix      # Tablero Power BI Desktop (4 páginas)
├── src/
│   ├── extract.py                  # Ingesta API REST -> Capa Bronce (.jsonl)
│   ├── transforma_plata.py         # Limpieza, FKs y Cuarentena -> Capa Plata (.parquet)
│   └── transforma_oro.py           # Modelo estrella + Ley 1581 -> Capa Oro (.parquet/.csv)
├── .env.example                    # Plantilla de variables de entorno (sin secretos reales)
├── .gitignore                      # Exclusión de .env, .venv, data_lake y temporales LaTeX
├── docker-compose.yml              # (Si aplica) Servicio API REST mock
├── requirements.txt                # Dependencias de Python
├── run.bat                         # Automatización completa en Windows
└── README.md
```

---

## Arquitectura General

![Arquitectura](Documentos/diagramaArquitectura.jpeg)

---

## Requisitos Previos

---

- Python 3.12+ (con la opción Add Python to PATH marcada durante la instalación).
- Docker Desktop instalado, abierto y en ejecución (para levantar la API REST mock).
- Power BI Desktop (Windows) para abrir y actualizar reportes/reporte_academico.pbix.
- Git para clonar el repositorio.

---

## Reproducción-rápida-15-minutos

---

## Opción A: Automática en Windows (`run.bat`)

1. Clona el repositorio y entra a la carpeta:

   ```bat
   git clone https://github.com/TU_USUARIO/TU_REPOSITORIO.git
   cd TU_REPOSITORIO
2. Abre Docker Desktop y espera a que esté listo.
3. Ejecuta run.bat (doble clic o desde CMD/PowerShell):
   ```bat
   run.bat
   ```
El script ejecuta automáticamente estos 5 pasos:
1. Verifica que Python esté disponible en el PATH.
2. Levanta la API REST mock con docker compose up -d (si existe docker-compose.yml).
3. Crea .env desde .env.example (si aún no existe) y genera un PII_SALT aleatorio de 256 bits en hexadecimal.
4. Crea el entorno virtual .venv e instala las dependencias de requirements.txt.
5. Ejecuta en orden:
   - src\extract.py
   - src\transforma_plata.py
   - src\transforma_oro.py

## Opción B: Ejecución Manual (Paso a paso)

1. Crear y activar entorno virtual
```Shell
python -m venv .venv
.venv\Scripts\activate
```

2. Instalar dependencias
```Shell
pip install --upgrade pip
pip install -r requirements.txt
```

3. Configurar variables de entorno
```Shell
copy .env.example .env
```

Genera un PII_SALT hexadecimal de 64 caracteres (256 bits) y agrégalo a .env:
```Shell
python -c "import secrets; print(secrets.token_hex(32))"
```
4. Levantar API mock (si tienes docker-compose.yml)
```Shell
docker compose up -d
```

5. Ejecutar pipeline Medallion
```Shell
python src\extract.py
python src\transforma_plata.py
python src\transforma_oro.py
```
Al terminar, las tablas analíticas listas para Power BI quedarán exportadas en:

```txt
data_lake\gold\powerbi_export\
```
---

# Guía-paso-a-paso-configurar-y-actualizar-power-bi-desktop

---
# 5. Guía Paso a Paso: Configurar y Actualizar Power BI Desktop

Como el archivo `.pbix` puede apuntar a la ruta original del equipo donde fue creado, sigue estos pasos la primera vez que lo abras en tu computador.

## 5.1. Abrir el tablero y cambiar la ruta de los CSV

1. Abre `reportes\reporte_academico.pbix` en Power BI Desktop.
2. En la cinta superior ve a **Inicio → Transformar datos → Configuración del origen de datos**.
3. Para cada archivo CSV listado, haz clic en **Cambiar origen... → Examinar** y selecciona el archivo correspondiente dentro de tu carpeta local `data_lake\gold\powerbi_export\`.
4. Haz clic en **Cerrar** y luego en **Aplicar cambios**.

## 5.2. Verificar tipos de datos y separador decimal (Power Query)

Si en tu equipo las notas aparecen multiplicadas por 10 (por ejemplo, 32,29 en lugar de 3,23), es porque la configuración regional en español interpreta el punto decimal del CSV como separador de miles.

Para corregirlo:

1. Ve a **Inicio → Transformar datos** (se abre Power Query).
2. Selecciona la tabla `fact_calificacion`.
3. Si eliminaste o modificaste el paso Tipo cambiado, asegúrate de dejar los tipos así:

| Columna | Tipo de dato | Configuración |
|---|---|---|
| `nota_final` | Número decimal | Inglés (Estados Unidos) |
| `corte_1` | Número decimal | Inglés (Estados Unidos) |
| `corte_2` | Número decimal | Inglés (Estados Unidos) |
| `corte_3` | Número decimal | Inglés (Estados Unidos) |
| `inasistencias` | Número entero | 123 |
| `aprobada` | Verdadero/Falso | Booleano (`bool`)|

Para las columnas de notas:

- Clic derecho sobre la columna.
- Selecciona **Cambiar tipo → Usar configuración regional...**.
- Tipo de datos: **Número decimal**.
- Configuración regional: **Inglés (Estados Unidos)**.
- Haz clic en **Aceptar**.

Las columnas deben mostrar el ícono `1.2` y valores entre 0,0 y 5,0.

Finalmente, haz clic en **Cerrar y aplicar**.

## 5.3. Actualizar y verificar relaciones del modelo

1. Presiona **Inicio → Actualizar**.
2. En la vista **Modelo** (ícono lateral izquierdo), verifica que las relaciones activas sean de filtro único:

| Tabla de origen | Cardinalidad | Tabla relacionada |
|---|---|---|
| `dim_estudiante` | 1:* | `fact_matricula` |
| `dim_asignatura` | 1:* | `fact_matricula` |
| `dim_periodo` | 1:* | `fact_matricula` |
| `dim_programa` | 1:* | `fact_asignatura` |
| `fact_matricula` | 1:1 | `fact_calificacion` |

**Importante:**


- `audit_resumen_capas` y `audit_calidad_datos` permanecen desconectadas del modelo académico (se usan solo en la Página 4).

## 5.4. Qué revisar en cada una de las 4 páginas

### Página 1 — Matrícula

- Conteos generales de estudiantes, matrículas y distribución por programa/periodo.

### Página 2 — Rendimiento

- Tarjetas de Tasa Aprobación, Tasa Reprobación y Promedio Nota Final (debe rondar 3,22).
- La matriz Reprobación Asignatura × Periodo debe estar ordenada por la columna Total de forma descendente para coincidir con el Top 3 de la gráfica de barras.
- Mapa de calor en rojo para valores altos y verde para valores bajos.

### Página 3 — Deserción

- Muestra 925 estudiantes desertores y una tasa global de 28,77 %.
- El eje X de la gráfica por cohorte usa `periodo_ingreso` sin jerarquía de fecha para visualizar cada periodo de ingreso individualmente.

### Página 4 — Calidad de Datos

- Conteos por capa (Bronce, Plata válido, Cuarentena).
- Desglose de rechazos por motivo (`_rejection_reason`).

---

# 6. Reglas de Calidad y Cuarentena

Ninguna anomalía se corrige o descarta en silencio.

Todo registro rechazado en `src/transforma_plata.py` se aísla en `data_lake/silver_quarantine/` con la columna `_rejection_reason`:

| Recurso | Reglas de validación aplicadas |
|---|---|
| **Todos** | Deduplicación por clave primaria conservando la `fecha_modificacion` más reciente. |
| **programas** | `id_programa` y `nombre` no nulos ni vacíos. |
| **periodos** | `id_periodo` no nulo; fechas válidas con `fecha_inicio < fecha_fin`. |
| **asignaturas** | `id_asignatura` no nulo; FK `id_programa` existente; `creditos > 0`. |
| **docentes** | `id_docente` no nulo; validación de formato de correo electrónico. |
| **estudiantes** | `id_estudiante` no nulo; FK `id_programa` existente; correo válido; estrato en `[1, 6]`. |
| **matriculas** | `id_matricula` no nulo; FKs válidas hacia estudiantes, asignaturas, docentes y periodos; estado en `{Activa, Retirada, Cancelada}`. |
| **calificaciones** | FK válida hacia matriculas; notas en `[0.0, 5.0]`; inasistencias >= 0. |

---

# 7. Seguridad y Cumplimiento Normativo (Ley 1581 de 2012)

## 7.1. Seudonimización determinística

`id_estudiante` y `numero_documento` se transforman en la capa Oro con HMAC-SHA256 utilizando un `PII_SALT` hexadecimal de 256 bits cargado exclusivamente desde `.env`.

## 7.2. Enmascaramiento y minimización

- Correos enmascarados (`ab***@dominio`).
- Teléfonos con solo los últimos 4 dígitos (`***1234`).
- Ningún documento ni nombre completo en claro llega a Power BI.

## 7.3. Gestión de secretos

- `.env` está excluido en `.gitignore`.
- `.env.example` no contiene un `PII_SALT` real ni fijo.

## 7.4. Controles recomendados para producción

- Cifrado en tránsito (TLS 1.3).
- Cifrado en reposo (AES-256).
- Gestor de secretos con rotación (Vault / Key Vault).
- Acceso RBAC de mínimo privilegio.
- Políticas de retención y respaldo.

---

# 8. Validación Local y Checklist

Antes de dar por lista una ejecución local (o un cambio antes de `git push`):

- [ ] Docker Desktop está encendido y la API mock responde en `http://localhost:8000`.
- [ ] `run.bat` finaliza con `[5/5] Pipeline completado con exito!` sin errores.
- [ ] Existen archivos `.csv` en `data_lake\gold\powerbi_export\`.
- [ ] En Power BI, Promedio Nota Final está en escala 0,0–5,0 (~3,22).
- [ ] En Rendimiento, la gráfica de barras, la matriz y el gráfico de dispersión cargan sin errores X.
- [ ] En `git status` no aparecen `.env`, `.venv/` ni las carpetas de `data_lake/`.

---

# 9. Solución de Problemas Frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `run.bat` dice que Python no está en el PATH | Python no se agregó al PATH al instalar | Reinstala Python 3.12+ marcando **Add Python to PATH** y reinicia la terminal. |
| Error al conectar con `http://localhost:8000` | Docker Desktop está cerrado o la API no arrancó | Abre Docker Desktop, ejecuta `docker compose up -d` y vuelve a correr `run.bat`. |
| Power BI muestra notas como 32,29 en lugar de 3,23 | Separador decimal interpretado como miles (es-CO) | En Power Query → `fact_calificacion`, cambia las notas usando Configuración regional: Inglés (Estados Unidos). |
| Error en gráfico de dispersión ("Este agregado no se admite...") | `inasistencias` quedó como texto (ABC) | En Power Query → `fact_calificacion`, cambia `inasistencias` a Número entero (123) y vuelve a seleccionar Promedio en el Eje X. |
| El Top 3 de la matriz no coincide con el de las barras | La matriz está ordenada alfabéticamente por nombre | Haz clic en el encabezado de la columna `Total` en la matriz para ordenar de mayor a menor. |
| La gráfica de deserción agrupa todo por Año | Power BI creó una jerarquía de fechas automática | En el Eje X, haz clic en la flecha de `periodo_ingreso` y elige `periodo_ingreso` en lugar de Jerarquía de fechas. |

---

# 10. Documentación Técnica y Declaración de Uso de IA

## 10.1. Documento de diseño completo

- Documento PDF: `Documentos/documento_diseno.pdf`.
- Imagen: `Documentos/diagramaArquitectura.jpeg`

## 10.2. Declaración de uso de IA

Para el desarrollo de este proyecto se utilizó asistencia de inteligencia artificial generativa como apoyo en la redacción técnica, revisión de fórmulas DAX/LaTeX y estructuración de automatización (`run.bat`).

Toda la lógica de ejecución, validación de datos, cifras reportadas y resultados en Power BI fueron verificados localmente.