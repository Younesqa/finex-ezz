# FinEx Ezz Phase 1 ? Read-only Database & Financial Integrity Report

**Inspection:** PostgreSQL catalog queried with session `default_transaction_read_only=on` (confirmed). No financial functions invoked. No database or application code changed.

**Database:** `ezz_finex_db` ? PostgreSQL `17.11 (Debian 17.11-1.pgdg13+2)` ? Alembic current revision `a94e381cb622` ? configured session role `postgres` (superuser: `True`). The report omits connection credentials.

## 1. Live schema inventory

Catalog scope includes system schemas below, but object inventories exclude PostgreSQL and information_schema internals.

### Schemas
|schema_name|
|---|
|information_schema|
|pg_catalog|
|pg_toast|
|public|


### Tables, views and other relations (43)
|table_schema|table_name|table_type|
|---|---|---|
|public|accounting_valuation_rates|BASE TABLE|
|public|accounts|BASE TABLE|
|public|ai_anomalies|BASE TABLE|
|public|ai_predictions|BASE TABLE|
|public|alembic_version|BASE TABLE|
|public|approvals|BASE TABLE|
|public|attendance|BASE TABLE|
|public|audit_logs|BASE TABLE|
|public|auth_refresh_tokens|BASE TABLE|
|public|auth_sessions|BASE TABLE|
|public|beneficiaries|BASE TABLE|
|public|branches|BASE TABLE|
|public|cashbox_journal_links|BASE TABLE|
|public|cashbox_transactions|BASE TABLE|
|public|cashboxes|BASE TABLE|
|public|currencies|BASE TABLE|
|public|customer_currency_balances|BASE TABLE|
|public|customer_ledger_entries|BASE TABLE|
|public|customer_vouchers|BASE TABLE|
|public|customers|BASE TABLE|
|public|exchange_rate_history|BASE TABLE|
|public|exchange_rates|BASE TABLE|
|public|expenses|BASE TABLE|
|public|journal_entries|BASE TABLE|
|public|journal_entry_lines|BASE TABLE|
|public|notifications|BASE TABLE|
|public|system_settings|BASE TABLE|
|public|transaction_items|BASE TABLE|
|public|transactions|BASE TABLE|
|public|transfer_details|BASE TABLE|
|public|users|BASE TABLE|
|public|v_cashbox_accounting_audit|VIEW|
|public|v_finex_balance_sheet_usd|VIEW|
|public|v_finex_customer_activity|VIEW|
|public|v_finex_customer_balances|VIEW|
|public|v_finex_customer_ledger|VIEW|
|public|v_finex_customer_statement_activity|VIEW|
|public|v_finex_documents_register|VIEW|
|public|v_finex_documents_today|VIEW|
|public|v_finex_income_statement_usd|VIEW|
|public|v_finex_transaction_archive|VIEW|
|public|v_finex_trial_balance_usd|VIEW|
|public|v_finex_vouchers_list|VIEW|


