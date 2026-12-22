from behavior_adapter import schemas

from ...schema.behavior import (
    Activation,
    Behavior,
    Communication,
    Concurrency,
    Execution,
    Interface,
    Lifecycle,
    Presentation,
    seconds,
    settings,
)
from ...schema.composition import Condition
from ...schema.dependencies import Dependencies
from ...schema.objects import TRACKABLE
from ...schema.triggers import EXPLICIT, on_event
from ..detect_objects.tracks import TRACK_RETENTION_S
from ..helpers.object_target import OBJECT_ARGS, TARGET_FAILURES, TRACKS
from ..helpers.playback import playback
from ..helpers.visual_aim import AIM_FAILURES
from .handler import Follow

SPEC = Behavior(
    name="follow_object",
    description="Keep looking toward one visible object as it moves. "
    "Requires a single fresh match. Continues until stopped, the target is lost or the choice becomes ambiguous.",
    execution=Execution(type="ongoing", handler=Follow),
    activation=Activation(triggers=(EXPLICIT, on_event("object_alert", source="detect_objects"))),
    interface=Interface(
        failures={**AIM_FAILURES, **TARGET_FAILURES, "target_lost": "The original track is no longer available."},
        arguments={
            "type": "object",
            "required": ["object"],
            "additionalProperties": False,
            "properties": {
                "object": {
                    "type": "string",
                    "enum": sorted(TRACKABLE),
                    "title": "Target object",
                    "examples": ["bottle"],
                },
            },
        },
    ),
    configuration=settings(
        fresh_s=seconds(0.5),
        lost_s={**seconds(TRACK_RETENTION_S), "maximum": TRACK_RETENTION_S},
        deadband={"type": "number", "minimum": 0, "maximum": 1, "default": 0.015},
    ),
    dependencies=Dependencies(
        services=(TRACKS,),
        operations=(playback("look_at", input=schemas.IMAGE_POINT),),
    ),
    communication=Communication(emits={"object_follow_started": {
        **OBJECT_ARGS, "description": "Tracking has started. Acknowledge the shared focus once if appropriate.",
    }}),
    concurrency=Concurrency(policy="reuse"),
    lifecycle=Lifecycle(
        preconditions=(
            Condition("stale_detections", lambda h: h.fresh),
            Condition("target_unavailable", Follow.has_target),
            Condition("ambiguous_target", lambda h: h.unambiguous(h.matches)),
        ),
        invariants=(
            Condition("ambiguous_target", Follow.tracking_unambiguous),
            Condition("target_lost", Follow.target_retained),
        ),
    ),
    presentation=Presentation(icon="target"),
)
