from . import (
    acknowledge, capture_frame, dance, detect_face, detect_objects, follow_object,
    greet_person, idle_motion, lamp, locate_face, neutral, scheduler, voice_session,
)

CATALOG = {
    spec.name: spec
    for spec in (
        acknowledge.SPEC,
        capture_frame.SPEC,
        *dance.SPECS,
        detect_objects.SPEC,
        follow_object.SPEC,
        neutral.SPEC,
        *lamp.SPECS,
        detect_face.SPEC,
        locate_face.SPEC,
        greet_person.SPEC,
        scheduler.SPEC,
        voice_session.SPEC,
        idle_motion.SPEC,
    )
}
