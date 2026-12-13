from . import acknowledge, capture_frame, dance, detect_objects, follow_object, neutral

CATALOG = {
    spec.name: spec
    for spec in (
        acknowledge.SPEC,
        capture_frame.SPEC,
        *dance.SPECS,
        detect_objects.SPEC,
        follow_object.SPEC,
        neutral.SPEC,
    )
}
