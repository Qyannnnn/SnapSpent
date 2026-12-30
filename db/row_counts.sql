-- Row count of every table. Used by backup/rds_restore_test.sh (test T6)
-- to prove that a restored snapshot holds the same data as the source database.
SELECT 'users'      AS table_name, COUNT(*) AS row_count FROM users
UNION ALL SELECT 'categories', COUNT(*) FROM categories
UNION ALL SELECT 'receipts',   COUNT(*) FROM receipts
UNION ALL SELECT 'expenses',   COUNT(*) FROM expenses
UNION ALL SELECT 'budgets',    COUNT(*) FROM budgets
UNION ALL SELECT 'exports',    COUNT(*) FROM exports;
