"""Validate the form summaries shared by web reads and writes."""

from collections.abc import Iterator


def observed_forms(value: object) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        return []
    return [form for form in value if _valid_form_summary(form)]


def post_forms_with_fields(value: object) -> Iterator[dict]:
    for form in observed_forms(value):
        if form["method"] == "POST" and form.get("url") and "fields" in form:
            yield form


def _valid_form_summary(form: object) -> bool:
    if not isinstance(form, dict) or not isinstance(form.get("method"), str) or not form["method"]:
        return False
    if any(key in form and not isinstance(form[key], str) for key in ("url", "heading")):
        return False
    labels = form.get("submit_labels", ())
    if not isinstance(labels, (list, tuple)) or not all(isinstance(label, str) for label in labels):
        return False
    fields = form.get("fields", ())
    return isinstance(fields, (list, tuple)) and all(
        isinstance(field, dict)
        and isinstance(field.get("name"), str)
        and field["name"]
        and isinstance(field.get("type", ""), str)
        for field in fields
    )
