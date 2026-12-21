import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import pandas as pd

BRONZE_DIR = Path(os.getenv("BRONZE_DIR", "data_lake/bronze"))
SILVER_DIR = Path(os.getenv("SILVER_DIR", "data_lake/silver"))
QUARANTINE_DIR = Path(os.getenv("QUARANTINE_DIR", "data_lake/silver_quarantine"))

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("transform_silver")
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


def load_bronze(recurso: str) -> pd.DataFrame:
    resource_dir = BRONZE_DIR / recurso
    rows: List[Dict] = []
    if not resource_dir.exists():
        return pd.DataFrame()
    for file_path in sorted(resource_dir.glob("*.jsonl")):
        with file_path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                data = rec.get("payload", {})
                data["_extracted_at"] = rec.get("_extracted_at")
                data["_load_id"] = rec.get("_load_id")
                rows.append(data)
    return pd.DataFrame(rows)


def deduplicate(df: pd.DataFrame, pk: str) -> Tuple[pd.DataFrame, pd.DataFrame]:
    if df.empty or pk not in df.columns:
        return df, pd.DataFrame()
    df = df.copy()
    if "fecha_modificacion" in df.columns:
        df["_sort_mod"] = pd.to_datetime(df["fecha_modificacion"], errors="coerce")
        df = df.sort_values(by=["_sort_mod", "_extracted_at"], ascending=[True, True])
        df = df.drop(columns=["_sort_mod"])
    dup_mask = df.duplicated(subset=[pk], keep="last")
    dups = df[dup_mask].copy()
    if not dups.empty:
        dups["_rejection_reason"] = f"duplicado_pk_{pk}"
    clean = df[~dup_mask].copy()
    return clean, dups


