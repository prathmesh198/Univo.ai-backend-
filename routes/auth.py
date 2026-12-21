"""
Authentication and User Profile routes for UNIVO.AI.
Supports both legacy (/Register, /Login, /profile) and /api/* paths.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from auth_utils import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from DB.database import get_db
from DB.models import User, UserProfile
from DB.schemas import LoginRequest, ProfileUpdateRequest, RegisterRequest

router = APIRouter()


def serialize_user(user: User, db: Session) -> dict:
    """Build a clean user dictionary including profile metadata."""
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not profile:
        profile = UserProfile(user_id=user.id)
        db.add(profile)
        db.commit()
        db.refresh(profile)

    return {
        "user_id": user.id,
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role_title": profile.role_title,
        "location": profile.location,
        "bio": profile.bio,
        "skills": [s.strip() for s in (profile.skills or "").split(",") if s.strip()],
    }


@router.post("/Register")
@router.post("/api/auth/register")
def register(user: RegisterRequest, db: Session = Depends(get_db)):
    """Register a new user account, create their profile, and return a JWT token."""
    existing_user = db.query(User).filter(User.email == user.email).first()
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")

    new_user = User(
        name=user.name.strip(),
        email=user.email.strip().lower(),
        password=hash_password(user.password),
    )

    try:
        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        profile = UserProfile(user_id=new_user.id)
        db.add(profile)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Registration failed")

    token = create_access_token(new_user.id, new_user.email)
    user_data = serialize_user(new_user, db)
    return {
        "message": "Registration successful",
        "access_token": token,
        "token_type": "bearer",
        **user_data,
    }


@router.post("/Login")
@router.post("/api/auth/login")
def login(user: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate an existing user by email and password and return a JWT token."""
    db_user = db.query(User).filter(User.email == user.email.strip().lower()).first()
    if not db_user or not verify_password(user.password, db_user.password):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_access_token(db_user.id, db_user.email)
    user_data = serialize_user(db_user, db)
    return {
        "message": "Login successful",
        "access_token": token,
        "token_type": "bearer",
        **user_data,
    }


@router.get("/api/auth/me")
@router.get("/profile")
def get_profile(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return the authenticated user's account and profile information."""
    return serialize_user(current_user, db)


@router.put("/api/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update the authenticated user's display name, role title, location, bio, and skills."""
    profile = db.query(UserProfile).filter(UserProfile.user_id == current_user.id).first()
    if not profile:
        profile = UserProfile(user_id=current_user.id)
        db.add(profile)

    if payload.name is not None and payload.name.strip():
        current_user.name = payload.name.strip()
    if payload.role_title is not None:
        profile.role_title = payload.role_title.strip()
    if payload.location is not None:
        profile.location = payload.location.strip()
    if payload.bio is not None:
        profile.bio = payload.bio.strip()
    if payload.skills is not None:
        profile.skills = payload.skills.strip()

    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user, db)


@router.get("/api/users")
def list_users(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List registered users (id, name, email) so Team Leaders can add members easily."""
    users = db.query(User).order_by(User.id.asc()).all()
    return [
        {"id": u.id, "name": u.name, "email": u.email}
        for u in users
    ]
