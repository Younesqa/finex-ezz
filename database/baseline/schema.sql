-- The schema of revision f3ef77c12f2e, on which the first migration (6ba8878388b1) builds.
-- That revision is empty: the project adopted Alembic on a database that already existed.
-- Without this file a new database cannot be built from the project.
--
-- Origin: the schema, without rows, of the dump that was taken at that revision. Only the
-- table alembic_version, the owner "postgres" and psql commands were left out.
--
-- backend/build_database.py loads it into an EMPTY database, after roles.sql. Never run it
-- on an existing database, and never edit it: later changes belong in new migrations.

SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SET LOCAL check_function_bodies = false;
SET LOCAL search_path = '';

-- FUNCTION: api_post_exchange(integer, integer)
CREATE FUNCTION public.api_post_exchange(p_actor_id integer, p_transaction_id integer) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_entry_id BIGINT;
BEGIN
    -- Verify employee permissions
    IF NOT public.check_exchange_posting_permission(
        p_actor_id,
        p_transaction_id
    ) THEN
        RAISE EXCEPTION
            'Permission denied for exchange posting'
            USING ERRCODE = '42501';
    END IF;

    -- Perform financial posting
    v_entry_id :=
        public.post_exchange_transaction(
            p_transaction_id
        );

    RETURN v_entry_id;
END;
$$;


ALTER FUNCTION public.api_post_exchange(p_actor_id integer, p_transaction_id integer) OWNER TO finex_posting_owner;

-- FUNCTION: api_update_exchange_rate(integer, integer, integer, numeric, numeric)
CREATE FUNCTION public.api_update_exchange_rate(p_actor_id integer, p_base_currency_id integer, p_quote_currency_id integer, p_buy_rate numeric, p_sell_rate numeric) RETURNS integer
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
DECLARE
    v_rate_id INTEGER;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM public.users
        WHERE user_id = p_actor_id
          AND is_active = TRUE
          AND (
              role = 'manager'
              OR (
                  role = 'employee'
                  AND can_manage_exchange_rates = TRUE
              )
          )
    ) THEN
        RAISE EXCEPTION
            'User is not authorized to manage exchange rates';
    END IF;

    IF p_buy_rate IS NULL
       OR p_sell_rate IS NULL
       OR p_buy_rate <= 0
       OR p_sell_rate <= 0 THEN
        RAISE EXCEPTION 'Exchange rates must be positive';
    END IF;

    IF p_base_currency_id IS NULL
       OR p_quote_currency_id IS NULL
       OR p_base_currency_id = p_quote_currency_id THEN
        RAISE EXCEPTION 'Invalid currency pair';
    END IF;

    INSERT INTO public.exchange_rates (
        base_currency_id,
        quote_currency_id,
        buy_rate,
        sell_rate,
        updated_by,
        updated_at
    )
    VALUES (
        p_base_currency_id,
        p_quote_currency_id,
        p_buy_rate,
        p_sell_rate,
        p_actor_id,
        CURRENT_TIMESTAMP
    )
    ON CONFLICT (
        base_currency_id,
        quote_currency_id
    )
    DO UPDATE SET
        buy_rate = EXCLUDED.buy_rate,
        sell_rate = EXCLUDED.sell_rate,
        updated_by = EXCLUDED.updated_by,
        updated_at = CURRENT_TIMESTAMP
    RETURNING rate_id INTO v_rate_id;

    RETURN v_rate_id;
END;
$$;

-- FUNCTION: archive_exchange_rate()
CREATE FUNCTION public.archive_exchange_rate() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO public.exchange_rate_history (
            rate_id,
            base_currency_id,
            quote_currency_id,
            old_buy_rate,
            old_sell_rate,
            new_buy_rate,
            new_sell_rate,
            changed_by,
            changed_at,
            change_type
        )
        VALUES (
            NEW.rate_id,
            NEW.base_currency_id,
            NEW.quote_currency_id,
            NULL,
            NULL,
            NEW.buy_rate,
            NEW.sell_rate,
            NEW.updated_by,
            COALESCE(NEW.updated_at, CURRENT_TIMESTAMP),
            'INSERT'
        );

    ELSIF TG_OP = 'UPDATE' THEN
        IF ROW(
            OLD.base_currency_id,
            OLD.quote_currency_id,
            OLD.buy_rate,
            OLD.sell_rate
        ) IS DISTINCT FROM ROW(
            NEW.base_currency_id,
            NEW.quote_currency_id,
            NEW.buy_rate,
            NEW.sell_rate
        ) THEN
            INSERT INTO public.exchange_rate_history (
                rate_id,
                base_currency_id,
                quote_currency_id,
                old_buy_rate,
                old_sell_rate,
                new_buy_rate,
                new_sell_rate,
                changed_by,
                changed_at,
                change_type
            )
            VALUES (
                NEW.rate_id,
                NEW.base_currency_id,
                NEW.quote_currency_id,
                OLD.buy_rate,
                OLD.sell_rate,
                NEW.buy_rate,
                NEW.sell_rate,
                NEW.updated_by,
                CURRENT_TIMESTAMP,
                'UPDATE'
            );
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: check_exchange_posting_permission(integer, integer)
CREATE FUNCTION public.check_exchange_posting_permission(p_actor_id integer, p_transaction_id integer) RETURNS boolean
    LANGUAGE plpgsql STABLE
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_actor RECORD;
    v_tx RECORD;
BEGIN
    -- Check authenticated actor in database
    SELECT
        user_id,
        branch_id,
        role,
        is_active
    INTO v_actor
    FROM public.users
    WHERE user_id = p_actor_id;

    IF NOT FOUND OR v_actor.is_active IS DISTINCT FROM TRUE THEN
        RETURN FALSE;
    END IF;

    IF v_actor.role NOT IN ('manager', 'employee') THEN
        RETURN FALSE;
    END IF;

    -- Check transaction
    SELECT
        transaction_id,
        branch_id,
        user_id,
        transaction_type,
        transaction_status
    INTO v_tx
    FROM public.transactions
    WHERE transaction_id = p_transaction_id;

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    IF v_tx.transaction_type IS DISTINCT FROM 'exchange' THEN
        RETURN FALSE;
    END IF;

    IF v_tx.transaction_status NOT IN ('approved', 'completed') THEN
        RETURN FALSE;
    END IF;

    -- Prevent cross-branch posting
    IF v_actor.branch_id IS DISTINCT FROM v_tx.branch_id THEN
        RETURN FALSE;
    END IF;

    -- Manager can post transactions in own branch
    IF v_actor.role = 'manager' THEN
        RETURN TRUE;
    END IF;

    -- Employee can post only own transactions
    RETURN v_tx.user_id = v_actor.user_id;
END;
$$;

-- FUNCTION: collect_outgoing_transfer_usd(integer, integer, integer)
CREATE FUNCTION public.collect_outgoing_transfer_usd(p_transaction_id integer, p_cashbox_id integer, p_actor_id integer) RETURNS bigint
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_tx RECORD;
    v_fee NUMERIC;
    v_total NUMERIC;
    v_usd_id INTEGER;
    v_cash_account BIGINT;
    v_payable_account BIGINT;
    v_fee_account BIGINT;
    v_entry_id BIGINT;
    v_movement_id INTEGER;
    v_key UUID;
BEGIN
    -- Lock transfer to prevent simultaneous collection
    SELECT *
    INTO v_tx
    FROM public.transactions
    WHERE transaction_id = p_transaction_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Transfer not found';
    END IF;

    IF v_tx.transaction_type <> 'outgoing_transfer'
       OR v_tx.transaction_category <> 'transfer'
       OR v_tx.transaction_status <> 'pending' THEN
        RAISE EXCEPTION
            'Transfer is not pending collection';
    END IF;

    -- Validate employee and branch
    IF NOT EXISTS (
        SELECT 1
        FROM public.users
        WHERE user_id = p_actor_id
          AND is_active = TRUE
          AND branch_id = v_tx.branch_id
    ) THEN
        RAISE EXCEPTION
            'Employee is inactive or belongs to another branch';
    END IF;

    -- USD only in this first version
    SELECT currency_id
    INTO v_usd_id
    FROM public.currencies
    WHERE currency_code = 'USD';

    IF v_usd_id IS NULL
       OR v_tx.from_currency_id <> v_usd_id
       OR v_tx.to_currency_id <> v_usd_id THEN
        RAISE EXCEPTION
            'This collection function supports USD only';
    END IF;

    -- Validate active USD cashbox
    IF NOT EXISTS (
        SELECT 1
        FROM public.cashboxes
        WHERE cashbox_id = p_cashbox_id
          AND branch_id = v_tx.branch_id
          AND currency_id = v_usd_id
          AND is_active = TRUE
    ) THEN
        RAISE EXCEPTION
            'Valid USD cashbox not found';
    END IF;

    -- Read transfer fee
    SELECT td.fee_amount
    INTO v_fee
    FROM public.transfer_details td
    WHERE td.transaction_id = p_transaction_id
      AND td.payout_status = 'pending'
      AND (
          td.fee_currency_id IS NULL
          OR td.fee_currency_id = v_usd_id
      )
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Transfer details missing or fee currency invalid';
    END IF;

    v_total := v_tx.amount + v_fee;

    IF v_total <> ROUND(v_total, 2) THEN
        RAISE EXCEPTION
            'Collection amount must have at most 2 decimals';
    END IF;

    -- Prevent duplicate collection
    IF EXISTS (
        SELECT 1
        FROM public.journal_entries
        WHERE transaction_id = p_transaction_id
    ) OR EXISTS (
        SELECT 1
        FROM public.cashbox_transactions
        WHERE transaction_id = p_transaction_id
    ) THEN
        RAISE EXCEPTION
            'Transfer already has financial records';
    END IF;

    -- Accounting accounts
    SELECT account_id INTO v_cash_account
    FROM public.accounts
    WHERE account_code = '1100' AND is_active = TRUE;

    SELECT account_id INTO v_payable_account
    FROM public.accounts
    WHERE account_code = '2100' AND is_active = TRUE;

    SELECT account_id INTO v_fee_account
    FROM public.accounts
    WHERE account_code = '4200' AND is_active = TRUE;

    IF v_cash_account IS NULL
       OR v_payable_account IS NULL
       OR v_fee_account IS NULL THEN
        RAISE EXCEPTION
            'Required accounting accounts are missing';
    END IF;

    -- Approve transfer before recording cash movement
    UPDATE public.transactions
    SET transaction_status = 'approved'
    WHERE transaction_id = p_transaction_id;

    -- Create draft journal
    INSERT INTO public.journal_entries (
        entry_number,
        branch_id,
        transaction_id,
        created_by,
        description,
        entry_status
    )
    VALUES (
        'FINEX-TRANSFER-COLLECT-' || p_transaction_id,
        v_tx.branch_id,
        p_transaction_id,
        p_actor_id,
        'Outgoing transfer collection',
        'draft'
    )
    RETURNING entry_id INTO v_entry_id;

    -- Stable idempotency key
    v_key := md5(
        'FINEX-TRANSFER-COLLECT-' || p_transaction_id
    )::UUID;

    -- Record cashbox deposit
    v_movement_id := public.record_cashbox_movement(
        p_cashbox_id,
        p_actor_id,
        'deposit'::VARCHAR,
        v_total,
        p_transaction_id,
        v_key,
        'Outgoing transfer amount and fee'
    );

    -- Link cashbox movement to journal
    INSERT INTO public.cashbox_journal_links (
        cashbox_transaction_id,
        journal_entry_id
    )
    VALUES (
        v_movement_id,
        v_entry_id
    );

    -- Debit cash: amount + fee
    INSERT INTO public.journal_entry_lines (
        entry_id, account_id, currency_id,
        debit, credit, exchange_rate,
        debit_usd, credit_usd, description
    )
    VALUES (
        v_entry_id, v_cash_account, v_usd_id,
        v_total, 0, 1,
        v_total, 0, 'Cash received'
    );

    -- Credit transfer payable
    INSERT INTO public.journal_entry_lines (
        entry_id, account_id, currency_id,
        debit, credit, exchange_rate,
        debit_usd, credit_usd, description
    )
    VALUES (
        v_entry_id, v_payable_account, v_usd_id,
        0, v_tx.amount, 1,
        0, v_tx.amount, 'Transfer payable'
    );

    -- Credit fee revenue, if any
    IF v_fee > 0 THEN
        INSERT INTO public.journal_entry_lines (
            entry_id, account_id, currency_id,
            debit, credit, exchange_rate,
            debit_usd, credit_usd, description
        )
        VALUES (
            v_entry_id, v_fee_account, v_usd_id,
            0, v_fee, 1,
            0, v_fee, 'Transfer fee revenue'
        );
    END IF;

    -- Post balanced journal
    UPDATE public.journal_entries
    SET entry_status = 'posted'
    WHERE entry_id = v_entry_id;

    RETURN v_entry_id;
END;
$$;

-- FUNCTION: create_outgoing_transfer(integer, integer, integer, integer, integer, numeric, numeric, character varying, timestamp with time zone)
CREATE FUNCTION public.create_outgoing_transfer(p_branch_id integer, p_user_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee_amount numeric, p_qr_token_hash character varying, p_qr_expires_at timestamp with time zone) RETURNS TABLE(new_transaction_id integer, new_transfer_reference character varying)
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $_$
DECLARE
    v_transaction_id INTEGER;
    v_reference VARCHAR(50);
BEGIN
    -- Required inputs
    IF p_branch_id IS NULL
       OR p_user_id IS NULL
       OR p_customer_id IS NULL
       OR p_beneficiary_id IS NULL
       OR p_currency_id IS NULL THEN
        RAISE EXCEPTION
            'Required transfer data is missing';
    END IF;

    IF p_amount IS NULL OR p_amount <= 0 THEN
        RAISE EXCEPTION
            'Transfer amount must be positive';
    END IF;

    IF p_fee_amount IS NULL OR p_fee_amount < 0 THEN
        RAISE EXCEPTION
            'Invalid transfer fee';
    END IF;

    -- Employee must belong to sending branch
    IF NOT EXISTS (
        SELECT 1
        FROM public.users u
        WHERE u.user_id = p_user_id
          AND u.branch_id = p_branch_id
          AND u.is_active = TRUE
    ) THEN
        RAISE EXCEPTION
            'Invalid employee or branch';
    END IF;

    -- Sender must exist
    IF NOT EXISTS (
        SELECT 1
        FROM public.customers
        WHERE customer_id = p_customer_id
    ) THEN
        RAISE EXCEPTION 'Sender not found';
    END IF;

    -- Beneficiary must exist
    IF NOT EXISTS (
        SELECT 1
        FROM public.beneficiaries
        WHERE beneficiary_id = p_beneficiary_id
          AND customer_id = p_customer_id
    ) THEN
        RAISE EXCEPTION
            'Beneficiary not found for sender';
    END IF;

    -- USD only until multi-currency conversion
    -- is implemented and validated
    IF NOT EXISTS (
        SELECT 1
        FROM public.currencies
        WHERE currency_id = p_currency_id
          AND currency_code = 'USD'
    ) THEN
        RAISE EXCEPTION
            'Only USD transfers are supported currently';
    END IF;

    -- Validate monetary precision
    IF p_amount <> ROUND(p_amount, 2)
       OR p_fee_amount <> ROUND(p_fee_amount, 2) THEN
        RAISE EXCEPTION
            'Amounts must have at most 2 decimals';
    END IF;

    -- Validate QR verification data
    IF p_qr_token_hash IS NULL
       OR p_qr_token_hash !~ '^[0-9a-f]{64}$'
       OR p_qr_expires_at IS NULL
       OR p_qr_expires_at <= CURRENT_TIMESTAMP THEN
        RAISE EXCEPTION
            'Invalid QR verification data';
    END IF;

    -- Generate unique transfer reference
    v_reference :=
        'FX-' || replace(
            pg_catalog.gen_random_uuid()::TEXT,
            '-',
            ''
        );

    -- Create transfer with correct USD values
    INSERT INTO public.transactions (
        branch_id,
        user_id,
        customer_id,
        beneficiary_id,
        transaction_type,
        transaction_category,
        from_currency_id,
        to_currency_id,
        amount,
        amount_usd,
        usd_conversion_rate,
        transaction_status,
        transfer_reference,
        qr_token_hash,
        qr_expires_at
    )
    VALUES (
        p_branch_id,
        p_user_id,
        p_customer_id,
        p_beneficiary_id,
        'outgoing_transfer',
        'transfer',
        p_currency_id,
        p_currency_id,
        p_amount,
        p_amount,
        1,
        'pending',
        v_reference,
        p_qr_token_hash,
        p_qr_expires_at
    )
    RETURNING transaction_id
    INTO v_transaction_id;

    -- Save transfer details and fee
    INSERT INTO public.transfer_details (
        transaction_id,
        fee_amount,
        fee_currency_id,
        sending_branch_id,
        payout_status
    )
    VALUES (
        v_transaction_id,
        p_fee_amount,
        p_currency_id,
        p_branch_id,
        'pending'
    );

    RETURN QUERY
    SELECT v_transaction_id, v_reference;
END;
$_$;

-- FUNCTION: ensure_cashbox_movement_accounted()
CREATE FUNCTION public.ensure_cashbox_movement_accounted() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_journal_id BIGINT;
    v_journal_status VARCHAR;
BEGIN
    SELECT
        je.entry_id,
        je.entry_status
    INTO
        v_journal_id,
        v_journal_status
    FROM public.cashbox_journal_links l
    JOIN public.journal_entries je
        ON je.entry_id = l.journal_entry_id
    WHERE l.cashbox_transaction_id =
          NEW.cashbox_transaction_id;

    IF v_journal_id IS NULL THEN
        RAISE EXCEPTION
            'Cashbox movement % has no accounting journal',
            NEW.cashbox_transaction_id;
    END IF;

    IF v_journal_status IS DISTINCT FROM 'posted' THEN
        RAISE EXCEPTION
            'Cashbox movement % is linked to an unposted journal',
            NEW.cashbox_transaction_id;
    END IF;

    RETURN NULL;
END;
$$;

-- FUNCTION: find_transfer_by_qr(character varying)
CREATE FUNCTION public.find_transfer_by_qr(p_token_hash character varying) RETURNS TABLE(transaction_id integer, transfer_reference character varying, transaction_type character varying, transaction_status character varying, amount numeric, payout_status character varying, paid_at timestamp with time zone)
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'public'
    AS $$
    SELECT
        t.transaction_id,
        t.transfer_reference,
        t.transaction_type,
        t.transaction_status,
        t.amount,
        td.payout_status,
        td.paid_at
    FROM public.transactions t
    LEFT JOIN public.transfer_details td
        ON td.transaction_id = t.transaction_id
    WHERE t.transaction_category = 'transfer'
      AND t.qr_token_hash = p_token_hash
      AND t.qr_expires_at > CURRENT_TIMESTAMP;
$$;

-- FUNCTION: find_transfer_by_reference(character varying)
CREATE FUNCTION public.find_transfer_by_reference(p_reference character varying) RETURNS TABLE(transaction_id integer, transfer_reference character varying, transaction_type character varying, transaction_status character varying, amount numeric, payout_status character varying, paid_at timestamp with time zone)
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'public'
    AS $$
    SELECT
        t.transaction_id,
        t.transfer_reference,
        t.transaction_type,
        t.transaction_status,
        t.amount,
        td.payout_status,
        td.paid_at
    FROM public.transactions t
    LEFT JOIN public.transfer_details td
        ON td.transaction_id = t.transaction_id
    WHERE t.transaction_category = 'transfer'
      AND t.transfer_reference = p_reference;
