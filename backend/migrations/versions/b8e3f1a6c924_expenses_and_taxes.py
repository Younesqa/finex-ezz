"""Expenses and taxes are paid from the cashbox of whoever pays them

Until now nothing wrote public.expenses, so rent, salaries and taxes never reached the books
and the profit was overstated.

finex_api_pay_expense() takes the verified actor, any active employee, and in one step takes
the amount out of that employee's own cashbox, posts a balanced entry and stores the expense.
    Debit:  the account of the category (expense_categories)
    Credit: 1100 - Cash in Cashboxes
It refuses what the cashbox does not hold. A key is paid once, and repeating it returns the
same expense.

Equipment and furniture are assets (1500), not expenses. Taxes are an expense (5600) of the
day on which they are paid.

finex_api_list_vouchers() lists the posted entries that moved cash: for a manager those of
the own branch, for an employee the own ones.

No existing function, rule or row is changed.

Downgrade refuses while there are expenses, because they would be lost.

Revision ID: b8e3f1a6c924
Revises: f4b9d2e6a815
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b8e3f1a6c924"
down_revision: Union[str, Sequence[str], None] = "f4b9d2e6a815"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (code, name, type, parent)
ACCOUNTS = (
    ("1500", "Fixed Assets", "asset", "1000"),
    ("5600", "Tax Expense", "expense", "5000"),
    ("5700", "Bank and Government Fees", "expense", "5000"),
    ("5900", "Other Operating Expenses", "expense", "5000"),
)

# (code, name, account, tax)
CATEGORIES = (
    ("electricity", "كهرباء", "5300", False),
    ("water", "مياه", "5300", False),
    ("telecom", "إنترنت واتصالات", "5300", False),
    ("rent", "إيجار المكتب", "5100", False),
    ("salaries", "رواتب الموظفين", "5200", False),
    ("bonuses", "مكافآت وحوافز", "5200", False),
    ("stationery", "قرطاسية وأدوات مكتبية", "5900", False),
    ("cleaning", "مواد تنظيف", "5900", False),
    ("computer_maintenance", "صيانة أجهزة الكمبيوتر", "5400", False),
    ("printer_maintenance", "صيانة الطابعات", "5400", False),
    ("office_maintenance", "صيانة المكتب", "5400", False),
    ("equipment", "شراء أجهزة ومعدات", "1500", False),
    ("furniture", "أثاث وتجهيزات", "1500", False),
    ("transport", "نقل ومواصلات", "5900", False),
    ("fuel", "وقود ومحروقات", "5900", False),
    ("hospitality", "ضيافة ومشروبات", "5900", False),
    ("bank_fees", "رسوم بنكية", "5700", False),
    ("government_fees", "رسوم حكومية وتراخيص", "5700", False),
    ("marketing", "تسويق وإعلانات", "5900", False),
    ("software", "اشتراكات البرامج", "5900", False),
    ("security", "أمن وحراسة", "5900", False),
    ("other", "مصاريف متنوعة", "5900", False),
    ("income_tax", "ضريبة الدخل", "5600", True),
    ("vat", "ضريبة القيمة المضافة", "5600", True),
    ("other_tax", "ضرائب أخرى", "5600", True),
)

PAY = """
    CREATE FUNCTION public.finex_api_pay_expense(
        p_actor_id integer, p_category text, p_currency_id integer, p_amount numeric,
        p_idempotency_key uuid, p_description text,
        OUT o_entry_id bigint, OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_number text := 'CBX-' || upper(replace(p_idempotency_key::text, '-', ''));
        v_branch integer;
        v_box record;
        v_category record;
        v_cash bigint;
        v_rate numeric;
        v_usd numeric(20, 4);
        v_movement integer;
        v_same boolean;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        IF p_idempotency_key IS NULL THEN
            RAISE EXCEPTION 'مفتاح العملية مطلوب.' USING ERRCODE = 'FX400';
        END IF;
        -- NaN and Infinity are greater than any amount.
        IF p_amount IS NULL OR p_amount <= 0 OR p_amount >= 1e16
           OR p_amount <> round(p_amount, 2) THEN
            RAISE EXCEPTION 'المبلغ غير صالح.' USING ERRCODE = 'FX400';
        END IF;
        IF length(p_description) > 500 THEN
            RAISE EXCEPTION 'البيان أطول من 500 حرف.' USING ERRCODE = 'FX400';
        END IF;

        PERFORM pg_advisory_xact_lock(hashtextextended(p_idempotency_key::text, 0));
        IF EXISTS (SELECT 1 FROM public.cashbox_transactions
                   WHERE idempotency_key = p_idempotency_key) THEN
            SELECT x.journal_entry_id,
                   x.created_by = p_actor_id AND x.category_code = p_category
                   AND x.currency_id = p_currency_id AND x.amount = p_amount
                   AND x.description IS NOT DISTINCT FROM p_description
            INTO o_entry_id, v_same
            FROM public.expenses x
            JOIN public.journal_entries j ON j.entry_id = x.journal_entry_id
            WHERE j.entry_number = v_number;
            IF v_same IS NOT TRUE THEN
                RAISE EXCEPTION 'استُخدم مفتاح العملية من قبل لعملية مختلفة.'
                    USING ERRCODE = 'FX412';
            END IF;
            o_already_processed := true;
            RETURN;
        END IF;

        SELECT c.account_id, c.category_name INTO v_category
        FROM public.expense_categories c
        JOIN public.accounts a ON a.account_id = c.account_id AND a.is_active
        WHERE c.category_code = p_category AND c.is_active;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'نوع المصروف غير موجود.' USING ERRCODE = 'FX404';
        END IF;
        SELECT account_id INTO STRICT v_cash FROM public.accounts
        WHERE account_code = '1100' AND is_active;

        SELECT u.branch_id INTO v_branch FROM public.users u WHERE u.user_id = p_actor_id;
        SELECT b.cashbox_id, b.balance, cur.currency_code INTO v_box
        FROM public.cashboxes b JOIN public.currencies cur ON cur.currency_id = b.currency_id
        WHERE b.user_id = p_actor_id AND b.branch_id = v_branch
          AND b.currency_id = p_currency_id AND b.is_active
        FOR UPDATE OF b;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'لا يوجد لك صندوق نشط بهذه العملة.' USING ERRCODE = 'FX404';
        END IF;
        IF v_box.balance < p_amount THEN
            RAISE EXCEPTION 'رصيد صندوقك غير كافٍ. المتاح: % %',
                v_box.balance, v_box.currency_code USING ERRCODE = 'FX409';
        END IF;

        BEGIN
            v_rate := public.get_accounting_usd_rate(
                p_currency_id, v_branch, CURRENT_TIMESTAMP);
        EXCEPTION WHEN raise_exception THEN
            RAISE EXCEPTION 'لا يوجد سعر تقييم رسمي سارٍ لعملة % في فرعك.',
                v_box.currency_code USING ERRCODE = 'FX409';
        END;
        v_usd := round(p_amount * v_rate, 4);
        IF v_usd <= 0 THEN
            RAISE EXCEPTION 'المبلغ أصغر من أن يُسجل محاسبياً.' USING ERRCODE = 'FX400';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES (v_number, v_branch, p_actor_id, 'Expense: ' || p_category, 'draft')
        RETURNING entry_id INTO o_entry_id;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        VALUES
            (o_entry_id, v_category.account_id, p_currency_id, p_amount, 0, v_rate,
             p_category, v_usd, 0),
            (o_entry_id, v_cash, p_currency_id, 0, p_amount, v_rate, 'Cashbox', 0, v_usd);

        v_movement := public.record_cashbox_movement(
            v_box.cashbox_id, p_actor_id, 'withdrawal', p_amount, NULL,
            p_idempotency_key, v_category.category_name);
        INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
        VALUES (v_movement, o_entry_id);
        UPDATE public.journal_entries SET entry_status = 'posted'
        WHERE entry_id = o_entry_id;

        INSERT INTO public.expenses
            (branch_id, account_id, currency_id, amount, expense_date, description,
             payment_method, cashbox_id, journal_entry_id, created_by, category_code)
        VALUES (v_branch, v_category.account_id, p_currency_id, p_amount,
                (now() AT TIME ZONE 'Asia/Hebron')::date, p_description,
                'cash', v_box.cashbox_id, o_entry_id, p_actor_id, p_category);
        o_already_processed := false;
    END;
    $function$
"""

LIST = """
    CREATE FUNCTION public.finex_api_list_vouchers(
        p_actor_id integer, p_kind text, p_from timestamptz, p_to timestamptz,
        p_entry_id bigint, p_skip integer, p_limit integer)
    RETURNS TABLE(entry_id bigint, kind text, created_at timestamptz, movements json,
                  category_name text, description text, transfer_reference text,
                  performed_by text)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    #variable_conflict use_column
    DECLARE
        v_actor record;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id, u.role = 'manager' AS is_manager INTO v_actor
        FROM public.users u WHERE u.user_id = p_actor_id;
        RETURN QUERY
        WITH vouchers AS (
            SELECT j.entry_id, j.entry_date, j.transaction_id,
                   CASE WHEN x.expense_id IS NOT NULL
                             THEN CASE WHEN c.is_tax THEN 'tax' ELSE 'expense' END
                        WHEN j.entry_number LIKE 'FINEX-TRANSFER-COLLECT-%' THEN 'transfer_collect'
                        WHEN j.entry_number LIKE 'FINEX-TRANSFER-PAYOUT-%' THEN 'transfer_payout'
                        WHEN j.entry_number LIKE 'FINEX-TX-%' THEN 'exchange'
                        WHEN j.entry_number LIKE 'FINEX-CV-%' THEN 'customer_voucher'
                        ELSE 'capital' END AS kind,
                   c.category_name, x.description
            FROM public.journal_entries j
            LEFT JOIN public.expenses x ON x.journal_entry_id = j.entry_id
            LEFT JOIN public.expense_categories c ON c.category_code = x.category_code
            WHERE j.entry_status = 'posted'
              AND (p_entry_id IS NULL OR j.entry_id = p_entry_id)
              AND (p_from IS NULL OR j.entry_date >= p_from)
              AND (p_to IS NULL OR j.entry_date < p_to)
              AND CASE WHEN v_actor.is_manager THEN j.branch_id = v_actor.branch_id
                       ELSE true END
              AND EXISTS (
                  SELECT 1 FROM public.cashbox_journal_links l
                  JOIN public.cashbox_transactions t
                    ON t.cashbox_transaction_id = l.cashbox_transaction_id
                  WHERE l.journal_entry_id = j.entry_id
                    AND (v_actor.is_manager OR t.user_id = p_actor_id))
        )
        SELECT v.entry_id, v.kind, v.entry_date, m.movements, v.category_name::text,
               coalesce(v.description, CASE WHEN v.kind = 'capital' THEN m.notes END),
               tx.transfer_reference::text, m.performed_by
        FROM vouchers v
        LEFT JOIN public.transactions tx ON tx.transaction_id = v.transaction_id
        CROSS JOIN LATERAL (
            SELECT json_agg(json_build_object(
                       'is_deposit', t.transaction_type = 'deposit',
                       'amount', t.amount::text, 'currency_code', cur.currency_code)
                       ORDER BY t.cashbox_transaction_id) AS movements,
                   min(t.notes) AS notes, min(u.full_name)::text AS performed_by
            FROM public.cashbox_journal_links l
            JOIN public.cashbox_transactions t
              ON t.cashbox_transaction_id = l.cashbox_transaction_id
            JOIN public.cashboxes b ON b.cashbox_id = t.cashbox_id
            JOIN public.currencies cur ON cur.currency_id = b.currency_id
            JOIN public.users u ON u.user_id = t.user_id
            WHERE l.journal_entry_id = v.entry_id
        ) m
        WHERE p_kind IS NULL OR v.kind = p_kind
        ORDER BY v.entry_id DESC
        OFFSET p_skip LIMIT p_limit;
    END;
    $function$
"""

SIGNATURES = (
    "public.finex_api_pay_expense(integer, text, integer, numeric, uuid, text)",
    "public.finex_api_list_vouchers(integer, text, timestamp with time zone,"
    " timestamp with time zone, bigint, integer, integer)",
)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for code, name, kind, parent in ACCOUNTS:
        op.execute(f"""
            INSERT INTO public.accounts (account_code, account_name, account_type,
                                         parent_account_id)
            SELECT '{code}', '{name}', '{kind}', account_id
            FROM public.accounts WHERE account_code = '{parent}'
        """)
    op.execute("""
        CREATE TABLE public.expense_categories (
            category_code varchar(30) PRIMARY KEY,
            category_name varchar(100) NOT NULL UNIQUE,
            account_id bigint NOT NULL REFERENCES public.accounts (account_id),
            is_tax boolean NOT NULL,
            is_active boolean NOT NULL DEFAULT true,
            sort_order smallint NOT NULL UNIQUE
        )
    """)
    rows = ", ".join(
        f"('{code}', '{name}', '{account}', {tax}, {order})"
        for order, (code, name, account, tax) in enumerate(CATEGORIES, 1))
    op.execute(f"""
        INSERT INTO public.expense_categories
            (category_code, category_name, account_id, is_tax, sort_order)
        SELECT v.code, v.name, a.account_id, v.tax, v.sort
        FROM (VALUES {rows}) v (code, name, account, tax, sort)
        LEFT JOIN public.accounts a ON a.account_code = v.account
    """)
    op.execute("GRANT SELECT ON public.expense_categories TO finex_app")
    # Nothing ever wrote this table; a row without a category stops the migration.
    op.execute("""
        ALTER TABLE public.expenses ADD COLUMN category_code varchar(30) NOT NULL
            CONSTRAINT expenses_category_fkey REFERENCES public.expense_categories
    """)
    op.execute(PAY)
    op.execute(LIST)
    for signature in SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.expenses) THEN
                RAISE EXCEPTION 'downgrade refused: there are expenses';
            END IF;
        END $do$
    """)
    for signature in SIGNATURES:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("ALTER TABLE public.expenses DROP COLUMN category_code")
    op.execute("DROP TABLE public.expense_categories")
    codes = ", ".join(f"'{account[0]}'" for account in ACCOUNTS)
    op.execute(f"DELETE FROM public.accounts WHERE account_code IN ({codes})")
