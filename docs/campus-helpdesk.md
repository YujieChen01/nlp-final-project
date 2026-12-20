# Campus IT helpdesk use case

## Workflow and need

The intended users are students and staff filing IT incidents and service desk staff following up. As general background only, we consulted a public help page describing a campus service desk workflow: a user describes an issue, selects a priority, service category and type, then checks ticket status and details in a ticket list and adds feedback. The underlying Online Service Desk is described there as intranet-only; we had no access to the service, its API, or its backend design, and we copied no server-side mechanism from it. The page does not document lookup by a caller-supplied request ID; our `lookup_ticket` tool is a research mechanism for verifying uncertain writes. The prototype keeps only one generic structure from that description: a ticket is created with a category and priority, and a submitted ticket can be viewed again. It does not implement the published status lifecycle, feedback or confirmation steps, attachments, or campus authentication, and it is not connected to any live service desk. [Public help page (background only)](https://itso.cuhk.edu.cn/en/page/18)

Consider a teaching lab that loses Wi-Fi shortly before class. A student asks an intake assistant to file one urgent network ticket. The ticket service saves it, but the client times out before it receives the ticket number. The student needs a trustworthy receipt. An extra ticket could duplicate triage and split the incident history. An assistant that gives up after a timeout could leave the student uncertain or leave an uncommitted request missing. These are consequences the prototype tests in controlled scenarios.

The current portal already provides a manual intake path. The prototype demonstrates a natural-language intake channel with dependable submission and lookup. The public workflow informed the design. The prototype stores synthetic tickets in a local SQLite database and has no connection to the campus service desk. The project measures recovery and write side effects. It does not measure campus incident frequency, staff time savings, or deployment adoption.

## Submission contract

1. The client assigns a request ID before attempting a write and preserves it across retries of the same operation. The local CLI accepts this ID explicitly. A service integration would generate and retain it in the intake client.
2. The model can look up an explicit request ID, ask for more detail or propose ticket fields. The CLI shows a validated draft with the customer, category, priority and title. No committed ticket exists until the user explicitly confirms that preview. The user can also cancel the draft.
3. Confirmation refers to an immutable preview. A unique account-and-request constraint makes insertion and deduplication part of the same SQLite transaction. Repeating confirmation returns the original ticket. Conflicting content produces an error, and independent requests can use different IDs even when they have identical descriptions.
4. Approval records a durable submission, then tries the write once. During a temporary failure, the app shows the pending job. The one-shot `work` command retries eligible jobs with the same ID. An expired worker lease can be picked up by a new process. The tool can return the original receipt even when a read view is temporarily stale. The app exposes `unconfirmed` when the retry budget ends without a receipt.

This design follows a documented API pattern for preserving a caller-provided identifier and an atomic mutation. Jira Service Management offers a public example of an API for requests. Atlassian's client guidance distinguishes temporary throttling and recommends retrying idempotent operations. These sources describe general integration patterns. [AWS Builders' Library](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) · [Jira Service Management request API](https://developer.atlassian.com/cloud/jira/service-desk/rest/api-group-request/) · [Atlassian rate limiting](https://developer.atlassian.com/cloud/jira/platform/rate-limiting/)

## Reproduce the Wi-Fi example

Run this command from the project directory. It replays the same saved model proposal twice without calling an API. The first run creates two tickets after a lost response and stale lookup. The second run returns the original ticket. Both write to disposable SQLite databases and the scorer checks persisted rows.

```sh
python3 -m evaluation.deployment --demo
```

A live local demonstration uses a configured SiliconFlow key and synthetic inputs. Use a new database path for an independent demonstration. Inspect the printed draft and pass its review token to `confirm`. Repeat `confirm` to check that it returns the same ticket. The `lookup` command reads the local database without a model call.

```sh
python3 -m agent.helpdesk --database runs/wifi-demo.sqlite3 --account synthetic-student \
  ask --request-id wifi-demo-001 \
  "Please create one high-priority network ticket for synthetic-student. Use the exact title 'Teaching lab Wi-Fi unavailable'."
python3 -m agent.helpdesk --database runs/wifi-demo.sqlite3 --account synthetic-student \
  confirm wifi-demo-001 --review-token '<token from the preview>'
python3 -m agent.helpdesk --database runs/wifi-demo.sqlite3 --account synthetic-student status wifi-demo-001
python3 -m agent.helpdesk --database runs/wifi-demo.sqlite3 --account synthetic-student lookup wifi-demo-001
```

A real integration would derive the account from authenticated campus identity and enforce the idempotency key where the underlying ticket is committed. An independent local deduplication table cannot make a remote ticket API atomic when that API offers no equivalent contract. The local account flag is a prototype namespace selector.

## Evidence

The [main model study](../evidence/summary.md) and [paired mechanism tests](../evidence/supplement/summary.md) establish why verification is useful and where stale reads defeat it. The [SQLite-backed experiment](../evidence/deployment/summary.md) crosses the backend guarantee with the timeout policy. Same-ID retry with idempotency recovered 112 of 128 cases with zero duplicate writes. All four backend-policy combinations failed to complete under persistent throttling. The [live prototype smoke checks](../evidence/campus-prototype-smoke.json) separately record example model intake and same-ID request reuse across local processes.

The [bilingual intake study](../evidence/intake/summary.md) tracks a different failure. A valid write can still be unwanted. Its offline demo, `python3 -m evaluation.intake --demo`, shows a recorded model proposal that creates an unwanted ticket under automatic execution. The same proposal becomes a draft and creates no ticket under review. The simulated reviewer uses expected outcomes. Actual users may approve a bad draft.

The [timed submission study](../evidence/submission/summary.md) separates a short synchronous request from a longer submission window and confirms that only the durable variant recovers after process exit. Run `python3 -m evaluation.submission --demo` to see the pending state under a simulated six-second rate limit and the same ticket receipt after a simulated lost worker. [Separate real local process restart check](../evidence/submission-process-smoke.json)