### All columns and data types (422)
|table_schema|table_name|ordinal_position|column_name|data_type|udt_name|is_nullable|column_default|numeric_precision|numeric_scale|character_maximum_length|datetime_precision|
|---|---|---|---|---|---|---|---|---|---|---|---|
|public|accounting_valuation_rates|1|valuation_id|bigint|int8|NO|None|64|0|None|None|
|public|accounting_valuation_rates|2|currency_id|integer|int4|NO|None|32|0|None|None|
|public|accounting_valuation_rates|3|usd_per_unit|numeric|numeric|NO|None|20|10|None|None|
|public|accounting_valuation_rates|4|effective_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|accounting_valuation_rates|5|created_by|integer|int4|YES|None|32|0|None|None|
|public|accounting_valuation_rates|6|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|accounting_valuation_rates|7|notes|text|text|YES|None|None|None|None|None|
|public|accounts|1|account_id|bigint|int8|NO|nextval('accounts_account_id_seq'::regclass)|64|0|None|None|
|public|accounts|2|account_code|character varying|varchar|NO|None|None|None|30|None|
|public|accounts|3|account_name|character varying|varchar|NO|None|None|None|150|None|
|public|accounts|4|account_type|character varying|varchar|NO|None|None|None|20|None|
|public|accounts|5|parent_account_id|bigint|int8|YES|None|64|0|None|None|
|public|accounts|6|is_active|boolean|bool|NO|true|None|None|None|None|
|public|accounts|7|created_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|ai_anomalies|1|anomaly_id|integer|int4|NO|None|32|0|None|None|
|public|ai_anomalies|2|transaction_id|integer|int4|NO|None|32|0|None|None|
|public|ai_anomalies|3|anomaly_type|character varying|varchar|NO|None|None|None|100|None|
|public|ai_anomalies|4|description|text|text|NO|None|None|None|None|None|
|public|ai_anomalies|5|severity|character varying|varchar|NO|None|None|None|20|None|
|public|ai_anomalies|6|detection_method|character varying|varchar|NO|'rule_based'::character varying|None|None|30|None|
|public|ai_anomalies|7|anomaly_status|character varying|varchar|NO|'pending'::character varying|None|None|20|None|
|public|ai_anomalies|8|reviewed_by|integer|int4|YES|None|32|0|None|None|
|public|ai_anomalies|9|review_notes|text|text|YES|None|None|None|None|None|
|public|ai_anomalies|10|detected_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|ai_anomalies|11|reviewed_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|ai_predictions|1|prediction_id|integer|int4|NO|None|32|0|None|None|
|public|ai_predictions|2|base_currency_id|integer|int4|NO|None|32|0|None|None|
|public|ai_predictions|3|quote_currency_id|integer|int4|NO|None|32|0|None|None|
|public|ai_predictions|4|prediction_days|integer|int4|NO|1|32|0|None|None|
|public|ai_predictions|5|predicted_direction|character varying|varchar|NO|None|None|None|20|None|
|public|ai_predictions|6|confidence_score|numeric|numeric|YES|None|5|2|None|None|
|public|ai_predictions|7|model_name|character varying|varchar|YES|None|None|None|100|None|
|public|ai_predictions|8|news_impact|character varying|varchar|YES|None|None|None|20|None|
|public|ai_predictions|9|explanation|text|text|YES|None|None|None|None|None|
|public|ai_predictions|10|predicted_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|ai_predictions|11|target_date|date|date|NO|None|None|None|None|0|
|public|alembic_version|1|version_num|character varying|varchar|NO|None|None|None|32|None|
|public|approvals|1|approval_id|integer|int4|NO|None|32|0|None|None|
|public|approvals|2|transaction_id|integer|int4|NO|None|32|0|None|None|
|public|approvals|3|requested_by|integer|int4|NO|None|32|0|None|None|
|public|approvals|4|reviewed_by|integer|int4|YES|None|32|0|None|None|
|public|approvals|5|approval_status|character varying|varchar|NO|'pending'::character varying|None|None|20|None|
|public|approvals|6|request_reason|text|text|YES|None|None|None|None|None|
|public|approvals|7|review_notes|text|text|YES|None|None|None|None|None|
|public|approvals|8|requested_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|approvals|9|reviewed_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|attendance|1|attendance_id|integer|int4|NO|None|32|0|None|None|
|public|attendance|2|user_id|integer|int4|NO|None|32|0|None|None|
|public|attendance|3|branch_id|integer|int4|NO|None|32|0|None|None|
|public|attendance|4|check_in|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|attendance|5|check_out|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|attendance|6|attendance_status|character varying|varchar|NO|'present'::character varying|None|None|20|None|
|public|attendance|7|check_in_latitude|numeric|numeric|YES|None|10|7|None|None|
|public|attendance|8|check_in_longitude|numeric|numeric|YES|None|10|7|None|None|
|public|attendance|9|notes|text|text|YES|None|None|None|None|None|
|public|audit_logs|1|audit_id|integer|int4|NO|None|32|0|None|None|
|public|audit_logs|2|user_id|integer|int4|YES|None|32|0|None|None|
|public|audit_logs|3|transaction_id|integer|int4|YES|None|32|0|None|None|
|public|audit_logs|4|action|character varying|varchar|NO|None|None|None|100|None|
|public|audit_logs|5|entity_type|character varying|varchar|YES|None|None|None|100|None|
|public|audit_logs|6|entity_id|integer|int4|YES|None|32|0|None|None|
|public|audit_logs|7|old_values|jsonb|jsonb|YES|None|None|None|None|None|
|public|audit_logs|8|new_values|jsonb|jsonb|YES|None|None|None|None|None|
|public|audit_logs|9|ip_address|inet|inet|YES|None|None|None|None|None|
|public|audit_logs|10|details|text|text|YES|None|None|None|None|None|
|public|audit_logs|11|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|auth_refresh_tokens|1|token_id|bigint|int8|NO|None|64|0|None|None|
|public|auth_refresh_tokens|2|user_id|integer|int4|NO|None|32|0|None|None|
|public|auth_refresh_tokens|3|token_hash|character varying|varchar|NO|None|None|None|None|None|
|public|auth_refresh_tokens|4|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|auth_refresh_tokens|5|expires_at|timestamp with time zone|timestamptz|NO|None|None|None|None|6|
|public|auth_refresh_tokens|6|revoked_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|auth_refresh_tokens|7|replaced_by_token_id|bigint|int8|YES|None|64|0|None|None|
|public|auth_refresh_tokens|8|session_id|bigint|int8|NO|None|64|0|None|None|
|public|auth_sessions|1|session_id|bigint|int8|NO|None|64|0|None|None|
|public|auth_sessions|2|user_id|integer|int4|NO|None|32|0|None|None|
|public|auth_sessions|3|created_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|auth_sessions|4|last_activity_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|auth_sessions|5|expires_at|timestamp with time zone|timestamptz|NO|None|None|None|None|6|
|public|auth_sessions|6|revoked_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|beneficiaries|1|beneficiary_id|integer|int4|NO|None|32|0|None|None|
|public|beneficiaries|2|customer_id|integer|int4|NO|None|32|0|None|None|
|public|beneficiaries|3|full_name_ar|character varying|varchar|NO|None|None|None|200|None|
|public|beneficiaries|4|full_name_en|character varying|varchar|YES|None|None|None|200|None|
|public|beneficiaries|5|phone|character varying|varchar|YES|None|None|None|30|None|
|public|beneficiaries|6|country|character varying|varchar|NO|'Palestine'::character varying|None|None|100|None|
|public|beneficiaries|7|city|character varying|varchar|YES|None|None|None|100|None|
|public|beneficiaries|8|address|character varying|varchar|YES|None|None|None|255|None|
|public|beneficiaries|9|document_type|character varying|varchar|YES|None|None|None|50|None|
|public|beneficiaries|10|document_number|character varying|varchar|YES|None|None|None|50|None|
|public|beneficiaries|11|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|branches|1|branch_id|integer|int4|NO|None|32|0|None|None|
|public|branches|2|branch_name|character varying|varchar|NO|None|None|None|100|None|
|public|branches|3|location|character varying|varchar|YES|None|None|None|255|None|
|public|branches|4|phone|character varying|varchar|YES|None|None|None|20|None|
|public|branches|5|created_at|timestamp with time zone|timestamptz|YES|CURRENT_TIMESTAMP|None|None|None|6|
|public|cashbox_journal_links|1|link_id|bigint|int8|NO|None|64|0|None|None|
|public|cashbox_journal_links|2|cashbox_transaction_id|integer|int4|NO|None|32|0|None|None|
|public|cashbox_journal_links|3|journal_entry_id|bigint|int8|NO|None|64|0|None|None|
|public|cashbox_journal_links|4|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|cashbox_transactions|1|cashbox_transaction_id|integer|int4|NO|None|32|0|None|None|
|public|cashbox_transactions|2|cashbox_id|integer|int4|NO|None|32|0|None|None|
|public|cashbox_transactions|3|transaction_id|integer|int4|YES|None|32|0|None|None|
|public|cashbox_transactions|4|user_id|integer|int4|NO|None|32|0|None|None|
|public|cashbox_transactions|5|transaction_type|character varying|varchar|NO|None|None|None|20|None|
|public|cashbox_transactions|6|amount|numeric|numeric|NO|None|18|2|None|None|
|public|cashbox_transactions|7|balance_before|numeric|numeric|NO|None|18|2|None|None|
|public|cashbox_transactions|8|balance_after|numeric|numeric|NO|None|18|2|None|None|
|public|cashbox_transactions|9|notes|text|text|YES|None|None|None|None|None|
|public|cashbox_transactions|10|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|cashbox_transactions|11|idempotency_key|uuid|uuid|YES|None|None|None|None|None|
|public|cashboxes|1|cashbox_id|integer|int4|NO|None|32|0|None|None|
|public|cashboxes|2|branch_id|integer|int4|NO|None|32|0|None|None|
|public|cashboxes|3|currency_id|integer|int4|NO|None|32|0|None|None|
|public|cashboxes|4|balance|numeric|numeric|NO|0|18|2|None|None|
|public|cashboxes|5|is_active|boolean|bool|NO|true|None|None|None|None|
|public|cashboxes|6|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|cashboxes|7|updated_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|currencies|1|currency_id|integer|int4|NO|None|32|0|None|None|
|public|currencies|2|currency_code|character varying|varchar|NO|None|None|None|3|None|
|public|currencies|3|currency_name|character varying|varchar|NO|None|None|None|100|None|
|public|currencies|4|currency_symbol|character varying|varchar|YES|None|None|None|10|None|
|public|currencies|5|is_active|boolean|bool|NO|true|None|None|None|None|
|public|currencies|6|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|currencies|7|exchange_priority|integer|int4|YES|None|32|0|None|None|
|public|customer_currency_balances|1|balance|numeric|numeric|NO|0|20|2|None|None|
|public|customer_currency_balances|2|currency_id|integer|int4|NO|None|32|0|None|None|
|public|customer_currency_balances|3|customer_id|integer|int4|NO|None|32|0|None|None|
|public|customer_currency_balances|4|updated_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|customer_ledger_entries|1|balance_after|numeric|numeric|NO|None|20|2|None|None|
|public|customer_ledger_entries|2|created_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|customer_ledger_entries|3|currency_id|integer|int4|NO|None|32|0|None|None|
|public|customer_ledger_entries|4|customer_id|integer|int4|NO|None|32|0|None|None|
|public|customer_ledger_entries|5|delta|numeric|numeric|NO|None|20|2|None|None|
|public|customer_ledger_entries|6|ledger_id|bigint|int8|NO|None|64|0|None|None|
|public|customer_ledger_entries|7|voucher_id|bigint|int8|NO|None|64|0|None|None|
|public|customer_vouchers|1|amount|numeric|numeric|NO|None|18|4|None|None|
|public|customer_vouchers|2|approved_by|integer|int4|YES|None|32|0|None|None|
|public|customer_vouchers|3|branch_id|integer|int4|NO|None|32|0|None|None|
|public|customer_vouchers|4|cashbox_id|integer|int4|NO|None|32|0|None|None|
|public|customer_vouchers|5|cashbox_movement_id|integer|int4|YES|None|32|0|None|None|
|public|customer_vouchers|6|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|customer_vouchers|7|created_by|integer|int4|NO|None|32|0|None|None|
|public|customer_vouchers|8|currency_id|integer|int4|NO|None|32|0|None|None|
|public|customer_vouchers|9|customer_id|integer|int4|NO|None|32|0|None|None|
|public|customer_vouchers|10|description|text|text|YES|None|None|None|None|None|
|public|customer_vouchers|11|idempotency_key|uuid|uuid|NO|None|None|None|None|None|
|public|customer_vouchers|12|journal_entry_id|bigint|int8|YES|None|64|0|None|None|
|public|customer_vouchers|13|posted_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|customer_vouchers|14|voucher_id|bigint|int8|NO|None|64|0|None|None|
|public|customer_vouchers|15|voucher_purpose|character varying|varchar|YES|None|None|None|32|None|
|public|customer_vouchers|16|voucher_status|character varying|varchar|NO|'draft'::character varying|None|None|20|None|
|public|customer_vouchers|17|voucher_type|character varying|varchar|NO|None|None|None|10|None|
|public|customers|1|customer_id|integer|int4|NO|None|32|0|None|None|
|public|customers|2|full_name_ar|character varying|varchar|YES|None|None|None|200|None|
|public|customers|3|full_name_en|character varying|varchar|YES|None|None|None|200|None|
|public|customers|4|street|character varying|varchar|YES|None|None|None|200|None|
|public|customers|5|city|character varying|varchar|YES|None|None|None|100|None|
|public|customers|6|phone|character varying|varchar|YES|None|None|None|30|None|
|public|customers|7|country|character varying|varchar|YES|'Palestine'::character varying|None|None|100|None|
|public|customers|8|work_sector|character varying|varchar|YES|None|None|None|150|None|
|public|customers|9|customer_status|character varying|varchar|YES|None|None|None|50|None|
|public|customers|10|document_type|character varying|varchar|YES|None|None|None|50|None|
|public|customers|11|document_number|character varying|varchar|YES|None|None|None|50|None|
|public|customers|12|document_image_path|text|text|YES|None|None|None|None|None|
|public|customers|13|created_at|timestamp with time zone|timestamptz|YES|CURRENT_TIMESTAMP|None|None|None|6|
|public|exchange_rate_history|1|history_id|bigint|int8|NO|None|64|0|None|None|
|public|exchange_rate_history|2|rate_id|integer|int4|NO|None|32|0|None|None|
|public|exchange_rate_history|3|base_currency_id|integer|int4|NO|None|32|0|None|None|
|public|exchange_rate_history|4|quote_currency_id|integer|int4|NO|None|32|0|None|None|
|public|exchange_rate_history|5|old_buy_rate|numeric|numeric|YES|None|None|None|None|None|
|public|exchange_rate_history|6|old_sell_rate|numeric|numeric|YES|None|None|None|None|None|
|public|exchange_rate_history|7|new_buy_rate|numeric|numeric|NO|None|None|None|None|None|
|public|exchange_rate_history|8|new_sell_rate|numeric|numeric|NO|None|None|None|None|None|
|public|exchange_rate_history|9|changed_by|integer|int4|NO|None|32|0|None|None|
|public|exchange_rate_history|10|changed_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|exchange_rate_history|11|change_type|character varying|varchar|NO|None|None|None|None|None|
|public|exchange_rates|1|rate_id|integer|int4|NO|None|32|0|None|None|
|public|exchange_rates|2|base_currency_id|integer|int4|NO|None|32|0|None|None|
|public|exchange_rates|3|quote_currency_id|integer|int4|NO|None|32|0|None|None|
|public|exchange_rates|4|buy_rate|numeric|numeric|NO|None|18|8|None|None|
|public|exchange_rates|5|sell_rate|numeric|numeric|NO|None|18|8|None|None|
|public|exchange_rates|6|updated_by|integer|int4|NO|None|32|0|None|None|
|public|exchange_rates|7|updated_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|expenses|1|expense_id|bigint|int8|NO|nextval('expenses_expense_id_seq'::regclass)|64|0|None|None|
|public|expenses|2|branch_id|bigint|int8|NO|None|64|0|None|None|
|public|expenses|3|account_id|bigint|int8|NO|None|64|0|None|None|
|public|expenses|4|currency_id|bigint|int8|NO|None|64|0|None|None|
|public|expenses|5|amount|numeric|numeric|NO|None|18|4|None|None|
|public|expenses|6|expense_date|date|date|NO|CURRENT_DATE|None|None|None|0|
|public|expenses|7|description|text|text|YES|None|None|None|None|None|
|public|expenses|8|payment_method|character varying|varchar|NO|'cash'::character varying|None|None|20|None|
|public|expenses|9|cashbox_id|bigint|int8|YES|None|64|0|None|None|
|public|expenses|10|journal_entry_id|bigint|int8|YES|None|64|0|None|None|
|public|expenses|11|created_by|bigint|int8|NO|None|64|0|None|None|
|public|expenses|12|created_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|journal_entries|1|entry_id|bigint|int8|NO|nextval('journal_entries_entry_id_seq'::regclass)|64|0|None|None|
|public|journal_entries|2|entry_number|character varying|varchar|NO|None|None|None|50|None|
|public|journal_entries|3|entry_date|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|journal_entries|4|branch_id|bigint|int8|YES|None|64|0|None|None|
|public|journal_entries|5|transaction_id|bigint|int8|YES|None|64|0|None|None|
|public|journal_entries|6|created_by|bigint|int8|YES|None|64|0|None|None|
|public|journal_entries|7|description|text|text|YES|None|None|None|None|None|
|public|journal_entries|8|entry_status|character varying|varchar|NO|'draft'::character varying|None|None|20|None|
|public|journal_entries|9|created_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|journal_entry_lines|1|line_id|bigint|int8|NO|nextval('journal_entry_lines_line_id_seq'::regclass)|64|0|None|None|
|public|journal_entry_lines|2|entry_id|bigint|int8|NO|None|64|0|None|None|
|public|journal_entry_lines|3|account_id|bigint|int8|NO|None|64|0|None|None|
|public|journal_entry_lines|4|currency_id|bigint|int8|NO|None|64|0|None|None|
|public|journal_entry_lines|5|debit|numeric|numeric|NO|0|18|4|None|None|
|public|journal_entry_lines|6|credit|numeric|numeric|NO|0|18|4|None|None|
|public|journal_entry_lines|7|exchange_rate|numeric|numeric|NO|1|18|8|None|None|
|public|journal_entry_lines|8|description|text|text|YES|None|None|None|None|None|
|public|journal_entry_lines|9|debit_usd|numeric|numeric|YES|None|20|4|None|None|
|public|journal_entry_lines|10|credit_usd|numeric|numeric|YES|None|20|4|None|None|
|public|notifications|1|notification_id|integer|int4|NO|None|32|0|None|None|
|public|notifications|2|user_id|integer|int4|NO|None|32|0|None|None|
|public|notifications|3|transaction_id|integer|int4|YES|None|32|0|None|None|
|public|notifications|4|title|character varying|varchar|NO|None|None|None|200|None|
|public|notifications|5|message|text|text|NO|None|None|None|None|None|
|public|notifications|6|notification_type|character varying|varchar|NO|'general'::character varying|None|None|30|None|
|public|notifications|7|is_read|boolean|bool|NO|false|None|None|None|None|
|public|notifications|8|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|notifications|9|read_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|system_settings|1|setting_key|character varying|varchar|NO|None|None|None|100|None|
|public|system_settings|2|setting_value|text|text|NO|None|None|None|None|None|
|public|system_settings|3|description|text|text|YES|None|None|None|None|None|
|public|system_settings|4|updated_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|transaction_items|1|item_id|integer|int4|NO|None|32|0|None|None|
|public|transaction_items|2|transaction_id|integer|int4|NO|None|32|0|None|None|
|public|transaction_items|3|currency_id|integer|int4|NO|None|32|0|None|None|
|public|transaction_items|4|item_type|character varying|varchar|NO|None|None|None|20|None|
|public|transaction_items|5|amount|numeric|numeric|NO|None|18|2|None|None|
|public|transaction_items|6|exchange_rate|numeric|numeric|YES|None|18|8|None|None|
|public|transaction_items|7|notes|text|text|YES|None|None|None|None|None|
|public|transaction_items|8|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|transactions|1|transaction_id|integer|int4|NO|None|32|0|None|None|
|public|transactions|2|branch_id|integer|int4|NO|None|32|0|None|None|
|public|transactions|3|user_id|integer|int4|NO|None|32|0|None|None|
|public|transactions|4|customer_id|integer|int4|YES|None|32|0|None|None|
|public|transactions|5|beneficiary_id|integer|int4|YES|None|32|0|None|None|
|public|transactions|6|transaction_type|character varying|varchar|NO|None|None|None|30|None|
|public|transactions|7|from_currency_id|integer|int4|NO|None|32|0|None|None|
|public|transactions|8|to_currency_id|integer|int4|NO|None|32|0|None|None|
|public|transactions|9|amount|numeric|numeric|NO|None|18|2|None|None|
|public|transactions|10|exchange_rate|numeric|numeric|YES|None|18|8|None|None|
|public|transactions|11|converted_amount|numeric|numeric|YES|None|18|2|None|None|
|public|transactions|12|transaction_status|character varying|varchar|NO|'pending'::character varying|None|None|30|None|
|public|transactions|13|notes|text|text|YES|None|None|None|None|None|
|public|transactions|14|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|transactions|15|transaction_category|character varying|varchar|YES|'quick'::character varying|None|None|20|None|
|public|transactions|16|transfer_reference|character varying|varchar|YES|None|None|None|50|None|
|public|transactions|17|qr_token_hash|character varying|varchar|YES|None|None|None|64|None|
|public|transactions|18|qr_expires_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|transactions|19|invoice_number|character varying|varchar|YES|None|None|None|50|None|
|public|transactions|20|invoice_issued_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|transactions|21|amount_usd|numeric|numeric|YES|None|20|4|None|None|
|public|transactions|22|usd_conversion_rate|numeric|numeric|YES|None|20|8|None|None|
|public|transactions|23|customer_verification_required|boolean|bool|YES|None|None|None|None|None|
|public|transfer_details|1|transfer_id|bigint|int8|NO|None|64|0|None|None|
|public|transfer_details|2|transaction_id|integer|int4|NO|None|32|0|None|None|
|public|transfer_details|3|fee_amount|numeric|numeric|NO|0|None|None|None|None|
|public|transfer_details|4|fee_currency_id|integer|int4|YES|None|32|0|None|None|
|public|transfer_details|5|sending_branch_id|integer|int4|NO|None|32|0|None|None|
|public|transfer_details|6|payout_branch_id|integer|int4|YES|None|32|0|None|None|
|public|transfer_details|7|payout_cashbox_id|integer|int4|YES|None|32|0|None|None|
|public|transfer_details|8|payout_user_id|integer|int4|YES|None|32|0|None|None|
|public|transfer_details|9|payout_status|character varying|varchar|NO|'pending'::character varying|None|None|None|None|
|public|transfer_details|10|paid_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|transfer_details|11|created_at|timestamp with time zone|timestamptz|NO|now()|None|None|None|6|
|public|users|1|user_id|integer|int4|NO|None|32|0|None|None|
|public|users|2|branch_id|integer|int4|NO|None|32|0|None|None|
|public|users|3|full_name|character varying|varchar|NO|None|None|None|150|None|
|public|users|4|username|character varying|varchar|NO|None|None|None|100|None|
|public|users|5|password_hash|character varying|varchar|NO|None|None|None|255|None|
|public|users|6|role|character varying|varchar|NO|None|None|None|20|None|
|public|users|7|phone|character varying|varchar|YES|None|None|None|20|None|
|public|users|8|is_active|boolean|bool|NO|true|None|None|None|None|
|public|users|9|created_at|timestamp with time zone|timestamptz|NO|CURRENT_TIMESTAMP|None|None|None|6|
|public|users|10|can_manage_exchange_rates|boolean|bool|NO|false|None|None|None|None|
|public|v_cashbox_accounting_audit|1|cashbox_transaction_id|integer|int4|YES|None|32|0|None|None|
|public|v_cashbox_accounting_audit|2|transaction_id|integer|int4|YES|None|32|0|None|None|
|public|v_cashbox_accounting_audit|3|cashbox_id|integer|int4|YES|None|32|0|None|None|
|public|v_cashbox_accounting_audit|4|cashbox_branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_cashbox_accounting_audit|5|transaction_type|character varying|varchar|YES|None|None|None|20|None|
|public|v_cashbox_accounting_audit|6|amount|numeric|numeric|YES|None|18|2|None|None|
|public|v_cashbox_accounting_audit|7|movement_date|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_cashbox_accounting_audit|8|journal_entry_id|bigint|int8|YES|None|64|0|None|None|
|public|v_cashbox_accounting_audit|9|journal_status|character varying|varchar|YES|None|None|None|20|None|
|public|v_cashbox_accounting_audit|10|journal_branch_id|bigint|int8|YES|None|64|0|None|None|
|public|v_cashbox_accounting_audit|11|accounting_status|text|text|YES|None|None|None|None|None|
|public|v_finex_balance_sheet_usd|1|account_code|character varying|varchar|YES|None|None|None|30|None|
|public|v_finex_balance_sheet_usd|2|account_name|character varying|varchar|YES|None|None|None|150|None|
|public|v_finex_balance_sheet_usd|3|account_type|character varying|varchar|YES|None|None|None|20|None|
|public|v_finex_balance_sheet_usd|4|amount_usd|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_activity|1|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_activity|2|source_type|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_activity|3|source_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_customer_activity|4|document_number|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_activity|5|operation_type|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_activity|6|operation_date|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_customer_activity|7|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_activity|8|amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_activity|9|second_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_activity|10|second_amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_activity|11|status|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_activity|12|description|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_activity|13|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_activity|14|employee_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_balances|1|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_balances|2|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_balances|3|currency_code|character varying|varchar|YES|None|None|None|3|None|
|public|v_finex_customer_balances|4|balance|numeric|numeric|YES|None|20|2|None|None|
|public|v_finex_customer_balances|5|customer_credit|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_balances|6|customer_debt|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_ledger|1|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_ledger|2|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_ledger|3|created_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_customer_ledger|4|ledger_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_customer_ledger|5|voucher_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_customer_ledger|6|voucher_type|character varying|varchar|YES|None|None|None|10|None|
|public|v_finex_customer_ledger|7|voucher_purpose|character varying|varchar|YES|None|None|None|32|None|
|public|v_finex_customer_ledger|8|description|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_ledger|9|delta|numeric|numeric|YES|None|20|2|None|None|
|public|v_finex_customer_ledger|10|balance_after|numeric|numeric|YES|None|20|2|None|None|
|public|v_finex_customer_ledger|11|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_ledger|12|created_by|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_statement_activity|1|source_type|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|2|source_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_customer_statement_activity|3|document_number|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|4|operation_type|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|5|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_statement_activity|6|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_statement_activity|7|employee_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_statement_activity|8|operation_date|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_customer_statement_activity|9|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_statement_activity|10|currency_code|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|11|amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|12|second_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_customer_statement_activity|13|second_currency_code|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|14|second_amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|15|status|text|text|YES|None|None|None|None|None|
|public|v_finex_customer_statement_activity|16|description|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|1|source_type|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|2|source_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_documents_register|3|document_number|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|4|operation_type|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|5|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_register|6|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_register|7|employee_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_register|8|operation_date|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_documents_register|9|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_register|10|currency_code|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|11|amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_documents_register|12|second_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_register|13|second_currency_code|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|14|second_amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_documents_register|15|status|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_register|16|description|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|1|source_type|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|2|source_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_documents_today|3|document_number|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|4|operation_type|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|5|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_today|6|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_today|7|employee_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_today|8|operation_date|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_documents_today|9|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_today|10|currency_code|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|11|amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_documents_today|12|second_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_documents_today|13|second_currency_code|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|14|second_amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_documents_today|15|status|text|text|YES|None|None|None|None|None|
|public|v_finex_documents_today|16|description|text|text|YES|None|None|None|None|None|
|public|v_finex_income_statement_usd|1|account_code|character varying|varchar|YES|None|None|None|30|None|
|public|v_finex_income_statement_usd|2|account_name|character varying|varchar|YES|None|None|None|150|None|
|public|v_finex_income_statement_usd|3|account_type|character varying|varchar|YES|None|None|None|20|None|
|public|v_finex_income_statement_usd|4|amount_usd|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_transaction_archive|1|transaction_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|2|created_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_transaction_archive|3|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|4|user_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|5|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|6|beneficiary_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|7|transaction_type|character varying|varchar|YES|None|None|None|30|None|
|public|v_finex_transaction_archive|8|transaction_category|character varying|varchar|YES|None|None|None|20|None|
|public|v_finex_transaction_archive|9|transaction_status|character varying|varchar|YES|None|None|None|30|None|
|public|v_finex_transaction_archive|10|from_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|11|to_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|12|amount|numeric|numeric|YES|None|18|2|None|None|
|public|v_finex_transaction_archive|13|amount_usd|numeric|numeric|YES|None|20|4|None|None|
|public|v_finex_transaction_archive|14|exchange_rate|numeric|numeric|YES|None|18|8|None|None|
|public|v_finex_transaction_archive|15|usd_conversion_rate|numeric|numeric|YES|None|20|8|None|None|
|public|v_finex_transaction_archive|16|transfer_reference|character varying|varchar|YES|None|None|None|50|None|
|public|v_finex_transaction_archive|17|invoice_number|character varying|varchar|YES|None|None|None|50|None|
|public|v_finex_transaction_archive|18|fee_amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_transaction_archive|19|fee_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|20|payout_status|character varying|varchar|YES|None|None|None|None|None|
|public|v_finex_transaction_archive|21|payout_branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_transaction_archive|22|paid_at|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_trial_balance_usd|1|account_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_trial_balance_usd|2|account_code|character varying|varchar|YES|None|None|None|30|None|
|public|v_finex_trial_balance_usd|3|account_name|character varying|varchar|YES|None|None|None|150|None|
|public|v_finex_trial_balance_usd|4|account_type|character varying|varchar|YES|None|None|None|20|None|
|public|v_finex_trial_balance_usd|5|total_debit_usd|numeric|numeric|YES|None|20|4|None|None|
|public|v_finex_trial_balance_usd|6|total_credit_usd|numeric|numeric|YES|None|20|4|None|None|
|public|v_finex_trial_balance_usd|7|net_debit_usd|numeric|numeric|YES|None|20|4|None|None|
|public|v_finex_vouchers_list|1|source_type|text|text|YES|None|None|None|None|None|
|public|v_finex_vouchers_list|2|source_id|bigint|int8|YES|None|64|0|None|None|
|public|v_finex_vouchers_list|3|document_number|text|text|YES|None|None|None|None|None|
|public|v_finex_vouchers_list|4|operation_type|text|text|YES|None|None|None|None|None|
|public|v_finex_vouchers_list|5|customer_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_vouchers_list|6|branch_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_vouchers_list|7|employee_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_vouchers_list|8|operation_date|timestamp with time zone|timestamptz|YES|None|None|None|None|6|
|public|v_finex_vouchers_list|9|currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_vouchers_list|10|amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_vouchers_list|11|second_currency_id|integer|int4|YES|None|32|0|None|None|
|public|v_finex_vouchers_list|12|second_amount|numeric|numeric|YES|None|None|None|None|None|
|public|v_finex_vouchers_list|13|status|text|text|YES|None|None|None|None|None|
|public|v_finex_vouchers_list|14|description|text|text|YES|None|None|None|None|None|


