"""Choose initial, specialist and recovery models from the gateway allowlist."""

FLASH_MODEL = "vnptai-hackathon-2026/v-flash"
SWIFT_MODEL = "vnptai-hackathon-2026/v-swift"
PRO_MODEL = "vnptai-hackathon-2026/v-pro"
VNPT_MODELS = {FLASH_MODEL, SWIFT_MODEL, PRO_MODEL}


def select_models(model, models, options, *, desktop, local_desktop, app_write):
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
    if (
        specialist is None
        and app_write
        and options.allow_model_fallback
        and PRO_MODEL in models
    ):
        specialist = PRO_MODEL
    recovery_models = (model,)
    if options.allow_model_fallback:
        alternates = (
            (SWIFT_MODEL, FLASH_MODEL, PRO_MODEL)
            if desktop
            else (FLASH_MODEL, SWIFT_MODEL, PRO_MODEL)
        )
        recovery_models = tuple(
            dict.fromkeys((model, *(name for name in alternates if name in models)))
        )
    return model, initial_reason, specialist, recovery_models