def validate_rows(
    df: pd.DataFrame,
    pk: str,
    rule_fn: Callable[[pd.Series], List[str]],
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    if df.empty:
        return df, pd.DataFrame()
    valid_idx = []
    rejected_rows = []
    for idx, row in df.iterrows():
        reasons = rule_fn(row)
        if reasons:
            r_dict = row.to_dict()
            r_dict["_rejection_reason"] = "; ".join(reasons)
            rejected_rows.append(r_dict)
        else:
            valid_idx.append(idx)
    valid_df = df.loc[valid_idx].copy()
    rejected_df = pd.DataFrame(rejected_rows)
    return valid_df, rejected_df


def is_blank(val) -> bool:
    return val is None or (isinstance(val, float) and pd.isna(val)) or str(val).strip() == ""


def save_parquet(df: pd.DataFrame, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if df.empty:
        return
    # Convertir columnas object mixtas a string para evitar errores en pyarrow
    out = df.copy()
    for col in out.select_dtypes(include=["object"]).columns:
        out[col] = out[col].astype("string")
    out.to_parquet(path, index=False)


def process_resource(
    logger: logging.Logger,
    recurso: str,
    pk: str,
    rule_fn: Callable[[pd.Series], List[str]],
    type_fn: Callable[[pd.DataFrame], pd.DataFrame] = None,
) -> Dict:
    raw_df = load_bronze(recurso)
    total_raw = len(raw_df)
    if total_raw == 0:
        log_event(logger, "WARNING", "bronze_empty", recurso=recurso)
        return {"recurso": recurso, "bronce": 0, "plata_validos": 0, "cuarentena": 0}

    dedup_df, dups_df = deduplicate(raw_df, pk)
    valid_df, invalid_df = validate_rows(dedup_df, pk, rule_fn)

    if type_fn and not valid_df.empty:
        valid_df = type_fn(valid_df)

    quarantine_df = pd.concat([dups_df, invalid_df], ignore_index=True)

    save_parquet(valid_df, SILVER_DIR / f"{recurso}.parquet")
    save_parquet(quarantine_df, QUARANTINE_DIR / f"{recurso}_quarantine.parquet")

    stats = {
        "recurso": recurso,
        "bronce": total_raw,
        "plata_validos": len(valid_df),
        "cuarentena": len(quarantine_df),
    }
    log_event(logger, "INFO", "silver_processed", **stats)
    return stats


def run_silver():
    logger = setup_logger()
    log_event(logger, "INFO", "silver_started")
    audit_summary = []

    # 1. programas
    def rule_programas(r):
        errs = []
        if is_blank(r.get("id_programa")):
            errs.append("id_programa_nulo")
        if is_blank(r.get("nombre")):
            errs.append("nombre_nulo")
        return errs

    audit_summary.append(process_resource(logger, "programas", "id_programa", rule_programas))

    # 2. periodos
    def rule_periodos(r):
        errs = []
        if is_blank(r.get("id_periodo")):
            errs.append("id_periodo_nulo")
        fi = pd.to_datetime(r.get("fecha_inicio"), errors="coerce")
        ff = pd.to_datetime(r.get("fecha_fin"), errors="coerce")
        if pd.isna(fi) or pd.isna(ff):
            errs.append("fechas_invalidas")
        elif fi >= ff:
            errs.append("fecha_inicio_mayor_igual_fin")
        return errs

    audit_summary.append(process_resource(logger, "periodos", "id_periodo", rule_periodos))

    # 3. asignaturas
    programas_df = pd.read_parquet(SILVER_DIR / "programas.parquet") if (SILVER_DIR / "programas.parquet").exists() else pd.DataFrame()
    valid_programas = set(programas_df["id_programa"].dropna().astype(str)) if not programas_df.empty else set()

    def rule_asignaturas(r):
        errs = []
        if is_blank(r.get("id_asignatura")):
            errs.append("id_asignatura_nulo")
        if valid_programas and str(r.get("id_programa")) not in valid_programas:
            errs.append("fk_id_programa_inexistente")
        cred = pd.to_numeric(r.get("creditos"), errors="coerce")
        if pd.isna(cred) or cred <= 0:
            errs.append("creditos_invalidos")
        return errs

    audit_summary.append(process_resource(logger, "asignaturas", "id_asignatura", rule_asignaturas))

    # 4. docentes
    def rule_docentes(r):
        errs = []
        if is_blank(r.get("id_docente")):
            errs.append("id_docente_nulo")
        correo = str(r.get("correo") or "").strip()
        if correo and not EMAIL_RE.match(correo):
            errs.append("correo_formato_invalido")
        return errs

    audit_summary.append(process_resource(logger, "docentes", "id_docente", rule_docentes))

    # 5. estudiantes
    def rule_estudiantes(r):
        errs = []
        if is_blank(r.get("id_estudiante")):
            errs.append("id_estudiante_nulo")
        if valid_programas and str(r.get("id_programa")) not in valid_programas:
            errs.append("fk_id_programa_inexistente")
        correo = str(r.get("correo") or "").strip()
        if correo and not EMAIL_RE.match(correo):
            errs.append("correo_formato_invalido")
        estrato = pd.to_numeric(r.get("estrato"), errors="coerce")
        if not pd.isna(estrato) and not (1 <= estrato <= 6):
            errs.append("estrato_fuera_de_rango")
        return errs

    audit_summary.append(process_resource(logger, "estudiantes", "id_estudiante", rule_estudiantes))

    # 6. matriculas
    est_df = pd.read_parquet(SILVER_DIR / "estudiantes.parquet") if (SILVER_DIR / "estudiantes.parquet").exists() else pd.DataFrame()
    asig_df = pd.read_parquet(SILVER_DIR / "asignaturas.parquet") if (SILVER_DIR / "asignaturas.parquet").exists() else pd.DataFrame()
    doc_df = pd.read_parquet(SILVER_DIR / "docentes.parquet") if (SILVER_DIR / "docentes.parquet").exists() else pd.DataFrame()
    per_df = pd.read_parquet(SILVER_DIR / "periodos.parquet") if (SILVER_DIR / "periodos.parquet").exists() else pd.DataFrame()

    valid_est = set(est_df["id_estudiante"].dropna().astype(str)) if not est_df.empty else set()
    valid_asig = set(asig_df["id_asignatura"].dropna().astype(str)) if not asig_df.empty else set()
    valid_doc = set(doc_df["id_docente"].dropna().astype(str)) if not doc_df.empty else set()
    valid_per = set(per_df["id_periodo"].dropna().astype(str)) if not per_df.empty else set()

    def rule_matriculas(r):
        errs = []
        if is_blank(r.get("id_matricula")):
            errs.append("id_matricula_nulo")
        if valid_est and str(r.get("id_estudiante")) not in valid_est:
            errs.append("fk_id_estudiante_inexistente")
        if valid_asig and str(r.get("id_asignatura")) not in valid_asig:
            errs.append("fk_id_asignatura_inexistente")
        if valid_doc and not is_blank(r.get("id_docente")) and str(r.get("id_docente")) not in valid_doc:
            errs.append("fk_id_docente_inexistente")
        if valid_per and str(r.get("periodo")) not in valid_per:
            errs.append("fk_periodo_inexistente")
        estado = str(r.get("estado") or "").strip()
        if estado not in {"Activa", "Retirada", "Cancelada"}:
            errs.append("estado_matricula_invalido")
        return errs

    audit_summary.append(process_resource(logger, "matriculas", "id_matricula", rule_matriculas))

    # 7. calificaciones
    mat_df = pd.read_parquet(SILVER_DIR / "matriculas.parquet") if (SILVER_DIR / "matriculas.parquet").exists() else pd.DataFrame()
    valid_mat = set(mat_df["id_matricula"].dropna().astype(str)) if not mat_df.empty else set()

    def rule_calificaciones(r):
        errs = []
        if is_blank(r.get("id_matricula")):
            errs.append("id_matricula_nulo")
        if valid_mat and str(r.get("id_matricula")) not in valid_mat:
            errs.append("fk_id_matricula_inexistente")
        for c in ["corte1", "corte2", "corte3", "nota_final"]:
            val = pd.to_numeric(r.get(c), errors="coerce")
            if not pd.isna(val) and not (0.0 <= val <= 5.0):
                errs.append(f"{c}_fuera_de_rango_0_5")
        inas = pd.to_numeric(r.get("inasistencias"), errors="coerce")
        if not pd.isna(inas) and inas < 0:
            errs.append("inasistencias_negativas")
        return errs

    def type_calificaciones(df: pd.DataFrame) -> pd.DataFrame:
        for c in ["corte1", "corte2", "corte3", "nota_final"]:
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")
        if "inasistencias" in df.columns:
            df["inasistencias"] = pd.to_numeric(df["inasistencias"], errors="coerce").fillna(0).astype(int)
        return df

    audit_summary.append(process_resource(logger, "calificaciones", "id_matricula", rule_calificaciones, type_calificaciones))

    # Guardar resumen de auditoría de calidad
    audit_df = pd.DataFrame(audit_summary)
    save_parquet(audit_df, SILVER_DIR / "_audit_resumen.parquet")
    log_event(logger, "INFO", "silver_completed", resumen=audit_summary)


if __name__ == "__main__":
    run_silver()
