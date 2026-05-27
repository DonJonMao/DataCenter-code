from __future__ import annotations

import ipaddress
from typing import Any

from pydantic import BaseModel, Field

from datacenter_rag.config import ValidationSettings


class ValidationIssue(BaseModel):
    code: str
    message: str


class ValidationResult(BaseModel):
    is_valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


class RuleValidator:
    def __init__(self, settings: ValidationSettings) -> None:
        self.settings = settings

    def validate(self, slot_code: str, value: Any) -> ValidationResult:
        issues: list[ValidationIssue] = []
        if slot_code in {"location.address", "location.data_center_name", "location.building_code"}:
            if not isinstance(value, str) or not value.strip():
                issues.append(ValidationIssue(code="empty_text", message="Expected non-empty text value."))

        if slot_code in {"environment.temperature_range_c", "environment.humidity_range_pct"}:
            if not isinstance(value, dict):
                issues.append(ValidationIssue(code="range_type", message="Expected range dictionary."))
            else:
                low = value.get("min")
                high = value.get("max")
                if low is None or high is None or low > high:
                    issues.append(ValidationIssue(code="range_invalid", message="Invalid min/max range."))
                if slot_code == "environment.humidity_range_pct" and (
                    low < 0 or high > 100
                ):
                    issues.append(
                        ValidationIssue(code="humidity_invalid", message="Humidity must be between 0 and 100.")
                    )

        if slot_code.startswith("network.") and "ip" in slot_code:
            if isinstance(value, str) and "/" in value:
                try:
                    ipaddress.ip_network(value, strict=False)
                except ValueError:
                    issues.append(ValidationIssue(code="cidr_invalid", message="Invalid CIDR string."))
            elif isinstance(value, str):
                try:
                    ipaddress.ip_address(value)
                except ValueError:
                    issues.append(ValidationIssue(code="ip_invalid", message="Invalid IP address."))

        if slot_code in {"power.generator_count", "power.generator_unit_kw", "rack.power_capacity_kw"}:
            if not isinstance(value, int | float) or value <= 0:
                issues.append(ValidationIssue(code="number_invalid", message="Expected positive number."))

        return ValidationResult(is_valid=not issues, issues=issues)

    def format_value(self, slot_code: str, value: Any) -> str:
        if isinstance(value, bool):
            return "是" if value else "否"
        if isinstance(value, dict) and slot_code == "rack.spec_mm":
            return (
                f"{value.get('width_mm', '')}mm*{value.get('depth_mm', '')}mm*"
                f"{value.get('height_mm', '')}mm"
            )
        if isinstance(value, dict) and slot_code == "environment.temperature_range_c":
            return f"{value.get('min')}℃-{value.get('max')}℃"
        if isinstance(value, dict) and slot_code == "environment.humidity_range_pct":
            return f"{value.get('min')}%-{value.get('max')}%"
        if isinstance(value, dict):
            return str(value)
        return str(value)