$$;

-- FUNCTION: finex_api_collect_transfer(integer, integer, integer)
CREATE FUNCTION public.finex_api_collect_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
BEGIN
  IF p_actor_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM public.users WHERE user_id=p_actor_id AND is_active
  ) THEN
    RAISE EXCEPTION 'Unauthorized actor' USING ERRCODE='42501';
  END IF;
  RETURN public.finex_collect_transfer_mc(p_transaction_id,p_cashbox_id,p_actor_id);
END $$;

-- FUNCTION: finex_api_create_transfer(integer, integer, integer, integer, integer, numeric, numeric, character varying, timestamp with time zone)
CREATE FUNCTION public.finex_api_create_transfer(p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
BEGIN
  IF p_actor_id IS NULL OR p_branch_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM public.users
    WHERE user_id=p_actor_id AND branch_id=p_branch_id AND is_active
  ) THEN
    RAISE EXCEPTION 'Unauthorized actor or branch' USING ERRCODE='42501';
  END IF;
  RETURN public.finex_create_transfer_mc(
    p_branch_id,p_actor_id,p_customer_id,p_beneficiary_id,
    p_currency_id,p_amount,p_fee,p_qr_hash,p_qr_expiry
  );
END $$;

-- FUNCTION: finex_api_payout_transfer(integer, integer, integer)
CREATE FUNCTION public.finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
BEGIN
  IF p_actor_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM public.users WHERE user_id=p_actor_id AND is_active
  ) THEN
    RAISE EXCEPTION 'Unauthorized actor' USING ERRCODE='42501';
  END IF;
  RETURN public.finex_payout_transfer_mc(p_transaction_id,p_cashbox_id,p_actor_id);
END $$;

-- FUNCTION: finex_collect_transfer_mc(integer, integer, integer)
CREATE FUNCTION public.finex_collect_transfer_mc(p_tx integer, p_box integer, p_actor integer) RETURNS bigint
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE t record; fee numeric; rate numeric; total numeric; totalusd numeric; feeusd numeric;
 c bigint; payable bigint; revenue bigint; je bigint; movement integer; k uuid;
BEGIN
 SELECT * INTO t FROM public.transactions WHERE transaction_id=p_tx FOR UPDATE;
 IF NOT FOUND OR t.transaction_type<>'outgoing_transfer' OR t.transaction_status<>'pending'
 OR t.transaction_category<>'transfer' THEN RAISE EXCEPTION 'Transfer not pending'; END IF;
 IF t.from_currency_id<>t.to_currency_id OR t.usd_conversion_rate IS NULL OR t.usd_conversion_rate<=0
 THEN RAISE EXCEPTION 'Invalid transfer currency or frozen rate'; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.users WHERE user_id=p_actor AND branch_id=t.branch_id AND is_active)
 THEN RAISE EXCEPTION 'Invalid collection employee'; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.cashboxes WHERE cashbox_id=p_box AND branch_id=t.branch_id
 AND currency_id=t.from_currency_id AND is_active)
 THEN RAISE EXCEPTION 'Wrong collection cashbox currency or branch'; END IF;
 SELECT fee_amount INTO fee FROM public.transfer_details
 WHERE transaction_id=p_tx AND payout_status='pending' AND fee_currency_id=t.from_currency_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Invalid transfer fee currency'; END IF;
 IF EXISTS(SELECT 1 FROM public.journal_entries WHERE transaction_id=p_tx)
 OR EXISTS(SELECT 1 FROM public.cashbox_transactions WHERE transaction_id=p_tx)
 THEN RAISE EXCEPTION 'Already collected'; END IF;
 SELECT account_id INTO c FROM public.accounts WHERE account_code='1100' AND is_active;
 SELECT account_id INTO payable FROM public.accounts WHERE account_code='2100' AND is_active;
 SELECT account_id INTO revenue FROM public.accounts WHERE account_code='4200' AND is_active;
 IF c IS NULL OR payable IS NULL OR revenue IS NULL THEN RAISE EXCEPTION 'Accounting accounts missing'; END IF;
 rate:=t.usd_conversion_rate; total:=t.amount+fee;
 -- Compute fee USD as the difference to ensure exact balancing after rounding.
 totalusd:=round(total*rate,2); feeusd:=totalusd-t.amount_usd;
 IF feeusd<0 THEN RAISE EXCEPTION 'Invalid fee USD rounding'; END IF;
 UPDATE public.transactions SET transaction_status='approved' WHERE transaction_id=p_tx;
 INSERT INTO public.journal_entries(entry_number,branch_id,transaction_id,created_by,description,entry_status)
 VALUES('FINEX-TRANSFER-COLLECT-'||p_tx,t.branch_id,p_tx,p_actor,'Multi-currency transfer collection','draft')
 RETURNING entry_id INTO je;
 k:=md5('FINEX-TRANSFER-COLLECT-'||p_tx)::uuid;
 movement:=public.record_cashbox_movement(p_box,p_actor,'deposit'::varchar,total,p_tx,k,'Multi-currency transfer and fee');
 INSERT INTO public.cashbox_journal_links(cashbox_transaction_id,journal_entry_id) VALUES(movement,je);
 INSERT INTO public.journal_entry_lines(entry_id,account_id,currency_id,debit,credit,exchange_rate,debit_usd,credit_usd,description)
 VALUES (je,c,t.from_currency_id,total,0,rate,totalusd,0,'Received transfer and fee'),
 (je,payable,t.from_currency_id,0,t.amount,rate,0,t.amount_usd,'Transfer liability');
 IF fee>0 THEN
  INSERT INTO public.journal_entry_lines(entry_id,account_id,currency_id,debit,credit,exchange_rate,debit_usd,credit_usd,description)
  VALUES(je,revenue,t.from_currency_id,0,fee,rate,0,feeusd,'Transfer fee');
 END IF;
 UPDATE public.journal_entries SET entry_status='posted' WHERE entry_id=je;
 RETURN je;
END $$;

-- FUNCTION: finex_create_transfer_mc(integer, integer, integer, integer, integer, numeric, numeric, character varying, timestamp with time zone)
CREATE FUNCTION public.finex_create_transfer_mc(p_branch integer, p_actor integer, p_customer integer, p_beneficiary integer, p_currency integer, p_amount numeric, p_fee numeric, p_qr character varying, p_expiry timestamp with time zone) RETURNS integer
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $_$
DECLARE v_rate numeric; v_id integer; v_code text;
BEGIN
 IF p_amount IS NULL OR p_amount<=0 OR p_amount<>round(p_amount,2)
 OR p_fee IS NULL OR p_fee<0 OR p_fee<>round(p_fee,2) THEN
  RAISE EXCEPTION 'Invalid transfer amount or fee'; END IF;
 SELECT currency_code INTO v_code FROM public.currencies WHERE currency_id=p_currency AND is_active;
 IF v_code IS NULL OR v_code NOT IN ('USD','ILS','JOD','EUR') THEN
  RAISE EXCEPTION 'Unsupported or inactive currency'; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.users WHERE user_id=p_actor AND branch_id=p_branch AND is_active)
 THEN RAISE EXCEPTION 'Invalid sender employee'; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.customers WHERE customer_id=p_customer)
 OR NOT EXISTS (SELECT 1 FROM public.beneficiaries WHERE beneficiary_id=p_beneficiary AND customer_id=p_customer)
 THEN RAISE EXCEPTION 'Invalid sender or beneficiary'; END IF;
 IF p_qr IS NULL OR p_qr !~ '^[0-9a-f]{64}$' OR p_expiry IS NULL OR p_expiry<=now()
 THEN RAISE EXCEPTION 'Invalid QR data'; END IF;
 v_rate:=public.get_accounting_usd_rate(p_currency,now());
 IF v_rate IS NULL OR v_rate<=0 THEN RAISE EXCEPTION 'Invalid USD valuation'; END IF;
 INSERT INTO public.transactions
 (branch_id,user_id,customer_id,beneficiary_id,transaction_type,transaction_category,
  from_currency_id,to_currency_id,amount,amount_usd,usd_conversion_rate,
  transaction_status,transfer_reference,qr_token_hash,qr_expires_at)
 VALUES (p_branch,p_actor,p_customer,p_beneficiary,'outgoing_transfer','transfer',
 p_currency,p_currency,p_amount,round(p_amount*v_rate,2),v_rate,'pending',
 'FX-'||replace(gen_random_uuid()::text,'-',''),p_qr,p_expiry)
 RETURNING transaction_id INTO v_id;
 INSERT INTO public.transfer_details(transaction_id,fee_amount,fee_currency_id,sending_branch_id,payout_status)
 VALUES(v_id,p_fee,p_currency,p_branch,'pending');
 RETURN v_id;
END $_$;

-- FUNCTION: finex_payout_transfer_mc(integer, integer, integer)
CREATE FUNCTION public.finex_payout_transfer_mc(p_tx integer, p_box integer, p_actor integer) RETURNS bigint
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE t record; d record; bal numeric; branch integer; payable bigint; cash bigint;
 je bigint; movement integer; k uuid;
BEGIN
 SELECT * INTO t FROM public.transactions WHERE transaction_id=p_tx FOR UPDATE;
 IF NOT FOUND OR t.transaction_type<>'outgoing_transfer' OR t.transaction_category<>'transfer'
 OR t.transaction_status<>'approved' THEN RAISE EXCEPTION 'Transfer not approved for payout'; END IF;
 SELECT * INTO d FROM public.transfer_details WHERE transaction_id=p_tx FOR UPDATE;
 IF NOT FOUND OR d.payout_status<>'pending' THEN RAISE EXCEPTION 'Transfer already paid/cancelled'; END IF;
 IF t.from_currency_id<>t.to_currency_id OR t.usd_conversion_rate<=0 OR t.amount_usd<=0
 THEN RAISE EXCEPTION 'Invalid frozen transfer valuation'; END IF;
 SELECT balance,branch_id INTO bal,branch FROM public.cashboxes
 WHERE cashbox_id=p_box AND currency_id=t.from_currency_id AND is_active FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Wrong payout cashbox currency or inactive box'; END IF;
 IF NOT EXISTS(SELECT 1 FROM public.users WHERE user_id=p_actor AND branch_id=branch AND is_active)
 THEN RAISE EXCEPTION 'Employee does not belong to payout branch'; END IF;
 IF bal<t.amount THEN RAISE EXCEPTION 'Insufficient payout cashbox balance'; END IF;
 IF EXISTS(SELECT 1 FROM public.cashbox_transactions WHERE transaction_id=p_tx AND transaction_type='withdrawal')
 OR EXISTS(SELECT 1 FROM public.journal_entries WHERE transaction_id=p_tx AND entry_number='FINEX-TRANSFER-PAYOUT-'||p_tx)
 THEN RAISE EXCEPTION 'Duplicate payout'; END IF;
 SELECT account_id INTO payable FROM public.accounts WHERE account_code='2100' AND is_active;
 SELECT account_id INTO cash FROM public.accounts WHERE account_code='1100' AND is_active;
 IF payable IS NULL OR cash IS NULL THEN RAISE EXCEPTION 'Accounting accounts missing'; END IF;
 INSERT INTO public.journal_entries(entry_number,branch_id,transaction_id,created_by,description,entry_status)
 VALUES('FINEX-TRANSFER-PAYOUT-'||p_tx,branch,p_tx,p_actor,'Multi-currency transfer payout','draft')
 RETURNING entry_id INTO je;
 k:=md5('FINEX-TRANSFER-PAYOUT-'||p_tx)::uuid;
 -- Cross-branch payout uses a controlled direct movement because the existing
 -- record_cashbox_movement enforces same sending branch. Keep row lock + balance checks.
 INSERT INTO public.cashbox_transactions
 (cashbox_id,transaction_id,user_id,transaction_type,amount,balance_before,balance_after,notes,idempotency_key)
 VALUES(p_box,p_tx,p_actor,'withdrawal',t.amount,bal,bal-t.amount,'Multi-currency payout',k)
 RETURNING cashbox_transaction_id INTO movement;
 UPDATE public.cashboxes SET balance=bal-t.amount,updated_at=now() WHERE cashbox_id=p_box;
 INSERT INTO public.cashbox_journal_links(cashbox_transaction_id,journal_entry_id) VALUES(movement,je);
 INSERT INTO public.journal_entry_lines(entry_id,account_id,currency_id,debit,credit,exchange_rate,debit_usd,credit_usd,description)
 VALUES(je,payable,t.from_currency_id,t.amount,0,t.usd_conversion_rate,t.amount_usd,0,'Transfer liability settled'),
 (je,cash,t.from_currency_id,0,t.amount,t.usd_conversion_rate,0,t.amount_usd,'Paid to beneficiary');
 UPDATE public.journal_entries SET entry_status='posted' WHERE entry_id=je;
 UPDATE public.transfer_details SET payout_status='paid',payout_branch_id=branch,
 payout_cashbox_id=p_box,payout_user_id=p_actor,paid_at=now() WHERE transaction_id=p_tx;
 UPDATE public.transactions SET transaction_status='completed' WHERE transaction_id=p_tx;
 RETURN je;
END $$;

-- FUNCTION: finex_post_customer_voucher_internal(integer, integer, integer, numeric, text, uuid, text)
CREATE FUNCTION public.finex_post_customer_voucher_internal(p_actor_id integer, p_customer_id integer, p_cashbox_id integer, p_amount numeric, p_purpose text, p_idempotency_key uuid, p_description text DEFAULT NULL::text) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
 v_actor record; v_box record; v_balance numeric(20,2);
 v_new_balance numeric(20,2); v_rate numeric; v_usd numeric(20,4);
 v_cash_account bigint; v_customer_account bigint;
 v_entry_id bigint; v_voucher_id bigint; v_movement_id integer;
 v_type varchar(10); v_delta numeric(20,2); v_move_type varchar(12);
 v_existing public.customer_vouchers%ROWTYPE;
BEGIN
 IF current_database() <> 'finex_db' THEN
  RAISE EXCEPTION 'Wrong database';
 END IF;
 IF p_idempotency_key IS NULL OR p_customer_id IS NULL OR p_cashbox_id IS NULL
    OR p_actor_id IS NULL OR p_amount IS NULL OR p_amount <= 0
    OR p_amount <> round(p_amount,2) THEN
  RAISE EXCEPTION 'Invalid voucher input';
 END IF;
 IF p_purpose NOT IN ('customer_deposit','receivable_settlement','customer_withdrawal','credit_advance')
    OR p_purpose IS NULL THEN
  RAISE EXCEPTION 'Invalid voucher purpose';
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_idempotency_key::text,0));
 SELECT * INTO v_existing FROM public.customer_vouchers
 WHERE idempotency_key=p_idempotency_key;
 IF FOUND THEN
  IF v_existing.customer_id<>p_customer_id OR v_existing.cashbox_id<>p_cashbox_id
   OR v_existing.created_by<>p_actor_id OR v_existing.amount<>p_amount
   OR v_existing.voucher_purpose IS DISTINCT FROM p_purpose
   OR v_existing.description IS DISTINCT FROM p_description
   OR v_existing.voucher_status<>'posted' THEN
    RAISE EXCEPTION 'Idempotency key reused with different data or unfinished voucher';
  END IF;
  RETURN v_existing.voucher_id;
 END IF;
 SELECT user_id,branch_id,role,is_active INTO v_actor FROM public.users
 WHERE user_id=p_actor_id;
 IF NOT FOUND OR v_actor.is_active IS DISTINCT FROM true
    OR v_actor.role NOT IN ('manager','employee') THEN
  RAISE EXCEPTION 'Actor not permitted' USING ERRCODE='42501';
 END IF;
 IF p_purpose='credit_advance' AND v_actor.role<>'manager' THEN
  RAISE EXCEPTION 'Manager approval required for customer debt' USING ERRCODE='42501';
 END IF;
 PERFORM 1 FROM public.customers WHERE customer_id=p_customer_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Customer not found'; END IF;
 SELECT cashbox_id,branch_id,currency_id,is_active INTO v_box
 FROM public.cashboxes WHERE cashbox_id=p_cashbox_id FOR UPDATE;
 IF NOT FOUND OR v_box.is_active IS DISTINCT FROM true
    OR v_box.branch_id<>v_actor.branch_id THEN
  RAISE EXCEPTION 'Cashbox inactive or branch mismatch';
 END IF;
 INSERT INTO public.customer_currency_balances(customer_id,currency_id,balance)
 VALUES(p_customer_id,v_box.currency_id,0)
 ON CONFLICT(customer_id,currency_id) DO NOTHING;
 SELECT balance INTO v_balance FROM public.customer_currency_balances
 WHERE customer_id=p_customer_id AND currency_id=v_box.currency_id FOR UPDATE;
 IF p_purpose='customer_deposit' AND v_balance<0 THEN
  RAISE EXCEPTION 'Outstanding debt: settle receivable first';
 ELSIF p_purpose='receivable_settlement' AND (v_balance>=0 OR p_amount>abs(v_balance)) THEN
  RAISE EXCEPTION 'Settlement exceeds customer debt';
 ELSIF p_purpose='customer_withdrawal' AND p_amount>v_balance THEN
  RAISE EXCEPTION 'Insufficient customer credit balance';
 ELSIF p_purpose='credit_advance' AND v_balance>0 THEN
  RAISE EXCEPTION 'Withdraw existing credit first';
 END IF;
 v_type := CASE WHEN p_purpose IN ('customer_deposit','receivable_settlement')
  THEN 'receipt' ELSE 'payment' END;
 v_move_type := CASE WHEN v_type='receipt' THEN 'deposit' ELSE 'withdrawal' END;
 v_delta := CASE WHEN v_type='receipt' THEN p_amount ELSE -p_amount END;
 v_new_balance := v_balance+v_delta;
 SELECT account_id INTO STRICT v_cash_account FROM public.accounts
 WHERE account_code='1100' AND is_active=true;
 SELECT account_id INTO STRICT v_customer_account FROM public.accounts
 WHERE account_code=CASE WHEN p_purpose IN ('receivable_settlement','credit_advance')
  THEN '1300' ELSE '2200' END AND is_active=true;
 v_rate:=public.get_accounting_usd_rate(v_box.currency_id,CURRENT_TIMESTAMP);
 v_usd:=round(p_amount*v_rate,4);
 IF v_usd<=0 THEN RAISE EXCEPTION 'USD accounting amount rounds to zero'; END IF;
 INSERT INTO public.customer_vouchers
  (voucher_type,customer_id,amount,currency_id,branch_id,cashbox_id,created_by,
   description,voucher_status,idempotency_key,voucher_purpose,approved_by)
 VALUES(v_type,p_customer_id,p_amount,v_box.currency_id,v_box.branch_id,p_cashbox_id,
   p_actor_id,p_description,'draft',p_idempotency_key,p_purpose,
   CASE WHEN p_purpose='credit_advance' THEN p_actor_id ELSE NULL END)
 RETURNING voucher_id INTO v_voucher_id;
 INSERT INTO public.journal_entries
  (entry_number,entry_date,branch_id,created_by,description,entry_status)
 VALUES('FINEX-CV-'||v_voucher_id,CURRENT_TIMESTAMP,v_box.branch_id,p_actor_id,
  'Customer voucher '||v_voucher_id||': '||p_purpose,'draft')
 RETURNING entry_id INTO v_entry_id;
 INSERT INTO public.journal_entry_lines
  (entry_id,account_id,currency_id,debit,credit,exchange_rate,debit_usd,credit_usd,description)
 VALUES
  (v_entry_id,v_cash_account,v_box.currency_id,
   CASE WHEN v_type='receipt' THEN p_amount ELSE 0 END,
   CASE WHEN v_type='payment' THEN p_amount ELSE 0 END,
   v_rate,CASE WHEN v_type='receipt' THEN v_usd ELSE 0 END,
   CASE WHEN v_type='payment' THEN v_usd ELSE 0 END,'Cashbox'),
  (v_entry_id,v_customer_account,v_box.currency_id,
   CASE WHEN v_type='payment' THEN p_amount ELSE 0 END,
   CASE WHEN v_type='receipt' THEN p_amount ELSE 0 END,
   v_rate,CASE WHEN v_type='payment' THEN v_usd ELSE 0 END,
   CASE WHEN v_type='receipt' THEN v_usd ELSE 0 END,'Customer balance');
 UPDATE public.journal_entries SET entry_status='posted' WHERE entry_id=v_entry_id;
 v_movement_id:=public.record_cashbox_movement(
  p_cashbox_id,p_actor_id,v_move_type,p_amount,NULL,p_idempotency_key,
  'Customer voucher '||v_voucher_id);
 INSERT INTO public.cashbox_journal_links(cashbox_transaction_id,journal_entry_id)
 VALUES(v_movement_id,v_entry_id);
 UPDATE public.customer_currency_balances SET balance=v_new_balance,updated_at=now()
 WHERE customer_id=p_customer_id AND currency_id=v_box.currency_id;
 INSERT INTO public.customer_ledger_entries
  (voucher_id,customer_id,currency_id,delta,balance_after)
 VALUES(v_voucher_id,p_customer_id,v_box.currency_id,v_delta,v_new_balance);
 UPDATE public.customer_vouchers
 SET voucher_status='posted',journal_entry_id=v_entry_id,
     cashbox_movement_id=v_movement_id,posted_at=now()
 WHERE voucher_id=v_voucher_id;
 RETURN v_voucher_id;
