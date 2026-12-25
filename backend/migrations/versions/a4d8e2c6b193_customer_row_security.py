"""PostgreSQL itself keeps customers within the branch of the proven user

Row-level security
- customers, beneficiaries and customer_audit_events show and take only rows of the branch
  of the verified actor (act_as() in app/core/db_actor.py), for managers and employees
  alike. Without a valid proof there are no rows and no writes. The proof belongs to one
  transaction, so a pooled connection keeps nothing of the previous request;
- the owner of the tables is subject to it too (FORCE), but superusers and BYPASSRLS roles
  are not. The SECURITY DEFINER functions run as such a role: each checks actor and branch
  itself. The upgrade stops if the API account could bypass the rules, or if the owner
  could not.

Privileges of the API account
- it may write the fields that a form has, never an ID, the branch or creator of a
  customer, the customer of a beneficiary or a creation time.

Customer audit events
- triggers write them together with the change that they describe, from the verified actor
  and the real rows. The API account has no privilege on the table. Events have the form
  that the API used to write; a change by the owner in SQL is recorded without an actor;
- nobody updates or deletes them. A customer, user or branch with events can therefore not
  be deleted.

Functions
- creating and collecting a transfer, owner capital and valuation rates demand the proof of
  the actor whom they are given. Paying out always did (d7e4b2a9c651). Creating and
  collecting also check the stored permission, like the API;
- finex_api_find_transfer() replaces find_transfer_by_reference() and find_transfer_by_qr().
  Those, api_post_exchange() and check_exchange_posting_permission() remain, but not for
  the API account.

No existing row is changed. The downgrade touches nothing of 79b934a63d3e: its keys, its
snapshots and their protection stay. The API of this version needs this schema, and the
schema needs this API: without act_as() nobody would see a customer.

Revision ID: a4d8e2c6b193
Revises: 79b934a63d3e
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text


revision: str = "a4d8e2c6b193"
down_revision: Union[str, Sequence[str], None] = "79b934a63d3e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


LOCK = """
    SET LOCAL lock_timeout = '15s';
    LOCK TABLE public.customers, public.beneficiaries, public.customer_audit_events
        IN ACCESS EXCLUSIVE MODE;
"""

PREFLIGHT = """
    DO $do$
    DECLARE
        v_name text;
    BEGIN
        PERFORM 1 FROM pg_roles
        WHERE rolname = current_user AND (rolsuper OR rolbypassrls);
        IF NOT FOUND THEN
            RAISE EXCEPTION 'upgrade refused: % must be a superuser or have BYPASSRLS, or '
                'the functions of this schema would see no customers', current_user;
        END IF;
        -- Only roles that were given the API account's; a superuser counts as a member of all.
        WITH RECURSIVE logins AS (
            SELECT oid FROM pg_roles WHERE rolname = 'finex_app'
            UNION
            SELECT m.member FROM pg_auth_members m JOIN logins l ON l.oid = m.roleid
        )
        SELECT string_agg(r.rolname, ', ') INTO v_name
        FROM pg_roles r JOIN logins l ON l.oid = r.oid
        WHERE (r.rolsuper OR r.rolbypassrls) AND r.rolname <> current_user;
        IF v_name IS NOT NULL THEN
            RAISE EXCEPTION 'upgrade refused: row-level security would not hold for %', v_name;
        END IF;
    END $do$
"""

ACTOR_BRANCH = """
    CREATE FUNCTION public.finex_actor_branch() RETURNS integer
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT u.branch_id FROM public.users u
        WHERE u.user_id = public.finex_verified_actor()
          AND u.is_active AND NOT u.must_change_password
    $function$
"""

REQUIRE_ACTOR = """
    CREATE FUNCTION finex_private.require_actor(p_actor integer, p_permission text)
    RETURNS void
    LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM 1 FROM public.users u
        WHERE u.user_id = p_actor AND u.user_id = public.finex_verified_actor()
          AND u.is_active AND NOT u.must_change_password
          AND (p_permission IS NULL OR u.role = 'manager'
               OR (to_jsonb(u) ->> p_permission)::boolean);
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Not authorized: no verified actor with this permission'
                USING ERRCODE = '42501';
        END IF;
    END;
    $function$
