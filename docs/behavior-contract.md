# Behavior contract and lifecycle

A **capability** is something a robot can do. The adapter exposes it as a callable **operation**, such as `nod`. A **resource** is something the controller coordinates access to, such as `lamp.motion`. A **claim** specifies read or write access to one resource. A **behavior** describes a task, the resources and inputs it needs, and how to decide whether it finished correctly. A **run** is one invocation. Each run gets a new handler and receipt unless an eligible request reuses an existing run.

For a first walkthrough, see [The lifecycle of a behavior](lifecycle.md). To implement one, see [Adding a new behavior](adding-a-behavior.md). For the transport and resource names, see [adapter v1](adapter-v1.md).

## Test the contract without hardware

The [template declaration](../template/behavior.py) and [handler](../template/handler.py) are used directly in the [contract tests](../tests/test_clockwork.py). Run them from the repository root.

```powershell
uv run python -m unittest discover -s tests -p test_clockwork.py -v
```

The [test profile](../tests/clockwork/demo.yaml) gives the same handler different roles. A detour borrows the motor and winding resumes when it returns. A halt interrupts winding and ends that run. A flash takes only the optional light, so winding continues. The [test provider](../tests/clockwork/robot.py) rejects a second writer on either output.

## Handler contract

A declaration chooses one main implementation, either a handler or a composition. A handler inherits [BehaviorHandler](../src/behavior_controllers/runtime/handler.py). Override only the methods needed. An optional [Lender](../src/behavior_controllers/runtime/handler.py) implements both resource hooks. Resolution validates synchronous call signatures before opening devices. Use short callbacks so other runs can advance.

| Hook | Controller guarantee | Handler responsibility |
| --- | --- | --- |
| `prepare(arguments)` | Arguments are validated. Resources have yet to be granted. | Read inputs, initialize local state and return the reuse key. Rejected and reused candidates can be discarded without `close()`. |
| `refresh()` | Called once before any late preconditions, after setup. | Refresh observations while keeping the reuse key stable. |
| `start()` | Required claims, setup, late checks and entry invariants have succeeded. | Start the work. A paused launch service can start again on wake. |
| `poll()` | May run immediately after start and while lending. | Return `None` to continue, a result dictionary to finish, or raise `BehaviorFailure` to fail. Immediate work must finish on its first poll. |
| `ready()` | Checked for launch services at startup, wake and dependency use. | Report readiness quickly. Services declaring a live output expose it as `output`. |
| `suspend(resources)` | A permitted transfer is being prepared. | Save progress and stop writes to these keys. Return `False` while waiting for stop confirmation. The runtime retries on a later tick and calls `resume` on rollback. The argument is a frozen set. Pending keys are absent from `self.ctx.lent_resources`. |
| `resume(resources)` | These keys have returned or a transfer is rolling back. | Check `self.ctx.lent_resources` for keys still on loan. A lender may finish or be cancelled without seeing a return. |
| `ready_to_close()` | After a successful start, finalization retries this hook on later ticks while it returns `False`. The default returns `True`. | Override only when committed work needs polling before teardown can begin. Keep each poll brief. |
| `close()` | Finalization calls this once, even if setup or start failed. Device rest can also close a paused service off the controller thread. | Stop owned work. The base method stops `self.operation`. Return a `Future` if the stop will finish asynchronously. |

For a MicroDuck hop, [the SDK handler](../src/behavior_controllers/runtime/sdk_capability_handler.py) polls a dispatched hop in `ready_to_close()` until the duck settles. Cancelling during preparation goes straight to `close()` because another poll could launch the hop. For [music playback](../src/behavior_controllers/behaviors/helpers/music/worker.py), shutdown can start immediately. The controller waits for the `Future` returned by `close()` without calling it again.

Both waits retain the run's reservations and share the cleanup deadline. If the readiness check raises or the deadline expires, the controller still attempts `close()` once and records a fault.

A run owns cancellation. Calling `runtime.cancel(run_id)` requests an exit. A handler's own helpers such as `steer()` are invisible to the controller. Calling `stop_operation()` cancels just the primary adapter handle and leaves the run alive. A composition runs its child tree in place of the main handler's start and poll loop.

Use [BehaviorContext](../src/behavior_controllers/runtime/behavior_context.py) for controller access. For example, `ctx.trigger` identifies the start path, `ctx.authority` identifies explicit, automatic or background work, and `ctx.trigger_event` identifies the initiating event. Use `ctx.request()` for profile-authorized delegations. An active launch service declaring `Communication(controls_runs=True)` can also call `ctx.active_runs()`, `ctx.get_run(id)` and `ctx.cancel_run(id)` for independent tasks. Launch services and children remain protected. Use `ctx.activities()` to consume recent start, pause, resume and end facts once per poll. This bounded stream includes children and short actions that can finish between polls. Override `validate_plan(entry, plan)` on the handler for settings that depend on other resolved entries or permissions.

