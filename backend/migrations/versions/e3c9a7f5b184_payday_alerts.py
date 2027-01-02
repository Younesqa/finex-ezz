"""Everybody is told when customers of one profession seem to have been paid

When two different customers with the same sector and profession are served within 3 days,
their salaries have probably been paid, and more of them will come. Every active employee and
manager of every branch then gets one notification (type ai_alert) that names the sector and
the profession, but no customer and no branch. The same profession is not announced again for
14 days, so that one payday makes one notification.

Served means: an exchange with a named customer, a transfer that the customer sends, or a
deposit, withdrawal, loan or repayment. Rejected and cancelled transactions do not count. One
document number is one person, also when two branches know it. Spelling variants of Arabic
count as the same profession.

Professions without a salary are left out: trade, farming, crafts, owners and day labourers,
and people without work, except the retired.

The check runs at the end of the transaction and waits at most 2 seconds. Whatever goes wrong
in it is only logged: it never stops a financial operation.

Downgrade deletes these notifications and the list of the alerts.

Revision ID: e3c9a7f5b184
Revises: d1b7e4a9f362
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "e3c9a7f5b184"
down_revision: Union[str, Sequence[str], None] = "d1b7e4a9f362"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CUSTOMERS = 2
WINDOW = "3 days"
QUIET = "14 days"

# Without marks, with one form of alef, yeh and teh marbuta, and single spaces.
WORK_KEY = r"""
    CREATE FUNCTION finex_private.work_key(p_text text) RETURNS text
    LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT CASE WHEN k IN ('دكتور جامعي', 'دكتور جامعه', 'دكتور في الجامعه',
                               'استاذ جامعه', 'محاضر جامعي')
                    THEN 'استاذ جامعي' ELSE k END
        FROM (SELECT lower(btrim(regexp_replace(translate(
            regexp_replace(coalesce(p_text, ''), '[\u0640\u064B-\u0652]', '', 'g'),
            'أإآىة', 'ااايه'), '\s+', ' ', 'g')))) n (k)
    $function$
"""

EARNS_SALARY = r"""
    CREATE FUNCTION finex_private.earns_salary(p_sector text, p_profession text)
    RETURNS boolean
    LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        -- Both as finex_private.work_key() gives them.
        SELECT p_sector <> '' AND p_profession <> '' AND (
            p_profession = 'متقاعد'
            OR p_sector NOT IN ('التجاره', 'الزراعه والثروه الحيوانيه', 'الحرف والصيانه',
                                'لا يعمل', 'اخري')
               AND p_profession !~ '^(صاحب|مقاول|طالب)( |$)'
               AND p_profession NOT IN ('عامل مياومه', 'اعمال حره', 'ربه منزل',
                                        'باحث عن عمل', 'سائق تاكسي'))
    $function$
"""

DETECT = f"""
    CREATE FUNCTION finex_private.detect_payday() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp SET lock_timeout = '2s'
    AS $function$
    DECLARE
        v_sector text;
        v_profession text;
        v_sector_key text;
        v_profession_key text;
        v_count integer;
        v_alert integer;
    BEGIN
        SELECT left(btrim(c.work_sector), 60), left(btrim(c.profession), 60),
               finex_private.work_key(c.work_sector), finex_private.work_key(c.profession)
        INTO v_sector, v_profession, v_sector_key, v_profession_key
        FROM public.customers c WHERE c.customer_id = NEW.customer_id;
        IF NOT coalesce(finex_private.earns_salary(v_sector_key, v_profession_key), false) THEN
            RETURN NULL;
        END IF;

        -- Two that are served at the same moment: the second one sees the first.
        PERFORM pg_advisory_xact_lock(
            hashtextextended('finex-payday:' || v_sector_key || ':' || v_profession_key, 0));
        IF EXISTS (SELECT 1 FROM finex_private.payday_alerts a
                   WHERE a.sector_key = v_sector_key AND a.profession_key = v_profession_key
                     AND a.created_at > clock_timestamp() - interval '{QUIET}') THEN
            RETURN NULL;
        END IF;

        SELECT count(DISTINCT coalesce(c.document_type || ':' || c.document_number,
                                       c.customer_id::text))
        INTO v_count
        FROM (SELECT t.customer_id FROM public.transactions t
              WHERE t.customer_id IS NOT NULL
                AND t.created_at > clock_timestamp() - interval '{WINDOW}'
                AND t.transaction_status NOT IN ('rejected', 'cancelled')
              UNION
              SELECT v.customer_id FROM public.customer_vouchers v
              WHERE v.created_at > clock_timestamp() - interval '{WINDOW}') served
        JOIN public.customers c USING (customer_id)
        WHERE finex_private.work_key(c.work_sector) = v_sector_key
          AND finex_private.work_key(c.profession) = v_profession_key;
        IF v_count < {CUSTOMERS} THEN
            RETURN NULL;
        END IF;

        INSERT INTO finex_private.payday_alerts (sector_key, profession_key, customer_count)
        VALUES (v_sector_key, v_profession_key, v_count) RETURNING alert_id INTO v_alert;
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             created_at)
        SELECT u.user_id, u.branch_id, false, 'ai_alert', 'payday:' || v_alert,
               'اكتشاف حركة: رواتب محتملة',
               format('يبدو أن الموظفين في %s (%s) قبضوا الرواتب. '
                      'عدد الزبائن منهم خلال آخر 3 أيام: %s.',
                      CASE WHEN v_sector LIKE 'القطاع%' THEN v_sector
                           ELSE 'قطاع ' || v_sector END, v_profession, v_count),
               clock_timestamp()
        FROM public.users u WHERE u.is_active ORDER BY u.user_id;
        RETURN NULL;
    EXCEPTION WHEN OTHERS THEN
        -- The operation of the customer matters, this hint does not.
        RAISE WARNING 'payday detection failed: %', SQLSTATE;
        RETURN NULL;
    END;
    $function$
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        CREATE TABLE finex_private.payday_alerts (
            alert_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            sector_key text NOT NULL,
            profession_key text NOT NULL,
            customer_count integer NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("""
        CREATE INDEX ix_payday_alerts_profession
        ON finex_private.payday_alerts (sector_key, profession_key, created_at)
    """)
    op.execute("""
        CREATE INDEX ix_transactions_customer_date ON public.transactions (created_at)
        WHERE customer_id IS NOT NULL
    """)
    for function in (WORK_KEY, EARNS_SALARY, DETECT):
        op.execute(function)
    op.execute("REVOKE ALL ON finex_private.payday_alerts FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for table, condition in (("transactions", "WHEN (NEW.customer_id IS NOT NULL)"),
                             ("customer_vouchers", "")):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER trg_detect_payday
            AFTER INSERT ON public.{table} DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW {condition} EXECUTE FUNCTION finex_private.detect_payday()
        """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for table in ("transactions", "customer_vouchers"):
        op.execute(f"DROP TRIGGER trg_detect_payday ON public.{table}")
    op.execute("DROP FUNCTION finex_private.detect_payday()")
    op.execute("DROP FUNCTION finex_private.earns_salary(text, text)")
    op.execute("DROP FUNCTION finex_private.work_key(text)")
    op.execute("DROP INDEX public.ix_transactions_customer_date")
    op.execute("DROP TABLE finex_private.payday_alerts")
    op.execute("""DELETE FROM public.notifications
                  WHERE notification_type = 'ai_alert' AND event_key LIKE 'payday:%'""")
