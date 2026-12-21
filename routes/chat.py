"""
Real-time Chat and Notification routes for UNIVO.AI.
Persists chat history in MySQL, enforces room membership, and emits live messages over Socket.IO.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from DB.database import get_db
from DB.models import ChatMessage, Notification, Team, TeamMember, User
from DB.schemas import ChatMessageCreate
from services.permissions import require_project_access
from socket_manager import sio

router = APIRouter()


def verify_chat_room_access(db: Session, room_id: str, user_id: int) -> None:
    """Verify the current user belongs to the target team or project chat room."""
    clean_room = room_id.strip()
    if clean_room.startswith("team_"):
        try:
            team_id = int(clean_room.split("_", 1)[1])
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid team room ID")
        team = db.query(Team).filter(Team.id == team_id).first()
        if not team:
            raise HTTPException(status_code=404, detail="Team not found")
        if team.leader_id == user_id:
            return
        member = (
            db.query(TeamMember)
            .filter(TeamMember.team_id == team_id, TeamMember.user_id == user_id)
            .first()
        )
        if not member:
            raise HTTPException(status_code=403, detail="You are not a member of this team")
    elif clean_room.startswith("project_"):
        try:
            project_id = int(clean_room.split("_", 1)[1])
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid project room ID")
        require_project_access(db, project_id, user_id)


@router.get("/api/chat/{room_id}/messages")
def get_chat_messages(
    room_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch recent persisted messages for a team or project chat room."""
    verify_chat_room_access(db, room_id, current_user.id)
    messages = (
        db.query(ChatMessage)
        .filter(ChatMessage.room_id == room_id)
        .order_by(ChatMessage.created_at.asc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": m.id,
            "room_id": m.room_id,
            "sender_id": m.sender_id,
            "sender_name": m.sender_name,
            "message": m.message,
            "created_at": m.created_at.isoformat(),
        }
        for m in messages
    ]


@router.post("/api/chat/messages")
async def post_chat_message(
    payload: ChatMessageCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save a chat message to the database and broadcast it via Socket.IO."""
    clean_room = payload.room_id.strip()
    clean_message = payload.message.strip()
    if not clean_message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    verify_chat_room_access(db, clean_room, current_user.id)

    msg = ChatMessage(
        room_id=clean_room,
        sender_id=current_user.id,
        sender_name=current_user.name,
        message=clean_message,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)

    event_data = {
        "id": msg.id,
        "room_id": msg.room_id,
        "sender_id": msg.sender_id,
        "sender_name": msg.sender_name,
        "message": msg.message,
        "created_at": msg.created_at.isoformat(),
    }
    await sio.emit("new_message", event_data, room=msg.room_id)
    return event_data


@router.get("/api/notifications")
def get_notifications(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List the current user's recent notifications."""
    items = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": n.id,
            "title": n.title,
            "message": n.message,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in items
    ]


@router.post("/api/notifications/read")
def mark_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark all notifications for the current user as read."""
    db.query(Notification).filter(
        Notification.user_id == current_user.id,
        Notification.is_read == False,
    ).update({"is_read": True})
    db.commit()
    return {"message": "Notifications marked as read"}
