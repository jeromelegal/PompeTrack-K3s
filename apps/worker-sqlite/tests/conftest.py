"""Keep unit tests independent from Medplum credentials and network access."""

import sys
from types import ModuleType


if "libs.get_medplum_token" not in sys.modules:
    medplum_token = ModuleType("libs.get_medplum_token")
    medplum_token.get_token = lambda scope=None: "unit-test-token"
    sys.modules["libs.get_medplum_token"] = medplum_token