### Permission to start independent actions

Use `ctx.can_trigger_actions` when deciding whether to consume a detection or submit work. The runtime enforces the same rule even if a handler never checks it. The controller must have finished startup and be awake. Faults and shutdown close this permission. Services can still initialize, report readiness and run required cleanup. The wake command remains available during rest.

Rest is optional. A profile without a rest controller, such as `turtlebot3/companion`, stays awake and requires no sleep settings or provider rest methods. A scheduler can run reminders in either kind of profile. `ctx.accepting_requests` reports controller availability and can remain true during rest.

### Device rest and resource loans

Device rest pauses entire workers. A loan changes ownership of specific outputs while the lender keeps polling. The two mechanisms have separate declarations.

- One independent root can set `Execution(controls_rest=True, handler=...)` and require `all_sessions("rest_control")`. It drains other independent tasks, pauses workers, puts providers to rest and runs its setup. Its exit restores providers and workers after cleanup. Use `ctx.set_rest_reason()` to report its current reason.
- A device-free launch service can set `continue_during_rest=True` to keep running. Its live dependencies must also stay active. Scheduled sleep requires such a service to emit an event that activates the rest controller. Resolution checks the declared relationship when building the profile plan.
- Other launch services stop polling during rest. An already started service receives `close()` followed by `start()` on the same instance on wake. A service that boots paused waits for wake before its first start. Keep `close()` safe after a previous pause and during shutdown.
- During wake, the controller calls independent services' `start()` hooks in the same tick so their background work overlaps. A service with declared producer dependencies waits for those producers to become ready. Keep each hook short and use `ready()` to report when startup finishes.
- Each resumed service has its own `ready_s` deadline. The controller checks all services on every tick. If a ready service loses readiness during wake, it gets a new readiness deadline. The rest controller's cleanup deadline still bounds the entire wake. If a service fails or times out, the controller attempts to put the devices back to sleep and reports a fault.

A service that pauses during device rest must use a handler. Closing a parent alone would leave its active children running. The resolver rejects a launch composition that would need to pause. Ordinary compositions and device-free services that continue during rest remain supported.

## Reading a declaration

