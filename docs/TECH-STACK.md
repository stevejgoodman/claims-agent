**Development language 
Python 3.12.12 with UV as package manager. 
.env file for secrets 


** src/backend/
FastAPI with SQLAlchemy Core and psycopg. With DATABASE_URL in its environment it uses AWS Aurora Postgres as the `insureco_app` role, in schema `app`, otherwise SQLite, as in the tests. Running as a long-lived process, it keeps SQLAlchemy's own pool of at most 4 connections and waits up to two minutes for one. On Lambda it uses NullPool and has no pool. There is no RDS Proxy.
Aurora must scale to zero when not in use: Serverless v2, 0–2 ACU, auto-pause after 5 minutes, public over TLS (ADR 0009). Use the AWS skills to configure.

** src/agent/

Langchain 1.5.x use langchain langgraph skills to guide  best practices
DeepEvals python package is for agent evaluations.
one client to the backend, at CLAIMS_AGENT_API or localhost, and sends the agent's API key from CLAIMS_AGENT_API_KEY with every request, read as each request is sent. 

LangGraph checkpointing and long-term memory use AGENT_DATABASE_URL (role `insureco_agent`, schema `agent`) through `langgraph-checkpoint-postgres` (PostgresSaver and PostgresStore with pgvector) when it is set, and otherwise SQLite (`langgraph-checkpoint-sqlite` with `sqlite-vec`). langchain-aws has no Postgres saver or store. The worker's psycopg pool has `min_size=0` and `max_size=4`. Memory embeds with OpenAI `text-embedding-3-small`, at 1536 dimensions.

For debugging and observabiliy, AWS Omni available locally for Phase 2. when in Phase 3 will switch to AWS Cloudwatch and Omni remote.
