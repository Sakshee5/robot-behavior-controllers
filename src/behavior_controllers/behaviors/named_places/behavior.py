"""Public place commands share a map service and one navigation operation."""

from dataclasses import replace

from ...schema.behavior import (
    Behavior,
    Communication,
    Execution,
    Interface,
    Lifecycle,
    Presentation,
    Timeouts,
    launch_service,
    seconds,
    settings,
)
from ...schema.composition import Condition
from ...schema.dependencies import Dependencies, ready, stream
from ..navigate_to.behavior import DRIVE, GOAL_TIMEOUT_S
from .places import (
    HOME,
    NAME,
    NUMBER,
    PLACE,
    POSE,
    ListPlaces,
    Locate,
    NamedPlaces,
    Remember,
    form,
)
from .route import Home, Patrol, Route, Visit

GROUP = Presentation(group="Navigation", icon="target")
SERVICE = "named-places.v1"
PLACES = (ready("named_places", SERVICE),)
BOOL = {"type": "boolean"}
NAMES = {"type": "array", "items": NAME}
STOPS = {**NAMES, "minItems": 1, "maxItems": 32, "description": "Saved place names in visiting order."}
ARRIVAL = form(destination=NAME, pose=POSE, visited=NAMES, rounds={"type": "integer", "minimum": 1})


def command(name, handler, description, arguments, result, *, presentation=GROUP, operations=(), preconditions=()):
    return Behavior(name=name, description=description, execution=Execution(handler=handler, type="immediate"),
                    dependencies=Dependencies(services=PLACES, operations=operations),
                    lifecycle=Lifecycle(preconditions=preconditions), interface=Interface(arguments=arguments, result=result),
                    presentation=presentation)


def trip(name, handler, description, arguments, *, execution_type="finite"):
    return Behavior(name=name, description=description, execution=Execution(handler=handler, type=execution_type),
                    dependencies=Dependencies(operations=(DRIVE,), services=PLACES),
                    configuration=settings(leg_timeout_s=seconds(GOAL_TIMEOUT_S)),
                    interface=Interface(arguments=arguments, result=ARRIVAL, failures={
                        "unknown_place": "Ask which saved place to use or offer to teach it.",
                        "localization_unavailable": "A fresh map pose is required.",
                        "map_changed": "The map or simulation changed during the trip.",
                        "arrival_unconfirmed": "The robot did not remain stopped near the destination.",
                        "navigation_timeout": "A goal exceeded its time limit.",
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
            {**form(name=NAME, replace={**BOOL, "default": False}), "required": ["name"]}, PLACE,
            presentation=replace(GROUP, result_view="place_saved"),
            operations=(replace(DRIVE, availability="optional"),),
            preconditions=(Condition("base_moving", Remember.can_teach),)),
    command("list_places", ListPlaces, "List saved place names on the current map.", form(), form(names=NAMES),
            presentation=replace(GROUP, result_view="saved_places")),
    command("where_am_i", Locate, "Locate the robot, never the caller. Say at a place only when at is true.",
            form(), {**form(pose=POSE, stationary=BOOL, at=BOOL, nearest=NAME, distance_m=NUMBER),
                     "required": ["pose", "stationary", "at"]},
            presentation=replace(GROUP, title="Where am I", result_view="location_summary")),
    trip("go_to_place", Route, "Go to a saved name. Ask about unknown names. A detour pauses patrol until release.", form(name=NAME)),
    trip("return_home", Home, "On request go to home. This does not dock or charge.", form()),
    trip("visit_places", Visit, "On request visit saved places in the supplied order.", form(places=STOPS)),
    trip("patrol", Patrol, "On request repeat the route until cancelled or the requested rounds finish. "
         "Other trips temporarily pause patrol.",
         {**form(places=STOPS, rounds={"type": "integer", "minimum": 1, "maximum": 100,
                                       "description": "Leave blank to patrol until cancelled."},
                 dwell_s={"type": "number", "title": "Dwell time (seconds)",
                          "minimum": 0, "maximum": 300, "default": 2}), "required": ["places"]}, execution_type="ongoing"),
)
