def tool(name, description, parameters):
    return {"type": "function", "name": name, "strict": False,
            "description": description, "parameters": parameters}


def form(required=(), **properties):
    return {"type": "object", "required": list(required), "additionalProperties": False,
            "properties": properties}


def definitions(commands, *, behavior_field=None):
    run_id = {"type": "string", "minLength": 1}
    tools = {
        "list_active_runs": tool("list_active_runs", "List independent running or suspended tasks and their IDs.", form()),
        "get_run": tool("get_run", "Check a task by ID. Results are available for delegated behaviors.",
                        form(["run_id"], run_id=run_id)),
        "cancel_run": tool(
            "cancel_run", "Stop one active task from any source, including Studio. Supply either its run_id "
            "or its exact behavior name when unambiguous. A human stop can suppress autonomous retries.",
            form(run_id=run_id, **({"name": {"type": "string", "enum": sorted(commands)}} if commands else {})),
        ),
    }
    if commands:
        variants = []
        for name, spec in commands.items():
            variants.append(form(
                ["name"],
                name={"type": "string", "enum": [name], "description": spec.description},
                arguments=spec.interface.arguments,
                wait_for_completion={"type": "boolean", "default": False,
                                     "description": "Wait for the final result instead of returning the start receipt."},
            ))
        parameters = {"type": "object", "anyOf": variants}
        if behavior_field:
            parameters = form([behavior_field], **{behavior_field: parameters})
        tools["run_behavior"] = tool("run_behavior", "Start one available behavior. Use {} for empty arguments.",
                                     parameters)
    return tools
