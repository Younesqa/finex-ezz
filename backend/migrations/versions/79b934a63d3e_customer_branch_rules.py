"""Customers belong to one branch; a collected transfer keeps its own beneficiary data

Customers
- every customer has a branch, and an identity document is unique within that branch only;
- a transaction names a customer of its own branch and a beneficiary of that customer;
- finex_create_transfer_mc() takes an active customer of the sending branch, and
  finex_api_create_exchange() no longer lets a manager use customers of other branches.

transfer_beneficiary_snapshots
- one row per collected transfer, written by a trigger inside the collection. A failed
  collection leaves none and a second one is impossible (primary key);
- no UPDATE, DELETE or TRUNCATE, for the owner either, and an INSERT only by the trigger.
  The API account has no privilege on it: finex_api_transfer_parties() shows it names and
  the last digits of the document, for the branches that may see them;
- once a transfer was collected, its customer, beneficiary, amounts, currencies and
  branches are final, and it cannot be paid without its snapshot.

Which edit reaches the snapshot
  Edits lock the customer, then the beneficiary, and hold both until they commit. The
  capture takes FOR SHARE locks on the same rows in the same order and reads the values
  that it locked. That lock on the beneficiary (for the sender's name: on the customer) is
  the point that decides. An edit that has it first is waited for and captured whole; an
  edit that comes later waits for the collection and changes the customer's record only.

Lock order: branches, users, the transaction, its transfer_details, the customer, the
beneficiary, the cashboxes. Nothing that holds a customer FOR UPDATE waits for a cashbox.

Existing data
- The preflight changes nothing and names the transactions that need attention.
- Transfers collected but not yet paid get a snapshot with origin 'migration'. It is refused
  if the audit log has an edit of that customer or a beneficiary since the collection: the
  log neither names the beneficiary nor keeps whole document numbers, so the values of that
  day cannot be restored. Changes made with SQL, past the API, are in no log.
- Transfers already paid get none: nobody recorded what was shown at the time.

Downgrade is refused once the rules hold data that the previous version cannot: a snapshot
taken at a collection, one that differs from the current records, or one identity in two
branches.

Revision ID: 79b934a63d3e
Revises: e9a3c5f7d182
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text


revision: str = "79b934a63d3e"
down_revision: Union[str, Sequence[str], None] = "e9a3c5f7d182"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


LOCK = """
    SET LOCAL lock_timeout = '15s';
    LOCK TABLE public.customers, public.beneficiaries, public.transactions,
               public.transfer_details IN ACCESS EXCLUSIVE MODE;
"""

# An edit that began before the collection may have committed after it; its event carries
# the time at which it began.
PREFLIGHT = """
    DO $do$
    DECLARE
        r record;
    BEGIN
        FOR r IN
            WITH collected AS (
                SELECT t.transaction_id, t.customer_id, t.beneficiary_id, e.created_at
                FROM public.transactions t
                JOIN public.transfer_details d USING (transaction_id)
                LEFT JOIN public.journal_entries e
                    ON e.entry_number = 'FINEX-TRANSFER-COLLECT-' || t.transaction_id
                WHERE t.transaction_type = 'outgoing_transfer'
                  AND t.transaction_category = 'transfer'
                  AND t.transaction_status = 'approved' AND d.payout_status = 'pending'
            ), problems (what, id) AS (
                SELECT 'customers without a branch (customer_id); assign their branch',
                       customer_id
                FROM public.customers WHERE branch_id IS NULL
                UNION ALL
                SELECT 'transactions of another branch than their customer (transaction_id)',
                       t.transaction_id
                FROM public.transactions t JOIN public.customers c USING (customer_id)
                WHERE c.branch_id <> t.branch_id
                UNION ALL
                SELECT 'transactions whose beneficiary is not one of their customer'
                       ' (transaction_id)', t.transaction_id
                FROM public.transactions t JOIN public.beneficiaries b USING (beneficiary_id)
                WHERE b.customer_id IS DISTINCT FROM t.customer_id
                UNION ALL
                SELECT 'collected transfers without a sender, a beneficiary or a collection'
                       ' entry (transaction_id)', transaction_id
                FROM collected
                WHERE customer_id IS NULL OR beneficiary_id IS NULL OR created_at IS NULL
                UNION ALL
                SELECT 'collected transfers whose sender or beneficiaries were edited since'
                       ' the collection, so that the original values are unknown'
                       ' (transaction_id); pay them out before the upgrade', transaction_id
                FROM collected c
                WHERE EXISTS (
                    SELECT 1 FROM public.customer_audit_events e
                    WHERE e.customer_id = c.customer_id
                      AND e.created_at >= c.created_at - interval '5 minutes'
                      AND (e.event_type = 'beneficiary_updated' AND e.changes::jsonb ?|
                               ARRAY['full_name_ar', 'full_name_en', 'phone', 'city',
                                     'document_type', 'document_number']
                           OR e.event_type = 'customer_updated' AND e.changes::jsonb ?|
                               ARRAY['full_name_ar', 'full_name_en']))
            )
            SELECT what, count(*) AS n,
                   array_to_string((array_agg(id ORDER BY id))[1:20], ', ') AS ids
            FROM problems GROUP BY what ORDER BY what
        LOOP
            RAISE EXCEPTION 'upgrade refused: % %: %', r.n, r.what, r.ids;
        END LOOP;
    END $do$
