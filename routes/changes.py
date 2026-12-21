"""
Change Request & Team Leader Approval Workflow routes for UNIVO.AI.
Supports submitting changes for review, viewing diffs, approving, and rejecting.
"""

from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from DB.database import get_db
from DB.models import ChangeRequest, Project, User
from DB.schemas import ChangeRequestCreate, ChangeReviewRequest
from services.permissions import (
    create_notification,
    get_user_name,
    log_activity,
    require_project_access,
    require_team_leader,
)
from socket_manager import emit_project_event, emit_user_notification

router = APIRouter()


@router.get("/api/projects/{project_id}/change-requests")
def list_change_requests(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all change requests submitted for a project."""
    require_project_access(db, project_id, current_user.id)
    items = (
        db.query(ChangeRequest)
        .filter(ChangeRequest.project_id == project_id)
        .order_by(ChangeRequest.created_at.desc())
        .all()
    )
    return [
        {
            "id": cr.id,
            "project_id": cr.project_id,
            "folder_id": cr.folder_id,
            "title": cr.title,
            "description": cr.description,
            "branch_name": cr.branch_name,
            "diff_summary": cr.diff_summary,
            "status": cr.status,
            "submitted_by": cr.submitted_by,
            "submitted_by_name": get_user_name(db, cr.submitted_by),
            "reviewed_by_name": get_user_name(db, cr.reviewed_by) if cr.reviewed_by else None,
            "review_note": cr.review_note,
            "created_at": cr.created_at.isoformat(),
        }
        for cr in items
    ]


@router.post("/api/change-requests")
async def submit_change_request(
    payload: ChangeRequestCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Submit a member change request for Team Leader review and notify the leader via Socket.IO."""
    project = require_project_access(db, payload.project_id, current_user.id)

    cr = ChangeRequest(
        project_id=payload.project_id,
        folder_id=payload.folder_id,
        title=payload.title.strip(),
        description=(payload.description or "").strip(),
        branch_name=(payload.branch_name or "feature/update").strip(),
        diff_summary=(payload.diff_summary or "").strip(),
        submitted_by=current_user.id,
        status="pending",
    )
    db.add(cr)
    db.commit()
    db.refresh(cr)

    log_activity(db, current_user.id, "Submitted change request", cr.title, project.id)

    notif = create_notification(
        db,
        project.leader_id,
        "New Change Request",
        f"{current_user.name} submitted '{cr.title}' in '{project.name}'.",
    )
    await emit_user_notification(
        project.leader_id,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )
    await emit_project_event(project.id, "change_request_updated", {"id": cr.id, "status": "pending"})

    return {"message": "Change request submitted for review", "id": cr.id, "status": cr.status}


@router.post("/api/change-requests/{cr_id}/approve")
async def approve_change_request(
    cr_id: int,
    payload: ChangeReviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Approve and merge a pending change request (Team Leader only)."""
    cr = db.query(ChangeRequest).filter(ChangeRequest.id == cr_id).first()
    if not cr:
        raise HTTPException(status_code=404, detail="Change request not found")

    project: Project = require_team_leader(db, cr.project_id, current_user.id)
    cr.status = "approved"
    cr.reviewed_by = current_user.id
    cr.review_note = (payload.review_note or "Approved & merged").strip()
    cr.reviewed_at = datetime.utcnow()
    db.commit()

    log_activity(db, current_user.id, "Approved change request", cr.title, project.id)

    notif = create_notification(
        db,
        cr.submitted_by,
        "Change Request Approved",
        f"Your change request '{cr.title}' was approved in '{project.name}'.",
    )
    await emit_user_notification(
        cr.submitted_by,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )
    await emit_project_event(project.id, "change_request_updated", {"id": cr.id, "status": "approved"})

    return {"message": "Change request approved", "id": cr.id, "status": cr.status}


@router.post("/api/change-requests/{cr_id}/reject")
async def reject_change_request(
    cr_id: int,
    payload: ChangeReviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reject a pending change request with review feedback (Team Leader only)."""
    cr = db.query(ChangeRequest).filter(ChangeRequest.id == cr_id).first()
    if not cr:
        raise HTTPException(status_code=404, detail="Change request not found")

    project: Project = require_team_leader(db, cr.project_id, current_user.id)
    cr.status = "rejected"
    cr.reviewed_by = current_user.id
    cr.review_note = (payload.review_note or "Changes requested").strip()
    cr.reviewed_at = datetime.utcnow()
    db.commit()

    log_activity(db, current_user.id, "Rejected change request", cr.title, project.id)

    notif = create_notification(
        db,
        cr.submitted_by,
        "Change Request Rejected",
        f"Your change request '{cr.title}' was rejected: {cr.review_note}",
    )
    await emit_user_notification(
        cr.submitted_by,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )
    await emit_project_event(project.id, "change_request_updated", {"id": cr.id, "status": "rejected"})

    return {"message": "Change request rejected", "id": cr.id, "status": cr.status}
