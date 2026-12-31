CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS seats(
 user_id TEXT PRIMARY KEY, store_id TEXT NOT NULL, password_hash TEXT NOT NULL,
 UNIQUE(user_id,store_id)
);
CREATE TABLE IF NOT EXISTS sessions(
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES seats(user_id),
 expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '12 hours'
);
CREATE TABLE IF NOT EXISTS orders(
 store_id TEXT NOT NULL, code TEXT NOT NULL, assignee TEXT NOT NULL,
 status TEXT NOT NULL, carrier TEXT NOT NULL, tracking TEXT NOT NULL,
 PRIMARY KEY(store_id,code), FOREIGN KEY(assignee,store_id) REFERENCES seats(user_id,store_id)
);
CREATE TABLE IF NOT EXISTS proposals(
 id TEXT PRIMARY KEY, store_id TEXT NOT NULL, user_id TEXT NOT NULL,
 order_code TEXT NOT NULL, issue TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT now(),
 expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '15 minutes',
 FOREIGN KEY(store_id,order_code) REFERENCES orders(store_id,code)
);
CREATE TABLE IF NOT EXISTS tickets(
 id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL UNIQUE REFERENCES proposals(id),
 store_id TEXT NOT NULL,user_id TEXT NOT NULL,order_code TEXT NOT NULL,issue TEXT NOT NULL,
 created_at TIMESTAMPTZ DEFAULT now(),
 FOREIGN KEY(store_id,order_code) REFERENCES orders(store_id,code)
);
CREATE TABLE IF NOT EXISTS audit(
 trace_id TEXT NOT NULL,event TEXT NOT NULL,store_id TEXT NOT NULL,user_id TEXT NOT NULL,
 created_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE IF NOT EXISTS policy_chunks(
 source TEXT PRIMARY KEY, body TEXT NOT NULL, model TEXT NOT NULL, digest TEXT NOT NULL,
 embedding vector(1024) NOT NULL
);
