from pyarch.errors import PyArchError
from pyarch.generators.integration.auth import AUTH_SPEC
from pyarch.generators.integration.redis import REDIS_SPEC
from pyarch.generators.integration.spec import IntegrationSpec

__all__ = ["INTEGRATIONS", "IntegrationSpec", "get_integration"]

INTEGRATIONS: dict[str, IntegrationSpec] = {
    spec.name: spec for spec in (AUTH_SPEC, REDIS_SPEC)
}


def get_integration(name: str) -> IntegrationSpec:
    """Return the spec registered for ``name``, listing the available ones."""

    try:
        return INTEGRATIONS[name]
    except KeyError:
        available = ", ".join(sorted(INTEGRATIONS)) or "none"
        raise PyArchError(
            f"Unknown integration {name!r}. Available integrations: {available}"
        ) from None