The [Behavior dataclass](../src/behavior_controllers/schema/behavior.py) defines the fields. A controller profile selects behaviors and optionally permits [resource loans](#resource-ownership-and-concurrency). A resolved plan combines those declarations with adapter manifests. Run `uv run behaviors check lamp_noodle/laptop` with the service running to inspect the plan without opening controller sessions. The same declarations are available through `GET /api/v1/actions`. The JSON describes conditions by reason and omits Python implementation code.

### Field groups

Pass all fields by keyword, including `name`. Every behavior declares `name` and `execution`. Helpers such as `launch_service` and `playback_behavior` supply the execution group. The Python declaration, [resolved YAML](#reading-a-resolved-behavior), Explorer and `GET /api/v1/actions` use the same paths.

| Group | What belongs here |
|---|---|
| `name`, `description` | Unique identifier and human-readable purpose. |
| `execution` | Choose one `handler` class or `composition` tree. The `type` defaults to `finite`. An `immediate` handler must return a result on its first poll. Use `ongoing` for work that usually continues until stopped. See [device rest](#device-rest-and-resource-loans) for service pause and restart policies. |
| `activation.triggers` | Defaults to `(EXPLICIT,)`. Declare child calls and events explicitly. Launch services use `(LAUNCH,)` alone. |
| `interface` | JSON schemas for `arguments` and the final `result`. Arguments default to an empty object with no extra properties. Top-level argument defaults are copied into each run. `failures` explains behavior-specific reason codes. |
| `configuration` | `schema` holds constraints and defaults. `values` holds validated settings for this deployment. See [profile settings](adding-a-behavior.md#validate-settings-and-override-them). |
| `dependencies` | Group SDK calls in `operations`, readable feeds in `streams`, live producers in `services`, previous runs in `results`, and shared-session or deployment checks in `checks`. See [optional operations](#optional-operations). |
| `communication` | `provides` identifies a launch service's live output schema. `emits` maps event names to payload schemas. `listens` delivers events to an active ongoing handler. Launch services may declare `controls_runs` to inspect and cancel independent runs. The resolved `delegates` list comes from the controller profile. |
| `resources.policy` | Choose whether to wait for busy resources and whether to yield to optional effects. Resolution adds claims and permissions. |
| `concurrency` | `policy` handles duplicate starts. `max_instances` limits simultaneous runs of the same behavior. Defaults are `reject` and one instance. |
| `lifecycle` | `preconditions`, `invariants` and `postconditions` are tuples of named predicates. `setup`, `cleanup` and `recovery` can call child behaviors with either main implementation. `suspendable` enables [voluntary suspension](#voluntary-suspension) and defaults to `False`. |
| `timeouts` | `ready_s` bounds startup. `execution_s` measures from run creation and defaults to no deadline. `acquisition_s`, `cleanup_s` and `recovery_s` default to five seconds each. |
| `presentation` | Optional `title`, `icon` and `group` for Studio and Explorer. Studio uses `form` for specialized inputs and `result_view` for [displaying results](behavior-studio.md#extending-studio). |

The resolver checks operation and stream schema IDs and access, along with the output of `ready` launch services. Custom checks such as `model` use evaluators passed to `resolve`. Every behavior must have a catalog declaration. The resolver follows calls to registered child-only behaviors even when omitted from the profile. Public behaviors and launch dependencies must appear in the profile. The resolver rejects missing children, invalid schemas and cycles involving children, readiness or prior results. Consumers check the producer's `ready()` on each work tick, including admission and suspension, and when reading `ctx.output()`. A missing, stopped or unready producer or a readiness exception fails the consumer with `dependency_failed`. Keep readiness checks fast and side-effect free. The controller can accept new consumers after readiness returns if the producer is still running and the controller is healthy.

### Which dependency belongs where?

| What the behavior needs | Declare | Example |
|---|---|---|
| A callable adapter capability | `operations` | `navigate_to` binds the drive operation. The adapter supplies the resource names. |
| A sensor feed | `streams` | `named_places` reads `base.pose`. |
| A running producer | `services` | `follow_object` needs `detect_objects`. Named trips need `named_places`. Reminder commands need `scheduler`. |
| A successful earlier invocation | `results` | `play_music` takes the run ID of a completed `search_music` call. |
| A deployment requirement | `checks` | The object detector requires a local model file. |

Enable public producers in the profile. Resolution verifies the graph before opening devices. Startup launches only services in dependency order. A service being ready means it can answer requests. A fresh pose or a unique visible target is still a task-specific requirement.

A result dependency maps a string argument to an enabled explicit behavior. The argument schema decides when that reference is required. For example, `Dependencies(results={"search_id": "search_music"})` checks a successful search run ID for a selection. Direct personal collections omit the argument and skip the lookup. During validation the controller copies its result into `ctx.results["search_id"]`. The run must still be in this controller's bounded history. A missing, failed, running, expired or wrong-producer reference fails with `result_unavailable` before any loan or interruption. Playback checks the selected item separately and returns `invalid_selection` for a mismatch. The controller never starts a search implicitly.

Use a child `Call` for work owned by the parent. Use delegation to request an independent root, and events to announce observations. A profile loan determines whether one root can temporarily use another root's output.

### Optional arguments that depend on the deployment

An optional top-level argument can declare what makes it usable. The resolver evaluates these conditions after binding operations and validating profile delegations.

- `"x-requires-operation": "sway"` exposes the music option when the behavior's declared operation is bound. A temporarily busy resource still counts as supported.
- `"x-requires-delegate": ["scheduler", "point_at_object"]` exposes a reminder cue when the required service can delegate that action.

The resolver removes unsupported fields and strips the annotations from supported fields. Studio, voice tools, validation and exports use that same schema. Keep conditional fields out of `required` and handle their absence without requesting the effect.

## One run from request to receipt

Each precondition runs once per selected checkpoint, in declaration order within that phase. The first failure stops the run. By default the controller checks preconditions in `VALIDATING`, after `prepare()` and before reuse, replacement, interruption or resource acquisition. A rejected request leaves existing owners alone.

For a volatile observation select `check_at=("validation", "before_execution")`. The handler refreshes the scene once before the second set of checks. Pointing and greeting both use this. The [music controls](../src/behavior_controllers/behaviors/control_music/behavior.py) use the same checkpoints to verify the original playback run is still playing or explicitly paused. If it ended while the command waited, the command fails with `music_not_playing`.

Set `check_at=("before_execution",)` on a precondition to check it in `PREPARING`, with resources held. In the [dance lifecycle](adding-a-behavior.md#set-up-a-dance-before-playback), moving to neutral is a cancellable setup action. The dance then verifies the resulting pose, even if the lamp was already neutral and skipped the move. A failed check here goes through finalization.

```mermaid
flowchart TD
    V[Validate arguments, prepare identity and check default preconditions] --> A[Admit run and acquire reservations]
    A --> P[Run setup and check late preconditions]
    P --> R[Execute handler or child tree]
    R <-->|Lend and automatically return| S[Monitor while lending]
    R -->|Suspend and release all claims| B[Voluntarily suspended]
    B -->|Resume and acquire current claims| R
    B -->|Resources busy| B
    B -->|End or cancel| F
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
| `PREPARING` | Perform setup actions under reservation, then evaluate only preconditions marked `check_at=("before_execution",)`. |
| `RUNNING` | Check invariants, call `start()` once and `poll()` each tick, or drive the child tree. Check invariants again before accepting a result. Dispatch requested optional effects after foreground work. |
| `SUSPENDED` | The run keeps its handler and receives ticks. A lender retains any unloaned claims. A voluntarily suspended run holds no resources. |
| `FINALIZING` | Stop outstanding children and optional operations, close the handler, execute cleanup and verify the postconditions selected for this exit. |
| `RECOVERING` | Attempt the recovery step once when a postcondition fails, then test the same postconditions again. |
| `TERMINATED` | Claims have been released or a release failure recorded. Read the terminal outcome. |

Active receipts have `status: RUNNING` throughout admission, execution and cleanup. The phase says what is happening. A success has `status: SUCCESS`, `reason: completed` and a result dictionary. Return `{}` when there is no data. Returning `None` from a handler's poll keeps it active.

Cancel a root with `POST /api/v1/actions/cancel_run` and its `run_id`. A stop can return an active receipt while cleanup is underway. Poll `GET /api/v1/runs/{run_id}` until terminated. A clean stop produces `CANCELLED`. Shutdown, replacement and interruption have their own reasons. A second stop cannot interrupt finalization or recovery. Launch services stop with the profile.

### Failure and health

A failed receipt carries `category`, `failure_phase`, `reason`, `detail` and optionally `cause`. [FailureCategory](../src/behavior_controllers/schema/lifecycle.py) separates validation, resources, dependencies, preconditions, execution, invariants, postconditions, cleanup, recovery and timeouts. A handler can raise `BehaviorFailure("target_lost")` and the lifecycle supplies the category. An exit failure supersedes the earlier outcome and keeps it in the cause chain. A result schema error fails the task. Physical state verification is controlled separately by postconditions.

`GET /api/v1/state` exposes `ready`, `health` and `fault`. Ordinary task failures can leave the controller `READY`. Successful recovery preserves the failed task and records `recovered: true` with `DEGRADED` health unless a fault already exists. A launch or cleanup failure faults the controller. A failed handler close, unconfirmed final stop, unresolved postcondition, exit timeout or resource return failure requires assistance.

Both `FAULTED` and `ASSISTANCE_REQUIRED` block new requests, event delivery and optional grants. Active handlers can still stop operations. New adapter starts through `ctx.start` fail with `controller_fault` outside declared cleanup and recovery subtrees.

Cleanup and recovery still require a valid reservation. If a final optional stop fails, the controller marks that operation's write outputs unsafe. If a handler's `close()` raises, the controller cannot tell which operations stopped. It conservatively marks every output that handler successfully started writing during the run, including earlier operations. Reserving an output for a child does not mark it unsafe. A child that fails to close marks its own outputs.

Any exit operation that claims an unsafe output fails with `unsafe_output` before reaching the adapter. This applies to nested children and persists after the reservation is released. A free resource in the snapshot does not confirm a physical stop. Inspect the robot, resolve the fault and restart the controller.

During a controller fault, `parallel` groups in cleanup and recovery let independent branches finish even if one branch fails. A blocked branch still reports failure after the others drain. The original fault remains in effect. Ordinary parallel work keeps its cancellation rules.

Deadlines are cooperative. The work budget starts at creation and includes admission and setup. Parent deadlines apply to descendants through cancellation. Finalization and recovery have their own budgets so that cancellation can still restore state. At exit timeout the controller stops descendants, closes outstanding handlers and records the fault. A blocking driver or Python hook cannot be forcibly interrupted by this loop. Keep callbacks short and use asynchronous handles or bounded workers.

### Checking the outcome

`Condition(..., on=("success",))` checks only a successful run after cleanup. The other choices are `"failure"` and `"cancellation"`. Omit `on` to check all three acquired exits. Cleanup errors count as failures. A request rejected before acquisition has no exit checks.

[Pointing](../src/behavior_controllers/behaviors/point_at_object/behavior.py) still asks `neutral` to run in cleanup if it moved. On success, it also reads `body.posture` to verify the final pose. Cancellation skips that success check. An unverified successful return requires assistance. The controller never commands an extra move just to retry a pose by default. If a behavior declares recovery, it runs once after a failed selected check and rechecks the **same set**, even though the original run now reports failure.

### Choosing deadlines

`timeouts.execution_s` includes admission and setup. Short lamp playbacks and greetings allow 20 seconds, including the default five-second acquisition budget. Idle motion lasts at most ten seconds and also has a 20-second limit. Pointing allows 45 seconds to cover admission, aiming and a hold of up to 30 seconds. Dances keep their 60-second budget. Search has 15 seconds. Exit steps have separate budgets.

A single timeout would cut off valid long requests for up to 1,000 repetitions. Acknowledge, blink and pulse use `configuration.values.cycle_timeout_s` (15 seconds by default) for each pending SDK operation. Spotify playback checks for a stall of `configuration.values.stall_s` (15 seconds by default) because recording lengths vary. The stall timer restarts when a speaker loan ends. Rest follows the requested nap duration or sleep window. Ongoing services use readiness and health checks.

## Profiles

Start the matching SDK service, then use the same `<robot>/<config>` in the [controller command](getting-started.md#start-noodle-and-the-controller). The robot folder and configuration filename identify the deployment. The controller validates the live provider inventory before opening sessions. Use `--robot-port` to choose the loopback port.

| Profile | What it decides |
| --- | --- |
| Lamp SDK · [`adapter/profiles/lamp_noodle/laptop.yaml`](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/profiles/lamp_noodle/laptop.yaml) | Which devices to open and which streams and operations to offer. |
| Controller · [`profiles/lamp_noodle/laptop.yaml`](../profiles/lamp_noodle/laptop.yaml) | The required `behaviors` list selects the tasks to enable. Optional settings cover `delegations`, `sleep`, [behavior settings](adding-a-behavior.md#validate-settings-and-override-them) and [resource sharing](#resource-ownership-and-concurrency) through `loans` and `interrupts`. |

The [laptop profile](../profiles/lamp_noodle/laptop.yaml) uses [YAML anchors and aliases](#yaml-anchors-and-aliases) to reuse lists. For example, `&gestures` names a list and `*gestures` refers to that same list in later rules.

Every profile entry and child call must refer to a registered behavior. To expose an SDK operation, [declare a behavior](adding-a-behavior.md) and enable it in the profile. Include `neutral` in any profile that enables a dance. Enabling `set_reminder`, `list_reminders` or `cancel_reminder` requires `scheduler`. The controller checks these dependencies before opening device sessions.

### Validate a profile

Profiles load at startup. After editing YAML, restart the affected service and restart the controller to repeat discovery. A dashboard tab connected to the same address picks up the new catalog automatically.

- `uv run behaviors check lamp_noodle/laptop` validates the profile against the running service without opening sessions.
- `uv run behaviors export lamp_noodle/laptop` writes the resolved declarations to YAML without opening sessions.
- `uv run behaviors ready lamp_noodle/laptop` opens required providers, waits for workers and shuts down.
- `uv run behaviors serve lamp_noodle/laptop` also accepts HTTP commands. If a required worker fails, the runtime rejects new work until restarted.

`ready` and `serve` start [voice](communication.md#voice-sessions-and-permissions) when the laptop profile is awake. Use [a profile without voice](getting-started.md#run-without-voice) to omit the session.

## Reading a resolved behavior

| Question | Where to look |
|---|---|
| What does the task do? | The `Behavior` declaration in `behavior.py` identifies operations, arguments, triggers, lifecycle checks and local `resources.policy`. Custom code runs in `handler.py`. |
| What does an operation access? | Each SDK manifest lists its `claims`. Both `play_audio` and `stream_audio` write `audio.output`. |
| Who may take over? | The [profile](../profiles/lamp_noodle/laptop.yaml) selects behaviors and grants directional loans and interruptions. |
| What does this deployment allow? | The [resolver](../src/behavior_controllers/runtime/dependency_resolver.py) combines the above into one `ResolvedBehavior` per entry, including child requirements. |
| What is happening now? | A [run receipt](api.md#resource-fields) shows current ownership and active loans. |

The resolved catalog, each behavior document, the resource index and the embedded Explorer data carry `schema_version: 2`. See [catalog client migration](api.md#migrating-catalog-clients).

Generate [offline YAML](lifecycle.md#offline-explorer) or use `uv run behaviors export lamp_noodle/laptop` with the adapter service running. Both write to `build/resolved/lamp_noodle/laptop/`. Read `resources.yaml` to compare behaviors, then open e.g. `play_music.yaml` to inspect one declaration. Regenerate after changes. These files are generated views and the runtime reads the Python declarations and profile.

The laptop profile resolves `play_music` to this resource section.

```yaml
resources:
  policy:
    wait: false
    yield_to_optional: false
  required:
    audio.output: write
  optional:
    sway:
      lamp.motion: write
  lends_to:
    dance_gangnam: [audio.output]
    dance_stayin_alive: [audio.output]
    dance_uptown_funk: [audio.output]
  borrows_from:
    voice_session_live: [audio.output]
  interrupts: {}
  interruptible_by: {}
```

Read `dependencies.operations` to see which calls produced these claims. Each operation and stream has a `resolved` section containing `available`, `provider` and `claims`. When the adapter omits `sway`, its declaration remains visible with `available: false`, a null provider and empty claims. The `resources.optional` map is then empty. Playback still reserves the `stream_audio` output to mute speech. Soloist renders the audio locally. Enable playback only where the adapter speaker and Soloist share that output. The `music_session` launch service manages Soloist and exposes a control function for the active selection. Both `play_music` and `control_music` declare that service as a dependency.

A **loan** temporarily transfers an exclusive write to a permitted borrower during admission. The lender and borrower see the same resource names under `lends_to` and `borrows_from`. An **interruption** requests cancellation of the entire conflicting owner. That run immediately stops being eligible for reuse. It still counts toward the instance limit until cleanup releases its resources, so a duplicate can receive `already_running` during this interval. A healthy suspended lender remains eligible for reuse. Both sides see the conflicting resources and `automatic` flag under `interrupts` and `interruptible_by`. Stopping an optional effect releases only that effect. Its handler can ask again later.

## Resource ownership and concurrency

A [controller profile](#profiles) is a YAML mapping with a nonempty `behaviors` list. Optional keys are `delegations`, `settings`, `loans`, `interrupts` and `sleep`. Each delegation connects a launch service to enabled targets that accept explicit starts. Omitting `delegations` grants no commands. Omitting the resource rules grants no loans or interruptions. This subset of the [laptop profile](../profiles/lamp_noodle/laptop.yaml) allows a nod during tracking.

```yaml
behaviors: [detect_objects, follow_object, acknowledge]
loans:
  - lender: follow_object
    borrower: acknowledge
```

Interruption permissions also live in the deployment. Each rule defines the direction once. A requester or owner can be a name or a list. Lists expand into pairs.

```yaml
behaviors: [blink, pulse, set_light]
interrupts:
  - requester: set_light
    owner: [blink, pulse]
```

Launch services keep required claims for the lifetime of a profile. The resolver rejects a root whose required claims conflict with a launch service unless a usable loan covers those conflicts. It includes child claims and ignores optional effects. For example, each profile with voice and music needs a speaker loan from `voice_session_live` to `play_music`.

Both endpoints of a loan must be distinct enabled roots with at least one common write claim. The lender must implement `suspend(resources)` and `resume(resources)`. Duplicate rules fail validation. Each rule covers all shared writes in that direction. The resolved API derives `resources.lends_to` and `resources.borrows_from` for inspection.

With providers already available, load the profile and pass it to the same plan builder used by the CLI and offline Explorer. This preserves the profile name, sleep settings, loans and interruption rules.

```python
from behavior_controllers.deployment import plan_from_profile
from behavior_controllers.profiles import profile

plan, model_factory = plan_from_profile(profile(path), providers)
```

The adapter manifest determines reads and writes. The resolver reserves the union of all possible child claims, including conditional, cleanup and recovery paths. Writes dominate reads. This can hold an unused resource for the duration of a run. It also prevents a child from competing with its own parent. The resource endpoint shows root reservations. The receipt tree shows which children are active.

- Multiple reads can coexist. A write excludes other claims. A child can only use its parent's grant. Simultaneous sibling writes fail with `delegation_conflict`.
- The default conflict response is `resource_busy`. Set `ResourcePolicy(wait=True)` to wait up to the acquisition deadline.
- Only active handler owners with no current children can lend writes they hold. A profile loan is rejected if a shared write is needed by any cleanup or recovery path of the lender, even through a nested or conditional child. This lets the lender exit while the borrower continues. Setup finishes before lending is possible.
- Every lender must implement `suspend(resources)` and `resume(resources)`. Each receives a frozen set of affected keys. In `suspend`, save progress and stop the affected handles synchronously. Use `self.stop_operation()` for the primary handle. The handler continues receiving ticks for independent work. Starting operations or changing optional demand during transfer fails with `resource_transfer`.
- The manager checks all claims before preparing any loans. While a lender returns `False`, the requester stays in `ACQUIRING` and the lender keeps ownership. The manager rechecks all claims before committing. Cancellation or timeout rolls back a pending pause. On failure it calls `resume` on attempted lenders in reverse order. Make this safe after partial preparation. A failed rollback faults the controller.
- Each output has its own stack. Only the current writer can lend it, and each step needs a profile permission. A borrower can hold several loans. The manager returns each output to its nearest active lender on clean release, including after cancellation or failure. A cancelled lender drops out of the stack without stopping the current writer.
- Read `self.ctx.lent_resources` for a fresh `frozenset` of the keys this run has lent. The resource manager derives it from committed loans. During `suspend`, the proposed keys appear only in the argument. If preparation fails, `resume` sees the original loans unchanged.
- On return, the manager removes the returned keys before calling `resume`. For example, if a run lends both `a` and `b` and only `a` returns, `resume` receives `{"a"}` and `self.ctx.lent_resources` contains only `"b"`. The run stays `SUSPENDED` until the last key returns and its callback completes. Failed, stopping and closed lenders receive no callback. A controller fault prevents resumption and cancels remaining lenders.
- A profile interruption cancels the whole conflicting root and waits for release. Launch owners, self-pairs, private children, duplicate pairs, nonconflicting pairs and a simultaneous loan and interruption in the same direction fail resolution. Explorer derives both ends from the rule. This supersedes Python interruption lists and numeric priority.
- User requests from Studio, the API or a service acting for the user can borrow, replace and interrupt. Events and automatic delegations cannot borrow or replace. They need `automatic: true` for profile interruptions. Optional grants have their own rules below.
- The instance limit defaults to one. `reject` refuses duplicates, `reuse` shares an equivalent active root as identified by `prepare`, `replace` cancels an older root, and `queue` waits in arrival order. Set `max_instances` above one to admit more runs when their claims allow it. Child runs never adopt an unrelated run. Child-only declarations can reject or queue duplicates and cannot set root resource policies. A behavior that also accepts root starts can use those policies for its root runs. Launch services are singletons and cannot accept duplicate starts or be interrupted.

See [resource tests](../tests/test_resources.py) for loans, rollback, interruption and delegation.

### Voluntary suspension

Voluntary suspension is off by default. Opt in with `lifecycle=Lifecycle(suspendable=True)`, as [play_music](../src/behavior_controllers/behaviors/play_music/behavior.py) does. Behavior Explorer shows a **Voluntary suspension** branch under Execution for opted-in behaviors.

Profile resolution requires a boolean flag. Only finite or ongoing root handlers can opt in. Child triggers, launch services, compositions and device rest controllers are ineligible. Cancellation can happen while suspended, so cleanup and recovery must work without reservations. The resolver checks conditional and nested child calls too.

Call `ctx.suspend()` while running, after checkpointing private work and confirming external writers have stopped. Active children, outstanding loans to other runs and transfers in progress block suspension. The runtime cancels the primary operation, ends optional effects, clears pending optional requests and releases all reservations. Borrowed resources return through the usual loan stack. The run keeps its ID, handler and local state.

Use `ctx.suspension_reason` to distinguish `voluntary` from `loan`. The handler continues to receive ticks for monitoring, and invariants and execution deadlines still apply. Operation starts and reads of released streams are blocked until resumed. Cancellation still closes the handler.

Call `ctx.resume()` to make one acquisition attempt using current owners and profile rules. A successful attempt returns to `RUNNING` without repeating setup or `start()`. Restart any handler-specific work and request optional effects again when needed. A failed acquisition leaves the reservation released. Handle the failure in the requesting command so the suspended run can retry. The [music handler](../src/behavior_controllers/behaviors/play_music/handler.py) does this before sending play to the receiver.

Profile loans work independently of `lifecycle.suspendable`. Lenders still implement `handler.suspend(resources)` and `handler.resume(resources)`, which run automatically during a loan. Voluntary suspension alone requires neither callback. A loan cannot be overridden by calling `ctx.resume()`.

### Optional operations

Use two independent settings on `operation()` or `playback()`. Both default to `"required"`.

| `availability` | `acquisition` | If the adapter omits the operation | If the operation is present |
|---|---|---|---|
| required | required | Reject the plan | Reserve its claims before setup. Use `ctx.start()`. |
| required | optional | Reject the plan | Request an effect with `ctx.try_start()` when needed. |
| optional | required | Skip the missing interface. Guard calls with `ctx.available(name)`. | Reserve its claims before setup. Use `ctx.start()`. |
| optional | optional | Skip the missing interface. `ctx.try_start()` returns `None`. | Request an effect with `ctx.try_start()` when needed. |

A present interface always has to pass schema, access and metadata checks. `ctx.available(name)` describes adapter support. `ctx.has_optional(name)` tells you whether the run currently holds an effect. The restrictions below apply to optional acquisition.

For example, [music](../src/behavior_controllers/behaviors/play_music/behavior.py) declares `playback("sway", availability="optional", acquisition="optional")`. A speaker-only robot can play the song. A lamp can sway during playback, stop swaying for a nod, then request motion again. The speaker loan from voice is a separate profile rule.

**Requesting an effect**

1. Check whether the primary task has finished. If it has, return the result.
2. Call `ctx.try_start(name, arguments)` when the effect is wanted. It returns the current handle if active. If available but inactive, it returns `None` and requests one attempt at the end of this controller pass. Arguments are copied. The last request for that name wins. An active handle keeps its original arguments.
3. Request again on a later poll if the effect is still wanted. Busy requests expire. An active operation runs until completion, preemption, explicit stop or exit even if the handler stops requesting it. Calling on every poll repeats the effect after completion.
4. Use `ctx.has_optional(name)` to check current ownership. Use `ctx.stop_optional(name)` to withdraw pending demand, cancel a live operation or reset a failed effect. The runtime owns the handle and polls it before each work poll. Keep the primary handle separate. Direct `ctx.start()` is reserved for required operations.

A request from `start()` or `poll()` is discarded if the run finishes, fails or receives cancellation before dispatch. The runtime drains active effects before closing the handler. There are no grant or release callbacks. See the [monitor example](adding-a-behavior.md#use-an-optional-operation).

**Arbitration**

| Situation | Result |
|---|---|
| A required action starts or waits for an interruption | Existing roots, ordinary event starts, delegated requests and the current explicit start run before new optional effects. A foreground root in `ACQUIRING` protects all its claims from new optional effects and yielding event starts, even if one output is free. Waiting alone does not revoke active effects. |
| Two optional requests collide | Active handles keep their grants. For free resources the controller considers roots in active order and operations in request order. There is no fairness guarantee. |
| A required action needs an optional output | Check the whole request and prepare any loans first. Stop each conflicting effect once before granting the outputs. The primary task continues. Automatic requests have the same right. A blocked request or failed loan preparation leaves effects alone. |
| Required claims also overlap | Apply normal waiting, loans and profile interruptions. An authorized interruption still ends the whole owner. Optional overlap alone cannot authorize either a loan or an interruption. A suspended lender can keep using independent optional operations. |
| Idle motion holds a needed output | When every conflict yields to optional work, request cancellation of those owners. The effect can start after release if requested again. Other busy resources leave idle motion undisturbed. |
| A handle completes or reports cancellation | The next runtime poll releases its entire group. No callback or new reservation is needed. |

Each operation gets all its manifest claims together. A command that reads the camera and writes motion needs both. Resource names within one root must be disjoint across optional groups and all required claims, including descendants. Different runs can share reads.

Only finite and ongoing root handlers can request optional operations. Resolution rejects launch services, immediate handlers, compositions, behaviors accepting `CHILD`, duplicates and optional checks other than write operations. Setup, cleanup and recovery children still reserve their full claims. `Call(..., on_failure="continue")` only changes how a child failure is handled.

`ResourcePolicy(yield_to_optional=True)` is for finite root handlers such as `idle_motion`. They cannot have children, loans or optional operations. The controller delivers observations as usual and considers yielding event starts after optional grants. If an effect wins motion, the idle event fails its freshness check before moving the lamp. If the effect cannot acquire its full group, idle motion can still start.

While a conflicting foreground request is acquiring resources, the dispatcher keeps the latest blocked event per yielding behavior. It retries the start without delivering the observation again. If the request times out or is cancelled, the original idle event can still start in the same free period. If motion changed hands, the generation check rejects the stale event. Required actions still need profile permission to interrupt idle work already in progress.

**Failures and inspection**

An adapter start error or poll failure records `optional_failed:<name>` and an entry in `resources.optional_errors`. After a poll error the runtime must also confirm cancellation. The primary task continues after a safe failure. Further requests for that effect are suppressed until `ctx.stop_optional(name)` resets it. This avoids retrying a broken adapter on every tick.

A failed stop during transfer rejects the requester, fails the affected owner and faults the controller. The manager calls `resume(resources)` in reverse order on the remaining live lenders so they can undo preparation. It skips the failed owner even when that owner also prepared a loan. Finalization retries the failed stop and drains the other groups. An unconfirmed stop during finalization requires assistance.

`GET /api/v1/actions` exposes `resources.required` and `resources.optional` grouped by operation. The [resolved view](#reading-a-resolved-behavior) connects each operation to its claims. Receipts report `resources.optional_held` and `resources.optional_errors`, with `acquired:<name>` and `relinquished:<name>` in the timeline. `GET /api/v1/resources` includes all current ownership. Explorer shows declarations under Acquiring. Studio shows active grants and effect errors. See [regression tests](../tests/test_optional_resources.py).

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

In the full profile, `*gestures` also appears as an owner list. The `&direct` list names the actions that can interrupt those owners. The `&dances` list is reused for motion, interruptions and speaker loans from both `voice_session_live` and `play_music`. A separate loan from `voice_session_live` grants `play_music` the speaker so it stays outside the dance motion rules. Editing an anchored list changes every rule that references it. To change just one rule, use an explicit list there. See [which behavior gets control](lifecycle.md#which-behavior-gets-control) for examples.
