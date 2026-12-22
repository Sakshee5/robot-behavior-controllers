from functools import partial
from pathlib import Path

from . import (
    acknowledge,
    blink,
    cancel_reminder,
    capture_frame,
    curious,
    dance,
    detect_face,
    detect_objects,
    droop,
    duck_moves,
    excited,
    follow_object,
    greet_person,
    idle_motion,
    list_reminders,
    named_places,
    navigate_to,
    neutral,
    play_music,
    point_at_object,
    pulse,
    rest,
    scheduler,
    set_light,
    set_reminder,
    shy,
    sit,
    spin,
    stand,
    voice_session,
    walk,
)

CATALOG = {
    spec.name: spec
    for spec in (
        acknowledge.SPEC,
        capture_frame.SPEC,
        *dance.SPECS,
        detect_objects.SPEC,
        follow_object.SPEC,
        *named_places.SPECS,
        navigate_to.SPEC,
        neutral.SPEC,
        play_music.SPEC,
        play_music.SEARCH_SPEC,
        point_at_object.SPEC,
        set_reminder.SPEC,
        list_reminders.SPEC,
        cancel_reminder.SPEC,
        rest.SPEC,
        curious.SPEC,
        excited.SPEC,
        shy.SPEC,
        sit.SPEC,
        spin.SPEC,
        droop.SPEC,
        *duck_moves.SPECS,
        stand.SPEC,
        set_light.SPEC,
        blink.SPEC,
        pulse.SPEC,
        detect_face.SPEC,
        greet_person.SPEC,
        scheduler.SPEC,
        voice_session.SPEC,
        walk.SPEC,
        idle_motion.SPEC,
    )
}


DEFAULT_MODEL = Path("assets/models/yolo26s.onnx")
GPU_MODEL = Path("assets/models/yolo26x.onnx")


def model_factory(check, model):
    """Resolve this catalog's detector only when a declaration asks for it."""
    from .detect_objects.model import Yolo26

    path = model
    cpu_fallback = None
    if path is None:
        path = GPU_MODEL if GPU_MODEL.is_file() else DEFAULT_MODEL
        if path == GPU_MODEL and DEFAULT_MODEL.is_file():
            cpu_fallback = DEFAULT_MODEL
    if not Path(path).is_file():
        raise ValueError(f"{check.name} needs {path} or --model PATH. See README.md for setup.")
    return partial(Yolo26, path, cpu_fallback=cpu_fallback)
