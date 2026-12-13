# Behavior contract and lifecycle

A **capability** is an operation published by a robot adapter, such as `nod`. A **behavior** describes a task, the resources and inputs it needs, and how to decide whether it finished correctly. A **run** is one invocation. Each run gets a new handler and receipt unless an eligible request reuses an existing run.

Start with [adding a new behavior](adding-a-behavior.md) for a worked example. For the transport and resource names, see [adapter v1](adapter-v1.md).

## Reading a declaration

The [Behavior dataclass](../src/behavior_controllers/schema/behavior.py) defines the fields. A controller profile is a list of enabled behavior names. A resolved plan combines those declarations with adapter manifests. Run `uv run behaviors check lamp_noodle/laptop` with the service running to inspect the plan without opening controller sessions. The same declarations are available through `GET /api/v1/actions`. The JSON describes conditions by reason and omits Python implementation code.

| Fields | Contract |
|---|---|
| `name`, `description`, `version` | Unique catalog name, human-readable description and positive integer version |
| `handler` or `body` | Exactly one implementation, a handler class or a tree of child steps |
| `execution` | An `immediate` handler must return a result on its first poll. Use `finite` for tasks expected to finish and `ongoing` for work that usually runs until stopped. Compositions use one of these latter two types. Use a timeout to bound work. |
| `triggers` | Defaults to API, schedule and child invocation. Launch services have a dedicated trigger. |
| `dependencies` | Adapter schema checks, enabled peers, live producers and deployment checks |
| `arguments`, `result_schema`, `emits` | JSON Schema objects for input, final result and each named event payload. Arguments default to an empty object with no extra properties. Top-level argument defaults are copied into each run. |
| `configuration` | Handler constants, including thresholds and counts. Treat these as read-only. |
| `provides`, `ready_timeout_s` | Live output schema ID and bounded startup wait for a launch service |
| `resources`, `concurrency_policy`, `max_instances` | Resource arbitration, duplicate handling and per-name capacity |
| `setup`, `body`, `cleanup`, `recovery` | Child steps executed at different points in the lifecycle |
| `preconditions`, `invariants`, `postconditions` | Tuples of named read-only predicates, each receiving the current handler |
| `acquisition_timeout_s`, `timeout_s`, `cleanup_timeout_s`, `recovery_timeout_s` | Seconds on the monotonic clock. Admission, cleanup and recovery default to five seconds each. Work defaults to no deadline. |

The resolver checks operation and stream schema IDs and access, the existence of `declared` peers and the output of `ready` launch services. Custom checks such as `model` use evaluators passed to `resolve`. Every behavior must have a catalog declaration. The resolver follows calls to registered child-only behaviors even when omitted from the profile. Public behaviors and launch dependencies must appear in the profile. The resolver rejects missing children, invalid schemas and cycles in the child and readiness graph. A `ready` dependency also stays under observation during execution. Losing a required producer fails consumers with `dependency_failed`.

## One run from request to receipt

