"""When to choose a single legged skill or a voiced expression."""

from ...schema.behavior import Communication, Presentation, Timeouts
from ..helpers.playback import playback_behavior


def skill(name, description):
    return playback_behavior(
        name, description=description + " Start from standing and wait for balance to return.",
        timeouts=Timeouts(execution_s=20, cleanup_s=10),
        presentation=Presentation(group="Tricks"),
    )


def expression(name, description):
    return playback_behavior(
        name, description=description + " Start from standing. Plays a voiced expression.",
        timeouts=Timeouts(execution_s=20, cleanup_s=10),
        communication=Communication(activity_notice=description),
        presentation=Presentation(group="Expressions"),
    )


SPECS = (
    skill("happy_hop", "Celebrate big news or a request to jump with several two-foot hops. "
          "Once hopping starts, wait for landing. Choose cheer for a call with both feet down."),
    skill("flamingo", "Balance on one foot, then lower it. Use for a playful pose or a balance challenge."),
    skill("polite_bow", "Give a small bow to greet someone, thank them or take a curtain call."),
    skill("moonwalk", "Glide backwards for a dance request or a playful exit. Leave room behind the duck."),
    skill("mad_spin", "Spin rapidly several times for a requested trick or a big finale. Allow room for drift."),
    skill("running", "Dash forward briefly when asked for a sprint. Leave a clear path. Heading and distance vary."),
    skill("kick_left", "Swing the left foot for a requested left kick. Contact with a ball is unconfirmed."),
    skill("kick_right", "Swing the right foot for a requested right kick. Contact with a ball is unconfirmed."),
    skill("ground_pick", "Dip the beak to the floor for a pretend forage or pickup attempt. "
          "The movement alone cannot confirm a grasp."),
    expression("cheer", "Celebrate a small win with a happy call and beak movement while keeping both feet down. "
               "Choose happy_hop for a jumping celebration."),
    expression("curious_chirp", "Tilt the head and chirp to show curiosity or surprise. "
               "This expression cannot inspect an object."),
    expression("laugh", "Laugh along with a joke or shared silliness. Avoid laughing at someone's mistake or distress."),
    expression("nod", "Give a measured nod to signal genuine agreement or confirm a known fact. "
               "Never imply that a pending task succeeded."),
    expression("nod_fast", "Nod eagerly to accept a fun invitation or show enthusiastic agreement."),
    expression("shake_head", "Shake the head for a clear negative answer or a playful refusal. "
               "Use ponder for uncertainty."),
    expression("ponder", "Pause with a thoughtful murmur when weighing an idea or considering a choice."),
    expression("sad", "Droop and give a soft lament for a small disappointment. Finish standing."),
    expression("devastated", "Sit down with a long dramatic wail for an explicitly theatrical defeat. "
               "Stay seated until Stand. Avoid this during real distress."),
    expression("impatient", "Act out an exaggerated wait during a game. Avoid pressuring someone who needs time."),
    expression("angry", "Play the part of a grumpy duck during pretend conflict. Avoid escalating real frustration."),
    expression("defiant", "Strike a stubborn pose during playful rebellion or a request to act tough. "
               "Always honor a request to stop."),
    expression("mock", "Tease in an explicitly invited imitation game. Avoid ridicule or responding to vulnerability."),
)
