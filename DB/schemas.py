"""
Pydantic request and response schemas for UNIVO.AI REST endpoints.
"""

from typing import List, Optional
from pydantic import BaseModel, EmailStr


# ---------------- Auth & Profile ----------------

class RegisterRequest(BaseModel):
    """Payload for registering a new user account."""

    name: str
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    """Payload for logging in with email and password."""

    email: EmailStr
    password: str


class ProfileUpdateRequest(BaseModel):
    """Payload for updating the current user's profile details."""

    name: Optional[str] = None
    role_title: Optional[str] = None
    location: Optional[str] = None
    bio: Optional[str] = None
    skills: Optional[str] = None


# ---------------- Teams ----------------

class TeamCreate(BaseModel):
    """Payload for creating a new team."""

    team_name: str


class TeamMemberAdd(BaseModel):
    """Payload for adding a member to a team by user ID or email."""

    user_id: Optional[int] = None
    email: Optional[EmailStr] = None
    role: Optional[str] = "Member"


class TeamMemberResponse(BaseModel):
    """Serialized team member entry."""

    user_id: int
    role: str

    class Config:
        from_attributes = True


class TeamResponse(BaseModel):
    """Serialized team summary."""

    id: int
    team_name: str
    leader_id: int
    members: List[TeamMemberResponse] = []

    class Config:
        from_attributes = True


# ---------------- Projects & Folders ----------------

class ProjectCreate(BaseModel):
    """Payload for creating a new project."""

    name: str
    description: Optional[str] = ""
    team_id: Optional[int] = None
    due_date: Optional[str] = ""


class ProjectMemberAdd(BaseModel):
    """Payload for adding a user to a project."""

    user_id: Optional[int] = None
    email: Optional[EmailStr] = None
    role: Optional[str] = "Member"


class FolderCreate(BaseModel):
    """Payload for creating a folder inside a project."""

    project_id: int
    name: str
    parent_id: Optional[int] = None


class FolderPermissionSet(BaseModel):
    """Payload for setting folder-level RBAC permissions for a member."""

    user_id: int
    can_view: bool = True
    can_upload: bool = False
    can_edit: bool = False
    can_delete: bool = False
    can_create_folder: bool = False


# ---------------- Tasks ----------------

class TaskCreate(BaseModel):
    """Payload for creating a project task."""

    project_id: int
    title: str
    due_label: Optional[str] = "Today"
    assigned_to: Optional[int] = None


class TaskUpdate(BaseModel):
    """Payload for toggling or editing a task."""

    is_completed: Optional[bool] = None
    title: Optional[str] = None
    due_label: Optional[str] = None


# ---------------- Change Requests ----------------

class ChangeRequestCreate(BaseModel):
    """Payload for submitting a change request for Team Leader review."""

    project_id: int
    folder_id: Optional[int] = None
    title: str
    description: Optional[str] = ""
    branch_name: Optional[str] = "feature/update"
    diff_summary: Optional[str] = ""


class ChangeReviewRequest(BaseModel):
    """Payload for approving or rejecting a change request."""

    review_note: Optional[str] = ""


# ---------------- Chat & AI ----------------

class ChatMessageCreate(BaseModel):
    """Payload for sending a chat message."""

    room_id: str
    message: str


class AiAskRequest(BaseModel):
    """Payload for the AI Assistant stub endpoint (handled by AI teammate)."""

    prompt: str
    project_id: Optional[int] = None
