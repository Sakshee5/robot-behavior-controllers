# Adding a new behavior

Start with [The lifecycle of a behavior](lifecycle.md) for a lamp example and a quick guide to choosing fields. The [behavior contract](behavior-contract.md) defines the execution phases and failure model. The [adapter guide](adapter-v1.md) lists the lamp's operation schemas and resources.

## Start from a working template

Copy [template/](../template/) into `src/behavior_controllers/behaviors/<your_name>/`. It has the same layout as the built-in behaviors.

1. Edit [behavior.py](../template/behavior.py) to name the behavior and declare its triggers, arguments, adapter operations and lifecycle checks.
2. Edit [handler.py](../template/handler.py) to drive the work. Replace `turn` and `shine` with your adapter operations. Remove any hooks and dependencies you don't need. The [handler contract](behavior-contract.md#handler-contract) gives their order and guarantees.
3. Keep [`__init__.py`](../template/__init__.py) to export `SPEC`, register the package in the [catalog](../src/behavior_controllers/behaviors/__init__.py) and enable the new name in your profile.

The template stays outside the shipped catalog. Its [tests](../tests/test_clockwork.py) run it against a small in-memory provider. For a separate catalog, use `plan_from_profile(deployment, providers, catalog=my_catalog)` and optionally supply a `checks` mapping of dependency kinds to validators.

## Decide where the work belongs

| Question | If yes | Example |
|---|---|---|
| Would someone request this task on its own, or does it need its own lifecycle? | Declare a **behavior**. | A person can request `acknowledge`. The scheduler starts `idle_motion` so the controller can interrupt movement while scheduling continues. |
| Can several behaviors reuse this logic within their own runs? | Put it in a **helper**. | [Object targeting](../src/behavior_controllers/behaviors/helpers/object_target.py) selects visible matches. [Repeated playback](../src/behavior_controllers/behaviors/helpers/playback.py) counts completed cycles. The [music helper](../src/behavior_controllers/behaviors/helpers/music/) shares a worker and Spotify provider between `search_music` and `play_music`. |
| Does this operation control the hardware directly? | Keep it in the **SDK** and declare the dependency where needed. | `acknowledge` calls the SDK's `nod` operation. Both `point_at_object` and `follow_object` call `look_at` with coordinates they compute from detections. |

One request can use all three layers. For “nod twice,” the controller starts one `acknowledge` run with `{"cycles": 2}`. The playback helper starts two SDK nods in sequence. The run holds motion until both finish and returns the completed count.

**Should the voice model call this behavior directly?** Decide separately. Can the model identify the user's intent and supply the arguments from information it has? Add suitable explicit behaviors to the `voice_session_live` targets under `delegations` in each [controller profile](../profiles/). Describe what the behavior does, when it finishes and what results the caller can use. For example, voice can request `point_at_object` by name and leave camera coordinates to the controller. Studio also offers `capture_frame`, which stays outside the voice tool list.

## Reuse a behavior or declare a new one

Keep the description in the behavior declaration. Studio and the voice planner both use it. Reuse a behavior when its purpose, inputs and expected outcome fit another robot. For example, `stand` can straighten a lamp or raise a seated duck. Each adapter publishes its own resource claims.

Give an action its own name when the caller needs to choose a specific motion, sound or prerequisite. Microduck's [`happy_hop`](../src/behavior_controllers/behaviors/duck_moves/behavior.py) promises a jump from standing, while `cheer` keeps both feet down. The profile selects the actions and their coordination rules. For simple playback, expose the same name on the adapter and translate it to the native command there.

## Choose the smallest implementation

| Goal | Implementation |
|---|---|
| Expose an empty-input lamp playback | Use [playback_behavior](../src/behavior_controllers/behaviors/helpers/playback.py) to declare the same-named operation and handler together. |
| Expose another SDK operation | Declare its operation dependency and arguments in a `Behavior` using [SDKCapabilityHandler](../src/behavior_controllers/runtime/sdk_capability_handler.py). It forwards validated arguments to the same-named operation. See [neutral](../src/behavior_controllers/behaviors/neutral/behavior.py). |
| Combine existing behaviors | Set `execution.composition` to a [tree of child steps](../src/behavior_controllers/schema/composition.py). |
| React to live data, keep state or issue several commands | Implement a [BehaviorHandler](../src/behavior_controllers/runtime/handler.py). |
| Add hardware support | Publish the operation or stream through the adapter before declaring its controller dependency. |

