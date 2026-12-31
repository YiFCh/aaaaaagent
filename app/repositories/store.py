"""PostgreSQL repository. SQL parameters are bound; transactions enforce write guarantees."""

import secrets
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from app.auth.passwords import hash_password, hash_token, verify_password
from app.repositories.tasks import Conflict, limit
from app.services.rules import POLICIES, decision, incident, policy_key


class Store:
    def __init__(self, dsn):
        self.dsn = dsn

    @contextmanager
    def connect(self):
        # psycopg connection context commits on normal exit, rolls back on exception.
        with psycopg.connect(self.dsn, row_factory=dict_row) as con:
            con.execute("SET LOCAL statement_timeout = '8s'")
            con.execute("SET LOCAL lock_timeout = '3s'")
            yield con

    def init(self, password, seat_passwords=None):
        with self.connect() as con:
            con.execute("SELECT pg_advisory_xact_lock(57004001)")
            con.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())"
            )
            for file in sorted(
                (Path(__file__).resolve().parents[1] / "migrations").glob("*.sql")
            ):
                if not con.execute(
                    "SELECT 1 FROM schema_migrations WHERE version=%s", (file.name,)
                ).fetchone():
                    con.execute(file.read_text(encoding="utf-8"))
                    con.execute(
                        "INSERT INTO schema_migrations(version) VALUES(%s)",
                        (file.name,),
                    )
            for user, store in (("lin", "N"), ("mei", "N"), ("yan", "S")):
                if not con.execute(
                    "SELECT 1 FROM seats WHERE user_id=%s", (user,)
                ).fetchone():
                    con.execute(
                        "INSERT INTO seats VALUES(%s,%s,%s)",
                        (
                            user,
                            store,
                            hash_password((seat_passwords or {}).get(user, password)),
                        ),
                    )
            with con.cursor() as cur:
                cur.executemany(
                    """INSERT INTO orders
                    (store_id,code,assignee,status,carrier,tracking,shipped_at,last_update_at)
                    VALUES(%s,%s,%s,%s,%s,%s,now()-%s * interval '1 hour',now()-%s * interval '1 hour')
                    ON CONFLICT DO NOTHING""",
                    [
                        ("N", "A7", "lin", "未发货", "尚无", "尚无", None, None),
                        ("N", "D41", "lin", "已发货", "示例快递", "DEMO-001", 100, 80),
                        ("N", "F18", "lin", "运输中", "示例快递", "DEMO-004", 96, 1),
                        ("N", "H20", "lin", "已签收", "示例快递", "DEMO-005", 144, 90),
                        ("N", "B2", "mei", "已签收", "示例快递", "DEMO-002", 120, 80),
                        ("S", "A7", "yan", "运输中", "南区快递", "DEMO-003", 90, None),
                    ],
                )

    def login(self, user, password):
        with self.connect() as con:
            row = con.execute(
                "SELECT password_hash FROM seats WHERE user_id=%s", (user,)
            ).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return None
            token = secrets.token_urlsafe(32)
            con.execute(
                "INSERT INTO sessions(token_hash,user_id) VALUES(%s,%s)",
                (hash_token(token), user),
            )
            return token

    def seat(self, token):
        with self.connect() as con:
            return con.execute(
                """SELECT s.user_id,s.store_id FROM sessions t
                 JOIN seats s ON t.user_id=s.user_id WHERE t.token_hash=%s AND t.expires_at>now()""",
                (hash_token(token),),
            ).fetchone()

    def logout(self, token):
        with self.connect() as con:
            con.execute(
                "DELETE FROM sessions WHERE token_hash=%s", (hash_token(token),)
            )

    @staticmethod
    def _order(con, actor, code, lock=False):
        # Row lock for write paths blocks reassignment during confirmation.
        sql = "SELECT code,status,carrier,tracking,shipped_at,last_update_at,clock_timestamp() AS as_of FROM orders WHERE store_id=%s AND assignee=%s AND code=%s"
        return con.execute(
            sql + (" FOR UPDATE" if lock else ""), (actor.store_id, actor.user_id, code)
        ).fetchone()

    def order(self, actor, code):
        with self.connect() as con:
            return self._order(con, actor, code)

    def within_limit(self, bucket, maximum):
        with self.connect() as con:
            return limit(con, bucket, maximum)

    @staticmethod
    def _eligible(con, row, issue, expected):
        if (
            not row
            or issue not in POLICIES
            or not decision(row, issue)[0]
            or incident(row, issue) != expected
        ):
            return False
        source, digest = policy_key(issue)
        return bool(
            con.execute(
                "SELECT 1 FROM policy_chunks WHERE source=%s AND digest=%s AND body=%s FOR SHARE",
                (source, digest, POLICIES[issue][1]),
            ).fetchone()
        )

    def propose(self, con, actor, code, issue, trace, expected):
        if not self._eligible(
            con, self._order(con, actor, code, True), issue, expected
        ):
            raise Conflict()
        proposal = uuid4().hex
        con.execute(
            """INSERT INTO proposals(id,store_id,user_id,order_code,issue,source,digest,incident,created_at,expires_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp(),clock_timestamp()+interval '15 minutes')""",
            (
                proposal,
                actor.store_id,
                actor.user_id,
                code,
                issue,
                *policy_key(issue),
                expected,
            ),
        )
        con.execute(
            "INSERT INTO audit(trace_id,event,store_id,user_id) VALUES(%s,%s,%s,%s)",
            (trace, "proposal_created", actor.store_id, actor.user_id),
        )
        return proposal

    def confirm(self, actor, proposal_id, trace):
        with self.connect() as con:
            p = con.execute(
                """SELECT * FROM proposals WHERE id=%s AND store_id=%s AND user_id=%s FOR UPDATE""",
                (proposal_id, actor.store_id, actor.user_id),
            ).fetchone()
            if not p or p["cancelled_at"]:
                return None
            order = self._order(con, actor, p["order_code"], True)
            if not order:
                return None
            existing = con.execute(
                "SELECT id FROM tickets WHERE proposal_id=%s", (proposal_id,)
            ).fetchone()
            if existing:
                return {"ticket_id": existing["id"], "duplicate": True}
            task = con.execute(
                "SELECT state,response FROM tasks WHERE proposal_id=%s FOR UPDATE",
                (proposal_id,),
            ).fetchone()
            if task and task["state"] == "submitted":
                return {"ticket_id": task["response"]["ticket_id"], "duplicate": True}
            if (
                not task
                or task["state"] != "pending"
                or not self._eligible(con, order, p["issue"], p["incident"])
            ):
                return None
            if (p["source"], p["digest"]) != policy_key(p["issue"]) or not con.execute(
                "SELECT 1 FROM proposals WHERE id=%s AND expires_at>clock_timestamp()",
                (proposal_id,),
            ).fetchone():
                return None
            # Order lock serializes different drafts, unique index also protects other writers.
            same = con.execute(
                """SELECT id,user_id FROM tickets WHERE store_id=%s AND order_code=%s AND incident=%s""",
                (actor.store_id, p["order_code"], p["incident"]),
            ).fetchone()
            if same and same["user_id"] != actor.user_id:
                raise Conflict()
            ticket = same["id"] if same else uuid4().hex
            if not same:
                con.execute(
                    """INSERT INTO tickets(id,proposal_id,store_id,user_id,order_code,issue,incident)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        ticket,
                        proposal_id,
                        actor.store_id,
                        actor.user_id,
                        p["order_code"],
                        p["issue"],
                        p["incident"],
                    ),
                )
            con.execute(
                """UPDATE tasks SET state='submitted',revision=revision+1,updated_at=clock_timestamp(),
                response=response || jsonb_build_object('ticket_id',%s::text,'answer',%s::text)
                WHERE proposal_id=%s""",
                (ticket, "已提交工单 " + ticket, proposal_id),
            )
            con.execute(
                "INSERT INTO audit(trace_id,event,store_id,user_id) VALUES(%s,%s,%s,%s)",
                (
                    trace,
                    "ticket_reused" if same else "ticket_created",
                    actor.store_id,
                    actor.user_id,
                ),
            )
            return {"ticket_id": ticket, "duplicate": bool(same)}

    def tickets(self, actor):
        with self.connect() as con:
            return con.execute(
                """SELECT t.id,t.order_code,t.issue FROM tickets t JOIN orders o
              ON t.store_id=o.store_id AND t.order_code=o.code
              WHERE t.store_id=%s AND t.user_id=%s AND o.assignee=%s ORDER BY t.created_at""",
                (actor.store_id, actor.user_id, actor.user_id),
            ).fetchall()

    def audit(self, actor, trace_id, event):
        with self.connect() as con:
            con.execute(
                "INSERT INTO audit(trace_id,event,store_id,user_id) VALUES(%s,%s,%s,%s)",
                (trace_id, event, actor.store_id, actor.user_id),
            )

    def policy_inventory(self, con=None):
        if con is None:
            with self.connect() as connection:
                return self.policy_inventory(connection)
        return {
            r["source"]: (r["digest"], r["model"])
            for r in con.execute("SELECT source,digest,model FROM policy_chunks")
        }

    def replace_policy_index(self, current, changed, old):
        with self.connect() as con:
            con.execute("SELECT pg_advisory_xact_lock(57004002)")
            if self.policy_inventory(con) != old:
                raise RuntimeError("索引已并发变更，请重新运行")
            # indexing runner owns the complete policy document corpus.
            con.execute(
                "DELETE FROM policy_chunks WHERE NOT(source=ANY(%s))", (list(current),)
            )
            for source, body, model, digest, vector in changed:
                con.execute(
                    """INSERT INTO policy_chunks(source,body,model,digest,embedding)
                  VALUES(%s,%s,%s,%s,%s::vector)
                  ON CONFLICT(source) DO UPDATE SET body=excluded.body, model=excluded.model,
                  digest=excluded.digest, embedding=excluded.embedding""",
                    (source, body, model, digest, vector),
                )

    def search_policies(self, vector, model, expected, limit=3):
        with self.connect() as con:
            con.execute("SELECT pg_advisory_xact_lock_shared(57004002)")
            if self.policy_inventory(con) != expected:
                raise RuntimeError("请先索引政策文档")
            return con.execute(
                """SELECT source,digest,body AS text, 1-(embedding <=> %s::vector) AS score
              FROM policy_chunks WHERE model=%s ORDER BY embedding <=> %s::vector,source LIMIT %s""",
                (vector, model, vector, limit),
            ).fetchall()
