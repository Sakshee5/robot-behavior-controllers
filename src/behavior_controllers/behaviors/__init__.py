from . import acknowledge, capture_frame, follow_object
from .detect_objects import behavior as detect_objects

CATALOG = {m.SPEC.name: m.SPEC for m in (acknowledge, capture_frame, detect_objects, follow_object)}
