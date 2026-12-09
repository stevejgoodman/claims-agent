# Can Aurora scale to zero and still serve the app, the agent and memory?

Research for [Can Aurora scale to zero and still serve the app, the agent and memory?](https://github.com/stevejgoodman/claims-agent/issues/23). Researched 2026-12-09 against the Aurora User Guide, the RDS Proxy and Data API docs, the AWS Price List API (us-east-1), the psycopg 3 and SQLAlchemy 2.0 docs, and the source of `langgraph-checkpoint-postgres` 3.2.1 and `langgraph-checkpoint-aws` 1.3.1 (PyPI, `main`). Every claim cites its source. **Docs silent** marks a point no primary source settles.

Constraints taken as given: `docs/TECH-STACK.md` (the app uses SQLAlchemy Core over `DATABASE_URL` "through a session pooler, with at most 4 connections, waiting up to two minutes"; "Aurora must scale to zero when not in use"; checkpointing and long-term memory use `DATABASE_URL`), ADR 0001 (memory search is a Lambda behind the Gateway over LangGraph's Postgres store) and ADR 0006 (the local agent worker polls the app about every 10 s).

## Short answer

- **Yes, Aurora Serverless v2 can scale to 0 ACUs**, on Aurora PostgreSQL 13.15, 14.12, 15.7, 16.3 or later. It pauses after 5 minutes (configurable to 24 hours) with **no user connections**, and resumes on the next connection in about **15 s**, or **30 s or more** after more than 24 hours paused. Storage is still billed while paused.
- **Anything that holds a connection open keeps it awake.** That includes RDS Proxy (always), a client-side pool's idle connections, a `psql` session left open, and **the agent worker's 10-second poll** (ADR 0006), if each poll reaches the database. So the database pauses only when the worker is stopped and no pooled connections are left open.
- **Don't use RDS Proxy.** It stops auto-pause outright, can't be reached from outside its VPC, and LangGraph's Postgres classes prepare every statement, which pins proxy sessions anyway. The "session pooler" in TECH-STACK should be a **client-side SQLAlchemy pool** (`pool_size=4, max_overflow=0, pool_timeout=120`) in long-running processes, and `NullPool` on Lambda, as undercover does.
- **The RDS Data API is a real option for the app's own SQL on Lambda.** It needs no VPC and no pool, wakes a paused writer, and holds no connection open. But it isn't a psycopg connection, so `langgraph-checkpoint-postgres` can't use it. The agent and the memory Lambda still need a direct connection.
- **Reach:** a Lambda outside a VPC, and a laptop, can connect directly only if the cluster is **publicly accessible** (public subnets, internet gateway, a security group open to 5432). A Lambda inside the VPC reaches it privately, but then needs a NAT gateway or interface endpoints to call Secrets Manager or Bedrock, and the memory Lambda must call Bedrock to embed the query. Idle costs are listed in section 3.
- **pgvector:** current Aurora PostgreSQL (16.13+, 17.9+, 18.x) ships pgvector **0.8.1–0.8.2**. LangGraph's store needs `vector` or `halfvec` columns, HNSW or IVFFlat indexes, and `<=>`/`<->`/`<#>` operators, all present since 0.7.0. It's fully covered.
- **`langchain-aws` has no Postgres saver.** Its sibling `langgraph-checkpoint-aws` offers AgentCore Memory, DynamoDB (+S3), Bedrock Session and Valkey savers and stores, but no Postgres or Aurora class. The Postgres checkpointer and store come from `langgraph-checkpoint-postgres`, not `langchain-aws`. TECH-STACK's "will require langchain-aws package" is inaccurate for the Postgres path.

## 1. Aurora Serverless v2 at 0 ACUs

### How pause and resume work

All from [Scaling to Zero ACUs with automatic pause and resume](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html) unless noted.

- Turned on by setting the cluster's **minimum capacity to 0 ACUs**, e.g. `--serverless-v2-scaling-configuration MinCapacity=0,MaxCapacity=4,SecondsUntilAutoPause=600`.
- Engine floor: Aurora PostgreSQL **16.3, 15.7, 14.12 or 13.15** or later. For incompatible features, "you won't get any error … the Aurora serverless instances won't automatically pause."
- `SecondsUntilAutoPause`: minimum and default **300 s**, maximum **86,400 s**.
- The instance pauses after "the specified interval elapses with no connections to the instance". While paused, "the instance charges … are put on hold", `ServerlessV2Usage` is 0, and the status still shows **available**. "AWS still charges for Aurora storage and other aspects of the cluster that aren't tied to that specific DB instance."
- **Resume triggers:** any connection to the writer or reader endpoint ("A connection attempt that doesn't include valid credentials still causes the DB instance to resume"), any **RDS Data API** request, parameter group changes, clone creation, describing or downloading log files, scaling-range or engine-version changes, and some maintenance. Snapshots don't wake it.
- **Resume time:** "the typical time to resume might be approximately 15 seconds, we recommend that you adjust any client timeout settings to be longer than 15 seconds." After more than 24 hours paused, "the resume time can be 30 seconds or longer … we recommend setting connection timeouts to 30 seconds or more."
- After resuming, the instance "begins with a relatively small capacity and scales up from there."
- A burst of connections during resume can fail: "We recommend implementing retry logic … you might retry any failed connection three times."
- After waking for maintenance, Aurora "waits at least 20 minutes before pausing that instance again."
- `pg_cron` jobs and autovacuum don't wake it. Jobs scheduled while it's paused are skipped.
- The Data API surfaces a resume as `DatabaseResumingException` ([boto3 `rds-data` exceptions](https://docs.aws.amazon.com/botocore/latest/reference/services/rds-data/client/begin_transaction.html)).

### What keeps it awake

From "Situations where Aurora serverless doesn't auto-pause" on the same page:

- "If any user-initiated connections are open … the instance won't pause." This holds even when they're idle: "Aurora won't pause an instance if there are any user-initiated connections open, regardless of whether the connections aren't running any SQL statements or transactions." Aurora's own health-check connections don't count.
- "If your Aurora cluster has an associated **RDS Proxy**, the proxy maintains an open connection to each DB instance in the cluster. Thus, any Aurora serverless instances in such a cluster **won't automatically pause**."
- Logical replication, global database (primary or secondary), zero-ETL to Redshift, Babelfish T-SQL activity and any provisioned instance in the cluster also block pausing.
- The troubleshooting section adds frequent requests: "check if any applications that use RDS Data API or Lambda functions are sending frequent requests so that the instance is never idle long enough to pause."
- **Monitoring:** CloudWatch metrics don't keep it awake. A paused instance reports 0 for `ServerlessDatabaseCapacity` and `ACUUtilization`. Performance Insights and Enhanced Monitoring just stop collecting. Pause and resume events are `RDS-EVENT-0370` to `0374`. **Docs silent** on whether the Performance Insights or Enhanced Monitoring agents themselves count as connections. The page treats them as compatible.

### What this means for claims-agent

- **The worker's poll (ADR 0006).** `POST /agent/runs/next` every ~10 s atomically takes a run, so it touches the database each time. With a 300 s minimum pause interval, **Aurora won't pause while the worker is running.** It pauses only after the worker stops and the app's connections close. If scale-to-zero is meant to cover nights and weekends with the worker left running, the poll must avoid the database when nothing is requested. Neither the ADR nor the docs offer a way, so this is a design choice to make.
- **Local agent processes.** `PostgresSaver.from_conn_string` holds one connection open for the whole `with` block ([source](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/checkpoint/postgres/__init__.py)), so a running agent keeps Aurora awake. `psycopg_pool.ConnectionPool` defaults to `min_size=4` and never shrinks below it. `max_idle` (10 min) closes only connections above `min_size` ([psycopg pool API](https://www.psycopg.org/psycopg3/docs/api/pool.html)). If a pool is used, set `min_size=0` to let it drain.
- **SQLAlchemy `QueuePool`** keeps up to `pool_size` connections "persistently in the pool". It doesn't close idle ones, and `pool_recycle` acts only "upon next checkout" ([SQLAlchemy pooling](https://docs.sqlalchemy.org/en/20/core/pooling.html)). A long-lived app process with a `QueuePool` keeps the database awake after its first request. A process that is itself idle-terminated, such as a Lambda execution environment, lets it go only when the environment dies. **Docs silent** on how long Lambda keeps an idle environment. Use `NullPool` on Lambda.
- **Timeouts.** TECH-STACK's two-minute pool wait exceeds the ~15–30 s resume. psycopg's `connect_timeout` should also be at least 30 s, with a retry, because the first connections after a resume can fail.

## 2. Pooling: RDS Proxy, the "session pooler", and the Data API

### RDS Proxy

- **It stops auto-pause** (section 1).
- **It can't be reached from outside its VPC:** "The proxy can't be publicly accessible, although the database can be … if you're prototyping your database on a local host, you can't connect to your proxy" ([RDS Proxy for Aurora: quotas and limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.html)).
- **Cost:** $0.015 per ACU-hour of the underlying Serverless v2 instance (AWS Price List API, `USE1-RDS:Proxy-ASv2-Usage`). An AWS blog states a minimum of 8 ACUs for Serverless ([PgBouncer vs RDS Proxy](https://aws.amazon.com/blogs/database/understanding-the-differences-between-pgbouncer-and-amazon-rds-proxy-for-postgresql-connection-pooling/)). The [RDS Proxy pricing page](https://aws.amazon.com/rds/proxy/pricing/) doesn't confirm that minimum in the text we read.
- **Pinning for Aurora PostgreSQL** ([Avoiding pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)):
  - `SET` (except `SET LOCAL` in a transaction)
  - `PREPARE`, `DISCARD`, `DEALLOCATE` or `EXECUTE`
  - temp tables, cursors, `LISTEN`
  - `nextval` and `setval`
  - session advisory locks
  - any statement over 16 KB
  - Separately, AWS re:Post says protocol-level prepared statements pin: "Reason: A protocol-level prepared statement was detected" ([re:Post](https://repost.aws/knowledge-center/rds-proxy-connection-pinning-issues)).
- **`langgraph-checkpoint-postgres` would pin.** `PostgresSaver.from_conn_string` connects with `autocommit=True, prepare_threshold=0, row_factory=dict_row`, and `PostgresStore`'s pool defaults set `"prepare_threshold": 0` ([saver source](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/checkpoint/postgres/__init__.py), [store source](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/store/postgres/base.py)). psycopg: "If it is set to 0, every query is prepared the first time it is executed" ([psycopg connections API](https://www.psycopg.org/psycopg3/docs/api/connections.html)). Every checkpointer session would therefore pin. The saver doesn't use `SET`, `LISTEN`, advisory locks, temp tables or server-side cursors. It does use pipeline mode, and **docs are silent** on RDS Proxy with libpq pipeline mode. Checkpoint blobs can also exceed 16 KB.
- **SQLAlchemy with psycopg:** psycopg's default `prepare_threshold` is 5, so repeated statements get prepared and would pin. Undercover sets `prepare_threshold=None` for Supabase's transaction pooler (`backend/database.py` at `week3day3-end`). psycopg: "Unless a connection pooling middleware explicitly declares otherwise, it is not compatible with prepared statements" ([psycopg prepared statements](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html)).
- **Session vs transaction mode:** RDS Proxy multiplexes per transaction and falls back to a pinned, session-like connection when it detects session state. It has no explicit session or transaction setting for PostgreSQL ([Avoiding pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)).

**Conclusion:** RDS Proxy is incompatible with the scale-to-zero requirement, whatever its pinning behaviour.

### The "session pooler" in TECH-STACK

Aurora has no built-in pooler other than RDS Proxy. Undercover's "session pooler" was Supabase's. On Aurora, the natural reading of "at most 4 connections, waiting up to two minutes" is SQLAlchemy's own pool, which is exactly undercover's non-Lambda branch:

```python
create_engine(url, pool_size=4, max_overflow=0, pool_timeout=120, pool_pre_ping=True)
```

- On Lambda, undercover uses `NullPool` with `prepare_threshold=None` (`backend/database.py` at `week3day3-end`, `engine_for`). With Aurora direct, `prepare_threshold=None` isn't needed for correctness, but it's harmless.
- `NullPool` "opens and closes the underlying DB-API connection per each connection open/close" ([SQLAlchemy pooling](https://docs.sqlalchemy.org/en/20/core/pooling.html)), so a Lambda leaves no idle connection behind, and Aurora can pause once traffic stops.
- `pool_pre_ping=True` helps the long-lived pool survive a pause. **Docs silent** on whether Aurora closes client connections when it pauses. It can't pause while they're open, so the question doesn't arise.
- Each new connection on a Lambda costs a TLS handshake, and an IAM token if IAM auth is used. At this project's volumes that's fine.
- Aurora's `max_connections` caps at 2,000 when minimum capacity is 0 or 0.5 ACU ([re:Post](https://repost.aws/knowledge-center/aurora-postgresql-max-connections)), far above what Phase 2 needs.

### RDS Data API

- Supported on Aurora PostgreSQL Serverless v2 and provisioned clusters: PG 13.11+, 14.8+, 15.3+, 16.1+, 17.4+ and 18.3+ ([Region and version availability](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Concepts.Aurora_Fea_Regions_DB-eng.Feature.Data_API.html)).
- It's an HTTPS API (`ExecuteStatement`, `BatchExecuteStatement`, `BeginTransaction` and others) authenticated with IAM plus a Secrets Manager secret. A Lambda **outside any VPC** can use it, with no pool and no open connection.
- "If you send a request to your cluster through the RDS Data API, Aurora resumes the writer instance if it's paused" ([auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)).
- **Limits** ([Data API limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html)):
  - writer only
  - 1 MiB response limit
  - not on T instance classes
  - `scram-sha-256` only on PG 14+
- A blog adds a 64 KB per-row limit ([AWS blog](https://aws.amazon.com/blogs/database/introducing-the-data-api-for-amazon-aurora-serverless-v2-and-amazon-aurora-provisioned-clusters/)).
- Transactions time out after 3 minutes without a call and are capped at 24 hours. The `ExecuteStatement` `parameters` field documents "Array parameters are not supported" ([boto3 `begin_transaction`](https://docs.aws.amazon.com/botocore/latest/reference/services/rds-data/client/begin_transaction.html); [Go SDK `ExecuteStatementInput`](https://docs.aws.amazon.com/sdk-for-go/api/service/rdsdataservice/index.html)).
- **SQLAlchemy:** AWS ships no SQLAlchemy dialect for the Data API (**Docs silent**; third-party dialects exist). Using it means a second data-access path beside the SQLite one TECH-STACK requires for tests.
- **LangGraph:** `PostgresSaver` and `PostgresStore` take a psycopg `Connection` or `ConnectionPool` only (source above). The Data API can't back them.
- **Verdict:** a real alternative for the **app** on a Lambda outside a VPC, at the cost of a second SQL path. It isn't an option for the checkpointer or the memory store.

## 3. Reach and idle cost

Prices are us-east-1 on-demand, from the AWS Price List API on 2026-12-09.

| Item | Price |
|---|---|
| Aurora PostgreSQL Serverless v2 | $0.12 per ACU-hour (I/O-Optimized $0.16) |
| Aurora storage | $0.10 per GB-month, plus $0.20 per million I/Os (I/O-Optimized $0.225 per GB-month, no I/O charge) |
| Backup storage beyond the free allocation | $0.021 per GB-month |
| Public IPv4 address in use | $0.005 per hour (about $3.65 a month) |
| Interface VPC endpoint | $0.01 per hour (per endpoint per AZ, about $7.30 a month) |
| NAT gateway | $0.045 per hour (about $32.85 a month), plus $0.045 per GB processed |
| Secrets Manager | $0.40 per secret per month, plus $0.05 per 10,000 API calls |
| RDS Proxy | $0.015 per ACU-hour |

- Aurora is always in a VPC. "If the DB cluster is designated as publicly accessible, its DNS endpoint resolves to the private IP address from within the VPC. It resolves to the public IP address from outside of the VPC." Access is still controlled by the security group, and "the subnets in its DB subnet group must have an internet gateway" ([Working with a DB cluster in a VPC](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/USER_VPC.WorkingWithRDSInstanceinaVPC.html)).
- **IAM database authentication** ([IAM DB auth](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/UsingWithRDS.IAMDBAuth.html)):
  - Tokens last 15 minutes and matter only at connect time.
  - It needs "between 300 and 1000 MiB extra memory on your database for reliable connectivity". **Docs silent** on whether that holds the instance above the lowest ACU.
  - For PostgreSQL, granting `rds_iam` makes IAM take precedence over the password for that user.
  - The IAM policy can't use `aws:SourceIp` or `aws:SourceVpc`.

### a. A Lambda outside a VPC (e.g. the app as a Lambda behind the Gateway)

- **Direct connection:** the cluster must be publicly accessible, and its security group must allow 5432 from wherever Lambda's egress comes from. **Docs silent** on a fixed Lambda egress range, so in practice that means 0.0.0.0/0 with TLS and strong auth (IAM tokens or a Secrets Manager password). AWS calls exposing it "a security best practice not to allow … unless you must" ([re:Post](https://repost.aws/knowledge-center/aurora-mysql-connect-outside-vpc)).
  - Idle cost: about $3.65 a month for the public IPv4. **Docs silent** on whether a paused instance still bills its public IPv4. Plus storage, and $0.40 a month if a secret is used.
- **Data API:** no public exposure needed. Idle cost is $0 beyond storage and the secret.

### b. A Lambda inside the VPC (e.g. the memory Lambda)

- Connects privately to the cluster endpoint. Lambda attaches through shared Hyperplane ENIs ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/using-aws-lambda-iam-condition-keys-for-vpc-settings/)). The Lambda pricing page lists no ENI charge, only data-transfer and VPC charges "per EC2 pricing" ([Lambda pricing](https://aws.amazon.com/lambda/pricing/)).
- "A Lambda function connected to a VPC has no internet access by default". It needs a NAT gateway or interface VPC endpoints to reach AWS APIs ([re:Post](https://repost.aws/knowledge-center/internet-access-lambda-function)).
- **The memory Lambda must embed the search query**, through `PostgresStore`'s `index.embed`, so it calls Bedrock Runtime. Reading a Secrets Manager secret also needs an endpoint, unless it uses IAM auth, where generating the token is local SigV4 signing.
- Idle cost:
  - one NAT gateway: about $33 a month
  - or an interface endpoint for Bedrock Runtime (and Secrets Manager if used): about $7.30 per endpoint per AZ per month, roughly $15–30 a month for 1–2 endpoints in 2 AZs
  - plus storage
- These charges accrue while Aurora is paused. **Option:** keep the memory Lambda **outside** the VPC and connect like (a). That needs no endpoints, but the cluster must then be public.

### c. A developer laptop running the local agent

- **Public cluster:** restrict the security group to the developer's IP, and connect with TLS plus an IAM token (`generate_db_auth_token`) or a password from `.env` or Secrets Manager. Idle cost: about $3.65 a month for the public IPv4, plus storage.
- **Private cluster:** needs a path into the VPC, such as a bastion or SSM port forwarding, Client VPN, or Site-to-Site VPN, each with its own hourly cost. **Docs not researched** in depth; out of scope.
- RDS Proxy can't serve the laptop at all, since it isn't publicly accessible.

### Cheapest layout that meets "scale to zero"

A single-instance, single-AZ Serverless v2 cluster, at Min 0 / Max ≈ 2–4 ACU and **publicly accessible**, with security-group rules for the developer's IP plus TLS and IAM auth, and no RDS Proxy. The app and memory Lambdas run outside the VPC with `NullPool`, or the app uses the Data API. Idle cost is storage plus about $3.65 a month for the IPv4.

- The private alternative adds about $15–33 a month in endpoints or NAT, and a VPN or bastion for the laptop.
- AWS recommends a single-AZ cluster for dev/test with auto-pause ([auto-pause: recommended layouts](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)).

## 4. pgvector on Aurora PostgreSQL

The `vector` extension version by engine minor, from [Extensions supported for Aurora PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html):

| Aurora PG | pgvector |
|---|---|
| 18.4, 18.6 | 0.8.2 |
| 18.3 | 0.8.1 |
| 17.10, 17.11 | 0.8.2 |
| 17.9 | 0.8.1 |
| 17.4 – 17.7 | 0.8.0 |
| 16.14, 16.15 | 0.8.2 |
| 16.13 | 0.8.1 |
| 16.8 – 16.11 | 0.8.0 |
| 16.6 | 0.7.4 |
| 16.3 | 0.7.0 |

What LangGraph's `PostgresStore` needs ([store source](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/store/postgres/base.py)):

- `CREATE EXTENSION vector`
- a `store_vectors` table with `embedding vector(dims)` or `halfvec(dims)`
- `ann_index_config.kind` of `hnsw` (`m`, `ef_construction`), `ivfflat` (`nlist`) or `flat`, built with `CREATE INDEX CONCURRENTLY`
- distance `l2`, `inner_product` or `cosine` (`<=>`)
- search ordered by distance, with a namespace-prefix filter (`store.prefix = %s OR store.prefix LIKE %s`) and JSONB equality filters (`value->%s = %s::jsonb`)

HNSW arrived in pgvector 0.5.0 ([Aurora Bedrock KB guide](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.VectorDB.html)) and `halfvec` in 0.7.0 ([pgvector CHANGELOG](https://github.com/pgvector/pgvector/blob/master/CHANGELOG.md)). Any Aurora PG 16.8+, 17.x or 18.x covers everything. 0.8.0 adds iterative index scans, which help filtered searches avoid "overfiltering" ([What's New, Apr 2025](https://aws.amazon.com/about-aws/whats-new/2025/04/pgvector-0-8-0-aurora-postgresql/)). That matters because each search filters to one customer's namespace (ADR 0001).

**Watch:** `CREATE EXTENSION vector` runs inside `store.setup()`. **Docs silent** in what we read on whether Aurora requires `rds_superuser` for it, so run `setup()` once as the master user.

## 5. What `langchain-aws` and `langgraph-checkpoint-aws` offer

- **`langchain-aws`** 1.10.2 (PyPI): Bedrock and SageMaker models, vector stores (MemoryDB, S3 Vectors, ElastiCache Valkey), Kendra and Bedrock KB retrievers, Neptune and AgentCore tools. **No checkpointers or stores, and nothing for Postgres or Aurora** ([langchain-aws README](https://github.com/langchain-ai/langchain-aws/blob/main/README.md); PyPI `requires_dist`). It doesn't depend on `langgraph-checkpoint-aws`.
- **`langgraph-checkpoint-aws`** 1.3.1 (Python ≥3.11, `langgraph>=1.0`, `langgraph-checkpoint>=3,<5`) ([README](https://github.com/langchain-ai/langchain-aws/blob/main/libs/langgraph-checkpoint-aws/README.md)):

| Class | Kind | Backed by | Search |
|---|---|---|---|
| `AgentCoreMemorySaver` | checkpointer | Bedrock AgentCore Memory | — |
| `AgentCoreMemoryStore` | store | AgentCore Memory | `store.search(query=…)` over AgentCore's memory records |
| `DynamoDBSaver` | checkpointer | DynamoDB, offloading large checkpoints to S3 | — |
| `DynamoDBStore` | store | DynamoDB | "optional semantic vector search via Amazon DynamoDB vector indexes" |
| `BedrockSessionSaver` / `AsyncBedrockSessionSaver` | checkpointer | Bedrock Session Management | — |
| `ValkeySaver`, `AgentCoreValkeySaver`, `ValkeyStore`, `ValkeyCache` (`[valkey]` extra) | checkpointer, store, cache | ElastiCache Valkey | `ValkeyStore` HNSW or flat vector search |

- No Postgres or Aurora class exists in either package.
- The Postgres checkpointer and store are `langgraph-checkpoint-postgres` 3.2.1 (`psycopg>=3.2`, `psycopg-pool>=3.2`, `langgraph-checkpoint>=4.3,<5`), which is compatible with `langgraph-checkpoint-aws`'s range.

**Relevance to scale-to-zero:**

- `DynamoDBSaver` and `DynamoDBStore` (on-demand) and AgentCore Memory are request-priced and have no "awake" state. They sidestep the pause and resume latency entirely, but they'd split the system of record across stores.
- ADR 0001 already names AgentCore Memory as the Phase 3 swap for memory, behind the Gateway target.
- **Docs not checked** for DynamoDB vector-index or AgentCore Memory pricing. That's out of scope here.

## Open points

- **Docs silent:**
  - whether a paused instance still bills its public IPv4 address
  - Lambda's idle-environment lifetime, which governs how long a pooled Lambda connection would block pausing
  - RDS Proxy with psycopg pipeline mode
  - privileges needed for `CREATE EXTENSION vector` on Aurora
  - whether IAM DB auth's extra memory raises the minimum ACU when awake
- **Design choice raised, not settled:** the 10-second worker poll (ADR 0006) prevents pausing whenever the worker runs.
