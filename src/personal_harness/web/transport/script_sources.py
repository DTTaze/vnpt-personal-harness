"""Prepare the observed data needed by task-container scripts."""

from ..evidence.forms import post_forms_with_fields
from .origins import observed_cookie, observed_web_sources


def web_script_sources(sources: dict) -> dict[str, dict]:
    prepared = {}
    for url, _, source in observed_web_sources(sources):
        page = {
            key: path for key in ("data_path", "json_path")
            if isinstance(path := source.get(key), str) and path
        }
        if cookie_file := observed_cookie(source):
            page["cookie_file"] = cookie_file
        if forms := list(post_forms_with_fields(source.get("forms"))):
            page["forms"] = [
                {
                    "method": form["method"],
                    "url": form["url"],
                    "fields": [{"name": field["name"], "type": field.get("type", "")} for field in form["fields"]],
                }
                for form in forms
            ]
        prepared[url] = page
    return prepared