END;
$$;

-- FUNCTION: get_accounting_usd_rate(integer, timestamp with time zone)
CREATE FUNCTION public.get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP) RETURNS numeric
    LANGUAGE plpgsql STABLE
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_currency_code VARCHAR(3);
    v_rate NUMERIC;
BEGIN
    IF p_currency_id IS NULL OR p_at IS NULL THEN
        RAISE EXCEPTION
            'Currency and valuation date are required';
    END IF;

    SELECT currency_code
    INTO v_currency_code
    FROM public.currencies
    WHERE currency_id = p_currency_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Currency not found';
    END IF;

    IF v_currency_code = 'USD' THEN
        RETURN 1;
    END IF;

    SELECT usd_per_unit
    INTO v_rate
    FROM public.accounting_valuation_rates
    WHERE currency_id = p_currency_id
      AND effective_at <= p_at
    ORDER BY effective_at DESC, valuation_id DESC
    LIMIT 1;

    IF v_rate IS NULL THEN
        RAISE EXCEPTION
            'No accounting valuation rate for currency %',
            v_currency_code;
    END IF;

    RETURN v_rate;
END;
$$;

-- FUNCTION: get_exchange_difference_account(numeric)
CREATE FUNCTION public.get_exchange_difference_account(p_difference numeric) RETURNS bigint
    LANGUAGE plpgsql STABLE
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_account_id BIGINT;
    v_account_code VARCHAR;
BEGIN
    IF p_difference IS NULL OR p_difference = 0 THEN
        RETURN NULL;
    END IF;

    IF p_difference > 0 THEN
        v_account_code := '4100';
    ELSE
        v_account_code := '5500';
    END IF;

    SELECT account_id
    INTO v_account_id
    FROM public.accounts
    WHERE account_code = v_account_code
      AND is_active = TRUE;

    IF v_account_id IS NULL THEN
        RAISE EXCEPTION
            'Required exchange difference account % is missing',
            v_account_code;
    END IF;

    RETURN v_account_id;
END;
$$;

-- FUNCTION: insert_accounting_valuation(integer, numeric, timestamp with time zone, integer, text)
CREATE FUNCTION public.insert_accounting_valuation(p_currency_id integer, p_usd_per_unit numeric, p_effective_at timestamp with time zone, p_created_by integer, p_notes text DEFAULT NULL::text) RETURNS bigint
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_valuation_id BIGINT;
BEGIN
    IF p_currency_id IS NULL
       OR p_usd_per_unit IS NULL
       OR p_effective_at IS NULL THEN
        RAISE EXCEPTION
            'Currency, rate and date are required';
    END IF;

    INSERT INTO public.accounting_valuation_rates (
        currency_id,
        usd_per_unit,
        effective_at,
        created_by,
        notes
    )
    VALUES (
        p_currency_id,
        p_usd_per_unit,
        p_effective_at,
        p_created_by,
        p_notes
    )
    RETURNING valuation_id INTO v_valuation_id;

    RETURN v_valuation_id;
END;
$$;

-- FUNCTION: payout_outgoing_transfer_usd(integer, integer, integer)
CREATE FUNCTION public.payout_outgoing_transfer_usd(p_transaction_id integer, p_cashbox_id integer, p_actor_id integer) RETURNS bigint
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
 v_tx record; v_td record; v_balance numeric(18,2); v_branch integer;
 v_usd integer; v_payable bigint; v_cash bigint; v_entry bigint;
 v_move integer; v_key uuid;
BEGIN
 SELECT * INTO v_tx FROM public.transactions
 WHERE transaction_id = p_transaction_id FOR UPDATE;
 IF NOT FOUND OR v_tx.transaction_type <> 'outgoing_transfer'
    OR v_tx.transaction_category <> 'transfer'
    OR v_tx.transaction_status <> 'approved' THEN
    RAISE EXCEPTION 'Transfer not approved for payout';
 END IF;
 SELECT * INTO v_td FROM public.transfer_details
 WHERE transaction_id = p_transaction_id FOR UPDATE;
 IF NOT FOUND OR v_td.payout_status <> 'pending' THEN
    RAISE EXCEPTION 'Transfer already paid/cancelled or details missing';
 END IF;
 SELECT currency_id INTO v_usd FROM public.currencies WHERE currency_code = 'USD';
 IF v_usd IS NULL OR v_tx.from_currency_id <> v_usd OR v_tx.to_currency_id <> v_usd THEN
    RAISE EXCEPTION 'USD transfers only';
 END IF;
 IF v_tx.amount <= 0 OR v_tx.amount <> round(v_tx.amount,2) THEN
    RAISE EXCEPTION 'Invalid payout amount';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM public.users u WHERE u.user_id = p_actor_id
     AND u.is_active AND u.branch_id IS NOT NULL
 ) THEN RAISE EXCEPTION 'Invalid payout employee'; END IF;
 SELECT balance, branch_id INTO v_balance, v_branch
 FROM public.cashboxes
 WHERE cashbox_id = p_cashbox_id AND currency_id = v_usd AND is_active
 FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Active USD payout cashbox not found'; END IF;
 IF NOT EXISTS (
    SELECT 1 FROM public.users WHERE user_id = p_actor_id
      AND is_active AND branch_id = v_branch
 ) THEN RAISE EXCEPTION 'Employee does not belong to payout branch'; END IF;
 IF v_balance < v_tx.amount THEN RAISE EXCEPTION 'Insufficient payout cashbox balance'; END IF;
 IF EXISTS (
   SELECT 1 FROM public.journal_entries
   WHERE transaction_id = p_transaction_id
     AND entry_number = 'FINEX-TRANSFER-PAYOUT-' || p_transaction_id
 ) OR EXISTS (
   SELECT 1 FROM public.cashbox_transactions
   WHERE transaction_id = p_transaction_id AND transaction_type = 'withdrawal'
 ) THEN RAISE EXCEPTION 'Payout already has financial records'; END IF;
 SELECT account_id INTO v_payable FROM public.accounts
 WHERE account_code='2100' AND is_active;
 SELECT account_id INTO v_cash FROM public.accounts
 WHERE account_code='1100' AND is_active;
 IF v_payable IS NULL OR v_cash IS NULL THEN
   RAISE EXCEPTION 'Missing active accounts 2100/1100';
 END IF;
 INSERT INTO public.journal_entries
 (entry_number, branch_id, transaction_id, created_by, description, entry_status)
 VALUES ('FINEX-TRANSFER-PAYOUT-' || p_transaction_id,
         v_branch, p_transaction_id, p_actor_id, 'Outgoing transfer payout', 'draft')
 RETURNING entry_id INTO v_entry;
 v_key := md5('FINEX-TRANSFER-PAYOUT-' || p_transaction_id)::uuid;
 INSERT INTO public.cashbox_transactions
 (cashbox_id, transaction_id, user_id, transaction_type, amount,
  balance_before, balance_after, notes, idempotency_key)
 VALUES (p_cashbox_id, p_transaction_id, p_actor_id, 'withdrawal', v_tx.amount,
         v_balance, v_balance-v_tx.amount, 'Outgoing transfer payout', v_key)
 RETURNING cashbox_transaction_id INTO v_move;
 UPDATE public.cashboxes SET balance=v_balance-v_tx.amount, updated_at=now()
 WHERE cashbox_id=p_cashbox_id;
 INSERT INTO public.cashbox_journal_links(cashbox_transaction_id,journal_entry_id)
 VALUES(v_move,v_entry);
 INSERT INTO public.journal_entry_lines
 (entry_id,account_id,currency_id,debit,credit,exchange_rate,debit_usd,credit_usd,description)
 VALUES
 (v_entry,v_payable,v_usd,v_tx.amount,0,1,v_tx.amount,0,'Transfer payable settled'),
 (v_entry,v_cash,v_usd,0,v_tx.amount,1,0,v_tx.amount,'Cash paid to beneficiary');
 UPDATE public.journal_entries SET entry_status='posted' WHERE entry_id=v_entry;
 UPDATE public.transfer_details
 SET payout_status='paid', payout_branch_id=v_branch,
     payout_cashbox_id=p_cashbox_id, payout_user_id=p_actor_id, paid_at=now()
 WHERE transaction_id=p_transaction_id;
 UPDATE public.transactions SET transaction_status='completed'
 WHERE transaction_id=p_transaction_id;
 RETURN v_entry;
END;
$$;

-- FUNCTION: post_exchange_transaction(integer)
CREATE FUNCTION public.post_exchange_transaction(p_transaction_id integer) RETURNS bigint
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_tx RECORD;
    v_item RECORD;
    v_count INTEGER;
    v_in_count INTEGER;
    v_out_count INTEGER;
    v_cash_account BIGINT;
    v_revenue_account BIGINT;
    v_entry_id BIGINT;
    v_movement_id INTEGER;
    v_rate NUMERIC;
    v_usd NUMERIC(20,4);
    v_debit NUMERIC(20,4) := 0;
    v_credit NUMERIC(20,4) := 0;
    v_difference NUMERIC(20,4);
    v_usd_currency INTEGER;
BEGIN
    -- Lock transaction to prevent concurrent posting.
    SELECT *
    INTO v_tx
    FROM public.transactions
    WHERE transaction_id = p_transaction_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Transaction not found';
    END IF;

    IF v_tx.transaction_type <> 'exchange' THEN
        RAISE EXCEPTION 'Only exchange transactions are supported';
    END IF;

    -- Idempotent replay of an already posted transaction.
    SELECT entry_id
    INTO v_entry_id
    FROM public.journal_entries
    WHERE transaction_id = p_transaction_id;

    IF FOUND THEN
        IF EXISTS (
            SELECT 1
            FROM public.journal_entries
            WHERE entry_id = v_entry_id
              AND entry_status = 'posted'
        ) THEN
            RETURN v_entry_id;
        END IF;

        RAISE EXCEPTION
            'Transaction already has an unposted journal';
    END IF;

    IF v_tx.transaction_status NOT IN ('approved', 'completed') THEN
        RAISE EXCEPTION 'Transaction must be approved or completed';
    END IF;

    SELECT
        COUNT(*),
        COUNT(*) FILTER (WHERE item_type = 'in'),
        COUNT(*) FILTER (WHERE item_type = 'out')
    INTO v_count, v_in_count, v_out_count
    FROM public.transaction_items
    WHERE transaction_id = p_transaction_id;

    IF v_count <> 2 OR v_in_count <> 1 OR v_out_count <> 1 THEN
        RAISE EXCEPTION
            'Exchange requires exactly one IN and one OUT item';
    END IF;

    SELECT account_id
    INTO v_cash_account
    FROM public.accounts
    WHERE account_code = '1100'
      AND is_active = TRUE;

    IF v_cash_account IS NULL THEN
        RAISE EXCEPTION 'Cash account 1100 is missing';
    END IF;

    SELECT account_id
    INTO v_revenue_account
    FROM public.accounts
    WHERE account_code = '4100'
      AND is_active = TRUE;

    IF v_revenue_account IS NULL THEN
        RAISE EXCEPTION 'Exchange revenue account 4100 is missing';
    END IF;

    SELECT currency_id
    INTO v_usd_currency
    FROM public.currencies
    WHERE currency_code = 'USD';

    IF v_usd_currency IS NULL THEN
        RAISE EXCEPTION 'USD currency is missing';
    END IF;

    -- Verify items match the transaction's currencies and amounts.
    IF NOT EXISTS (
        SELECT 1
        FROM public.transaction_items
        WHERE transaction_id = p_transaction_id
          AND item_type = 'out'
          AND currency_id = v_tx.from_currency_id
          AND amount = v_tx.amount
    ) OR NOT EXISTS (
        SELECT 1
        FROM public.transaction_items
        WHERE transaction_id = p_transaction_id
          AND item_type = 'in'
          AND currency_id = v_tx.to_currency_id
          AND amount = v_tx.converted_amount
    ) THEN
        RAISE EXCEPTION
            'Exchange items do not match transaction details';
    END IF;

    INSERT INTO public.journal_entries (
        entry_number,
        entry_date,
        branch_id,
        transaction_id,
        created_by,
        description,
        entry_status
    )
    VALUES (
        'FINEX-TX-' || p_transaction_id,
        CURRENT_TIMESTAMP,
        v_tx.branch_id,
        p_transaction_id,
        v_tx.user_id,
        'Automatic exchange posting',
        'draft'
    )
    RETURNING entry_id INTO v_entry_id;

    -- Process cashboxes in a stable order to reduce deadlocks.
    FOR v_item IN
        SELECT
            ti.item_type,
            ti.currency_id,
            ti.amount,
            cb.cashbox_id
        FROM public.transaction_items ti
        JOIN public.cashboxes cb
          ON cb.currency_id = ti.currency_id
         AND cb.branch_id = v_tx.branch_id
         AND cb.is_active = TRUE
        WHERE ti.transaction_id = p_transaction_id
        ORDER BY cb.cashbox_id
    LOOP
        v_rate := public.get_accounting_usd_rate(
            v_item.currency_id,
            CURRENT_TIMESTAMP
        );

        v_usd := ROUND(v_item.amount * v_rate, 4);

        IF v_usd <= 0 THEN
            RAISE EXCEPTION 'USD valuation is too small';
        END IF;

        v_movement_id := public.record_cashbox_movement(
            v_item.cashbox_id,
            v_tx.user_id,
            CASE
                WHEN v_item.item_type = 'in'
                    THEN 'deposit'
                ELSE 'withdrawal'
            END,
            v_item.amount,
            p_transaction_id,
            md5(
                'FINEX-EXCHANGE-' ||
                p_transaction_id || '-' ||
                v_item.item_type
            )::UUID,
            'Automatic exchange movement'
        );

        INSERT INTO public.cashbox_journal_links (
            cashbox_transaction_id,
            journal_entry_id
        )
        VALUES (v_movement_id, v_entry_id);

        INSERT INTO public.journal_entry_lines (
            entry_id,
            account_id,
            currency_id,
            debit,
            credit,
            exchange_rate,
            debit_usd,
            credit_usd,
            description
        )
        VALUES (
            v_entry_id,
            v_cash_account,
            v_item.currency_id,
            CASE WHEN v_item.item_type = 'in'
                 THEN v_item.amount ELSE 0 END,
            CASE WHEN v_item.item_type = 'out'
                 THEN v_item.amount ELSE 0 END,
            v_rate,
            CASE WHEN v_item.item_type = 'in'
                 THEN v_usd ELSE 0 END,
            CASE WHEN v_item.item_type = 'out'
                 THEN v_usd ELSE 0 END,
            'Exchange cashbox movement'
        );

        IF v_item.item_type = 'in' THEN
            v_debit := v_debit + v_usd;
        ELSE
            v_credit := v_credit + v_usd;
        END IF;
    END LOOP;

    -- Both movements must have been recorded.
    IF (
        SELECT COUNT(*)
        FROM public.cashbox_journal_links
        WHERE journal_entry_id = v_entry_id
    ) <> 2 THEN
        RAISE EXCEPTION
            'Both exchange cashbox movements are required';
    END IF;

    v_difference := v_debit - v_credit;

    -- Balance the journal using the valuation difference.
    IF v_difference <> 0 THEN
        INSERT INTO public.journal_entry_lines (
            entry_id,
            account_id,
            currency_id,
            debit,
            credit,
            exchange_rate,
            debit_usd,
            credit_usd,
            description
        )
        VALUES (
            v_entry_id,
            public.get_exchange_difference_account(v_difference),
            v_usd_currency,
            CASE WHEN v_difference < 0
                 THEN ABS(v_difference) ELSE 0 END,
            CASE WHEN v_difference > 0
                 THEN v_difference ELSE 0 END,
            1,
            CASE WHEN v_difference < 0
                 THEN ABS(v_difference) ELSE 0 END,
            CASE WHEN v_difference > 0
                 THEN v_difference ELSE 0 END,
            'Exchange valuation difference'
        );
    END IF;

    UPDATE public.journal_entries
    SET entry_status = 'posted'
    WHERE entry_id = v_entry_id;

    RETURN v_entry_id;
END;
$$;

-- FUNCTION: prevent_transaction_id_change()
CREATE FUNCTION public.prevent_transaction_id_change() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
BEGIN
    IF NEW.transaction_id IS DISTINCT FROM OLD.transaction_id THEN
        RAISE EXCEPTION
            'Changing transaction_id is forbidden'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: protect_accounting_valuation()
CREATE FUNCTION public.protect_accounting_valuation() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
BEGIN
    RAISE EXCEPTION
        'Historical accounting valuation rates cannot be updated or deleted';
END;
$$;

-- FUNCTION: protect_journal_entry()
CREATE FUNCTION public.protect_journal_entry() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    -- Prevent deleting journal entries
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION
            'Journal entries cannot be deleted';
    END IF;

    -- Posted or reversed entries cannot be modified
    IF OLD.entry_status IN ('posted', 'reversed') THEN
        RAISE EXCEPTION
            'Posted or reversed journal entries cannot be modified';
    END IF;

    -- Only draft -> posted is allowed
    IF NEW.entry_status IS DISTINCT FROM OLD.entry_status
       AND NOT (
           OLD.entry_status = 'draft'
           AND NEW.entry_status = 'posted'
       ) THEN
        RAISE EXCEPTION
            'Invalid journal entry status transition';
    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: protect_posted_journal_lines()
