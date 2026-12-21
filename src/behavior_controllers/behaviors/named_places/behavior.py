"""Public place commands share a map service and one navigation operation."""

from behavior_adapter import schemas

from ...schema.behavior import Behavior, Communication, Execution, Interface, Presentation, Timeouts, launch_service, settings
from ...schema.dependencies import Dependencies, operation, ready, stream
from ..navigate_to.behavior import DRIVE
from .places import HOME, NAME, NUMBER, PLACE, POSE, ListPlaces, Locate, NamedPlaces, Remember, form
from .route import Delivery, Home, Patrol, Route, Visit

GROUP = Presentation(group="Navigation", icon="target")
SERVICE = "named-places.v1"
PLACES = (ready("named_places", SERVICE),)
SPEAK = operation("play_audio", input=schemas.MONO_F32, output=schemas.EMPTY, access="write",
                  metadata=schemas.audio_metadata(max_rate=192000), acquisition="deferred")
BOOL = {"type": "boolean"}
NAMES = {"type": "array", "items": NAME}
STOPS = {**NAMES, "minItems": 1, "maxItems": 32, "description": "Saved place names in visiting order."}
ARRIVAL = form(destination=NAME, pose=POSE, visited=NAMES, rounds={"type": "integer", "minimum": 1})


def command(name, handler, description, arguments, result, *, presentation=GROUP):
    return Behavior(name=name, description=description, execution=Execution(handler=handler, type="immediate"),
                    dependencies=Dependencies(services=PLACES), interface=Interface(arguments=arguments, result=result),
                    presentation=presentation)


def trip(name, handler, description, arguments, *, operations=DRIVE, result=ARRIVAL):
    return Behavior(name=name, description=description, execution=Execution(handler=handler),
                    dependencies=Dependencies(operations=operations, services=PLACES),
                    interface=Interface(arguments=arguments, result=result, failures={
                        "unknown_place": "Ask which saved place to use or offer to teach it.",
                        "localization_unavailable": "A fresh map pose is required.",
                        "map_changed": "The map or simulation changed during the trip.",
                        "arrival_unconfirmed": "The robot stopped outside the arrival tolerance.",
                    }), presentation=GROUP)


SPECS = (
    launch_service(
        name="named_places", handler=NamedPlaces, presentation=GROUP,
        description="Store and look up saved positions and headings on the robot's current map.",
        dependencies=Dependencies(streams=(stream("base.pose", "localized-pose2d.v1"),)),
        communication=Communication(provides=SERVICE), timeouts=Timeouts(ready_s=5),
        configuration=settings(
            home={"oneOf": [HOME, {"type": "null"}], "default": None},
            at_m={"type": "number", "exclusiveMinimum": 0, "maximum": 1, "default": 0.35},
            max_age_s={"type": "number", "exclusiveMinimum": 0, "maximum": 2, "default": 0.75},
        ),
    ),
    command("remember_place", Remember, "On request save the robot's current stopped pose and heading. "
            "Wait for any trip to succeed first. Only set replace after the person confirms an overwrite.",
            {**form(name=NAME, replace={**BOOL, "default": False}), "required": ["name"]}, PLACE),
    command("list_places", ListPlaces, "List saved place names on the current map.", form(), form(names=NAMES)),
    command("where_am_i", Locate, "Locate the robot, never the caller. Say at a place only when at is true.",
            form(), {**form(pose=POSE, stationary=BOOL, at=BOOL, nearest=NAME, distance_m=NUMBER),
                     "required": ["pose", "stationary", "at"]},
            presentation=Presentation(title="Where am I", group="Navigation", icon="target")),
    trip("go_to_place", Route, "Go to a saved name. Ask about unknown names. A detour pauses patrol until release.", form(name=NAME)),
    trip("return_home", Home, "On request go to home. This does not dock or charge.", form()),
    trip("visit_places", Visit, "On request visit saved places in the supplied order.", form(places=STOPS)),
    trip("patrol", Patrol, "On request repeat the route until cancelled or the requested rounds finish. "
         "Other trips temporarily pause patrol.",
         {**form(places=STOPS, rounds={"type": "integer", "minimum": 1, "maximum": 100,
                                       "description": "Leave blank to patrol until cancelled."},
                 dwell_s={"type": "number", "title": "Dwell time (seconds)",
                          "minimum": 0, "maximum": 300, "default": 2}), "required": ["places"]}),
    trip("deliver_message", Delivery, "On request drive to a saved destination and play the exact supplied words "
         "once through the system speaker. Patrol pauses for the trip and music for playback. "
         "Both resume on release. Playback cannot confirm hearing.",
         form(destination=NAME, message={"type": "string", "pattern": r"\S", "maxLength": 240}),
         operations=(*DRIVE, SPEAK), result=form(**ARRIVAL["properties"], played={"const": True})),
)
