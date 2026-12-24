# The lifecycle of a behavior

Imagine the lamp is looking down at your desk. You press **Dance gangnam**. Before the music starts, the lamp straightens up. Press Play when it's already upright in its neutral pose and it skips that move. Why does the same button do two different things?

A **behavior** is the recipe. A **run** is one attempt to follow it. The [dance recipe](../src/behavior_controllers/behaviors/dance/behavior.py) checks the lamp's pose each time.

| Question to remember | Where to look in this guide |
|---|---|
| How do I inspect a behavior or a run? | [Explorer](#explore-a-behavior) and [Behavior trace](#read-a-run-in-studio) |
| Who can start it? | [Start permissions](#start-permissions) |
| When is the work done? | [Execution type](#execution-type) |
| What must happen before, during and after? | [Lifecycle](#lifecycle) |
| How can it use other behaviors? | [Child steps](#child-steps) and [how to choose one](#choosing-a-step) |
| What does it need and what does it give back? | [Inputs, outputs and dependencies](#inputs-outputs-and-dependencies) |
| When does the lamp greet me or move on its own? | [Automatic behaviors](#automatic-behaviors-in-the-laptop-profile) |
| What if something else is running? | [Concurrency and resource policy](#concurrency-and-resource-policy) |

## Start permissions

Think of each trigger as a different way to press Play.

| Trigger | Who starts the run? | Lamp example |
|---|---|---|
| `explicit` | You, through Studio or an API client. This is the default. | Press **Dance gangnam**. |
| `child` | A parent behavior that calls this one and waits for it. | The dance calls **Neutral**. |
| `launch` | The controller when the profile starts. | **Detect objects** starts once and stays available to other behaviors. |
| `event` | A named event starts an independent run with the event data as its arguments. | `face_alert` can start **Greet person**. `idle_motion_due` can start **Idle motion**. |

The laptop profile uses all four. **Neutral** and **Droop** accept both `explicit` and `child`. You can start them yourself, or another behavior can call them. A `launch` service has one instance and accepts no other triggers. Other behaviors can run alongside it.

## Execution type

| Type | When is it done? | Example |
|---|---|---|
| `immediate` | The handler must give an answer the first time the controller asks for a result. | **Capture frame** returns the current image or fails. |
| `finite` | It has a natural finish line. | **Acknowledge** finishes after the requested number of nods (three by default). A dance finishes when playback ends. |
| `ongoing` | It normally keeps working until stopped. | **Follow object** keeps steering as the target moves. |

Start and finish are separate choices. **Follow object** and **Detect objects** are both ongoing. You or an object alert can start the first. The controller launches the second at startup. A time limit is another choice. The dances allow 60 seconds including the wait for resources and setup.

## Lifecycle

Most preconditions run before the controller reserves resources. **Follow object** checks for one fresh match before it can interrupt idle motion. A dance needs to move first, so it marks its pose check with `check_at=("before_execution",)`. Explorer shows these as **Preconditions** and **Before execution**. Pointing and greeting appear at both checkpoints because a target can change during acquisition.

| When | Field | Question | Example |
|---|---|---|---|
| Before acquisition | `lifecycle.preconditions` | Can I request resources? | Check that exactly one matching object is visible in a fresh frame. |
| With resources held | `lifecycle.setup` | What should I change? | Move to neutral if needed. |
| After setup | `lifecycle.preconditions` with `check_at=("before_execution",)` | Did I get there? | Read the pose again. If it isn't neutral, fail with `not_neutral` before music starts. |
| During | `lifecycle.invariants` | What must stay true on every controller tick? | Follow object must retain the original track and see at most one matching object. |
| After | `lifecycle.cleanup` | What should I do on the way out? | A dance could return to neutral, even after cancellation. |
| After | `lifecycle.postconditions` | Did I leave the lamp as promised? | Check that it actually reached neutral. |
| If that check fails | `lifecycle.recovery` | What corrective action can I try once? | If another move is appropriate, request neutral again and recheck the pose. |

Seven behaviors in the laptop profile have preconditions. Follow object, Point at object, Greet person and Idle motion check before acquisition. Point at object and Greet person check again after acquisition. The three dances check after setup. Neutral makes a good **precondition** and a terrible **invariant** for a dance. The first dance move would break the rule.

### What must stay true while a behavior runs?

Select one of these behaviors in Explorer and follow the loop from **Invariants** back to **Execution**.

- **Follow object** needs exactly one visible match to start. Once running, it can tolerate a brief gap. It pauses steering if the target disappears or its observation is over 0.5 seconds old. Losing the original track or going more than one second without seeing it ends the run with `target_lost`. Multiple matches end the run with `ambiguous_target`. These checks continue in **Suspended** while another behavior borrows motion.
- **Detect objects** and **Detect face** need a scene at most two seconds old. An empty scene is valid. During wake, the detectors start alongside voice. The controller waits for fresh scenes and a ready voice session together. Voice retries microphone reads briefly from the live edge during wake. Once awake, a stalled feed fails the launch service with `detector_stalled` and faults the controller.

An invariant failure appears as `INVARIANT_FAILURE` in the receipt. For example, two bottles at the time of a follow request fail a precondition. A second bottle appearing during tracking fails an invariant.

### What happens when I press Stop?

1. **Before setup**, the controller validates the request and reserves motion, light and audio. If it never gets the resources, there is nothing to clean up.
2. **During setup**, Stop cancels the active neutral move. **During playback**, Stop cancels the song. Neither path commands another move back to neutral.
3. **On the way out**, the controller stops outstanding children and closes the handler. It then runs any declared cleanup and postconditions before releasing resources. This also happens on success or failure after acquisition. The two behaviors with declared `lifecycle.cleanup` steps are `point_at_object` and `rest`. The dances rely on their handlers to stop playback.

Each final check can select success, failure or cancellation with `on`. The default covers every acquired exit. Pointing checks the neutral pose on success. Explorer skips that decision if the request fails before execution. Expand **Run details** in the execution card to see applicable limits, settings, result fields and failure reasons.

Recovery is specifically for a failed final check. If recovery restores the promised state, the run still reads `FAILED` with `recovered: true` and controller health normally becomes `DEGRADED`. If the check remains unresolved or there is no recovery, the controller requires assistance and blocks new work.

## Child steps

Think of a dance as a parent asking another behavior to do one job. Here's the setup from all three dances, formatted across lines.

```python
lifecycle=Lifecycle(
    setup=when(
        Condition("needs_neutral", lambda h: not is_neutral(h)),
        Call("neutral"),
    ),
    preconditions=(Condition("not_neutral", is_neutral, check_at=("before_execution",)),),
)
```

Read it aloud as **“If I'm away from neutral, run Neutral and wait for it.”**

- **Already neutral?** Skip the call. The dance still checks its precondition.
- **Away from neutral?** Start a child run with its own ID. If it succeeds, check the pose again. If the required child fails, skip playback and start finalization.

The laptop profile grants `child` permission to **two** behaviors, `neutral` and `droop`. **Five** behaviors use both `call` and `when`. The three dances conditionally call `neutral` during setup. `point_at_object` and `rest` conditionally call it during cleanup. `rest` also calls `droop` during setup. The same child steps can go in setup, cleanup, recovery or the main `execution.composition`. A `execution.handler` implements the main work in Python instead.

### Choosing a step

The remaining examples illustrate possible designs. Only `call` and `when` appear in the laptop profile today.

| Step | Read it as | What happens |
|---|---|---|
| `call` | **Do this.** | `Call("neutral")` starts a child and waits for its result. |
| `when` | **Only if needed.** | Check once. A false condition skips the step successfully. A failed precondition would stop the run. |
| `sequence` | **First A, then B.** | Straighten up, then take a picture. A required failure stops the sequence. The last step supplies the result. |
| `parallel` | **I need both.** | Play a chime and flash a light together. A required failure normally cancels the remaining work. During a controller fault, independent cleanup and recovery branches can finish within the exit deadline. |
| `race` | **Either will do.** | Wait for a button press or a voice command. First success wins and cancels the rest. One failure leaves the other in play. |
| `fallback` | **Try plan B if A fails.** | Try the main camera first. Only try a backup if the first fails. |
| `retry` | **Try the same thing again on failure.** | `attempts=3` allows three attempts in total. Stop on the first success. |
| `loop` | **Keep doing it while needed.** | Take another picture while the subject is visible, up to a limit. Check before each pass, even the first. |

Child calls can pass inputs, name results and handle failures. See [passing results](adding-a-behavior.md#pass-results-between-children).

| Option | What it changes | Example |
|---|---|---|
| `on_failure="continue"` | An ordinary child failure returns an empty result and the parent continues. Controller faults still stop the run. | A greeting can skip a failed chime and still wave. |
| `save_as="photo"` | Keep a successful result for later siblings in this sequence. | Save a captured frame. |
| `inputs={"image": ResultRef("photo", ("data_base64",))}` | Bind a result field to a child argument. | Send the image to an analysis handler. |
| `forward_arguments=True` | Copy the parent's input into the call. Values set directly on the call override matching keys. | A parent that receives `{"object": "bottle"}` can pass it to a child that accepts `object`. |

**Quick test.** Want to take three photos even if the first one works? Use a `loop` with a limit of three and a condition that stays true. Want one good photo with up to three chances? Use `retry`. A failed required step stops a loop. A successful step stops a retry.

### Putting steps together

Suppose you add two camera behaviors that accept child calls. You want one photo. Give the main camera two chances before trying the backup.

```python
execution=Execution(
    composition=fallback(
        retry(Call("main_camera"), attempts=2),
        Call("backup_camera"),
    ),
)
```

If the first call works, you're done. If both main attempts fail normally, the backup gets one turn. Using `race` instead would let the backup compete from the start. Only retry work whose effects you can safely repeat.

Children need `child` permission even when the parent can continue after a failure. Two parallel children cannot both write to the same motor. See [Compose existing behaviors](adding-a-behavior.md#compose-existing-behaviors) for the Python syntax.

## Inputs, outputs and dependencies

Follow a bottle to see how data moves between behaviors.

- **Inputs** answer “What do I want this time?” **Follow object** accepts custom arguments such as `{"object": "bottle"}`. Its `configuration` sets reusable rules such as how fresh a detection must be.
- **Dependencies** answer “What do I need?” **Detect objects** needs a camera feed (`streams`) and a detector file (`model`). **Follow object** needs the detector to stay ready (`ready`) and permission to aim the lamp (`operations`).
- **Outputs** answer “Who needs the answer, and when?” A detector uses `communication.provides` to publish live tracks. A behavior that declares an event in `communication.emits` can trigger a separate run. Result constraints (`interface.result`) check the final answer, such as the number of nods returned by **Acknowledge**.

## Automatic behaviors in the laptop profile

The [laptop profile](../profiles/lamp_noodle/laptop.yaml) starts five services when awake. These are two camera detectors, the scheduler, `music_session` and [voice_session_live](behavior-studio.md#automatic-behaviors-and-voice). Each uses [`launch_service()`](../src/behavior_controllers/schema/behavior.py) to declare an ongoing behavior with a launch trigger and a readiness timeout. The controller runs each through the standard behavior lifecycle.

The detectors publish their latest observations. Greet person and Point at object use the [face](../src/behavior_controllers/behaviors/helpers/face_target.py) and [object](../src/behavior_controllers/behaviors/helpers/object_target.py) helpers to check for one fresh target before requesting motion. Both actions check again just before moving, since the target can change while they wait. These checks run inside the action and require no separate behavior or voice tool call.

```mermaid
flowchart LR
    camera[camera.rgb] --> objects[detect_objects]
    objects -->|live tracks| follow[follow_object]
    objects -->|object_alert| follow
    follow -->|object_follow_started| voice
    objects -->|live tracks| point[point_at_object]
    camera --> face[detect_face]
    face -->|latest scene| greet[greet_person]
    face -->|face_alert requests a greeting| greet
    face -->|same alert| voice[voice_session_live]
    mic[audio.input] --> voice
    voice -->|completed tool call| controller[Controller]
    controller -->|requested dance| dance[Dance]
    controller -->|receipt and outcome| voice
    follow -.->|lends motion| dance
    voice -.->|lends speaker| dance
    voice -.->|lends speaker| music[play_music]
    music -.->|lends speaker| dance
    scheduler -->|idle_motion_due| idle[idle_motion]
```

### When the lamp sees a face

[Detect face](../src/behavior_controllers/behaviors/detect_face/model.py) samples about five times per second. It emits one `face_alert` after at least 0.5 seconds of continuous frontal detection. Turning sideways can keep the same encounter active. Another alert requires three seconds of observed absence followed by a new frontal detection period. Duplicate frames are ignored. A gap longer than one second resets both timers, so missing camera data cannot count as time away.

| Reaction | What the lamp checks |
|---|---|
| **Greet person** | An alert requests a greeting. The lamp needs exactly one frontal face in a scene at most one second old. It checks before asking for motion and again before moving. The SDK projects the target into the lamp's base frame, turns toward it, blinks and returns to neutral. |
| **Voice session** | The active conversation receives the same alert even if the greeting cannot start. It reports speaker availability and drops alerts older than two seconds. |

### When the lamp sees a book

[Detect objects](../src/behavior_controllers/behaviors/detect_objects/behavior.py) checks the labels in `alert_objects` in priority order. The list currently contains only `book`. Exactly one book must be visible for at least 0.75 seconds. Two books reset that timer. Other object types and old tracks retained during an occlusion do not count. A simultaneous face alert gets the first chance to greet. While foreground motion is busy, the detector waits for a fresh qualifying scene. Optional sway leaves the detector free to request an automatic follow.

The detector emits `object_alert` with `{"object": "book"}`. **Follow object** checks the current scene and aims at the book using the existing brightness. Only the first accepted aim of an automatic follow emits `object_follow_started`. The voice session forwards one `object_alert` notice to the conversation if the run is still running and the notice is at most two seconds old. This lets the lamp acknowledge the book without requesting another movement.

Following ends if a second book appears, the original track is lost or someone stops the run. The [encounter](../src/behavior_controllers/behaviors/detect_objects/encounters.py) stays latched across track changes. The detector must observe no books for three seconds before another automatic start. A gap over one second resets the timing evidence. A manual follow of the book also suppresses automatic restarts during that encounter.

### When motion is free

The [scheduler](../src/behavior_controllers/behaviors/scheduler/behavior.py) watches the write resources claimed by `idle_shift` without reserving them. After 60 uninterrupted seconds of free motion it emits one `idle_motion_due` event for a 5–10 second movement. If the last owner was Idle motion, the next delay is randomly chosen from 30–60 seconds.

Each free period has a generation number. [Idle motion](../src/behavior_controllers/behaviors/idle_motion/behavior.py) checks that number before acquiring motion. If another action took and released motion after the event was queued, the old event fails with `stale_idle_period`.

## Concurrency and resource policy

**Same behavior twice?** The default is one instance. At capacity, `reject` refuses a duplicate, `reuse` shares an equivalent run, `replace` cancels the old run and `queue` waits in order. Raising `max_instances` allows multiple instances if their resources permit it. Ask to follow the same bottle twice and `reuse` gives you the same run ID.

**Different behaviors need the same motor?** While following a bottle, press **Acknowledge**. The [laptop profile](../profiles/lamp_noodle/laptop.yaml) permits a loan from Follow to Acknowledge. Open **Lend to** in Follow object or **Borrow from** in Acknowledge to see which way motion control travels. With the default settings, the lamp nods three times, then returns motion so tracking can resume. Both runs stay separate.

Other options include waiting for a required resource (`wait`) or interrupting the owner. A profile interruption cancels the owner and requires a directional `interrupts` rule. Automatic starts need the rule to include `automatic: true`. Without an applicable policy a busy required resource can block the request with `resource_busy`.

**Can one effect stop while the rest of the behavior keeps running?** A root handler can declare an [optional operation](behavior-contract.md#optional-operations). For example, `play_music` requests sway with `ctx.try_start("sway", {})`. A greeting or automatic book follow can take motion while the audio continues. Playback requests sway again when motion becomes available. Studio shows the grant, release and any effect failure. An unused declaration has no effect on movement or lighting.

If a foreground action needs motion and the LED, idle motion waits while the action acquires both, even when only the LED is busy. If the action times out without moving the lamp, the original idle opportunity is still valid. If the action takes motion, releasing it starts a new free period.

If idle motion comes due on the same tick as an optional effect, the controller tries the effect first. When the effect gets motion, the lamp skips the idle movement. If the effect needs both motion and the LED and the LED is busy, idle motion can still start.

If idle motion is already running and is the only thing blocking an effect, the controller requests cancellation. The handler can request the effect again on its next poll. While optional motion is held the scheduler sees a busy motor. Releasing it starts a fresh idle period.

**What if a lender stops first?** The borrower keeps its grant until it releases the output. A closed handler receives no return callback. Resolution rejects loans that could leave any cleanup or recovery child without a required resource.

**What if the borrower cannot stop?** If Acknowledge fails to stop the nod, the controller reports `ASSISTANCE_REQUIRED`, clears the loan and cancels Follow. Tracking cannot restart on the next tick. A failed start with a clean exit can safely return motion to Follow.

**Can cleanup move the lamp after a failed stop?** If Point at object cannot confirm that aiming stopped, its Neutral child fails with `unsafe_output` before issuing another motion command. A parallel cleanup branch can still reset an independent output such as the LED. The controller keeps the fault even if that reset succeeds.

See [scheduling competing behaviors](future-improvements.md#scheduling-competing-behaviors) for the same-tick greeting and reminder example and when to consider priority ordering.

### Which behavior gets control

The origin identifies the requester. Authority travels with the run and its children. It controls which resource rules apply. A request still passes lifecycle checks, device readiness, acquisition and cleanup.

| Authority | Typical sources | When claims overlap |
|---|---|---|
| `explicit` | Studio, API, voice acting for a person | Can use declared loans, replacements and interruptions. |
| `automatic` | A detector, scheduler or routine | Can use automatic interrupt rules. |
| `background` | Autonomy | Can borrow only under a loan with `background: true`. |

Explicit and automatic requests take precedence over conflicting background work. Optional writes can pause and return. An allowed loan suspends a lender until the borrower returns control. Otherwise a conflicting background owner must finish cancellation before acquisition. Yielding idle events still defer to optional work. A human command confers no bypass for unsafe outputs, rest or failed cleanup. Independent resources can run concurrently.

A human cancellation is an additional input to [autonomy](microduck.md#autonomy-in-studio) when enabled. Interruptions and resource transfers carry their own reasons. The runtime does not depend on a particular decision service.


These examples use the [laptop profile's rules](../profiles/lamp_noodle/laptop.yaml). A request can come from Studio, the API or a service such as [voice](communication.md#voice-sessions-and-permissions) or the scheduler.

| Incoming request | Current owner | Result |
|---|---|---|
| User requests a gesture or greeting | Follow object | The gesture borrows motion if it can acquire all its other resources. |
| Automatic greeting | Follow object | Tracking continues. The new request fails with `resource_busy`. |
| Play music | Voice session | Playback borrows the speaker. Voice keeps the microphone. Search needs no loan. |
| Play music | Follow object | Audio starts while tracking continues. Sway waits for motion to become free. |
| Set light | Play music | Music leaves the LED free. Playback and sway continue. |
| Greeting, gesture or book follow | Play music | Sway yields motion. Playback continues on the local Soloist receiver. |
| User requests a dance | Play music | The dance borrows the speaker from music and takes motion from sway. Music resumes on return. |
| User requests a dance | Music paused by the user | The dance borrows the speaker from voice and returns it to voice. Music stays paused until the user requests resume. |
| User requests a dance | Voice session and Follow object | The dance borrows the speaker and motion together. If tracking loses the target during the dance, only voice resumes. |
| Greeting, including an automatic one | Idle motion | A valid greeting interrupts idle motion and waits for release. A missing face fails the first check and leaves idle motion alone. |
| Automatic book follow | Idle motion | A fresh, unambiguous book can interrupt idle motion. |
| User requests a dance | Greeting or Idle motion | The dance interrupts the current owner and waits for release. |
| User requests Neutral, Stand or Droop | Follow, dance, gesture or Idle motion | The new action interrupts the conflicting owner and waits for release. |
| User requests Set light | Blink or Pulse | The light effect ends before the new setting takes effect. |

Use [control_music](api.md#music-requests) to change volume, pause, resume, navigate tracks or seek within the current selection. A confirmed user pause [voluntarily suspends](behavior-contract.md#voluntary-suspension) the run and stops the playback stall timer. It releases sway and the speaker, returning audio to voice when present. Resume must acquire the speaker again before sending a play command. Queued commands stay bound to the session that received them.

To start a new selection, stop the current session first. A second `play_music` request returns `already_running`. Stop, rest and shutdown end both playback and sway. The runtime returns the speaker to an active voice session only after it confirms playback has stopped. If it cannot confirm release, the controller [faults](behavior-contract.md#failure-and-health).

See [resource ownership](behavior-contract.md#resource-ownership-and-concurrency), the [voice tests](../tests/test_noodle.py) and the [music handoff tests](../tests/test_music.py).

## Explore a behavior

Open **Explorer** in Behavior Studio or visit [the lifecycle explorer](http://127.0.0.1:8765/explorer) while the controller runs. The page shows a read-only snapshot of the resolved profile. Reload after restarting the controller. Use **Behavior trace** in Studio to see what actually happened in a run.

Explorer reads descriptions, lifecycle checks, failure messages and dependencies from the resolved specifications. **Run details** shows the configuration values for this profile. Select a behavior and follow **Run flow** from top to bottom. **Step through** lets you try choices without sending commands to the robot. Use **Back** to change one decision or **Reset** to see the whole flow again.

- In **Follow object**, choose **Fail** at the preconditions to see why a rejected request leaves resources alone. Use **Back** and choose **Pass** to follow a successful start. An invariant failure during tracking leads to cleanup and release.
- In **Dance gangnam**, follow **Neutral** under **Setup** to see how a child uses its parent’s resources. Return via the breadcrumb. The dance checks the pose even when it skips the move.
- In **Follow object**, choose **Lend** during execution. Tracking checks continue while another behavior uses motion. Compare **Return and resume** with **Interrupt**, which sends the run to cleanup.
- In **Play music**, the speaker is required. The lamp can keep playing if another behavior needs the optional motion used for sway.

Open a branch beside a step to see the behaviors involved. On a phone the branches sit directly below that step. **Expand all** shows all branches together.

- **Triggers** shows how a request arrives. For example, **Follow object** can start directly or when **Detect objects** emits `object_alert`. In **Step through**, choose a trigger to follow its path. An event can use only interruptions marked automatic and cannot borrow resources.
- **Acquire resources** shows required access. **Borrow from** and **Can interrupt** explain how to get a busy resource. **If busy** lists potential conflicts, including behaviors that have no permission to interrupt one another.
- **Execution** shows **Lend to**, **Interrupted by** and **Optional effects** when the profile allows them. Expand **While running** to see events and other actions the behavior can request.

### Offline Explorer

Choose a profile explicitly. Explorer reads the adjacent `<config>.manifest.json` snapshot generated by the SDK. All shipped profiles include snapshots. Install the controller and, for profiles using object detection, the detector model files. No service, robot SDK, device or API key is required.

```powershell
uv run python scripts/render_behavior_diagram.py lamp_noodle/laptop
uv run python scripts/render_behavior_diagram.py so101/laptop
uv run python scripts/render_behavior_diagram.py microduck/companion
uv run python scripts/render_behavior_diagram.py microduck/soccer --output build/microduck-soccer-explorer.html
uv run python scripts/render_behavior_diagram.py turtlebot3/companion
```

Open the generated HTML in a browser. The export also writes a [resolved YAML](behavior-contract.md#reading-a-resolved-behavior) file for each behavior and a `resources.yaml` index beside the HTML under `resolved/<robot>/<config>/`. Rerun the command and refresh the browser after changing a behavior or profile. If validation fails, the previous page stays available.

Each command writes `build/<robot>-explorer.html`, such as `build/so101-explorer.html`. Use `--output PATH` to keep separate exports for multiple configurations of the same robot.

You can pass a YAML path instead of the deployment name. Use `--manifest PATH` to select an exported inventory, `--discover` to query a running service or `--model PATH` for a different model.

## Read a run in Studio

Use **Explorer** to see what *could* happen. Open **Behavior trace** to see what *did* happen. Compare two dance starts with different initial poses and look for the extra Neutral child.

The **phase** tells you what the controller is doing now. The **status** tells you the outcome. A run can still show `RUNNING` in `FINALIZING` while it gives resources back. At `TERMINATED`, look for `SUCCESS`, `CANCELLED` or `FAILED` and read the reason.

For the full [phase diagram and failure rules](behavior-contract.md#one-run-from-request-to-receipt), see the contract. To build your own, start with [Adding a new behavior](adding-a-behavior.md).
