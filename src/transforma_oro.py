import hashlib
import hmac
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
load_dotenv()

SILVER_DIR = Path(os.getenv("SILVER_DIR", "data_lake/silver"))
QUARANTINE_DIR = Path(os.getenv("QUARANTINE_DIR", "data_lake/silver_quarantine"))
GOLD_DIR = Path(os.getenv("GOLD_DIR", "data_lake/gold"))
PBI_DIR = GOLD_DIR / "powerbi_export"
PII_SALT = os.environ["PII_SALT"].encode("utf-8")


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("transform_gold")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(h)
    return logger


def log_event(logger: logging.Logger, level: str, event: str, **kwargs):
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "event": event,
        **kwargs,
    }
    getattr(logger, level.lower())(json.dumps(payload, ensure_ascii=False))


def hash_pii(value: object) -> str:
    if value is None or pd.isna(value):
        return ""
    return hmac.new(PII_SALT, str(value).strip().encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def mask_email(email: object) -> str:
    if email is None or pd.isna(email) or "@" not in str(email):
        return ""
    local, domain = str(email).strip().split("@", 1)
    return f"{local[:2]}***@{domain}"


def mask_phone(phone: object) -> str:
    if phone is None or pd.isna(phone):
        return ""
    s = str(phone).strip()
    return f"***{s[-4:]}" if len(s) >= 4 else "****"


def export_table(df: pd.DataFrame, name: str):
    GOLD_DIR.mkdir(parents=True, exist_ok=True)
    PBI_DIR.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    for col in out.select_dtypes(include=["object"]).columns:
        out[col] = out[col].astype("string")
    out.to_parquet(GOLD_DIR / f"{name}.parquet", index=False)
    out.to_csv(PBI_DIR / f"{name}.csv", index=False, encoding="utf-8-sig")


def build_quality_audit() -> pd.DataFrame:
    rows = []
    for p in sorted(QUARANTINE_DIR.glob("*_quarantine.parquet")):
        recurso = p.stem.replace("_quarantine", "")
        df = pd.read_parquet(p)
        if not df.empty and "_rejection_reason" in df.columns:
            counts = df["_rejection_reason"].value_counts()
            for reason, cnt in counts.items():
                rows.append({"recurso": recurso, "motivo_rechazo": reason, "cantidad": int(cnt)})
    return pd.DataFrame(rows)


def run_gold():
    logger = setup_logger()
    log_event(logger, "INFO", "gold_started")

    programas = pd.read_parquet(SILVER_DIR / "programas.parquet")
    periodos = pd.read_parquet(SILVER_DIR / "periodos.parquet")
    asignaturas = pd.read_parquet(SILVER_DIR / "asignaturas.parquet")
    estudiantes = pd.read_parquet(SILVER_DIR / "estudiantes.parquet")
    matriculas = pd.read_parquet(SILVER_DIR / "matriculas.parquet")
    calificaciones = pd.read_parquet(SILVER_DIR / "calificaciones.parquet")

    # --- Dimensiones ---
    dim_programa = programas[["id_programa", "nombre", "nivel", "modalidad"]].copy()
    dim_periodo = periodos[["id_periodo", "fecha_inicio", "fecha_fin"]].copy()
    dim_asignatura = asignaturas[["id_asignatura", "id_programa", "nombre", "creditos", "semestre"]].copy()

    # Seudonimización y enmascaramiento (Ley 1581 de 2012 / Decreto 1377 de 2013)
    dim_estudiante = pd.DataFrame({
        "id_estudiante_hash": estudiantes["id_estudiante"].apply(hash_pii),
        "documento_hash": estudiantes["numero_documento"].apply(hash_pii),
        "correo_enmascarado": estudiantes["correo"].apply(mask_email),
        "telefono_enmascarado": estudiantes["telefono"].apply(mask_phone),
        "estrato": pd.to_numeric(estudiantes["estrato"], errors="coerce"),
        "id_programa": estudiantes["id_programa"],
        "periodo_ingreso": estudiantes["periodo_ingreso"],
        "estado": estudiantes["estado"],
    })

    # --- Hechos ---
    fact_matricula = pd.DataFrame({
        "id_matricula": matriculas["id_matricula"],
        "id_estudiante_hash": matriculas["id_estudiante"].apply(hash_pii),
        "id_asignatura": matriculas["id_asignatura"],
        "id_docente": matriculas["id_docente"],
        "periodo": matriculas["periodo"],
        "estado": matriculas["estado"],
        "fecha_matricula": matriculas["fecha_matricula"],
    })

    fact_calificacion = calificaciones[[
        "id_matricula", "corte1", "corte2", "corte3", "nota_final", "inasistencias", "aprobada"
    ]].copy()

    # --- Auditoría de calidad para página 4 de Power BI ---
    audit_calidad = build_quality_audit()
    resumen_capas = pd.read_parquet(SILVER_DIR / "_audit_resumen.parquet")

    export_table(dim_programa, "dim_programa")
    export_table(dim_periodo, "dim_periodo")
    export_table(dim_asignatura, "dim_asignatura")
    export_table(dim_estudiante, "dim_estudiante")
    export_table(fact_matricula, "fact_matricula")
    export_table(fact_calificacion, "fact_calificacion")
    export_table(audit_calidad, "audit_calidad_datos")
    export_table(resumen_capas, "audit_resumen_capas")

    log_event(
        logger, "INFO", "gold_completed",
        pbi_export_dir=str(PBI_DIR),
        dim_estudiante=len(dim_estudiante),
        fact_matricula=len(fact_matricula),
        fact_calificacion=len(fact_calificacion),
    )


if __name__ == "__main__":
    run_gold()