"""

# Any branch may find a transfer whose number or QR code it was given: it needs that to ask
# for permission to pay it. finex_api_transfer_parties() decides who sees names.
FIND_TRANSFER = """
    CREATE FUNCTION public.finex_api_find_transfer(p_reference text, p_qr_hash text)
    RETURNS integer
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM 1 FROM public.users u
        WHERE u.user_id = public.finex_verified_actor()
          AND u.is_active AND NOT u.must_change_password
          AND (u.role = 'manager' OR u.can_payout_transfers
               OR u.can_issue_transfers AND p_qr_hash IS NULL);
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Not authorized to find transfers' USING ERRCODE = '42501';
        END IF;
        RETURN (
            SELECT t.transaction_id FROM public.transactions t
            WHERE t.transaction_category = 'transfer'
              AND CASE WHEN p_qr_hash IS NULL THEN t.transfer_reference = p_reference
                       ELSE t.qr_token_hash = p_qr_hash
                            AND t.qr_expires_at > CURRENT_TIMESTAMP END
            ORDER BY t.transaction_id LIMIT 1);
    END;
    $function$
"""

AUDIT_VALUE = """
    CREATE FUNCTION finex_private.customer_audit_value(p_field text, p_value jsonb)
    RETURNS jsonb
    LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT CASE
            WHEN p_field = 'document_number' AND p_value #>> '{}' <> ''
                THEN to_jsonb('***' || right(p_value #>> '{}', 4))
            WHEN p_field = 'document_image_path'
                THEN to_jsonb(coalesce(p_value #>> '{}', '') <> '')
            WHEN p_field = 'notes'
                THEN jsonb_build_object('updated', coalesce(p_value #>> '{}', '') <> '')
            ELSE p_value END
    $function$
"""

AUDIT = """
    CREATE FUNCTION finex_private.audit_customer_change() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_new jsonb := to_jsonb(NEW);
        v_old jsonb;
        v_subject text := CASE TG_TABLE_NAME WHEN 'customers' THEN 'customer'
                                             ELSE 'beneficiary' END;
        v_actor integer := nullif(public.finex_verified_actor(), 0);
        v_branch integer;
        v_changes jsonb;
    BEGIN
        SELECT c.branch_id INTO v_branch FROM public.customers c
        WHERE c.customer_id = NEW.customer_id;
        IF v_actor IS NULL THEN
            -- Only whoever owns the table changes customers without being a user.
            IF NOT pg_has_role(session_user, (SELECT relowner FROM pg_class
                                              WHERE oid = TG_RELID), 'MEMBER') THEN
                RAISE EXCEPTION 'No verified actor' USING ERRCODE = '42501';
            END IF;
        ELSIF public.finex_actor_branch() IS DISTINCT FROM v_branch THEN
            RAISE EXCEPTION 'The customer belongs to another branch' USING ERRCODE = '42501';
        END IF;

        IF TG_OP = 'INSERT' THEN
            SELECT jsonb_build_object('new', jsonb_object_agg(
                       n.key, finex_private.customer_audit_value(n.key, n.value)))
            INTO v_changes FROM jsonb_each(v_new) n
            WHERE n.key NOT IN ('customer_id', 'beneficiary_id', 'branch_id',
                                'created_by_user_id', 'created_at', 'is_active');
            INSERT INTO public.customer_audit_events
                (customer_id, actor_user_id, branch_id, event_type, changes)
            VALUES (NEW.customer_id, v_actor, v_branch, v_subject || '_created', v_changes);
            RETURN NULL;
        END IF;

        v_old := to_jsonb(OLD);
        SELECT jsonb_object_agg(n.key, jsonb_build_object(
                   'old', finex_private.customer_audit_value(n.key, v_old -> n.key),
                   'new', finex_private.customer_audit_value(n.key, n.value)))
        INTO v_changes FROM jsonb_each(v_new) n
        WHERE n.value IS DISTINCT FROM v_old -> n.key;
        INSERT INTO public.customer_audit_events
            (customer_id, actor_user_id, branch_id, event_type, changes)
        SELECT NEW.customer_id, v_actor, v_branch, e.event_type, e.changes
        FROM (VALUES
            (v_subject || '_updated', v_changes - 'is_active'),
            (v_subject || '_status_changed',
             jsonb_build_object('is_active', v_changes -> 'is_active'))
        ) e (event_type, changes)
        WHERE e.changes NOT IN ('{}', '{"is_active": null}');
        RETURN NULL;
    END;
    $function$
"""

KEEP_AUDIT = """
    CREATE FUNCTION finex_private.keep_customer_audit_events() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        RAISE EXCEPTION 'Customer audit events cannot be changed or deleted'
            USING ERRCODE = '42501';
    END;
    $function$
"""

# Row triggers for UPDATE and DELETE: the foreign keys send an UPDATE for every deleted
# user or branch, also for those without any event.
TRIGGERS = """
    CREATE TRIGGER trg_audit_customer_change AFTER INSERT OR UPDATE ON public.customers
        FOR EACH ROW EXECUTE FUNCTION finex_private.audit_customer_change();
    CREATE TRIGGER trg_audit_customer_change AFTER INSERT OR UPDATE ON public.beneficiaries
        FOR EACH ROW EXECUTE FUNCTION finex_private.audit_customer_change();
    CREATE TRIGGER trg_keep_customer_audit_events
        BEFORE UPDATE OR DELETE ON public.customer_audit_events
        FOR EACH ROW EXECUTE FUNCTION finex_private.keep_customer_audit_events();
    CREATE TRIGGER trg_keep_all_customer_audit_events
        BEFORE TRUNCATE ON public.customer_audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION finex_private.keep_customer_audit_events();
    ALTER TABLE public.customer_audit_events
        ENABLE ALWAYS TRIGGER trg_keep_customer_audit_events,
        ENABLE ALWAYS TRIGGER trg_keep_all_customer_audit_events;
"""

TABLES = ("customers", "beneficiaries", "customer_audit_events")
OWN = "branch_id = (SELECT public.finex_actor_branch())"
OWN_BENEFICIARY = f"""EXISTS (
    SELECT 1 FROM public.customers c
    WHERE c.customer_id = beneficiaries.customer_id AND c.{OWN})"""
# (table, name, command, rule). No policy at all for DELETE, nor for writing audit events.
POLICIES = (
    ("customers", "own_branch_select", "SELECT", f"USING ({OWN})"),
    ("customers", "own_branch_insert", "INSERT",
     f"WITH CHECK ({OWN} AND created_by_user_id = (SELECT public.finex_verified_actor()))"),
    ("customers", "own_branch_update", "UPDATE", f"USING ({OWN}) WITH CHECK ({OWN})"),
    ("beneficiaries", "own_branch_select", "SELECT", f"USING ({OWN_BENEFICIARY})"),
    ("beneficiaries", "own_branch_insert", "INSERT", f"WITH CHECK ({OWN_BENEFICIARY})"),
    ("beneficiaries", "own_branch_update", "UPDATE",
     f"USING ({OWN_BENEFICIARY}) WITH CHECK ({OWN_BENEFICIARY})"),
    ("customer_audit_events", "own_branch_select", "SELECT", f"USING ({OWN})"),
)

FIELDS = {
    "customers": (
        "full_name_ar, full_name_en, street, city, phone, country, work_sector,"
        " customer_status, document_type, document_number, document_image_path,"
        " profession, notes, is_active"
    ),
    "beneficiaries": (
        "full_name_ar, full_name_en, phone, country, city, address, document_type,"
        " document_number"
    ),
}
ON_INSERT = {"customers": "branch_id, created_by_user_id", "beneficiaries": "customer_id"}

NEW_API = (
    "public.finex_actor_branch()",
    "public.finex_api_find_transfer(text, text)",
)
OBSOLETE = (
    "public.find_transfer_by_reference(character varying)",
    "public.find_transfer_by_qr(character varying)",
    "public.api_post_exchange(integer, integer)",
    "public.check_exchange_posting_permission(integer, integer)",
)

_PROOF = "PERFORM finex_private.require_actor(p_actor_id, {permission});"


def _demand(signature: str, indent: str, first: str, permission: str = "NULL"):
    """The passages of a function without and with the proof as its first statement."""
    proof = _PROOF.format(permission=permission)
    return (
        f"public.{signature}",
        f"BEGIN\n{indent}{first}",
        f"BEGIN\n{indent}{proof}\n{indent}{first}",
    )


PATCHES = (
    _demand(
        "finex_api_create_transfer(integer, integer, integer, integer, integer, numeric,"
        " numeric, character varying, timestamp with time zone)",
        "  ", "IF p_actor_id IS NULL OR p_branch_id IS NULL", "'can_issue_transfers'"),
    _demand(
        "finex_api_collect_transfer(integer, integer, integer)",
        "  ", "IF p_actor_id IS NULL OR NOT EXISTS", "'can_issue_transfers'"),
    _demand(
        "finex_api_deposit_owner_capital(integer, integer, numeric, uuid, text)",
        " " * 12, "SELECT branch_id INTO v_branch"),
    _demand(
        "finex_api_add_valuation_rate(integer, integer, numeric, timestamp with time zone,"
        " text, text)",
        " " * 12, "IF NOT EXISTS (SELECT 1 FROM public.users"),
    _demand(
        "finex_api_cancel_valuation_rate(integer, bigint)",
        " " * 12, "IF NOT EXISTS (SELECT 1 FROM public.users"),
)

# What the API account and its logins can do in the end, wherever it was granted.
VERIFY = """
    DO $do$
    DECLARE
        r record;
        v_expected text;
        v_actual text;
    BEGIN
        IF (SELECT count(*) FROM pg_class
            WHERE oid IN ('public.customers'::regclass, 'public.beneficiaries'::regclass,
                          'public.customer_audit_events'::regclass)
              AND relrowsecurity AND relforcerowsecurity) <> 3 THEN
            RAISE EXCEPTION 'upgrade refused: row-level security is not on';
        END IF;
        SELECT string_agg(tablename || '.' || policyname, ',' ORDER BY tablename, policyname)
        INTO v_actual FROM pg_policies WHERE schemaname = 'public'
            AND tablename IN ('customers', 'beneficiaries', 'customer_audit_events');
        IF v_actual IS DISTINCT FROM 'beneficiaries.own_branch_insert,'
            'beneficiaries.own_branch_select,beneficiaries.own_branch_update,'
            'customer_audit_events.own_branch_select,customers.own_branch_insert,'
            'customers.own_branch_select,customers.own_branch_update' THEN
            RAISE EXCEPTION 'upgrade refused: unexpected policies: %', v_actual;
        END IF;
        FOR r IN
            SELECT a.oid, a.rolname FROM pg_roles a, pg_roles app
            WHERE app.rolname = 'finex_app' AND NOT a.rolsuper AND a.rolname <> current_user
              AND pg_has_role(a.oid, app.oid, 'MEMBER')
        LOOP
            SELECT string_agg(t || ':' || p, ',' ORDER BY t, p) INTO v_actual
            FROM unnest(ARRAY['customers', 'beneficiaries', 'customer_audit_events',
                              'transfer_beneficiary_snapshots']) t,
                 unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE',
                              'REFERENCES', 'TRIGGER']) p
            WHERE has_table_privilege(r.oid, ('public.' || t)::regclass, p);
            IF v_actual IS DISTINCT FROM 'beneficiaries:SELECT,customers:SELECT' THEN
                RAISE EXCEPTION 'upgrade refused: % holds %', r.rolname, v_actual;
            END IF;
            SELECT string_agg(a.attrelid::regclass || '.' || a.attname || ':' || p, ', ')
            INTO v_actual
            FROM pg_attribute a, unnest(ARRAY['INSERT', 'UPDATE', 'REFERENCES']) p
            WHERE a.attrelid IN ('public.customers'::regclass, 'public.beneficiaries'::regclass,
                                 'public.customer_audit_events'::regclass)
              AND a.attnum > 0 AND NOT a.attisdropped
              AND has_column_privilege(r.oid, a.attrelid, a.attnum, p)
              AND (p = 'REFERENCES'
                   OR a.attrelid = 'public.customer_audit_events'::regclass
                   OR a.attname IN ('beneficiary_id', 'created_at')
                   OR a.attname IN ('branch_id', 'created_by_user_id') AND p = 'UPDATE'
                   OR a.attname = 'customer_id'
                      AND (p = 'UPDATE' OR a.attrelid = 'public.customers'::regclass));
            IF v_actual IS NOT NULL THEN
                RAISE EXCEPTION 'upgrade refused: % may write %', r.rolname, v_actual;
            END IF;
            SELECT string_agg(f, ', ') INTO v_actual FROM unnest(ARRAY[
                'public.find_transfer_by_reference(character varying)',
                'public.find_transfer_by_qr(character varying)',
                'public.api_post_exchange(integer, integer)',
                'public.check_exchange_posting_permission(integer, integer)',
                'finex_private.require_actor(integer, text)',
                'finex_private.audit_customer_change()']) f
            WHERE has_function_privilege(r.oid, f::regprocedure, 'EXECUTE');
            IF v_actual IS NOT NULL THEN
                RAISE EXCEPTION 'upgrade refused: % may execute %', r.rolname, v_actual;
            END IF;
        END LOOP;
    END $do$
"""


def _patch(signature: str, old: str, new: str) -> None:
    """Replace one passage. The rest, the owner and the privileges stay as they are."""
    connection = op.get_bind()
    source = connection.scalar(
        text("SELECT pg_get_functiondef(CAST(:f AS regprocedure))"), {"f": signature}
    ).replace("\r\n", "\n")
    if source.count(old) != 1:
        raise RuntimeError(f"{signature} is not the version that this migration expects")
    connection.exec_driver_sql(source.replace(old, new).replace("%", "%%"))


def _for_the_api_account(*statements: str) -> None:
    body = ";\n".join(statements)
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {body};
            END IF;
        END $$
    """)


def upgrade() -> None:
    op.execute(LOCK)
    op.execute(PREFLIGHT)
    for statement in (ACTOR_BRANCH, REQUIRE_ACTOR, FIND_TRANSFER, AUDIT_VALUE, AUDIT,
                      KEEP_AUDIT, TRIGGERS):
        op.execute(statement)
    for signature, old, new in PATCHES:
        _patch(signature, old, new)

    for table, name, command, rule in POLICIES:
        op.execute(f"CREATE POLICY {name} ON public.{table} FOR {command} {rule}")
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY,"
                   " FORCE ROW LEVEL SECURITY")

    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for signature in NEW_API:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    _for_the_api_account(
        *(f"REVOKE ALL ON public.{table} FROM finex_app" for table in TABLES),
        *(f"GRANT SELECT, INSERT ({fields}, {ON_INSERT[table]}), UPDATE ({fields})"
          f" ON public.{table} TO finex_app" for table, fields in FIELDS.items()),
        *(f"GRANT EXECUTE ON FUNCTION {signature} TO finex_app" for signature in NEW_API),
        *(f"REVOKE ALL ON FUNCTION {signature} FROM finex_app" for signature in OBSOLETE),
    )
    op.execute(VERIFY)


def downgrade() -> None:
    op.execute(LOCK)
    _for_the_api_account(
        *(f"REVOKE ALL ON public.{table} FROM finex_app" for table in TABLES),
        *(f"GRANT SELECT, INSERT, UPDATE ON public.{table} TO finex_app" for table in FIELDS),
        "GRANT SELECT, INSERT ON public.customer_audit_events TO finex_app",
        *(f"GRANT EXECUTE ON FUNCTION {signature} TO finex_app" for signature in OBSOLETE),
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY,"
                   " DISABLE ROW LEVEL SECURITY")
    for table, name, _command, _rule in POLICIES:
        op.execute(f"DROP POLICY {name} ON public.{table}")
    for signature, old, new in PATCHES:
        _patch(signature, new, old)
    op.execute("""
        DROP TRIGGER trg_audit_customer_change ON public.customers;
        DROP TRIGGER trg_audit_customer_change ON public.beneficiaries;
        DROP TRIGGER trg_keep_customer_audit_events ON public.customer_audit_events;
        DROP TRIGGER trg_keep_all_customer_audit_events ON public.customer_audit_events;
        DROP FUNCTION finex_private.audit_customer_change();
        DROP FUNCTION finex_private.keep_customer_audit_events();
        DROP FUNCTION finex_private.customer_audit_value(text, jsonb);
        DROP FUNCTION finex_private.require_actor(integer, text);
        DROP FUNCTION public.finex_api_find_transfer(text, text);
        DROP FUNCTION public.finex_actor_branch();
    """)
