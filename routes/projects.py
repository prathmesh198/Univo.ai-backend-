"""
Project, Task, and Dashboard routes for UNIVO.AI.
Handles project creation (with default folders), member assignment, and tasks.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from DB.database import get_db
from DB.models import (
    ActivityLog,
    ChangeRequest,
    FileVersion,
    FolderPermission,
    Project,
    ProjectFile,
    ProjectFolder,
    ProjectMember,
    TaskItem,
    Team,
    TeamMember,
    User,
    ZipArchive,
    ZipContent,
)
from DB.schemas import ProjectCreate, ProjectMemberAdd, TaskCreate, TaskUpdate
from services.permissions import (
    create_notification,
    get_user_name,
    log_activity,
    require_project_access,
    require_team_leader,
)
from socket_manager import emit_user_notification

router = APIRouter()

DEFAULT_STARTER_FOLDERS = ["frontend", "backend", "database", "docs"]


@router.post("/api/projects")
def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new project, enroll the creator as Team Leader, and create starter folders."""
    project = Project(
        name=payload.name.strip(),
        description=(payload.description or "").strip(),
        team_id=payload.team_id,
        leader_id=current_user.id,
        due_date=payload.due_date or "TBD",
        status="In Progress",
        progress=15,
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    # Always add the project creator as Team Leader
    leader_member = ProjectMember(project_id=project.id, user_id=current_user.id, role="Team Leader")
    db.add(leader_member)

    # Create default folders matching UNIVO.AI project structure
    docs_folder = None
    for folder_name in DEFAULT_STARTER_FOLDERS:
        folder = ProjectFolder(
            project_id=project.id,
            name=folder_name,
            path=f"/{folder_name}",
            created_by=current_user.id,
        )
        db.add(folder)
        db.flush()
        if folder_name == "docs":
            docs_folder = folder

    # If linked to a team, auto-enroll the team's members (while keeping creator as Team Leader)
    if payload.team_id is not None:
        team_members = db.query(TeamMember).filter(TeamMember.team_id == payload.team_id).all()
        for tm in team_members:
            if tm.user_id == current_user.id:
                continue
            db.add(ProjectMember(project_id=project.id, user_id=tm.user_id, role="Member"))
            if docs_folder:
                db.add(
                    FolderPermission(
                        folder_id=docs_folder.id,
                        user_id=tm.user_id,
                        can_view=True,
                        can_upload=False,
                        can_edit=False,
                        can_delete=False,
                        can_create_folder=False,
                    )
                )

    db.commit()
    log_activity(db, current_user.id, "Created project", f"Created project '{project.name}'", project.id)

    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "leader_id": project.leader_id,
        "is_leader": True,
        "status": project.status,
        "progress": project.progress,
        "due_date": project.due_date,
    }


@router.get("/api/projects")
def list_projects(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List all projects the current user leads or participates in."""
    member_rows = db.query(ProjectMember).filter(ProjectMember.user_id == current_user.id).all()
    project_ids = {m.project_id for m in member_rows}
    led_projects = db.query(Project).filter(Project.leader_id == current_user.id).all()
    for p in led_projects:
        project_ids.add(p.id)

    if not project_ids:
        return []

    projects = db.query(Project).filter(Project.id.in_(project_ids)).order_by(Project.id.desc()).all()
    results = []
    for p in projects:
        file_count = db.query(ProjectFile).filter(ProjectFile.project_id == p.id, ProjectFile.is_deleted == False).count()
        results.append(
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "leader_id": p.leader_id,
                "leader_name": get_user_name(db, p.leader_id),
                "is_leader": p.leader_id == current_user.id,
                "status": p.status,
                "progress": p.progress,
                "due_date": p.due_date,
                "member_count": len(p.members),
                "folder_count": len(p.folders),
                "file_count": file_count,
            }
        )
    return results


@router.get("/api/projects/{project_id}")
def get_project_detail(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch full details for a project including members, all teammates for permissions, and activity logs."""
    project = require_project_access(db, project_id, current_user.id)
    members = []
    project_member_ids = set()
    for m in project.members:
        project_member_ids.add(m.user_id)
        u = db.query(User).filter(User.id == m.user_id).first()
        members.append(
            {
                "user_id": m.user_id,
                "name": u.name if u else f"User #{m.user_id}",
                "email": u.email if u else "",
                "role": m.role,
            }
        )

    # Collect all non-leader teammates from this project and from the leader's teams
    teammates_map = {}
    for m in members:
        if m["user_id"] != project.leader_id:
            teammates_map[m["user_id"]] = {**m, "in_project": True}

    leader_team_ids = {t.id for t in db.query(Team).filter(Team.leader_id == project.leader_id).all()}
    if project.team_id:
        leader_team_ids.add(project.team_id)

    if leader_team_ids:
        team_members = db.query(TeamMember).filter(TeamMember.team_id.in_(leader_team_ids)).all()
        for tm in team_members:
            if tm.user_id == project.leader_id or tm.user_id in teammates_map:
                continue
            u = db.query(User).filter(User.id == tm.user_id).first()
            if u:
                teammates_map[tm.user_id] = {
                    "user_id": tm.user_id,
                    "name": u.name,
                    "email": u.email,
                    "role": tm.role,
                    "in_project": tm.user_id in project_member_ids,
                }

    logs = (
        db.query(ActivityLog)
        .filter(ActivityLog.project_id == project_id)
        .order_by(ActivityLog.created_at.desc())
        .limit(20)
        .all()
    )

    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "leader_id": project.leader_id,
        "is_leader": project.leader_id == current_user.id,
        "status": project.status,
        "progress": project.progress,
        "due_date": project.due_date,
        "members": members,
        "teammates": list(teammates_map.values()),
        "activity_logs": [
            {
                "id": log.id,
                "user_name": get_user_name(db, log.user_id),
                "action": log.action,
                "details": log.details,
                "created_at": log.created_at.isoformat(),
            }
            for log in logs
        ],
    }


