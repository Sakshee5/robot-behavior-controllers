# Future improvements

## Loan rollback after an unconfirmed stop

Revisit this before adding a lender that restarts an operation inside `lend(keys, False)`. In simulated failures, the current `follow_object` and `voice_session` lenders kept their original handles and issued no new adapter commands.

If `handle.cancel()` raises during `lend(keys, True)`, the [resource manager](../src/behavior_controllers/runtime/resource_manager.py) rejects the borrower with `loan_failed` and calls `lend(keys, False)` on every attempted lender, including the one whose stop failed. A custom lender can then restart the same output while the original operation may still be running. The controller stays ready because this happens during loan preparation, before the final stop checks.

Distinguish an unconfirmed stop from an ordinary loan refusal. Test with a lender that restarts motion on rollback and a handle whose cancellation raises. Verify that the borrower never starts, the affected output stays blocked, and independent lenders still receive rollback callbacks. Keep ordinary rollback working when the original stop succeeded.

## Scheduling competing behaviors

[Optional operations](behavior-contract.md#optional-operations) run after foreground requests and before yielding event starts such as idle motion. An unserved request expires each pass. The proposal below addresses two competing required requests. If optional contenders later need fairness, measure how long groups stay unavailable before choosing a rotation policy.

**Decision for now** — Keep the current controller. An occasional missed gesture is acceptable for an optional reminder cue. A late gesture can be more confusing, especially if the person has already moved on. Revisit this if Studio traces show repeated `resource_busy` failures for actions people expect, or if dispatch order starts deciding between two important actions.

### Example from the laptop profile

With motion free, one fresh face and one visible bottle, a face alert and a water reminder can arrive in the same controller tick. The [controller](../src/behavior_controllers/runtime/controller.py) dispatches events before delegated requests. The face alert starts `greet_person` first. The [scheduler](../src/behavior_controllers/behaviors/scheduler/behavior.py) requests `point_at_object` for the reminder, which fails with `resource_busy`. If pointing started a tick earlier and still holds motion, the greeting fails instead.

The reminder still appears in Studio. An active voice session can receive both notices independently of motion. Neither notice guarantees speech. If the problem is a missed spoken reminder, investigate [voice delivery](communication.md#voice-sessions-and-permissions) separately.

### First change if gestures are missed

Try a short wait on the affected behavior. The current [resource policy](../src/behavior_controllers/schema/resources.py) already supports both outcomes when another behavior holds a required resource.

| Declaration | Result when blocked |
|---|---|
| `ResourcePolicy(wait=False)` (default) | Fail immediately with `resource_busy`. |
| `ResourcePolicy(wait=True)` | Stay in `ACQUIRING` and retry until admitted, cancelled or timed out. |

Set `timeouts.acquisition_s` on the behavior to bound the wait. For example, try two seconds for pointing and keep automatic greetings immediate. [Pointing](../src/behavior_controllers/behaviors/point_at_object/behavior.py) already checks for a fresh, unambiguous target again before moving. A policy on the behavior also affects direct user requests. If only reminder cues should wait, distinguish automatic and requested runs first.

The controller checks two things in order. Neither opt-in setting is used by a shipped behavior today.

1. **Is there an instance slot?** With `concurrency=Concurrency(policy="queue")`, a second `point_at_object` waits behind the first when `max_instances=1`, even if the two requests target different objects. The default is `reject`.
2. **Are the resources available?** With `ResourcePolicy(wait=True)`, pointing can wait for a greeting to release motion. Waiting does not guarantee FIFO order across behaviors.

Both checks share one `timeouts.acquisition_s` budget measured from the start of the run (five seconds by default). A queued duplicate can still fail with `resource_busy` once its turn arrives if `wait=False`.

### Proposed priority for same-tick arrivals

Use priority only when new requests arrive in the same controller tick and compete for a free resource. Preserve the existing retry order for earlier waiters. A request arriving one tick later follows the usual busy-resource rules.

1. Give `ResourcePolicy` an optional rank such as `high`, `normal` (default) or `low`. The levels only determine order. They have no effect on timeouts or interruption rights.
2. Collect new event-triggered and delegated requests before granting resources. Today `spawn()` immediately advances a run, so a priority field alone would leave the first arrival in control.
3. Try higher ranks first and break ties by arrival order. Acquire all claims together. If a contender cannot start, apply its wait policy and let other eligible work proceed.
4. Keep [loan and interruption permissions](behavior-contract.md#resource-ownership-and-concurrency) separate. Taking control from a running owner still requires explicit permission.

Before enabling this, test both arrival orders in one tick, an existing owner, equal priorities, independent resources, cancellation, timeout and a target that disappears while waiting. Verify that a dropped cue never suppresses the reminder notice.
