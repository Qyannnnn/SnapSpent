-- Least-privilege application account (run once as the RDS admin user).
-- setup_database.sh replaces __APP_PASSWORD__ and __DB_NAME__ before running this file.
-- The app can read and write rows but cannot DROP, ALTER or CREATE tables,
-- and every connection must use TLS (REQUIRE SSL).

CREATE USER IF NOT EXISTS 'expense_app'@'%' IDENTIFIED BY '__APP_PASSWORD__' REQUIRE SSL;
ALTER USER 'expense_app'@'%' IDENTIFIED BY '__APP_PASSWORD__' REQUIRE SSL;
GRANT SELECT, INSERT, UPDATE, DELETE ON `__DB_NAME__`.* TO 'expense_app'@'%';
FLUSH PRIVILEGES;
