"""Cooperative step execution. Only a root is ticked by the controller."""

from ..schema.composition import Call
from ..schema.lifecycle import BehaviorFailure, Outcome, Phase


def stop_children(children):
    failures = []
    for child in list(children.values()):
        child.cancel("parent_stopped")
    while children:
        for child in list(children.values()):
            child.runtime.advance(child)
            if child.phase == Phase.TERMINATED and child.outcome == Outcome.FAILED:
                failures.append(child.receipt())
        if children:
            yield
    return failures


def execute(run, step):
    if step is None:
        return {}
    if isinstance(step, Call):
        args = dict(run.arguments) if step.forward_arguments else {}
        args.update(step.arguments)
        child = run.runtime.spawn(step.name, args, "child", parent=run)
        while child.phase != Phase.TERMINATED:
            yield
            run.runtime.advance(child)
        if child.outcome == Outcome.SUCCESS:
            return child.fields["result"]
        if step.optional and not run.runtime.fault:
            run.record("optional_failed")
            return {}
        raise BehaviorFailure("child_failed", child.name, cause=child.receipt())

    if step.kind in ("parallel", "race"):
        return (yield from concurrent(run, step))
    if step.kind == "when":
        if step.condition.test(run.handler):
            return (yield from execute(run, step.steps[0]))
        return {}
    if step.kind == "loop":
        result = {}
        for index in range(step.limit):
            if not step.condition.test(run.handler):
                break
            result = yield from execute(run, step.steps[0])
            if index + 1 < step.limit:
                yield
        return result
    if step.kind in ("retry", "fallback"):
        count = len(step.steps) * step.limit
        for index in range(count):
            attempt = step.steps[0] if step.kind == "retry" else step.steps[index]
            try:
                return (yield from execute(run, attempt))
            except BehaviorFailure:
                if index + 1 == count or run.runtime.fault:
                    raise
                run.record(step.kind)
                yield
    result = {}
    for child in step.steps:
        result = yield from execute(run, child)
    return result


def concurrent(run, group):
    branches = {i: execute(run, step) for i, step in enumerate(group.steps)}
    # Nested parallel groups must only drain their own still-running descendants.
    owned = set()
    results, errors = {}, []
    exit_parallel = group.kind == "parallel" and run.in_exit

    def finished():
        if run.runtime.fault:
            # An unsafe branch must not prevent independent exit work from draining.
            return not exit_parallel
        return results if group.kind == "race" else errors

    while branches:
        for index, branch in list(branches.items()):
            before = set(run.children)
            try:
                next(branch)
            except StopIteration as done:
                results[index] = done.value
                del branches[index]
            except BehaviorFailure as error:
                errors.append(error)
                del branches[index]
            finally:
                owned.update(set(run.children) - before)
            if finished():
                break
        if finished():
            break
        if branches:
            yield
    for branch in branches.values():
        branch.close()
    cancelled = [run.children[key] for key in sorted(owned & run.children.keys())]
    for child in cancelled:
        child.cancel("sibling_finished")
    while owned & run.children.keys():
        for child_id in owned & run.children.keys():
            run.runtime.advance(run.children[child_id])
        if owned & run.children.keys():
            yield
    for child in cancelled:
        if child.outcome == Outcome.FAILED:
            raise BehaviorFailure("sibling_cleanup_failed", child.name, cause=child.receipt())
    if run.runtime.fault and not exit_parallel:
        if errors:
            raise errors[-1]
        raise BehaviorFailure("controller_fault", run.runtime.fault)
    if group.kind == "race" and results:
        return next(iter(results.values()))
    if errors:
        raise errors[-1]
    return {"results": [results[i] for i in sorted(results)]}