CREATE FUNCTION public.protect_posted_journal_lines() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_entry_id BIGINT;
    v_status VARCHAR(20);
BEGIN
    IF TG_OP = 'INSERT' THEN
        v_entry_id := NEW.entry_id;
    ELSE
        v_entry_id := OLD.entry_id;
    END IF;

    SELECT entry_status
    INTO v_status
    FROM public.journal_entries
    WHERE entry_id = v_entry_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Journal entry does not exist';
    END IF;

    IF v_status IS DISTINCT FROM 'draft' THEN
        RAISE EXCEPTION
            'Cannot modify lines of a non-draft journal entry';
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.entry_id IS DISTINCT FROM OLD.entry_id THEN
            RAISE EXCEPTION
                'Cannot move a journal line to another entry';
        END IF;

        RETURN NEW;

    ELSIF TG_OP = 'DELETE' THEN
        RETURN OLD;

    ELSE
        RETURN NEW;
    END IF;
END;
$$;

-- FUNCTION: protect_transfer_payout()
CREATE FUNCTION public.protect_transfer_payout() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE v_amount numeric;
BEGIN
 IF NEW.transaction_id IS DISTINCT FROM OLD.transaction_id THEN
   RAISE EXCEPTION 'Transfer transaction_id cannot be changed';
 END IF;
 IF OLD.payout_status = 'paid' THEN
   RAISE EXCEPTION 'Paid transfer cannot be modified';
 END IF;
 IF OLD.payout_status = 'cancelled' AND NEW.payout_status IS DISTINCT FROM OLD.payout_status THEN
   RAISE EXCEPTION 'Cancelled transfer cannot be reopened';
 END IF;
 IF NEW.payout_status = 'paid' AND OLD.payout_status <> 'paid' THEN
   IF OLD.payout_status <> 'pending' THEN
     RAISE EXCEPTION 'Invalid payout status transition';
   END IF;
   SELECT amount INTO v_amount FROM public.transactions
    WHERE transaction_id = NEW.transaction_id AND transaction_type = 'outgoing_transfer'
      AND transaction_status = 'approved';
   IF NOT FOUND THEN RAISE EXCEPTION 'Transfer must be approved before payout'; END IF;
   IF NEW.payout_branch_id IS NULL OR NEW.payout_cashbox_id IS NULL
      OR NEW.payout_user_id IS NULL OR NEW.paid_at IS NULL THEN
      RAISE EXCEPTION 'Payout details are required';
   END IF;
   IF NOT EXISTS (
      SELECT 1 FROM public.cashboxes cb
      JOIN public.users u ON u.user_id = NEW.payout_user_id
      WHERE cb.cashbox_id = NEW.payout_cashbox_id
        AND cb.branch_id = NEW.payout_branch_id AND cb.is_active
        AND u.branch_id = cb.branch_id AND u.is_active
   ) THEN RAISE EXCEPTION 'Payout employee/cashbox/branch mismatch'; END IF;
   IF NOT EXISTS (
      SELECT 1 FROM public.journal_entries je
      JOIN public.cashbox_journal_links l ON l.journal_entry_id = je.entry_id
      JOIN public.cashbox_transactions ct ON ct.cashbox_transaction_id = l.cashbox_transaction_id
      WHERE je.transaction_id = NEW.transaction_id
        AND je.entry_number = 'FINEX-TRANSFER-PAYOUT-' || NEW.transaction_id
        AND je.entry_status = 'posted' AND je.branch_id = NEW.payout_branch_id
        AND je.created_by = NEW.payout_user_id
        AND ct.transaction_id = NEW.transaction_id
        AND ct.cashbox_id = NEW.payout_cashbox_id
        AND ct.user_id = NEW.payout_user_id
        AND ct.transaction_type = 'withdrawal' AND ct.amount = v_amount
   ) THEN RAISE EXCEPTION 'Paid status requires posted and linked payout'; END IF;
 END IF;
 RETURN NEW;
END;
$$;

-- FUNCTION: record_cashbox_movement(integer, integer, character varying, numeric, integer, uuid, text)
CREATE FUNCTION public.record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text DEFAULT NULL::text) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_balance NUMERIC(18,2);
    v_new_balance NUMERIC(18,2);
    v_movement_id INTEGER;
    v_existing RECORD;
    v_cashbox_branch INTEGER;
    v_transaction_branch INTEGER;
    v_transaction_status VARCHAR;
BEGIN
    IF p_idempotency_key IS NULL THEN
        RAISE EXCEPTION 'Idempotency key is required';
    END IF;

    IF p_amount IS NULL
       OR p_amount <= 0
       OR p_amount <> ROUND(p_amount, 2) THEN
        RAISE EXCEPTION 'Invalid amount';
    END IF;

    IF p_type IS NULL
       OR p_type NOT IN ('deposit', 'withdrawal') THEN
        RAISE EXCEPTION 'Invalid movement type';
    END IF;

    PERFORM pg_advisory_xact_lock(
        hashtextextended(p_idempotency_key::TEXT, 0)
    );

    SELECT
        cashbox_transaction_id,
        cashbox_id,
        user_id,
        transaction_id,
        transaction_type,
        amount
    INTO v_existing
    FROM public.cashbox_transactions
    WHERE idempotency_key = p_idempotency_key;

    IF FOUND THEN
        IF v_existing.cashbox_id IS DISTINCT FROM p_cashbox_id
           OR v_existing.user_id IS DISTINCT FROM p_user_id
           OR v_existing.transaction_id IS DISTINCT FROM p_transaction_id
           OR v_existing.transaction_type IS DISTINCT FROM p_type
           OR v_existing.amount IS DISTINCT FROM p_amount THEN
            RAISE EXCEPTION 'Idempotency key reused with different data';
        END IF;

        RETURN v_existing.cashbox_transaction_id;
    END IF;

    SELECT balance, branch_id
    INTO v_balance, v_cashbox_branch
    FROM public.cashboxes
    WHERE cashbox_id = p_cashbox_id
      AND is_active = TRUE
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active cashbox not found';
    END IF;

    -- Validate linked transaction before moving money.
    IF p_transaction_id IS NOT NULL THEN
        PERFORM public.validate_cashbox_transaction(
            p_transaction_id,
            v_cashbox_branch
        );
    END IF;

    IF p_type = 'deposit' THEN
        v_new_balance := v_balance + p_amount;
    ELSE
        v_new_balance := v_balance - p_amount;
    END IF;

    IF v_new_balance < 0 THEN
        RAISE EXCEPTION 'Insufficient cashbox balance';
    END IF;

    INSERT INTO public.cashbox_transactions (
        cashbox_id,
        transaction_id,
        user_id,
        transaction_type,
        amount,
        balance_before,
        balance_after,
        notes,
        idempotency_key
    )
    VALUES (
        p_cashbox_id,
        p_transaction_id,
        p_user_id,
        p_type,
        p_amount,
        v_balance,
        v_new_balance,
        p_notes,
        p_idempotency_key
    )
    RETURNING cashbox_transaction_id
    INTO v_movement_id;

    UPDATE public.cashboxes
    SET balance = v_new_balance,
        updated_at = CURRENT_TIMESTAMP
    WHERE cashbox_id = p_cashbox_id;

    RETURN v_movement_id;
END;
$$;


ALTER FUNCTION public.record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text) OWNER TO finex_cashbox_owner;

-- FUNCTION: set_exchange_rate_permission(integer, integer, boolean)
CREATE FUNCTION public.set_exchange_rate_permission(p_manager_id integer, p_employee_id integer, p_allow boolean) RETURNS void
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
DECLARE
    v_old_permission BOOLEAN;
BEGIN
    IF p_allow IS NULL THEN
        RAISE EXCEPTION 'Permission value cannot be NULL';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.users
        WHERE user_id = p_manager_id
          AND role = 'manager'
          AND is_active = TRUE
    ) THEN
        RAISE EXCEPTION 'Active manager required';
    END IF;

    SELECT can_manage_exchange_rates
    INTO v_old_permission
    FROM public.users
    WHERE user_id = p_employee_id
      AND role = 'employee'
      AND is_active = TRUE
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active employee not found';
    END IF;

    IF v_old_permission IS DISTINCT FROM p_allow THEN

        UPDATE public.users
        SET can_manage_exchange_rates = p_allow
        WHERE user_id = p_employee_id;

        INSERT INTO public.audit_logs (
            user_id,
            action,
            entity_type,
            entity_id,
            old_values,
            new_values,
            details
        )
        VALUES (
            p_manager_id,
            CASE
                WHEN p_allow
                THEN 'GRANT_EXCHANGE_RATE_PERMISSION'
                ELSE 'REVOKE_EXCHANGE_RATE_PERMISSION'
            END,
            'user',
            p_employee_id,
            jsonb_build_object(
                'can_manage_exchange_rates',
                v_old_permission
            ),
            jsonb_build_object(
                'can_manage_exchange_rates',
                p_allow
            ),
            'Exchange rate permission changed'
        );
    END IF;
END;
$$;

-- FUNCTION: validate_accounting_valuation()
CREATE FUNCTION public.validate_accounting_valuation() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_currency_code VARCHAR(3);
BEGIN
    SELECT currency_code
    INTO v_currency_code
    FROM public.currencies
    WHERE currency_id = NEW.currency_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Currency not found';
    END IF;

    IF NEW.usd_per_unit IS NULL
       OR NEW.usd_per_unit <= 0 THEN
        RAISE EXCEPTION 'Invalid accounting valuation rate';
    END IF;

    IF v_currency_code = 'USD'
       AND NEW.usd_per_unit <> 1 THEN
        RAISE EXCEPTION
            'USD accounting valuation must equal 1';
    END IF;

    IF NEW.effective_at > CURRENT_TIMESTAMP THEN
        RAISE EXCEPTION
            'Future accounting valuation dates are not allowed';
    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: validate_cashbox_journal_link()
CREATE FUNCTION public.validate_cashbox_journal_link() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_cashbox_branch INTEGER;
    v_journal_branch INTEGER;
    v_movement_transaction INTEGER;
    v_journal_transaction INTEGER;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION
            'Cashbox journal links cannot be modified or deleted directly';
    END IF;

    SELECT
        cb.branch_id,
        ct.transaction_id
    INTO
        v_cashbox_branch,
        v_movement_transaction
    FROM public.cashbox_transactions ct
    JOIN public.cashboxes cb
      ON cb.cashbox_id = ct.cashbox_id
    WHERE ct.cashbox_transaction_id =
          NEW.cashbox_transaction_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Cashbox movement not found';
    END IF;

    SELECT
        branch_id,
        transaction_id
    INTO
        v_journal_branch,
        v_journal_transaction
    FROM public.journal_entries
    WHERE entry_id = NEW.journal_entry_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION
            'Journal entry not found';
    END IF;

    IF v_cashbox_branch IS DISTINCT FROM v_journal_branch THEN
        RAISE EXCEPTION
            'Cashbox movement and journal belong to different branches';
    END IF;

    IF v_movement_transaction IS DISTINCT FROM v_journal_transaction THEN
        RAISE EXCEPTION
            'Movement and journal must reference the same transaction';
    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: validate_cashbox_transaction(integer, integer)
CREATE FUNCTION public.validate_cashbox_transaction(p_transaction_id integer, p_cashbox_branch_id integer) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public', 'pg_temp'
    AS $$
DECLARE
    v_branch_id INTEGER;
    v_status VARCHAR;
BEGIN
    IF p_transaction_id IS NULL THEN
        RETURN;
    END IF;

    SELECT branch_id, transaction_status
    INTO v_branch_id, v_status
    FROM public.transactions
    WHERE transaction_id = p_transaction_id
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Linked transaction not found';
    END IF;

    IF v_branch_id IS DISTINCT FROM p_cashbox_branch_id THEN
        RAISE EXCEPTION
            'Transaction and cashbox belong to different branches';
    END IF;

    IF v_status NOT IN ('approved', 'completed') THEN
        RAISE EXCEPTION
            'Transaction must be approved or completed';
    END IF;
END;
$$;

-- FUNCTION: validate_exchange_rate_priority()
CREATE FUNCTION public.validate_exchange_rate_priority() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_base_priority INTEGER;
    v_quote_priority INTEGER;
BEGIN
    SELECT exchange_priority
    INTO v_base_priority
    FROM public.currencies
    WHERE currency_id = NEW.base_currency_id;

    SELECT exchange_priority
    INTO v_quote_priority
    FROM public.currencies
    WHERE currency_id = NEW.quote_currency_id;

    IF v_base_priority IS NULL
       OR v_quote_priority IS NULL
       OR v_base_priority >= v_quote_priority THEN
        RAISE EXCEPTION
            'Invalid currency pair priority';
    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: validate_journal_posting()
CREATE FUNCTION public.validate_journal_posting() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    total_debit NUMERIC(20, 4);
    total_credit NUMERIC(20, 4);
    line_count INTEGER;
BEGIN

    IF NEW.entry_status = 'posted'
       AND OLD.entry_status <> 'posted' THEN

        SELECT
            COUNT(*),
            SUM(debit_usd),
            SUM(credit_usd)
        INTO
            line_count,
            total_debit,
            total_credit
        FROM journal_entry_lines
        WHERE entry_id = NEW.entry_id;

        IF line_count < 2 THEN
            RAISE EXCEPTION
                'Journal entry must have at least two lines';
        END IF;

        IF EXISTS (
            SELECT 1
            FROM journal_entry_lines
            WHERE entry_id = NEW.entry_id
              AND (
                  debit_usd IS NULL
                  OR credit_usd IS NULL
                  OR (
                      debit > 0 AND (
                          debit_usd <= 0
                          OR credit_usd <> 0
                      )
                  )
                  OR (
                      credit > 0 AND (
                          credit_usd <= 0
                          OR debit_usd <> 0
                      )
                  )
              )
        ) THEN
            RAISE EXCEPTION
                'Invalid USD amounts in journal entry';
        END IF;

        IF total_debit <> total_credit THEN
            RAISE EXCEPTION
                'Unbalanced journal entry: Debit %, Credit %',
                total_debit,
                total_credit;
        END IF;

    END IF;

    RETURN NEW;
END;
$$;

-- FUNCTION: validate_transaction_customer()
CREATE FUNCTION public.validate_transaction_customer() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_threshold NUMERIC;
BEGIN
    IF NEW.transaction_status = 'completed' THEN

        SELECT setting_value::NUMERIC
        INTO v_threshold
        FROM system_settings
        WHERE setting_key =
            'customer_identification_threshold_usd';

        IF v_threshold IS NULL OR v_threshold <= 0 THEN
            RAISE EXCEPTION
                'Customer identification threshold is not configured';
        END IF;

        IF NEW.transaction_category IS NULL
           OR NEW.transaction_category NOT IN
              ('quick', 'cash', 'transfer') THEN
            RAISE EXCEPTION
                'Valid transaction category is required';
        END IF;

        IF NEW.amount_usd IS NULL
           OR NEW.amount_usd <= 0
           OR NEW.usd_conversion_rate IS NULL
           OR NEW.usd_conversion_rate <= 0 THEN
            RAISE EXCEPTION
                'Valid USD amount and conversion rate are required';
        END IF;

        IF (
            NEW.transaction_category IN ('cash', 'transfer')
            OR NEW.amount_usd >= v_threshold
        )
        AND NEW.customer_id IS NULL THEN
            RAISE EXCEPTION
                'Registered customer required for this transaction';
        END IF;

        NEW.customer_verification_required :=
            (
                NEW.transaction_category IN ('cash', 'transfer')
                OR NEW.amount_usd >= v_threshold
            );

    END IF;

    RETURN NEW;
END;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

-- TABLE: accounting_valuation_rates
CREATE TABLE public.accounting_valuation_rates (
    valuation_id bigint NOT NULL,
    currency_id integer NOT NULL,
    usd_per_unit numeric(20,10) NOT NULL,
    effective_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    notes text,
    CONSTRAINT accounting_valuation_rates_usd_per_unit_check CHECK ((usd_per_unit > (0)::numeric))
);

-- SEQUENCE: accounting_valuation_rates_valuation_id_seq
ALTER TABLE public.accounting_valuation_rates ALTER COLUMN valuation_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.accounting_valuation_rates_valuation_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: accounts
CREATE TABLE public.accounts (
    account_id bigint NOT NULL,
    account_code character varying(30) NOT NULL,
    account_name character varying(150) NOT NULL,
    account_type character varying(20) NOT NULL,
    parent_account_id bigint,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_account_type CHECK (((account_type)::text = ANY (ARRAY[('asset'::character varying)::text, ('liability'::character varying)::text, ('equity'::character varying)::text, ('revenue'::character varying)::text, ('expense'::character varying)::text])))
);

-- SEQUENCE: accounts_account_id_seq
CREATE SEQUENCE public.accounts_account_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- SEQUENCE OWNED BY: accounts_account_id_seq
ALTER SEQUENCE public.accounts_account_id_seq OWNED BY public.accounts.account_id;

-- TABLE: ai_anomalies
CREATE TABLE public.ai_anomalies (
    anomaly_id integer NOT NULL,
    transaction_id integer NOT NULL,
    anomaly_type character varying(100) NOT NULL,
    description text NOT NULL,
    severity character varying(20) NOT NULL,
    detection_method character varying(30) DEFAULT 'rule_based'::character varying NOT NULL,
    anomaly_status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    reviewed_by integer,
    review_notes text,
    detected_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    reviewed_at timestamp with time zone,
    CONSTRAINT ai_anomalies_anomaly_status_check CHECK (((anomaly_status)::text = ANY (ARRAY[('pending'::character varying)::text, ('reviewed'::character varying)::text, ('dismissed'::character varying)::text]))),
    CONSTRAINT ai_anomalies_severity_check CHECK (((severity)::text = ANY (ARRAY[('low'::character varying)::text, ('medium'::character varying)::text, ('high'::character varying)::text, ('critical'::character varying)::text]))),
    CONSTRAINT chk_anomaly_review CHECK (((((anomaly_status)::text = 'pending'::text) AND (reviewed_by IS NULL) AND (reviewed_at IS NULL)) OR (((anomaly_status)::text = ANY (ARRAY[('reviewed'::character varying)::text, ('dismissed'::character varying)::text])) AND (reviewed_by IS NOT NULL) AND (reviewed_at IS NOT NULL))))
);

