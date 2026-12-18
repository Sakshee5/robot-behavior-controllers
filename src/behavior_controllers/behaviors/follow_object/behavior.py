from ...schema.behavior import Behavior
from ...schema.composition import Condition
from ...schema.dependencies import ready
from ...schema.objects import TRACKABLE
from ...schema.triggers import EXPLICIT, on_event
from ..detect_objects.tracks import TRACK_RETENTION_S
from ..helpers.object_target import OBJECT_ARGS
from ..helpers.playback import playback
from .handler import Follow

SPEC = Behavior(
    "follow_object",
    "ongoing",
    Follow,
    triggers=(EXPLICIT, on_event("object_alert", source="detect_objects")),
    emits={"object_follow_started": OBJECT_ARGS},
    presentation={"icon": "target"},
    description=(
        "Keep the beam aimed at one visible object as it moves, without changing brightness. "
        "Requires a single fresh match. Continues until stopped, the target is lost or the choice becomes ambiguous."
    ),
    preconditions=(
        Condition("stale_detections", lambda h: h.fresh),
        Condition("target_unavailable", Follow.has_target),
        Condition("ambiguous_target", lambda h: h.unambiguous(h.matches)),
    ),
    invariants=(
        Condition("ambiguous_target", Follow.tracking_unambiguous),
        Condition("target_lost", Follow.target_retained),
    ),
    dependencies=(
        ready("detect_objects", "object-tracks.v1"),
        playback("aim_light_at", input="image-point.v1"),
    ),
    arguments={
        "type": "object",
        "required": ["object"],
        "additionalProperties": False,
        "properties": {
            "object": {"type": "string", "enum": sorted(TRACKABLE), "title": "Target object", "examples": ["bottle"]},
        },
    },
    configuration={"fresh_s": 0.5, "lost_s": TRACK_RETENTION_S, "deadband": 0.015},
    concurrency_policy="reuse",
)
