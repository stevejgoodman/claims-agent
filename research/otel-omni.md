# How does the agent's work reach OTel and Omni, and can the app read it?

Research for [issue #19](https://github.com/stevejgoodman/claims-agent/issues/19). Researched 2026-12-09 against AWS docs, the OpenTelemetry spec and GenAI semantic conventions, the ADOT Python source, DeepEval 4.3.1 (the version in `uv.lock`) and other primary sources. Every claim cites its source. **Unverified** marks anything no primary source confirms.

Constraints taken as given: ADR 0005 (`docs/adr/0005-steps-and-model-calls-are-otel-traces.md` on `phase2-backend-design`) says steps and model calls are OTel spans, and the app's DB keeps only each attempt's `trace_id`, start and end, rolled-up tokens and cost, and the security check's result. INTENT's "What the team needs to see" asks for a live step-by-step view and a lookups panel grouped by source file.

## Short answer

- **"CloudWatch Omni" is a real AWS product (GA September 2026).** It has a local mode in its IDE extension and a public API. "AWS Omni" in `docs/TECH-STACK.md` means Amazon CloudWatch Omni.
- **The agent emits spans with ADOT.** ADOT's LangChain instrumentation records the agent, model-call and tool spans with no code changes. The domain steps INTENT names (security check, context lookups with their source file, memory, refusals, payment held) need a few custom spans or attributes, which we write ourselves.
- **Local spans can be read by something other than the IDE extension, but not out of Omni itself.** In local mode the extension's collector writes traces to the project's `.omni/` folder, and its format is undocumented. For the app to read spans in Phase 2, we add our own second destination: an extra span processor on the ADOT provider, or our own OTel Collector or Jaeger in front. Omni's query API reads only CloudWatch data, which means cloud mode or Phase 3.
- **"Live" is limited by OTel itself.** Exporters see a span only when it ends, so a step shows up after it finishes. Omni's web UI shows a trace "within about five minutes".

## 1. What CloudWatch Omni is

- Amazon CloudWatch Omni is "an AI-driven observability solution" made generally available in September 2026. It runs in us-east-1, us-west-2 and eu-west-1 at launch, and in 8 more Regions since October. Agent developers "can install the free CloudWatch Omni extension for VS Code, Cursor, and Kiro to instrument, debug, and evaluate agents locally." ([What's New, Sep 2026](https://aws.amazon.com/about-aws/whats-new/2026/09/amazon-cloudwatch-omni-ai/); [What's New, Oct 2026](https://aws.amazon.com/about-aws/whats-new/2026/10/amazon-cloudwatch-omni-8-regions/))
- Omni is "an interface and set of workflows built on Amazon CloudWatch", and it "reads from the same CloudWatch data stores you use today". Telemetry from the CloudWatch agent, OTLP pipelines or SDKs needs no re-instrumentation. You reach it through a dedicated URL for your organization, outside the AWS console, by signing in to a **space**. ([CloudWatch Omni](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch-omni.html))
- For agents it provides traces, sessions, topology, evaluators (including DeepEval's, served through AgentCore Evaluations), datasets, experiments and agent cost. Two surfaces share one space: the **Omni web UI** for production and the **IDE extension** for development. ([Monitor AI agents](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-monitor-ai-agents.html))
- It is distinct from CloudWatch's older **generative AI observability** console pages and the **AgentCore Observability** views. Both of those read the same CloudWatch telemetry. (same page)
- **IDE extension modes** ([Develop with the IDE extension](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-develop-with-the-ide-extension.html)):
  - **Local mode** shows "Traces from the agent running on your machine, stored in your project folder". It needs model-provider credentials and **no AWS account connection**. "The extension starts a local collector to receive telemetry, sets the OpenTelemetry environment your agent needs, runs your start command" and "the collector writes traces to the `.omni` folder in your project". In local mode nothing leaves your machine.
  - **Cloud mode** shows traces from deployed agents, the same data as the web UI, and needs sign-in to a space.
  - **External server mode**: "The extension still runs the collector. It writes the OpenTelemetry settings your server needs to a file in your project. Load that file before you start the server."
  - The Marketplace listing (v1.4.0 by its image URL) adds that local data stays "in the project's `.omni/` folder" and that the extension has commands to include it in, or exclude it from, git. ([VS Marketplace](https://marketplace.visualstudio.com/items?itemName=AmazonWebServices.amazon-cloudwatch-omni))
  - Local mode carries no CloudWatch charges ([Omni pricing](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-understand-pricing.html)).
- **Public API**: a `cloudwatchomni` service exists in boto3, with `StartTelemetryQuerySession`, `StartTelemetryQuery`, `GetTelemetryQueryResults`, `CreateOneTimeDeepLinkCode` and more ([botocore CloudWatchOmni](https://docs.aws.amazon.com/botocore/latest/reference/services/cloudwatchomni.html); [StartTelemetryQuery](https://docs.aws.amazon.com/cloudwatch-omni/latest/APIReference/API_StartTelemetryQuery.html)).
  - Queries are SQL over `traces.default`, `logs.default` or `default`. "SQL is the same language wherever you write a query in Omni: in Explore, in an alert condition, and through the public API." The docs give a by-`traceId` example ([SQL query reference](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-sql-query-reference.html)).
  - The API reads CloudWatch data only. Nothing documents it reading the IDE's local `.omni` store.

## 2. How the claim agent's work becomes spans (Phase 2, local)

### 2.1 Instrumentation

- AWS documents LangGraph and LangChain on Python as **zero-code** with the ADOT distribution, `aws-opentelemetry-distro>=0.20.0`, recommended for `langchain >=0.3.21,<2`. LangChain 1.x fits that range. The other choice is the OpenInference instrumentor running on top of the distribution. ([Supported environments](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-supported-environments-languages-and-frameworks.html); [Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html)) The latest ADOT Python release is v0.24.0, from 2026-11-21 ([GitHub releases](https://github.com/aws-observability/aws-otel-python-instrumentation/releases)).
- Start the agent under `opentelemetry-instrument` with these settings ([Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html)):
  - `OTEL_PYTHON_DISTRO=aws_distro`, `OTEL_PYTHON_CONFIGURATOR=aws_configurator` and `AGENT_OBSERVABILITY_ENABLED=true`
  - `OTEL_RESOURCE_ATTRIBUTES=service.name=…,deployment.environment.name=…`
  - `AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true`. Without it, prompts, outputs and tool content are moved off spans into log events.
  - In local mode, the extension sets the OTel environment instead.
- **One tracer provider only.** "OpenTelemetry uses only the first provider registered, so do not create another tracer provider or exporter. Attach instrumentors, processors, and custom spans to the distribution's provider." (same page) This rule governs both DeepEval (section 3) and any extra local destination (section 4).

### 2.2 What ADOT records without code changes

From the ADOT LangChain instrumentation's [README](https://github.com/aws-observability/aws-otel-python-instrumentation/blob/main/aws-opentelemetry-distro/src/amazon/opentelemetry/distro/instrumentation/langchain/README.rst) and [callback_handler.py](https://github.com/aws-observability/aws-otel-python-instrumentation/blob/main/aws-opentelemetry-distro/src/amazon/opentelemetry/distro/instrumentation/langchain/callback_handler.py):

| INTENT item | ADOT span | Attributes |
|---|---|---|
| The claim run | `invoke_agent` span for each `StateGraph` run. Name it with `run_name`, or `metadata.agent_name` and `otel_agent_span`. | `gen_ai.operation.name=invoke_agent` |
| Each model call | `chat` span, kind **CLIENT** | `gen_ai.request.model`, `gen_ai.provider.name`, `gen_ai.usage.input_tokens`/`output_tokens` (from LangChain `usage_metadata`), messages, finish reasons, `gen_ai.tool.definitions` |
| Each tool call | `execute_tool {name}` span, kind INTERNAL | `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result` |
| Errors | `on_llm_error`, `on_chain_error` and `on_tool_error` set span status `ERROR` | |

Caveats, all from the same README or source:

- **"LangChain's asynchronous API, including `ainvoke` and `astream`, is currently not supported"** because of trace-context propagation. Our `src/agent/runner.py` calls the synchronous `graph.invoke`, so it is unaffected today.
- The README recommends `LANGFUSE_TRACING_ENABLED=false` if Langfuse is also used. `src/evals/experiment.py` currently passes a Langfuse `CallbackHandler`, so the two would duplicate.
- The callback handler has no `on_retriever_start`, so retriever spans are not produced. Our context tools are plain tools, so they appear as `execute_tool` spans anyway.
- The handler attaches each span as the current context (`context.attach(set_span_in_context(span))`). Code inside a tool can therefore probably add attributes to its `execute_tool` span with `trace.get_current_span()`. **Unverified** for tools LangGraph runs in worker threads.
- Sensitive content (messages, tool arguments and results) is on spans unless you redact it with `AWS_REDACT_SPAN_ATTRIBUTES`. Our claim and customer data would be in the traces.

### 2.3 What we must add ourselves

ADOT cannot know our domain. These spans and attributes are ours to write, on the distribution's provider, with `trace.get_tracer(...)`. The `gen_ai.operation.name` values below are well-known values in the [OTel GenAI attribute registry](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md). All of them have **Development** status, so they can still change. Retrieval is specified in [retrieval.md](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/retrieval.md), and tools in [execute-tool.md](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md).

| INTENT item | Suggested shape (design, not a decision) |
|---|---|
| Security check | A child span of the agent span, e.g. `claims.security_check`, with the result as an attribute. The app's DB also keeps the result (ADR 0005). |
| Context lookup with its source file | `retrieval` (`gen_ai.operation.name=retrieval`) or the existing `execute_tool` span. Add our own attributes, e.g. `claims.context.file` and `claims.context.source` (the file's data-governance source), and the section. The lookups panel groups on these. |
| Memory search and save | The well-known values `search_memory` and `create_memory`/`upsert_memory`, with `gen_ai.memory.store.id`. The registry says `gen_ai.memory.query.text` and `gen_ai.memory.records` "SHOULD NOT" be captured by default. Add the customer namespace as our own attribute. |
| Refusal with its source | A span event, or an attribute such as `claims.refusal.source` on the step that refused, so the UI can make it stand out. |
| "Payment held" | A span event or attribute on the payout tool span. |
| Failed attempt | Span status `ERROR` plus an exception event, following the OTel convention. |

### 2.4 Tokens and cost

- Omni's **Agent cost** prices a model call only when its span is kind `CLIENT`, has `gen_ai.operation.name` set to `chat` (or similar), has token counts, and has `gen_ai.request.model` or `gen_ai.response.model` naming **"a model hosted on Amazon Bedrock"**. "A model with no list price has no estimate", and it shows `—` / `No estimate`, never $0. The cost is written onto the span at ingestion into CloudWatch. ([Agent cost](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-agent-cost.html)) Agent cost is a preview feature as of December 2026 ([What's New, Dec 2026](https://aws.amazon.com/about-aws/whats-new/2026/12/cloudwatch-omni-agent-observability-v2/)).
- So our **OpenRouter** calls (`ChatOpenAI` with an OpenRouter `base_url` in `src/agent/agent_factory.py`) will carry tokens but **no Omni cost estimate**. OpenRouter itself returns `usage.cost` on every response, with "Full usage details ... always included automatically" ([OpenRouter usage accounting](https://openrouter.ai/docs/use-cases/usage-accounting)). If we want cost on spans, or in the attempt roll-up, we copy that value ourselves, e.g. as a custom attribute on the model span. **Unverified**: whether `ChatOpenAI` exposes OpenRouter's `usage.cost` in `response_metadata`.
- **Double-count risk with Bedrock**: Omni prices each qualifying CLIENT span on its own, and "when two instrumentation libraries each record the same call as such a span, the call is counted twice" ([Agent cost](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-agent-cost.html)). Both ADOT's LangChain `chat` span (CLIENT) and ADOT's botocore Bedrock span may be CLIENT for the same `ChatBedrockConverse` call. **Unverified** whether ADOT suppresses the nested one. Check before relying on Omni's cost for Bedrock.
- Whatever Omni shows, ADR 0005 has the harness compute the attempt's roll-up itself, so the app never depends on the Omni estimate.

## 3. DeepEval's tracing beside ADOT

Read from the installed **deepeval 4.3.1** source (`.venv/.../deepeval/tracing/`) and [DeepEval docs](https://deepeval.com/docs/evaluation-llm-tracing):

- `@observe`, `update_current_trace` and the LangChain `CallbackHandler` (`deepeval.integrations.langchain`) are **DeepEval's own tracing**, not OTel spans. `tracing/tracing.py` builds traces in DeepEval's `trace_manager`. The LangChain handler is a `BaseCallbackHandler` that writes to `trace_manager` ([LangGraph integration](https://deepeval.com/integrations/frameworks/langgraph)).
  - It therefore **cannot double-instrument OTel**: it produces no OTel spans, and ADOT's LangChain callback and DeepEval's callback each receive the same LangChain events independently.
  - The cost is that one run is traced twice in two systems, the OTel trace and the DeepEval trace. That is extra work, not duplicate spans in Omni.
  - Tracing "works locally with no account". Traces go to Confident AI only after `deepeval login` (same docs page).
- DeepEval 4.3.1 also has an **OTel path**: `deepeval.integrations.openinference.instrument_openinference(...)`. It reuses the active global `TracerProvider` and adds a `ContextAwareSpanProcessor` to it rather than creating a second provider (source: `integrations/openinference/otel.py`). Inside an `@observe` or evaluation context, spans go to DeepEval's `trace_manager`. Outside it they go by OTLP to **Confident AI's** endpoint (`tracing/otel/context_aware_processor.py`).
  - With ADOT plus the OpenInference LangChain instrumentor, one set of OTel spans could feed both Omni and DeepEval's evaluations.
  - **Unverified**: how this behaves with no Confident API key, and whether ordinary agent runs would then try to export to Confident AI. That would be an egress of claim data to check before use.
- DeepEval's current `main` moves to a `confident-trace` OTel engine that joins the global provider ([deepeval/tracing/otel/setup.py](https://github.com/confident-ai/deepeval/blob/main/deepeval/tracing/otel/setup.py)). That is not in 4.3.1. Note it for when we upgrade.
- Omni can also run DeepEval's open-source evaluators itself, through AgentCore Evaluations ([Monitor AI agents](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-monitor-ai-agents.html)). That is a separate path from the DeepEval package.

**Non-double-instrumenting setup the sources support:**
- ADOT alone owns the OTel provider and exports.
- DeepEval traces only inside evaluations, through `@observe` and its own callback, which are not OTel. Alternatively, DeepEval reads ADOT's spans through `instrument_openinference`, which adds a processor to the same provider.
- Either way, Langfuse is off, as ADOT's README recommends.

## 4. Can anything other than the Omni IDE extension read local spans?

**From the extension's store: not in any documented way.** The `.omni/` folder's file format, layout and the local collector's port are not documented ([IDE extension docs](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-develop-with-the-ide-extension.html); [Marketplace](https://marketplace.visualstudio.com/items?itemName=AmazonWebServices.amazon-cloudwatch-omni)). Parsing it would mean depending on an undocumented, unversioned extension internal. **Unverified/unknown.**

**From our own second destination: yes.** Four standard ways, all compatible with the "one provider" rule:

1. **An extra span processor on ADOT's provider.** A `TracerProvider` can have multiple span processors, "invoked in the same order as they were registered" ([OTel trace SDK spec](https://opentelemetry.io/docs/specs/otel/trace/sdk/)). AWS says to attach processors to the distribution's provider ([Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html)). A `SimpleSpanProcessor` with our own exporter could POST finished spans to the app, which would fit ADR 0006's outbound-only worker, or write them to a local store.
2. **Our own OTel Collector in front.** The agent exports to our collector. The collector fans out to the Omni extension's collector, or later to CloudWatch, and to the contrib **file exporter**. That exporter writes "newline-delimited OTLP JSON" with rotation, and its trace support is **alpha** ([fileexporter README](https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/main/exporter/fileexporter/README.md)). The app would have to parse and index that file itself.
3. **Jaeger as a local trace store with a query API.** Jaeger takes OTLP on 4317/4318 and has a **stable** query API: gRPC `api_v3` on 16685 and HTTP JSON `/api/v3/*` on 16686 ([Jaeger APIs](https://www.jaegertracing.io/docs/latest/architecture/apis/)). The app could fetch a trace by `trace_id`. This needs a collector or second processor to also feed Omni, since the SDK has one OTLP endpoint.
4. **Query CloudWatch (cloud mode or Phase 3 only).** Use Omni's `StartTelemetryQuery` SQL on `traces.default` by `traceId`, CloudWatch Logs Insights on the `aws/spans` log group (or the log group set with `x-aws-log-group`), or X-Ray `StartTraceRetrieval`/`ListRetrievedTraces` with `TraceFormat='OTEL'` ([list_retrieved_traces](https://docs.aws.amazon.com/botocore/latest/reference/services/xray/client/list_retrieved_traces.html); [Sending spans to your own log group](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search-custom-log-group.html)).
   - **Unverified**: how an Omni query session is scoped to a space. `StartTelemetryQuerySession` takes only a name ([start_telemetry_query_session](https://docs.aws.amazon.com/botocore/latest/reference/services/cloudwatchomni/client/start_telemetry_query_session.html)).

**The "live" limit applies to every option.** `OnEnd` "is called after a span is ended", and the batching processor's default delay is 5000 ms ([OTel trace SDK spec](https://opentelemetry.io/docs/specs/otel/trace/sdk/)). Exporters, files, Jaeger and CloudWatch therefore only ever see **finished** steps.
- The agent span of an in-progress claim is not visible until the claim ends.
- `OnStart` does fire on span start, so a custom processor could push a "step started" signal.
- Through CloudWatch, Omni says a trace appears "within about five minutes". Transaction Search indexes 1% of spans for the trace list by default, though all spans are stored ([Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html)).

**Does the app have to link out instead?** Linking out works only to the **Omni web UI**, which shows cloud data only, i.e. Phase 3 or Phase 2 in cloud mode. Local-mode traces exist only in the developer's IDE, so a handler's browser has nothing to link to in Phase 2 local mode.
- Handlers would need Omni access through the space's SSO. `CreateOneTimeDeepLinkCode` gives a single-use URL that "is exchanged for an authenticated, domain-scoped session" ([create_one_time_deep_link_code](https://docs.aws.amazon.com/botocore/latest/reference/services/cloudwatchomni/client/create_one_time_deep_link_code.html)).
- **Unverified**: the URL format for opening one specific trace, and whose identity a deep-link session carries.

## 5. Where AgentCore Gateway Policy LOG_ONLY would-deny decisions show

- **Engine vs policy mode.** Engine-level `LOG_ONLY` (`policyEngineConfiguration.mode`) means the gateway enforces nothing. Policy-level `enforcementMode=LOG_ONLY` shadow-tests one policy inside an enforcing engine. ([Test a policy in LOG_ONLY mode](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-test-a-policy.html))
- **Traces**: "When you enable tracing on your gateway, policy evaluation spans include `LOG_ONLY` match information", viewable "in the AgentCore Observability console" (same page). Policy spans are in the CloudWatch **`aws/spans`** log group. The `AuthorizeAction` span carries ([Policy observability data](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-policy-metrics.html)):
  - `aws.agentcore.policy.authorization_decision` (`ALLOW`/`DENY`)
  - `…authorization_reason`
  - `…determining_policies`
  - `…mismatched_policies`
  - `aws.agentcore.gateway.policy.mode` (`LOG_ONLY`/`ENFORCE`)
- **Metrics** (`AWS/Bedrock-AgentCore` namespace): `AllowDecisions`, `DenyDecisions`, `LogOnlyMatches`, `LogOnlyDecisionFlips` ("would change the authorization decision when the policy is promoted") and `LogOnlyEvalIncomplete`, with dimensions `Mode`, `PolicyEnforcementMode`, `ToolName` and `Policy` (same page).
- **Not in Gateway application logs**: "Gateway application logs don't include policy authorization decisions." ([Gateway observability data](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-gateway-metrics.html))
- **Omni reads the same spans** as `traces.default` (AWS ML Blog, secondary: [Okta XAA part 2](https://aws.amazon.com/blogs/machine-learning/govern-ai-agent-access-with-okta-cross-app-access-and-amazon-bedrock-agentcore-part-2/)). Span names there include `AgentCore.Policy.AuthorizeAction` and `AgentCore.Gateway.InvokeTool`.
- **Phase 2 consequence:** the Gateway runs in AWS, so its decisions are in **CloudWatch, not in the IDE's local `.omni` store**, even while the agent runs locally. Seeing them needs Transaction Search, or the trace destination set to CloudWatch Logs, plus Gateway tracing enabled ([Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html)).
- **Unverified**: whether the Gateway continues a caller's W3C `traceparent`. If it did, the local agent span and the Gateway's policy span would share one trace ID. AgentCore documents the `X-Amzn-Trace-Id` header ([X-Ray + AgentCore](https://docs.aws.amazon.com/xray/latest/devguide/xray-services-agentcore.html)), and a blog shows `traceparent` on Runtime invocations ([AgentCore Observability blog](https://aws.amazon.com/blogs/machine-learning/build-trustworthy-ai-agents-with-amazon-bedrock-agentcore-observability/)). Neither is shown for Gateway MCP calls.

## 6. What carries to Phase 3 (remote CloudWatch and Omni)

- **Unchanged**: the ADOT instrumentation, our custom spans and attributes, `service.name`, and the DeepEval setup. Omni needs "no re-instrumentation" ([CloudWatch Omni](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/cloudwatch-omni.html)).
- **Changes**: the export destination. The agent exports OTLP directly to the X-Ray OTLP traces endpoint, signed with the compute role, which needs `AWSXrayWriteOnlyAccess`.
  - Either enable Transaction Search, with spans in `aws/spans`, or send `x-aws-log-group`/`x-aws-log-stream` headers to use our own log group.
  - Set `deployment.environment.name` per stage. Omni "does not infer a stage" without it.
  - Sources: [Send AI agent telemetry](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/omni-send-ai-agent-telemetry.html); [Transaction Search](https://docs.aws.amazon.com/xray/latest/devguide/xray-transactionsearch.html).
- **Becomes possible**: Omni web UI links for handlers; app-side queries by `trace_id` through Omni SQL, Logs Insights or X-Ray; cost estimates for Bedrock models; Gateway policy spans in the same store as agent spans.
- **Cost**: Omni's pricing example uses $0.35/GB for spans ([Omni pricing](https://aws.amazon.com/cloudwatch/omni/pricing/)).
- **Not carried**: anything stored in a Phase 2 local `.omni` folder or local store.

## 7. Unverified or unknown

- The `.omni/` folder's format and the local collector's port. Neither is documented.
- Whether the IDE extension's local collector works with a non-server **worker** that polls the app (ADR 0006). External server mode writes an env file and runs the collector, but the extension's flow expects a start command and port.
- Whether ADOT double-records Bedrock calls (LangChain CLIENT span plus botocore CLIENT span), which would double Omni's cost.
- Whether `ChatOpenAI` surfaces OpenRouter's `usage.cost`.
- How DeepEval 4.3.1's OpenInference processor behaves without a Confident API key.
- Whether ADOT's tool span is current inside tools LangGraph runs in threads.
- How Omni query sessions are scoped to a space; the per-trace deep-link URL format; which identity a deep link carries.
- Whether AgentCore Gateway continues a caller's `traceparent`.
- Omni's exact ingestion-to-visible latency beyond the documented "within about five minutes".

## Options for the handler pages

No decision here; that belongs to the human. All three keep ADR 0005's split: the DB holds roll-ups and the security result, and steps live in traces.

### A. Read spans from a local store the app can query

The worker adds a second destination: an extra span processor, our own collector with the file exporter, or Jaeger. The app reads steps and lookups by the attempt's `trace_id`.

- **For**
  - Works in Phase 2 with no AWS account and no Omni space.
  - The handler stays in the app, behind the app's own sign-in (INTENT Rules).
  - The lookups panel can group on our own `claims.context.file` attribute.
  - A custom processor's `OnStart` can show "step started" for a near-live view.
- **Against**
  - An extra moving part: a store or service to run, or an app endpoint to ingest spans.
  - Steps are visible only when each span ends.
  - Jaeger's or the file's data is not Omni's, so two views of one trace.
  - The fileexporter is alpha.
  - In Phase 3 this store must be replaced, by querying CloudWatch or Omni, or kept running alongside.
  - If the worker POSTs spans to the app, that drifts toward "app-side records", which ADR 0005 rejected as a second source.

### B. Link out to Omni

The app shows the roll-ups and a link built from `trace_id`.

- **For**
  - No duplicate store; Omni's trace view, evaluators and cost come for free.
  - Matches ADR 0005's intent exactly.
- **Against**
  - Impossible for Phase 2 local mode: traces live only in the developer's IDE, and handlers can't open them.
  - In Phase 3 (or Phase 2 cloud mode), handlers need Omni SSO access, and a trace can take ~5 minutes to appear, so there is no live view.
  - Omni's UI is generic, so "refusals standing out" and "lookups grouped by file with that file's source" depend on how Omni renders our attributes. **Unverified** that it can group or highlight them.
  - The per-trace URL format is undocumented.

### C. App-side records (a small, purpose-built subset)

The harness or worker writes only what the two panels need to the app over the existing outbound API: e.g. a lookup list (file, section, source) per attempt, and a coarse step or status stream. Full spans still go to OTel and Omni.

- **For**
  - Live and simple: the app already receives outbound calls from the worker (ADR 0006).
  - Works the same in Phase 2 and Phase 3, behind the app's sign-in.
  - The lookups panel is a plain query.
- **Against**
  - This is partly the "steps table" that ADR 0005 rejected: two sources for overlapping facts, and the risk of drift between them.
  - It would need an amendment to ADR 0005, or a narrow carve-out (e.g. lookups only, not model calls).
  - More API surface on the app.

### Hybrids worth naming

- **A in Phase 2, then a CloudWatch/Omni query in Phase 3.** The app reads by `trace_id` from whichever store exists. The same reader interface sits behind both.
- **C for the lookups panel only, B for the step view in Phase 3.**
