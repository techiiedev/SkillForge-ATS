import html
import json
import os
import re
from pathlib import Path
from pypdf import PdfReader
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
from google.adk.tools.tool_context import ToolContext

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOADS_DIR = (BASE_DIR / "uploads").resolve()
OUTPUT_DIR = (BASE_DIR / "output").resolve()


def _safe_path(base_dir: Path, filename: str) -> Path:
    """Prevents directory traversal attacks (e.g., ../../etc/passwd)."""
    target = (base_dir / Path(filename).name).resolve()
    if not str(target).startswith(str(base_dir)):
        raise ValueError("Invalid file path detected.")
    return target


def extract_and_cache_pdf(file_path: str, tool_context: ToolContext) -> str:
    """
    Safely extracts plain text from an uploaded PDF, compacts whitespace to save tokens,
    caches text in session state, and deletes the raw uploaded file immediately for privacy.
    """
    try:
        safe_pdf = _safe_path(UPLOADS_DIR, file_path)
    except ValueError:
        return "Security Error: Invalid file path."

    if not safe_pdf.exists() or safe_pdf.suffix.lower() != ".pdf":
        return "Error: Valid PDF file not found."

    try:
        reader = PdfReader(str(safe_pdf))
        if len(reader.pages) > 10:
            return "Error: Resume PDF exceeds maximum 10-page limit."

        raw_pages = [page.extract_text() or "" for page in reader.pages]
        cleaned_text = re.sub(r"\n{3,}", "\n\n", "\n".join(raw_pages))
        cleaned_text = re.sub(r"[ \t]{2,}", " ", cleaned_text).strip()

        if not cleaned_text:
            return "Error: No readable text found in PDF (scanned image PDFs require OCR)."

        # Cap extracted text to ~12,000 chars (~2,500 tokens) to protect token budget
        tool_context.state["raw_resume_text"] = cleaned_text[:12000]
        tool_context.state["has_resume_data"] = True
        return f"Extracted and cached {len(cleaned_text[:12000])} characters into session state."
    finally:
        # Delete uploaded raw PDF immediately for user data privacy
        if safe_pdf.exists():
            safe_pdf.unlink(missing_ok=True)


def save_user_intake_to_state(
    full_name: str,
    contact_info: str,
    target_role: str,
    experience_summary: str,
    skills_list: str,
    education: str,
    projects_or_achievements: str,
    tool_context: ToolContext,
) -> str:
    """Saves user-provided career details into session state when no PDF was uploaded."""
    structured_profile = (
        f"NAME: {full_name}\n"
        f"CONTACT: {contact_info}\n"
        f"TARGET ROLE: {target_role}\n"
        f"EXPERIENCE:\n{experience_summary}\n"
        f"SKILLS: {skills_list}\n"
        f"EDUCATION: {education}\n"
        f"PROJECTS/ACHIEVEMENTS:\n{projects_or_achievements}"
    )
    tool_context.state["raw_resume_text"] = structured_profile[:12000]
    tool_context.state["has_resume_data"] = True
    return "User profile saved to session state. Ready for ATS optimization."


def generate_ats_pdf(resume_json: str, output_filename: str, tool_context: ToolContext) -> str:
    """Generates a single-column, ATS-parseable PDF from structured JSON with escaped text."""
    try:
        # Strip accidental markdown fences if the LLM included them
        clean_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", resume_json.strip())
        data = json.loads(clean_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON format: {e}. Return pure valid JSON and retry."

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "_", output_filename.replace(".pdf", ""))[:50]
    pdf_path = _safe_path(OUTPUT_DIR, f"{safe_stem}.pdf")

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=LETTER,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )
    styles = getSampleStyleSheet()
    name_style = ParagraphStyle("Name", parent=styles["Heading1"], fontSize=16, spaceAfter=2)
    contact_style = ParagraphStyle("Contact", parent=styles["Normal"], fontSize=9.5, spaceAfter=8)
    h2_style = ParagraphStyle("Section", parent=styles["Heading2"], fontSize=11, spaceBefore=8, spaceAfter=3)
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontSize=10, leading=13, spaceAfter=3)
    bullet_style = ParagraphStyle("Bullet", parent=body_style, leftIndent=14, bulletIndent=4)

    esc = lambda val: html.escape(str(val or ""))

    story = [
        Paragraph(esc(data.get("name", "Candidate Name")), name_style),
        Paragraph(esc(data.get("contact", "")), contact_style),
        HRFlowable(width="100%", thickness=1, spaceAfter=6),
    ]

    if data.get("summary"):
        story.append(Paragraph("PROFESSIONAL SUMMARY", h2_style))
        story.append(Paragraph(esc(data["summary"]), body_style))

    if data.get("skills"):
        story.append(Paragraph("TECHNICAL & CORE SKILLS", h2_style))
        skills = data["skills"]
        skills_str = ", ".join(esc(s) for s in skills) if isinstance(skills, list) else esc(skills)
        story.append(Paragraph(skills_str, body_style))

    if data.get("experience"):
        story.append(Paragraph("EXPERIENCE", h2_style))
        for exp in data["experience"]:
            header = f"<b>{esc(exp.get('role'))}</b> | {esc(exp.get('company'))} ({esc(exp.get('duration'))})"
            story.append(Paragraph(header, body_style))
            for b in exp.get("bullets", []):
                story.append(Paragraph(f"• {esc(b)}", bullet_style))
            story.append(Spacer(1, 4))

    if data.get("projects"):
        story.append(Paragraph("PROJECTS & ACHIEVEMENTS", h2_style))
        for proj in data["projects"]:
            story.append(Paragraph(f"• {esc(proj)}", bullet_style))

    if data.get("education"):
        story.append(Paragraph("EDUCATION", h2_style))
        story.append(Paragraph(esc(data["education"]), body_style))

    doc.build(story)
    tool_context.state["generated_pdf_path"] = str(pdf_path)
    return f"ATS PDF generated successfully: {pdf_path.name}"