@router.post("/api/projects/{project_id}/members")
async def add_project_member(
    project_id: int,
    payload: ProjectMemberAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a member to a project (Team Leader only) and grant view permission on docs by default."""
    project = require_team_leader(db, project_id, current_user.id)

    target_user = None
    if payload.user_id is not None:
        target_user = db.query(User).filter(User.id == payload.user_id).first()
    elif payload.email is not None:
        target_user = db.query(User).filter(User.email == payload.email.strip().lower()).first()

    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    existing = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == target_user.id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="User is already a project member")

    member = ProjectMember(project_id=project_id, user_id=target_user.id, role=payload.role or "Member")
    db.add(member)

    # Give new member read-only view on the 'docs' folder by default if present
    docs_folder = (
        db.query(ProjectFolder)
        .filter(ProjectFolder.project_id == project_id, ProjectFolder.name == "docs")
        .first()
    )
    if docs_folder:
        db.add(
            FolderPermission(
                folder_id=docs_folder.id,
                user_id=target_user.id,
                can_view=True,
                can_upload=False,
                can_edit=False,
                can_delete=False,
                can_create_folder=False,
            )
        )

    db.commit()
    log_activity(db, current_user.id, "Added project member", f"Added {target_user.name} as {member.role}", project_id)

    notif = create_notification(
        db,
        target_user.id,
        "Project Invitation",
        f"You were added to project '{project.name}' as {member.role}.",
    )
    await emit_user_notification(
        target_user.id,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )

    return {
        "message": "Project member added",
        "user_id": target_user.id,
        "name": target_user.name,
        "email": target_user.email,
        "role": member.role,
    }


@router.post("/api/projects/{project_id}/exit")
async def exit_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Allow the current user to exit a project and revoke their folder permissions.
    If the Team Leader exits, leadership transfers to the next member (or removes the empty project).
    """
    project = require_project_access(db, project_id, current_user.id)

    # Remove folder permissions held by this user in this project
    folder_ids = [f.id for f in db.query(ProjectFolder).filter(ProjectFolder.project_id == project_id).all()]
    if folder_ids:
        db.query(FolderPermission).filter(
            FolderPermission.folder_id.in_(folder_ids),
            FolderPermission.user_id == current_user.id,
        ).delete(synchronize_session=False)

    membership = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == current_user.id)
        .first()
    )
    if membership:
        db.delete(membership)
        db.flush()

    if project.leader_id == current_user.id:
        next_member = (
            db.query(ProjectMember)
            .filter(ProjectMember.project_id == project_id, ProjectMember.user_id != current_user.id)
            .order_by(ProjectMember.joined_at.asc())
            .first()
        )
        if next_member:
            project.leader_id = next_member.user_id
            next_member.role = "Team Leader"
            db.commit()
            log_activity(db, current_user.id, "Exited project", f"Transferred leadership of '{project.name}'", project_id)
            notif = create_notification(
                db,
                next_member.user_id,
                "New Project Leader",
                f"{current_user.name} exited '{project.name}'. You are now the Team Leader.",
            )
            await emit_user_notification(
                next_member.user_id,
                {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
            )
            return {"message": f"Exited project '{project.name}' and transferred leadership"}
        else:
            # Clean up dependent project records when deleting an empty project
            archive_ids = [a.id for a in db.query(ZipArchive).filter(ZipArchive.project_id == project_id).all()]
            if archive_ids:
                db.query(ZipContent).filter(ZipContent.archive_id.in_(archive_ids)).delete(synchronize_session=False)
                db.query(ZipArchive).filter(ZipArchive.project_id == project_id).delete(synchronize_session=False)

            file_ids = [f.id for f in db.query(ProjectFile).filter(ProjectFile.project_id == project_id).all()]
            if file_ids:
                db.query(FileVersion).filter(FileVersion.file_id.in_(file_ids)).delete(synchronize_session=False)
                db.query(ProjectFile).filter(ProjectFile.project_id == project_id).delete(synchronize_session=False)

            db.query(ChangeRequest).filter(ChangeRequest.project_id == project_id).delete(synchronize_session=False)
            db.query(TaskItem).filter(TaskItem.project_id == project_id).delete(synchronize_session=False)
            db.query(ActivityLog).filter(ActivityLog.project_id == project_id).delete(synchronize_session=False)
            db.delete(project)
            db.commit()
            return {"message": f"Exited and deleted empty project '{project.name}'"}

    db.commit()
    log_activity(db, current_user.id, "Exited project", f"{current_user.name} exited '{project.name}'", project_id)
    notif = create_notification(
        db,
        project.leader_id,
        "Member Exited Project",
        f"{current_user.name} exited project '{project.name}'.",
    )
    await emit_user_notification(
        project.leader_id,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )
    return {"message": f"Exited project '{project.name}'"}


@router.get("/api/tasks")
def list_tasks(
    project_id: int = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List tasks across the user's projects, optionally filtered by project_id."""
    if project_id:
        require_project_access(db, project_id, current_user.id)
        tasks = db.query(TaskItem).filter(TaskItem.project_id == project_id).order_by(TaskItem.id.desc()).all()
    else:
        member_rows = db.query(ProjectMember).filter(ProjectMember.user_id == current_user.id).all()
        pids = [m.project_id for m in member_rows]
        if not pids:
            return []
        tasks = db.query(TaskItem).filter(TaskItem.project_id.in_(pids)).order_by(TaskItem.id.desc()).all()

    return [
        {
            "id": t.id,
            "project_id": t.project_id,
            "title": t.title,
            "due_label": t.due_label,
            "is_completed": t.is_completed,
            "assigned_to": t.assigned_to,
            "assigned_name": get_user_name(db, t.assigned_to) if t.assigned_to else "Unassigned",
        }
        for t in tasks
    ]


@router.post("/api/tasks")
def create_task(
    payload: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a task inside a project and record an activity log entry."""
    require_project_access(db, payload.project_id, current_user.id)
    task = TaskItem(
        project_id=payload.project_id,
        title=payload.title.strip(),
        due_label=payload.due_label or "Today",
        assigned_to=payload.assigned_to,
        created_by=current_user.id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    log_activity(db, current_user.id, "Created task", task.title, payload.project_id)
    return {
        "id": task.id,
        "project_id": task.project_id,
        "title": task.title,
        "due_label": task.due_label,
        "is_completed": task.is_completed,
        "assigned_to": task.assigned_to,
        "assigned_name": get_user_name(db, task.assigned_to) if task.assigned_to else "Unassigned",
    }


@router.patch("/api/tasks/{task_id}")
def update_task(
    task_id: int,
    payload: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Toggle completion or update title/due label of an existing task."""
    task = db.query(TaskItem).filter(TaskItem.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    require_project_access(db, task.project_id, current_user.id)

    if payload.is_completed is not None:
        task.is_completed = payload.is_completed
    if payload.title is not None:
        task.title = payload.title.strip()
    if payload.due_label is not None:
        task.due_label = payload.due_label.strip()

    db.commit()
    db.refresh(task)
    return {
        "id": task.id,
        "project_id": task.project_id,
        "title": task.title,
        "due_label": task.due_label,
        "is_completed": task.is_completed,
    }


@router.get("/api/dashboard")
def get_dashboard(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return summary metrics, active projects, upcoming tasks, and activity feed for Home."""
    team_count = db.query(TeamMember).filter(TeamMember.user_id == current_user.id).count()
    member_rows = db.query(ProjectMember).filter(ProjectMember.user_id == current_user.id).all()
    project_ids = list({m.project_id for m in member_rows})

    projects = []
    if project_ids:
        projects = db.query(Project).filter(Project.id.in_(project_ids)).order_by(Project.id.desc()).all()

    tasks = []
    if project_ids:
        tasks = db.query(TaskItem).filter(TaskItem.project_id.in_(project_ids)).order_by(TaskItem.id.desc()).all()

    completed_tasks = sum(1 for t in tasks if t.is_completed)
    total_tasks = len(tasks)
    productivity = int((completed_tasks / total_tasks) * 100) if total_tasks > 0 else 100

    logs = (
        db.query(ActivityLog)
        .filter((ActivityLog.project_id.in_(project_ids)) if project_ids else (ActivityLog.user_id == current_user.id))
        .order_by(ActivityLog.created_at.desc())
        .limit(8)
        .all()
    )

    return {
        "stats": {
            "total_teams": team_count,
            "completed_tasks": completed_tasks,
            "active_projects": len(projects),
            "productivity": f"{productivity}%",
        },
        "projects": [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "progress": p.progress,
                "due_date": p.due_date,
                "status": p.status,
            }
            for p in projects[:5]
        ],
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "due_label": t.due_label,
                "is_completed": t.is_completed,
            }
            for t in tasks[:6]
        ],
        "activities": [
            {
                "id": a.id,
                "user_name": get_user_name(db, a.user_id),
                "action": a.action,
                "details": a.details,
                "created_at": a.created_at.isoformat(),
            }
            for a in logs
        ],
    }
