**Development language 
Python 3.12.12 with UV as package manager. 
.env file for secrets 


** src/backend/
FastAPI with SQLAlchemy Core. With DATABASE_URL in its environment it uses AWS Aurora Postgres database through a session pooler, with at most 4 connections, waiting up to two minutes for one; otherwise SQLite, as in the tests. 
Aurora must scale to zero when not in use. Use the AWS skills to configure.

** src/agent/

Langchain 1.5.x use langchain langgraph skills to guide  best practices
DeepEvals python package is for agent evaluations.
one client to the backend, at CLAIMS_AGENT_API or localhost, and sends the agent's API key from CLAIMS_AGENT_API_KEY with every request, read as each request is sent. 

Langgraph Checkpointing and Long Term Memory will use DATABASE_URL if populated (will require langchain-aws package) or SQLite if not.

For debugging and observabiliy, AWS Omni available locally for Phase 2. when in Phase 3 will switch to AWS Cloudwatch and Omni remote.
