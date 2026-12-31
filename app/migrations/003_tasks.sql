-- Old drafts did not carry verifiable evidence. Preserve all submitted tickets.
ALTER TABLE proposals ADD COLUMN cancelled_at timestamptz,
 ADD COLUMN source text, ADD COLUMN digest text, ADD COLUMN incident text;
UPDATE proposals SET cancelled_at=now() WHERE NOT EXISTS
 (SELECT FROM tickets WHERE tickets.proposal_id=proposals.id);
ALTER TABLE tickets ADD COLUMN incident text;
CREATE UNIQUE INDEX one_ticket_per_incident ON tickets(store_id,order_code,incident);

CREATE TABLE tasks(
 id text PRIMARY KEY, store_id text NOT NULL, user_id text NOT NULL,
 order_code text, plan jsonb NOT NULL, response jsonb NOT NULL,
 state text NOT NULL CHECK(state IN ('clarify','pending','done','cancelled','submitted')),
 revision int NOT NULL, proposal_id text UNIQUE REFERENCES proposals(id),
 updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY (user_id,store_id) REFERENCES seats(user_id,store_id)
);
CREATE INDEX task_owner ON tasks(store_id,user_id,updated_at DESC);
CREATE TABLE turns(
 store_id text NOT NULL,user_id text NOT NULL, request_id text NOT NULL,
 task_id text NOT NULL REFERENCES tasks(id), fingerprint text NOT NULL,
 response jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(store_id,user_id,request_id)
);
CREATE TABLE rate_limits(
 bucket text PRIMARY KEY, since timestamptz NOT NULL, attempts integer NOT NULL
);