### Constraints (188)
|schema|table|name|type|definition|
|---|---|---|---|---|
|public|accounting_valuation_rates|accounting_valuation_rates_created_by_fkey|FOREIGN KEY|FOREIGN KEY (created_by) REFERENCES users(user_id)|
|public|accounting_valuation_rates|accounting_valuation_rates_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|accounting_valuation_rates|accounting_valuation_rates_pkey|PRIMARY KEY|PRIMARY KEY (valuation_id)|
|public|accounting_valuation_rates|accounting_valuation_rates_usd_per_unit_check|CHECK|CHECK (usd_per_unit > 0::numeric)|
|public|accounting_valuation_rates|uq_accounting_valuation_time|UNIQUE|UNIQUE (currency_id, effective_at)|
|public|accounts|accounts_account_code_key|UNIQUE|UNIQUE (account_code)|
|public|accounts|accounts_parent_account_id_fkey|FOREIGN KEY|FOREIGN KEY (parent_account_id) REFERENCES accounts(account_id)|
|public|accounts|accounts_pkey|PRIMARY KEY|PRIMARY KEY (account_id)|
|public|accounts|chk_account_type|CHECK|CHECK (account_type::text = ANY (ARRAY['asset'::character varying::text, 'liability'::character varying::text, 'equity'::character varying::text, 'revenue'::character varying::text, 'expense'::character varying::text]))|
|public|ai_anomalies|ai_anomalies_anomaly_status_check|CHECK|CHECK (anomaly_status::text = ANY (ARRAY['pending'::character varying::text, 'reviewed'::character varying::text, 'dismissed'::character varying::text]))|
|public|ai_anomalies|ai_anomalies_pkey|PRIMARY KEY|PRIMARY KEY (anomaly_id)|
|public|ai_anomalies|ai_anomalies_severity_check|CHECK|CHECK (severity::text = ANY (ARRAY['low'::character varying::text, 'medium'::character varying::text, 'high'::character varying::text, 'critical'::character varying::text]))|
|public|ai_anomalies|chk_anomaly_review|CHECK|CHECK (anomaly_status::text = 'pending'::text AND reviewed_by IS NULL AND reviewed_at IS NULL OR (anomaly_status::text = ANY (ARRAY['reviewed'::character varying::text, 'dismissed'::character varying::text])) AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)|
|public|ai_anomalies|fk_anomaly_reviewer|FOREIGN KEY|FOREIGN KEY (reviewed_by) REFERENCES users(user_id)|
|public|ai_anomalies|fk_anomaly_transaction|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|ai_predictions|ai_predictions_base_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (base_currency_id) REFERENCES currencies(currency_id)|
|public|ai_predictions|ai_predictions_confidence_score_check|CHECK|CHECK (confidence_score >= 0::numeric AND confidence_score <= 100::numeric)|
|public|ai_predictions|ai_predictions_news_impact_check|CHECK|CHECK (news_impact::text = ANY (ARRAY['positive'::character varying::text, 'negative'::character varying::text, 'neutral'::character varying::text]))|
|public|ai_predictions|ai_predictions_pkey|PRIMARY KEY|PRIMARY KEY (prediction_id)|
|public|ai_predictions|ai_predictions_predicted_direction_check|CHECK|CHECK (predicted_direction::text = ANY (ARRAY['up'::character varying::text, 'down'::character varying::text, 'stable'::character varying::text]))|
|public|ai_predictions|ai_predictions_prediction_days_check|CHECK|CHECK (prediction_days = ANY (ARRAY[1, 2]))|
|public|ai_predictions|ai_predictions_quote_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (quote_currency_id) REFERENCES currencies(currency_id)|
|public|ai_predictions|chk_prediction_different_currencies|CHECK|CHECK (base_currency_id <> quote_currency_id)|
|public|alembic_version|alembic_version_pkc|PRIMARY KEY|PRIMARY KEY (version_num)|
|public|approvals|approvals_approval_status_check|CHECK|CHECK (approval_status::text = ANY (ARRAY['pending'::character varying::text, 'approved'::character varying::text, 'rejected'::character varying::text]))|
|public|approvals|approvals_pkey|PRIMARY KEY|PRIMARY KEY (approval_id)|
|public|approvals|chk_approval_review|CHECK|CHECK (approval_status::text = 'pending'::text AND reviewed_by IS NULL AND reviewed_at IS NULL OR (approval_status::text = ANY (ARRAY['approved'::character varying::text, 'rejected'::character varying::text])) AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)|
|public|approvals|fk_approval_requested_by|FOREIGN KEY|FOREIGN KEY (requested_by) REFERENCES users(user_id)|
|public|approvals|fk_approval_reviewed_by|FOREIGN KEY|FOREIGN KEY (reviewed_by) REFERENCES users(user_id)|
|public|approvals|fk_approval_transaction|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|attendance|attendance_attendance_status_check|CHECK|CHECK (attendance_status::text = ANY (ARRAY['present'::character varying::text, 'late'::character varying::text, 'absent'::character varying::text]))|
|public|attendance|attendance_pkey|PRIMARY KEY|PRIMARY KEY (attendance_id)|
|public|attendance|chk_attendance_latitude|CHECK|CHECK (check_in_latitude >= '-90'::integer::numeric AND check_in_latitude <= 90::numeric)|
|public|attendance|chk_attendance_longitude|CHECK|CHECK (check_in_longitude >= '-180'::integer::numeric AND check_in_longitude <= 180::numeric)|
|public|attendance|chk_attendance_times|CHECK|CHECK (check_out IS NULL OR check_out >= check_in)|
|public|attendance|fk_attendance_branch|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|attendance|fk_attendance_user|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id)|
|public|audit_logs|audit_logs_pkey|PRIMARY KEY|PRIMARY KEY (audit_id)|
|public|audit_logs|fk_audit_transaction|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|audit_logs|fk_audit_user|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id)|
|public|auth_refresh_tokens|auth_refresh_tokens_pkey|PRIMARY KEY|PRIMARY KEY (token_id)|
|public|auth_refresh_tokens|auth_refresh_tokens_replaced_by_token_id_fkey|FOREIGN KEY|FOREIGN KEY (replaced_by_token_id) REFERENCES auth_refresh_tokens(token_id)|
|public|auth_refresh_tokens|auth_refresh_tokens_token_hash_key|UNIQUE|UNIQUE (token_hash)|
|public|auth_refresh_tokens|auth_refresh_tokens_user_id_fkey|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE|
|public|auth_refresh_tokens|chk_refresh_token_expiry|CHECK|CHECK (expires_at > created_at)|
|public|auth_refresh_tokens|chk_refresh_token_hash|CHECK|CHECK (token_hash::text ~ '^[0-9a-f]{64}$'::text)|
|public|auth_refresh_tokens|fk_auth_refresh_tokens_session_user|FOREIGN KEY|FOREIGN KEY (session_id, user_id) REFERENCES auth_sessions(session_id, user_id) ON DELETE CASCADE|
|public|auth_sessions|auth_sessions_pkey|PRIMARY KEY|PRIMARY KEY (session_id)|
|public|auth_sessions|auth_sessions_user_id_fkey|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE|
|public|auth_sessions|chk_auth_session_expiry|CHECK|CHECK (expires_at > created_at)|
|public|auth_sessions|uq_auth_sessions_session_user|UNIQUE|UNIQUE (session_id, user_id)|
|public|beneficiaries|beneficiaries_pkey|PRIMARY KEY|PRIMARY KEY (beneficiary_id)|
|public|beneficiaries|chk_beneficiary_document|CHECK|CHECK (document_number IS NULL OR document_type IS NULL OR document_type::text = 'palestinian_id'::text AND document_number::text ~ '^[0-9]{9}$'::text OR document_type::text = 'passport'::text AND document_number::text ~ '^[A-Za-z0-9]+$'::text OR document_type::text = 'other'::text AND length(TRIM(BOTH FROM document_number)) > 0)|
|public|beneficiaries|chk_beneficiary_name|CHECK|CHECK (length(TRIM(BOTH FROM full_name_ar)) > 0)|
|public|beneficiaries|fk_beneficiary_customer|FOREIGN KEY|FOREIGN KEY (customer_id) REFERENCES customers(customer_id)|
|public|branches|branches_pkey|PRIMARY KEY|PRIMARY KEY (branch_id)|
|public|cashbox_journal_links|cashbox_journal_links_pkey|PRIMARY KEY|PRIMARY KEY (link_id)|
|public|cashbox_journal_links|fk_link_cashbox_movement|FOREIGN KEY|FOREIGN KEY (cashbox_transaction_id) REFERENCES cashbox_transactions(cashbox_transaction_id)|
|public|cashbox_journal_links|fk_link_journal_entry|FOREIGN KEY|FOREIGN KEY (journal_entry_id) REFERENCES journal_entries(entry_id)|
|public|cashbox_journal_links|uq_cashbox_movement_journal|UNIQUE|UNIQUE (cashbox_transaction_id)|
|public|cashbox_transactions|cashbox_transactions_amount_check|CHECK|CHECK (amount > 0::numeric)|
|public|cashbox_transactions|cashbox_transactions_pkey|PRIMARY KEY|PRIMARY KEY (cashbox_transaction_id)|
|public|cashbox_transactions|cashbox_transactions_transaction_type_check|CHECK|CHECK (transaction_type::text = ANY (ARRAY['deposit'::character varying::text, 'withdrawal'::character varying::text]))|
|public|cashbox_transactions|chk_cashbox_transaction_amount|CHECK|CHECK (transaction_type::text = 'deposit'::text AND balance_after = (balance_before + amount) OR transaction_type::text = 'withdrawal'::text AND balance_after = (balance_before - amount))|
|public|cashbox_transactions|chk_cashbox_transaction_balances|CHECK|CHECK (balance_before >= 0::numeric AND balance_after >= 0::numeric)|
|public|cashbox_transactions|fk_cashbox_transaction_cashbox|FOREIGN KEY|FOREIGN KEY (cashbox_id) REFERENCES cashboxes(cashbox_id)|
|public|cashbox_transactions|fk_cashbox_transaction_financial_transaction|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|cashbox_transactions|fk_cashbox_transaction_user|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id)|
|public|cashbox_transactions|trg_ensure_cashbox_movement_accounted|t|TRIGGER DEFERRABLE INITIALLY DEFERRED|
|public|cashboxes|cashboxes_pkey|PRIMARY KEY|PRIMARY KEY (cashbox_id)|
|public|cashboxes|chk_cashbox_balance|CHECK|CHECK (balance >= 0::numeric)|
|public|cashboxes|fk_cashbox_branch|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|cashboxes|fk_cashbox_currency|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|cashboxes|uq_branch_currency|UNIQUE|UNIQUE (branch_id, currency_id)|
|public|currencies|chk_exchange_priority_positive|CHECK|CHECK (exchange_priority IS NOT NULL AND exchange_priority > 0)|
|public|currencies|chk_fixed_currency_priority|CHECK|CHECK (currency_code::text = 'USD'::text AND exchange_priority = 1 OR currency_code::text = 'JOD'::text AND exchange_priority = 2 OR currency_code::text = 'EUR'::text AND exchange_priority = 3 OR currency_code::text = 'ILS'::text AND exchange_priority = 4)|
|public|currencies|currencies_currency_code_key|UNIQUE|UNIQUE (currency_code)|
|public|currencies|currencies_pkey|PRIMARY KEY|PRIMARY KEY (currency_id)|
|public|currencies|uq_exchange_priority|UNIQUE|UNIQUE (exchange_priority)|
|public|customer_currency_balances|customer_currency_balances_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|customer_currency_balances|customer_currency_balances_customer_id_fkey|FOREIGN KEY|FOREIGN KEY (customer_id) REFERENCES customers(customer_id)|
|public|customer_currency_balances|customer_currency_balances_pkey|PRIMARY KEY|PRIMARY KEY (customer_id, currency_id)|
|public|customer_ledger_entries|customer_ledger_entries_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|customer_ledger_entries|customer_ledger_entries_customer_id_fkey|FOREIGN KEY|FOREIGN KEY (customer_id) REFERENCES customers(customer_id)|
|public|customer_ledger_entries|customer_ledger_entries_delta_check|CHECK|CHECK (delta <> 0::numeric)|
|public|customer_ledger_entries|customer_ledger_entries_pkey|PRIMARY KEY|PRIMARY KEY (ledger_id)|
|public|customer_ledger_entries|customer_ledger_entries_voucher_id_fkey|FOREIGN KEY|FOREIGN KEY (voucher_id) REFERENCES customer_vouchers(voucher_id)|
|public|customer_ledger_entries|customer_ledger_entries_voucher_id_key|UNIQUE|UNIQUE (voucher_id)|
|public|customer_vouchers|customer_vouchers_amount_check|CHECK|CHECK (amount > 0::numeric)|
|public|customer_vouchers|customer_vouchers_approved_by_fkey|FOREIGN KEY|FOREIGN KEY (approved_by) REFERENCES users(user_id)|
|public|customer_vouchers|customer_vouchers_branch_id_fkey|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|customer_vouchers|customer_vouchers_cashbox_id_fkey|FOREIGN KEY|FOREIGN KEY (cashbox_id) REFERENCES cashboxes(cashbox_id)|
|public|customer_vouchers|customer_vouchers_cashbox_movement_id_fkey|FOREIGN KEY|FOREIGN KEY (cashbox_movement_id) REFERENCES cashbox_transactions(cashbox_transaction_id)|
|public|customer_vouchers|customer_vouchers_created_by_fkey|FOREIGN KEY|FOREIGN KEY (created_by) REFERENCES users(user_id)|
|public|customer_vouchers|customer_vouchers_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|customer_vouchers|customer_vouchers_customer_id_fkey|FOREIGN KEY|FOREIGN KEY (customer_id) REFERENCES customers(customer_id)|
|public|customer_vouchers|customer_vouchers_idempotency_key_key|UNIQUE|UNIQUE (idempotency_key)|
|public|customer_vouchers|customer_vouchers_journal_entry_id_fkey|FOREIGN KEY|FOREIGN KEY (journal_entry_id) REFERENCES journal_entries(entry_id)|
|public|customer_vouchers|customer_vouchers_journal_entry_id_key|UNIQUE|UNIQUE (journal_entry_id)|
|public|customer_vouchers|customer_vouchers_pkey|PRIMARY KEY|PRIMARY KEY (voucher_id)|
|public|customer_vouchers|customer_vouchers_voucher_status_check|CHECK|CHECK (voucher_status::text = ANY (ARRAY['draft'::character varying::text, 'posted'::character varying::text]))|
|public|customer_vouchers|customer_vouchers_voucher_type_check|CHECK|CHECK (voucher_type::text = ANY (ARRAY['receipt'::character varying::text, 'payment'::character varying::text]))|
|public|customer_vouchers|voucher_posting_consistency|CHECK|CHECK (voucher_status::text = 'draft'::text AND journal_entry_id IS NULL AND posted_at IS NULL AND cashbox_movement_id IS NULL OR voucher_status::text = 'posted'::text AND journal_entry_id IS NOT NULL AND posted_at IS NOT NULL AND cashbox_movement_id IS NOT NULL)|
|public|customer_vouchers|voucher_purpose_valid|CHECK|CHECK (voucher_purpose::text = ANY (ARRAY['customer_deposit'::character varying::text, 'receivable_settlement'::character varying::text, 'customer_withdrawal'::character varying::text, 'credit_advance'::character varying::text]))|
|public|customers|customers_ar_name_required|CHECK|CHECK (full_name_ar IS NOT NULL AND length(TRIM(BOTH FROM full_name_ar)) > 0)|
|public|customers|customers_document_check|CHECK|CHECK (document_type IS NOT NULL AND document_number IS NOT NULL AND (document_type::text = 'palestinian_id'::text AND document_number::text ~ '^[0-9]{9}$'::text OR document_type::text = 'passport'::text AND document_number::text ~ '^[A-Za-z0-9]+$'::text OR document_type::text = 'other'::text AND length(TRIM(BOTH FROM document_number)) > 0))|
|public|customers|customers_pkey|PRIMARY KEY|PRIMARY KEY (customer_id)|
|public|customers|customers_status_check|CHECK|CHECK (customer_status::text = ANY (ARRAY['regular'::character varying::text, 'occasional'::character varying::text, 'walk_in'::character varying::text, 'former'::character varying::text]))|
|public|exchange_rate_history|exchange_rate_history_base_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (base_currency_id) REFERENCES currencies(currency_id)|
|public|exchange_rate_history|exchange_rate_history_change_type_check|CHECK|CHECK (change_type::text = ANY (ARRAY['INSERT'::character varying::text, 'UPDATE'::character varying::text]))|
|public|exchange_rate_history|exchange_rate_history_changed_by_fkey|FOREIGN KEY|FOREIGN KEY (changed_by) REFERENCES users(user_id)|
|public|exchange_rate_history|exchange_rate_history_check|CHECK|CHECK (new_buy_rate > 0::numeric AND new_sell_rate > 0::numeric)|
|public|exchange_rate_history|exchange_rate_history_pkey|PRIMARY KEY|PRIMARY KEY (history_id)|
|public|exchange_rate_history|exchange_rate_history_quote_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (quote_currency_id) REFERENCES currencies(currency_id)|
|public|exchange_rate_history|exchange_rate_history_rate_id_fkey|FOREIGN KEY|FOREIGN KEY (rate_id) REFERENCES exchange_rates(rate_id)|
|public|exchange_rates|chk_different_currencies|CHECK|CHECK (base_currency_id <> quote_currency_id)|
|public|exchange_rates|chk_positive_rates|CHECK|CHECK (buy_rate > 0::numeric AND sell_rate > 0::numeric)|
|public|exchange_rates|exchange_rates_pkey|PRIMARY KEY|PRIMARY KEY (rate_id)|
|public|exchange_rates|fk_rate_base_currency|FOREIGN KEY|FOREIGN KEY (base_currency_id) REFERENCES currencies(currency_id)|
|public|exchange_rates|fk_rate_quote_currency|FOREIGN KEY|FOREIGN KEY (quote_currency_id) REFERENCES currencies(currency_id)|
|public|exchange_rates|fk_rate_updated_by|FOREIGN KEY|FOREIGN KEY (updated_by) REFERENCES users(user_id)|
|public|expenses|chk_expense_amount|CHECK|CHECK (amount > 0::numeric)|
|public|expenses|chk_expense_cashbox|CHECK|CHECK (payment_method::text <> 'cash'::text OR cashbox_id IS NOT NULL)|
|public|expenses|chk_expense_payment_method|CHECK|CHECK (payment_method::text = ANY (ARRAY['cash'::character varying::text, 'bank'::character varying::text, 'other'::character varying::text]))|
|public|expenses|expenses_account_id_fkey|FOREIGN KEY|FOREIGN KEY (account_id) REFERENCES accounts(account_id)|
|public|expenses|expenses_branch_id_fkey|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|expenses|expenses_cashbox_id_fkey|FOREIGN KEY|FOREIGN KEY (cashbox_id) REFERENCES cashboxes(cashbox_id)|
|public|expenses|expenses_created_by_fkey|FOREIGN KEY|FOREIGN KEY (created_by) REFERENCES users(user_id)|
|public|expenses|expenses_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|expenses|expenses_journal_entry_id_fkey|FOREIGN KEY|FOREIGN KEY (journal_entry_id) REFERENCES journal_entries(entry_id)|
|public|expenses|expenses_journal_entry_id_key|UNIQUE|UNIQUE (journal_entry_id)|
|public|expenses|expenses_pkey|PRIMARY KEY|PRIMARY KEY (expense_id)|
|public|journal_entries|chk_entry_status|CHECK|CHECK (entry_status::text = ANY (ARRAY['draft'::character varying::text, 'posted'::character varying::text, 'reversed'::character varying::text]))|
|public|journal_entries|journal_entries_branch_id_fkey|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|journal_entries|journal_entries_created_by_fkey|FOREIGN KEY|FOREIGN KEY (created_by) REFERENCES users(user_id)|
|public|journal_entries|journal_entries_entry_number_key|UNIQUE|UNIQUE (entry_number)|
|public|journal_entries|journal_entries_pkey|PRIMARY KEY|PRIMARY KEY (entry_id)|
|public|journal_entries|journal_entries_transaction_id_fkey|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|journal_entry_lines|chk_journal_exchange_rate|CHECK|CHECK (exchange_rate > 0::numeric)|
|public|journal_entry_lines|chk_journal_line_amounts|CHECK|CHECK (debit >= 0::numeric AND credit >= 0::numeric AND (debit > 0::numeric AND credit = 0::numeric OR credit > 0::numeric AND debit = 0::numeric))|
|public|journal_entry_lines|chk_journal_usd_amounts|CHECK|CHECK ((debit_usd IS NULL OR debit_usd >= 0::numeric) AND (credit_usd IS NULL OR credit_usd >= 0::numeric))|
|public|journal_entry_lines|journal_entry_lines_account_id_fkey|FOREIGN KEY|FOREIGN KEY (account_id) REFERENCES accounts(account_id)|
|public|journal_entry_lines|journal_entry_lines_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|journal_entry_lines|journal_entry_lines_entry_id_fkey|FOREIGN KEY|FOREIGN KEY (entry_id) REFERENCES journal_entries(entry_id)|
|public|journal_entry_lines|journal_entry_lines_pkey|PRIMARY KEY|PRIMARY KEY (line_id)|
|public|notifications|chk_notification_read_time|CHECK|CHECK (is_read = false AND read_at IS NULL OR is_read = true AND read_at IS NOT NULL)|
|public|notifications|fk_notification_transaction|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|notifications|fk_notification_user|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id)|
|public|notifications|notifications_notification_type_check|CHECK|CHECK (notification_type::text = ANY (ARRAY['general'::character varying::text, 'approval_request'::character varying::text, 'approval_result'::character varying::text, 'ai_alert'::character varying::text, 'system'::character varying::text]))|
|public|notifications|notifications_pkey|PRIMARY KEY|PRIMARY KEY (notification_id)|
|public|system_settings|system_settings_pkey|PRIMARY KEY|PRIMARY KEY (setting_key)|
|public|transaction_items|fk_item_currency|FOREIGN KEY|FOREIGN KEY (currency_id) REFERENCES currencies(currency_id)|
|public|transaction_items|fk_item_transaction|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|transaction_items|transaction_items_amount_check|CHECK|CHECK (amount > 0::numeric)|
|public|transaction_items|transaction_items_exchange_rate_check|CHECK|CHECK (exchange_rate > 0::numeric)|
|public|transaction_items|transaction_items_item_type_check|CHECK|CHECK (item_type::text = ANY (ARRAY['in'::character varying::text, 'out'::character varying::text]))|
|public|transaction_items|transaction_items_pkey|PRIMARY KEY|PRIMARY KEY (item_id)|
|public|transactions|chk_cash_invoice_fields|CHECK|CHECK (transaction_category::text = 'cash'::text OR invoice_number IS NULL AND invoice_issued_at IS NULL)|
|public|transactions|chk_transaction_category|CHECK|CHECK ((transaction_category::text = ANY (ARRAY['quick'::character varying::text, 'cash'::character varying::text, 'transfer'::character varying::text])) AND (transaction_category::text <> 'cash'::text OR customer_id IS NOT NULL) AND (transaction_category::text <> 'transfer'::text OR customer_id IS NOT NULL) AND (transaction_category::text <> 'transfer'::text OR (transaction_type::text = ANY (ARRAY['incoming_transfer'::character varying::text, 'outgoing_transfer'::character varying::text]))) AND (transaction_category::text = 'transfer'::text OR transaction_type::text = 'exchange'::text))|
|public|transactions|chk_transaction_usd_values|CHECK|CHECK ((amount_usd IS NULL OR amount_usd >= 0::numeric) AND (usd_conversion_rate IS NULL OR usd_conversion_rate > 0::numeric))|
|public|transactions|chk_transfer_qr_fields|CHECK|CHECK (transaction_category::text = 'transfer'::text OR transfer_reference IS NULL AND qr_token_hash IS NULL AND qr_expires_at IS NULL)|
|public|transactions|fk_transaction_beneficiary|FOREIGN KEY|FOREIGN KEY (beneficiary_id) REFERENCES beneficiaries(beneficiary_id)|
|public|transactions|fk_transaction_branch|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|transactions|fk_transaction_customer|FOREIGN KEY|FOREIGN KEY (customer_id) REFERENCES customers(customer_id)|
|public|transactions|fk_transaction_from_currency|FOREIGN KEY|FOREIGN KEY (from_currency_id) REFERENCES currencies(currency_id)|
|public|transactions|fk_transaction_to_currency|FOREIGN KEY|FOREIGN KEY (to_currency_id) REFERENCES currencies(currency_id)|
|public|transactions|fk_transaction_user|FOREIGN KEY|FOREIGN KEY (user_id) REFERENCES users(user_id)|
|public|transactions|transactions_amount_check|CHECK|CHECK (amount > 0::numeric)|
|public|transactions|transactions_converted_amount_check|CHECK|CHECK (converted_amount >= 0::numeric)|
|public|transactions|transactions_exchange_rate_check|CHECK|CHECK (exchange_rate > 0::numeric)|
|public|transactions|transactions_pkey|PRIMARY KEY|PRIMARY KEY (transaction_id)|
|public|transactions|transactions_transaction_status_check|CHECK|CHECK (transaction_status::text = ANY (ARRAY['pending'::character varying::text, 'approved'::character varying::text, 'rejected'::character varying::text, 'completed'::character varying::text, 'cancelled'::character varying::text]))|
|public|transactions|transactions_transaction_type_check|CHECK|CHECK (transaction_type::text = ANY (ARRAY['exchange'::character varying::text, 'incoming_transfer'::character varying::text, 'outgoing_transfer'::character varying::text]))|
|public|transfer_details|chk_transfer_payout_consistency|CHECK|CHECK (payout_status::text = 'paid'::text AND payout_branch_id IS NOT NULL AND payout_cashbox_id IS NOT NULL AND payout_user_id IS NOT NULL AND paid_at IS NOT NULL OR payout_status::text <> 'paid'::text AND paid_at IS NULL)|
|public|transfer_details|transfer_details_fee_amount_check|CHECK|CHECK (fee_amount >= 0::numeric)|
|public|transfer_details|transfer_details_fee_currency_id_fkey|FOREIGN KEY|FOREIGN KEY (fee_currency_id) REFERENCES currencies(currency_id)|
|public|transfer_details|transfer_details_payout_branch_id_fkey|FOREIGN KEY|FOREIGN KEY (payout_branch_id) REFERENCES branches(branch_id)|
|public|transfer_details|transfer_details_payout_cashbox_id_fkey|FOREIGN KEY|FOREIGN KEY (payout_cashbox_id) REFERENCES cashboxes(cashbox_id)|
|public|transfer_details|transfer_details_payout_status_check|CHECK|CHECK (payout_status::text = ANY (ARRAY['pending'::character varying::text, 'paid'::character varying::text, 'cancelled'::character varying::text]))|
|public|transfer_details|transfer_details_payout_user_id_fkey|FOREIGN KEY|FOREIGN KEY (payout_user_id) REFERENCES users(user_id)|
|public|transfer_details|transfer_details_pkey|PRIMARY KEY|PRIMARY KEY (transfer_id)|
|public|transfer_details|transfer_details_sending_branch_id_fkey|FOREIGN KEY|FOREIGN KEY (sending_branch_id) REFERENCES branches(branch_id)|
|public|transfer_details|transfer_details_transaction_id_fkey|FOREIGN KEY|FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id)|
|public|transfer_details|transfer_details_transaction_id_key|UNIQUE|UNIQUE (transaction_id)|
|public|users|fk_users_branch|FOREIGN KEY|FOREIGN KEY (branch_id) REFERENCES branches(branch_id)|
|public|users|users_pkey|PRIMARY KEY|PRIMARY KEY (user_id)|
|public|users|users_role_check|CHECK|CHECK (role::text = ANY (ARRAY['manager'::character varying::text, 'employee'::character varying::text]))|
|public|users|users_username_key|UNIQUE|UNIQUE (username)|