"""

CONSTRAINTS = """
    ALTER TABLE public.customers
        ALTER COLUMN branch_id SET NOT NULL,
        ADD CONSTRAINT uq_customers_id_branch UNIQUE (customer_id, branch_id);
    ALTER TABLE public.beneficiaries
        ADD CONSTRAINT uq_beneficiaries_id_customer UNIQUE (beneficiary_id, customer_id);
    ALTER TABLE public.transactions
        ADD CONSTRAINT fk_transaction_customer_branch FOREIGN KEY (customer_id, branch_id)
            REFERENCES public.customers (customer_id, branch_id),
        ADD CONSTRAINT fk_transaction_beneficiary_customer
            FOREIGN KEY (beneficiary_id, customer_id)
            REFERENCES public.beneficiaries (beneficiary_id, customer_id),
        ADD CONSTRAINT chk_transaction_beneficiary_customer
            CHECK (beneficiary_id IS NULL OR customer_id IS NOT NULL);
"""


def _identity_index(name: str, columns: str) -> str:
    return f"""
        CREATE UNIQUE INDEX {name} ON public.customers
            ({columns} document_type, upper(TRIM(BOTH FROM document_number)))
        WHERE document_type IS NOT NULL AND document_number IS NOT NULL
          AND TRIM(BOTH FROM document_number) <> ''
    """


SNAPSHOTS = """
    CREATE TABLE public.transfer_beneficiary_snapshots (
        transaction_id integer PRIMARY KEY
            REFERENCES public.transactions (transaction_id) ON DELETE RESTRICT,
        sender_name varchar(200) NOT NULL,
        beneficiary_name varchar(200) NOT NULL,
        beneficiary_phone varchar(30),
        beneficiary_city varchar(100),
        document_type varchar(50),
        document_number varchar(50),
        origin varchar(16) NOT NULL
            CONSTRAINT chk_snapshot_origin CHECK (origin IN ('collection', 'migration')),
        captured_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
"""

BACKFILL = """
    INSERT INTO public.transfer_beneficiary_snapshots
        (transaction_id, sender_name, beneficiary_name, beneficiary_phone, beneficiary_city,
         document_type, document_number, origin)
    SELECT t.transaction_id, coalesce(c.full_name_ar, c.full_name_en),
           coalesce(b.full_name_ar, b.full_name_en), b.phone, b.city,
           b.document_type, b.document_number, 'migration'
    FROM public.transactions t
    JOIN public.transfer_details d USING (transaction_id)
    JOIN public.customers c ON c.customer_id = t.customer_id
    JOIN public.beneficiaries b ON b.beneficiary_id = t.beneficiary_id
    WHERE t.transaction_type = 'outgoing_transfer' AND t.transaction_category = 'transfer'
      AND t.transaction_status = 'approved' AND d.payout_status = 'pending'
"""

# The statement UPDATE ... SET transaction_status = 'approved' runs this before the cashbox
# is touched, in the transaction that holds the transfer FOR UPDATE.
CAPTURE = """
    CREATE FUNCTION finex_private.capture_transfer_beneficiary() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_sender text;
        b public.beneficiaries;
    BEGIN
        IF TG_OP = 'UPDATE' AND OLD.transaction_status = 'approved' THEN
            RETURN NULL;
        END IF;
        -- The same rows in the same order as an edit. Each SELECT returns the version that
        -- it locked, so an edit is seen as a whole or not at all. The second lock is the
        -- point at which it is settled what the beneficiary of this transfer is.
        SELECT coalesce(full_name_ar, full_name_en) INTO v_sender
        FROM public.customers WHERE customer_id = NEW.customer_id FOR SHARE;
        SELECT * INTO b FROM public.beneficiaries
        WHERE beneficiary_id = NEW.beneficiary_id AND customer_id = NEW.customer_id
        FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'A transfer needs a beneficiary of its sender';
        END IF;
        INSERT INTO public.transfer_beneficiary_snapshots
            (transaction_id, sender_name, beneficiary_name, beneficiary_phone,
             beneficiary_city, document_type, document_number, origin)
        VALUES (NEW.transaction_id, v_sender, coalesce(b.full_name_ar, b.full_name_en),
                b.phone, b.city, b.document_type, b.document_number, 'collection');
        RETURN NULL;
    END;
    $function$
"""

PROTECT_SNAPSHOT = """
    CREATE FUNCTION finex_private.protect_transfer_snapshot() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        -- Depth 1 is a statement of a client; the capture inserts from its own trigger.
        IF TG_OP = 'INSERT' AND pg_trigger_depth() > 1 THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'The beneficiary data of a collected transfer is final'
            USING ERRCODE = '42501';
    END;
    $function$
"""

# transaction_status alone is not enough: a transfer set back to pending stays collected.
PROTECT_TRANSFER = """
    CREATE FUNCTION finex_private.protect_collected_transfer() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        IF EXISTS (SELECT 1 FROM public.transactions
                   WHERE transaction_id = OLD.transaction_id
                     AND transaction_status IN ('approved', 'completed'))
           OR EXISTS (SELECT 1 FROM public.transfer_beneficiary_snapshots
                      WHERE transaction_id = OLD.transaction_id) THEN
            RAISE EXCEPTION 'The parties, amounts and branches of a collected transfer are final'
                USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END;
    $function$
"""

REQUIRE_SNAPSHOT = """
    CREATE FUNCTION finex_private.require_transfer_snapshot() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM public.transfer_beneficiary_snapshots
                       WHERE transaction_id = NEW.transaction_id) THEN
            RAISE EXCEPTION 'beneficiary_snapshot_missing' USING ERRCODE = 'FX409';
        END IF;
        RETURN NEW;
    END;
    $function$
