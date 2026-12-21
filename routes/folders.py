"""
Project folder & folder-level RBAC permission routes for UNIVO.AI.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from DB.database import get_db
from DB.models import FolderPermission, ProjectFile, ProjectFolder, ProjectMember, User
from DB.schemas import FolderCreate, FolderPermissionSet
from services.permissions import (
    check_folder_permission,
    create_notification,
    get_user_name,
    log_activity,
    require_project_access,
    require_team_leader,
)
from socket_manager import emit_user_notification

router = APIRouter()


@router.get("/api/projects/{project_id}/folders")
def list_project_folders(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List folders in a project along with current user's effective permissions."""
    project = require_project_access(db, project_id, current_user.id)
    folders = db.query(ProjectFolder).filter(ProjectFolder.project_id == project_id).order_by(ProjectFolder.id.asc()).all()
    is_leader = project.leader_id == current_user.id

    output = []
    for f in folders:
        perm = (
            db.query(FolderPermission)
            .filter(FolderPermission.folder_id == f.id, FolderPermission.user_id == current_user.id)
            .first()
        )
        effective = {
            "can_view": True if is_leader else bool(perm and perm.can_view),
            "can_upload": True if is_leader else bool(perm and perm.can_upload),
            "can_edit": True if is_leader else bool(perm and perm.can_edit),
            "can_delete": True if is_leader else bool(perm and perm.can_delete),
            "can_create_folder": True if is_leader else bool(perm and perm.can_create_folder),
        }

        # Include all member permission assignments when Team Leader views folders
        member_perms = []
        if is_leader:
            for p in f.permissions:
                member_perms.append(
                    {
                        "user_id": p.user_id,
                        "user_name": get_user_name(db, p.user_id),
                        "can_view": p.can_view,
                        "can_upload": p.can_upload,
                        "can_edit": p.can_edit,
                        "can_delete": p.can_delete,
                        "can_create_folder": p.can_create_folder,
                    }
                )

        item_count = (
            db.query(ProjectFile)
            .filter(ProjectFile.folder_id == f.id, ProjectFile.is_deleted == False)
            .count()
        )

        output.append(
            {
                "id": f.id,
                "project_id": f.project_id,
                "parent_id": f.parent_id,
                "name": f.name,
                "path": f.path,
                "item_count": item_count,
                "my_permissions": effective,
                "member_permissions": member_perms,
            }
        )

    return output


@router.post("/api/folders")
def create_folder(
    payload: FolderCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a folder inside a project (Team Leader or member with create_folder permission)."""
    project = require_project_access(db, payload.project_id, current_user.id)
    clean_name = payload.name.strip().replace("/", "_").replace("\\", "_")
    if not clean_name:
        raise HTTPException(status_code=400, detail="Folder name cannot be empty")

    if payload.parent_id is not None:
        parent = check_folder_permission(db, payload.parent_id, current_user.id, "create_folder")
        folder_path = f"{parent.path}/{clean_name}"
    else:
        if project.leader_id != current_user.id:
            raise HTTPException(status_code=403, detail="Only the Team Leader can create top-level folders")
        folder_path = f"/{clean_name}"

    folder = ProjectFolder(
        project_id=payload.project_id,
        parent_id=payload.parent_id,
        name=clean_name,
        path=folder_path,
        created_by=current_user.id,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    log_activity(db, current_user.id, "Created folder", f"Created folder '{folder.path}'", payload.project_id)

    return {
        "id": folder.id,
        "project_id": folder.project_id,
        "parent_id": folder.parent_id,
        "name": folder.name,
        "path": folder.path,
    }


@router.put("/api/folders/{folder_id}/permissions")
async def set_folder_permissions(
    folder_id: int,
    payload: FolderPermissionSet,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Assign view/upload/edit/delete/create_folder permissions for a member (Team Leader only)."""
    folder = db.query(ProjectFolder).filter(ProjectFolder.id == folder_id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    require_team_leader(db, folder.project_id, current_user.id)

    # Ensure the teammate is enrolled as a project member so they can access this project
    existing_member = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == folder.project_id, ProjectMember.user_id == payload.user_id)
        .first()
    )
    if not existing_member:
        db.add(ProjectMember(project_id=folder.project_id, user_id=payload.user_id, role="Member"))

    perm = (
        db.query(FolderPermission)
        .filter(FolderPermission.folder_id == folder_id, FolderPermission.user_id == payload.user_id)
        .first()
    )
    if not perm:
        perm = FolderPermission(folder_id=folder_id, user_id=payload.user_id)
        db.add(perm)

    perm.can_view = payload.can_view
    perm.can_upload = payload.can_upload
    perm.can_edit = payload.can_edit
    perm.can_delete = payload.can_delete
    perm.can_create_folder = payload.can_create_folder

    db.commit()
    db.refresh(perm)

    target_name = get_user_name(db, payload.user_id)
    log_activity(
        db,
        current_user.id,
        "Updated folder permissions",
        f"Updated permissions on '{folder.name}' for {target_name}",
        folder.project_id,
    )

    notif = create_notification(
        db,
        payload.user_id,
        "Folder Access Updated",
        f"Your permissions on folder '{folder.name}' were updated.",
    )
    await emit_user_notification(
        payload.user_id,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )

    return {
        "message": "Permissions updated",
        "folder_id": folder_id,
        "user_id": payload.user_id,
        "can_view": perm.can_view,
        "can_upload": perm.can_upload,
        "can_edit": perm.can_edit,
        "can_delete": perm.can_delete,
        "can_create_folder": perm.can_create_folder,
    }
