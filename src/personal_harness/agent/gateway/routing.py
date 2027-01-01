"""Choose initial, specialist and recovery models from the gateway allowlist."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection

    from personal_harness.minimal_harness import MinimalAgentOptions

FLASH_MODEL = "vnptai-hackathon-2026/v-flash"
SWIFT_MODEL = "vnptai-hackathon-2026/v-swift"
PRO_MODEL = "vnptai-hackathon-2026/v-pro"
VNPT_MODELS = frozenset({FLASH_MODEL, SWIFT_MODEL, PRO_MODEL})


@dataclass(frozen=True, slots=True)
class ModelRoute:
    reason: str
    order: tuple[str, ...]

    @property
    def model(self) -> str:
        return self.order[0]


@dataclass(frozen=True, slots=True)
class ModelConfiguration:
    initial_model: str
    initial_reason: str
    specialist: str | None
    fallback_order: tuple[str, ...]

    def route(
        self, *, phase: str, recent_image: bool, timed_out_models: Collection[str] | None = None
    ) -> ModelRoute:
        preferred, reason = self.initial_model, self.initial_reason
        if self.specialist and (recent_image or phase != "work"):
            preferred = self.specialist
            reason = "specialist_for_observed_image" if recent_image else f"specialist_for_{phase}"

        order = (preferred, *self.fallback_order)
        if timed_out_models is not None and self.fallback_order and self.specialist:
            order = (preferred, self.specialist, *self.fallback_order)
        order = tuple(dict.fromkeys(order))
        if timed_out_models:
            order = tuple(model for model in order if model not in timed_out_models) or order

        return ModelRoute(reason if order[0] == preferred else "gateway_timeout_fallback", order)


def select_models(
    model: str, models: Collection[str], options: MinimalAgentOptions, *, desktop: bool, local_desktop: bool, app_write: bool
) -> ModelConfiguration:
    initial_reason = "gateway_default"
    if options.initial_model:
        model = options.initial_model
        if model not in models:
            raise ValueError("initial_model phải thuộc danh sách VNPTAI_MODELS.")
        initial_reason = "configured_initial_model"
    elif local_desktop and PRO_MODEL in models:
        model, initial_reason = PRO_MODEL, "desktop_visual_workflow"
    elif app_write and SWIFT_MODEL in models:
        model, initial_reason = SWIFT_MODEL, "web_service_workflow"
    specialist = options.specialist_model
    if specialist and specialist not in models:
        raise ValueError("specialist_model phải thuộc danh sách VNPTAI_MODELS.")
    if specialist is None and app_write and options.allow_model_fallback and PRO_MODEL in models:
        specialist = PRO_MODEL
    fallback_order = ()
    if options.allow_model_fallback:
        alternates = (
            (SWIFT_MODEL, FLASH_MODEL, PRO_MODEL) if desktop else (FLASH_MODEL, SWIFT_MODEL, PRO_MODEL)
        )
        fallback_order = tuple(dict.fromkeys((model, *(name for name in alternates if name in models))))
    return ModelConfiguration(model, initial_reason, specialist, fallback_order)