### Indexes (65)
|schema|table|indexname|indexdef|
|---|---|---|---|
|public|accounting_valuation_rates|accounting_valuation_rates_pkey|CREATE UNIQUE INDEX accounting_valuation_rates_pkey ON public.accounting_valuation_rates USING btree (valuation_id)|
|public|accounting_valuation_rates|idx_accounting_valuation_lookup|CREATE INDEX idx_accounting_valuation_lookup ON public.accounting_valuation_rates USING btree (currency_id, effective_at DESC)|
|public|accounting_valuation_rates|uq_accounting_valuation_time|CREATE UNIQUE INDEX uq_accounting_valuation_time ON public.accounting_valuation_rates USING btree (currency_id, effective_at)|
|public|accounts|accounts_account_code_key|CREATE UNIQUE INDEX accounts_account_code_key ON public.accounts USING btree (account_code)|
|public|accounts|accounts_pkey|CREATE UNIQUE INDEX accounts_pkey ON public.accounts USING btree (account_id)|
|public|ai_anomalies|ai_anomalies_pkey|CREATE UNIQUE INDEX ai_anomalies_pkey ON public.ai_anomalies USING btree (anomaly_id)|
|public|ai_predictions|ai_predictions_pkey|CREATE UNIQUE INDEX ai_predictions_pkey ON public.ai_predictions USING btree (prediction_id)|
|public|alembic_version|alembic_version_pkc|CREATE UNIQUE INDEX alembic_version_pkc ON public.alembic_version USING btree (version_num)|
|public|approvals|approvals_pkey|CREATE UNIQUE INDEX approvals_pkey ON public.approvals USING btree (approval_id)|
|public|attendance|attendance_pkey|CREATE UNIQUE INDEX attendance_pkey ON public.attendance USING btree (attendance_id)|
|public|audit_logs|audit_logs_pkey|CREATE UNIQUE INDEX audit_logs_pkey ON public.audit_logs USING btree (audit_id)|
|public|auth_refresh_tokens|auth_refresh_tokens_pkey|CREATE UNIQUE INDEX auth_refresh_tokens_pkey ON public.auth_refresh_tokens USING btree (token_id)|
|public|auth_refresh_tokens|auth_refresh_tokens_token_hash_key|CREATE UNIQUE INDEX auth_refresh_tokens_token_hash_key ON public.auth_refresh_tokens USING btree (token_hash)|
|public|auth_refresh_tokens|idx_auth_refresh_tokens_expiry|CREATE INDEX idx_auth_refresh_tokens_expiry ON public.auth_refresh_tokens USING btree (expires_at)|
|public|auth_refresh_tokens|idx_auth_refresh_tokens_session|CREATE INDEX idx_auth_refresh_tokens_session ON public.auth_refresh_tokens USING btree (session_id)|
|public|auth_refresh_tokens|idx_auth_refresh_tokens_user|CREATE INDEX idx_auth_refresh_tokens_user ON public.auth_refresh_tokens USING btree (user_id)|
|public|auth_sessions|auth_sessions_pkey|CREATE UNIQUE INDEX auth_sessions_pkey ON public.auth_sessions USING btree (session_id)|
|public|auth_sessions|idx_auth_sessions_user|CREATE INDEX idx_auth_sessions_user ON public.auth_sessions USING btree (user_id)|
|public|auth_sessions|uq_auth_sessions_session_user|CREATE UNIQUE INDEX uq_auth_sessions_session_user ON public.auth_sessions USING btree (session_id, user_id)|
|public|beneficiaries|beneficiaries_pkey|CREATE UNIQUE INDEX beneficiaries_pkey ON public.beneficiaries USING btree (beneficiary_id)|
|public|branches|branches_pkey|CREATE UNIQUE INDEX branches_pkey ON public.branches USING btree (branch_id)|
|public|cashbox_journal_links|cashbox_journal_links_pkey|CREATE UNIQUE INDEX cashbox_journal_links_pkey ON public.cashbox_journal_links USING btree (link_id)|
|public|cashbox_journal_links|idx_cashbox_journal_entry|CREATE INDEX idx_cashbox_journal_entry ON public.cashbox_journal_links USING btree (journal_entry_id)|
|public|cashbox_journal_links|uq_cashbox_movement_journal|CREATE UNIQUE INDEX uq_cashbox_movement_journal ON public.cashbox_journal_links USING btree (cashbox_transaction_id)|
|public|cashbox_transactions|cashbox_transactions_pkey|CREATE UNIQUE INDEX cashbox_transactions_pkey ON public.cashbox_transactions USING btree (cashbox_transaction_id)|
|public|cashbox_transactions|uq_cashbox_transactions_idempotency_key|CREATE UNIQUE INDEX uq_cashbox_transactions_idempotency_key ON public.cashbox_transactions USING btree (idempotency_key)|
|public|cashboxes|cashboxes_pkey|CREATE UNIQUE INDEX cashboxes_pkey ON public.cashboxes USING btree (cashbox_id)|
|public|cashboxes|uq_branch_currency|CREATE UNIQUE INDEX uq_branch_currency ON public.cashboxes USING btree (branch_id, currency_id)|
|public|currencies|currencies_currency_code_key|CREATE UNIQUE INDEX currencies_currency_code_key ON public.currencies USING btree (currency_code)|
|public|currencies|currencies_pkey|CREATE UNIQUE INDEX currencies_pkey ON public.currencies USING btree (currency_id)|
|public|currencies|uq_exchange_priority|CREATE UNIQUE INDEX uq_exchange_priority ON public.currencies USING btree (exchange_priority)|
|public|customer_currency_balances|customer_currency_balances_pkey|CREATE UNIQUE INDEX customer_currency_balances_pkey ON public.customer_currency_balances USING btree (customer_id, currency_id)|
|public|customer_ledger_entries|customer_ledger_entries_pkey|CREATE UNIQUE INDEX customer_ledger_entries_pkey ON public.customer_ledger_entries USING btree (ledger_id)|
|public|customer_ledger_entries|customer_ledger_entries_voucher_id_key|CREATE UNIQUE INDEX customer_ledger_entries_voucher_id_key ON public.customer_ledger_entries USING btree (voucher_id)|
|public|customer_ledger_entries|idx_customer_ledger_statement|CREATE INDEX idx_customer_ledger_statement ON public.customer_ledger_entries USING btree (customer_id, currency_id, created_at, ledger_id)|
|public|customer_vouchers|customer_vouchers_idempotency_key_key|CREATE UNIQUE INDEX customer_vouchers_idempotency_key_key ON public.customer_vouchers USING btree (idempotency_key)|
|public|customer_vouchers|customer_vouchers_journal_entry_id_key|CREATE UNIQUE INDEX customer_vouchers_journal_entry_id_key ON public.customer_vouchers USING btree (journal_entry_id)|
|public|customer_vouchers|customer_vouchers_pkey|CREATE UNIQUE INDEX customer_vouchers_pkey ON public.customer_vouchers USING btree (voucher_id)|
|public|customer_vouchers|idx_customer_vouchers_branch|CREATE INDEX idx_customer_vouchers_branch ON public.customer_vouchers USING btree (branch_id, created_at DESC)|
|public|customer_vouchers|idx_customer_vouchers_customer|CREATE INDEX idx_customer_vouchers_customer ON public.customer_vouchers USING btree (customer_id, created_at DESC)|
|public|customer_vouchers|idx_customer_vouchers_date|CREATE INDEX idx_customer_vouchers_date ON public.customer_vouchers USING btree (created_at DESC)|
|public|customer_vouchers|uq_customer_voucher_movement|CREATE UNIQUE INDEX uq_customer_voucher_movement ON public.customer_vouchers USING btree (cashbox_movement_id) WHERE (cashbox_movement_id IS NOT NULL)|
|public|customers|customers_pkey|CREATE UNIQUE INDEX customers_pkey ON public.customers USING btree (customer_id)|
|public|exchange_rate_history|exchange_rate_history_pkey|CREATE UNIQUE INDEX exchange_rate_history_pkey ON public.exchange_rate_history USING btree (history_id)|
|public|exchange_rate_history|idx_exchange_rate_history_pair_date|CREATE INDEX idx_exchange_rate_history_pair_date ON public.exchange_rate_history USING btree (base_currency_id, quote_currency_id, changed_at DESC)|
|public|exchange_rates|exchange_rates_pkey|CREATE UNIQUE INDEX exchange_rates_pkey ON public.exchange_rates USING btree (rate_id)|
|public|exchange_rates|uq_exchange_rates_currency_pair|CREATE UNIQUE INDEX uq_exchange_rates_currency_pair ON public.exchange_rates USING btree (base_currency_id, quote_currency_id)|
|public|expenses|expenses_journal_entry_id_key|CREATE UNIQUE INDEX expenses_journal_entry_id_key ON public.expenses USING btree (journal_entry_id)|
|public|expenses|expenses_pkey|CREATE UNIQUE INDEX expenses_pkey ON public.expenses USING btree (expense_id)|
|public|journal_entries|journal_entries_entry_number_key|CREATE UNIQUE INDEX journal_entries_entry_number_key ON public.journal_entries USING btree (entry_number)|
|public|journal_entries|journal_entries_pkey|CREATE UNIQUE INDEX journal_entries_pkey ON public.journal_entries USING btree (entry_id)|
|public|journal_entries|uq_journal_entries_transaction|CREATE UNIQUE INDEX uq_journal_entries_transaction ON public.journal_entries USING btree (transaction_id) WHERE (transaction_id IS NOT NULL)|
|public|journal_entry_lines|journal_entry_lines_pkey|CREATE UNIQUE INDEX journal_entry_lines_pkey ON public.journal_entry_lines USING btree (line_id)|
|public|notifications|notifications_pkey|CREATE UNIQUE INDEX notifications_pkey ON public.notifications USING btree (notification_id)|
|public|system_settings|system_settings_pkey|CREATE UNIQUE INDEX system_settings_pkey ON public.system_settings USING btree (setting_key)|
|public|transaction_items|transaction_items_pkey|CREATE UNIQUE INDEX transaction_items_pkey ON public.transaction_items USING btree (item_id)|
|public|transactions|transactions_pkey|CREATE UNIQUE INDEX transactions_pkey ON public.transactions USING btree (transaction_id)|
|public|transactions|uq_transactions_invoice_number|CREATE UNIQUE INDEX uq_transactions_invoice_number ON public.transactions USING btree (invoice_number) WHERE (invoice_number IS NOT NULL)|
|public|transactions|uq_transactions_qr_token_hash|CREATE UNIQUE INDEX uq_transactions_qr_token_hash ON public.transactions USING btree (qr_token_hash) WHERE (qr_token_hash IS NOT NULL)|
|public|transactions|uq_transactions_transfer_reference|CREATE UNIQUE INDEX uq_transactions_transfer_reference ON public.transactions USING btree (transfer_reference) WHERE (transfer_reference IS NOT NULL)|
|public|transfer_details|idx_transfer_details_payout_status|CREATE INDEX idx_transfer_details_payout_status ON public.transfer_details USING btree (payout_status)|
|public|transfer_details|transfer_details_pkey|CREATE UNIQUE INDEX transfer_details_pkey ON public.transfer_details USING btree (transfer_id)|
|public|transfer_details|transfer_details_transaction_id_key|CREATE UNIQUE INDEX transfer_details_transaction_id_key ON public.transfer_details USING btree (transaction_id)|
|public|users|users_pkey|CREATE UNIQUE INDEX users_pkey ON public.users USING btree (user_id)|
|public|users|users_username_key|CREATE UNIQUE INDEX users_username_key ON public.users USING btree (username)|


