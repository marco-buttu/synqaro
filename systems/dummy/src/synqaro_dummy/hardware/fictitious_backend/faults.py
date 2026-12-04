"""Backend-specific causes and finite SQDP delivery effects."""

from simquaro.faults import FaultController, FaultDefinition, Scenario


DEFINITIONS = tuple(FaultDefinition(name, True, description) for name, description in (
    ("acquisition_failure", "The current acquisition cannot produce a valid spectrum."),
    ("configuration_failure", "Applying a setting fails without changing the verified value."),
    ("acquisition_stall", "Spectrum completion stalls; the monotonic deadline still applies."),
    ("stop_unconfirmed", "Cessation cannot be confirmed until this condition clears."),
    ("clock_untrusted", "UTC timestamps cannot be trusted."),
))


DATA_EVENTS = ("sqdp_subscribed_ready", "sqdp_data_ready")
DEFINITIONS += tuple(FaultDefinition(name, False, description, DATA_EVENTS)
                     for name, description in (
    ("sqdp_disconnect", "Close before sending the selected SQDP frame."),
    ("sqdp_partial_frame", "Send a nonempty prefix of the selected frame and close."),
    ("sqdp_malformed_frame", "Send the complete frame with invalid JSON metadata and close."),
))


def backend_faults(scenario: Scenario = Scenario()) -> FaultController:
    return FaultController(scenario, definitions=DEFINITIONS,
                           events=("response_ready", *DATA_EVENTS), delivery_events=("response_ready",))
