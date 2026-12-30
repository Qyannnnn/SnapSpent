-- SnapSpend database schema (Amazon RDS for MySQL 8.4)
-- Run against an existing, empty database, e.g.:
--   mysql --ssl-ca=rds-global-bundle.pem -h <endpoint> -u admin -p snapspent < db/schema.sql
-- Six tables: users, categories, receipts, expenses, budgets, exports.
-- Money is DECIMAL(10,2), never FLOAT, so totals have no rounding errors.

CREATE TABLE IF NOT EXISTS users (
    id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
    email         VARCHAR(255) NOT NULL,
    display_name  VARCHAR(100) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,          -- scrypt hash from Werkzeug, never plain text
    created_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_users_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- user_id NULL = one of the 8 shared default categories.
CREATE TABLE IF NOT EXISTS categories (
    id      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id INT UNSIGNED NULL,
    name    VARCHAR(50)  NOT NULL,
    color   CHAR(7)      NOT NULL DEFAULT '#64748b',
    PRIMARY KEY (id),
    UNIQUE KEY uq_categories_user_name (user_id, name),
    CONSTRAINT fk_categories_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- One row per uploaded photo. The image itself lives in S3 (s3_key).
CREATE TABLE IF NOT EXISTS receipts (
    id           INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    user_id      INT UNSIGNED  NOT NULL,
    s3_key       VARCHAR(255)  NOT NULL,
    ocr_text     TEXT          NULL,
    ocr_merchant VARCHAR(100)  NULL,
    ocr_amount   DECIMAL(10,2) NULL,
    ocr_date     DATE          NULL,
    ocr_ms       INT UNSIGNED  NULL,              -- OCR time in milliseconds
    processed_by VARCHAR(50)   NULL,              -- EC2 instance ID that ran the OCR
    created_at   DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_receipts_s3_key (s3_key),
    KEY idx_receipts_user_created (user_id, created_at),
    CONSTRAINT fk_receipts_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- A confirmed expense. receipt_id is NULL for manual entries; a receipt becomes at most one expense.
CREATE TABLE IF NOT EXISTS expenses (
    id           INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    user_id      INT UNSIGNED  NOT NULL,
    category_id  INT UNSIGNED  NOT NULL,
    receipt_id   INT UNSIGNED  NULL,
    merchant     VARCHAR(100)  NOT NULL,
    amount       DECIMAL(10,2) NOT NULL,
    expense_date DATE          NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_expenses_receipt (receipt_id),
    KEY idx_expenses_user_date (user_id, expense_date),   -- monthly chart queries
    CONSTRAINT chk_expenses_amount CHECK (amount > 0),
    CONSTRAINT fk_expenses_user     FOREIGN KEY (user_id)     REFERENCES users (id)      ON DELETE CASCADE,
    CONSTRAINT fk_expenses_category FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE CASCADE,
    CONSTRAINT fk_expenses_receipt  FOREIGN KEY (receipt_id)  REFERENCES receipts (id)   ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- One monthly limit per category per user.
CREATE TABLE IF NOT EXISTS budgets (
    id            INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    user_id       INT UNSIGNED  NOT NULL,
    category_id   INT UNSIGNED  NOT NULL,
    monthly_limit DECIMAL(10,2) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_budgets_user_category (user_id, category_id),
    CONSTRAINT chk_budgets_limit CHECK (monthly_limit > 0),
    CONSTRAINT fk_budgets_user     FOREIGN KEY (user_id)     REFERENCES users (id)      ON DELETE CASCADE,
    CONSTRAINT fk_budgets_category FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- History of CSV exports saved in S3.
CREATE TABLE IF NOT EXISTS exports (
    id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    user_id    INT UNSIGNED NOT NULL,
    s3_key     VARCHAR(255) NOT NULL,
    row_count  INT UNSIGNED NOT NULL,
    created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_exports_user_created (user_id, created_at),
    CONSTRAINT fk_exports_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- The 8 shared default categories (idempotent: safe to run again).
INSERT INTO categories (user_id, name, color)
SELECT NULL, d.name, d.color
FROM (
    SELECT 'Food & Drinks'     AS name, '#f97316' AS color UNION ALL
    SELECT 'Groceries',          '#22c55e' UNION ALL
    SELECT 'Transport',          '#3b82f6' UNION ALL
    SELECT 'Shopping',           '#a855f7' UNION ALL
    SELECT 'Bills & Utilities',  '#eab308' UNION ALL
    SELECT 'Entertainment',      '#ec4899' UNION ALL
    SELECT 'Health',             '#14b8a6' UNION ALL
    SELECT 'Others',             '#64748b'
) AS d
WHERE NOT EXISTS (SELECT 1 FROM categories c WHERE c.user_id IS NULL AND c.name = d.name);
