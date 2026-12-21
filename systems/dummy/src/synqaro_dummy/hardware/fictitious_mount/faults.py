"""Model faults; common finite TCP delivery effects remain in Simquaro."""

from simquaro.faults import FaultController, FaultDefinition, Scenario


DEFINITIONS = tuple(FaultDefinition(name, True, description) for name, description in (
    ("movement_failure", "A confirmed movement failure stops both axes."),
    ("completion_unconfirmed", "Arrival cannot be verified; the movement deadline remains active."),
    ("position_read_failure", "The position observation path cannot produce a valid sample."),
    ("clock_untrusted", "UTC timestamps cannot be trusted."),
))


def mount_faults(scenario: Scenario = Scenario()) -> FaultController:
    return FaultController(scenario, definitions=DEFINITIONS)
