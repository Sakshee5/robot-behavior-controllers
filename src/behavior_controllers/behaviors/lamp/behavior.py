"""Direct lamp playbacks share one handler and keep their SDK input schemas."""

from ...schema.triggers import EXPLICIT, SCHEDULED
from ..playback import playback_behavior, repeated

GESTURES = {
    "nod": "Nod once.",
    "curious": "Look closer with a curious tilt.",
    "excited": "Perk up with an excited movement.",
    "shy": "Turn away and dim the light.",
    "spin": "Spin the shade.",
}
POSES = {
    "droop": "Lower the shade into a drooping pose.",
    "stand": "Stand upright.",
}
SPECS = (
    *(playback_behavior(name, description=text, presentation={"group": "Gestures"})
      for name, text in GESTURES.items()),
    *(playback_behavior(name, description=text, presentation={"group": "Poses"})
      for name, text in POSES.items()),
    playback_behavior("move_joints", input="joint-targets.v1", description="Move selected joints in degrees."),
    playback_behavior("aim_light_at", input="image-point.v1", description="Aim at a normalized camera point."),
    playback_behavior("set_light", input="light.v1", description="Set brightness or RGB hex color, or both."),
    *(repeated(name, name, adjustable=True, description=f"{name.title()} the light, three times by default.",
               triggers=(EXPLICIT, SCHEDULED), presentation={"group": "Light"})
      for name in ("blink", "pulse")),
)
