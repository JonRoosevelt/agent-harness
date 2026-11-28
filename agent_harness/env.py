import os
from dataclasses import dataclass

from .links import Linker


@dataclass
class Env:
    home: str
    lk: Linker

    @property
    def hub(self):
        return os.path.join(self.home, ".agents")

    def rules_source(self, profile):
        return profile.rules_dir or os.path.join(self.hub, "rules")
