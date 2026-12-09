# Aurora is public over TLS, with a Postgres role per part

Phase 2 keeps all its data in one Aurora PostgreSQL Serverless v2 cluster (0–2 ACU, auto-pause after 5 minutes, one single-AZ writer) and one database. The app's tables are in schema `app`. LangGraph's checkpoints and the memory store are in schema `agent`. The app Lambda and the memory Lambda run outside any VPC, and the worker runs on a laptop, so none of them has a fixed address. The cluster is therefore publicly accessible:
- its security group allows 5432 from anywhere
- `rds.force_ssl=1`, and clients connect with `sslmode=verify-full` against the RDS CA bundle
- passwords are the only gate

Each part connects as its own role, so a leaked connection string reaches only that part's data:

| Role | Can | Used by |
|---|---|---|
| master (RDS-managed) | everything | `db-init` only |
| `insureco_app` | owns `app` | app Lambda, local app, `seed`, `reset` |
| `insureco_agent` | owns `agent` | local worker (checkpoints, memory saves) |
| `insureco_memory` | `SELECT` on the store tables | memory Lambda |

Undercover, the reference design, used one public Supabase database with one user and one schema shared by the app's tables and the checkpoints. We split schemas and roles because INTENT says the agent reaches the system of record only through our app. Even so, the worker needs a connection string for checkpoints and memory. With one shared role, that string could read and change claims and payments directly.

We rejected:
- **Lambdas inside a private VPC.** The memory Lambda would need a NAT gateway (about $33 a month) or interface endpoints to reach the embedding API, billed while Aurora is paused. The laptop couldn't reach a private cluster without a bastion or VPN.
- **RDS Proxy.** It keeps the cluster from pausing, can't be reached from outside its VPC, and pins sessions on LangGraph's prepared statements.
- **The RDS Data API for the app.** The worker and the memory Lambda need psycopg anyway, so the cluster would still be public. It would add a second driver and lose parity with SQLite.
- **IAM auth tokens.** They expire every 15 minutes and would need a token hook in both SQLAlchemy and the psycopg pool.

## Consequences

- Anyone can reach the database's port and try passwords. Each attempt also wakes Aurora. Locking down network access is the hardening to add before real data goes in, next to the CloudFront and WAF work in ADR 0008.
- An idempotent `db-init` command, run once as master, creates the `vector` extension, the schemas, the roles and each role's URL secret. `--rotate` changes the passwords. Nothing else uses master.
- `seed` creates the `app` tables as `insureco_app`. The worker runs LangGraph's `setup()` as `insureco_agent`. The memory Lambda creates nothing and can't write to memory.
- Each role's `search_path` is set on the role, so connection URLs carry no schema option.
- There's no migration tool. `reset --confirm <env>` drops `app` for a reseed, and `reset --agent` clears `agent`.

Decided in [Where does Phase 2's data live, and how does each part reach it?](https://github.com/stevejgoodman/claims-agent/issues/25).
