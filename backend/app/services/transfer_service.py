
import hashlib
import json
import logging
import secrets
from uuid import UUID
import base64
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.branch import Branch
from app.core.config import settings
from app.core.db_actor import act_as
from app.core.db_retry import run_with_deadlock_retry
from app.models.user import User


logger = logging.getLogger(__name__)

# The database demands a date. Since f5d2b8c6a397 nothing reads it: a code never ends.
TRANSFER_QR_EXPIRY = timedelta(days=3650)


class BranchUnavailable(Exception):
    pass


class IdempotencyConflict(Exception):
    """Raised when idempotency key is reused with different request data."""
    pass


class TransferAlreadyProcessed(Exception):
    """Raised when transfer operation was already completed with this idempotency key."""
    def __init__(self, message: str, response_body: dict | None = None):
        super().__init__(message)
        self.response_body = response_body


def _canonical_request_json(data: dict) -> str:
    """Create canonical JSON for request hashing - sorted keys, no whitespace."""
    return json.dumps(data, sort_keys=True, separators=(',', ':'))


def _canonical_amount(value) -> str:
    """Normalize money so that equal amounts (100, 100.0, 100.00) hash equally."""
    return format(Decimal(value).quantize(Decimal("0.01")), "f")


def _compute_request_hash(data: dict) -> str:
    """Compute SHA256 hash of canonical request."""
    canonical = _canonical_request_json(data)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _acquire_idempotency_lock(db: Session, idempotency_key: UUID) -> None:
    """Acquire the advisory transaction lock of an idempotency key."""
    # Lock the key alone: one key belongs to one operation, whatever its type.
    lock_str = f"idempotency:{idempotency_key}"
    db.execute(
        text("""
            SELECT pg_advisory_xact_lock(hashtextextended(CAST(:lock_str AS text), 0))
        """),
        {"lock_str": lock_str},
    )


def _check_idempotency_record(
    db: Session,
    idempotency_key: UUID,
) -> dict | None:
    """Return the record of this key, whichever operation it was used for."""
    result = db.execute(
        text("""
            SELECT
                idempotency_key,
                operation_type,
                user_id,
                resource_id,
                request_hash,
                response_status,
                response_body,
                created_at,
                completed_at
            FROM idempotency_records
            WHERE idempotency_key = :key
        """),
        {"key": str(idempotency_key)},
    ).mappings().first()

    return dict(result) if result else None


def _validate_idempotency_record(
    existing: dict,
    new_request_data: dict,
    current_user_id: int,
    operation_type: str,
) -> None:
    """Validate that the new request matches user, operation, and request hash."""
    if existing["user_id"] != current_user_id:
        raise IdempotencyConflict(
            f"Idempotency key belongs to another user for {operation_type}"
        )
    if existing["operation_type"] != operation_type:
        raise IdempotencyConflict(
            f"Idempotency key used with different operation type"
        )
    new_hash = _compute_request_hash(new_request_data)
    if existing["request_hash"] != new_hash:
        raise IdempotencyConflict(
            f"Idempotency key reused with different request data for {operation_type}"
        )


def _store_idempotency_record(
    db: Session,
    idempotency_key: UUID,
    operation_type: str,
    user_id: int,
    resource_id: Optional[int],
    request_data: dict,
    response_status: int,
    response_body: dict,
) -> None:
    """
    Store idempotency record with response.

    A plain INSERT on purpose: if a record already exists the primary key
    violation must roll back the financial operation, never overwrite a result.
    """
    request_hash = _compute_request_hash(request_data)
    completed_at = datetime.now(timezone.utc) if response_status < 500 else None
    
    db.execute(
        text("""
            INSERT INTO idempotency_records (
                idempotency_key,
                operation_type,
                user_id,
                resource_id,
                request_hash,
                response_status,
                response_body,
                created_at,
                completed_at
            ) VALUES (
                :key,
                :operation,
                :user_id,
                :resource_id,
                :request_hash,
                :response_status,
                :response_body,
                NOW(),
                :completed_at
            )
        """),
        {
            "key": str(idempotency_key),
            "operation": operation_type,
            "user_id": user_id,
            "resource_id": resource_id,
            "request_hash": request_hash,
            "response_status": response_status,
            "response_body": json.dumps(response_body),
            "completed_at": completed_at,
        },
    )


