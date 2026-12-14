# Behavior contract and lifecycle

A **capability** is an operation published by a robot adapter, such as `nod`. A **behavior** describes a task, the resources and inputs it needs, and how to decide whether it finished correctly. A **run** is one invocation. Each run gets a new handler and receipt unless an eligible request reuses an existing run.

For a first walkthrough, see [The lifecycle of a behavior](lifecycle.md). To implement one, see [Adding a new behavior](adding-a-behavior.md). For the transport and resource names, see [adapter v1](adapter-v1.md).

## Reading a declaration

The [Behavior dataclass](../src/behavior_controllers/schema/behavior.py) defines the fields. A controller profile selects behaviors and optionally permits [resource loans](#resource-ownership-and-concurrency). A resolved plan combines those declarations with adapter manifests. Run `uv run behaviors check lamp_noodle/laptop` with the service running to inspect the plan without opening controller sessions. The same declarations are available through `GET /api/v1/actions`. The JSON describes conditions by reason and omits Python implementation code.

| Fields | Contract |
|---|---|
| `name`, `description` | Unique catalog name and human-readable description |
| `execution` | The default is `finite`. An `immediate` behavior must return a result on its first poll. Use `finite` for tasks expected to finish and `ongoing` for work that usually runs until stopped. |
| `handler` or `composition` | Choose one implementation. A handler class implements custom logic. A composition runs a tree of child steps during `RUNNING`. Immediate behaviors require a handler. |
| `triggers` | Defaults to `(EXPLICIT,)` for direct starts from Studio or another API client. Child calls and events require opt-in. Launch services use `(LAUNCH,)` alone. |
| `dependencies` | Adapter schema checks, live producers and deployment checks |
| `arguments`, `result_schema`, `emits` | JSON Schema objects for input, final result and each named event payload. Arguments default to an empty object with no extra properties. Top-level argument defaults are copied into each run. |
| `listens` | Event selectors that deliver to an active ongoing handler through `ctx.observations()` |
| `delegates` | Allowlist of behaviors a launch service can request as independent roots through `ctx.request()` |
| `configuration` | Handler constants, including thresholds and counts. Treat these as read-only. |
| `provides`, `ready_timeout_s` | Live output schema ID and bounded startup wait for a launch service |
| `resources`, `concurrency_policy`, `max_instances` | Resource arbitration, duplicate handling and per-name capacity |
| `setup`, `cleanup`, `recovery` | Optional child steps available with either implementation |
| `preconditions`, `invariants`, `postconditions` | Tuples of named read-only predicates, each receiving the current handler |
| `acquisition_timeout_s`, `timeout_s`, `cleanup_timeout_s`, `recovery_timeout_s` | Seconds on the monotonic clock. Admission, cleanup and recovery default to five seconds each. Work defaults to no deadline. |

The resolver checks operation and stream schema IDs and access, along with the output of `ready` launch services. Custom checks such as `model` use evaluators passed to `resolve`. Every behavior must have a catalog declaration. The resolver follows calls to registered child-only behaviors even when omitted from the profile. Public behaviors and launch dependencies must appear in the profile. The resolver rejects missing children, invalid schemas and cycles in the child and readiness graph. Consumers check the producer's `ready()` on each work tick, including admission and suspension, and when reading `ctx.output()`. A missing, stopped or unready producer or a readiness exception fails the consumer with `dependency_failed`. Keep readiness checks fast and side-effect free. The controller can accept new consumers after readiness returns if the producer is still running and the controller is healthy.

## One run from request to receipt

Each precondition runs once at its declared time, in declaration order within that phase. The first failure stops the run. By default the controller checks preconditions in `VALIDATING`, after `prepare()` and before reuse, replacement, interruption or resource acquisition. A rejected request leaves existing owners alone.

Set `after_setup=True` on a precondition to check it in `PREPARING`, with resources held. In the [dance lifecycle](adding-a-behavior.md#set-up-a-dance-before-playback), moving to neutral is a cancellable setup action. The dance then verifies the resulting pose, even if the lamp was already neutral and skipped the move. A failed check here goes through finalization.

```mermaid
flowchart TD
    V[Validate arguments, prepare identity and check default preconditions] --> A[Admit run and acquire reservations]
    A --> P[Run setup and check after_setup preconditions]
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
| `VALIDATING` | Validate arguments, call side-effect-free `prepare(arguments)` for observations and a reuse key, then evaluate default preconditions. |
| `ACQUIRING` | Enforce instance limits, wait or reject on conflicts, acquire claims or receive a child grant. Runs that never acquire have no cleanup. |
| `PREPARING` | Perform setup actions under reservation, then evaluate only preconditions marked `after_setup=True`. |
| `RUNNING` | Check invariants, call `start()` once and `poll()` on each tick, or drive the child tree. Check invariants again before accepting a result. |
| `SUSPENDED` | A lender still gets ticks, can monitor its inputs and can fail. Its handler must stop using the transferred outputs. |
| `FINALIZING` | Stop outstanding children, close the handler, execute cleanup and verify postconditions on every acquired exit. |
| `RECOVERING` | Attempt the recovery step once when a postcondition fails, then test the same postconditions again. |
| `TERMINATED` | Claims have been released or a release failure recorded. Read the terminal outcome. |

Active receipts have `status: RUNNING` throughout admission, execution and cleanup. The phase says what is happening. A success has `status: SUCCESS`, `reason: completed` and a result dictionary. Return `{}` when there is no data. Returning `None` from a handler's poll keeps it active.

Cancel a root with `POST /api/v1/actions/cancel_run` and its `run_id`. A stop can return an active receipt while cleanup is underway. Poll `GET /api/v1/runs/{run_id}` until terminated. A clean stop produces `CANCELLED`. Shutdown, replacement and interruption have their own reasons. A second stop cannot interrupt finalization or recovery. Launch services stop with the profile.

### Failure and health

A failed receipt carries `category`, `failure_phase`, `reason`, `detail` and optionally `cause`. [FailureCategory](../src/behavior_controllers/schema/lifecycle.py) separates validation, resources, dependencies, preconditions, execution, invariants, postconditions, cleanup, recovery and timeouts. A handler can raise `BehaviorFailure("target_lost")` and the lifecycle supplies the category. An exit failure supersedes the earlier outcome and keeps it in the cause chain. A result schema error fails the task. Physical state verification is controlled separately by postconditions.

`GET /api/v1/state` exposes `ready`, `health` and `fault`. Ordinary task failures can leave the controller `READY`. Successful recovery preserves the failed task and records `recovered: true` with `DEGRADED` health. A launch or cleanup failure faults the controller. An unresolved postcondition, exit timeout or resource return failure requires assistance. Both `FAULTED` and `ASSISTANCE_REQUIRED` block new requests and event delivery. Inspect the fault and the robot, resolve the underlying issue and restart the controller. Restarting by itself cannot establish a physical pose.

Deadlines are cooperative. The work budget starts at creation and includes admission and setup. Parent deadlines apply to descendants through cancellation. Finalization and recovery have their own budgets so that cancellation can still restore state. At exit timeout the controller stops descendants, closes outstanding handlers and records the fault. A blocking driver or Python hook cannot be forcibly interrupted by this loop. Keep callbacks short and use asynchronous handles or bounded workers.

## Resource ownership and concurrency

Use the controller profile to authorize each loan once. This subset of the [laptop profile](../profiles/lamp_noodle/laptop.yaml) allows a nod during tracking.

```yaml
behaviors: [detect_objects, follow_object, acknowledge]
loans:
  - lender: follow_object
    borrower: acknowledge
```

Interruption permissions also live in the deployment. Each rule defines the direction once. A requester or owner can be a name or a list. Lists expand into pairs. An option group added with `--enable NAME` extends the same profile before validation.

```yaml
behaviors: [blink, pulse, set_light]
interrupts:
  - requester: set_light
    owner: [blink, pulse]
```

A plain list of behavior names still works and grants no loans or interruptions. Both endpoints must be distinct enabled roots with at least one common write claim. The lender must implement `lend`. Duplicate rules fail validation. Each rule covers all shared writes in that direction. The resolved API derives `resources.lends_to` and `resources.borrows_from` for inspection. Move old Python loan permissions out of `ResourcePolicy` and into each profile that needs them.

With providers already available, load the profile and pass it to the same plan builder used by the CLI and offline Explorer. This preserves the profile name, sleep settings, loans and interruption rules.

```python
from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import profile

plan, model_factory = plan_from_profile(profile(path), providers)
```

The adapter manifest determines reads and writes. The resolver reserves the union of all possible child claims, including conditional, cleanup and recovery paths. Writes dominate reads. This can hold an unused resource for the duration of a run. It also prevents a child from competing with its own parent. The resource endpoint shows root reservations. The receipt tree shows which children are active.

- Multiple reads can coexist. A write excludes other claims. A child can only use its parent's grant. Simultaneous sibling writes fail with `delegation_conflict`.
- The default conflict response is `resource_busy`. Set `ResourcePolicy(wait=True)` to wait up to the acquisition deadline.
- Only active handler owners with no current children lend writes. An already borrowed resource cannot be lent again. The manager checks all conflicts first, then calls each lender with `lend(frozenset_of_resources, True)`. If any call fails it reverses those calls before changing ownership. The rollback hook must tolerate partial preparation. A failed rollback faults the controller.
- A borrower can receive multiple resources from multiple peers. Return callbacks use `False`. A lender whose run has ended receives no return. Track the outstanding set if separate borrowers can use different outputs.
- A profile interruption cancels the whole conflicting root and waits for release. Launch owners, self-pairs, private children, duplicate pairs, nonconflicting pairs and a simultaneous loan and interruption in the same direction fail resolution. Explorer derives both ends from the rule. This supersedes Python interruption lists and numeric priority.
- Direct and user-requested delegated starts can use loans, replacement and interruptions. Events and volunteered requests can only interrupt on rules with `automatic: true`. They cannot borrow or replace. The laptop grants this exception for gestures that displace idle motion.
- The instance limit defaults to one. `reject` refuses duplicates, `reuse` shares an equivalent active root as identified by `prepare`, `replace` cancels an older root, and `queue` waits in arrival order. Set `max_instances` above one to admit more runs when their claims allow it. Child runs never adopt an unrelated run. Child-only declarations can reject or queue duplicates and cannot set root resource policies. A behavior that also accepts root starts can use those policies for its root runs. Launch services are singletons and cannot accept duplicate starts or be interrupted.

See [resource tests](../tests/test_resources.py) for loans, rollback, interruption and delegation.

### YAML anchors and aliases

In the [laptop profile](../profiles/lamp_noodle/laptop.yaml), `&gestures` is a YAML **anchor**. It gives the borrower list a name. Each later `*gestures` is an **alias** for that exact list. Here is a shortened example with two gestures.

```yaml
behaviors: [detect_objects, follow_object, acknowledge, spin, scheduler, idle_motion]
loans:
  - lender: follow_object
    borrower: &gestures [acknowledge, spin]
interrupts:
  - requester: *gestures
    owner: idle_motion
    automatic: true
```

The [profile loader](../src/behavior_controllers/profiles.py) reads `requester: *gestures` just like `requester: [acknowledge, spin]`. It expands the lists into individual permissions. Both gestures can borrow motion from Follow on request. Both can also interrupt idle motion, even on an automatic start. The asterisk refers to a specific anchor and never matches names by pattern.

In the full profile, `*gestures` also appears as an owner list. The `&direct` list names the actions that can interrupt those owners. The `&dances` list is reused for motion, interruptions and the optional voice speaker loan. Editing an anchored list changes every rule that references it. To change just one rule, use an explicit list there. See [which behavior gets control](lifecycle.md#which-behavior-gets-control) for examples.
