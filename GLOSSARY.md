# Glossary

**Policy**: A customer's travel insurance contract: its plan, add-ons, trip and travelers. Always means the insurance contract, never access rules.

**Gateway policy**: The rules the Gateway applies to every tool call the claim agent makes, such as refusing a payment over the approval limit. Not to be confused with a Policy.

**Claim agent**: The model-driven worker that works one claim from a clean start and reports back in a line.

**Context layer**: Data governance's read-only business knowledge (the policy wording, the claims manual, plans, claim rules, reference data, field meanings and defined terms). Every answer names the file it came from, with that file's system, owner and review date.

**Memory**: The agent's own notes on one customer: past claims and the decisions on them, never the story or the documents. Used only for that customer's claims.

**Calculation**: The payout worked out for an approval under InsureCo's payout rules, line by line, kept against the attempt that made it. An approval's payout is always a Calculation's result, never a figure typed by the claim agent.

**Decision**: The approval, decline or referral recorded on a claim, meeting claims manual section 14. Recording a Decision does not pay anything.

**Payment**: Money paid on an approved claim, a separate act from the Decision. Each approved claim has exactly one Payment. It starts **pending**, then becomes **paid**, or **held** when it is over the approval limit. A held Payment waits for a handler's sign-off, and the sign-off pays it. A Payment is never paid twice.

**Approval limit**: The largest payout that can be paid without a handler's sign-off. It is a setting that handlers change, $1,000 to start with.

**Refusal**: A tool call turned down for breaking an access rule, by the Gateway policy or by the app. A Payment held over the approval limit is not a refusal; it is the expected path for a large approval.

**Handler**: One of InsureCo's claims staff, signed in with their own email and password. Any handler can start a dispatch or an evaluation. Only a handler who **can sign off over the limit** can sign off a held Payment or change a setting; anyone else is told what they can't do and why. The agent never acts as a handler.

**Agent key**: The secret the agent presents to InsureCo's app to identify itself as the agent. It grants only what the agent may do and never stands in for a Handler.

**Attempt**: One run of a claim agent at deciding one claim, from a clean start. An attempt is **open** while a dispatch or evaluation is working it; the agent may read or act on a claim only while it has an open attempt. An attempt ends only as **decided** or **failed**: one interrupted by a crash, a stop or lasting rate limits stays **unclosed** and is resumed as the same attempt.

**Step**: One thing a claim agent did in an attempt, as a handler sees it on the claim: the security check, a tool call, a lookup in the context layer, a search of or save to the memory, a refusal, a Payment held, or the attempt failing. A resumed attempt carries on its steps and never repeats one. Model calls and their tokens are not steps.

**Labeled set**: A fixed group of claims with our handlers' decisions on them, used only to score the agent. There are three: **set A** (for developing the agent), **set B** (the held-out set, which only scores changes and is never read by anything in the agent) and the **security set** (the prompt-injection claim). Each of sets A and B has a **tiny** subset. Handlers' decisions on a labeled set are never shown to the claim agent.

**Queue**: The claims waiting to be decided, which are set A's claims. A claim's **place** in the queue is one of: waiting, in progress, waiting for sign-off, decided, or left for a handler. A referral is decided. **Left for a handler** means only that the agent failed on the claim twice.
_Avoid_: status (for a claim's place)

**Run**: One dispatch or one evaluation. A run is **requested** when a handler starts it, **running** once the agent worker takes it, and ends **finished** or **stopped**. Only one run is requested or running at a time.

**Dispatch**: A run that works the queue's waiting and in-progress claims, oldest submitted first, chosen when the dispatch is started. Working one named claim on its own is not a dispatch.

**Evaluation**: A run that works evaluation copies of a labeled set, whole or its tiny subset, and is scored against our handlers' decisions when it finishes.

**Agent worker**: The local process that takes requested runs from the app and works them with claim agents. There is no way to stop a run except stopping the worker; a stopped run is never resumed, but the next dispatch carries on its unclosed attempts.

**Route**: The way the claim agent's tool calls and Payments reach the app and the context layer: **through the Gateway**, where the Gateway policy sees every call, or **direct**. The route is fixed for each agent worker, and every run the worker takes uses it. A run records the route it took.

**Evaluation copy**: A copy of a labeled-set claim worked by an evaluation. It never shows in the queue, nobody can sign it off, and its claim history holds only the customer's seeded earlier claims.