In the [dance lifecycle](adding-a-behavior.md#set-up-a-dance-before-playback), moving to neutral is a setup action. It has a child run ID and can be cancelled. Checking the resulting pose is a read-only precondition. Both happen in `PREPARING` before the SDK starts the music.

```mermaid
flowchart TD
    V[Validate arguments and prepare identity] --> A[Admit run and acquire reservations]
    A --> P[Run setup and check preconditions]
    P --> R[Execute handler or child tree]
    R <-->|Lend and return| S[Monitor while suspended]
    R --> F[Drain children, close handler, run cleanup]
    P -->|Setup or condition fails| F
    S -->|Failure or cancellation| F
    F --> Q{Postconditions hold?}
    Q -->|Yes| U[Release resources]
    Q -->|No| H{Recovery declared?}
    H -->|Yes| K[Run recovery and recheck]
    K -->|Restored| D[Record failure and degraded health]
    D --> U
    K -->|Unresolved| X[Require assistance]
    H -->|No| X
    X --> U
    U --> T[Terminal receipt]
    V -->|Invalid| T
    A -->|Rejected or timed out| T
```

A receipt has `run_id`, `parent_run_id`, `root_run_id`, `child_run_ids`, `robot_id`, `name`, `trigger`, `phase`, `status` and `events`. The controller retains 64 history entries per run, 128 recent child IDs per parent and 128 terminal receipts in memory across the whole controller. A parent holding a failed child's receipt preserves the cause even when that child ages out of history.

| Phase | What happens |
|---|---|
| `VALIDATING` | Validate the argument object. Call side-effect-free `prepare(arguments)` for business checks and a reuse key. |
| `ACQUIRING` | Enforce instance limits, wait or reject on conflicts, acquire claims or receive a child grant. Runs that never acquire have no cleanup. |
| `PREPARING` | Perform setup actions under reservation, then evaluate preconditions. |
| `RUNNING` | Check invariants, call `start()` once and `poll()` on each tick, or drive the child tree. Check invariants again before accepting a result. |
| `SUSPENDED` | A lender still gets ticks, can monitor its inputs and can fail. Its handler must stop using the transferred outputs. |
| `FINALIZING` | Stop outstanding children, close the handler, execute cleanup and verify postconditions on every acquired exit. |
| `RECOVERING` | Attempt the recovery step once when a postcondition fails, then test the same postconditions again. |
| `TERMINATED` | Claims have been released or a release failure recorded. Read the terminal outcome. |

Active receipts have `status: RUNNING` throughout admission, execution and cleanup. The phase says what is happening. A success has `status: SUCCESS`, `reason: completed` and a result dictionary. Return `{}` when there is no data. Returning `None` from a handler's poll keeps it active.

Cancel a root with `POST /api/v1/actions/cancel_run` and its `run_id`. A stop can return an active receipt while cleanup is underway. Poll `GET /api/v1/runs/{run_id}` until terminated. A clean stop produces `CANCELLED`. Shutdown, replacement and interruption have their own reasons. A second stop cannot interrupt finalization or recovery. Launch services stop with the profile.

### Failure and health

A failed receipt carries `category`, `failure_phase`, `reason`, `detail` and optionally `cause`. [FailureCategory](../src/behavior_controllers/schema/lifecycle.py) separates validation, resources, dependencies, preconditions, execution, invariants, postconditions, cleanup, recovery and timeouts. A handler can raise `BehaviorFailure("target_lost")` and the lifecycle supplies the category. An exit failure supersedes the earlier outcome and keeps it in the cause chain. A result schema error fails the task. Physical state verification is controlled separately by postconditions.

`GET /api/v1/state` exposes `ready`, `health` and `fault`. Ordinary task failures can leave the controller `READY`. Successful recovery preserves the failed task and records `recovered: true` with `DEGRADED` health. A launch or cleanup failure faults the controller. An unresolved postcondition, exit timeout or resource return failure requires assistance. Both `FAULTED` and `ASSISTANCE_REQUIRED` block new requests and timer delivery. Inspect the fault and the robot, resolve the underlying issue and restart the controller. Restarting by itself cannot establish a physical pose.

Deadlines are cooperative. The work budget starts at creation and includes admission and setup. Parent deadlines apply to descendants through cancellation. Finalization and recovery have their own budgets so that cancellation can still restore state. At exit timeout the controller stops descendants, closes outstanding handlers and records the fault. A blocking driver or Python hook cannot be forcibly interrupted by this loop. Keep callbacks short and use asynchronous handles or bounded workers.

## Resource ownership and concurrency

The adapter manifest determines reads and writes. The resolver reserves the union of all possible child claims, including conditional, cleanup and recovery paths. Writes dominate reads. This can hold an unused resource for the duration of a run. It also prevents a child from competing with its own parent. The resource endpoint shows root reservations. The receipt tree shows which children are active.

- Multiple reads can coexist. A write excludes other claims. A child can only use its parent's grant. Simultaneous sibling writes fail with `delegation_conflict`.
- The default conflict response is `resource_busy`. Set `ResourcePolicy(wait=True)` to wait up to the acquisition deadline.
- For peer loans declare both `lends_to` and `borrows_from`. Only active handler owners with no current children lend writes. An already borrowed resource cannot be lent again. The manager checks all conflicts first, then calls each lender with `lend(frozenset_of_resources, True)`. If any call fails it reverses those calls before changing ownership. The rollback hook must tolerate partial preparation. A failed rollback faults the controller.
- A borrower can receive multiple resources from multiple peers. Return callbacks use `False`. A lender whose run has ended receives no return. Track the outstanding set if separate borrowers can use different outputs.
- Interruption needs `interrupts` on the requester, `interruptible_by` on the owner and a strictly higher numeric priority. It cancels the owner and waits for release. Launch workers cannot be interrupted. A permitted loan takes precedence.
- The instance limit defaults to one. `reject` refuses duplicates, `reuse` shares an equivalent active root as identified by `prepare`, `replace` cancels an older root, and `queue` waits in arrival order. Set `max_instances` above one to admit more runs when their claims allow it. Child runs never adopt an unrelated run.

See [resource tests](../tests/test_resources.py) for loans, rollback, priority and delegation.