"""


def _differs(*columns: str) -> str:
    old, new = (", ".join(f"{side}.{c}" for c in columns) for side in ("OLD", "NEW"))
    return f"ROW({old}) IS DISTINCT FROM ROW({new})"


TRANSFER = "{}.transaction_type = 'outgoing_transfer' AND {}.transaction_category = 'transfer'"
TRIGGERS = (
    f"""CREATE TRIGGER trg_capture_transfer_beneficiary
        AFTER INSERT OR UPDATE OF transaction_status ON public.transactions
        FOR EACH ROW WHEN ({TRANSFER.format("NEW", "NEW")}
                           AND NEW.transaction_status = 'approved')
        EXECUTE FUNCTION finex_private.capture_transfer_beneficiary()""",
    f"""CREATE TRIGGER trg_protect_collected_transfer BEFORE UPDATE ON public.transactions
        FOR EACH ROW WHEN (OLD.transaction_type = 'outgoing_transfer' AND {_differs(
            "branch_id", "customer_id", "beneficiary_id", "transaction_type",
            "transaction_category", "from_currency_id", "to_currency_id", "amount")})
        EXECUTE FUNCTION finex_private.protect_collected_transfer()""",
    f"""CREATE TRIGGER trg_protect_collected_transfer BEFORE UPDATE ON public.transfer_details
        FOR EACH ROW WHEN ({_differs("sending_branch_id", "fee_amount", "fee_currency_id")})
        EXECUTE FUNCTION finex_private.protect_collected_transfer()""",
    """CREATE TRIGGER trg_require_transfer_snapshot BEFORE UPDATE ON public.transfer_details
        FOR EACH ROW WHEN (NEW.payout_status = 'paid' AND OLD.payout_status <> 'paid')
        EXECUTE FUNCTION finex_private.require_transfer_snapshot()""",
    """CREATE TRIGGER trg_protect_transfer_snapshot
        BEFORE INSERT OR UPDATE OR DELETE ON public.transfer_beneficiary_snapshots
        FOR EACH ROW EXECUTE FUNCTION finex_private.protect_transfer_snapshot()""",
    """CREATE TRIGGER trg_keep_transfer_snapshots
        BEFORE TRUNCATE ON public.transfer_beneficiary_snapshots
        FOR EACH STATEMENT EXECUTE FUNCTION finex_private.protect_transfer_snapshot()""",
    # Also with session_replication_role = replica.
    """ALTER TABLE public.transfer_beneficiary_snapshots
        ENABLE ALWAYS TRIGGER trg_protect_transfer_snapshot,
        ENABLE ALWAYS TRIGGER trg_keep_transfer_snapshots""",
)

# No row for a caller without a proof, and none for a branch that may not see the names:
# - the sending branch sees its own customer: the snapshot, or the current record before the
#   collection ('live') and for transfers paid before this revision ('not_recorded');
# - the receiving branch sees the snapshot, so nothing before the collection;
# - any other branch sees it while it holds an approved, unused authorization to pay.
PARTIES = """
    CREATE FUNCTION public.finex_api_transfer_parties(p_transaction_ids integer[])
    RETURNS TABLE (
        transaction_id integer, beneficiary_data text, sender_name text,
        beneficiary_name text, beneficiary_phone text, beneficiary_city text,
        beneficiary_document_type text, beneficiary_document_last4 text)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    #variable_conflict use_column
    DECLARE
        v_branch integer;
    BEGIN
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = public.finex_verified_actor() AND u.is_active;
        RETURN QUERY
        SELECT t.transaction_id,
               CASE WHEN s.transaction_id IS NOT NULL THEN 'snapshot'
                    WHEN t.transaction_status IN ('approved', 'completed') THEN 'not_recorded'
                    ELSE 'live' END,
               p.sender_name::text, p.beneficiary_name::text, p.phone::text, p.city::text,
               p.document_type::text,
               -- Never the whole number, however short it is.
               nullif(right(p.document_number, least(4, length(p.document_number) - 1)), '')
        FROM public.transactions t
        JOIN public.transfer_details d ON d.transaction_id = t.transaction_id
        LEFT JOIN public.transfer_beneficiary_snapshots s
            ON s.transaction_id = t.transaction_id
        LEFT JOIN public.customers c ON c.customer_id = t.customer_id
        LEFT JOIN public.beneficiaries b ON b.beneficiary_id = t.beneficiary_id
        CROSS JOIN LATERAL (
            SELECT s.sender_name, s.beneficiary_name, s.beneficiary_phone AS phone,
                   s.beneficiary_city AS city, s.document_type, s.document_number
            WHERE s.transaction_id IS NOT NULL
            UNION ALL
            SELECT coalesce(c.full_name_ar, c.full_name_en),
                   coalesce(b.full_name_ar, b.full_name_en),
                   b.phone, b.city, b.document_type, b.document_number
            WHERE s.transaction_id IS NULL) p
        WHERE t.transaction_id = ANY (p_transaction_ids)
          AND t.transaction_category = 'transfer'
          AND (d.sending_branch_id = v_branch
               OR s.transaction_id IS NOT NULL AND (
                   d.receiving_branch_id = v_branch
                   OR t.transaction_status = 'approved' AND d.payout_status = 'pending'
                      AND EXISTS (
                          SELECT 1 FROM public.payout_authorizations a
                          WHERE a.transaction_id = t.transaction_id
                            AND a.payout_branch_id = v_branch
                            AND a.receiving_branch_id = d.receiving_branch_id
                            AND finex_private.payout_authorization_state(a) = 'approved')));
    END;
    $function$
