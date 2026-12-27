"""کیف پول مربیان: موجودی با تراکنش اتمی و دفتر کل فقط‌افزودنی.

هر تغییر موجودی یک ردیف WalletTransaction با مانده‌ی قبل و بعد می‌سازد.
کاهش موجودی با UPDATE شرطی (balance + amount >= 0) و RETURNING انجام می‌شود؛
پس موجودی هرگز منفی نمی‌شود و دو درخواست هم‌زمان هر دو موفق نمی‌شوند.
ref یکتا (در صورت وجود) تضمین می‌کند یک عملیات دو بار اعمال نشود.
"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Wallet, WalletTransaction
from app.utils.dates import utcnow


class WalletError(Exception):
    """خطای کیف پول با پیام قابل‌نمایش (فارسی)."""


async def ensure_wallet(session: AsyncSession, coach_id: int) -> Wallet:
    wallet = await session.get(Wallet, coach_id)
    if wallet is not None:
        return wallet
    try:
        async with session.begin_nested():
            wallet = Wallet(coach_id=coach_id, balance=0)
            session.add(wallet)
            await session.flush()
        return wallet
    except IntegrityError:   # درخواست هم‌زمان دیگری ساخته است
        wallet = await session.get(Wallet, coach_id)
        if wallet is None:
            raise
        return wallet


MAX_AMOUNT = 10**12   # تومان؛ far above any real amount, far below the BIGINT limit


async def balance(session: AsyncSession, coach_id: int) -> int:
    # Always read the column: a Wallet object cached in this session may be stale.
    value = (await session.execute(select(Wallet.balance).where(Wallet.coach_id == coach_id))).scalar_one_or_none()
    return int(value or 0)


async def balances(session: AsyncSession, coach_ids: list[int]) -> dict[int, int]:
    """Bulk wallet balances for a list of coaches (one query)."""
    if not coach_ids:
        return {}
    rows = await session.execute(
        select(Wallet.coach_id, Wallet.balance).where(Wallet.coach_id.in_(coach_ids))
    )
    return {cid: int(bal) for cid, bal in rows.all()}


async def get_tx_by_ref(session: AsyncSession, ref: str) -> WalletTransaction | None:
    return (await session.execute(
        select(WalletTransaction).where(WalletTransaction.ref == ref)
    )).scalar_one_or_none()


async def apply(session: AsyncSession, coach_id: int, amount: int, kind: str, *,
                ref: str | None = None, description: str = "", invoice_id: int | None = None,
                referral_id: int | None = None, actor_user_id: int | None = None) -> WalletTransaction:
    """اعمال افزایش (amount>0) یا کاهش (amount<0) اتمی با ثبت تراکنش.

    اگر ref تکراری باشد، تراکنش قبلی برگردانده می‌شود و چیزی دوباره اعمال نمی‌شود.
    """
    if amount == 0:
        raise WalletError("مبلغ تراکنش نمی‌تواند صفر باشد.")
    if abs(amount) > MAX_AMOUNT:
        raise WalletError("مبلغ نامعتبر است.")
    if ref:
        existing = await get_tx_by_ref(session, ref)
        if existing is not None:
            return existing
    await ensure_wallet(session, coach_id)
    try:
        async with session.begin_nested():
            stmt = update(Wallet).where(Wallet.coach_id == coach_id)
            if amount < 0:
                stmt = stmt.where(Wallet.balance + amount >= 0)
            stmt = stmt.values(balance=Wallet.balance + amount, updated_at=utcnow()).returning(Wallet.balance)
            row = (await session.execute(stmt)).first()
            if row is None:
                raise WalletError("موجودی کیف پول کافی نیست.")
            new_balance = int(row[0])
            tx = WalletTransaction(
                coach_id=coach_id, amount=amount, balance_before=new_balance - amount,
                balance_after=new_balance, kind=kind, status="COMPLETED", ref=ref,
                description=(description or "")[:300], invoice_id=invoice_id,
                referral_id=referral_id, actor_user_id=actor_user_id,
            )
            session.add(tx)
            await session.flush()
            return tx
    except IntegrityError:
        if ref:   # هم‌زمان با درخواست دیگری با همان ref؛ آن یکی برنده شد
            existing = await get_tx_by_ref(session, ref)
            if existing is not None:
                return existing
        raise


async def try_debit_capped(session: AsyncSession, coach_id: int, max_amount: int, kind: str, *,
                           ref: str, description: str = "", referral_id: int | None = None,
                           actor_user_id: int | None = None) -> WalletTransaction | None:
    """کاهش تا سقف موجودی (بدون منفی‌شدن)؛ برای برگشت پاداش‌ها.

    If a concurrent debit reduces the balance between the read and the update,
    retry with the new balance instead of failing the whole reversal.
    """
    cap = max(max_amount, 0)
    for _ in range(5):
        have = await balance(session, coach_id)
        amount = min(cap, max(have, 0))
        if amount <= 0:
            return None
        try:
            return await apply(session, coach_id, -amount, kind, ref=ref, description=description,
                               referral_id=referral_id, actor_user_id=actor_user_id)
        except WalletError:
            continue
    return None


async def history(session: AsyncSession, coach_id: int, limit: int = 50) -> list[WalletTransaction]:
    return list((await session.execute(
        select(WalletTransaction).where(WalletTransaction.coach_id == coach_id)
        .order_by(WalletTransaction.id.desc()).limit(limit)
    )).scalars().all())


async def total_balances(session: AsyncSession) -> int:
    from sqlalchemy import func
    return int((await session.execute(select(func.coalesce(func.sum(Wallet.balance), 0)))).scalar_one())
