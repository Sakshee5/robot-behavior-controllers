from ...schema.behavior import Activation, Presentation
from ...schema.triggers import EXPLICIT, VOLUNTEERED
from ..helpers.playback import playback_behavior

SPEC = playback_behavior(
    "stand",
    activation=Activation(triggers=(EXPLICIT, VOLUNTEERED)),
    description="Straighten up and hold a tall, alert posture. This pose lasts until another movement changes it.",
    presentation=Presentation(group="Poses"),
)
