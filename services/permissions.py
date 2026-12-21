"""
Folder-level RBAC permission checks, activity logging, and notification helpers.
Enforces Team Leader vs Assigned Member rules on the backend.
"""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from DB.models import (
    ActivityLog,
    FolderPermission,
    Notification,
    Project,
    ProjectFolder,
    ProjectMember,
    User,
)


def is_project_member(db: Session, project_id: int, user_id: int) -> bool:
    """Return True if the user is the project leader or an assigned member."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return False
    if project.leader_id == user_id:
        return True
    member = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        .first()
    )
    return member is not None


def require_project_access(db: Session, project_id: int, user_id: int) -> Project:
    """Verify the project exists and the user belongs to it; raise HTTP error otherwise."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not is_project_member(db, project_id, user_id):
        raise HTTPException(status_code=403, detail="You are not a member of this project")
    return project


def require_team_leader(db: Session, project_id: int, user_id: int) -> Project:
    """Verify the current user is the Team Leader of the given project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.leader_id != user_id:
        raise HTTPException(status_code=403, detail="Only the Team Leader can perform this action")
    return project


def check_folder_permission(
    db: Session,
    folder_id: int,
    user_id: int,
    action: str,
) -> ProjectFolder:
    """
    Enforce folder-level permissions ('view', 'upload', 'edit', 'delete', 'create_folder').
    Team Leaders automatically have full access to every folder in their project.
    """
    folder = db.query(ProjectFolder).filter(ProjectFolder.id == folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    project = require_project_access(db, folder.project_id, user_id)
    if project.leader_id == user_id:
        return folder

    perm = (
        db.query(FolderPermission)
        .filter(FolderPermission.folder_id == folder_id, FolderPermission.user_id == user_id)
        .first()
    )
    if not perm:
        raise HTTPException(status_code=403, detail="No permission assigned for this folder")

    action_map = {
        "view": perm.can_view,
        "upload": perm.can_upload,
        "edit": perm.can_edit,
        "delete": perm.can_delete,
        "create_folder": perm.can_create_folder,
    }
    if not action_map.get(action, False):
        raise HTTPException(status_code=403, detail=f"Missing '{action}' permission on folder '{folder.name}'")

    return folder


def log_activity(
    db: Session,
    user_id: int,
    action: str,
    details: str = "",
    project_id: int = None,
) -> ActivityLog:
    """Record an audit activity entry in the database."""
    entry = ActivityLog(
        project_id=project_id,
        user_id=user_id,
        action=action,
        details=details,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def create_notification(
    db: Session,
    user_id: int,
    title: str,
    message: str,
) -> Notification:
    """Persist a notification row for a user."""
    notif = Notification(user_id=user_id, title=title, message=message)
    db.add(notif)
    db.commit()
    db.refresh(notif)
    return notif


def get_user_name(db: Session, user_id: int) -> str:
    """Look up a user's display name safely."""
    user = db.query(User).filter(User.id == user_id).first()
    return user.name if user else f"User #{user_id}"
