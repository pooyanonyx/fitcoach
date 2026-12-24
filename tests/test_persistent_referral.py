import pytest

from app.database.models import Coach, Plan, Role, User
from app.services import payment_service as pay, referral_service as refs, wallet_service as wallet
from app.utils.dates import utcnow
from tests.test_v16_features import SETTINGS, mk_user, mk_coach


async def _setup(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    referrer_user, referrer = await mk_coach(session, 2002)
    code = await refs.get_or_create_code(session, referrer)
    buyer_user, buyer = await mk_coach(session, 2003)
    return admin, referrer_user, referrer, code, buyer_user, buyer


@pytest.mark.asyncio
async def test_first_time_save_active_code(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    assert getattr(buyer_user, "active_referral_code", None) is None
    saved = await refs.save_active_code(session, buyer_user, code.lower())
    await session.commit()
    assert saved == code
    refreshed = await session.get(User, buyer_user.id)
    assert refreshed.active_referral_code == code


@pytest.mark.asyncio
async def test_persistence_across_purchases(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    await refs.save_active_code(session, buyer_user, code)
    await session.commit()
    inv = await pay.create_invoice(session, SETTINGS, buyer.id, Plan.MONTHLY, use_wallet=False)
    assert inv.referral_code == code


@pytest.mark.asyncio
async def test_change_code_replaces_default(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    other_user, other_coach = await mk_coach(session, 2004)
    other_code = await refs.get_or_create_code(session, other_coach)
    await refs.save_active_code(session, buyer_user, code)
    await session.commit()
    await refs.save_active_code(session, buyer_user, other_code)
    await session.commit()
    refreshed = await session.get(User, buyer_user.id)
    assert refreshed.active_referral_code == other_code
    inv = await pay.create_invoice(session, SETTINGS, buyer.id, Plan.MONTHLY, use_wallet=False)
    assert inv.referral_code == other_code


@pytest.mark.asyncio
async def test_invalid_and_self_codes_rejected(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    with pytest.raises(refs.ReferralError):
        await refs.save_active_code(session, buyer_user, "NOPE1234")
    with pytest.raises(refs.ReferralError, match="خودتان"):
        await refs.save_active_code(session, referrer_user, code)


@pytest.mark.asyncio
async def test_duplicate_save_idempotent(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    await refs.save_active_code(session, buyer_user, code)
    await refs.save_active_code(session, buyer_user, code)
    await session.commit()
    refreshed = await session.get(User, buyer_user.id)
    assert refreshed.active_referral_code == code


@pytest.mark.asyncio
async def test_no_code_continues_normally(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    inv = await pay.create_invoice(session, SETTINGS, buyer.id, Plan.MONTHLY, use_wallet=False)
    assert inv.referral_code is None


@pytest.mark.asyncio
async def test_historical_reward_integrity_on_change(session):
    admin, referrer_user, referrer, code, buyer_user, buyer = await _setup(session)
    await refs.save_active_code(session, buyer_user, code)
    await session.commit()
    # first purchase rewarded with code
    inv1 = await pay.create_invoice(session, SETTINGS, buyer.id, Plan.MONTHLY, use_wallet=False, referral_code=code)
    await pay.submit_receipt(session, inv1, file_id="f", path=None, file_hash="h1")
    await pay.approve(session, inv1.id, admin.id)
    ref_row = await refs.get_for_user(session, buyer_user.id)
    assert ref_row is not None and ref_row.status == "REWARDED"
    old_reward = ref_row.reward_amount
    before_referrer = await wallet.balance(session, referrer.id)

    # change saved code to another valid code
    other_user, other_coach = await mk_coach(session, 2004)
    other_code = await refs.get_or_create_code(session, other_coach)
    await refs.save_active_code(session, buyer_user, other_code)
    await session.commit()

    # historical referral row unchanged
    ref_row2 = await refs.get_for_user(session, buyer_user.id)
    assert ref_row2.id == ref_row.id
    assert ref_row2.status == "REWARDED"
    assert ref_row2.reward_amount == old_reward
    assert ref_row2.code == code

    # second purchase auto-uses new saved code but does not generate new reward (buyer already rewarded)
    inv2 = await pay.create_invoice(session, SETTINGS, buyer.id, Plan.MONTHLY, use_wallet=False)
    # خریدار قبلاً پاداش گرفته است؛ کد ذخیره‌شده نادیده گرفته می‌شود تا خرید ادامه یابد
    assert inv2.referral_code is None
    await pay.submit_receipt(session, inv2, file_id="f2", path=None, file_hash="h2")
    await pay.approve(session, inv2.id, admin.id)
    assert await wallet.balance(session, referrer.id) == before_referrer
    r = await refs.get_for_user(session, buyer_user.id)
    assert r.id == ref_row.id