"""

DOWNGRADE_CHECK = """
    DO $do$
    DECLARE
        v_snapshots bigint;
        v_identities bigint;
    BEGIN
        SELECT count(*) INTO v_snapshots
        FROM public.transfer_beneficiary_snapshots s
        JOIN public.transactions t USING (transaction_id)
        LEFT JOIN public.customers c ON c.customer_id = t.customer_id
        LEFT JOIN public.beneficiaries b ON b.beneficiary_id = t.beneficiary_id
        WHERE s.origin = 'collection'
           OR ROW(s.sender_name, s.beneficiary_name, s.beneficiary_phone, s.beneficiary_city,
                  s.document_type, s.document_number)
              IS DISTINCT FROM
              ROW(coalesce(c.full_name_ar, c.full_name_en),
                  coalesce(b.full_name_ar, b.full_name_en), b.phone, b.city,
                  b.document_type, b.document_number);
        IF v_snapshots > 0 THEN
            RAISE EXCEPTION 'downgrade refused: it would delete the beneficiary data of %'
                ' collected transfers', v_snapshots;
        END IF;
        SELECT count(*) INTO v_identities FROM (
            SELECT 1 FROM public.customers
            WHERE document_type IS NOT NULL AND TRIM(BOTH FROM document_number) <> ''
            GROUP BY document_type, upper(TRIM(BOTH FROM document_number))
            HAVING count(*) > 1) x;
        IF v_identities > 0 THEN
            RAISE EXCEPTION 'downgrade refused: % identities are registered in several branches',
                v_identities;
        END IF;
    END $do$
