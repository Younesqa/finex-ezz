-- The rows that the first migrations expect: currencies, chart of accounts, settings and the
-- rate of the accounting currency. The migrations add the later ones. No user, no branch, no
-- customer: the first manager is created with  python -m app.cli.create_manager
INSERT INTO public.currencies (currency_code, currency_name, currency_symbol, exchange_priority)
VALUES ('USD', 'US Dollar', '$', 1),
       ('ILS', 'Israeli Shekel', '₪', 4),
       ('JOD', 'Jordanian Dinar', 'JD', 2),
       ('EUR', 'Euro', '€', 3);

INSERT INTO public.accounts (account_code, account_name, account_type)
VALUES ('1000', 'Assets', 'asset'),
       ('2000', 'Liabilities', 'liability'),
       ('3000', 'Equity', 'equity'),
       ('4000', 'Revenue', 'revenue'),
       ('5000', 'Expenses', 'expense');

INSERT INTO public.accounts (account_code, account_name, account_type, parent_account_id)
SELECT child.code, child.name, parent.account_type, parent.account_id
FROM (VALUES (1, '1100', 'Cash in Cashboxes', '1000'),
             (2, '1200', 'Bank Accounts', '1000'),
             (3, '2100', 'Transfers Payable', '2000'),
             (4, '3100', 'Owner Capital', '3000'),
             (5, '4100', 'Currency Exchange Revenue', '4000'),
             (6, '4200', 'Transfer Fees Revenue', '4000'),
             (7, '5100', 'Rent Expense', '5000'),
             (8, '5200', 'Salaries Expense', '5000'),
             (9, '5300', 'Utilities Expense', '5000'),
             (10, '5400', 'Maintenance Expense', '5000')) child (n, code, name, parent)
JOIN public.accounts parent ON parent.account_code = child.parent
ORDER BY child.n;

-- These three have no parent in the existing database either.
INSERT INTO public.accounts (account_code, account_name, account_type)
VALUES ('5500', 'Currency Exchange Loss', 'expense'),
       ('1300', 'Customer Receivables', 'asset'),
       ('2200', 'Customer Balances Payable', 'liability');

INSERT INTO public.system_settings (setting_key, setting_value, description)
VALUES ('base_currency', 'USD', 'Base accounting currency for financial reports'),
       ('customer_identification_threshold_usd', '5000',
        'Require a registered customer for transactions at or above 5000 USD equivalent');

INSERT INTO public.accounting_valuation_rates (currency_id, usd_per_unit, effective_at, notes)
SELECT currency_id, 1, TIMESTAMPTZ '2026-01-01 00:00:00+00', 'USD accounting base rate'
FROM public.currencies WHERE currency_code = 'USD';
