from fastapi import APIRouter, Depends

from app.agent.profile import Known, ProfileData, load_profile, save_profile
from app.api.chat import Session, UserKey
from app.auth import get_person

router = APIRouter(prefix="/api", dependencies=[Depends(get_person)])


@router.get("/profile")
async def read_profile(session: Session, user_key: UserKey) -> Known:
    """Where the person usually starts, who travels and which places they turned down."""
    return await load_profile(session, user_key)


@router.put("/profile")
async def change_profile(profile: ProfileData, session: Session, user_key: UserKey) -> Known:
    """Replaces the whole profile. Without `usual` the app learns it from the last trip again."""
    await save_profile(session, user_key, profile)
    return await load_profile(session, user_key)
