"""Backend-specific simulated causes; wire effects remain in the common transport."""

from simquaro.faults import FaultController, FaultDefinition, Scenario


DEFINITIONS = tuple(FaultDefinition(name, True, description) for name, description in (
    ("acquisition_failure", "The current acquisition cannot produce a valid spectrum."),
    ("configuration_failure", "Applying a setting fails without changing the verified value."),
    ("acquisition_stall", "Spectrum completion stalls; the monotonic deadline still applies."),
    ("stop_unconfirmed", "Cessation cannot be confirmed until this condition clears."),
    ("clock_untrusted", "UTC timestamps cannot be trusted."),
))


def backend_faults(scenario: Scenario = Scenario()) -> FaultController:
    return FaultController(scenario, definitions=DEFINITIONS,
                           events=("response_ready",), delivery_events=("response_ready",))