-- SEQUENCE: ai_anomalies_anomaly_id_seq
ALTER TABLE public.ai_anomalies ALTER COLUMN anomaly_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ai_anomalies_anomaly_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: ai_predictions
CREATE TABLE public.ai_predictions (
    prediction_id integer NOT NULL,
    base_currency_id integer NOT NULL,
    quote_currency_id integer NOT NULL,
    prediction_days integer DEFAULT 1 NOT NULL,
    predicted_direction character varying(20) NOT NULL,
    confidence_score numeric(5,2),
    model_name character varying(100),
    news_impact character varying(20),
    explanation text,
    predicted_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    target_date date NOT NULL,
    CONSTRAINT ai_predictions_confidence_score_check CHECK (((confidence_score >= (0)::numeric) AND (confidence_score <= (100)::numeric))),
    CONSTRAINT ai_predictions_news_impact_check CHECK (((news_impact)::text = ANY (ARRAY[('positive'::character varying)::text, ('negative'::character varying)::text, ('neutral'::character varying)::text]))),
    CONSTRAINT ai_predictions_predicted_direction_check CHECK (((predicted_direction)::text = ANY (ARRAY[('up'::character varying)::text, ('down'::character varying)::text, ('stable'::character varying)::text]))),
    CONSTRAINT ai_predictions_prediction_days_check CHECK ((prediction_days = ANY (ARRAY[1, 2]))),
    CONSTRAINT chk_prediction_different_currencies CHECK ((base_currency_id <> quote_currency_id))
);

-- SEQUENCE: ai_predictions_prediction_id_seq
ALTER TABLE public.ai_predictions ALTER COLUMN prediction_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.ai_predictions_prediction_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: approvals
CREATE TABLE public.approvals (
    approval_id integer NOT NULL,
    transaction_id integer NOT NULL,
    requested_by integer NOT NULL,
    reviewed_by integer,
    approval_status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    request_reason text,
    review_notes text,
    requested_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    reviewed_at timestamp with time zone,
    CONSTRAINT approvals_approval_status_check CHECK (((approval_status)::text = ANY (ARRAY[('pending'::character varying)::text, ('approved'::character varying)::text, ('rejected'::character varying)::text]))),
    CONSTRAINT chk_approval_review CHECK (((((approval_status)::text = 'pending'::text) AND (reviewed_by IS NULL) AND (reviewed_at IS NULL)) OR (((approval_status)::text = ANY (ARRAY[('approved'::character varying)::text, ('rejected'::character varying)::text])) AND (reviewed_by IS NOT NULL) AND (reviewed_at IS NOT NULL))))
);

-- SEQUENCE: approvals_approval_id_seq
ALTER TABLE public.approvals ALTER COLUMN approval_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.approvals_approval_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: attendance
CREATE TABLE public.attendance (
    attendance_id integer NOT NULL,
    user_id integer NOT NULL,
    branch_id integer NOT NULL,
    check_in timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    check_out timestamp with time zone,
    attendance_status character varying(20) DEFAULT 'present'::character varying NOT NULL,
    check_in_latitude numeric(10,7),
    check_in_longitude numeric(10,7),
    notes text,
    CONSTRAINT attendance_attendance_status_check CHECK (((attendance_status)::text = ANY (ARRAY[('present'::character varying)::text, ('late'::character varying)::text, ('absent'::character varying)::text]))),
    CONSTRAINT chk_attendance_latitude CHECK (((check_in_latitude >= ('-90'::integer)::numeric) AND (check_in_latitude <= (90)::numeric))),
    CONSTRAINT chk_attendance_longitude CHECK (((check_in_longitude >= ('-180'::integer)::numeric) AND (check_in_longitude <= (180)::numeric))),
    CONSTRAINT chk_attendance_times CHECK (((check_out IS NULL) OR (check_out >= check_in)))
);

-- SEQUENCE: attendance_attendance_id_seq
ALTER TABLE public.attendance ALTER COLUMN attendance_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.attendance_attendance_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: audit_logs
CREATE TABLE public.audit_logs (
    audit_id integer NOT NULL,
    user_id integer,
    transaction_id integer,
    action character varying(100) NOT NULL,
    entity_type character varying(100),
    entity_id integer,
    old_values jsonb,
    new_values jsonb,
    ip_address inet,
    details text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);

-- SEQUENCE: audit_logs_audit_id_seq
ALTER TABLE public.audit_logs ALTER COLUMN audit_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.audit_logs_audit_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: auth_refresh_tokens
CREATE TABLE public.auth_refresh_tokens (
    token_id bigint NOT NULL,
    user_id integer NOT NULL,
    token_hash character varying NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    replaced_by_token_id bigint,
    CONSTRAINT chk_refresh_token_expiry CHECK ((expires_at > created_at)),
    CONSTRAINT chk_refresh_token_hash CHECK (((token_hash)::text ~ '^[0-9a-f]{64}$'::text))
);

-- SEQUENCE: auth_refresh_tokens_token_id_seq
ALTER TABLE public.auth_refresh_tokens ALTER COLUMN token_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.auth_refresh_tokens_token_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: beneficiaries
CREATE TABLE public.beneficiaries (
    beneficiary_id integer NOT NULL,
    customer_id integer NOT NULL,
    full_name_ar character varying(200) NOT NULL,
    full_name_en character varying(200),
    phone character varying(30),
    country character varying(100) DEFAULT 'Palestine'::character varying NOT NULL,
    city character varying(100),
    address character varying(255),
    document_type character varying(50),
    document_number character varying(50),
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT chk_beneficiary_document CHECK (((document_number IS NULL) OR (document_type IS NULL) OR (((document_type)::text = 'palestinian_id'::text) AND ((document_number)::text ~ '^[0-9]{9}$'::text)) OR (((document_type)::text = 'passport'::text) AND ((document_number)::text ~ '^[A-Za-z0-9]+$'::text)) OR (((document_type)::text = 'other'::text) AND (length(TRIM(BOTH FROM document_number)) > 0)))),
    CONSTRAINT chk_beneficiary_name CHECK ((length(TRIM(BOTH FROM full_name_ar)) > 0))
);

-- SEQUENCE: beneficiaries_beneficiary_id_seq
ALTER TABLE public.beneficiaries ALTER COLUMN beneficiary_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.beneficiaries_beneficiary_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: branches
CREATE TABLE public.branches (
    branch_id integer NOT NULL,
    branch_name character varying(100) NOT NULL,
    location character varying(255),
    phone character varying(20),
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP
);

-- SEQUENCE: branches_branch_id_seq
ALTER TABLE public.branches ALTER COLUMN branch_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.branches_branch_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: cashbox_journal_links
CREATE TABLE public.cashbox_journal_links (
    link_id bigint NOT NULL,
    cashbox_transaction_id integer NOT NULL,
    journal_entry_id bigint NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);

-- SEQUENCE: cashbox_journal_links_link_id_seq
ALTER TABLE public.cashbox_journal_links ALTER COLUMN link_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.cashbox_journal_links_link_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: cashbox_transactions
CREATE TABLE public.cashbox_transactions (
    cashbox_transaction_id integer NOT NULL,
    cashbox_id integer NOT NULL,
    transaction_id integer,
    user_id integer NOT NULL,
    transaction_type character varying(20) NOT NULL,
    amount numeric(18,2) NOT NULL,
    balance_before numeric(18,2) NOT NULL,
    balance_after numeric(18,2) NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    idempotency_key uuid,
    CONSTRAINT cashbox_transactions_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT cashbox_transactions_transaction_type_check CHECK (((transaction_type)::text = ANY (ARRAY[('deposit'::character varying)::text, ('withdrawal'::character varying)::text]))),
    CONSTRAINT chk_cashbox_transaction_amount CHECK (((((transaction_type)::text = 'deposit'::text) AND (balance_after = (balance_before + amount))) OR (((transaction_type)::text = 'withdrawal'::text) AND (balance_after = (balance_before - amount))))),
    CONSTRAINT chk_cashbox_transaction_balances CHECK (((balance_before >= (0)::numeric) AND (balance_after >= (0)::numeric)))
);

-- SEQUENCE: cashbox_transactions_cashbox_transaction_id_seq
ALTER TABLE public.cashbox_transactions ALTER COLUMN cashbox_transaction_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.cashbox_transactions_cashbox_transaction_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: cashboxes
CREATE TABLE public.cashboxes (
    cashbox_id integer NOT NULL,
    branch_id integer NOT NULL,
    currency_id integer NOT NULL,
    balance numeric(18,2) DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT chk_cashbox_balance CHECK ((balance >= (0)::numeric))
);

-- SEQUENCE: cashboxes_cashbox_id_seq
ALTER TABLE public.cashboxes ALTER COLUMN cashbox_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.cashboxes_cashbox_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: currencies
CREATE TABLE public.currencies (
    currency_id integer NOT NULL,
    currency_code character varying(3) NOT NULL,
    currency_name character varying(100) NOT NULL,
    currency_symbol character varying(10),
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    exchange_priority integer,
    CONSTRAINT chk_exchange_priority_positive CHECK (((exchange_priority IS NOT NULL) AND (exchange_priority > 0))),
    CONSTRAINT chk_fixed_currency_priority CHECK (((((currency_code)::text = 'USD'::text) AND (exchange_priority = 1)) OR (((currency_code)::text = 'JOD'::text) AND (exchange_priority = 2)) OR (((currency_code)::text = 'EUR'::text) AND (exchange_priority = 3)) OR (((currency_code)::text = 'ILS'::text) AND (exchange_priority = 4))))
);