def _encrypt_qr_token(qr_token: str) -> str:
    """Encrypt QR token using AES-256-GCM with a standalone secret key from settings."""
    secret = getattr(settings, "IDEMPOTENCY_ENCRYPTION_KEY", None) or settings.SECRET_KEY
    # Derive 32-byte key via SHA256 of the secret
    key_bytes = hashlib.sha256(secret.encode("utf-8")).digest()
    aesgcm = AESGCM(key_bytes)
    nonce = secrets.token_bytes(12)
    ciphertext = aesgcm.encrypt(nonce, qr_token.encode("utf-8"), None)
    # Combine nonce and ciphertext and base64 encode
    return base64.b64encode(nonce + ciphertext).decode("utf-8")


def _decrypt_qr_token(encrypted_token: str) -> str:
    """Decrypt QR token using AES-256-GCM."""
    secret = getattr(settings, "IDEMPOTENCY_ENCRYPTION_KEY", None) or settings.SECRET_KEY
    key_bytes = hashlib.sha256(secret.encode("utf-8")).digest()
    aesgcm = AESGCM(key_bytes)
    data = base64.b64decode(encrypted_token.encode("utf-8"))
    nonce = data[:12]
    ciphertext = data[12:]
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")


def _stored_qr_token(encrypted: str | None, transaction_id: int) -> str | None:
    """The original token, or None if the encryption key changed since. The transfer is
    still found by its number then, and ciphertext is never handed out as a token."""
    if not encrypted:
        return None
    try:
        return _decrypt_qr_token(encrypted)
    except (InvalidTag, ValueError):
        logger.error("Cannot decrypt stored QR token for transaction %s", transaction_id)
        return None


def _transfer_view(row) -> dict:
    """One row of TRANSFER_VIEW_SQL, with a QR token that can be shown."""
    return {**row, "qr_token": _stored_qr_token(row["qr_token"], row["transaction_id"])}


