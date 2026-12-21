"""
SQLAlchemy ORM models for UNIVO.AI.
Includes users, profiles, teams, projects, folders, permissions,
versioned files, ZIP archives, change requests, tasks, chat, activity logs,
and real-time notifications.
"""

from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from DB.database import Base


class User(Base):
    """Core user account table (matches existing MySQL schema)."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(100), unique=True, nullable=False)
    password = Column(String(255), nullable=False)

    profile = relationship("UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")


class UserProfile(Base):
    """Extended profile details for a user (bio, job role, location, skills)."""

    __tablename__ = "user_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    role_title = Column(String(100), default="Team Member")
    location = Column(String(120), default="Remote")
    bio = Column(Text, default="")
    skills = Column(Text, default="Collaboration,Project Planning")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="profile")


class Team(Base):
    """Team table owned by a team leader."""

    __tablename__ = "teams"

    id = Column(Integer, primary_key=True, index=True)
    team_name = Column(String(100), nullable=False)
    leader_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    members = relationship(
        "TeamMember",
        back_populates="team",
        cascade="all, delete-orphan",
    )


class TeamMember(Base):
    """Links users to teams with a role (Leader / Member)."""

    __tablename__ = "team_members"

    id = Column(Integer, primary_key=True, index=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    role = Column(String(50), default="Member")
    joined_at = Column(DateTime, default=datetime.utcnow)

    team = relationship("Team", back_populates="members")
    user = relationship("User")


class Project(Base):
    """Collaborative project managed by a Team Leader."""

    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    description = Column(Text, default="")
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    leader_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(50), default="In Progress")
    progress = Column(Integer, default=0)
    due_date = Column(String(50), default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    members = relationship("ProjectMember", back_populates="project", cascade="all, delete-orphan")
    folders = relationship("ProjectFolder", back_populates="project", cascade="all, delete-orphan")


class ProjectMember(Base):
    """Assigns users to a specific project with a project role."""

    __tablename__ = "project_members"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    role = Column(String(50), default="Member")
    joined_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="members")
    user = relationship("User")


class ProjectFolder(Base):
    """Folder inside a project (e.g. frontend/, backend/, docs/)."""

    __tablename__ = "project_folders"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    parent_id = Column(Integer, ForeignKey("project_folders.id"), nullable=True)
    name = Column(String(120), nullable=False)
    path = Column(String(255), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="folders")
    permissions = relationship("FolderPermission", back_populates="folder", cascade="all, delete-orphan")


class FolderPermission(Base):
    """Folder-level RBAC permissions granted to a member by the Team Leader."""

    __tablename__ = "folder_permissions"

    id = Column(Integer, primary_key=True, index=True)
    folder_id = Column(Integer, ForeignKey("project_folders.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    can_view = Column(Boolean, default=True)
    can_upload = Column(Boolean, default=False)
    can_edit = Column(Boolean, default=False)
    can_delete = Column(Boolean, default=False)
    can_create_folder = Column(Boolean, default=False)

    folder = relationship("ProjectFolder", back_populates="permissions")
    user = relationship("User")


class ProjectFile(Base):
    """Logical file record inside a project folder (tracks current active version)."""

    __tablename__ = "files"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    folder_id = Column(Integer, ForeignKey("project_folders.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    file_type = Column(String(50), default="Other")
    current_version = Column(Integer, default=1)
    is_deleted = Column(Boolean, default=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    versions = relationship("FileVersion", back_populates="file", cascade="all, delete-orphan")


class FileVersion(Base):
    """Immutable version snapshot for each uploaded revision of a file."""

    __tablename__ = "file_versions"

    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("files.id"), nullable=False)
    version_number = Column(Integer, nullable=False)
    storage_key = Column(String(500), nullable=False)
    size_bytes = Column(Integer, default=0)
    sha256 = Column(String(64), nullable=False)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    file = relationship("ProjectFile", back_populates="versions")
    uploader = relationship("User")


class ZipArchive(Base):
    """Versioned ZIP archive upload stored unchanged with extraction summary."""

    __tablename__ = "zip_archives"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    folder_id = Column(Integer, ForeignKey("project_folders.id"), nullable=False)
    archive_name = Column(String(255), nullable=False)
    version_number = Column(Integer, nullable=False)
    storage_key = Column(String(500), nullable=False)
    manifest_key = Column(String(500), nullable=False)
    size_bytes = Column(Integer, default=0)
    sha256 = Column(String(64), nullable=False)
    entry_count = Column(Integer, default=0)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    contents = relationship("ZipContent", back_populates="archive", cascade="all, delete-orphan")
    uploader = relationship("User")


class ZipContent(Base):
    """Tracks each extracted file entry inside a ZIP archive version."""

    __tablename__ = "zip_contents"

    id = Column(Integer, primary_key=True, index=True)
    archive_id = Column(Integer, ForeignKey("zip_archives.id"), nullable=False)
    relative_path = Column(String(500), nullable=False)
    size_bytes = Column(Integer, default=0)
    sha256 = Column(String(64), nullable=False)
    change_status = Column(String(30), default="added")
    storage_key = Column(String(500), nullable=False)

    archive = relationship("ZipArchive", back_populates="contents")


class ChangeRequest(Base):
    """Approval workflow item submitted by a member for Team Leader review."""

    __tablename__ = "change_requests"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    folder_id = Column(Integer, ForeignKey("project_folders.id"), nullable=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, default="")
    branch_name = Column(String(120), default="feature/update")
    diff_summary = Column(Text, default="")
    status = Column(String(30), default="pending")
    submitted_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    review_note = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    reviewed_at = Column(DateTime, nullable=True)


class TaskItem(Base):
    """Project task assigned to team members."""

    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    title = Column(String(200), nullable=False)
    due_label = Column(String(50), default="Today")
    is_completed = Column(Boolean, default=False)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class ChatMessage(Base):
    """Real-time Socket.IO chat messages persisted per team or direct room."""

    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    room_id = Column(String(100), nullable=False, index=True)
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    sender_name = Column(String(100), nullable=False)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class ActivityLog(Base):
    """Audit trail recording project, folder, upload, and approval actions."""

    __tablename__ = "activity_logs"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(120), nullable=False)
    details = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class Notification(Base):
    """User notifications pushed over Socket.IO and stored for bell history."""

    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(150), nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
