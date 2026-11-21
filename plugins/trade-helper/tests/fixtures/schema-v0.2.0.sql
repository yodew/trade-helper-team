-- Historical v0.2.0 schema, source-derived (no customer data).
-- Annotated tag: 9a713534f777e91f3f2a4b1d09fab9a11fa777d4
-- Peeled commit: ca945881df6300ba77f739dd4ff3bb037fb064b0
-- Source: plugins/trade-helper/src/trade_helper/database.py
-- Source SHA-256: a22ad8320141c2635ddb7ea46bc503193125efd7ee6091aa39fa7d56bb42ad3b

                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT, company TEXT, email TEXT, phone TEXT, whatsapp TEXT,
                    country TEXT, region TEXT, city TEXT, source TEXT, stage TEXT, priority TEXT,
                    interested_products TEXT, target_price TEXT, quantity TEXT,
                    packaging_requirements TEXT, certification_requirements TEXT,
                    payment_terms TEXT, trade_terms TEXT, destination_port TEXT,
                    next_follow_up_at TEXT, notes TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS customer_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    tag TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(customer_id, tag)
                );
                CREATE TABLE IF NOT EXISTS customer_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL, content TEXT NOT NULL,
                    event_at TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS send_plans (
                    id TEXT PRIMARY KEY, plan_hash TEXT NOT NULL, confirmation_hash TEXT NOT NULL,
                    status TEXT NOT NULL, attachment_path TEXT NOT NULL, attachment_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                    completed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS email_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_id TEXT NOT NULL REFERENCES send_plans(id) ON DELETE CASCADE,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    recipient_email TEXT NOT NULL, message_id TEXT, status TEXT NOT NULL,
                    error TEXT, attempted_at TEXT, sent_at TEXT,
                    UNIQUE(plan_id, customer_id)
                );
                CREATE INDEX IF NOT EXISTS idx_customers_company ON customers(company COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customers_country ON customers(country COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customers_stage ON customers(stage COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customer_tags_tag ON customer_tags(tag COLLATE NOCASE);
                CREATE INDEX IF NOT EXISTS idx_customer_events_at ON customer_events(event_at);
                CREATE INDEX IF NOT EXISTS idx_delivery_status ON email_deliveries(plan_id, status);

CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_email_ci ON customers(lower(trim(email))) WHERE email IS NOT NULL AND trim(email) <> '';
CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_phone_ci ON customers(lower(trim(phone))) WHERE phone IS NOT NULL AND trim(phone) <> '';
CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_whatsapp_ci ON customers(lower(trim(whatsapp))) WHERE whatsapp IS NOT NULL AND trim(whatsapp) <> '';
CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_tags_ci ON customer_tags(customer_id, lower(trim(tag)));
PRAGMA user_version = 2;