For a simple lamp gesture, the declaration can be as short as this.

```python
from ..helpers.playback import playback_behavior

SPEC = playback_behavior("excited", description="Express excitement.")
```

This creates an ordinary `finite` behavior with direct starts, a single instance and the SDK forwarding handler. It checks for `empty.v1` input, `playback.v1` output and write access. Pass `dependencies=Dependencies(streams=(check,))` for an additional stream check. See [dance](../src/behavior_controllers/behaviors/dance/behavior.py) for a family that shares setup and preconditions.

Import [the shared schemas](../behavior_adapter/README.md#shared-payload-schemas) with `from behavior_adapter import schemas`. Use `playback_behavior("set_light", input=schemas.LIGHT)` for pass-through arguments. The resolver uses the shared input definition or the provider’s parameters for device-specific controls. Supply a custom schema for different behavior inputs and translate them in a handler.

[Acknowledge](../src/behavior_controllers/behaviors/acknowledge/behavior.py), [Blink](../src/behavior_controllers/behaviors/blink/behavior.py) and [Pulse](../src/behavior_controllers/behaviors/pulse/behavior.py) use the `repeated` helper with `adjustable=True`. All three default to three cycles and accept an explicit `cycles` argument from 1 to 1,000.

For a custom handler, use `playback("nod")` as a dependency or `playback("look_at", input=schemas.IMAGE_POINT)` for a different input schema. The [dependency helpers](../src/behavior_controllers/schema/dependencies.py) also provide `operation`, `stream` and `ready`. They build the same checks the resolver validates against the adapter and enabled producers. Use `DependencyCheck` directly for deployment-specific checks such as a model file.

Use `metadata=` on a stream or operation to validate its descriptor against a JSON Schema before devices open. The [voice service factory](../src/behavior_controllers/behaviors/helpers/voice/service_factory.py) declares the ordered audio and sample rate requirements for both Live and Realtime. Use `Dependencies(checks=(all_sessions("rest_control"),))` for a capability required on [every active provider](adapter-v1.md#requirements-checked-before-opening-a-session).

If the caller selects something from an earlier run, declare the run ID in the argument schema as a required string. Add `results={"search_id": "search_music"}` to `Dependencies` and read `self.ctx.results["search_id"]` during `prepare()`. Validate the selected item there. For data produced within a single sequence use `Call.save_as` and `inputs`. For a continuously running producer use `ready` and `ctx.output()`. See [dependency choices](behavior-contract.md#which-dependency-belongs-where).

Studio generates forms from the resolved argument schema. For the built-in specialized controls use `Presentation(form="music_picker")`, `form="nap"` or `form="reminder"`. The music picker gets its search action from `dependencies.results.search_id`. Each custom form expects the corresponding behavior's argument shape.

## Add a handler using the existing lifecycle

Keep the declaration in `behavior.py`. Pass `Behavior` and its [field groups](behavior-contract.md#field-groups) keyword arguments so each setting has a name. Put custom handler classes in `handler.py` beside it, or import a shared handler from `helpers/`. For a family of behaviors, each registered name has one declaration. Keep deployment permissions in the profile. The [resolved YAML](behavior-contract.md#reading-a-resolved-behavior) is generated from these sources.

All `Behavior` and group constructors take named arguments. Start with `name` and `execution=Execution(handler=...)`. Add only the [groups](behavior-contract.md#field-groups) that differ from their defaults. Import `Dependencies` from `schema.dependencies` and `Resources` and `ResourcePolicy` from `schema.resources`. The other groups live in `schema.behavior`.

For example, use `resources=Resources(policy=ResourcePolicy(wait=True))` to wait on a busy required resource. Use `concurrency=Concurrency(policy="queue")` to queue a duplicate. Set `timeouts=Timeouts(acquisition_s=2)` to bound the shared wait. Profile loans and interruptions remain in YAML.

Create `src/behavior_controllers/behaviors/read_neutral/`. In `handler.py`, read the shared neutral flag and publish it as an event.

```python
from ...runtime.handler import BehaviorHandler


class ReadNeutral(BehaviorHandler):
    def poll(self):
        timestamp, state = self.ctx.latest("body.posture")
        result = {"neutral": state["is_neutral"]}
        self.ctx.emit("pose_checked", result)
        return result
```

In `behavior.py`, declare the stream, handler and result schema.

```python
from behavior_adapter import schemas

from ...schema.behavior import Behavior, Communication, Execution, Interface
from ...schema.dependencies import Dependencies, stream
from .handler import ReadNeutral

STATE = {
    "type": "object",
    "properties": {"neutral": {"type": "boolean"}},
    "required": ["neutral"],
    "additionalProperties": False,
}

SPEC = Behavior(
    name="read_neutral",
    description="Read the robot’s current neutral flag.",
    execution=Execution(type="immediate", handler=ReadNeutral),
    interface=Interface(result=STATE),
    dependencies=Dependencies(streams=(stream("body.posture", schemas.POSTURE),)),
    communication=Communication(emits={"pose_checked": STATE}),
)
```

1. Export `SPEC` with `from .behavior import SPEC` in `read_neutral/__init__.py`. Import the package in [behaviors/__init__.py](../src/behavior_controllers/behaviors/__init__.py) and add `read_neutral.SPEC` to the tuple used to build `CATALOG`. Keep code specific to one behavior beside its `behavior.py`. Put reusable handlers and functions in [behaviors/helpers/](../src/behavior_controllers/behaviors/helpers/). For example, the three reminder commands share [ReminderCommand](../src/behavior_controllers/behaviors/helpers/reminder_command.py). Enable the behavior in a profile, then [export that profile](lifecycle.md#offline-explorer) to refresh Explorer. Its description, declared failures, operations, streams and presentation come from the resolved specification. Adding a behavior requires no Explorer JavaScript edits.
2. Add `- read_neutral` under `behaviors` in [the controller profile](../profiles/lamp_noodle/laptop.yaml). Include launch dependencies and any public child behaviors. Both laptop deployments publish `body.posture`.
3. With the robot service running, use the following commands from the controller checkout. Stop the previous controller before running the readiness or serve commands.

```powershell
uv run behaviors check lamp_noodle/laptop
uv run behaviors ready lamp_noodle/laptop
uv run behaviors serve lamp_noodle/laptop
```

4. In a second terminal, start the behavior and inspect the receipt.

```powershell
$api = 'http://127.0.0.1:8765/api/v1'
$run = Invoke-RestMethod -Method Post -Uri "$api/actions/run_behavior" -ContentType application/json -Body '{"name":"read_neutral"}'
$run.result
Invoke-RestMethod -Uri "$api/runs/$($run.run_id)"
```

5. Add deterministic tests for the result, invalid arguments, a missing stream, and a failing read. Check that resources return on failure. For long-running work, test cancellation and timeouts with a fake clock.

### Handler rules

Use `prepare(arguments)` for side-effect-free validation and identity. Use `self.ctx.start(operation, arguments)` in `start` or `poll` to access a required operation. Store the handle in `self.operation` for automatic cancellation in the base `close`. If you override close, release any extra workers and required handles and call the base method as needed. A start failure may leave initialization incomplete.

If the profile lets a behavior lend outputs, implement `suspend(resources)` to stop the affected writes and `resume(resources)` to handle a return or rollback. The framework tracks loans. Read `self.ctx.lent_resources` each poll, as in the [template](../template/handler.py). An operation that needs all outputs can wait for the set to be empty. Independent operations can check their own keys and continue working during a partial loan.

For live data, use `launch_service` from `schema.behavior`. For example, `launch_service(name="producer", handler=Producer, timeouts=Timeouts(ready_s=5), communication=Communication(provides="scene.v1"))` declares a live scene producer. The helper sets ongoing execution and launch-only activation. Expose an `output` property and a fast `ready()` check. A consumer declares `dependencies=Dependencies(services=(ready("producer", "scene.v1"),))` and reads `self.ctx.output("producer")`. See [follow_object](../src/behavior_controllers/behaviors/follow_object/handler.py) for argument validation, target selection, loan handling and how the handler pauses and resumes steering internally. Keep worker-thread observations immutable. Emit controller events from the controller thread.

### Use an optional operation

This example counts distinct camera frames. Every hundredth frame it requests one blink. If the adapter lacks `blink` or the LED is busy, the monitor skips the blink and keeps counting. The example shows the handler and declaration together. Register the example as a root to try it with the lamp adapter.

```python
from behavior_adapter import schemas

from ...runtime.handler import BehaviorHandler
from ...schema.behavior import Behavior, Execution
from ...schema.dependencies import Dependencies, stream
from ..helpers.playback import playback


class Monitor(BehaviorHandler):
    def start(self):
        self.frames = 0
        self.last = None

    def poll(self):
        stamp, _ = self.ctx.latest("camera.rgb")
        if stamp != self.last:
            self.frames += 1
            self.last = stamp
            if self.frames % 100 == 0:
                self.ctx.try_start("blink", {})


SPEC = Behavior(
    name="monitor",
    execution=Execution(type="ongoing", handler=Monitor),
    dependencies=Dependencies(
        streams=(stream("camera.rgb", schemas.BGR8),),
        operations=(playback("blink", availability="optional", acquisition="optional"),),
    ),
)
```

For a continuous effect, first check whether the primary task has finished. Then call `try_start` on each poll while the effect is wanted. Active calls return the same handle. Otherwise the call returns `None` and the controller can start the effect after foreground work. Use `ctx.stop_optional("blink")` to withdraw a pending request, stop an active effect or clear a previous failure before retrying. The runtime handles completion, preemption and exit automatically.

See [optional operations](behavior-contract.md#optional-operations) for eligibility, arbitration and failure handling.

### Validate settings and override them

Use `settings` from `schema.behavior` to declare a closed set of internal parameters. Each property supplies a JSON Schema and a default. `seconds` is shorthand for a strictly positive number. For example, a tracker might declare the following group.

```python
from ...schema.behavior import seconds, settings

configuration = settings(
    fresh_s=seconds(0.5),
    deadband={"type": "number", "minimum": 0, "maximum": 1, "default": 0.015},
)
```

Pass this as `configuration=configuration` on `Behavior`. A handler reads `self.configuration["fresh_s"]`. Settings are copied for each run. Reserve `interface.arguments` for caller input and `interface.result` for the successful result object. Put specific reason codes that callers can act on in `interface.failures`, for example `{"target_lost": "The original track is no longer available."}`. The runtime still reports shared errors such as `resource_busy` and preserves unexpected driver failures.

To tune the laptop profile for a different camera, keep its existing `behaviors` list and add an optional top-level mapping.

```yaml
settings:
  follow_object:
    deadband: 0.025
    fresh_s: 0.4
```

Only enabled behaviors can receive profile settings. Each supplied value replaces one named setting, including a whole list if applicable. Unknown keys, invalid types, out-of-range values and invalid defaults fail resolution before sessions open. Inspect `configuration.schema` for defaults and `configuration.values` for the effective values. The declaration and other profiles keep their own settings. Re-export after changes.

### Choose when to check preconditions

Set `lifecycle=Lifecycle(suspendable=True)` if the handler needs to pause in place, release all reservations and later resume the same run. See [voluntary suspension](behavior-contract.md#voluntary-suspension) for eligibility and the context methods. Ordinary loans work with the default `False`.

Use one `lifecycle.preconditions` tuple. By default a predicate sees the handler just after `prepare(arguments)`. Save a snapshot there if several checks and the reuse key must refer to the same observation. A false predicate fails the request before it can displace another run. Use `check_at=("before_execution",)` for checks that need the reservation or the result of a setup step.

```python
lifecycle=Lifecycle(
    preconditions=(
        Condition("target_unavailable", lambda h: bool(h.matches)),
        Condition("not_neutral", is_neutral, check_at=("before_execution",)),
    ),
)
```

A predicate runs once at each selected checkpoint. To reject a missing target early and check again just before moving, set `check_at=("validation", "before_execution")`. Implement the read-only `refresh()` hook to update the snapshot. The controller invokes it once before the late checks, after setup. It keeps the reuse key from `prepare()`. See [the face checks](../src/behavior_controllers/behaviors/helpers/face_target.py) and [the object checks](../src/behavior_controllers/behaviors/helpers/object_target.py).

Use `on=("success",)` on a postcondition that describes the goal, such as a verified neutral pose after pointing. Omit `on` for guarantees that must hold even after cancellation or failure. A failed check can require assistance, so use a [result schema](behavior-contract.md#field-groups) for malformed return values and [postconditions](behavior-contract.md#checking-the-outcome) for physical state.

### Declare checks that must keep passing

Use `lifecycle.invariants` for conditions that must hold on entry to `RUNNING`, on each active tick including `SUSPENDED`, and before accepting a result. The first check runs **before** `start()`. Initialize any state it needs in `prepare()` or account for startup in the predicate. The [camera workers](../src/behavior_controllers/behaviors/helpers/camera_worker.py) allow time for the first frame, then check the age of each scene.

When a worker publishes data asynchronously, make the checks and the action use the same observation. [Follow object](../src/behavior_controllers/behaviors/follow_object/handler.py) caches one scene for its two tracking invariants and steering, then discards it at each poll, including while motion is lent.

## Set up a dance before playback

[Gangnam](../src/behavior_controllers/behaviors/dance/gangnam.py), [Stayin' Alive](../src/behavior_controllers/behaviors/dance/stayin_alive.py) and [Uptown Funk](../src/behavior_controllers/behaviors/dance/uptown_funk.py) use one [dance declaration](../src/behavior_controllers/behaviors/dance/behavior.py). Each song supplies its name and description.

| Phase | Declaration | What happens |
|---|---|---|
| `PREPARING` | `lifecycle.setup` | Read `body.posture`. If the lamp is away from neutral, start `Call("neutral")` and wait for the child run to succeed. |
| `PREPARING` | `Condition("not_neutral", is_neutral, check_at=("before_execution",))` | Read the pose again. If the neutral flag is false, fail with `not_neutral`. |
| `RUNNING` | `execution.handler` | The SDK capability handler starts the operation with the song's name and polls its handle. |

The dance reserves motion, lighting and audio before setup. Stopping the dance during setup cancels the neutral child. Stopping during playback cancels the song. Neither action starts another move.

Every dance profile must include `neutral`. Its [declaration](../src/behavior_controllers/behaviors/neutral/behavior.py) permits direct starts and child calls. The resolver rejects a missing public child even when the SDK publishes an operation with that name.

## Compose existing behaviors

A condition only observes state. A setup or cleanup action can change it. A child uses the same contract as any other behavior and can itself compose more children. The default maximum child depth is 16, with the root at zero. Override `Runtime(..., max_depth=...)` to adjust it. The resolver rejects cycles even in a conditional branch.

```python
from ...schema.behavior import Behavior, Execution, Timeouts
from ...schema.composition import Call, retry, sequence

SPEC = Behavior(
    name="greet_and_capture",
    execution=Execution(
        composition=sequence(
            Call("acknowledge", on_failure="continue"),
            retry(Call("capture_frame"), attempts=2),
        ),
    ),
    timeouts=Timeouts(execution_s=15),
)
```

To use this example, import `CHILD` and `EXPLICIT` from `...schema.triggers` in both `acknowledge` and `capture_frame`. Import `Activation` from `...schema.behavior` and set `activation=Activation(triggers=(EXPLICIT, CHILD))` on each so they accept parent calls and remain available in Studio. Register `greet_and_capture` and include all three behaviors in the profile. `on_failure="continue"` allows a child execution failure to be skipped. The child must still exist in the plan.

| Step | Completion and result |
|---|---|
| `Call(name, arguments)` | Wait for its receipt and return its result. Use `forward_arguments=True` to forward parent input, then override individual keys with the call's arguments. |
| `sequence(*steps)` | Execute in order and return the final result. A required failure stops the sequence. |
| `parallel(*steps)` | Drive branches together. Return `results` in declaration order. Required failures cancel siblings except during [faulted cleanup or recovery](behavior-contract.md#failure-and-health), when independent branches can finish within the exit deadline. |
| `race(*steps)` | First success wins. Cancel the remaining branches and wait for their cleanup. Fail when all fail. |
| `when(condition, step)` | Evaluate once, skip with an empty result if false. |
| `fallback(*steps)` | Try alternatives in order until one succeeds. |
| `retry(step, attempts=n)` | Up to n total attempts, yielding to the controller between retries. |
| `loop(step, while_true=condition, limit=n)` | Check the condition each time, execute at most n times, return the last result or an empty object. |

Call `retry` only for operations where repeating a partial attempt is acceptable. Each attempt has a distinct child ID. Cancellation drains descendants before releasing parent resources. A failed child is recorded under `cause`. The [lifecycle tests](../tests/test_lifecycle.py) cover nested causes and cancellation.

### Pass results between children

Use a sequence when a later child needs an earlier result. The example assumes an application-defined `analyze_image` handler accepting `image` and a child-enabled `capture_frame`. Both must be declared and enabled for this example. The stock capture behavior accepts direct requests only.

```python
from ...schema.composition import Call, ResultRef, sequence

steps = sequence(
    Call("capture_frame", save_as="photo"),
    Call("analyze_image", inputs={"image": ResultRef("photo", ("data_base64",))}),
)
```

Pass `steps` to `Execution(composition=steps)`. Each child can be a Python handler or another composition. For custom work between calls, put it in a handler child so it gets the usual argument checks, resource grant, cancellation and receipt. Use `when` for a predicate, or lifecycle setup and cleanup around a main handler.

- `save_as` names the result of a required call directly inside a sequence. Reusing a visible name, referencing a future call or capturing a call with `on_failure="continue"` is rejected at resolution.
- A later sibling or its descendants can read the value. Nested sequences, parallel branches, repetitions and lifecycle stages keep their own bindings. A sequence returns its final step's result.
- `ResultRef("photo")` passes the whole result. A path selects object fields by name and array elements by nonnegative index. A missing path fails with `missing_child_result` before the child starts.
- Forwarded parent arguments can be overridden by literals or inputs. A literal and an input cannot set the same argument. The child validates the assembled object at invocation.
- `on_failure="fail"` propagates the failed child receipt. `"continue"` records `child_failed_continued:<name>` and returns an empty object on an ordinary child failure. It never bypasses a controller fault or relaxes the child's resource requirements.

## Choose triggers

Import the trigger constants and factories from [schema/triggers.py](../src/behavior_controllers/schema/triggers.py). Pass one of the tuples below as `activation=Activation(triggers=...)`. It replaces the default triggers.

| Declaration | Effect |
|---|---|
| `(EXPLICIT,)` | Default. Studio and other API clients can start the behavior directly through `POST /api/v1/actions/run_behavior`. |
| `(EXPLICIT, CHILD)` | Allow direct starts and calls by parents. The dances call `neutral` this way. |
| `(CHILD,)` | Private to compositions. The resolver includes the behavior when an enabled parent calls it. |
| `(LAUNCH,)` | Singleton ongoing service. Supply a positive `timeouts.ready_s`. Override `ready()` to test worker readiness. |
| `(on_event("pose_checked", source="read_neutral"),)` | Receive the example handler's payload as the argument object. Set the receiver's `interface.arguments` schema to accept it. Omit source to accept any producer of that name. |

An emitted event starts an independent root on a controller dispatch pass. It does not keep the producer alive. Its payload must satisfy the producer's event schema and is validated again against the receiver's input schema. Delivery is queued to avoid recursive calls. When a general subscription and a source-specific subscription both match, the receiver gets one start attempt per event. A behavior name already in the causal path is skipped, and the queue holds at most 1,024 pending events. Receipt entries such as `acquiring` and `returned` are diagnostics. Only `ctx.emit` publishes an event.

### Receive observations and request work

Use [`ctx.can_trigger_actions`](behavior-contract.md#permission-to-start-independent-actions) before consuming a one-time opportunity such as a greeting. Keep collecting the observations needed by `ready()`. The runtime checks permission both when an event is published and when it is dispatched. An event published during wake cannot start a behavior even if wake completes on that same tick. Only listeners declared with `continue_during_rest=True` can receive such observations.

An ongoing handler can declare `communication=Communication(listens=(on_event("face_alert"),))` separately from its start triggers. Drain `self.ctx.observations()` in `poll()`, including during suspension. The inbox retains 64 recent observations. Each includes an event name, source, source run ID, capture time, payload and causal path. One matching observation is delivered per active run. Queued observations expire with the run.

A profile grants a launch service access to independent commands. The resolver checks both ends and exports the targets in `communication.delegates`. The service discovers them with `self.ctx.commands()`.

```yaml
delegations:
  - source: voice_session_live
    targets: [acknowledge, set_reminder]
  - source: scheduler
    targets: [point_at_object]
```

Include all referenced behaviors in the profile. Submit a named request on the controller thread with `ticket = self.ctx.request(name, arguments, call_id)`. This defaults to an automatic action. Pass `authority="explicit"` for a human command and `authority="background"` for discretionary work that yields to foreground tasks. The controller checks profile permissions in every case. A lifecycle block at submission returns a failed ticket immediately. Queued tickets return `None` from `ticket.receipt()` until dispatch, when the controller rechecks permission. Blocked requests never replay after wake. The new root has independent claims, a source run ID and a call ID. Reusing a run preserves its original source and call ID. See [voice tools](../src/behavior_controllers/behaviors/helpers/voice/behavior_execution.py).

### Start a behavior after an idle period

The [idle scheduler](../src/behavior_controllers/behaviors/scheduler/behavior.py) starts at launch. It calls `ctx.free_period_for("idle_motion")` to track how long all required outputs have been free and emits `idle_motion_due` when the wait ends. [Idle motion](../src/behavior_controllers/behaviors/idle_motion/behavior.py) declares `on_event("idle_motion_due", source="scheduler")` and checks that the same idle period is still active before moving.

`ctx.free_period_for(name)` returns `None` if the behavior is absent, has no required outputs or any of those outputs is occupied. A release on any output changes the generation. `ctx.foreground_busy_for(name)` checks the same required write claims for foreground ownership, ignoring optional effects and yielding idle work. Both queries use the resolved behavior, so callers need no operation names or device keys. In a precondition, `ctx.outputs_free()` checks all the current behavior's required writes, including conflicts with optional effects. Teaching a place uses this to avoid disturbing any active drive.

## Extending the behavior contract itself

A new handler, condition, configuration value or composed behavior normally needs no framework changes. Change the contract when multiple behaviors need a new shared guarantee.

1. Define the field or type under [schema](../src/behavior_controllers/schema/). Use an explicit unit, a meaningful default and a stable public name. Decide how existing declarations migrate.
2. In [validation.py](../src/behavior_controllers/runtime/validation.py) reject unsupported combinations and describe the public data without leaking callbacks. In [dependency_resolver.py](../src/behavior_controllers/runtime/dependency_resolver.py) include any new child edges and physical claims before cycle detection and startup.
3. Implement enforcement in the module that owns it. Use [lifecycle.py](../src/behavior_controllers/runtime/lifecycle.py) for phase transitions, [composition.py](../src/behavior_controllers/runtime/composition.py) for child policies, [resource_manager.py](../src/behavior_controllers/runtime/resource_manager.py) for grants or [events.py](../src/behavior_controllers/runtime/events.py) for event delivery.
4. Define outcomes on validation failure, cancellation, timeout and cleanup failure. Update receipts, [HTTP routes](../src/behavior_controllers/api.py), the dashboard and this documentation in the same change.
5. Test the declaration through `resolve`, inspect the JSON plan and run the behavior with mocks. Add a negative test that would fail if the field were silently ignored. Run `uv run --inexact python -m unittest discover -s tests -v` and, for dashboard changes, `uv run --inexact --with playwright python scripts/browser_smoke.py`.
