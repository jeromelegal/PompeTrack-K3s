from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException
from prometheus_client import make_asgi_app

from libs.security import require_scopes
from pipeline import wmedf_fhir_pipeline

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("worker-wmedf-fhir")

app = FastAPI(title="Pomptrack WMEDF FHIR Worker", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/metrics", make_asgi_app())


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "WMEDF FHIR worker ready."}


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "time": now_iso()}


@app.get("/run/wmedf")
def run_wmedf(device: dict = Depends(require_scopes(["airflow:wmedf"]))):
    logger.info("Lancement du pipeline WMEDF FHIR par %s", device.get("device", "unknown"))
    try:
        return wmedf_fhir_pipeline()
    except Exception as exc:
        logger.exception("Échec du pipeline WMEDF FHIR (type=%s)", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail="Le pipeline WMEDF a échoué; consulter les logs du worker.",
        ) from exc