def create_transfer(
    db: Session,
    data,
    current_user_id: int,
    current_branch_id: int,
    receiving_branch_id: int,
    idempotency_key: UUID | None = None,
) -> dict:
    """
    Create an outgoing transfer with full idempotency support.
    
    Idempotency flow:
    1. Acquire advisory lock on idempotency_key
    2. Check idempotency_records for existing 'create_transfer' record
    3. If exists and request matches -> return stored response
    4. If exists and request differs -> raise IdempotencyConflict
    5. Execute transfer creation within transaction
    6. Store idempotency record with full response (QR token encrypted)
    7. Commit
    
    The record keeps the QR token encrypted. Replays and every view of the transfer
    (TRANSFER_VIEW_SQL) return the original token from there.
    """
    raw_qr_token = secrets.token_urlsafe(32)
    qr_hash = hashlib.sha256(raw_qr_token.encode("utf-8")).hexdigest()
    qr_expiry = datetime.now(timezone.utc) + TRANSFER_QR_EXPIRY

    # Only client-supplied data and the actor belong in the hash. The QR token and
    # its expiry are generated per attempt and would make every retry look different.
    request_data = {
        "operation": "create_transfer",
        "actor_id": current_user_id,
        "branch_id": current_branch_id,
        "customer_id": data.customer_id,
        "beneficiary_id": data.beneficiary_id,
        "currency_id": data.currency_id,
        "amount": _canonical_amount(data.amount),
        "fee_amount": _canonical_amount(data.fee_amount),
        "receiving_branch_id": receiving_branch_id,
    }

    try:
        if idempotency_key is not None:
            _acquire_idempotency_lock(db, idempotency_key)

            # Check existing idempotency record
            existing = _check_idempotency_record(db, idempotency_key)
            if existing:
                _validate_idempotency_record(existing, request_data, current_user_id, "create_transfer")
                
                if existing["completed_at"] is not None and existing["response_body"]:
                    # Return stored response with decrypted original QR token
                    stored = existing["response_body"]
                    return {
                        "transaction_id": stored["transaction_id"],
                        "qr_token": _stored_qr_token(
                            stored["qr_token"], stored["transaction_id"]),
                        "already_processed": True,
                    }
                elif existing["response_status"] is not None:
                    # Request was in progress but failed or was interrupted
                    raise TransferAlreadyProcessed(
                        "Previous request with this idempotency key did not complete successfully",
                        existing["response_body"],
                    )

        # Validate branches
        branch_ids = sorted({current_branch_id, receiving_branch_id})
        branches = db.scalars(
            select(Branch)
            .where(Branch.branch_id.in_(branch_ids))
            .order_by(Branch.branch_id)
            .with_for_update()
        ).all()
        branches_by_id = {branch.branch_id: branch for branch in branches}
        source_branch = branches_by_id.get(current_branch_id)
        destination_branch = branches_by_id.get(receiving_branch_id)
        
        if source_branch is None or not source_branch.is_active:
            raise BranchUnavailable("The sending branch is inactive or unavailable")
        if destination_branch is None or not destination_branch.is_active:
            raise BranchUnavailable("The receiving branch is inactive or unavailable")

        # Execute transfer creation via DB function, which demands this proof
        act_as(db, current_user_id)
        transaction_id = db.execute(
            text("""
                SELECT public.finex_api_create_transfer(
                    :actor_id,
                    :branch_id,
                    :customer_id,
                    :beneficiary_id,
                    :currency_id,
                    :amount,
                    :fee,
                    :qr_hash,
                    :qr_expiry
                )
            """),
            {
                "actor_id": current_user_id,
                "branch_id": current_branch_id,
                "customer_id": data.customer_id,
                "beneficiary_id": data.beneficiary_id,
                "currency_id": data.currency_id,
                "amount": Decimal(data.amount),
                "fee": Decimal(data.fee_amount),
                "qr_hash": qr_hash,
                "qr_expiry": qr_expiry,
            },
        ).scalar_one()

        # Update transfer_details with receiving branch
        updated = db.execute(
            text("""
                UPDATE public.transfer_details
                SET receiving_branch_id = :receiving_branch_id
                WHERE transaction_id = :transaction_id
            """),
            {
                "receiving_branch_id": receiving_branch_id,
                "transaction_id": transaction_id,
            },
        )
        if updated.rowcount != 1:
            raise RuntimeError("Transfer creation did not produce exactly one transfer detail")

        # Prepare successful response body
        encrypted_qr = _encrypt_qr_token(raw_qr_token)
        response_body = {
            "transaction_id": transaction_id,
            "qr_token": encrypted_qr,  # Stored encrypted
            "already_processed": False,
        }

        # Store idempotency record with full response within the SAME transaction
        if idempotency_key is not None:
            _store_idempotency_record(
                db=db,
                idempotency_key=idempotency_key,
                operation_type="create_transfer",
                user_id=current_user_id,
                resource_id=transaction_id,
                request_data=request_data,
                response_status=201,
                response_body=response_body,
            )

        # Single commit for both financial transaction and idempotency record
        db.commit()

        # Return response with plaintext raw_qr_token to the user for the first success
        return {
            "transaction_id": transaction_id,
            "qr_token": raw_qr_token,
            "already_processed": False,
        }

    except (IdempotencyConflict, BranchUnavailable, TransferAlreadyProcessed):
        db.rollback()
        raise
    except Exception:
        # Full rollback on any failure prior to commit. No success or 500 record kept.
        db.rollback()
        raise


def find_transfer_by_reference(
    db: Session, reference: str, viewer_user_id: int
) -> int | None:
    """The transaction ID. The signed-in [viewer_user_id] may be of any branch."""
    return _find_transfer(db, viewer_user_id, reference=reference)


def find_transfer_by_qr(
    db: Session, raw_qr_token: str, viewer_user_id: int
) -> int | None:
    """The same for the QR code of a transfer."""
    qr_hash = hashlib.sha256(raw_qr_token.encode("utf-8")).hexdigest()
    return _find_transfer(db, viewer_user_id, qr_hash=qr_hash)


def _find_transfer(
    db: Session,
    viewer_user_id: int,
    reference: str | None = None,
    qr_hash: str | None = None,
) -> int | None:
    act_as(db, viewer_user_id)
    return db.scalar(
        text("SELECT public.finex_api_find_transfer(:reference, :qr_hash)"),
        {"reference": reference, "qr_hash": qr_hash},
    )


def has_cancellations(db: Session) -> bool:
    """False for a database without the migration e6c4a9d1b735."""
    return db.scalar(text("SELECT to_regclass('public.transaction_cancellations') IS NOT NULL"))


