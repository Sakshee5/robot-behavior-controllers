from . import acknowledge, capture_frame, dance_from_neutral, follow_object
from .detect_objects import behavior as detect_objects

CATALOG = {m.SPEC.name: m.SPEC for m in (acknowledge, capture_frame, dance_from_neutral, detect_objects, follow_object)}
