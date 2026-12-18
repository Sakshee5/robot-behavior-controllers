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


def arguments_for(run, step, saved):
    args = dict(run.arguments) if step.forward_arguments else {}
    args.update(step.arguments)
    for key, ref in step.inputs.items():
        try:
            value = saved[ref.source]
            for part in ref.path:
                if not isinstance(value, (dict, list)):
                    raise TypeError
                value = value[part]
        except (KeyError, TypeError, IndexError):
            raise BehaviorFailure(
                "missing_child_result", f"{ref.source}{ref.path} for {step.name}.{key}"
            ) from None
        args[key] = value
    return args


def execute(run, step, saved=None):
    if step is None:
        return {}
    if isinstance(step, Call):
        args = arguments_for(run, step, saved)
        child = run.runtime.spawn(step.name, args, "child", parent=run)
        while child.phase != Phase.TERMINATED:
            yield
            run.runtime.advance(child)
        if child.outcome == Outcome.SUCCESS:
            return child.fields["result"]
        if step.on_failure == "continue" and not run.runtime.fault:
            run.record(f"child_failed_continued:{step.name}")
            return {}
        raise BehaviorFailure("child_failed", child.name, cause=child.receipt())

    if step.kind in ("parallel", "race"):
        return (yield from concurrent(run, step, saved))
    if step.kind == "when":
        if step.condition.test(run.handler):
            return (yield from execute(run, step.steps[0], saved))
        return {}
    if step.kind == "loop":
        result = {}
        for index in range(step.limit):
            if not step.condition.test(run.handler):
                break
            result = yield from execute(run, step.steps[0], saved)
            if index + 1 < step.limit:
                yield
        return result
    if step.kind in ("retry", "fallback"):
        count = len(step.steps) * step.limit
        for index in range(count):
            attempt = step.steps[0] if step.kind == "retry" else step.steps[index]
            try:
                return (yield from execute(run, attempt, saved))
            except BehaviorFailure:
                if index + 1 == count or run.runtime.fault:
                    raise
                run.record(step.kind)
                yield
    # Only later siblings in this sequence can see a binding.
    scope = dict(saved or {})
    result = {}
    for child in step.steps:
        result = yield from execute(run, child, scope)
        if isinstance(child, Call) and child.save_as:
            scope[child.save_as] = result
    return result


def concurrent(run, group, saved):
    branches = {i: execute(run, step, saved) for i, step in enumerate(group.steps)}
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
