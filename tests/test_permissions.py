import pytest

from app.database.models import Athlete, Coach, CoachAthlete, Role, User
from app.security.authorization import (
    AuthContext,
    PermissionDenied,
    coach_can_access_athlete,
    require_coach_athlete_access,
    require_role,
)
from sqlalchemy.exc import IntegrityError


def test_require_role():
    ctx = AuthContext(telegram_id=1, user_id=1, role=Role.COACH)
    require_role(ctx, Role.COACH)
    with pytest.raises(PermissionDenied):
        require_role(ctx, Role.ADMIN)
    with pytest.raises(PermissionDenied):
        require_role(AuthContext(telegram_id=2, user_id=2, role=None), Role.COACH)


async def _make_world(session):
    users = [User(telegram_id=i, role=r) for i, r in
             [(1, Role.COACH), (2, Role.COACH), (3, Role.ATHLETE), (4, Role.ATHLETE)]]
    session.add_all(users)
    await session.flush()
    c1, c2 = Coach(user_id=users[0].id), Coach(user_id=users[1].id)
    a1, a2 = Athlete(user_id=users[2].id), Athlete(user_id=users[3].id)
    session.add_all([c1, c2, a1, a2])
    await session.flush()
    session.add_all([CoachAthlete(coach_id=c1.id, athlete_id=a1.id),
                     CoachAthlete(coach_id=c2.id, athlete_id=a2.id)])
    await session.flush()
    return users, a1, a2


async def test_coach_cannot_access_other_coachs_athlete(session):
    users, a1, a2 = await _make_world(session)
    coach1_user, coach2_user = users[0], users[1]
    assert await coach_can_access_athlete(session, coach1_user.id, a1.id)
    assert not await coach_can_access_athlete(session, coach1_user.id, a2.id)
    assert await coach_can_access_athlete(session, coach2_user.id, a2.id)

    ctx = AuthContext(telegram_id=1, user_id=coach1_user.id, role=Role.COACH)
    await require_coach_athlete_access(session, ctx, a1.id)
    with pytest.raises(PermissionDenied):
        await require_coach_athlete_access(session, ctx, a2.id)


async def test_athlete_role_cannot_use_coach_access(session):
    users, a1, _ = await _make_world(session)
    ctx = AuthContext(telegram_id=3, user_id=users[2].id, role=Role.ATHLETE)
    with pytest.raises(PermissionDenied):
        await require_coach_athlete_access(session, ctx, a1.id)


async def test_athlete_cannot_have_two_coaches(session):
    users, a1, _ = await _make_world(session)
    other_coach = (await session.get(Coach, 2))
    session.add(CoachAthlete(coach_id=other_coach.id, athlete_id=a1.id))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_foreign_keys_enforced(session):
    session.add(Coach(user_id=9999))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_telegram_id_unique(session):
    session.add_all([User(telegram_id=77), User(telegram_id=77)])
    with pytest.raises(IntegrityError):
        await session.flush()