-- SEQUENCE: currencies_currency_id_seq
ALTER TABLE public.currencies ALTER COLUMN currency_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.currencies_currency_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: customer_currency_balances
CREATE TABLE public.customer_currency_balances (
    balance numeric(20,2) DEFAULT 0 NOT NULL,
    currency_id integer NOT NULL,
    customer_id integer NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

-- TABLE: customer_ledger_entries
CREATE TABLE public.customer_ledger_entries (
    balance_after numeric(20,2) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    currency_id integer NOT NULL,
    customer_id integer NOT NULL,
    delta numeric(20,2) NOT NULL,
    ledger_id bigint NOT NULL,
    voucher_id bigint NOT NULL,
    CONSTRAINT customer_ledger_entries_delta_check CHECK ((delta <> (0)::numeric))
);

-- SEQUENCE: customer_ledger_entries_ledger_id_seq
ALTER TABLE public.customer_ledger_entries ALTER COLUMN ledger_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.customer_ledger_entries_ledger_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: customer_vouchers
CREATE TABLE public.customer_vouchers (
    amount numeric(18,4) NOT NULL,
    approved_by integer,
    branch_id integer NOT NULL,
    cashbox_id integer NOT NULL,
    cashbox_movement_id integer,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    created_by integer NOT NULL,
    currency_id integer NOT NULL,
    customer_id integer NOT NULL,
    description text,
    idempotency_key uuid NOT NULL,
    journal_entry_id bigint,
    posted_at timestamp with time zone,
    voucher_id bigint NOT NULL,
    voucher_purpose character varying(32),
    voucher_status character varying(20) DEFAULT 'draft'::character varying NOT NULL,
    voucher_type character varying(10) NOT NULL,
    CONSTRAINT customer_vouchers_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT customer_vouchers_voucher_status_check CHECK (((voucher_status)::text = ANY (ARRAY[('draft'::character varying)::text, ('posted'::character varying)::text]))),
    CONSTRAINT customer_vouchers_voucher_type_check CHECK (((voucher_type)::text = ANY (ARRAY[('receipt'::character varying)::text, ('payment'::character varying)::text]))),
    CONSTRAINT voucher_posting_consistency CHECK (((((voucher_status)::text = 'draft'::text) AND (journal_entry_id IS NULL) AND (posted_at IS NULL) AND (cashbox_movement_id IS NULL)) OR (((voucher_status)::text = 'posted'::text) AND (journal_entry_id IS NOT NULL) AND (posted_at IS NOT NULL) AND (cashbox_movement_id IS NOT NULL)))),
    CONSTRAINT voucher_purpose_valid CHECK (((voucher_purpose)::text = ANY (ARRAY[('customer_deposit'::character varying)::text, ('receivable_settlement'::character varying)::text, ('customer_withdrawal'::character varying)::text, ('credit_advance'::character varying)::text])))
);

-- SEQUENCE: customer_vouchers_voucher_id_seq
ALTER TABLE public.customer_vouchers ALTER COLUMN voucher_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.customer_vouchers_voucher_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: customers
CREATE TABLE public.customers (
    customer_id integer NOT NULL,
    full_name_ar character varying(200),
    full_name_en character varying(200),
    street character varying(200),
    city character varying(100),
    phone character varying(30),
    country character varying(100) DEFAULT 'Palestine'::character varying,
    work_sector character varying(150),
    customer_status character varying(50),
    document_type character varying(50),
    document_number character varying(50),
    document_image_path text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT customers_ar_name_required CHECK (((full_name_ar IS NOT NULL) AND (length(TRIM(BOTH FROM full_name_ar)) > 0))),
    CONSTRAINT customers_document_check CHECK (((document_type IS NOT NULL) AND (document_number IS NOT NULL) AND ((((document_type)::text = 'palestinian_id'::text) AND ((document_number)::text ~ '^[0-9]{9}$'::text)) OR (((document_type)::text = 'passport'::text) AND ((document_number)::text ~ '^[A-Za-z0-9]+$'::text)) OR (((document_type)::text = 'other'::text) AND (length(TRIM(BOTH FROM document_number)) > 0))))),
    CONSTRAINT customers_status_check CHECK (((customer_status)::text = ANY (ARRAY[('regular'::character varying)::text, ('occasional'::character varying)::text, ('walk_in'::character varying)::text, ('former'::character varying)::text])))
);

-- SEQUENCE: customers_customer_id_seq
ALTER TABLE public.customers ALTER COLUMN customer_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.customers_customer_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: exchange_rate_history
CREATE TABLE public.exchange_rate_history (
    history_id bigint NOT NULL,
    rate_id integer NOT NULL,
    base_currency_id integer NOT NULL,
    quote_currency_id integer NOT NULL,
    old_buy_rate numeric,
    old_sell_rate numeric,
    new_buy_rate numeric NOT NULL,
    new_sell_rate numeric NOT NULL,
    changed_by integer NOT NULL,
    changed_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    change_type character varying NOT NULL,
    CONSTRAINT exchange_rate_history_change_type_check CHECK (((change_type)::text = ANY (ARRAY[('INSERT'::character varying)::text, ('UPDATE'::character varying)::text]))),
    CONSTRAINT exchange_rate_history_check CHECK (((new_buy_rate > (0)::numeric) AND (new_sell_rate > (0)::numeric)))
);

-- SEQUENCE: exchange_rate_history_history_id_seq
ALTER TABLE public.exchange_rate_history ALTER COLUMN history_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.exchange_rate_history_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: exchange_rates
CREATE TABLE public.exchange_rates (
    rate_id integer NOT NULL,
    base_currency_id integer NOT NULL,
    quote_currency_id integer NOT NULL,
    buy_rate numeric(18,8) NOT NULL,
    sell_rate numeric(18,8) NOT NULL,
    updated_by integer NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT chk_different_currencies CHECK ((base_currency_id <> quote_currency_id)),
    CONSTRAINT chk_positive_rates CHECK (((buy_rate > (0)::numeric) AND (sell_rate > (0)::numeric)))
);

-- SEQUENCE: exchange_rates_rate_id_seq
ALTER TABLE public.exchange_rates ALTER COLUMN rate_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.exchange_rates_rate_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: expenses
CREATE TABLE public.expenses (
    expense_id bigint NOT NULL,
    branch_id bigint NOT NULL,
    account_id bigint NOT NULL,
    currency_id bigint NOT NULL,
    amount numeric(18,4) NOT NULL,
    expense_date date DEFAULT CURRENT_DATE NOT NULL,
    description text,
    payment_method character varying(20) DEFAULT 'cash'::character varying NOT NULL,
    cashbox_id bigint,
    journal_entry_id bigint,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_expense_amount CHECK ((amount > (0)::numeric)),
    CONSTRAINT chk_expense_cashbox CHECK ((((payment_method)::text <> 'cash'::text) OR (cashbox_id IS NOT NULL))),
    CONSTRAINT chk_expense_payment_method CHECK (((payment_method)::text = ANY (ARRAY[('cash'::character varying)::text, ('bank'::character varying)::text, ('other'::character varying)::text])))
);

-- SEQUENCE: expenses_expense_id_seq
CREATE SEQUENCE public.expenses_expense_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- SEQUENCE OWNED BY: expenses_expense_id_seq
ALTER SEQUENCE public.expenses_expense_id_seq OWNED BY public.expenses.expense_id;

-- TABLE: journal_entries
CREATE TABLE public.journal_entries (
    entry_id bigint NOT NULL,
    entry_number character varying(50) NOT NULL,
    entry_date timestamp with time zone DEFAULT now() NOT NULL,
    branch_id bigint,
    transaction_id bigint,
    created_by bigint,
    description text,
    entry_status character varying(20) DEFAULT 'draft'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_entry_status CHECK (((entry_status)::text = ANY (ARRAY[('draft'::character varying)::text, ('posted'::character varying)::text, ('reversed'::character varying)::text])))
);

-- SEQUENCE: journal_entries_entry_id_seq
CREATE SEQUENCE public.journal_entries_entry_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- SEQUENCE OWNED BY: journal_entries_entry_id_seq
ALTER SEQUENCE public.journal_entries_entry_id_seq OWNED BY public.journal_entries.entry_id;

-- TABLE: journal_entry_lines
CREATE TABLE public.journal_entry_lines (
    line_id bigint NOT NULL,
    entry_id bigint NOT NULL,
    account_id bigint NOT NULL,
    currency_id bigint NOT NULL,
    debit numeric(18,4) DEFAULT 0 NOT NULL,
    credit numeric(18,4) DEFAULT 0 NOT NULL,
    exchange_rate numeric(18,8) DEFAULT 1 NOT NULL,
    description text,
    debit_usd numeric(20,4),
    credit_usd numeric(20,4),
    CONSTRAINT chk_journal_exchange_rate CHECK ((exchange_rate > (0)::numeric)),
    CONSTRAINT chk_journal_line_amounts CHECK (((debit >= (0)::numeric) AND (credit >= (0)::numeric) AND (((debit > (0)::numeric) AND (credit = (0)::numeric)) OR ((credit > (0)::numeric) AND (debit = (0)::numeric))))),
    CONSTRAINT chk_journal_usd_amounts CHECK ((((debit_usd IS NULL) OR (debit_usd >= (0)::numeric)) AND ((credit_usd IS NULL) OR (credit_usd >= (0)::numeric))))
);

-- SEQUENCE: journal_entry_lines_line_id_seq
CREATE SEQUENCE public.journal_entry_lines_line_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

-- SEQUENCE OWNED BY: journal_entry_lines_line_id_seq
ALTER SEQUENCE public.journal_entry_lines_line_id_seq OWNED BY public.journal_entry_lines.line_id;

-- TABLE: notifications
CREATE TABLE public.notifications (
    notification_id integer NOT NULL,
    user_id integer NOT NULL,
    transaction_id integer,
    title character varying(200) NOT NULL,
    message text NOT NULL,
    notification_type character varying(30) DEFAULT 'general'::character varying NOT NULL,
    is_read boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    read_at timestamp with time zone,
    CONSTRAINT chk_notification_read_time CHECK ((((is_read = false) AND (read_at IS NULL)) OR ((is_read = true) AND (read_at IS NOT NULL)))),
    CONSTRAINT notifications_notification_type_check CHECK (((notification_type)::text = ANY (ARRAY[('general'::character varying)::text, ('approval_request'::character varying)::text, ('approval_result'::character varying)::text, ('ai_alert'::character varying)::text, ('system'::character varying)::text])))
);

-- SEQUENCE: notifications_notification_id_seq
ALTER TABLE public.notifications ALTER COLUMN notification_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.notifications_notification_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: system_settings
CREATE TABLE public.system_settings (
    setting_key character varying(100) NOT NULL,
    setting_value text NOT NULL,
    description text,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

-- TABLE: transaction_items
CREATE TABLE public.transaction_items (
    item_id integer NOT NULL,
    transaction_id integer NOT NULL,
    currency_id integer NOT NULL,
    item_type character varying(20) NOT NULL,
    amount numeric(18,2) NOT NULL,
    exchange_rate numeric(18,8),
    notes text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    CONSTRAINT transaction_items_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT transaction_items_exchange_rate_check CHECK ((exchange_rate > (0)::numeric)),
    CONSTRAINT transaction_items_item_type_check CHECK (((item_type)::text = ANY (ARRAY[('in'::character varying)::text, ('out'::character varying)::text])))
);

-- SEQUENCE: transaction_items_item_id_seq
ALTER TABLE public.transaction_items ALTER COLUMN item_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.transaction_items_item_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: transactions
CREATE TABLE public.transactions (
    transaction_id integer NOT NULL,
    branch_id integer NOT NULL,
    user_id integer NOT NULL,
    customer_id integer,
    beneficiary_id integer,
    transaction_type character varying(30) NOT NULL,
    from_currency_id integer NOT NULL,
    to_currency_id integer NOT NULL,
    amount numeric(18,2) NOT NULL,
    exchange_rate numeric(18,8),
    converted_amount numeric(18,2),
    transaction_status character varying(30) DEFAULT 'pending'::character varying NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    transaction_category character varying(20) DEFAULT 'quick'::character varying,
    transfer_reference character varying(50),
    qr_token_hash character varying(64),
    qr_expires_at timestamp with time zone,
    invoice_number character varying(50),
    invoice_issued_at timestamp with time zone,
    amount_usd numeric(20,4),
    usd_conversion_rate numeric(20,8),
    customer_verification_required boolean,
    CONSTRAINT chk_cash_invoice_fields CHECK ((((transaction_category)::text = 'cash'::text) OR ((invoice_number IS NULL) AND (invoice_issued_at IS NULL)))),
    CONSTRAINT chk_transaction_category CHECK ((((transaction_category)::text = ANY (ARRAY[('quick'::character varying)::text, ('cash'::character varying)::text, ('transfer'::character varying)::text])) AND (((transaction_category)::text <> 'cash'::text) OR (customer_id IS NOT NULL)) AND (((transaction_category)::text <> 'transfer'::text) OR (customer_id IS NOT NULL)) AND (((transaction_category)::text <> 'transfer'::text) OR ((transaction_type)::text = ANY (ARRAY[('incoming_transfer'::character varying)::text, ('outgoing_transfer'::character varying)::text]))) AND (((transaction_category)::text = 'transfer'::text) OR ((transaction_type)::text = 'exchange'::text)))),
    CONSTRAINT chk_transaction_usd_values CHECK ((((amount_usd IS NULL) OR (amount_usd >= (0)::numeric)) AND ((usd_conversion_rate IS NULL) OR (usd_conversion_rate > (0)::numeric)))),
    CONSTRAINT chk_transfer_qr_fields CHECK ((((transaction_category)::text = 'transfer'::text) OR ((transfer_reference IS NULL) AND (qr_token_hash IS NULL) AND (qr_expires_at IS NULL)))),
    CONSTRAINT transactions_amount_check CHECK ((amount > (0)::numeric)),
    CONSTRAINT transactions_converted_amount_check CHECK ((converted_amount >= (0)::numeric)),
    CONSTRAINT transactions_exchange_rate_check CHECK ((exchange_rate > (0)::numeric)),
    CONSTRAINT transactions_transaction_status_check CHECK (((transaction_status)::text = ANY (ARRAY[('pending'::character varying)::text, ('approved'::character varying)::text, ('rejected'::character varying)::text, ('completed'::character varying)::text, ('cancelled'::character varying)::text]))),
    CONSTRAINT transactions_transaction_type_check CHECK (((transaction_type)::text = ANY (ARRAY[('exchange'::character varying)::text, ('incoming_transfer'::character varying)::text, ('outgoing_transfer'::character varying)::text])))
);

-- SEQUENCE: transactions_transaction_id_seq
ALTER TABLE public.transactions ALTER COLUMN transaction_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.transactions_transaction_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: transfer_details
CREATE TABLE public.transfer_details (
    transfer_id bigint NOT NULL,
    transaction_id integer NOT NULL,
    fee_amount numeric DEFAULT 0 NOT NULL,
    fee_currency_id integer,
    sending_branch_id integer NOT NULL,
    payout_branch_id integer,
    payout_cashbox_id integer,
    payout_user_id integer,
    payout_status character varying DEFAULT 'pending'::character varying NOT NULL,
    paid_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_transfer_payout_consistency CHECK (((((payout_status)::text = 'paid'::text) AND (payout_branch_id IS NOT NULL) AND (payout_cashbox_id IS NOT NULL) AND (payout_user_id IS NOT NULL) AND (paid_at IS NOT NULL)) OR (((payout_status)::text <> 'paid'::text) AND (paid_at IS NULL)))),
    CONSTRAINT transfer_details_fee_amount_check CHECK ((fee_amount >= (0)::numeric)),
    CONSTRAINT transfer_details_payout_status_check CHECK (((payout_status)::text = ANY (ARRAY[('pending'::character varying)::text, ('paid'::character varying)::text, ('cancelled'::character varying)::text])))
);

-- SEQUENCE: transfer_details_transfer_id_seq
ALTER TABLE public.transfer_details ALTER COLUMN transfer_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.transfer_details_transfer_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- TABLE: users
CREATE TABLE public.users (
    user_id integer NOT NULL,
    branch_id integer NOT NULL,
    full_name character varying(150) NOT NULL,
    username character varying(100) NOT NULL,
    password_hash character varying(255) NOT NULL,
    role character varying(20) NOT NULL,
    phone character varying(20),
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    can_manage_exchange_rates boolean DEFAULT false NOT NULL,
    CONSTRAINT users_role_check CHECK (((role)::text = ANY (ARRAY[('manager'::character varying)::text, ('employee'::character varying)::text])))
);

-- SEQUENCE: users_user_id_seq
ALTER TABLE public.users ALTER COLUMN user_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.users_user_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);

-- VIEW: v_cashbox_accounting_audit
CREATE VIEW public.v_cashbox_accounting_audit AS
 SELECT ct.cashbox_transaction_id,
    ct.transaction_id,
    ct.cashbox_id,
    cb.branch_id AS cashbox_branch_id,
    ct.transaction_type,
    ct.amount,
    ct.created_at AS movement_date,
    l.journal_entry_id,
    je.entry_status AS journal_status,
    je.branch_id AS journal_branch_id,
        CASE
            WHEN (l.journal_entry_id IS NULL) THEN 'MISSING_JOURNAL'::text
            WHEN ((je.entry_status)::text <> 'posted'::text) THEN 'JOURNAL_NOT_POSTED'::text
            WHEN (je.branch_id IS DISTINCT FROM cb.branch_id) THEN 'BRANCH_MISMATCH'::text
            ELSE 'LINKED'::text
        END AS accounting_status
   FROM (((public.cashbox_transactions ct
     JOIN public.cashboxes cb ON ((cb.cashbox_id = ct.cashbox_id)))
     LEFT JOIN public.cashbox_journal_links l ON ((l.cashbox_transaction_id = ct.cashbox_transaction_id)))
     LEFT JOIN public.journal_entries je ON ((je.entry_id = l.journal_entry_id)));

-- VIEW: v_finex_trial_balance_usd
CREATE VIEW public.v_finex_trial_balance_usd AS
 SELECT a.account_id,
    a.account_code,
    a.account_name,
    a.account_type,
    (COALESCE(sum(l.debit_usd), (0)::numeric))::numeric(20,4) AS total_debit_usd,
    (COALESCE(sum(l.credit_usd), (0)::numeric))::numeric(20,4) AS total_credit_usd,
    ((COALESCE(sum(l.debit_usd), (0)::numeric) - COALESCE(sum(l.credit_usd), (0)::numeric)))::numeric(20,4) AS net_debit_usd
   FROM (public.accounts a
     LEFT JOIN (public.journal_entry_lines l
     JOIN public.journal_entries j ON (((j.entry_id = l.entry_id) AND ((j.entry_status)::text = 'posted'::text)))) ON ((l.account_id = a.account_id)))
  GROUP BY a.account_id, a.account_code, a.account_name, a.account_type;

-- VIEW: v_finex_balance_sheet_usd
CREATE VIEW public.v_finex_balance_sheet_usd AS
 SELECT account_code,
    account_name,
    account_type,
        CASE
            WHEN ((account_type)::text = 'asset'::text) THEN net_debit_usd
            ELSE (- net_debit_usd)
        END AS amount_usd
   FROM public.v_finex_trial_balance_usd
  WHERE ((account_type)::text = ANY (ARRAY[('asset'::character varying)::text, ('liability'::character varying)::text, ('equity'::character varying)::text]));

-- VIEW: v_finex_vouchers_list
CREATE VIEW public.v_finex_vouchers_list AS
 SELECT 'transaction'::text AS source_type,
    (t.transaction_id)::bigint AS source_id,
    ('TX-'::text || t.transaction_id) AS document_number,
    (t.transaction_type)::text AS operation_type,
    t.customer_id,
    t.branch_id,
    t.user_id AS employee_id,
    t.created_at AS operation_date,
    t.from_currency_id AS currency_id,
    t.amount,
    t.to_currency_id AS second_currency_id,
    t.converted_amount AS second_amount,
    (t.transaction_status)::text AS status,
    t.notes AS description
   FROM public.transactions t
UNION ALL
 SELECT 'customer_voucher'::text AS source_type,
    v.voucher_id AS source_id,
    ('CV-'::text || v.voucher_id) AS document_number,
    (v.voucher_type)::text AS operation_type,
    v.customer_id,
    v.branch_id,
    v.created_by AS employee_id,
    v.created_at AS operation_date,
    v.currency_id,
    v.amount,
    NULL::integer AS second_currency_id,
    NULL::numeric AS second_amount,
    (v.voucher_status)::text AS status,
    v.description
   FROM public.customer_vouchers v
  WHERE ((v.voucher_status)::text = 'posted'::text);

-- VIEW: v_finex_customer_activity
CREATE VIEW public.v_finex_customer_activity AS
 SELECT customer_id,
    source_type,
    source_id,
    document_number,
    operation_type,
    operation_date,
    currency_id,
    amount,
    second_currency_id,
    second_amount,
    status,
    description,
    branch_id,
    employee_id
   FROM public.v_finex_vouchers_list
  WHERE (customer_id IS NOT NULL);

-- VIEW: v_finex_customer_balances
CREATE VIEW public.v_finex_customer_balances AS
 SELECT b.customer_id,
    b.currency_id,
    c.currency_code,
    b.balance,
    GREATEST(b.balance, (0)::numeric) AS customer_credit,
    GREATEST((- b.balance), (0)::numeric) AS customer_debt
   FROM (public.customer_currency_balances b
     JOIN public.currencies c ON ((c.currency_id = b.currency_id)));

-- VIEW: v_finex_customer_ledger
CREATE VIEW public.v_finex_customer_ledger AS
 SELECT l.customer_id,
    l.currency_id,
    l.created_at,
    l.ledger_id,
    v.voucher_id,
    v.voucher_type,
    v.voucher_purpose,
    v.description,
    l.delta,
    l.balance_after,
    v.branch_id,
    v.created_by
   FROM (public.customer_ledger_entries l
     JOIN public.customer_vouchers v ON ((v.voucher_id = l.voucher_id)));

-- VIEW: v_finex_documents_register
CREATE VIEW public.v_finex_documents_register AS
 SELECT v.source_type,
    v.source_id,
    v.document_number,
    v.operation_type,
    v.customer_id,
    v.branch_id,
    v.employee_id,
    v.operation_date,
    v.currency_id,
    COALESCE((to_jsonb(c1.*) ->> 'currency_code'::text), (to_jsonb(c1.*) ->> 'code'::text)) AS currency_code,
    v.amount,
    v.second_currency_id,
    COALESCE((to_jsonb(c2.*) ->> 'currency_code'::text), (to_jsonb(c2.*) ->> 'code'::text)) AS second_currency_code,
    v.second_amount,
    v.status,
    v.description
   FROM ((public.v_finex_vouchers_list v
     LEFT JOIN public.currencies c1 ON ((c1.currency_id = v.currency_id)))
     LEFT JOIN public.currencies c2 ON ((c2.currency_id = v.second_currency_id)));

-- VIEW: v_finex_customer_statement_activity
CREATE VIEW public.v_finex_customer_statement_activity AS
 SELECT source_type,
    source_id,
    document_number,
    operation_type,
    customer_id,
    branch_id,
    employee_id,
    operation_date,
    currency_id,
    currency_code,
    amount,
    second_currency_id,
    second_currency_code,
    second_amount,
    status,
    description
   FROM public.v_finex_documents_register
  WHERE (customer_id IS NOT NULL);

-- VIEW: v_finex_documents_today
CREATE VIEW public.v_finex_documents_today AS
 SELECT source_type,
    source_id,
    document_number,
    operation_type,
    customer_id,
    branch_id,
    employee_id,
    operation_date,
    currency_id,
    currency_code,
    amount,
    second_currency_id,
    second_currency_code,
    second_amount,
    status,
    description
   FROM public.v_finex_documents_register
  WHERE ((operation_date >= (CURRENT_DATE)::timestamp with time zone) AND (operation_date < ((CURRENT_DATE + 1))::timestamp with time zone));

-- VIEW: v_finex_income_statement_usd
CREATE VIEW public.v_finex_income_statement_usd AS
 SELECT account_code,
    account_name,
    account_type,
        CASE
            WHEN ((account_type)::text = 'revenue'::text) THEN (- net_debit_usd)
            ELSE net_debit_usd
        END AS amount_usd
   FROM public.v_finex_trial_balance_usd
  WHERE ((account_type)::text = ANY (ARRAY[('revenue'::character varying)::text, ('expense'::character varying)::text]));

-- VIEW: v_finex_transaction_archive
CREATE VIEW public.v_finex_transaction_archive AS
 SELECT t.transaction_id,
    t.created_at,
    t.branch_id,
    t.user_id,
    t.customer_id,
    t.beneficiary_id,
    t.transaction_type,
    t.transaction_category,
    t.transaction_status,
    t.from_currency_id,
    t.to_currency_id,
    t.amount,
    t.amount_usd,
    t.exchange_rate,
    t.usd_conversion_rate,
    t.transfer_reference,
    t.invoice_number,
    d.fee_amount,
    d.fee_currency_id,
    d.payout_status,
    d.payout_branch_id,
    d.paid_at
   FROM (public.transactions t
     LEFT JOIN public.transfer_details d ON ((d.transaction_id = t.transaction_id)));

-- DEFAULT: accounts account_id
ALTER TABLE ONLY public.accounts ALTER COLUMN account_id SET DEFAULT nextval('public.accounts_account_id_seq'::regclass);

-- DEFAULT: expenses expense_id
ALTER TABLE ONLY public.expenses ALTER COLUMN expense_id SET DEFAULT nextval('public.expenses_expense_id_seq'::regclass);

-- DEFAULT: journal_entries entry_id
ALTER TABLE ONLY public.journal_entries ALTER COLUMN entry_id SET DEFAULT nextval('public.journal_entries_entry_id_seq'::regclass);

-- DEFAULT: journal_entry_lines line_id
ALTER TABLE ONLY public.journal_entry_lines ALTER COLUMN line_id SET DEFAULT nextval('public.journal_entry_lines_line_id_seq'::regclass);

-- CONSTRAINT: accounting_valuation_rates accounting_valuation_rates_pkey
ALTER TABLE ONLY public.accounting_valuation_rates
    ADD CONSTRAINT accounting_valuation_rates_pkey PRIMARY KEY (valuation_id);

-- CONSTRAINT: accounts accounts_account_code_key
ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_account_code_key UNIQUE (account_code);

-- CONSTRAINT: accounts accounts_pkey
ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_pkey PRIMARY KEY (account_id);

-- CONSTRAINT: ai_anomalies ai_anomalies_pkey
ALTER TABLE ONLY public.ai_anomalies
    ADD CONSTRAINT ai_anomalies_pkey PRIMARY KEY (anomaly_id);

-- CONSTRAINT: ai_predictions ai_predictions_pkey
ALTER TABLE ONLY public.ai_predictions
    ADD CONSTRAINT ai_predictions_pkey PRIMARY KEY (prediction_id);

-- CONSTRAINT: approvals approvals_pkey
ALTER TABLE ONLY public.approvals
    ADD CONSTRAINT approvals_pkey PRIMARY KEY (approval_id);

-- CONSTRAINT: attendance attendance_pkey
ALTER TABLE ONLY public.attendance
    ADD CONSTRAINT attendance_pkey PRIMARY KEY (attendance_id);

-- CONSTRAINT: audit_logs audit_logs_pkey
ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (audit_id);

-- CONSTRAINT: auth_refresh_tokens auth_refresh_tokens_pkey
ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_pkey PRIMARY KEY (token_id);

-- CONSTRAINT: auth_refresh_tokens auth_refresh_tokens_token_hash_key
ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_token_hash_key UNIQUE (token_hash);

-- CONSTRAINT: beneficiaries beneficiaries_pkey
ALTER TABLE ONLY public.beneficiaries
    ADD CONSTRAINT beneficiaries_pkey PRIMARY KEY (beneficiary_id);

-- CONSTRAINT: branches branches_pkey
ALTER TABLE ONLY public.branches
    ADD CONSTRAINT branches_pkey PRIMARY KEY (branch_id);

-- CONSTRAINT: cashbox_journal_links cashbox_journal_links_pkey
ALTER TABLE ONLY public.cashbox_journal_links
    ADD CONSTRAINT cashbox_journal_links_pkey PRIMARY KEY (link_id);

-- CONSTRAINT: cashbox_transactions cashbox_transactions_pkey
ALTER TABLE ONLY public.cashbox_transactions
    ADD CONSTRAINT cashbox_transactions_pkey PRIMARY KEY (cashbox_transaction_id);

-- CONSTRAINT: cashboxes cashboxes_pkey
ALTER TABLE ONLY public.cashboxes
    ADD CONSTRAINT cashboxes_pkey PRIMARY KEY (cashbox_id);

-- CONSTRAINT: currencies currencies_currency_code_key
ALTER TABLE ONLY public.currencies
    ADD CONSTRAINT currencies_currency_code_key UNIQUE (currency_code);

-- CONSTRAINT: currencies currencies_pkey
ALTER TABLE ONLY public.currencies
    ADD CONSTRAINT currencies_pkey PRIMARY KEY (currency_id);

-- CONSTRAINT: customer_currency_balances customer_currency_balances_pkey
ALTER TABLE ONLY public.customer_currency_balances
    ADD CONSTRAINT customer_currency_balances_pkey PRIMARY KEY (customer_id, currency_id);

-- CONSTRAINT: customer_ledger_entries customer_ledger_entries_pkey
ALTER TABLE ONLY public.customer_ledger_entries
    ADD CONSTRAINT customer_ledger_entries_pkey PRIMARY KEY (ledger_id);

-- CONSTRAINT: customer_ledger_entries customer_ledger_entries_voucher_id_key
ALTER TABLE ONLY public.customer_ledger_entries
    ADD CONSTRAINT customer_ledger_entries_voucher_id_key UNIQUE (voucher_id);

-- CONSTRAINT: customer_vouchers customer_vouchers_idempotency_key_key
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_idempotency_key_key UNIQUE (idempotency_key);

-- CONSTRAINT: customer_vouchers customer_vouchers_journal_entry_id_key
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_journal_entry_id_key UNIQUE (journal_entry_id);

-- CONSTRAINT: customer_vouchers customer_vouchers_pkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_pkey PRIMARY KEY (voucher_id);

-- CONSTRAINT: customers customers_pkey
ALTER TABLE ONLY public.customers
    ADD CONSTRAINT customers_pkey PRIMARY KEY (customer_id);

-- CONSTRAINT: exchange_rate_history exchange_rate_history_pkey
ALTER TABLE ONLY public.exchange_rate_history
    ADD CONSTRAINT exchange_rate_history_pkey PRIMARY KEY (history_id);

-- CONSTRAINT: exchange_rates exchange_rates_pkey
ALTER TABLE ONLY public.exchange_rates
    ADD CONSTRAINT exchange_rates_pkey PRIMARY KEY (rate_id);

-- CONSTRAINT: expenses expenses_journal_entry_id_key
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_journal_entry_id_key UNIQUE (journal_entry_id);

-- CONSTRAINT: expenses expenses_pkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_pkey PRIMARY KEY (expense_id);

-- CONSTRAINT: journal_entries journal_entries_entry_number_key
ALTER TABLE ONLY public.journal_entries
    ADD CONSTRAINT journal_entries_entry_number_key UNIQUE (entry_number);

-- CONSTRAINT: journal_entries journal_entries_pkey
ALTER TABLE ONLY public.journal_entries
    ADD CONSTRAINT journal_entries_pkey PRIMARY KEY (entry_id);

-- CONSTRAINT: journal_entry_lines journal_entry_lines_pkey
ALTER TABLE ONLY public.journal_entry_lines
    ADD CONSTRAINT journal_entry_lines_pkey PRIMARY KEY (line_id);

-- CONSTRAINT: notifications notifications_pkey
ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (notification_id);

-- CONSTRAINT: system_settings system_settings_pkey
ALTER TABLE ONLY public.system_settings
    ADD CONSTRAINT system_settings_pkey PRIMARY KEY (setting_key);

-- CONSTRAINT: transaction_items transaction_items_pkey
ALTER TABLE ONLY public.transaction_items
    ADD CONSTRAINT transaction_items_pkey PRIMARY KEY (item_id);

-- CONSTRAINT: transactions transactions_pkey
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT transactions_pkey PRIMARY KEY (transaction_id);

-- CONSTRAINT: transfer_details transfer_details_pkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_pkey PRIMARY KEY (transfer_id);

-- CONSTRAINT: transfer_details transfer_details_transaction_id_key
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_transaction_id_key UNIQUE (transaction_id);

-- CONSTRAINT: accounting_valuation_rates uq_accounting_valuation_time
ALTER TABLE ONLY public.accounting_valuation_rates
    ADD CONSTRAINT uq_accounting_valuation_time UNIQUE (currency_id, effective_at);

-- CONSTRAINT: cashboxes uq_branch_currency
ALTER TABLE ONLY public.cashboxes
    ADD CONSTRAINT uq_branch_currency UNIQUE (branch_id, currency_id);

-- CONSTRAINT: cashbox_journal_links uq_cashbox_movement_journal
ALTER TABLE ONLY public.cashbox_journal_links
    ADD CONSTRAINT uq_cashbox_movement_journal UNIQUE (cashbox_transaction_id);

-- CONSTRAINT: currencies uq_exchange_priority
ALTER TABLE ONLY public.currencies
    ADD CONSTRAINT uq_exchange_priority UNIQUE (exchange_priority);

-- CONSTRAINT: users users_pkey
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (user_id);

-- CONSTRAINT: users users_username_key
ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_username_key UNIQUE (username);

-- INDEX: idx_accounting_valuation_lookup
CREATE INDEX idx_accounting_valuation_lookup ON public.accounting_valuation_rates USING btree (currency_id, effective_at DESC);

-- INDEX: idx_auth_refresh_tokens_expiry
CREATE INDEX idx_auth_refresh_tokens_expiry ON public.auth_refresh_tokens USING btree (expires_at);

-- INDEX: idx_auth_refresh_tokens_user
CREATE INDEX idx_auth_refresh_tokens_user ON public.auth_refresh_tokens USING btree (user_id);

-- INDEX: idx_cashbox_journal_entry
CREATE INDEX idx_cashbox_journal_entry ON public.cashbox_journal_links USING btree (journal_entry_id);

-- INDEX: idx_customer_ledger_statement
CREATE INDEX idx_customer_ledger_statement ON public.customer_ledger_entries USING btree (customer_id, currency_id, created_at, ledger_id);

-- INDEX: idx_customer_vouchers_branch
CREATE INDEX idx_customer_vouchers_branch ON public.customer_vouchers USING btree (branch_id, created_at DESC);

-- INDEX: idx_customer_vouchers_customer
CREATE INDEX idx_customer_vouchers_customer ON public.customer_vouchers USING btree (customer_id, created_at DESC);

-- INDEX: idx_customer_vouchers_date
CREATE INDEX idx_customer_vouchers_date ON public.customer_vouchers USING btree (created_at DESC);

-- INDEX: idx_exchange_rate_history_pair_date
CREATE INDEX idx_exchange_rate_history_pair_date ON public.exchange_rate_history USING btree (base_currency_id, quote_currency_id, changed_at DESC);

-- INDEX: idx_transfer_details_payout_status
CREATE INDEX idx_transfer_details_payout_status ON public.transfer_details USING btree (payout_status);

-- INDEX: uq_cashbox_transactions_idempotency_key
CREATE UNIQUE INDEX uq_cashbox_transactions_idempotency_key ON public.cashbox_transactions USING btree (idempotency_key);

-- INDEX: uq_customer_voucher_movement
CREATE UNIQUE INDEX uq_customer_voucher_movement ON public.customer_vouchers USING btree (cashbox_movement_id) WHERE (cashbox_movement_id IS NOT NULL);

-- INDEX: uq_exchange_rates_currency_pair
CREATE UNIQUE INDEX uq_exchange_rates_currency_pair ON public.exchange_rates USING btree (base_currency_id, quote_currency_id);

-- INDEX: uq_journal_entries_transaction
CREATE UNIQUE INDEX uq_journal_entries_transaction ON public.journal_entries USING btree (transaction_id) WHERE (transaction_id IS NOT NULL);

-- INDEX: uq_transactions_invoice_number
CREATE UNIQUE INDEX uq_transactions_invoice_number ON public.transactions USING btree (invoice_number) WHERE (invoice_number IS NOT NULL);

-- INDEX: uq_transactions_qr_token_hash
CREATE UNIQUE INDEX uq_transactions_qr_token_hash ON public.transactions USING btree (qr_token_hash) WHERE (qr_token_hash IS NOT NULL);

-- INDEX: uq_transactions_transfer_reference
CREATE UNIQUE INDEX uq_transactions_transfer_reference ON public.transactions USING btree (transfer_reference) WHERE (transfer_reference IS NOT NULL);

-- TRIGGER: exchange_rates trg_archive_exchange_rate
CREATE TRIGGER trg_archive_exchange_rate AFTER INSERT OR UPDATE ON public.exchange_rates FOR EACH ROW EXECUTE FUNCTION public.archive_exchange_rate();

-- TRIGGER: cashbox_transactions trg_ensure_cashbox_movement_accounted
CREATE CONSTRAINT TRIGGER trg_ensure_cashbox_movement_accounted AFTER INSERT ON public.cashbox_transactions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.ensure_cashbox_movement_accounted();

-- TRIGGER: transactions trg_prevent_transaction_id_change
CREATE TRIGGER trg_prevent_transaction_id_change BEFORE UPDATE ON public.transactions FOR EACH ROW EXECUTE FUNCTION public.prevent_transaction_id_change();

-- TRIGGER: accounting_valuation_rates trg_protect_accounting_valuation
CREATE TRIGGER trg_protect_accounting_valuation BEFORE DELETE OR UPDATE ON public.accounting_valuation_rates FOR EACH ROW EXECUTE FUNCTION public.protect_accounting_valuation();

-- TRIGGER: journal_entries trg_protect_journal_entry
CREATE TRIGGER trg_protect_journal_entry BEFORE DELETE OR UPDATE ON public.journal_entries FOR EACH ROW EXECUTE FUNCTION public.protect_journal_entry();

-- TRIGGER: journal_entry_lines trg_protect_journal_lines
CREATE TRIGGER trg_protect_journal_lines BEFORE INSERT OR DELETE OR UPDATE ON public.journal_entry_lines FOR EACH ROW EXECUTE FUNCTION public.protect_posted_journal_lines();

-- TRIGGER: transfer_details trg_protect_transfer_payout
CREATE TRIGGER trg_protect_transfer_payout BEFORE UPDATE ON public.transfer_details FOR EACH ROW EXECUTE FUNCTION public.protect_transfer_payout();

-- TRIGGER: accounting_valuation_rates trg_validate_accounting_valuation
CREATE TRIGGER trg_validate_accounting_valuation BEFORE INSERT ON public.accounting_valuation_rates FOR EACH ROW EXECUTE FUNCTION public.validate_accounting_valuation();

-- TRIGGER: cashbox_journal_links trg_validate_cashbox_journal_link
CREATE TRIGGER trg_validate_cashbox_journal_link BEFORE INSERT OR DELETE OR UPDATE ON public.cashbox_journal_links FOR EACH ROW EXECUTE FUNCTION public.validate_cashbox_journal_link();

-- TRIGGER: exchange_rates trg_validate_exchange_rate_priority
CREATE TRIGGER trg_validate_exchange_rate_priority BEFORE INSERT OR UPDATE ON public.exchange_rates FOR EACH ROW EXECUTE FUNCTION public.validate_exchange_rate_priority();

-- TRIGGER: journal_entries trg_validate_journal_posting
CREATE TRIGGER trg_validate_journal_posting BEFORE UPDATE OF entry_status ON public.journal_entries FOR EACH ROW EXECUTE FUNCTION public.validate_journal_posting();

-- TRIGGER: transactions trg_validate_transaction_customer
CREATE TRIGGER trg_validate_transaction_customer BEFORE INSERT OR UPDATE ON public.transactions FOR EACH ROW EXECUTE FUNCTION public.validate_transaction_customer();

-- FK CONSTRAINT: accounting_valuation_rates accounting_valuation_rates_created_by_fkey
ALTER TABLE ONLY public.accounting_valuation_rates
    ADD CONSTRAINT accounting_valuation_rates_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: accounting_valuation_rates accounting_valuation_rates_currency_id_fkey
ALTER TABLE ONLY public.accounting_valuation_rates
    ADD CONSTRAINT accounting_valuation_rates_currency_id_fkey FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: accounts accounts_parent_account_id_fkey
ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_parent_account_id_fkey FOREIGN KEY (parent_account_id) REFERENCES public.accounts(account_id);

-- FK CONSTRAINT: ai_predictions ai_predictions_base_currency_id_fkey
ALTER TABLE ONLY public.ai_predictions
    ADD CONSTRAINT ai_predictions_base_currency_id_fkey FOREIGN KEY (base_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: ai_predictions ai_predictions_quote_currency_id_fkey
ALTER TABLE ONLY public.ai_predictions
    ADD CONSTRAINT ai_predictions_quote_currency_id_fkey FOREIGN KEY (quote_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: auth_refresh_tokens auth_refresh_tokens_replaced_by_token_id_fkey
ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_replaced_by_token_id_fkey FOREIGN KEY (replaced_by_token_id) REFERENCES public.auth_refresh_tokens(token_id);

-- FK CONSTRAINT: auth_refresh_tokens auth_refresh_tokens_user_id_fkey
ALTER TABLE ONLY public.auth_refresh_tokens
    ADD CONSTRAINT auth_refresh_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(user_id) ON DELETE CASCADE;

-- FK CONSTRAINT: customer_currency_balances customer_currency_balances_currency_id_fkey
ALTER TABLE ONLY public.customer_currency_balances
    ADD CONSTRAINT customer_currency_balances_currency_id_fkey FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: customer_currency_balances customer_currency_balances_customer_id_fkey
ALTER TABLE ONLY public.customer_currency_balances
    ADD CONSTRAINT customer_currency_balances_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.customers(customer_id);

-- FK CONSTRAINT: customer_ledger_entries customer_ledger_entries_currency_id_fkey
ALTER TABLE ONLY public.customer_ledger_entries
    ADD CONSTRAINT customer_ledger_entries_currency_id_fkey FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: customer_ledger_entries customer_ledger_entries_customer_id_fkey
ALTER TABLE ONLY public.customer_ledger_entries
    ADD CONSTRAINT customer_ledger_entries_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.customers(customer_id);

-- FK CONSTRAINT: customer_ledger_entries customer_ledger_entries_voucher_id_fkey
ALTER TABLE ONLY public.customer_ledger_entries
    ADD CONSTRAINT customer_ledger_entries_voucher_id_fkey FOREIGN KEY (voucher_id) REFERENCES public.customer_vouchers(voucher_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_approved_by_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_branch_id_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_branch_id_fkey FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_cashbox_id_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_cashbox_id_fkey FOREIGN KEY (cashbox_id) REFERENCES public.cashboxes(cashbox_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_cashbox_movement_id_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_cashbox_movement_id_fkey FOREIGN KEY (cashbox_movement_id) REFERENCES public.cashbox_transactions(cashbox_transaction_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_created_by_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_currency_id_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_currency_id_fkey FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_customer_id_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_customer_id_fkey FOREIGN KEY (customer_id) REFERENCES public.customers(customer_id);

-- FK CONSTRAINT: customer_vouchers customer_vouchers_journal_entry_id_fkey
ALTER TABLE ONLY public.customer_vouchers
    ADD CONSTRAINT customer_vouchers_journal_entry_id_fkey FOREIGN KEY (journal_entry_id) REFERENCES public.journal_entries(entry_id);

-- FK CONSTRAINT: exchange_rate_history exchange_rate_history_base_currency_id_fkey
ALTER TABLE ONLY public.exchange_rate_history
    ADD CONSTRAINT exchange_rate_history_base_currency_id_fkey FOREIGN KEY (base_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: exchange_rate_history exchange_rate_history_changed_by_fkey
ALTER TABLE ONLY public.exchange_rate_history
    ADD CONSTRAINT exchange_rate_history_changed_by_fkey FOREIGN KEY (changed_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: exchange_rate_history exchange_rate_history_quote_currency_id_fkey
ALTER TABLE ONLY public.exchange_rate_history
    ADD CONSTRAINT exchange_rate_history_quote_currency_id_fkey FOREIGN KEY (quote_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: exchange_rate_history exchange_rate_history_rate_id_fkey
ALTER TABLE ONLY public.exchange_rate_history
    ADD CONSTRAINT exchange_rate_history_rate_id_fkey FOREIGN KEY (rate_id) REFERENCES public.exchange_rates(rate_id);

-- FK CONSTRAINT: expenses expenses_account_id_fkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(account_id);

-- FK CONSTRAINT: expenses expenses_branch_id_fkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_branch_id_fkey FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: expenses expenses_cashbox_id_fkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_cashbox_id_fkey FOREIGN KEY (cashbox_id) REFERENCES public.cashboxes(cashbox_id);

-- FK CONSTRAINT: expenses expenses_created_by_fkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: expenses expenses_currency_id_fkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_currency_id_fkey FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: expenses expenses_journal_entry_id_fkey
ALTER TABLE ONLY public.expenses
    ADD CONSTRAINT expenses_journal_entry_id_fkey FOREIGN KEY (journal_entry_id) REFERENCES public.journal_entries(entry_id);

-- FK CONSTRAINT: ai_anomalies fk_anomaly_reviewer
ALTER TABLE ONLY public.ai_anomalies
    ADD CONSTRAINT fk_anomaly_reviewer FOREIGN KEY (reviewed_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: ai_anomalies fk_anomaly_transaction
ALTER TABLE ONLY public.ai_anomalies
    ADD CONSTRAINT fk_anomaly_transaction FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: approvals fk_approval_requested_by
ALTER TABLE ONLY public.approvals
    ADD CONSTRAINT fk_approval_requested_by FOREIGN KEY (requested_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: approvals fk_approval_reviewed_by
ALTER TABLE ONLY public.approvals
    ADD CONSTRAINT fk_approval_reviewed_by FOREIGN KEY (reviewed_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: approvals fk_approval_transaction
ALTER TABLE ONLY public.approvals
    ADD CONSTRAINT fk_approval_transaction FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: attendance fk_attendance_branch
ALTER TABLE ONLY public.attendance
    ADD CONSTRAINT fk_attendance_branch FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: attendance fk_attendance_user
ALTER TABLE ONLY public.attendance
    ADD CONSTRAINT fk_attendance_user FOREIGN KEY (user_id) REFERENCES public.users(user_id);

-- FK CONSTRAINT: audit_logs fk_audit_transaction
ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT fk_audit_transaction FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: audit_logs fk_audit_user
ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES public.users(user_id);

-- FK CONSTRAINT: beneficiaries fk_beneficiary_customer
ALTER TABLE ONLY public.beneficiaries
    ADD CONSTRAINT fk_beneficiary_customer FOREIGN KEY (customer_id) REFERENCES public.customers(customer_id);

-- FK CONSTRAINT: cashboxes fk_cashbox_branch
ALTER TABLE ONLY public.cashboxes
    ADD CONSTRAINT fk_cashbox_branch FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: cashboxes fk_cashbox_currency
ALTER TABLE ONLY public.cashboxes
    ADD CONSTRAINT fk_cashbox_currency FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: cashbox_transactions fk_cashbox_transaction_cashbox
ALTER TABLE ONLY public.cashbox_transactions
    ADD CONSTRAINT fk_cashbox_transaction_cashbox FOREIGN KEY (cashbox_id) REFERENCES public.cashboxes(cashbox_id);

-- FK CONSTRAINT: cashbox_transactions fk_cashbox_transaction_financial_transaction
ALTER TABLE ONLY public.cashbox_transactions
    ADD CONSTRAINT fk_cashbox_transaction_financial_transaction FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: cashbox_transactions fk_cashbox_transaction_user
ALTER TABLE ONLY public.cashbox_transactions
    ADD CONSTRAINT fk_cashbox_transaction_user FOREIGN KEY (user_id) REFERENCES public.users(user_id);

-- FK CONSTRAINT: transaction_items fk_item_currency
ALTER TABLE ONLY public.transaction_items
    ADD CONSTRAINT fk_item_currency FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: transaction_items fk_item_transaction
ALTER TABLE ONLY public.transaction_items
    ADD CONSTRAINT fk_item_transaction FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: cashbox_journal_links fk_link_cashbox_movement
ALTER TABLE ONLY public.cashbox_journal_links
    ADD CONSTRAINT fk_link_cashbox_movement FOREIGN KEY (cashbox_transaction_id) REFERENCES public.cashbox_transactions(cashbox_transaction_id);

-- FK CONSTRAINT: cashbox_journal_links fk_link_journal_entry
ALTER TABLE ONLY public.cashbox_journal_links
    ADD CONSTRAINT fk_link_journal_entry FOREIGN KEY (journal_entry_id) REFERENCES public.journal_entries(entry_id);

-- FK CONSTRAINT: notifications fk_notification_transaction
ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notification_transaction FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: notifications fk_notification_user
ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT fk_notification_user FOREIGN KEY (user_id) REFERENCES public.users(user_id);

-- FK CONSTRAINT: exchange_rates fk_rate_base_currency
ALTER TABLE ONLY public.exchange_rates
    ADD CONSTRAINT fk_rate_base_currency FOREIGN KEY (base_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: exchange_rates fk_rate_quote_currency
ALTER TABLE ONLY public.exchange_rates
    ADD CONSTRAINT fk_rate_quote_currency FOREIGN KEY (quote_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: exchange_rates fk_rate_updated_by
ALTER TABLE ONLY public.exchange_rates
    ADD CONSTRAINT fk_rate_updated_by FOREIGN KEY (updated_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: transactions fk_transaction_beneficiary
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT fk_transaction_beneficiary FOREIGN KEY (beneficiary_id) REFERENCES public.beneficiaries(beneficiary_id);

-- FK CONSTRAINT: transactions fk_transaction_branch
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT fk_transaction_branch FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: transactions fk_transaction_customer
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT fk_transaction_customer FOREIGN KEY (customer_id) REFERENCES public.customers(customer_id);

-- FK CONSTRAINT: transactions fk_transaction_from_currency
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT fk_transaction_from_currency FOREIGN KEY (from_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: transactions fk_transaction_to_currency
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT fk_transaction_to_currency FOREIGN KEY (to_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: transactions fk_transaction_user
ALTER TABLE ONLY public.transactions
    ADD CONSTRAINT fk_transaction_user FOREIGN KEY (user_id) REFERENCES public.users(user_id);

-- FK CONSTRAINT: users fk_users_branch
ALTER TABLE ONLY public.users
    ADD CONSTRAINT fk_users_branch FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: journal_entries journal_entries_branch_id_fkey
ALTER TABLE ONLY public.journal_entries
    ADD CONSTRAINT journal_entries_branch_id_fkey FOREIGN KEY (branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: journal_entries journal_entries_created_by_fkey
ALTER TABLE ONLY public.journal_entries
    ADD CONSTRAINT journal_entries_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(user_id);

-- FK CONSTRAINT: journal_entries journal_entries_transaction_id_fkey
ALTER TABLE ONLY public.journal_entries
    ADD CONSTRAINT journal_entries_transaction_id_fkey FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- FK CONSTRAINT: journal_entry_lines journal_entry_lines_account_id_fkey
ALTER TABLE ONLY public.journal_entry_lines
    ADD CONSTRAINT journal_entry_lines_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(account_id);

-- FK CONSTRAINT: journal_entry_lines journal_entry_lines_currency_id_fkey
ALTER TABLE ONLY public.journal_entry_lines
    ADD CONSTRAINT journal_entry_lines_currency_id_fkey FOREIGN KEY (currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: journal_entry_lines journal_entry_lines_entry_id_fkey
ALTER TABLE ONLY public.journal_entry_lines
    ADD CONSTRAINT journal_entry_lines_entry_id_fkey FOREIGN KEY (entry_id) REFERENCES public.journal_entries(entry_id);

-- FK CONSTRAINT: transfer_details transfer_details_fee_currency_id_fkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_fee_currency_id_fkey FOREIGN KEY (fee_currency_id) REFERENCES public.currencies(currency_id);

-- FK CONSTRAINT: transfer_details transfer_details_payout_branch_id_fkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_payout_branch_id_fkey FOREIGN KEY (payout_branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: transfer_details transfer_details_payout_cashbox_id_fkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_payout_cashbox_id_fkey FOREIGN KEY (payout_cashbox_id) REFERENCES public.cashboxes(cashbox_id);

-- FK CONSTRAINT: transfer_details transfer_details_payout_user_id_fkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_payout_user_id_fkey FOREIGN KEY (payout_user_id) REFERENCES public.users(user_id);

-- FK CONSTRAINT: transfer_details transfer_details_sending_branch_id_fkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_sending_branch_id_fkey FOREIGN KEY (sending_branch_id) REFERENCES public.branches(branch_id);

-- FK CONSTRAINT: transfer_details transfer_details_transaction_id_fkey
ALTER TABLE ONLY public.transfer_details
    ADD CONSTRAINT transfer_details_transaction_id_fkey FOREIGN KEY (transaction_id) REFERENCES public.transactions(transaction_id);

-- ACL: SCHEMA public
GRANT USAGE ON SCHEMA public TO finex_app;
GRANT USAGE ON SCHEMA public TO finex_cashbox_owner;
GRANT USAGE ON SCHEMA public TO finex_posting_api;

-- ACL: FUNCTION api_post_exchange(p_actor_id integer, p_transaction_id integer)
REVOKE ALL ON FUNCTION public.api_post_exchange(p_actor_id integer, p_transaction_id integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.api_post_exchange(p_actor_id integer, p_transaction_id integer) TO finex_posting_api;
GRANT ALL ON FUNCTION public.api_post_exchange(p_actor_id integer, p_transaction_id integer) TO finex_app;

-- ACL: FUNCTION api_update_exchange_rate(p_actor_id integer, p_base_currency_id integer, p_quote_currency_id integer, p_buy_rate numeric, p_sell_rate numeric)
REVOKE ALL ON FUNCTION public.api_update_exchange_rate(p_actor_id integer, p_base_currency_id integer, p_quote_currency_id integer, p_buy_rate numeric, p_sell_rate numeric) FROM PUBLIC;

-- ACL: FUNCTION archive_exchange_rate()
REVOKE ALL ON FUNCTION public.archive_exchange_rate() FROM PUBLIC;

-- ACL: FUNCTION check_exchange_posting_permission(p_actor_id integer, p_transaction_id integer)
REVOKE ALL ON FUNCTION public.check_exchange_posting_permission(p_actor_id integer, p_transaction_id integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.check_exchange_posting_permission(p_actor_id integer, p_transaction_id integer) TO finex_app;
GRANT ALL ON FUNCTION public.check_exchange_posting_permission(p_actor_id integer, p_transaction_id integer) TO finex_posting_owner;

-- ACL: FUNCTION collect_outgoing_transfer_usd(p_transaction_id integer, p_cashbox_id integer, p_actor_id integer)
REVOKE ALL ON FUNCTION public.collect_outgoing_transfer_usd(p_transaction_id integer, p_cashbox_id integer, p_actor_id integer) FROM PUBLIC;

-- ACL: FUNCTION create_outgoing_transfer(p_branch_id integer, p_user_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee_amount numeric, p_qr_token_hash character varying, p_qr_expires_at timestamp with time zone)
REVOKE ALL ON FUNCTION public.create_outgoing_transfer(p_branch_id integer, p_user_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee_amount numeric, p_qr_token_hash character varying, p_qr_expires_at timestamp with time zone) FROM PUBLIC;

-- ACL: FUNCTION ensure_cashbox_movement_accounted()
REVOKE ALL ON FUNCTION public.ensure_cashbox_movement_accounted() FROM PUBLIC;

-- ACL: FUNCTION find_transfer_by_qr(p_token_hash character varying)
REVOKE ALL ON FUNCTION public.find_transfer_by_qr(p_token_hash character varying) FROM PUBLIC;

-- ACL: FUNCTION find_transfer_by_reference(p_reference character varying)
REVOKE ALL ON FUNCTION public.find_transfer_by_reference(p_reference character varying) FROM PUBLIC;

-- ACL: FUNCTION finex_api_collect_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)
REVOKE ALL ON FUNCTION public.finex_api_collect_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.finex_api_collect_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer) TO finex_app;

-- ACL: FUNCTION finex_api_create_transfer(p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone)
REVOKE ALL ON FUNCTION public.finex_api_create_transfer(p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone) FROM PUBLIC;
GRANT ALL ON FUNCTION public.finex_api_create_transfer(p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone) TO finex_app;

-- ACL: FUNCTION finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)
REVOKE ALL ON FUNCTION public.finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer) TO finex_app;

-- ACL: FUNCTION finex_collect_transfer_mc(p_tx integer, p_box integer, p_actor integer)
REVOKE ALL ON FUNCTION public.finex_collect_transfer_mc(p_tx integer, p_box integer, p_actor integer) FROM PUBLIC;

-- ACL: FUNCTION finex_create_transfer_mc(p_branch integer, p_actor integer, p_customer integer, p_beneficiary integer, p_currency integer, p_amount numeric, p_fee numeric, p_qr character varying, p_expiry timestamp with time zone)
REVOKE ALL ON FUNCTION public.finex_create_transfer_mc(p_branch integer, p_actor integer, p_customer integer, p_beneficiary integer, p_currency integer, p_amount numeric, p_fee numeric, p_qr character varying, p_expiry timestamp with time zone) FROM PUBLIC;

-- ACL: FUNCTION finex_payout_transfer_mc(p_tx integer, p_box integer, p_actor integer)
REVOKE ALL ON FUNCTION public.finex_payout_transfer_mc(p_tx integer, p_box integer, p_actor integer) FROM PUBLIC;

-- ACL: FUNCTION finex_post_customer_voucher_internal(p_actor_id integer, p_customer_id integer, p_cashbox_id integer, p_amount numeric, p_purpose text, p_idempotency_key uuid, p_description text)
REVOKE ALL ON FUNCTION public.finex_post_customer_voucher_internal(p_actor_id integer, p_customer_id integer, p_cashbox_id integer, p_amount numeric, p_purpose text, p_idempotency_key uuid, p_description text) FROM PUBLIC;

-- ACL: FUNCTION get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone)
REVOKE ALL ON FUNCTION public.get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone) FROM PUBLIC;
GRANT ALL ON FUNCTION public.get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone) TO finex_app;
GRANT ALL ON FUNCTION public.get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone) TO finex_posting_owner;

-- ACL: FUNCTION get_exchange_difference_account(p_difference numeric)
REVOKE ALL ON FUNCTION public.get_exchange_difference_account(p_difference numeric) FROM PUBLIC;
GRANT ALL ON FUNCTION public.get_exchange_difference_account(p_difference numeric) TO finex_posting_owner;

-- ACL: FUNCTION insert_accounting_valuation(p_currency_id integer, p_usd_per_unit numeric, p_effective_at timestamp with time zone, p_created_by integer, p_notes text)
REVOKE ALL ON FUNCTION public.insert_accounting_valuation(p_currency_id integer, p_usd_per_unit numeric, p_effective_at timestamp with time zone, p_created_by integer, p_notes text) FROM PUBLIC;

-- ACL: FUNCTION payout_outgoing_transfer_usd(p_transaction_id integer, p_cashbox_id integer, p_actor_id integer)
REVOKE ALL ON FUNCTION public.payout_outgoing_transfer_usd(p_transaction_id integer, p_cashbox_id integer, p_actor_id integer) FROM PUBLIC;

-- ACL: FUNCTION post_exchange_transaction(p_transaction_id integer)
REVOKE ALL ON FUNCTION public.post_exchange_transaction(p_transaction_id integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.post_exchange_transaction(p_transaction_id integer) TO finex_posting_owner;

-- ACL: FUNCTION prevent_transaction_id_change()
REVOKE ALL ON FUNCTION public.prevent_transaction_id_change() FROM PUBLIC;

-- ACL: FUNCTION protect_accounting_valuation()
REVOKE ALL ON FUNCTION public.protect_accounting_valuation() FROM PUBLIC;

-- ACL: FUNCTION protect_journal_entry()
REVOKE ALL ON FUNCTION public.protect_journal_entry() FROM PUBLIC;

-- ACL: FUNCTION protect_posted_journal_lines()
REVOKE ALL ON FUNCTION public.protect_posted_journal_lines() FROM PUBLIC;

-- ACL: FUNCTION protect_transfer_payout()
REVOKE ALL ON FUNCTION public.protect_transfer_payout() FROM PUBLIC;

-- ACL: FUNCTION record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text)
REVOKE ALL ON FUNCTION public.record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text) FROM PUBLIC;
GRANT ALL ON FUNCTION public.record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text) TO finex_posting_owner;

-- ACL: FUNCTION set_exchange_rate_permission(p_manager_id integer, p_employee_id integer, p_allow boolean)
REVOKE ALL ON FUNCTION public.set_exchange_rate_permission(p_manager_id integer, p_employee_id integer, p_allow boolean) FROM PUBLIC;

-- ACL: FUNCTION validate_accounting_valuation()
REVOKE ALL ON FUNCTION public.validate_accounting_valuation() FROM PUBLIC;

-- ACL: FUNCTION validate_cashbox_journal_link()
REVOKE ALL ON FUNCTION public.validate_cashbox_journal_link() FROM PUBLIC;

-- ACL: FUNCTION validate_cashbox_transaction(p_transaction_id integer, p_cashbox_branch_id integer)
REVOKE ALL ON FUNCTION public.validate_cashbox_transaction(p_transaction_id integer, p_cashbox_branch_id integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.validate_cashbox_transaction(p_transaction_id integer, p_cashbox_branch_id integer) TO finex_cashbox_owner;

-- ACL: FUNCTION validate_exchange_rate_priority()
REVOKE ALL ON FUNCTION public.validate_exchange_rate_priority() FROM PUBLIC;

-- ACL: FUNCTION validate_journal_posting()
REVOKE ALL ON FUNCTION public.validate_journal_posting() FROM PUBLIC;

-- ACL: FUNCTION validate_transaction_customer()
REVOKE ALL ON FUNCTION public.validate_transaction_customer() FROM PUBLIC;

-- ACL: TABLE accounting_valuation_rates
GRANT SELECT ON TABLE public.accounting_valuation_rates TO finex_app;
GRANT SELECT ON TABLE public.accounting_valuation_rates TO finex_posting_owner;

-- ACL: TABLE accounts
GRANT SELECT ON TABLE public.accounts TO finex_app;
GRANT SELECT ON TABLE public.accounts TO finex_posting_owner;

-- ACL: TABLE ai_anomalies
GRANT SELECT ON TABLE public.ai_anomalies TO finex_app;

-- ACL: TABLE ai_predictions
GRANT SELECT ON TABLE public.ai_predictions TO finex_app;

-- ACL: TABLE approvals
GRANT SELECT ON TABLE public.approvals TO finex_app;

-- ACL: TABLE attendance
GRANT SELECT ON TABLE public.attendance TO finex_app;

-- ACL: TABLE audit_logs
GRANT SELECT ON TABLE public.audit_logs TO finex_app;

-- ACL: TABLE beneficiaries
GRANT SELECT ON TABLE public.beneficiaries TO finex_app;

-- ACL: TABLE branches
GRANT SELECT ON TABLE public.branches TO finex_app;
GRANT SELECT ON TABLE public.branches TO finex_posting_owner;

-- ACL: TABLE cashbox_journal_links
GRANT SELECT ON TABLE public.cashbox_journal_links TO finex_app;
GRANT SELECT,INSERT ON TABLE public.cashbox_journal_links TO finex_posting_owner;

-- ACL: SEQUENCE cashbox_journal_links_link_id_seq
GRANT USAGE ON SEQUENCE public.cashbox_journal_links_link_id_seq TO finex_posting_owner;

-- ACL: TABLE cashbox_transactions
GRANT SELECT ON TABLE public.cashbox_transactions TO finex_app;
GRANT SELECT,INSERT ON TABLE public.cashbox_transactions TO finex_cashbox_owner;
GRANT SELECT ON TABLE public.cashbox_transactions TO finex_posting_owner;

-- ACL: SEQUENCE cashbox_transactions_cashbox_transaction_id_seq
GRANT USAGE ON SEQUENCE public.cashbox_transactions_cashbox_transaction_id_seq TO finex_cashbox_owner;

-- ACL: TABLE cashboxes
GRANT SELECT ON TABLE public.cashboxes TO finex_app;
GRANT SELECT ON TABLE public.cashboxes TO finex_cashbox_owner;
GRANT SELECT ON TABLE public.cashboxes TO finex_posting_owner;

-- ACL: COLUMN cashboxes.branch_id
GRANT SELECT(branch_id) ON TABLE public.cashboxes TO finex_cashbox_owner;

-- ACL: COLUMN cashboxes.balance
GRANT UPDATE(balance) ON TABLE public.cashboxes TO finex_cashbox_owner;

-- ACL: COLUMN cashboxes.updated_at
GRANT UPDATE(updated_at) ON TABLE public.cashboxes TO finex_cashbox_owner;

-- ACL: TABLE currencies
GRANT SELECT ON TABLE public.currencies TO finex_app;
GRANT SELECT ON TABLE public.currencies TO finex_posting_owner;

-- ACL: TABLE customers
GRANT SELECT ON TABLE public.customers TO finex_app;

-- ACL: TABLE exchange_rates
GRANT SELECT ON TABLE public.exchange_rates TO finex_app;

-- ACL: TABLE expenses
GRANT SELECT ON TABLE public.expenses TO finex_app;

-- ACL: TABLE journal_entries
GRANT SELECT ON TABLE public.journal_entries TO finex_app;
GRANT SELECT,INSERT,UPDATE ON TABLE public.journal_entries TO finex_posting_owner;

-- ACL: SEQUENCE journal_entries_entry_id_seq
GRANT USAGE ON SEQUENCE public.journal_entries_entry_id_seq TO finex_posting_owner;

-- ACL: TABLE journal_entry_lines
GRANT SELECT ON TABLE public.journal_entry_lines TO finex_app;
GRANT SELECT,INSERT ON TABLE public.journal_entry_lines TO finex_posting_owner;

-- ACL: SEQUENCE journal_entry_lines_line_id_seq
GRANT USAGE ON SEQUENCE public.journal_entry_lines_line_id_seq TO finex_posting_owner;

-- ACL: TABLE notifications
GRANT SELECT ON TABLE public.notifications TO finex_app;

-- ACL: TABLE system_settings
GRANT SELECT ON TABLE public.system_settings TO finex_app;

-- ACL: TABLE transaction_items
GRANT SELECT ON TABLE public.transaction_items TO finex_app;
GRANT SELECT ON TABLE public.transaction_items TO finex_posting_owner;

-- ACL: TABLE transactions
GRANT SELECT ON TABLE public.transactions TO finex_app;
GRANT SELECT ON TABLE public.transactions TO finex_posting_owner;

-- ACL: COLUMN transactions.transaction_id
GRANT SELECT(transaction_id) ON TABLE public.transactions TO finex_cashbox_owner;
GRANT UPDATE(transaction_id) ON TABLE public.transactions TO finex_posting_owner;

-- ACL: COLUMN transactions.branch_id
GRANT SELECT(branch_id) ON TABLE public.transactions TO finex_cashbox_owner;

-- ACL: COLUMN transactions.transaction_status
GRANT SELECT(transaction_status) ON TABLE public.transactions TO finex_cashbox_owner;

-- ACL: TABLE users
GRANT SELECT ON TABLE public.users TO finex_app;
GRANT SELECT ON TABLE public.users TO finex_posting_owner;

-- ACL: TABLE v_cashbox_accounting_audit
GRANT SELECT ON TABLE public.v_cashbox_accounting_audit TO finex_app;
