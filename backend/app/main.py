import os
import re
import uuid
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from .agent import root_agent
from .resilience import run_with_model_fallback
from .tools import UPLOADS_DIR, OUTPUT_DIR, _safe_path

load_dotenv()

limiter = Limiter(key_func=get_remote_address)
app = FastAPI(title="SkillForge ATS API", version="1.0.0")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

allowed_origins = [
    origin.strip()
    for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

APP_NAME = "skillforge_ats"
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "5")) * 1024 * 1024

session_service = InMemorySessionService()
runner = Runner(
    agent=root_agent,
    app_name=APP_NAME,
    session_service=session_service,
)

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class ChatRequest(BaseModel):
    user_id: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    session_id: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    message: str = Field(..., min_length=1, max_length=4000)


async def _ensure_session(user_id: str, session_id: str):
    session = await session_service.get_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )
    if session is None:
        session = await session_service.create_session(
            app_name=APP_NAME, user_id=user_id, session_id=session_id
        )
    return session


async def _execute_turn(user_id: str, session_id: str, prompt: str) -> dict:
    await _ensure_session(user_id, session_id)
    result = await run_with_model_fallback(
        runner=runner,
        root_agent=root_agent,
        user_id=user_id,
        session_id=session_id,
        prompt_text=prompt,
    )

    updated_session = await session_service.get_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )
    pdf_path = updated_session.state.get("generated_pdf_path")
    download_url = f"/api/download/{Path(pdf_path).name}" if pdf_path else None

    return {
        "reply": result["reply"],
        "model_used": result["model_used"],
        "fallback_triggered": result["fallback_triggered"],
        "download_url": download_url,
    }


@app.get("/health")
async def health():
    return {"status": "healthy", "service": "SkillForge-ATS"}


@app.post("/api/chat")
@limiter.limit("20/minute")
async def chat_endpoint(request: Request, req: ChatRequest):
    return await _execute_turn(req.user_id, req.session_id, req.message)


@app.post("/api/upload-pdf")
@limiter.limit("10/minute")
async def upload_pdf_endpoint(
    request: Request,
    user_id: str = Form(..., min_length=3, max_length=64),
    session_id: str = Form(..., min_length=3, max_length=64),
    target_role: str = Form("Target Role", max_length=120),
    file: UploadFile = File(...),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf files are accepted.")

    file_bytes = await file.read()
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds 5MB size limit.")

    # Verify true PDF magic header bytes (prevents renamed .exe/.html uploads)
    if not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF binary header.")

    safe_filename = f"{uuid.uuid4().hex}.pdf"
    saved_path = _safe_path(UPLOADS_DIR, safe_filename)
    saved_path.write_bytes(file_bytes)

    clean_role = re.sub(r"[^\w\s\-/()+.]", "", target_role).strip() or "Target Role"
    prompt = (
        f"Process uploaded PDF filename '{safe_filename}' for target role '{clean_role}'. "
        f"Extract text via extract_and_cache_pdf, optimize for ATS, and build the PDF."
    )
    return await _execute_turn(user_id, session_id, prompt)


@app.get("/api/download/{filename}")
@limiter.limit("30/minute")
async def download_pdf(request: Request, filename: str):
    try:
        file_path = _safe_path(OUTPUT_DIR, filename)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    if not file_path.exists() or file_path.suffix.lower() != ".pdf":
        raise HTTPException(status_code=404, detail="PDF not found.")

    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        filename="SkillForge_ATS_Resume.pdf",
    )