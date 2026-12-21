"""
Team management routes for UNIVO.AI.
The user who creates a team is always assigned as its Team Leader.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from DB.database import get_db
from DB.models import Team, TeamMember, User
from DB.schemas import TeamCreate, TeamMemberAdd
from services.permissions import create_notification
from socket_manager import emit_user_notification

router = APIRouter()


@router.post("/TeamWork")
@router.post("/api/teams")
def create_team(
    data: TeamCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new team and always set the creator (current user) as Team Leader."""
    team = Team(team_name=data.team_name.strip(), leader_id=current_user.id)
    db.add(team)
    db.commit()
    db.refresh(team)

    leader_member = TeamMember(team_id=team.id, user_id=current_user.id, role="Leader")
    db.add(leader_member)
    db.commit()

    return {
        "message": "Team created successfully",
        "team_id": team.id,
        "team_name": team.team_name,
        "leader_id": team.leader_id,
        "is_leader": True,
    }


@router.get("/api/teams")
def list_my_teams(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List all teams where the current user is either the Team Leader or a member."""
    memberships = db.query(TeamMember).filter(TeamMember.user_id == current_user.id).all()
    team_ids = {m.team_id for m in memberships}
    led_teams = db.query(Team).filter(Team.leader_id == current_user.id).all()
    for t in led_teams:
        team_ids.add(t.id)

    if not team_ids:
        return []

    teams = db.query(Team).filter(Team.id.in_(team_ids)).order_by(Team.id.desc()).all()
    output = []
    for team in teams:
        members = []
        for m in team.members:
            user_obj = db.query(User).filter(User.id == m.user_id).first()
            members.append(
                {
                    "user_id": m.user_id,
                    "name": user_obj.name if user_obj else f"User #{m.user_id}",
                    "email": user_obj.email if user_obj else "",
                    "role": "Team Leader" if m.user_id == team.leader_id else m.role,
                }
            )
        output.append(
            {
                "id": team.id,
                "team_name": team.team_name,
                "leader_id": team.leader_id,
                "is_leader": team.leader_id == current_user.id,
                "members": members,
            }
        )
    return output


@router.post("/TeamWork/{team_id}/members")
@router.post("/api/teams/{team_id}/members")
async def add_team_member(
    team_id: int,
    data: TeamMemberAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a member (by user_id or email) to a team; restricted to the Team Leader."""
    team = db.query(Team).filter(Team.id == team_id).first()
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    if team.leader_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the Team Leader can add members")

    target_user = None
    if data.user_id is not None:
        target_user = db.query(User).filter(User.id == data.user_id).first()
    elif data.email is not None:
        target_user = db.query(User).filter(User.email == data.email.strip().lower()).first()

    if not target_user:
        raise HTTPException(status_code=404, detail="Target user not found")

    existing_member = (
        db.query(TeamMember)
        .filter(TeamMember.team_id == team_id, TeamMember.user_id == target_user.id)
        .first()
    )
    if existing_member:
        raise HTTPException(status_code=400, detail="User already belongs to this team")

    member = TeamMember(team_id=team_id, user_id=target_user.id, role=data.role or "Member")
    db.add(member)
    db.commit()
    db.refresh(member)

    notif = create_notification(
        db,
        target_user.id,
        "Added to Team",
        f"You were added to team '{team.team_name}' as {member.role}.",
    )
    await emit_user_notification(
        target_user.id,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )

    return {
        "message": "Member added successfully",
        "user_id": member.user_id,
        "name": target_user.name,
        "role": member.role,
    }


@router.delete("/api/teams/{team_id}/members/{member_user_id}")
def remove_team_member(
    team_id: int,
    member_user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a member from a team (Team Leader only; leader cannot remove themselves)."""
    team = db.query(Team).filter(Team.id == team_id).first()
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")
    if team.leader_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the Team Leader can remove members")
    if member_user_id == team.leader_id:
        raise HTTPException(status_code=400, detail="Team Leader cannot be removed from their own team")

    member = (
        db.query(TeamMember)
        .filter(TeamMember.team_id == team_id, TeamMember.user_id == member_user_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Team member not found")

    db.delete(member)
    db.commit()
    return {"message": "Member removed from team"}


@router.post("/api/teams/{team_id}/exit")
async def exit_team(
    team_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Allow the current user to exit a team.
    If the Team Leader exits, leadership transfers to the next member (or the team is deleted if empty).
    """
    team = db.query(Team).filter(Team.id == team_id).first()
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    membership = (
        db.query(TeamMember)
        .filter(TeamMember.team_id == team_id, TeamMember.user_id == current_user.id)
        .first()
    )
    if not membership and team.leader_id != current_user.id:
        raise HTTPException(status_code=403, detail="You are not a member of this team")

    if membership:
        db.delete(membership)
        db.flush()

    if team.leader_id == current_user.id:
        next_member = (
            db.query(TeamMember)
            .filter(TeamMember.team_id == team_id, TeamMember.user_id != current_user.id)
            .order_by(TeamMember.joined_at.asc())
            .first()
        )
        if next_member:
            team.leader_id = next_member.user_id
            next_member.role = "Leader"
            db.commit()
            notif = create_notification(
                db,
                next_member.user_id,
                "New Team Leader",
                f"{current_user.name} exited '{team.team_name}'. You are now the Team Leader.",
            )
            await emit_user_notification(
                next_member.user_id,
                {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
            )
            return {"message": f"Exited team '{team.team_name}' and transferred leadership"}
        else:
            db.delete(team)
            db.commit()
            return {"message": f"Exited and deleted empty team '{team.team_name}'"}

    db.commit()
    notif = create_notification(
        db,
        team.leader_id,
        "Member Exited Team",
        f"{current_user.name} exited team '{team.team_name}'.",
    )
    await emit_user_notification(
        team.leader_id,
        {"id": notif.id, "title": notif.title, "message": notif.message, "is_read": False},
    )
    return {"message": f"Exited team '{team.team_name}'"}


@router.get("/TeamWork/{team_id}")
@router.get("/api/teams/{team_id}")
def get_team(team_id: int, db: Session = Depends(get_db)):
    """Fetch a team and its member list."""
    team = db.query(Team).filter(Team.id == team_id).first()
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    return {
        "team_id": team.id,
        "team_name": team.team_name,
        "leader_id": team.leader_id,
        "members": [
            {
                "user_id": m.user_id,
                "name": m.user.name if m.user else f"User #{m.user_id}",
                "role": m.role,
            }
            for m in team.members
        ],
    }


@router.get("/TeamWork/{team_id}/members")
def get_team_members(team_id: int, db: Session = Depends(get_db)):
    """Return all members belonging to a team."""
    team = db.query(Team).filter(Team.id == team_id).first()
    if not team:
        raise HTTPException(status_code=404, detail="Team not found")

    return [
        {
            "user_id": m.user_id,
            "name": m.user.name if m.user else f"User #{m.user_id}",
            "role": m.role,
        }
        for m in team.members
    ]
