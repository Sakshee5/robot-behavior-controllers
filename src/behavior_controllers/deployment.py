"""Build a controller execution plan from a profile or a set of behavior names."""

from dataclasses import replace

from behavior_adapter import connect, load_manifest

from .profiles import Profile, profile, profile_path
from .runtime.dependency_resolver import resolve


def build(path, *, model=None, robot_port=8764, manifest=None, catalog=None, checks=None):
    deployment = profile(path)
    if robot_port is None or manifest is not None:
        source = manifest or profile_path(path).with_suffix(".manifest.json")
        providers = load_manifest(source, deployment.robot, deployment.config)
    else:
        providers = connect(deployment.robot, robot_port, config=deployment.config)
    return plan_from_profile(deployment, providers, model, catalog=catalog, checks=checks)


def plan_from_profile(deployment: Profile, providers, model=None, *, catalog=None, checks=None):
    """Use the same profile settings for live and offline providers."""
    plan, factory = plan_for(
        deployment.robot, deployment.names, providers, model,
        delegations=deployment.delegations, loans=deployment.loans, interrupts=deployment.interrupts,
        settings=deployment.settings, catalog=catalog, checks=checks,
    )
    # Studio and the voice planner both read the resolved behavior description.
    for name, description in deployment.descriptions.items():
        entry = plan.entries[name]
        entry.spec = replace(entry.spec, description=description)
    plan.config = deployment.config
    if deployment.sleep.enabled and not plan.supports_scheduled_rest():
        raise ValueError("Scheduled sleep requires a rest controller triggered by a service active during rest")
    plan.sleep = deployment.sleep
    return plan, factory


def plan_for(robot, names, providers, model=None, *, delegations=(), loans=(), interrupts=(), settings=None,
             catalog=None, checks=None):
    """An explicit catalog is self-contained. Only the default path imports shipped behaviors."""
    factory = None
    if catalog is None:
        from .behaviors import CATALOG, model_factory

        catalog = CATALOG

        def check_model(check):
            nonlocal factory
            factory = model_factory(check, model)
            return True

        checks = {"model": check_model, **(checks or {})}
    plan = resolve(robot, names, catalog, providers, checks, delegations=delegations, loans=loans,
                   interrupts=interrupts, settings=settings)
    return plan, factory
