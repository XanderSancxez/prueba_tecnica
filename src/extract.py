
import hashlib
import json
import logging
import os
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import requests
from dotenv import load_dotenv
load_dotenv()

# Configuración por env
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
CLIENT_ID = os.environ["API_CLIENT_ID"]
CLIENT_SECRET = os.environ["API_CLIENT_SECRET"]
BRONZE_DIR = Path(os.getenv("BRONZE_DIR", "data_lake/bronze"))
STATE_FILE = Path(os.getenv("STATE_FILE", "data_lake/_state/watermarks.json"))
PAGE_SIZE = min(500, int(os.getenv("API_PAGE_SIZE", "500")))

RECURSOS = [
    "programas",
    "periodos",
    "asignaturas",
    "docentes",
    "estudiantes",
    "matriculas",
    "calificaciones",
]


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("extractor")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    return logger


def log_event(logger: logging.Logger, level: str, event: str, **kwargs):
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level,
        "event": event,
        **kwargs,
    }
    getattr(logger, level.lower())(json.dumps(payload, ensure_ascii=False))


class AcademicAPIClient:
    def __init__(self, base_url: str, client_id: str, client_secret: str, logger: logging.Logger):
        self.base_url = base_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.logger = logger
        self.session = requests.Session()
        self.token: Optional[str] = None
        self.token_expires_at: float = 0.0

    def _authenticate(self):
        url = f"{self.base_url}/auth/token"
        resp = self.session.post(
            url,
            json={"client_id": self.client_id, "client_secret": self.client_secret},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        self.token = data["access_token"]
        # Renovar 30s antes de expirar para evitar 401 innecesarios
        self.token_expires_at = time.time() + int(data.get("expires_in", 300)) - 30
        log_event(self.logger, "INFO", "auth_token_acquired", expires_in=data.get("expires_in"))

    def _ensure_token(self):
        if not self.token or time.time() >= self.token_expires_at:
            self._authenticate()

    def get_page(
        self,
        recurso: str,
        page: int,
        page_size: int = PAGE_SIZE,
        modificado_desde: Optional[str] = None,
        max_retries: int = 8,
    ) -> Dict:
        url = f"{self.base_url}/api/v1/{recurso}"
        params = {"page": page, "page_size": page_size}
        if modificado_desde:
            params["modificado_desde"] = modificado_desde

        server_attempts = 0
        while True:
            self._ensure_token()
            headers = {"Authorization": f"Bearer {self.token}"}
            try:
                resp = self.session.get(url, headers=headers, params=params, timeout=30)

                if resp.status_code == 200:
                    return resp.json()

                if resp.status_code == 401:
                    log_event(self.logger, "WARNING", "token_expired_retry", recurso=recurso, page=page)
                    self._authenticate()
                    continue

                if resp.status_code == 429:
                    retry_after = int(resp.headers.get("Retry-After", "5"))
                    # Esperar Retry-After + margen para liberar ventana en el server
                    wait_s = retry_after + random.uniform(1.0, 2.0)
                    log_event(
                        self.logger, "WARNING", "rate_limited_429",
                        recurso=recurso, page=page, wait_seconds=round(wait_s, 2),
                    )
                    time.sleep(wait_s)
                    continue

                if 500 <= resp.status_code < 600:
                    server_attempts += 1
                    if server_attempts > max_retries:
                        raise RuntimeError(f"Agotados {max_retries} reintentos 5xx para {recurso} página {page}")
                    wait_s = min(30.0, (2 ** server_attempts) + random.uniform(0.1, 1.0))
                    log_event(
                        self.logger, "WARNING", "server_error_5xx",
                        recurso=recurso, page=page, status=resp.status_code,
                        wait_seconds=round(wait_s, 2), attempt=server_attempts,
                    )
                    time.sleep(wait_s)
                    continue

                resp.raise_for_status()

            except requests.RequestException as exc:
                server_attempts += 1
                if server_attempts > max_retries:
                    raise
                wait_s = min(30.0, (2 ** server_attempts) + random.uniform(0.1, 1.0))
                log_event(
                    self.logger, "WARNING", "network_error_retry",
                    recurso=recurso, page=page, error=str(exc),
                    wait_seconds=round(wait_s, 2), attempt=server_attempts,
                )
                time.sleep(wait_s)


def load_watermarks() -> Dict[str, str]:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_watermarks(watermarks: Dict[str, str]):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(watermarks, indent=2, ensure_ascii=False), encoding="utf-8")


def extract_resource(
    client: AcademicAPIClient,
    recurso: str,
    mode: str = "incremental",
    load_id: str = "",
) -> int:
    watermarks = load_watermarks()
    modificado_desde = watermarks.get(recurso) if mode == "incremental" else None

    all_rows: List[Dict] = []
    page = 1
    total_pages = 1

    while page <= total_pages:
        payload = client.get_page(recurso, page=page, page_size=PAGE_SIZE, modificado_desde=modificado_desde)
        rows = payload.get("data", [])
        total_pages = int(payload.get("total_pages", 1))
        all_rows.extend(rows)
        log_event(
            client.logger, "INFO", "page_fetched",
            recurso=recurso, page=page, total_pages=total_pages, rows=len(rows),
        )
        page += 1

    if not all_rows:
        log_event(client.logger, "INFO", "no_new_data", recurso=recurso, mode=mode, desde=modificado_desde)
        return 0

    # Metadatos de ingesta y firma para idempotencia
    extracted_at = datetime.now(timezone.utc).isoformat()
    out_dir = BRONZE_DIR / recurso
    out_dir.mkdir(parents=True, exist_ok=True)

    # Escritura idempotente, nombre basado en modo y hash de contenido
    content_str = json.dumps(all_rows, sort_keys=True, ensure_ascii=False)
    content_hash = hashlib.sha256(content_str.encode("utf-8")).hexdigest()[:12]
    out_file = out_dir / f"{recurso}_{mode}_{content_hash}.jsonl"

    if not out_file.exists():
        with out_file.open("w", encoding="utf-8") as f:
            for row in all_rows:
                record = {
                    "_load_id": load_id,
                    "_extracted_at": extracted_at,
                    "_source_endpoint": f"/api/v1/{recurso}",
                    "_is_incremental": mode == "incremental" and bool(modificado_desde),
                    "payload": row,
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    # Actualizar watermark solo al completar todas las páginas con éxito
    max_mod = max((r.get("fecha_modificacion") or "" for r in all_rows), default="")
    if max_mod:
        watermarks[recurso] = max_mod
        save_watermarks(watermarks)

    log_event(
        client.logger, "INFO", "resource_extracted",
        recurso=recurso, mode=mode, total_rows=len(all_rows),
        new_watermark=max_mod, file=str(out_file),
    )
    return len(all_rows)


def run_extraction(mode: str = "incremental"):
    logger = setup_logger()
    load_id = str(uuid.uuid4())
    client = AcademicAPIClient(API_BASE_URL, CLIENT_ID, CLIENT_SECRET, logger)
    log_event(logger, "INFO", "extraction_started", load_id=load_id, mode=mode)
    for recurso in RECURSOS:
        extract_resource(client, recurso, mode=mode, load_id=load_id)
    log_event(logger, "INFO", "extraction_completed", load_id=load_id, mode=mode)


if __name__ == "__main__":
    import sys
    run_mode = sys.argv[1] if len(sys.argv) > 1 else "incremental"
    run_extraction(mode=run_mode)