### Sequences (4)
|sequence_schema|sequence_name|data_type|start_value|minimum_value|maximum_value|increment|
|---|---|---|---|---|---|---|
|public|accounts_account_id_seq|bigint|1|1|9223372036854775807|1|
|public|expenses_expense_id_seq|bigint|1|1|9223372036854775807|1|
|public|journal_entries_entry_id_seq|bigint|1|1|9223372036854775807|1|
|public|journal_entry_lines_line_id_seq|bigint|1|1|9223372036854775807|1|


### Views (12)
|schema|viewname|definition|
|---|---|---|
|public|v_cashbox_accounting_audit| SELECT ct.cashbox_transaction_id,<br>    ct.transaction_id,<br>    ct.cashbox_id,<br>    cb.branch_id AS cashbox_branch_id,<br>    ct.transaction_type,<br>    ct.amount,<br>    ct.created_at AS movement_date,<br>    l.journal_entry_id,<br>    je.entry_status AS journal_status,<br>    je.branch_id AS journal_branch_id,<br>        CASE<br>            WHEN (l.journal_entry_id IS NULL) THEN 'MISSING_JOURNAL'::text<br>            WHEN ((je.entry_status)::text <> 'posted'::text) THEN 'JOURNAL_NOT_POSTED'::text<br>            WHEN (je.branch_id IS DISTINCT FROM cb.branch_id) THEN 'BRANCH_MISMATCH'::text<br>            ELSE 'LINKED'::text<br>        END AS accounting_status<br>   FROM (((cashbox_transactions ct<br>     JOIN cashboxes cb ON ((cb.cashbox_id = ct.cashbox_id)))<br>     LEFT JOIN cashbox_journal_links l ON ((l.cashbox_transaction_id = ct.cashbox_transaction_id)))<br>     LEFT JOIN journal_entries je ON ((je.entry_id = l.journal_entry_id)));|
|public|v_finex_balance_sheet_usd| SELECT account_code,<br>    account_name,<br>    account_type,<br>        CASE<br>            WHEN ((account_type)::text = 'asset'::text) THEN net_debit_usd<br>            ELSE (- net_debit_usd)<br>        END AS amount_usd<br>   FROM v_finex_trial_balance_usd<br>  WHERE ((account_type)::text = ANY (ARRAY[('asset'::character varying)::text, ('liability'::character varying)::text, ('equity'::character varying)::text]));|
|public|v_finex_customer_activity| SELECT customer_id,<br>    source_type,<br>    source_id,<br>    document_number,<br>    operation_type,<br>    operation_date,<br>    currency_id,<br>    amount,<br>    second_currency_id,<br>    second_amount,<br>    status,<br>    description,<br>    branch_id,<br>    employee_id<br>   FROM v_finex_vouchers_list<br>  WHERE (customer_id IS NOT NULL);|
|public|v_finex_customer_balances| SELECT b.customer_id,<br>    b.currency_id,<br>    c.currency_code,<br>    b.balance,<br>    GREATEST(b.balance, (0)::numeric) AS customer_credit,<br>    GREATEST((- b.balance), (0)::numeric) AS customer_debt<br>   FROM (customer_currency_balances b<br>     JOIN currencies c ON ((c.currency_id = b.currency_id)));|
|public|v_finex_customer_ledger| SELECT l.customer_id,<br>    l.currency_id,<br>    l.created_at,<br>    l.ledger_id,<br>    v.voucher_id,<br>    v.voucher_type,<br>    v.voucher_purpose,<br>    v.description,<br>    l.delta,<br>    l.balance_after,<br>    v.branch_id,<br>    v.created_by<br>   FROM (customer_ledger_entries l<br>     JOIN customer_vouchers v ON ((v.voucher_id = l.voucher_id)));|
|public|v_finex_customer_statement_activity| SELECT source_type,<br>    source_id,<br>    document_number,<br>    operation_type,<br>    customer_id,<br>    branch_id,<br>    employee_id,<br>    operation_date,<br>    currency_id,<br>    currency_code,<br>    amount,<br>    second_currency_id,<br>    second_currency_code,<br>    second_amount,<br>    status,<br>    description<br>   FROM v_finex_documents_register<br>  WHERE (customer_id IS NOT NULL);|
|public|v_finex_documents_register| SELECT v.source_type,<br>    v.source_id,<br>    v.document_number,<br>    v.operation_type,<br>    v.customer_id,<br>    v.branch_id,<br>    v.employee_id,<br>    v.operation_date,<br>    v.currency_id,<br>    COALESCE((to_jsonb(c1.*) ->> 'currency_code'::text), (to_jsonb(c1.*) ->> 'code'::text)) AS currency_code,<br>    v.amount,<br>    v.second_currency_id,<br>    COALESCE((to_jsonb(c2.*) ->> 'currency_code'::text), (to_jsonb(c2.*) ->> 'code'::text)) AS second_currency_code,<br>    v.second_amount,<br>    v.status,<br>    v.description<br>   FROM ((v_finex_vouchers_list v<br>     LEFT JOIN currencies c1 ON ((c1.currency_id = v.currency_id)))<br>     LEFT JOIN currencies c2 ON ((c2.currency_id = v.second_currency_id)));|
|public|v_finex_documents_today| SELECT source_type,<br>    source_id,<br>    document_number,<br>    operation_type,<br>    customer_id,<br>    branch_id,<br>    employee_id,<br>    operation_date,<br>    currency_id,<br>    currency_code,<br>    amount,<br>    second_currency_id,<br>    second_currency_code,<br>    second_amount,<br>    status,<br>    description<br>   FROM v_finex_documents_register<br>  WHERE ((operation_date >= (CURRENT_DATE)::timestamp with time zone) AND (operation_date < ((CURRENT_DATE + 1))::timestamp with time zone));|
|public|v_finex_income_statement_usd| SELECT account_code,<br>    account_name,<br>    account_type,<br>        CASE<br>            WHEN ((account_type)::text = 'revenue'::text) THEN (- net_debit_usd)<br>            ELSE net_debit_usd<br>        END AS amount_usd<br>   FROM v_finex_trial_balance_usd<br>  WHERE ((account_type)::text = ANY (ARRAY[('revenue'::character varying)::text, ('expense'::character varying)::text]));|
|public|v_finex_transaction_archive| SELECT t.transaction_id,<br>    t.created_at,<br>    t.branch_id,<br>    t.user_id,<br>    t.customer_id,<br>    t.beneficiary_id,<br>    t.transaction_type,<br>    t.transaction_category,<br>    t.transaction_status,<br>    t.from_currency_id,<br>    t.to_currency_id,<br>    t.amount,<br>    t.amount_usd,<br>    t.exchange_rate,<br>    t.usd_conversion_rate,<br>    t.transfer_reference,<br>    t.invoice_number,<br>    d.fee_amount,<br>    d.fee_currency_id,<br>    d.payout_status,<br>    d.payout_branch_id,<br>    d.paid_at<br>   FROM (transactions t<br>     LEFT JOIN transfer_details d ON ((d.transaction_id = t.transaction_id)));|
|public|v_finex_trial_balance_usd| SELECT a.account_id,<br>    a.account_code,<br>    a.account_name,<br>    a.account_type,<br>    (COALESCE(sum(l.debit_usd), (0)::numeric))::numeric(20,4) AS total_debit_usd,<br>    (COALESCE(sum(l.credit_usd), (0)::numeric))::numeric(20,4) AS total_credit_usd,<br>    ((COALESCE(sum(l.debit_usd), (0)::numeric) - COALESCE(sum(l.credit_usd), (0)::numeric)))::numeric(20,4) AS net_debit_usd<br>   FROM (accounts a<br>     LEFT JOIN (journal_entry_lines l<br>     JOIN journal_entries j ON (((j.entry_id = l.entry_id) AND ((j.entry_status)::text = 'posted'::text)))) ON ((l.account_id = a.account_id)))<br>  GROUP BY a.account_id, a.account_code, a.account_name, a.account_type;|
|public|v_finex_vouchers_list| SELECT 'transaction'::text AS source_type,<br>    (t.transaction_id)::bigint AS source_id,<br>    ('TX-'::text \|\| t.transaction_id) AS document_number,<br>    (t.transaction_type)::text AS operation_type,<br>    t.customer_id,<br>    t.branch_id,<br>    t.user_id AS employee_id,<br>    t.created_at AS operation_date,<br>    t.from_currency_id AS currency_id,<br>    t.amount,<br>    t.to_currency_id AS second_currency_id,<br>    t.converted_amount AS second_amount,<br>    (t.transaction_status)::text AS status,<br>    t.notes AS description<br>   FROM transactions t<br>UNION ALL<br> SELECT 'customer_voucher'::text AS source_type,<br>    v.voucher_id AS source_id,<br>    ('CV-'::text \|\| v.voucher_id) AS document_number,<br>    (v.voucher_type)::text AS operation_type,<br>    v.customer_id,<br>    v.branch_id,<br>    v.created_by AS employee_id,<br>    v.created_at AS operation_date,<br>    v.currency_id,<br>    v.amount,<br>    NULL::integer AS second_currency_id,<br>    NULL::numeric AS second_amount,<br>    (v.voucher_status)::text AS status,<br>    v.description<br>   FROM customer_vouchers v<br>  WHERE ((v.voucher_status)::text = 'posted'::text);|


### Materialized views (0)
_None._


### Triggers (21)
|trigger_schema|event_object_table|trigger_name|action_timing|event_manipulation|action_orientation|action_statement|
|---|---|---|---|---|---|---|
|public|accounting_valuation_rates|trg_protect_accounting_valuation|BEFORE|DELETE|ROW|EXECUTE FUNCTION protect_accounting_valuation()|
|public|accounting_valuation_rates|trg_protect_accounting_valuation|BEFORE|UPDATE|ROW|EXECUTE FUNCTION protect_accounting_valuation()|
|public|accounting_valuation_rates|trg_validate_accounting_valuation|BEFORE|INSERT|ROW|EXECUTE FUNCTION validate_accounting_valuation()|
|public|cashbox_journal_links|trg_validate_cashbox_journal_link|BEFORE|DELETE|ROW|EXECUTE FUNCTION validate_cashbox_journal_link()|
|public|cashbox_journal_links|trg_validate_cashbox_journal_link|BEFORE|INSERT|ROW|EXECUTE FUNCTION validate_cashbox_journal_link()|
|public|cashbox_journal_links|trg_validate_cashbox_journal_link|BEFORE|UPDATE|ROW|EXECUTE FUNCTION validate_cashbox_journal_link()|
|public|cashbox_transactions|trg_ensure_cashbox_movement_accounted|AFTER|INSERT|ROW|EXECUTE FUNCTION ensure_cashbox_movement_accounted()|
|public|exchange_rates|trg_archive_exchange_rate|AFTER|INSERT|ROW|EXECUTE FUNCTION archive_exchange_rate()|
|public|exchange_rates|trg_archive_exchange_rate|AFTER|UPDATE|ROW|EXECUTE FUNCTION archive_exchange_rate()|
|public|exchange_rates|trg_validate_exchange_rate_priority|BEFORE|INSERT|ROW|EXECUTE FUNCTION validate_exchange_rate_priority()|
|public|exchange_rates|trg_validate_exchange_rate_priority|BEFORE|UPDATE|ROW|EXECUTE FUNCTION validate_exchange_rate_priority()|
|public|journal_entries|trg_protect_journal_entry|BEFORE|DELETE|ROW|EXECUTE FUNCTION protect_journal_entry()|
|public|journal_entries|trg_protect_journal_entry|BEFORE|UPDATE|ROW|EXECUTE FUNCTION protect_journal_entry()|
|public|journal_entries|trg_validate_journal_posting|BEFORE|UPDATE|ROW|EXECUTE FUNCTION validate_journal_posting()|
|public|journal_entry_lines|trg_protect_journal_lines|BEFORE|DELETE|ROW|EXECUTE FUNCTION protect_posted_journal_lines()|
|public|journal_entry_lines|trg_protect_journal_lines|BEFORE|INSERT|ROW|EXECUTE FUNCTION protect_posted_journal_lines()|
|public|journal_entry_lines|trg_protect_journal_lines|BEFORE|UPDATE|ROW|EXECUTE FUNCTION protect_posted_journal_lines()|
|public|transactions|trg_prevent_transaction_id_change|BEFORE|UPDATE|ROW|EXECUTE FUNCTION prevent_transaction_id_change()|
|public|transactions|trg_validate_transaction_customer|BEFORE|INSERT|ROW|EXECUTE FUNCTION validate_transaction_customer()|
|public|transactions|trg_validate_transaction_customer|BEFORE|UPDATE|ROW|EXECUTE FUNCTION validate_transaction_customer()|
|public|transfer_details|trg_protect_transfer_payout|BEFORE|UPDATE|ROW|EXECUTE FUNCTION protect_transfer_payout()|


