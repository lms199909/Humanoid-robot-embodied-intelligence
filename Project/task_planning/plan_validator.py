"""Validate a ``SkillSequence`` before it reaches the executor.

The LLM (or a template) produces structured JSON; this validator rejects
unknown skill ids and obviously malformed parameters so the executor never
receives a plan it cannot run.  It is intentionally conservative: unknown
parameter keys are allowed (skills may grow new parameters), but known keys
must have the right type / range.
"""
from __future__ import annotations

from .skill_library import SkillLibrary

_NUMERIC_PARAMS = {
    "force": (0.0, None),       # > 0
    "angle_deg": (None, None),
    "speed": (0.0, None),
    "timeout_s": (0.0, None),
    "precision_miss": (0.0, None),
}
_BOOL_PARAMS = {"retry", "wait_for_perception"}
_STRING_PARAMS = {"precision", "mode"}


class PlanValidator:
    def __init__(self, skill_library: SkillLibrary | None = None, max_skills: int = 64):
        self.skills = skill_library or SkillLibrary()
        self.max_skills = max_skills

    def validate_skill(self, skill, index: int = 0) -> list[str]:
        errors: list[str] = []
        prefix = f"skill[{index}]"
        if not getattr(skill, "id", ""):
            return [f"{prefix}: empty skill id"]
        if skill.id not in self.skills.SKILLS:
            return [f"{prefix}: unknown skill {skill.id!r}"]
        params = getattr(skill, "params", None)
        if not isinstance(params, dict):
            return [f"{prefix}: params must be a dict"]

        for key, (lo, hi) in _NUMERIC_PARAMS.items():
            if key not in params:
                continue
            v = params[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(f"{prefix}: param {key!r} must be numeric")
                continue
            if lo is not None and v <= lo:
                errors.append(f"{prefix}: param {key!r} must be > {lo}")
            if hi is not None and v >= hi:
                errors.append(f"{prefix}: param {key!r} must be < {hi}")

        for key in _BOOL_PARAMS:
            if key in params and not isinstance(params[key], bool):
                errors.append(f"{prefix}: param {key!r} must be bool")
        for key in _STRING_PARAMS:
            if key in params and not isinstance(params[key], str):
                errors.append(f"{prefix}: param {key!r} must be str")

        if "target" in params:
            t = params["target"]
            if isinstance(t, str):
                pass
            elif isinstance(t, (list, tuple)) and len(t) == 3 and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in t
            ):
                pass
            else:
                errors.append(f"{prefix}: param 'target' must be a str or [x, y, z]")
        return errors

    def validate(self, sequence) -> list[str]:
        if sequence is None:
            return ["empty sequence"]
        skills = getattr(sequence, "skills", None)
        if not isinstance(skills, list):
            return ["sequence.skills must be a list"]
        if not skills:
            return ["empty sequence"]
        if len(skills) > self.max_skills:
            return [f"sequence too long ({len(skills)} > {self.max_skills})"]
        errors: list[str] = []
        for i, skill in enumerate(skills):
            errors.extend(self.validate_skill(skill, i))
        return errors

    def validate_or_raise(self, sequence) -> None:
        errors = self.validate(sequence)
        if errors:
            raise ValueError("; ".join(errors))


__all__ = ["PlanValidator"]
