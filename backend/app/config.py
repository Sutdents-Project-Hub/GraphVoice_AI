import hashlib
import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ParserConfig:
    minimum_plot_px: int = 360
    anchor_span: float = 0.50
    tick_residual: float = 0.10
    minimum_columns: int = 50
    minimum_line_span: float = 0.25
    line_residual_px: float = 2.1
    hue_separation: int = 16
    saturated_value: int = 85
    saturation: int = 84
    # A second tier admits darker muted inks, while excluding pale low-contrast strokes.
    muted_saturation: int = 45
    muted_value: int = 40
    muted_max_value: int = 210
    sensitivity_fraction: float = 0.20
    verify_third: bool = True
    verify_sensitivity: bool = True

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


DEFAULT_CONFIG = ParserConfig()