### Routines (34)
|schema|name|arguments|result|kind|security_definer|volatility|owner|acl|
|---|---|---|---|---|---|---|---|---|
|public|api_post_exchange|p_actor_id integer, p_transaction_id integer|bigint|function|True|v|finex_posting_owner|finex_posting_owner=X/finex_posting_owner, finex_posting_api=X/finex_posting_owner, finex_app=X/finex_posting_owner|
|public|api_update_exchange_rate|p_actor_id integer, p_base_currency_id integer, p_quote_currency_id integer, p_buy_rate numeric, p_sell_rate numeric|integer|function|False|v|postgres|postgres=X/postgres|
|public|archive_exchange_rate||trigger|function|False|v|postgres|postgres=X/postgres|
|public|check_exchange_posting_permission|p_actor_id integer, p_transaction_id integer|boolean|function|False|s|postgres|postgres=X/postgres, finex_app=X/postgres, finex_posting_owner=X/postgres|
|public|collect_outgoing_transfer_usd|p_transaction_id integer, p_cashbox_id integer, p_actor_id integer|bigint|function|False|v|postgres|postgres=X/postgres|
|public|create_outgoing_transfer|p_branch_id integer, p_user_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee_amount numeric, p_qr_token_hash character varying, p_qr_expires_at timestamp with time zone|TABLE(new_transaction_id integer, new_transfer_reference character varying)|function|False|v|postgres|postgres=X/postgres|
|public|ensure_cashbox_movement_accounted||trigger|function|False|v|postgres|postgres=X/postgres|
|public|find_transfer_by_qr|p_token_hash character varying|TABLE(transaction_id integer, transfer_reference character varying, transaction_type character varying, transaction_status character varying, amount numeric, payout_status character varying, paid_at timestamp with time zone)|function|False|s|postgres|postgres=X/postgres|
|public|find_transfer_by_reference|p_reference character varying|TABLE(transaction_id integer, transfer_reference character varying, transaction_type character varying, transaction_status character varying, amount numeric, payout_status character varying, paid_at timestamp with time zone)|function|False|s|postgres|postgres=X/postgres|
|public|finex_api_collect_transfer|p_actor_id integer, p_transaction_id integer, p_cashbox_id integer|bigint|function|True|v|postgres|postgres=X/postgres, finex_app=X/postgres|
|public|finex_api_create_transfer|p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone|integer|function|True|v|postgres|postgres=X/postgres, finex_app=X/postgres|
|public|finex_api_payout_transfer|p_actor_id integer, p_transaction_id integer, p_cashbox_id integer|bigint|function|True|v|postgres|postgres=X/postgres, finex_app=X/postgres|
|public|finex_collect_transfer_mc|p_tx integer, p_box integer, p_actor integer|bigint|function|False|v|postgres|postgres=X/postgres|
|public|finex_create_transfer_mc|p_branch integer, p_actor integer, p_customer integer, p_beneficiary integer, p_currency integer, p_amount numeric, p_fee numeric, p_qr character varying, p_expiry timestamp with time zone|integer|function|False|v|postgres|postgres=X/postgres|
|public|finex_payout_transfer_mc|p_tx integer, p_box integer, p_actor integer|bigint|function|False|v|postgres|postgres=X/postgres|
|public|finex_post_customer_voucher_internal|p_actor_id integer, p_customer_id integer, p_cashbox_id integer, p_amount numeric, p_purpose text, p_idempotency_key uuid, p_description text|bigint|function|True|v|postgres|postgres=X/postgres|
|public|get_accounting_usd_rate|p_currency_id integer, p_at timestamp with time zone|numeric|function|False|s|postgres|postgres=X/postgres, finex_app=X/postgres, finex_posting_owner=X/postgres|
|public|get_exchange_difference_account|p_difference numeric|bigint|function|False|s|postgres|postgres=X/postgres, finex_posting_owner=X/postgres|
|public|insert_accounting_valuation|p_currency_id integer, p_usd_per_unit numeric, p_effective_at timestamp with time zone, p_created_by integer, p_notes text|bigint|function|False|v|postgres|postgres=X/postgres|
|public|payout_outgoing_transfer_usd|p_transaction_id integer, p_cashbox_id integer, p_actor_id integer|bigint|function|False|v|postgres|postgres=X/postgres|
|public|post_exchange_transaction|p_transaction_id integer|bigint|function|False|v|postgres|postgres=X/postgres, finex_posting_owner=X/postgres|
|public|prevent_transaction_id_change||trigger|function|True|v|postgres|postgres=X/postgres|
|public|protect_accounting_valuation||trigger|function|False|v|postgres|postgres=X/postgres|
|public|protect_journal_entry||trigger|function|False|v|postgres|postgres=X/postgres|
|public|protect_posted_journal_lines||trigger|function|False|v|postgres|postgres=X/postgres|
|public|protect_transfer_payout||trigger|function|False|v|postgres|postgres=X/postgres|
|public|record_cashbox_movement|p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text|integer|function|True|v|finex_cashbox_owner|finex_cashbox_owner=X/finex_cashbox_owner, finex_posting_owner=X/finex_cashbox_owner|
|public|set_exchange_rate_permission|p_manager_id integer, p_employee_id integer, p_allow boolean|void|function|False|v|postgres|postgres=X/postgres|
|public|validate_accounting_valuation||trigger|function|False|v|postgres|postgres=X/postgres|
|public|validate_cashbox_journal_link||trigger|function|False|v|postgres|postgres=X/postgres|
|public|validate_cashbox_transaction|p_transaction_id integer, p_cashbox_branch_id integer|void|function|True|v|postgres|postgres=X/postgres, finex_cashbox_owner=X/postgres|
|public|validate_exchange_rate_priority||trigger|function|False|v|postgres|postgres=X/postgres|
|public|validate_journal_posting||trigger|function|False|v|postgres|postgres=X/postgres|
|public|validate_transaction_customer||trigger|function|False|v|postgres|postgres=X/postgres|


