# The lifecycle of a behavior

Imagine the lamp is looking down at your desk. You press **Dance gangnam**. Before the music starts, the lamp straightens up. Press Play when it's already upright in its neutral pose and it skips that move. Why does the same button do two different things?

A **behavior** is the recipe. A **run** is one attempt to follow it. The [dance recipe](../src/behavior_controllers/behaviors/dance/behavior.py) checks the lamp's pose each time.

| Question to remember | Where to look in Explorer |
|---|---|
| Who can start it? | [Start permissions](#start-permissions) |
| When is the work done? | [Execution type](#execution-type) |
| What must happen before, during and after? | [Lifecycle](#lifecycle) |
| How can it use other behaviors? | [Child steps](#child-steps) and [how to choose one](#choosing-a-step) |
| What does it need and what does it give back? | [Inputs, outputs and dependencies](#inputs-outputs-and-dependencies) |
| What if something else is running? | [Concurrency and resource policy](#concurrency-and-resource-policy) |

**Reading the numbers.** In **Explorer → Contract usage**, each number counts behaviors that declare a feature, including defaults and private children. In the [laptop profile](../profiles/lamp_noodle/laptop.yaml), `setup 3` means three dances declare setup. A single dance can run a hundred times and that number stays three. **In use** hides zero counts. **Overrides** also hides the default features. **Available** shows the whole checklist and **Unused** shows only zero counts.

## Start permissions

Think of each trigger as a different way to press Play.

| Trigger | Who starts the run? | Lamp example |
|---|---|---|
| `explicit` | You, through Studio or an API client. This is the default. | Press **Dance gangnam**. |
| `child` | A parent behavior that calls this one and waits for it. | The dance calls **Neutral**. |
| `launch` | The controller when the profile starts. | **Detect objects** starts once and stays available to other behaviors. |
| `event` | A named event starts an independent run with the event data as its arguments. | `face_alert` can start **Greet person**. `idle_motion_due` can start **Idle motion**. |

The laptop profile uses all four. **Neutral** accepts both `explicit` and `child`, so you can run it yourself or let a dance call it. A `launch` service has one instance and accepts no other triggers. Other behaviors can run alongside it.

## Execution type

| Type | When is it done? | Example |
|---|---|---|
| `immediate` | The handler must give an answer the first time the controller asks for a result. | **Capture frame** returns the current image or fails. |
| `finite` | It has a natural finish line. | **Acknowledge** finishes after three nods. A dance finishes when playback ends. |
| `ongoing` | It normally keeps working until stopped. | **Follow object** keeps steering as the target moves. |

Start and finish are separate choices. **Follow object** and **Detect objects** are both ongoing. You start the first. The controller starts the second. A time limit is another choice. The dances allow 60 seconds including the wait for resources and setup.

## Lifecycle

Most preconditions run before the controller reserves resources. **Follow object** checks for one fresh match before it can interrupt idle motion. A dance needs to move first, so it marks its pose check with `after_setup=True`. Explorer shows the first kind under **Validating** and the second under **Preparing**.

| When | Field | Question | Example |
|---|---|---|---|
| Before acquisition | `preconditions` | Can I request resources? | Check that exactly one matching object is visible in a fresh frame. |
| With resources held | `setup` | What should I change? | Move to neutral if needed. |
| After setup | `preconditions` with `after_setup=True` | Did I get there? | Read the pose again. If it isn't neutral, fail with `not_neutral` before music starts. |
| During | `invariants` | What must stay true on every controller tick? | Follow object must retain the original track and see at most one matching object. |
| After | `cleanup` | What should I do on the way out? | A dance could return to neutral, even after cancellation. |
| After | `postconditions` | Did I leave the lamp as promised? | Check that it actually reached neutral. |
| If that check fails | `recovery` | What corrective action can I try once? | If another move is appropriate, request neutral again and recheck the pose. |

In the laptop profile, **Contract usage** counts seven behaviors with preconditions. Follow object, Greet person, Locate face and Idle motion check before acquisition. The three dances check after setup. Neutral makes a good **precondition** and a terrible **invariant** for a dance. The first dance move would break the rule.

### What must stay true while a behavior runs?

**Contract usage** lists three behaviors under `invariants`. Select one to inspect the checks in **Running**.

- **Follow object** needs exactly one visible match to start. Once running, it can tolerate a brief gap. It pauses steering if the target disappears or its observation is over 0.5 seconds old. Losing the original track or going more than one second without seeing it ends the run with `target_lost`. Multiple matches end the run with `ambiguous_target`. These checks continue in **Suspended** while another behavior borrows motion.
- **Detect objects** and **Detect face** wait for their first frame under their startup deadlines. After that, each needs a scene at most two seconds old. An empty scene is valid. A stalled feed fails the launch service with `detector_stalled` and faults the controller.

An invariant failure appears as `INVARIANT_FAILURE` in the receipt. For example, two bottles at the time of a follow request fail a precondition. A second bottle appearing during tracking fails an invariant.

### What happens when I press Stop?

1. **Before setup**, the controller validates the request and reserves motion, light and audio. If it never gets the resources, there is nothing to clean up.
2. **During setup**, Stop cancels the active neutral move. **During playback**, Stop cancels the song. Neither path commands another move back to neutral.
3. **On the way out**, the controller stops outstanding children and closes the handler. It then runs any declared cleanup and postconditions before releasing resources. This also happens on success or failure after acquisition. That's why `cleanup 0` can coexist with a working Stop button.

Recovery is specifically for a failed final check. If recovery restores the promised state, the run still reads `FAILED` with `recovered: true` and controller health normally becomes `DEGRADED`. If the check remains unresolved or there is no recovery, the controller requires assistance and blocks new work.

## Child steps

Think of a dance as a parent asking another behavior to do one job. Here's the setup from all three dances, formatted across lines.

```python
setup=when(
    Condition("needs_neutral", lambda h: not is_neutral(h)),
    Call("neutral"),
)
```

Read it aloud as **“If I'm away from neutral, run Neutral and wait for it.”**

- **Already neutral?** Skip the call. The dance still checks its precondition.
- **Away from neutral?** Start a child run with its own ID. If it succeeds, check the pose again. If the required child fails, skip playback and start finalization.

This explains **one** behavior with `child` permission and **three** with `call` and `when`. Neutral grants permission. Each dance declares the instruction. The same child steps can go in setup, cleanup, recovery or the main `composition`. A `handler` implements the main work in Python instead.

### Choosing a step

The remaining examples illustrate possible designs. Only `call` and `when` appear in the laptop profile today.

| Step | Read it as | What happens |
|---|---|---|
| `call` | **Do this.** | `Call("neutral")` starts a child and waits for its result. |
| `when` | **Only if needed.** | Check once. A false condition skips the step successfully. A failed precondition would stop the run. |
| `sequence` | **First A, then B.** | Straighten up, then take a picture. A required failure stops the sequence. The last step supplies the result. |
| `parallel` | **I need both.** | Play a chime and flash a light together. Wait for both. A required failure cancels the remaining work. |
| `race` | **Either will do.** | Wait for a button press or a voice command. First success wins and cancels the rest. One failure leaves the other in play. |
| `fallback` | **Try plan B if A fails.** | Try the main camera first. Only try a backup if the first fails. |
| `retry` | **Try the same thing again on failure.** | `attempts=3` allows three attempts in total. Stop on the first success. |
| `loop` | **Keep doing it while needed.** | Take another picture while the subject is visible, up to a limit. Check before each pass, even the first. |

Two switches change how a `Call` works.

| Switch | What it changes | Example |
|---|---|---|
| `optional=True` | An ordinary child failure returns an empty result and the parent continues. Controller faults still stop the run. | A greeting can skip a failed chime and still wave. |
| `forward_arguments=True` | Copy the parent's input into the call. Values set directly on the call override matching keys. | A parent that receives `{"object": "bottle"}` can pass it to a child that accepts `object`. |

**Quick test.** Want to take three photos even if the first one works? Use a `loop` with a limit of three and a condition that stays true. Want one good photo with up to three chances? Use `retry`. A failed required step stops a loop. A successful step stops a retry.

### Putting steps together

Suppose you add two camera behaviors that accept child calls. You want one photo. Give the main camera two chances before trying the backup.

```python
composition=fallback(
    retry(Call("main_camera"), attempts=2),
    Call("backup_camera"),
)
```

If the first call works, you're done. If both main attempts fail normally, the backup gets one turn. Using `race` instead would let the backup compete from the start. Only retry work whose effects you can safely repeat.

Children need `child` permission even when optional. Two parallel children cannot both write to the same motor. See [Compose existing behaviors](adding-a-behavior.md#compose-existing-behaviors) for the Python syntax.

## Inputs, outputs and dependencies

Follow a bottle to see how data moves between behaviors.

- **Inputs** answer “What do I want this time?” **Follow object** accepts custom arguments such as `{"object": "bottle"}`. Its `configuration` sets reusable rules such as how fresh a detection must be.
- **Dependencies** answer “What do I need?” **Detect objects** needs a camera feed (`streams`) and a detector file (`model`). **Follow object** needs the detector to stay ready (`ready`) and permission to aim the lamp (`operations`).
- **Outputs** answer “Who needs the answer, and when?” A detector `provides` live tracks. A behavior that `emits` an event can trigger a separate run. Result constraints (`result_schema`) check the final answer, such as the number of nods returned by **Acknowledge**.

## Concurrency and resource policy

**Same behavior twice?** The default is one instance. At capacity, `reject` refuses a duplicate, `reuse` shares an equivalent run, `replace` cancels the old run and `queue` waits in order. Raising `max_instances` allows multiple instances if their resources permit it. Ask to follow the same bottle twice and `reuse` gives you the same run ID.

**Different behaviors need the same motor?** While following a bottle, press **Acknowledge**. The [laptop profile](../profiles/lamp_noodle/laptop.yaml) permits a loan from Follow to Acknowledge. Explorer counts both participants under `loans`. The lamp nods three times, then returns motion so tracking can resume. Both runs stay separate.

Other options include waiting for the resource (`wait`) or interrupting the owner. Interruption cancels the owner and requires a directional `interrupts` rule in the controller profile. Automatic starts need the rule to include `automatic: true`. Without an applicable policy a busy resource can block the request with `resource_busy`.

## Read a run in Studio

Use **Explorer** to see what *could* happen. Open **Behavior trace** to see what *did* happen. Compare two dance starts with different initial poses and look for the extra Neutral child.

The **phase** tells you what the controller is doing now. The **status** tells you the outcome. A run can still show `RUNNING` in `FINALIZING` while it gives resources back. At `TERMINATED`, look for `SUCCESS`, `CANCELLED` or `FAILED` and read the reason.

For the full [phase diagram and failure rules](behavior-contract.md#one-run-from-request-to-receipt), see the contract. To build your own, start with [Adding a new behavior](adding-a-behavior.md).
