"""Exercise the template in a fresh interpreter for test_clockwork."""

from behavior_controllers.runtime.controller import Runtime

from . import plan
from .robot import Clockwork


def main():
    robot = Clockwork()
    with Runtime(plan(robot)) as runtime:
        wind = runtime.start("wind")["run_id"]

        def show(action):
            run = runtime.get(wind)
            print(f"{action:<24} wind {run['phase'].value:<12} outputs {sorted(robot.outputs)}")

        show("Start")
        runtime.start("flash")
        show("Preempt the light")
        detour = runtime.start("detour")
        if detour["status"] == "FAILED":
            show(detour["reason"])
        else:
            show("Lend the key")
            while runtime.get(detour["run_id"])["status"] == "RUNNING":
                runtime.tick()
            runtime.tick()  # The lender reopens the drive on its next poll.
            show("Return the key")
        runtime.start("halt")
        runtime.tick()
        show("Interrupt")
        print("Wind timeline:", " -> ".join(runtime.get(wind)["events"]))


if __name__ == "__main__":
    main()
