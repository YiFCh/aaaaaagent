"""Turn journal. Serialize one operator's turns without locking orders during inference."""

from hashlib import sha256
from uuid import uuid4

from psycopg.types.json import Jsonb


class Conflict(Exception):
    pass


class NotFound(Exception):
    pass


class Busy(Exception):
    pass


def limit(con, bucket, maximum):
    row = con.execute(
        """INSERT INTO rate_limits VALUES(%s,clock_timestamp(),1)
        ON CONFLICT(bucket) DO UPDATE SET
        attempts=CASE WHEN rate_limits.since<now()-interval '1 minute' THEN 1 ELSE rate_limits.attempts+1 END,
        since=CASE WHEN rate_limits.since<now()-interval '1 minute' THEN now() ELSE rate_limits.since END
        RETURNING attempts""",
        (bucket,),
    ).fetchone()
    return row["attempts"] <= maximum


# Re-check current assignment even for cached replies and historical tasks.
VISIBLE = """t.store_id=%s AND t.user_id=%s AND (t.order_code IS NULL OR EXISTS(
 SELECT 1 FROM orders o WHERE o.store_id=t.store_id AND o.code=t.order_code AND o.assignee=t.user_id))"""


def visible_tasks(store, actor, task_id=None):
    with store.connect() as con:
        rows = con.execute(
            """SELECT t.id,t.revision,t.state,t.response,t.updated_at,p.expires_at,
            p.expires_at<=now() AS expired FROM tasks t LEFT JOIN proposals p ON t.proposal_id=p.id
            WHERE """
            + VISIBLE
            + """ AND (%s::text IS NULL OR t.id=%s)
            ORDER BY t.updated_at DESC LIMIT 30""",
            (actor.store_id, actor.user_id, task_id, task_id),
        ).fetchall()
        for row in rows:
            if row["state"] == "pending" and row["expired"]:
                row["state"] = "expired"
            row["response"].update(state=row["state"], revision=row["revision"])
            if row["state"] != "pending":
                row["response"].pop("proposal_id", None)
        if task_id:
            if not rows:
                raise NotFound()
            return rows[0]
        return rows


def cancel(store, actor, task_id, trace_id):
    with store.connect() as con:
        # Lock in same order as confirm: proposal first, task second.
        task = con.execute(
            "SELECT * FROM tasks t WHERE " + VISIBLE + " AND id=%s",
            (actor.store_id, actor.user_id, task_id),
        ).fetchone()
        if not task:
            raise NotFound()
        if task["state"] == "cancelled":
            return {"state": "cancelled"}
        if task["proposal_id"]:
            con.execute(
                "UPDATE proposals SET cancelled_at=clock_timestamp() WHERE id=%s",
                (task["proposal_id"],),
            )
        if not con.execute(
            """UPDATE tasks SET state='cancelled', revision=revision+1,
            response=response || '{"answer":"任务已取消。"}'::jsonb,updated_at=clock_timestamp()
            WHERE id=%s AND revision=%s AND state IN ('pending','clarify')""",
            (task_id, task["revision"]),
        ).rowcount:
            raise Conflict()
        con.execute(
            "INSERT INTO audit(trace_id,event,store_id,user_id) VALUES(%s,'cancelled',%s,%s)",
            (trace_id, actor.store_id, actor.user_id),
        )
        return {"state": "cancelled"}


class Turn:
    def __init__(self, con, store, actor, body):
        self.con, self.store, self.actor, self.body = con, store, actor, body
        self.owner = (actor.store_id, actor.user_id)
        self.task_id = body.task_id or uuid4().hex
        self.request_id = body.request_id or uuid4().hex
        self.fingerprint = sha256(body.model_dump_json().encode()).hexdigest()
        self.previous = None
        self.revision = 1

    def begin(self):
        # No background writes after a crash: all draft/task changes share this transaction.
        if not self.con.execute(
            "SELECT pg_try_advisory_xact_lock(57004003,hashtext(%s)) AS ok",
            (self.actor.user_id,),
        ).fetchone()["ok"]:
            raise Busy()
        old = self.con.execute(
            """SELECT r.fingerprint,r.response,t.revision, p.expires_at<=now() AS expired FROM turns r
            JOIN tasks t ON t.id=r.task_id LEFT JOIN proposals p ON p.id=t.proposal_id WHERE """
            + VISIBLE
            + " AND r.request_id=%s",
            (*self.owner, self.request_id),
        ).fetchone()
        if old:
            if (
                old["expired"]
                or old["fingerprint"] != self.fingerprint
                or old["revision"] != old["response"]["revision"]
            ):
                raise Conflict()
            return dict(old["response"], replayed=True)
        if self.con.execute(
            "SELECT 1 FROM turns WHERE store_id=%s AND user_id=%s AND request_id=%s",
            (*self.owner, self.request_id),
        ).fetchone():
            raise NotFound()
        if self.body.task_id:
            task = self.con.execute(
                "SELECT * FROM tasks t WHERE " + VISIBLE + " AND id=%s",
                (*self.owner, self.task_id),
            ).fetchone()
            if not task:
                raise NotFound()
            if task["state"] != "clarify" or task["revision"] != self.body.revision:
                raise Conflict()
            self.previous = task["plan"]
            self.revision += task["revision"]

    def save(self, plan, response):
        code = plan.order_code
        if response.get("denied"):
            code = None
        elif code and not self.store._order(self.con, self.actor, code, True):
            raise Conflict()
        state = response.get("state", "done")
        if state == "pending":
            response["proposal_id"] = self.store.propose(
                self.con,
                self.actor,
                code,
                plan.issue,
                response["trace_id"],
                response.pop("incident"),
            )
        response.update(
            task_id=self.task_id,
            request_id=self.request_id,
            state=state,
            revision=self.revision,
        )
        changed = self.con.execute(
            """INSERT INTO tasks
            (id,store_id,user_id,order_code,plan,response,state,revision,proposal_id)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(id) DO UPDATE SET order_code=excluded.order_code,plan=excluded.plan,
            response=excluded.response,state=excluded.state,revision=excluded.revision,
            proposal_id=excluded.proposal_id,updated_at=clock_timestamp()
            WHERE tasks.revision=excluded.revision-1 AND tasks.state='clarify'
            AND tasks.store_id=excluded.store_id AND tasks.user_id=excluded.user_id""",
            (
                self.task_id,
                *self.owner,
                code,
                Jsonb(plan.model_dump()),
                Jsonb(response),
                state,
                self.revision,
                response.get("proposal_id"),
            ),
        ).rowcount
        if not changed:
            raise Conflict()
        self.con.execute(
            """INSERT INTO turns(store_id,user_id,request_id,task_id,fingerprint,response)
            VALUES(%s,%s,%s,%s,%s,%s)""",
            (
                *self.owner,
                self.request_id,
                self.task_id,
                self.fingerprint,
                Jsonb(response),
            ),
        )
        return response