### Table/view grants (344)
|schema|table_name|grantee|privilege_type|is_grantable|
|---|---|---|---|---|
|public|accounting_valuation_rates|finex_app|SELECT|NO|
|public|accounting_valuation_rates|finex_posting_owner|SELECT|NO|
|public|accounting_valuation_rates|postgres|DELETE|YES|
|public|accounting_valuation_rates|postgres|INSERT|YES|
|public|accounting_valuation_rates|postgres|REFERENCES|YES|
|public|accounting_valuation_rates|postgres|SELECT|YES|
|public|accounting_valuation_rates|postgres|TRIGGER|YES|
|public|accounting_valuation_rates|postgres|TRUNCATE|YES|
|public|accounting_valuation_rates|postgres|UPDATE|YES|
|public|accounts|finex_app|SELECT|NO|
|public|accounts|finex_posting_owner|SELECT|NO|
|public|accounts|postgres|DELETE|YES|
|public|accounts|postgres|INSERT|YES|
|public|accounts|postgres|REFERENCES|YES|
|public|accounts|postgres|SELECT|YES|
|public|accounts|postgres|TRIGGER|YES|
|public|accounts|postgres|TRUNCATE|YES|
|public|accounts|postgres|UPDATE|YES|
|public|ai_anomalies|finex_app|SELECT|NO|
|public|ai_anomalies|postgres|DELETE|YES|
|public|ai_anomalies|postgres|INSERT|YES|
|public|ai_anomalies|postgres|REFERENCES|YES|
|public|ai_anomalies|postgres|SELECT|YES|
|public|ai_anomalies|postgres|TRIGGER|YES|
|public|ai_anomalies|postgres|TRUNCATE|YES|
|public|ai_anomalies|postgres|UPDATE|YES|
|public|ai_predictions|finex_app|SELECT|NO|
|public|ai_predictions|postgres|DELETE|YES|
|public|ai_predictions|postgres|INSERT|YES|
|public|ai_predictions|postgres|REFERENCES|YES|
|public|ai_predictions|postgres|SELECT|YES|
|public|ai_predictions|postgres|TRIGGER|YES|
|public|ai_predictions|postgres|TRUNCATE|YES|
|public|ai_predictions|postgres|UPDATE|YES|
|public|alembic_version|postgres|DELETE|YES|
|public|alembic_version|postgres|INSERT|YES|
|public|alembic_version|postgres|REFERENCES|YES|
|public|alembic_version|postgres|SELECT|YES|
|public|alembic_version|postgres|TRIGGER|YES|
|public|alembic_version|postgres|TRUNCATE|YES|
|public|alembic_version|postgres|UPDATE|YES|
|public|approvals|finex_app|SELECT|NO|
|public|approvals|postgres|DELETE|YES|
|public|approvals|postgres|INSERT|YES|
|public|approvals|postgres|REFERENCES|YES|
|public|approvals|postgres|SELECT|YES|
|public|approvals|postgres|TRIGGER|YES|
|public|approvals|postgres|TRUNCATE|YES|
|public|approvals|postgres|UPDATE|YES|
|public|attendance|finex_app|SELECT|NO|
|public|attendance|postgres|DELETE|YES|
|public|attendance|postgres|INSERT|YES|
|public|attendance|postgres|REFERENCES|YES|
|public|attendance|postgres|SELECT|YES|
|public|attendance|postgres|TRIGGER|YES|
|public|attendance|postgres|TRUNCATE|YES|
|public|attendance|postgres|UPDATE|YES|
|public|audit_logs|finex_app|SELECT|NO|
|public|audit_logs|postgres|DELETE|YES|
|public|audit_logs|postgres|INSERT|YES|
|public|audit_logs|postgres|REFERENCES|YES|
|public|audit_logs|postgres|SELECT|YES|
|public|audit_logs|postgres|TRIGGER|YES|
|public|audit_logs|postgres|TRUNCATE|YES|
|public|audit_logs|postgres|UPDATE|YES|
|public|auth_refresh_tokens|postgres|DELETE|YES|
|public|auth_refresh_tokens|postgres|INSERT|YES|
|public|auth_refresh_tokens|postgres|REFERENCES|YES|
|public|auth_refresh_tokens|postgres|SELECT|YES|
|public|auth_refresh_tokens|postgres|TRIGGER|YES|
|public|auth_refresh_tokens|postgres|TRUNCATE|YES|
|public|auth_refresh_tokens|postgres|UPDATE|YES|
|public|auth_sessions|postgres|DELETE|YES|
|public|auth_sessions|postgres|INSERT|YES|
|public|auth_sessions|postgres|REFERENCES|YES|
|public|auth_sessions|postgres|SELECT|YES|
|public|auth_sessions|postgres|TRIGGER|YES|
|public|auth_sessions|postgres|TRUNCATE|YES|
|public|auth_sessions|postgres|UPDATE|YES|
|public|beneficiaries|finex_app|SELECT|NO|
|public|beneficiaries|postgres|DELETE|YES|
|public|beneficiaries|postgres|INSERT|YES|
|public|beneficiaries|postgres|REFERENCES|YES|
|public|beneficiaries|postgres|SELECT|YES|
|public|beneficiaries|postgres|TRIGGER|YES|
|public|beneficiaries|postgres|TRUNCATE|YES|
|public|beneficiaries|postgres|UPDATE|YES|
|public|branches|finex_app|SELECT|NO|
|public|branches|finex_posting_owner|SELECT|NO|
|public|branches|postgres|DELETE|YES|
|public|branches|postgres|INSERT|YES|
|public|branches|postgres|REFERENCES|YES|
|public|branches|postgres|SELECT|YES|
|public|branches|postgres|TRIGGER|YES|
|public|branches|postgres|TRUNCATE|YES|
|public|branches|postgres|UPDATE|YES|
|public|cashbox_journal_links|finex_app|SELECT|NO|
|public|cashbox_journal_links|finex_posting_owner|INSERT|NO|
|public|cashbox_journal_links|finex_posting_owner|SELECT|NO|
|public|cashbox_journal_links|postgres|DELETE|YES|
|public|cashbox_journal_links|postgres|INSERT|YES|
|public|cashbox_journal_links|postgres|REFERENCES|YES|
|public|cashbox_journal_links|postgres|SELECT|YES|
|public|cashbox_journal_links|postgres|TRIGGER|YES|
|public|cashbox_journal_links|postgres|TRUNCATE|YES|
|public|cashbox_journal_links|postgres|UPDATE|YES|
|public|cashbox_transactions|finex_app|SELECT|NO|
|public|cashbox_transactions|finex_cashbox_owner|INSERT|NO|
|public|cashbox_transactions|finex_cashbox_owner|SELECT|NO|
|public|cashbox_transactions|finex_posting_owner|SELECT|NO|
|public|cashbox_transactions|postgres|DELETE|YES|
|public|cashbox_transactions|postgres|INSERT|YES|
|public|cashbox_transactions|postgres|REFERENCES|YES|
|public|cashbox_transactions|postgres|SELECT|YES|
|public|cashbox_transactions|postgres|TRIGGER|YES|
|public|cashbox_transactions|postgres|TRUNCATE|YES|
|public|cashbox_transactions|postgres|UPDATE|YES|
|public|cashboxes|finex_app|SELECT|NO|
|public|cashboxes|finex_cashbox_owner|SELECT|NO|
|public|cashboxes|finex_posting_owner|SELECT|NO|
|public|cashboxes|postgres|DELETE|YES|
|public|cashboxes|postgres|INSERT|YES|
|public|cashboxes|postgres|REFERENCES|YES|
|public|cashboxes|postgres|SELECT|YES|
|public|cashboxes|postgres|TRIGGER|YES|
|public|cashboxes|postgres|TRUNCATE|YES|
|public|cashboxes|postgres|UPDATE|YES|
|public|currencies|finex_app|SELECT|NO|
|public|currencies|finex_posting_owner|SELECT|NO|
|public|currencies|postgres|DELETE|YES|
|public|currencies|postgres|INSERT|YES|
|public|currencies|postgres|REFERENCES|YES|
|public|currencies|postgres|SELECT|YES|
|public|currencies|postgres|TRIGGER|YES|
|public|currencies|postgres|TRUNCATE|YES|
|public|currencies|postgres|UPDATE|YES|
|public|customer_currency_balances|postgres|DELETE|YES|
|public|customer_currency_balances|postgres|INSERT|YES|
|public|customer_currency_balances|postgres|REFERENCES|YES|
|public|customer_currency_balances|postgres|SELECT|YES|
|public|customer_currency_balances|postgres|TRIGGER|YES|
|public|customer_currency_balances|postgres|TRUNCATE|YES|
|public|customer_currency_balances|postgres|UPDATE|YES|
|public|customer_ledger_entries|postgres|DELETE|YES|
|public|customer_ledger_entries|postgres|INSERT|YES|
|public|customer_ledger_entries|postgres|REFERENCES|YES|
|public|customer_ledger_entries|postgres|SELECT|YES|
|public|customer_ledger_entries|postgres|TRIGGER|YES|
|public|customer_ledger_entries|postgres|TRUNCATE|YES|
|public|customer_ledger_entries|postgres|UPDATE|YES|
|public|customer_vouchers|postgres|DELETE|YES|
|public|customer_vouchers|postgres|INSERT|YES|
|public|customer_vouchers|postgres|REFERENCES|YES|
|public|customer_vouchers|postgres|SELECT|YES|
|public|customer_vouchers|postgres|TRIGGER|YES|
|public|customer_vouchers|postgres|TRUNCATE|YES|
|public|customer_vouchers|postgres|UPDATE|YES|
|public|customers|finex_app|SELECT|NO|
|public|customers|postgres|DELETE|YES|
|public|customers|postgres|INSERT|YES|
|public|customers|postgres|REFERENCES|YES|
|public|customers|postgres|SELECT|YES|
|public|customers|postgres|TRIGGER|YES|
|public|customers|postgres|TRUNCATE|YES|
|public|customers|postgres|UPDATE|YES|
|public|exchange_rate_history|postgres|DELETE|YES|
|public|exchange_rate_history|postgres|INSERT|YES|
|public|exchange_rate_history|postgres|REFERENCES|YES|
|public|exchange_rate_history|postgres|SELECT|YES|
|public|exchange_rate_history|postgres|TRIGGER|YES|
|public|exchange_rate_history|postgres|TRUNCATE|YES|
|public|exchange_rate_history|postgres|UPDATE|YES|
|public|exchange_rates|finex_app|SELECT|NO|
|public|exchange_rates|postgres|DELETE|YES|
|public|exchange_rates|postgres|INSERT|YES|
|public|exchange_rates|postgres|REFERENCES|YES|
|public|exchange_rates|postgres|SELECT|YES|
|public|exchange_rates|postgres|TRIGGER|YES|
|public|exchange_rates|postgres|TRUNCATE|YES|
|public|exchange_rates|postgres|UPDATE|YES|
|public|expenses|finex_app|SELECT|NO|
|public|expenses|postgres|DELETE|YES|
|public|expenses|postgres|INSERT|YES|
|public|expenses|postgres|REFERENCES|YES|
|public|expenses|postgres|SELECT|YES|
|public|expenses|postgres|TRIGGER|YES|
|public|expenses|postgres|TRUNCATE|YES|
|public|expenses|postgres|UPDATE|YES|
|public|journal_entries|finex_app|SELECT|NO|
|public|journal_entries|finex_posting_owner|INSERT|NO|
|public|journal_entries|finex_posting_owner|SELECT|NO|
|public|journal_entries|finex_posting_owner|UPDATE|NO|
|public|journal_entries|postgres|DELETE|YES|
|public|journal_entries|postgres|INSERT|YES|
|public|journal_entries|postgres|REFERENCES|YES|
|public|journal_entries|postgres|SELECT|YES|
|public|journal_entries|postgres|TRIGGER|YES|
|public|journal_entries|postgres|TRUNCATE|YES|
|public|journal_entries|postgres|UPDATE|YES|
|public|journal_entry_lines|finex_app|SELECT|NO|
|public|journal_entry_lines|finex_posting_owner|INSERT|NO|
|public|journal_entry_lines|finex_posting_owner|SELECT|NO|
|public|journal_entry_lines|postgres|DELETE|YES|
|public|journal_entry_lines|postgres|INSERT|YES|
|public|journal_entry_lines|postgres|REFERENCES|YES|
|public|journal_entry_lines|postgres|SELECT|YES|
|public|journal_entry_lines|postgres|TRIGGER|YES|
|public|journal_entry_lines|postgres|TRUNCATE|YES|
|public|journal_entry_lines|postgres|UPDATE|YES|
|public|notifications|finex_app|SELECT|NO|
|public|notifications|postgres|DELETE|YES|
|public|notifications|postgres|INSERT|YES|
|public|notifications|postgres|REFERENCES|YES|
|public|notifications|postgres|SELECT|YES|
|public|notifications|postgres|TRIGGER|YES|
|public|notifications|postgres|TRUNCATE|YES|
|public|notifications|postgres|UPDATE|YES|
|public|system_settings|finex_app|SELECT|NO|
|public|system_settings|postgres|DELETE|YES|
|public|system_settings|postgres|INSERT|YES|
|public|system_settings|postgres|REFERENCES|YES|
|public|system_settings|postgres|SELECT|YES|
|public|system_settings|postgres|TRIGGER|YES|
|public|system_settings|postgres|TRUNCATE|YES|
|public|system_settings|postgres|UPDATE|YES|
|public|transaction_items|finex_app|SELECT|NO|
|public|transaction_items|finex_posting_owner|SELECT|NO|
|public|transaction_items|postgres|DELETE|YES|
|public|transaction_items|postgres|INSERT|YES|
|public|transaction_items|postgres|REFERENCES|YES|
|public|transaction_items|postgres|SELECT|YES|
|public|transaction_items|postgres|TRIGGER|YES|
|public|transaction_items|postgres|TRUNCATE|YES|
|public|transaction_items|postgres|UPDATE|YES|
|public|transactions|finex_app|SELECT|NO|
|public|transactions|finex_posting_owner|SELECT|NO|
|public|transactions|postgres|DELETE|YES|
|public|transactions|postgres|INSERT|YES|
|public|transactions|postgres|REFERENCES|YES|
|public|transactions|postgres|SELECT|YES|
|public|transactions|postgres|TRIGGER|YES|
|public|transactions|postgres|TRUNCATE|YES|
|public|transactions|postgres|UPDATE|YES|
|public|transfer_details|postgres|DELETE|YES|
|public|transfer_details|postgres|INSERT|YES|
|public|transfer_details|postgres|REFERENCES|YES|
|public|transfer_details|postgres|SELECT|YES|
|public|transfer_details|postgres|TRIGGER|YES|
|public|transfer_details|postgres|TRUNCATE|YES|
|public|transfer_details|postgres|UPDATE|YES|
|public|users|finex_app|SELECT|NO|
|public|users|finex_posting_owner|SELECT|NO|
|public|users|postgres|DELETE|YES|
|public|users|postgres|INSERT|YES|
|public|users|postgres|REFERENCES|YES|
|public|users|postgres|SELECT|YES|
|public|users|postgres|TRIGGER|YES|
|public|users|postgres|TRUNCATE|YES|
|public|users|postgres|UPDATE|YES|
|public|v_cashbox_accounting_audit|finex_app|SELECT|NO|
|public|v_cashbox_accounting_audit|postgres|DELETE|YES|
|public|v_cashbox_accounting_audit|postgres|INSERT|YES|
|public|v_cashbox_accounting_audit|postgres|REFERENCES|YES|
|public|v_cashbox_accounting_audit|postgres|SELECT|YES|
|public|v_cashbox_accounting_audit|postgres|TRIGGER|YES|
|public|v_cashbox_accounting_audit|postgres|TRUNCATE|YES|
|public|v_cashbox_accounting_audit|postgres|UPDATE|YES|
|public|v_finex_balance_sheet_usd|postgres|DELETE|YES|
|public|v_finex_balance_sheet_usd|postgres|INSERT|YES|
|public|v_finex_balance_sheet_usd|postgres|REFERENCES|YES|
|public|v_finex_balance_sheet_usd|postgres|SELECT|YES|
|public|v_finex_balance_sheet_usd|postgres|TRIGGER|YES|
|public|v_finex_balance_sheet_usd|postgres|TRUNCATE|YES|
|public|v_finex_balance_sheet_usd|postgres|UPDATE|YES|
|public|v_finex_customer_activity|postgres|DELETE|YES|
|public|v_finex_customer_activity|postgres|INSERT|YES|
|public|v_finex_customer_activity|postgres|REFERENCES|YES|
|public|v_finex_customer_activity|postgres|SELECT|YES|
|public|v_finex_customer_activity|postgres|TRIGGER|YES|
|public|v_finex_customer_activity|postgres|TRUNCATE|YES|
|public|v_finex_customer_activity|postgres|UPDATE|YES|
|public|v_finex_customer_balances|postgres|DELETE|YES|
|public|v_finex_customer_balances|postgres|INSERT|YES|
|public|v_finex_customer_balances|postgres|REFERENCES|YES|
|public|v_finex_customer_balances|postgres|SELECT|YES|
|public|v_finex_customer_balances|postgres|TRIGGER|YES|
|public|v_finex_customer_balances|postgres|TRUNCATE|YES|
|public|v_finex_customer_balances|postgres|UPDATE|YES|
|public|v_finex_customer_ledger|postgres|DELETE|YES|
|public|v_finex_customer_ledger|postgres|INSERT|YES|
|public|v_finex_customer_ledger|postgres|REFERENCES|YES|
|public|v_finex_customer_ledger|postgres|SELECT|YES|
|public|v_finex_customer_ledger|postgres|TRIGGER|YES|
|public|v_finex_customer_ledger|postgres|TRUNCATE|YES|
|public|v_finex_customer_ledger|postgres|UPDATE|YES|
|public|v_finex_customer_statement_activity|postgres|DELETE|YES|
|public|v_finex_customer_statement_activity|postgres|INSERT|YES|
|public|v_finex_customer_statement_activity|postgres|REFERENCES|YES|
|public|v_finex_customer_statement_activity|postgres|SELECT|YES|
|public|v_finex_customer_statement_activity|postgres|TRIGGER|YES|
|public|v_finex_customer_statement_activity|postgres|TRUNCATE|YES|
|public|v_finex_customer_statement_activity|postgres|UPDATE|YES|
|public|v_finex_documents_register|postgres|DELETE|YES|
|public|v_finex_documents_register|postgres|INSERT|YES|
|public|v_finex_documents_register|postgres|REFERENCES|YES|
|public|v_finex_documents_register|postgres|SELECT|YES|
|public|v_finex_documents_register|postgres|TRIGGER|YES|
|public|v_finex_documents_register|postgres|TRUNCATE|YES|
|public|v_finex_documents_register|postgres|UPDATE|YES|
|public|v_finex_documents_today|postgres|DELETE|YES|
|public|v_finex_documents_today|postgres|INSERT|YES|
|public|v_finex_documents_today|postgres|REFERENCES|YES|
|public|v_finex_documents_today|postgres|SELECT|YES|
|public|v_finex_documents_today|postgres|TRIGGER|YES|
|public|v_finex_documents_today|postgres|TRUNCATE|YES|
|public|v_finex_documents_today|postgres|UPDATE|YES|
|public|v_finex_income_statement_usd|postgres|DELETE|YES|
|public|v_finex_income_statement_usd|postgres|INSERT|YES|
|public|v_finex_income_statement_usd|postgres|REFERENCES|YES|
|public|v_finex_income_statement_usd|postgres|SELECT|YES|
|public|v_finex_income_statement_usd|postgres|TRIGGER|YES|
|public|v_finex_income_statement_usd|postgres|TRUNCATE|YES|
|public|v_finex_income_statement_usd|postgres|UPDATE|YES|
|public|v_finex_transaction_archive|postgres|DELETE|YES|
|public|v_finex_transaction_archive|postgres|INSERT|YES|
|public|v_finex_transaction_archive|postgres|REFERENCES|YES|
|public|v_finex_transaction_archive|postgres|SELECT|YES|
|public|v_finex_transaction_archive|postgres|TRIGGER|YES|
|public|v_finex_transaction_archive|postgres|TRUNCATE|YES|
|public|v_finex_transaction_archive|postgres|UPDATE|YES|
|public|v_finex_trial_balance_usd|postgres|DELETE|YES|
|public|v_finex_trial_balance_usd|postgres|INSERT|YES|
|public|v_finex_trial_balance_usd|postgres|REFERENCES|YES|
|public|v_finex_trial_balance_usd|postgres|SELECT|YES|
|public|v_finex_trial_balance_usd|postgres|TRIGGER|YES|
|public|v_finex_trial_balance_usd|postgres|TRUNCATE|YES|
|public|v_finex_trial_balance_usd|postgres|UPDATE|YES|
|public|v_finex_vouchers_list|postgres|DELETE|YES|
|public|v_finex_vouchers_list|postgres|INSERT|YES|
|public|v_finex_vouchers_list|postgres|REFERENCES|YES|
|public|v_finex_vouchers_list|postgres|SELECT|YES|
|public|v_finex_vouchers_list|postgres|TRIGGER|YES|
|public|v_finex_vouchers_list|postgres|TRUNCATE|YES|
|public|v_finex_vouchers_list|postgres|UPDATE|YES|


### Routine grants (47)
|schema|routine_name|grantee|privilege_type|is_grantable|
|---|---|---|---|---|
|public|api_post_exchange|finex_app|EXECUTE|NO|
|public|api_post_exchange|finex_posting_api|EXECUTE|NO|
|public|api_post_exchange|finex_posting_owner|EXECUTE|YES|
|public|api_update_exchange_rate|postgres|EXECUTE|YES|
|public|archive_exchange_rate|postgres|EXECUTE|YES|
|public|check_exchange_posting_permission|finex_app|EXECUTE|NO|
|public|check_exchange_posting_permission|finex_posting_owner|EXECUTE|NO|
|public|check_exchange_posting_permission|postgres|EXECUTE|YES|
|public|collect_outgoing_transfer_usd|postgres|EXECUTE|YES|
|public|create_outgoing_transfer|postgres|EXECUTE|YES|
|public|ensure_cashbox_movement_accounted|postgres|EXECUTE|YES|
|public|find_transfer_by_qr|postgres|EXECUTE|YES|
|public|find_transfer_by_reference|postgres|EXECUTE|YES|
|public|finex_api_collect_transfer|finex_app|EXECUTE|NO|
|public|finex_api_collect_transfer|postgres|EXECUTE|YES|
|public|finex_api_create_transfer|finex_app|EXECUTE|NO|
|public|finex_api_create_transfer|postgres|EXECUTE|YES|
|public|finex_api_payout_transfer|finex_app|EXECUTE|NO|
|public|finex_api_payout_transfer|postgres|EXECUTE|YES|
|public|finex_collect_transfer_mc|postgres|EXECUTE|YES|
|public|finex_create_transfer_mc|postgres|EXECUTE|YES|
|public|finex_payout_transfer_mc|postgres|EXECUTE|YES|
|public|finex_post_customer_voucher_internal|postgres|EXECUTE|YES|
|public|get_accounting_usd_rate|finex_app|EXECUTE|NO|
|public|get_accounting_usd_rate|finex_posting_owner|EXECUTE|NO|
|public|get_accounting_usd_rate|postgres|EXECUTE|YES|
|public|get_exchange_difference_account|finex_posting_owner|EXECUTE|NO|
|public|get_exchange_difference_account|postgres|EXECUTE|YES|
|public|insert_accounting_valuation|postgres|EXECUTE|YES|
|public|payout_outgoing_transfer_usd|postgres|EXECUTE|YES|
|public|post_exchange_transaction|finex_posting_owner|EXECUTE|NO|
|public|post_exchange_transaction|postgres|EXECUTE|YES|
|public|prevent_transaction_id_change|postgres|EXECUTE|YES|
|public|protect_accounting_valuation|postgres|EXECUTE|YES|
|public|protect_journal_entry|postgres|EXECUTE|YES|
|public|protect_posted_journal_lines|postgres|EXECUTE|YES|
|public|protect_transfer_payout|postgres|EXECUTE|YES|
|public|record_cashbox_movement|finex_cashbox_owner|EXECUTE|YES|
|public|record_cashbox_movement|finex_posting_owner|EXECUTE|NO|
|public|set_exchange_rate_permission|postgres|EXECUTE|YES|
|public|validate_accounting_valuation|postgres|EXECUTE|YES|
|public|validate_cashbox_journal_link|postgres|EXECUTE|YES|
|public|validate_cashbox_transaction|finex_cashbox_owner|EXECUTE|NO|
|public|validate_cashbox_transaction|postgres|EXECUTE|YES|
|public|validate_exchange_rate_priority|postgres|EXECUTE|YES|
|public|validate_journal_posting|postgres|EXECUTE|YES|
|public|validate_transaction_customer|postgres|EXECUTE|YES|


### Database roles
|rolname|rolsuper|rolcreatedb|rolcreaterole|rolinherit|rolcanlogin|
|---|---|---|---|---|---|
|finex_app|False|False|False|True|False|
|finex_cashbox_owner|False|False|False|True|False|
|finex_posting_api|False|False|False|True|False|
|finex_posting_owner|False|False|False|True|False|
|pg_checkpoint|False|False|False|True|False|
|pg_create_subscription|False|False|False|True|False|
|pg_database_owner|False|False|False|True|False|
|pg_execute_server_program|False|False|False|True|False|
|pg_maintain|False|False|False|True|False|
|pg_monitor|False|False|False|True|False|
|pg_read_all_data|False|False|False|True|False|
|pg_read_all_settings|False|False|False|True|False|
|pg_read_all_stats|False|False|False|True|False|
|pg_read_server_files|False|False|False|True|False|
|pg_signal_backend|False|False|False|True|False|
|pg_stat_scan_tables|False|False|False|True|False|
|pg_use_reserved_connections|False|False|False|True|False|
|pg_write_all_data|False|False|False|True|False|
|pg_write_server_files|False|False|False|True|False|
|postgres|True|True|True|True|True|


## 2. Financial routine definitions (catalog source)

These definitions were retrieved from `pg_get_functiondef`; none were executed.

### `public.ensure_cashbox_movement_accounted()` ? `trigger`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.ensure_cashbox_movement_accounted()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
$function$

```

### `public.finex_api_collect_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)` ? `bigint`
Security definer: `True` ? Owner: `postgres` ? ACL: `postgres=X/postgres, finex_app=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.finex_api_collect_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)
 RETURNS bigint
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
BEGIN
  IF p_actor_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM public.users WHERE user_id=p_actor_id AND is_active
  ) THEN
    RAISE EXCEPTION 'Unauthorized actor' USING ERRCODE='42501';
  END IF;
  RETURN public.finex_collect_transfer_mc(p_transaction_id,p_cashbox_id,p_actor_id);