_CANCELLATION = """
        CASE WHEN viewer.branch_id = t.branch_id THEN k.reason END AS cancel_reason,
        coalesce(viewer.branch_id = t.branch_id AND d.payout_status = 'pending' AND (
            viewer.role = 'manager' AND t.transaction_status IN ('pending', 'approved')
                AND (t.user_id = viewer.user_id OR a.approval_status IS DISTINCT FROM 'pending')
            OR t.user_id = viewer.user_id AND viewer.can_issue_transfers
                AND t.transaction_status = 'pending'), false) AS can_cancel,
"""
_CANCELLATION_JOINS = """
    LEFT JOIN public.users viewer ON viewer.user_id = :viewer_user_id AND viewer.is_active
    LEFT JOIN public.transaction_cancellations k ON k.transaction_id = t.transaction_id
"""


def _transfer_view_sql(db: Session, *, conditions: str, limit: str = "", search: str = ""):
    known = has_cancellations(db)
    return text(TRANSFER_VIEW_SQL.format(
        conditions=conditions,
        limit=limit,
        search=search,
        cancellation=_CANCELLATION if known else "",
        cancellation_joins=_CANCELLATION_JOINS if known else "",
    ))


# The people of a transfer come from finex_api_transfer_parties() alone: from the snapshot
# once the transfer was collected, never from the beneficiary's record of today. It decides
# from the proven actor who may see them; for everyone else the columns are null.
TRANSFER_VIEW_SQL = """
    WITH page AS MATERIALIZED (
        SELECT t.transaction_id
        FROM public.transactions t
        JOIN public.transfer_details d ON d.transaction_id = t.transaction_id
        WHERE t.transaction_category = 'transfer' {conditions}
        ORDER BY t.transaction_id DESC {limit}
    )
    SELECT
        t.transaction_id,
        t.transfer_reference,
        t.transaction_type,
        t.transaction_status,
        d.payout_status,
        t.amount,
        d.fee_amount,
        t.from_currency_id AS currency_id,
        cur.currency_code,
        p.beneficiary_data,
        p.sender_name,
        p.beneficiary_name,
        p.beneficiary_phone,
        p.beneficiary_city,
        p.beneficiary_document_type,
        p.beneficiary_document_last4,
        d.sending_branch_id,
        sb.branch_name AS sending_branch_name,
        d.receiving_branch_id,
        rb.branch_name AS receiving_branch_name,
        t.created_at,
        d.paid_at,
        a.approval_status,
        t.amount_usd,
        requester.full_name AS requested_by_name,
        a.requested_at,
        reviewer.full_name AS reviewed_by_name,
        a.reviewed_at,
        a.review_notes,
        {cancellation}
        -- Encrypted; _transfer_view() opens it. It finds no more than the number above.
        (SELECT r.response_body ->> 'qr_token' FROM public.idempotency_records r
         WHERE r.operation_type = 'create_transfer' AND r.resource_id = t.transaction_id
         LIMIT 1) AS qr_token,
        -- An account that was disabled just after its operation committed must still get
        -- the result; the function would refuse it, as if nothing had happened.
        CASE WHEN EXISTS (
            SELECT 1 FROM public.users u WHERE u.user_id = :viewer_user_id AND u.is_active
        ) THEN ARRAY(
            SELECT x.cashbox_id
            FROM public.finex_api_list_cashboxes(:viewer_user_id, false) x
            WHERE x.currency_id = t.from_currency_id
        ) ELSE CAST('{{}}' AS integer[]) END AS cashbox_ids
    FROM page
    JOIN public.transactions t ON t.transaction_id = page.transaction_id
    JOIN public.transfer_details d ON d.transaction_id = t.transaction_id
    LEFT JOIN public.finex_api_transfer_parties(
        ARRAY(SELECT page.transaction_id FROM page)
    ) p ON p.transaction_id = t.transaction_id
    JOIN public.currencies cur ON cur.currency_id = t.from_currency_id
    JOIN public.branches sb ON sb.branch_id = d.sending_branch_id
    LEFT JOIN public.branches rb ON rb.branch_id = d.receiving_branch_id
    LEFT JOIN public.approvals a ON a.transaction_id = t.transaction_id
    LEFT JOIN public.users requester ON requester.user_id = a.requested_by
    LEFT JOIN public.users reviewer ON reviewer.user_id = a.reviewed_by
    LEFT JOIN public.customers c
        ON c.customer_id = t.customer_id AND c.branch_id = :viewer_branch_id
    LEFT JOIN public.beneficiaries b
        ON b.beneficiary_id = t.beneficiary_id AND b.customer_id = c.customer_id
    {cancellation_joins}
    WHERE true {search}
    ORDER BY t.transaction_id DESC
    LIMIT :limit
"""


