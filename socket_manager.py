"""
Socket.IO real-time manager for UNIVO.AI.
Handles room subscriptions, team chat, typing indicators, live file upload progress,
file/ZIP upload notifications, and approval workflow alerts.
"""

from datetime import datetime
import socketio

# Create async Socket.IO server allowing CORS from frontend dev & Docker origins
sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins="*",
)


@sio.event
async def connect(sid: str, environ: dict):
    """Handle a new client Socket.IO connection."""
    await sio.emit("connected", {"sid": sid, "status": "ok"}, to=sid)


@sio.event
async def disconnect(sid: str):
    """Handle client Socket.IO disconnection."""
    return None


@sio.event
async def join_room(sid: str, data: dict):
    """Join a Socket.IO room (such as 'project_1', 'team_1', or 'user_1')."""
    room = str(data.get("room", "")).strip()
    if room:
        await sio.enter_room(sid, room)
        await sio.emit("room_joined", {"room": room}, to=sid)


@sio.event
async def leave_room(sid: str, data: dict):
    """Leave a Socket.IO room."""
    room = str(data.get("room", "")).strip()
    if room:
        await sio.leave_room(sid, room)


@sio.event
async def typing(sid: str, data: dict):
    """Broadcast a typing indicator to everyone else in the chat room."""
    room = str(data.get("room", "")).strip()
    user_name = data.get("user_name", "Someone")
    is_typing = bool(data.get("is_typing", False))
    if room:
        await sio.emit(
            "user_typing",
            {"room": room, "user_name": user_name, "is_typing": is_typing},
            room=room,
            skip_sid=sid,
        )


@sio.event
async def send_chat(sid: str, data: dict):
    """Broadcast a real-time chat message directly to room subscribers."""
    room = str(data.get("room", "")).strip()
    if not room:
        return
    payload = {
        "id": data.get("id"),
        "room_id": room,
        "sender_id": data.get("sender_id"),
        "sender_name": data.get("sender_name", "Member"),
        "message": data.get("message", ""),
        "created_at": data.get("created_at") or datetime.utcnow().isoformat(),
    }
    await sio.emit("new_message", payload, room=room)


async def emit_upload_progress(project_id: int, filename: str, percent: int, user_name: str):
    """Emit real-time file upload progress to all clients watching the project."""
    await sio.emit(
        "upload_progress",
        {
            "project_id": project_id,
            "filename": filename,
            "percent": percent,
            "user_name": user_name,
        },
        room=f"project_{project_id}",
    )


async def emit_project_event(project_id: int, event_name: str, payload: dict):
    """Broadcast a workspace event (file_uploaded, zip_processed, change_request) to a project room."""
    await sio.emit(event_name, payload, room=f"project_{project_id}")


async def emit_user_notification(user_id: int, notification: dict):
    """Push a real-time notification to a specific user's personal Socket.IO room."""
    await sio.emit("notification", notification, room=f"user_{user_id}")