END $function$

```

### `public.finex_api_create_transfer(p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone)` ? `integer`
Security definer: `True` ? Owner: `postgres` ? ACL: `postgres=X/postgres, finex_app=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.finex_api_create_transfer(p_actor_id integer, p_branch_id integer, p_customer_id integer, p_beneficiary_id integer, p_currency_id integer, p_amount numeric, p_fee numeric, p_qr_hash character varying, p_qr_expiry timestamp with time zone)
 RETURNS integer
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
END $function$

```

### `public.finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)` ? `bigint`
Security definer: `True` ? Owner: `postgres` ? ACL: `postgres=X/postgres, finex_app=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)
 RETURNS bigint
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
BEGIN
  IF p_actor_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM public.users WHERE user_id=p_actor_id AND is_active
  ) THEN
    RAISE EXCEPTION 'Unauthorized actor' USING ERRCODE='42501';
  END IF;
  RETURN public.finex_payout_transfer_mc(p_transaction_id,p_cashbox_id,p_actor_id);
END $function$

```

### `public.finex_collect_transfer_mc(p_tx integer, p_box integer, p_actor integer)` ? `bigint`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.finex_collect_transfer_mc(p_tx integer, p_box integer, p_actor integer)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
END $function$

```

### `public.finex_create_transfer_mc(p_branch integer, p_actor integer, p_customer integer, p_beneficiary integer, p_currency integer, p_amount numeric, p_fee numeric, p_qr character varying, p_expiry timestamp with time zone)` ? `integer`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.finex_create_transfer_mc(p_branch integer, p_actor integer, p_customer integer, p_beneficiary integer, p_currency integer, p_amount numeric, p_fee numeric, p_qr character varying, p_expiry timestamp with time zone)
 RETURNS integer
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
END $function$

```

### `public.finex_payout_transfer_mc(p_tx integer, p_box integer, p_actor integer)` ? `bigint`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.finex_payout_transfer_mc(p_tx integer, p_box integer, p_actor integer)
 RETURNS bigint
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
END $function$

```

### `public.get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone)` ? `numeric`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres, finex_app=X/postgres, finex_posting_owner=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP)
 RETURNS numeric
 LANGUAGE plpgsql
 STABLE
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
$function$

```

### `public.protect_journal_entry()` ? `trigger`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.protect_journal_entry()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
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
$function$

```

### `public.protect_posted_journal_lines()` ? `trigger`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.protect_posted_journal_lines()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
$function$

```

### `public.protect_transfer_payout()` ? `trigger`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.protect_transfer_payout()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
$function$

```

### `public.record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text)` ? `integer`
Security definer: `True` ? Owner: `finex_cashbox_owner` ? ACL: `finex_cashbox_owner=X/finex_cashbox_owner, finex_posting_owner=X/finex_cashbox_owner`
```sql
CREATE OR REPLACE FUNCTION public.record_cashbox_movement(p_cashbox_id integer, p_user_id integer, p_type character varying, p_amount numeric, p_transaction_id integer, p_idempotency_key uuid, p_notes text DEFAULT NULL::text)
 RETURNS integer
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
$function$

```

### `public.validate_cashbox_transaction(p_transaction_id integer, p_cashbox_branch_id integer)` ? `void`
Security definer: `True` ? Owner: `postgres` ? ACL: `postgres=X/postgres, finex_cashbox_owner=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.validate_cashbox_transaction(p_transaction_id integer, p_cashbox_branch_id integer)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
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
$function$

```

### `public.validate_journal_posting()` ? `trigger`
Security definer: `False` ? Owner: `postgres` ? ACL: `postgres=X/postgres`
```sql
CREATE OR REPLACE FUNCTION public.validate_journal_posting()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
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
$function$

```

## 3. Source comparison and findings

### Findings by classification

- **VERIFIED** ? Live DB is `ezz_finex_db`, PostgreSQL 17.11; one application schema (`public`); 31 base tables including `alembic_version`, 12 views, zero materialized views; model comparison follows below.
- **ISSUE FOUND** ? The configured application connection is `postgres`, a PostgreSQL superuser. App code should use a non-login/inherited restricted runtime role (such as the intended `finex_app` role); catalog grants show `finex_app` is read-only for tables and can execute transfer API wrappers.
- **ISSUE FOUND** ? ORM maps 13 tables while the live database has 31 base tables. Eighteen live base tables are unmapped: accounting_valuation_rates, accounts, ai_anomalies, ai_predictions, alembic_version, attendance, audit_logs, cashbox_journal_links, cashbox_transactions, customer_currency_balances, customer_ledger_entries, customer_vouchers, expenses, journal_entries, journal_entry_lines, notifications, system_settings, transaction_items. This is not proof that all need ORM models; several are intentionally SQL/function-ledger objects.
- **ISSUE FOUND** ? `branches` ORM declares only `branch_id`; live table also has `branch_name`, `created_at`, `location`, `phone`. `cashboxes.created_at`/`updated_at` are mapped with naive `DateTime` while DB columns are `timestamp with time zone`.
- **ISSUE FOUND** ? Multiple ORM String/Numeric declarations omit live length/precision (examples: exchange rates numeric(18,8), transaction amount numeric(18,2), transfer reference varchar(50), QR hash varchar(64)); DB enforces these bounds but the model metadata does not represent them. `approvals.approval_status` also maps unbounded String vs live varchar(20).
- **VERIFIED** ? All ORM-mapped tables and columns exist in the live public schema; the comparison found no model-declared missing columns. The type/length differences above remain.
- **VERIFIED** ? Current Alembic version is `a94e381cb622`; chain is baseline `f3ef77c12f2e` ? auth sessions `6ba8878388b1` ? ownership consistency `a94e381cb622`.
- **ISSUE FOUND** ? Baseline migration `f3ef77c12f2e` has empty upgrade and downgrade. It does not create or verify the pre-existing schema. Applying migrations from an empty database would only create the auth-related additions after the empty baseline and will fail when those migrations assume pre-existing `users` and `auth_refresh_tokens`.
- **VERIFIED** ? `6ba8878388b1` creates `auth_sessions`, adds/backfills `auth_refresh_tokens.session_id`, and adds FK/index. `a94e381cb622` validates owner consistency then replaces session FK with composite session/user FK and unique pair constraint.
- **NOT VERIFIED** ? No migration was run and no history operation beyond read-only query of `alembic_version` was performed. Schema drift relative to prior migrations cannot be fully attributable because baseline is a no-op.

### ORM/migration source locations

- ORM declarations: `backend/app/models/*.py`; model registry: `backend/app/models/__init__.py`.
- Baseline: `backend/migrations/versions/f3ef77c12f2e_baseline_existing_finex_database.py`.
- Auth session migration: `backend/migrations/versions/6ba8878388b1_add_auth_sessions.py`.
- Ownership migration: `backend/migrations/versions/a94e381cb622_enforce_refresh_session_ownership.py`.
- Runtime DB setup: `backend/app/core/config.py`, `backend/app/db/session.py`.

## 4. SQL financial function analysis

- **VERIFIED ? lookup routine response shape**: `find_transfer_by_reference(reference)` and `find_transfer_by_qr(token_hash)` both return `transaction_id`, `transfer_reference`, `transaction_type`, `transaction_status`, `amount`, `payout_status`, `paid_at`. The reference lookup has no expiry predicate; QR lookup requires `qr_expires_at > CURRENT_TIMESTAMP`. Both are SQL STABLE, SECURITY INVOKER, owner `postgres`, ACL lists only `postgres`; current app superuser can execute them, but restricted `finex_app` cannot.
- **VERIFIED ? `finex_api_create_transfer`** (`actor, branch, customer, beneficiary, currency, amount, fee, QR hash, QR expiry ? integer transaction id`): SECURITY DEFINER owned by `postgres`, fixed search path. Validates active actor and branch, then delegates to `finex_create_transfer_mc`.
- **VERIFIED ? `finex_create_transfer_mc`** validates positive amounts/fees at two decimals, active supported currency, actor branch, customer-beneficiary ownership, QR hash and expiry, then stores transaction and transfer detail. Uses numeric values and DB transaction atomicity when called in a transaction. Generates unique-looking `FX-?` reference; DB has a partial unique index on non-null reference. No request idempotency key; repeated create requests create separate transfers.
- **VERIFIED ? `finex_api_collect_transfer` / `finex_collect_transfer_mc`**: wrapper checks active actor then delegates. Inner routine locks transfer `FOR UPDATE`, validates pending status, currency and branch, locks fee row, checks for existing journal/cashbox records, creates journal and cash movement and posts journal; trigger validates balanced journal. Idempotency key is stable by transaction id in cashbox movement.
- **VERIFIED ? `finex_api_payout_transfer` / `finex_payout_transfer_mc`**: wrapper checks active actor then delegates. Inner routine locks transfer, detail and cashbox rows; checks approved/pending status, currency, branch membership and sufficient balance; checks existing payout records; inserts movement and journal, changes payout status and transaction status. The DB transaction provides atomic rollback on raised exception.
- **VERIFIED ? `record_cashbox_movement`**: SECURITY DEFINER owned by `finex_cashbox_owner`, fixed search path; validates type/positive 2dp amount/key, takes advisory transaction lock on idempotency key, rejects key reuse with different data, locks cashbox `FOR UPDATE`, verifies linked transaction, inserts movement and updates cashbox balance. It does not commit independently; caller transaction governs atomicity.
- **ISSUE FOUND ? Restricted app-role incompatibility:** `finex_app` has SELECT-only table grants, but owner-capital deposit service directly INSERTs journal rows and links and UPDATEs journal status. Switching the app from superuser to this restricted role will make this endpoint fail until its writes are encapsulated in an appropriately authorized DB routine or narrowly designed grants are approved.
- **VERIFIED ? Owner capital deposit** has no dedicated owner-capital DB function. `backend/app/services/cashbox_service.py::deposit_owner_capital` writes journal rows, calls `record_cashbox_movement`, links and posts journal, then commits; it locks duplicate requests by advisory key and validates replay identity.
- **ISSUE FOUND ? Transfer payout conflicts with live unique journal index.** Live index `uq_journal_entries_transaction` is UNIQUE on `journal_entries(transaction_id) WHERE transaction_id IS NOT NULL`. Both `finex_collect_transfer_mc` and `finex_payout_transfer_mc` insert a journal row with the same transfer transaction_id. Collection therefore occupies the unique key; payout's journal INSERT then conflicts before payout can complete. This is a source/catalog-level structural contradiction, not inferred from running a transaction. Resolve the accounting linkage design before any payout integration.
- **VERIFIED** ? Journal trigger checks posted entries have >=2 lines, valid USD sides, balanced USD debits/credits. Cashbox movement has a deferred trigger requiring linked posted journal. Constraints and unique indexes provide additional guardrails (full definitions above).
- **NOT VERIFIED** ? Function transaction behavior is inferred from PL/pgSQL being called in the caller transaction; no function was executed and no concurrency test was run. Potential operational behavior under deadlocks/isolation, including SQLSTATE details, remains untested.
- **ISSUE FOUND** ? API runtime connects as PostgreSQL superuser, so intended least-privilege grants are bypassed. The database role design appears to expect `finex_app`, yet project settings resolve to `postgres`.
- **ISSUE FOUND** ? Function names/signatures differ from earlier single-currency functions also present (`create_outgoing_transfer`, `collect_outgoing_transfer_usd`, `payout_outgoing_transfer_usd`); backend uses the `finex_api_*` multi-currency wrappers. Old direct routines should be reviewed for grants and accidental use before removal or change.
- **NOT VERIFIED** ? Full concurrent balance safety is structurally supported for collect/payout/cashbox movement through row locks and idempotency, but was not dynamically proven. Transfer creation intentionally has no idempotency key and can create duplicates on client retry.

## 5. Financial integrity/security conclusions

| Requirement | Classification | Evidence / limit |
|---|---|---|
| Atomic financial transactions | VERIFIED structurally | Backend service commits once; routines have no internal commit; SQL exceptions abort caller transaction. Not runtime tested. |
| Accurate cashbox balances | VERIFIED structurally | `record_cashbox_movement` locks balance row, computes before/after, updates balance; checks constrain movement and nonnegative balance. Other direct balance writers were not exhaustively behavior-tested. |
| Duplicate transfer create prevention | ISSUE FOUND | Unique generated reference only prevents collision; no idempotency key for a retried create request. Collection/payout have status/record checks and locks. |
| Decimal precision | VERIFIED with caveat | Live monetary columns are NUMERIC; functions use NUMERIC and validate two decimals for transfers/movements. `transactions.amount` is numeric(18,2), journal amounts numeric(18,4). App schema uses Decimal; Flutter demo uses `double`. |
| Transfer status transitions | VERIFIED structurally | create pending ? collect approved ? payout completed; transfer detail pending ? paid; DB checks constrain allowed values. No manager approval route is present in inspected transfer router. |
| Financial authorization | ISSUE FOUND | Wrappers validate active actor/branch, but app DB session is superuser. Collect/payout inner functions require same-branch employee; payout requires employee on payout branch. Router accepts any authenticated role; enforcement therefore resides in DB routine. |
| Transaction history | VERIFIED structurally | cashbox movement rows, journal entries/lines, unique cashbox-journal link, audit view and posted journal protections exist. No direct financial invocation to validate all trigger interactions. |
| Rollback on failure | VERIFIED structurally | Service catches errors, rolls back; DB function failure aborts the transaction. Not executed. |

## 6. Transfer API contract and mobile gap

Source: `backend/app/api/transfers.py`, `backend/app/schemas/transfer.py`, `backend/app/services/transfer_service.py`; mobile: `mobile/lib/outgoing_transfer_screen.dart`, `mobile/lib/transfer_store.dart`, `mobile/lib/services/api_config.dart`.

- `POST /transfers` request JSON: `{ "customer_id": integer > 0, "beneficiary_id": integer > 0, "currency_id": integer > 0, "amount": decimal > 0 (max 18 digits, 2 decimal places), "fee_amount": decimal >= 0 (default 0, max 18 digits, 2 decimal places) }`. Requires bearer-authenticated user.
- `POST /transfers` success: HTTP 201 JSON `{ "transaction_id": integer, "qr_token": string, "qr_expires_at": ISO-8601 datetime }`. Service does not include the DB-generated `transfer_reference`; response model is not declared. This mismatch should be resolved before mobile integration because the UI needs a durable reference/lookup.
- `GET /transfers/reference/{reference}` success: HTTP 200 object returned by `public.find_transfer_by_reference`; exact SQL return columns must be read from its catalog signature/definition. 404 `{detail: "Transfer not found"}`.
- `POST /transfers/qr/lookup` JSON `{ "qr_token": string }`; success object returned by `public.find_transfer_by_qr` (catalog return fields are listed in the routine inventory); 404 for missing/expired token.
- `POST /transfers/{transaction_id}/collect` and `/payout` JSON `{ "cashbox_id": integer > 0 }`; success `{message, transaction_id, journal_entry_id}`. No explicit role dependency in router; DB routines enforce actor checks.
- SQL errors map 42501?403, 23505?409, all other SQLAlchemy errors?400. This masks server/database faults as client errors.
- Flutter currently chooses a sender from local draft state, takes recipient fields not represented in API, derives fee using hardcoded tariff and currencies, generates `DEMO-FX-?` locally, stores transfer in `ValueNotifier`, and renders demo QR. It sends no backend transfer request.
- To replace demo: obtain persisted customer/beneficiary IDs and backend currency ID; agree backend-owned fee policy and support currencies; submit exact Decimal-compatible JSON through existing API client; handle loading/errors/duplicate submission; use backend transaction ID/reference/QR token and expiry; call lookup/collect/payout APIs only in intended workflows; refresh archive from backend. Keep the existing UI layout.

## 7. Prioritized changes and prerequisites

1. **Before financial module work:** replace superuser runtime credential with a dedicated least-privilege login role; confirm effective grants and use it for the API.
2. **Transfer contract:** add/return stable `transfer_reference` (or explicitly use transaction ID) and define response schemas, error contract, retry/idempotency semantics, and fee/currency support rules. Do not integrate mobile until settled.
3. **DB fidelity:** maintain a schema baseline artifact or schema-only migration history for existing database; map intentionally used ledger tables or document SQL-function-only ownership; correct model metadata lengths/precision/timezone and branch columns where applicable. Do not apply changes in this phase.
4. **Routine safety:** inventory ACLs and caller privileges for legacy functions; restrict direct routines to necessary roles; inspect all payout/collection wrapper and trigger dependencies and decide retry behavior for serialization/deadlock failures.
5. **Testing phase:** create/use a dedicated non-production database, replay schema into it through an approved migration plan, and add concurrency/idempotency/balance/rollback/authorization tests. No test transactions against production.

**Next-phase prerequisites:** (a) approved non-production database and credentials for a restricted runtime role; (b) exact fee, supported-currency, branch-payout, role/approval and idempotency business rules; (c) agreed transfer response contract including stable reference; (d) approval of any proposed migration plan before any schema changes.

**Status:** Phase 1 read-only inspection complete. Production readiness is not established. No implementation changes made.
