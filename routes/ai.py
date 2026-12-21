"""
AI Assistant stub route for UNIVO.AI.
Note: The full AI / RAG implementation is handled separately by the AI teammate.
This simple endpoint keeps the frontend AI Assistant functional and ready to integrate.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from DB.database import get_db
from DB.models import Project, ProjectFile, TaskItem, User
from DB.schemas import AiAskRequest

router = APIRouter()


@router.get("/AI")
def ai_status():
    """Health/info endpoint showing the AI module integration contract."""
    return {
        "message": "AI endpoint ready (handled by AI team module)",
        "endpoint": "POST /api/ai/ask",
    }


@router.post("/api/ai/ask")
def ask_ai_stub(
    payload: AiAskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Temporary lightweight AI response using live workspace counts.
    TODO (AI Team): Replace this stub with LLM + embeddings / RAG pipeline.
    """
    project_count = db.query(Project).count()
    file_count = db.query(ProjectFile).filter(ProjectFile.is_deleted == False).count()
    open_tasks = db.query(TaskItem).filter(TaskItem.is_completed == False).count()

    answer = (
        f"[AI Module Placeholder] Received your prompt: \"{payload.prompt}\".\n"
        f"Current workspace snapshot: {project_count} active projects, "
        f"{file_count} uploaded files, and {open_tasks} open tasks. "
        f"The full RAG/LLM intelligence module will plug directly into /api/ai/ask."
    )
    return {
        "reply": answer,
        "provider": "univo-ai-stub",
        "sources": [
            {"title": "Workspace Projects", "count": project_count},
            {"title": "Uploaded Files", "count": file_count},
            {"title": "Open Tasks", "count": open_tasks},
        ],
    }