def get_transfer_view(
    db: Session,
    transaction_id: int,
    viewer_user_id: int,
) -> dict:
    """[viewer_user_id] must be the signed-in user."""
    act_as(db, viewer_user_id)
    row = db.execute(
        _transfer_view_sql(db, conditions="AND t.transaction_id = :transaction_id"),
        {
            "transaction_id": transaction_id,
            "viewer_user_id": viewer_user_id,
            "viewer_branch_id": None,
            "limit": 1,
        },
    ).mappings().one()
    return _transfer_view(row)


def list_branch_transfers(
    db: Session,
    viewer_branch_id: int,
    viewer_user_id: int,
    *,
    search: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    transaction_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    """Newest transfers that the branch sent, should receive or paid out."""
    conditions = """
        AND :viewer_branch_id IN
            (d.sending_branch_id, d.receiving_branch_id, d.payout_branch_id)
    """
    params = {
        "viewer_branch_id": viewer_branch_id,
        "viewer_user_id": viewer_user_id,
        "limit": limit,
    }
    # A name matches only for those who may see it: a hit would reveal it. The English names
    # are those of the viewer's own customers.
    searched = ""
    if search and search.strip():
        searched = """
            AND position(lower(:search) IN lower(concat_ws(' ',
                t.transfer_reference, p.sender_name, p.beneficiary_name,
                c.full_name_en, b.full_name_en))) > 0
        """
        params["search"] = search.strip()
    if created_from is not None:
        conditions += " AND t.created_at >= :created_from"
        params["created_from"] = created_from
    if created_to is not None:
        conditions += " AND t.created_at < :created_to"
        params["created_to"] = created_to
    if transaction_id is not None:
        conditions += " AND t.transaction_id = :transaction_id"
        params["transaction_id"] = transaction_id
    act_as(db, viewer_user_id)
    rows = db.execute(
        _transfer_view_sql(
            db,
            conditions=conditions,
            limit="" if searched else "LIMIT :limit",
            search=searched,
        ),
        params,
    ).mappings()
    return [_transfer_view(row) for row in rows]


def count_issued_today(db: Session, actor: User) -> int:
    """Of the branch for its manager, else of the actor. Days begin at midnight in Hebron. A rejected or
    cancelled transfer does not count."""
    act_as(db, actor.user_id)
    return db.scalar(text("""
        SELECT count(*) FROM public.transactions
        WHERE CASE WHEN :manager THEN branch_id = :branch_id ELSE user_id = :user_id END
          AND transaction_type = 'outgoing_transfer'
          AND transaction_status NOT IN ('rejected', 'cancelled')
          AND created_at >= date_trunc('day', now() AT TIME ZONE 'Asia/Hebron')
                            AT TIME ZONE 'Asia/Hebron'
    """), {"user_id": actor.user_id, "branch_id": actor.branch_id,
           "manager": actor.role == "manager"})


def list_transfer_approvals(
    db: Session,
    *,
    actor: User,
    status: str | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    """Newest large transfers of the branch for its manager, else the actor's own."""
    params = {
        "viewer_branch_id": actor.branch_id,
        "viewer_user_id": actor.user_id,
        "manager": actor.role == "manager",
        "status": status,
        "before_id": before_id,
        "limit": limit,
    }
    act_as(db, actor.user_id)
    rows = db.execute(
        _transfer_view_sql(
            db,
            conditions="""
                AND t.branch_id = :viewer_branch_id
                AND (:manager OR t.user_id = :viewer_user_id)
                AND (CAST(:before_id AS integer) IS NULL OR t.transaction_id < :before_id)
                AND EXISTS (
                    SELECT 1 FROM public.approvals x
                    WHERE x.transaction_id = t.transaction_id
                      AND (CAST(:status AS text) IS NULL OR x.approval_status = :status))
            """,
            limit="LIMIT :limit",
        ),
        params,
    ).mappings()
    return [_transfer_view(row) for row in rows]


def decide_transfer(
    db: Session, *, actor: User, transaction_id: int, approve: bool, reason: str | None
) -> dict:
    """Migration b4e8d1c7f935 checks who may decide, and that it happens once. Since
    e5b3c8d7f261 an approval also collects the transfer for the employee."""
    actor_id = actor.user_id    # a retry starts with an empty session

    def operation() -> None:
        act_as(db, actor_id)
        db.execute(
            text("SELECT public.finex_api_decide_transfer(:id, :approve, :reason)"),
            {"id": transaction_id, "approve": approve, "reason": reason},
        )
        db.commit()

    try:
        run_with_deadlock_retry(db, operation)
    except Exception:
        db.rollback()
        raise
    return get_transfer_view(db, transaction_id, actor_id)


def cancel_transfer(
    db: Session, *, actor_id: int, transaction_id: int, reason: str
) -> dict:
    """Migration e6c4a9d1b735 has the rules. Repeating the same request changes nothing."""
    cancel_transaction(db, "transfer", actor_id, transaction_id, reason)
    return get_transfer_view(db, transaction_id, actor_id)


def cancel_transaction(
    db: Session, kind: str, actor_id: int, transaction_id: int, reason: str
) -> None:
    """[kind]: transfer or exchange."""
    def operation() -> None:
        act_as(db, actor_id)
        db.execute(
            text(f"SELECT public.finex_api_cancel_{kind}(:actor, :id, :reason)"),
            {"actor": actor_id, "id": transaction_id, "reason": reason},
        )
        db.commit()

    try:
        run_with_deadlock_retry(db, operation)
    except Exception:
        db.rollback()
        raise


_FEE_RULE = """
    SELECT f.fee_type, f.fee_value
    FROM public.transfer_fee_rules f
    JOIN public.users u ON u.branch_id = f.branch_id
    WHERE u.user_id = :user_id AND f.currency_id = c.currency_id
    ORDER BY f.rule_id DESC LIMIT 1
"""
# A database without the migration c8f5a2e6d149: every fee is entered.
_NO_FEE_RULE = "SELECT NULL::text AS fee_type, NULL::numeric AS fee_value"


def list_transfer_currencies(db: Session, user_id: int) -> list[dict]:
    """Available: the user's branch has a rate in force for the currency."""
    act_as(db, user_id)
    has_rules = db.scalar(text("SELECT to_regclass('public.transfer_fee_rules') IS NOT NULL"))
    rows = db.execute(
        text(f"""
            SELECT c.currency_id, c.currency_code, c.enabled AS available,
                   nullif(r.fee_type, 'manual') AS fee_type, r.fee_value
            FROM public.finex_api_branch_currencies(:user_id)
                WITH ORDINALITY c (currency_id, currency_code, is_active, enabled, place)
            LEFT JOIN LATERAL ({_FEE_RULE if has_rules else _NO_FEE_RULE}) r ON true
            WHERE c.is_active ORDER BY c.place
        """),
        {"user_id": user_id},
    ).mappings()
    return [dict(row) for row in rows]


def set_transfer_fee(
    db: Session, *, actor: User, currency_id: int, fee_type: str, fee_value: Decimal | None
) -> list[dict]:
    """For the transfers that the actor's branch issues from now on."""
    actor_id = actor.user_id
    try:
        act_as(db, actor_id)
        db.execute(
            text("SELECT public.finex_api_set_transfer_fee(:currency, :type, :value)"),
            {"currency": currency_id, "type": fee_type, "value": fee_value},
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return list_transfer_currencies(db, actor_id)


def collect_transfer(
    db: Session,
    transaction_id: int,
    cashbox_id: int,
    current_user_id: int,
    idempotency_key: UUID | None = None,
) -> int:
    """
    Collect an outgoing transfer with full idempotency support.
    
    Idempotency flow:
    1. Acquire advisory lock on idempotency_key
    2. Check idempotency_records for existing 'collect_transfer' record
    3. If exists and request matches -> return stored journal_entry_id
    4. Execute collection via DB function (atomic with accounting)
    5. Store idempotency record with response
    6. Commit
    """
    request_data = {
        "operation": "collect_transfer",
        "actor_id": current_user_id,
        "transaction_id": transaction_id,
        "cashbox_id": cashbox_id,
    }

    try:
        if idempotency_key is not None:
            _acquire_idempotency_lock(db, idempotency_key)

            existing = _check_idempotency_record(db, idempotency_key)
            if existing:
                _validate_idempotency_record(existing, request_data, current_user_id, "collect_transfer")
                
                if existing["completed_at"] is not None and existing["response_body"]:
                    # Return stored journal_entry_id - NO re-execution
                    stored = existing["response_body"]
                    return stored["journal_entry_id"]
                elif existing["response_status"] is not None:
                    raise TransferAlreadyProcessed(
                        "Previous collect request with this idempotency key did not complete successfully",
                        existing["response_body"],
                    )

        # Execute collection via DB function (handles accounting atomically), which
        # demands this proof
        act_as(db, current_user_id)
        journal_entry_id = db.execute(
            text("""
                SELECT public.finex_api_collect_transfer(
                    :actor_id,
                    :transaction_id,
                    :cashbox_id
                )
            """),
            {
                "actor_id": current_user_id,
                "transaction_id": transaction_id,
                "cashbox_id": cashbox_id,
            },
        ).scalar_one()

        response_body = {"journal_entry_id": journal_entry_id}

        if idempotency_key is not None:
            _store_idempotency_record(
                db=db,
                idempotency_key=idempotency_key,
                operation_type="collect_transfer",
                user_id=current_user_id,
                resource_id=transaction_id,
                request_data=request_data,
                response_status=200,
                response_body=response_body,
            )

        # Single commit for both financial transaction and idempotency record
        db.commit()

        return journal_entry_id

    except (IdempotencyConflict, TransferAlreadyProcessed):
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def payout_transfer(
    db: Session,
    transaction_id: int,
    cashbox_id: int,
    current_user_id: int,
    idempotency_key: UUID | None = None,
) -> int:
    """
    Pay out an incoming transfer with full idempotency support.
    
    Idempotency flow:
    1. Acquire advisory lock on idempotency_key
    2. Check idempotency_records for existing 'payout_transfer' record
    3. If exists and request matches -> return stored journal_entry_id
    4. Execute payout via DB function (atomic with accounting)
    5. Store idempotency record with response
    6. Commit
    """
    request_data = {
        "operation": "payout_transfer",
        "actor_id": current_user_id,
        "transaction_id": transaction_id,
        "cashbox_id": cashbox_id,
    }

    try:
        if idempotency_key is not None:
            _acquire_idempotency_lock(db, idempotency_key)

            existing = _check_idempotency_record(db, idempotency_key)
            if existing:
                _validate_idempotency_record(existing, request_data, current_user_id, "payout_transfer")
                
                if existing["completed_at"] is not None and existing["response_body"]:
                    # Return stored journal_entry_id - NO re-execution
                    stored = existing["response_body"]
                    return stored["journal_entry_id"]
                elif existing["response_status"] is not None:
                    raise TransferAlreadyProcessed(
                        "Previous payout request with this idempotency key did not complete successfully",
                        existing["response_body"],
                    )

        # The function demands this proof, and at another branch than the receiving one
        # an approved authorization, which the payout uses up.
        act_as(db, current_user_id)
        # Execute payout via DB function (handles accounting atomically)
        journal_entry_id = db.execute(
            text("""
                SELECT public.finex_api_payout_transfer(
                    :actor_id,
                    :transaction_id,
                    :cashbox_id
                )
            """),
            {
                "actor_id": current_user_id,
                "transaction_id": transaction_id,
                "cashbox_id": cashbox_id,
            },
        ).scalar_one()

        response_body = {"journal_entry_id": journal_entry_id}

        if idempotency_key is not None:
            _store_idempotency_record(
                db=db,
                idempotency_key=idempotency_key,
                operation_type="payout_transfer",
                user_id=current_user_id,
                resource_id=transaction_id,
                request_data=request_data,
                response_status=200,
                response_body=response_body,
            )

        # Single commit for both financial transaction and idempotency record
        db.commit()

        return journal_entry_id

    except (IdempotencyConflict, TransferAlreadyProcessed):
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