"""

# (function, text of revision e9a3c5f7d182, text of this revision)
PATCHES = (
    (
        "public.finex_create_transfer_mc(integer, integer, integer, integer, integer,"
        " numeric, numeric, character varying, timestamp with time zone)",
        """ IF NOT EXISTS (SELECT 1 FROM public.customers WHERE customer_id=p_customer)
 OR NOT EXISTS (SELECT 1 FROM public.beneficiaries WHERE beneficiary_id=p_beneficiary AND customer_id=p_customer)
 THEN RAISE EXCEPTION 'Invalid sender or beneficiary'; END IF;
""",
        """ -- One answer for a customer who is missing, inactive or of another branch.
 PERFORM 1 FROM public.customers
 WHERE customer_id=p_customer AND branch_id=p_branch AND is_active FOR SHARE;
 IF FOUND THEN
  PERFORM 1 FROM public.beneficiaries
  WHERE beneficiary_id=p_beneficiary AND customer_id=p_customer FOR SHARE;
 END IF;
 IF NOT FOUND THEN RAISE EXCEPTION 'customer_not_found' USING ERRCODE='FX409'; END IF;
""",
    ),
    (
        "public.finex_api_create_exchange(text, text, integer, integer, numeric, numeric,"
        " numeric, integer, text)",
        "AND (v_actor.role = 'manager' OR branch_id = v_actor.branch_id)",
        "AND branch_id = v_actor.branch_id",
    ),
)


def _patch(signature: str, old: str, new: str) -> None:
    """Replace one passage. The rest, the owner and the privileges stay as they are."""
    connection = op.get_bind()
    source = connection.scalar(
        text("SELECT pg_get_functiondef(CAST(:f AS regprocedure))"), {"f": signature}
    ).replace("\r\n", "\n")
    if source.count(old) != 1:
        raise RuntimeError(f"{signature} is not the version that this migration expects")
    connection.exec_driver_sql(source.replace(old, new).replace("%", "%%"))


def upgrade() -> None:
    op.execute(LOCK)
    op.execute(PREFLIGHT)
    op.execute(CONSTRAINTS)
    op.execute(_identity_index("uq_customers_branch_document_identity", "branch_id,"))
    op.execute("DROP INDEX public.uq_customers_document_identity")
    op.execute(SNAPSHOTS)
    op.execute(BACKFILL)
    for statement in (CAPTURE, PROTECT_SNAPSHOT, PROTECT_TRANSFER, REQUIRE_SNAPSHOT,
                      *TRIGGERS, PARTIES):
        op.execute(statement)
    for signature, old, new in PATCHES:
        _patch(signature, old, new)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    op.execute("REVOKE ALL ON public.transfer_beneficiary_snapshots FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION public.finex_api_transfer_parties(integer[]) FROM PUBLIC")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                REVOKE ALL ON public.transfer_beneficiary_snapshots FROM finex_app;
                GRANT EXECUTE ON FUNCTION public.finex_api_transfer_parties(integer[])
                    TO finex_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute(LOCK)
    op.execute(DOWNGRADE_CHECK)
    for signature, old, new in PATCHES:
        _patch(signature, new, old)
    op.execute("DROP FUNCTION public.finex_api_transfer_parties(integer[])")
    op.execute("""
        DROP TRIGGER trg_capture_transfer_beneficiary ON public.transactions;
        DROP TRIGGER trg_protect_collected_transfer ON public.transactions;
        DROP TRIGGER trg_protect_collected_transfer ON public.transfer_details;
        DROP TRIGGER trg_require_transfer_snapshot ON public.transfer_details;
        DROP TABLE public.transfer_beneficiary_snapshots;
        DROP FUNCTION finex_private.capture_transfer_beneficiary();
        DROP FUNCTION finex_private.protect_transfer_snapshot();
        DROP FUNCTION finex_private.protect_collected_transfer();
        DROP FUNCTION finex_private.require_transfer_snapshot();
    """)
    op.execute(_identity_index("uq_customers_document_identity", ""))
    op.execute("DROP INDEX public.uq_customers_branch_document_identity")
    op.execute("""
        ALTER TABLE public.transactions
            DROP CONSTRAINT chk_transaction_beneficiary_customer,
            DROP CONSTRAINT fk_transaction_beneficiary_customer,
            DROP CONSTRAINT fk_transaction_customer_branch;
        ALTER TABLE public.beneficiaries DROP CONSTRAINT uq_beneficiaries_id_customer;
        ALTER TABLE public.customers
            DROP CONSTRAINT uq_customers_id_branch,
            ALTER COLUMN branch_id DROP NOT NULL;
    """)
