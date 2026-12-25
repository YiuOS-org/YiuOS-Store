"""The Store's apps, and the files made from their descriptions."""

import dataclasses
import json
import pathlib

import yaml

from yiustore.rules import App

CATALOG = pathlib.Path(__file__).resolve().parent.parent / "catalog.json"


class CatalogError(Exception):
    """catalog.json has a mistake. The message is for the owner."""


@dataclasses.dataclass(frozen=True)
class Catalog:
    address: str
    remote: str
    apps: dict[str, App]
    recommended: list[dict]


def load(path=CATALOG):
    try:
        data = json.loads(pathlib.Path(path).read_text("utf-8"))
        apps = [App(**app) for app in data["apps"]]
        return Catalog(address=data["address"], remote=data["remote"],
                       apps={app.id: app for app in apps}, recommended=data["recommended"])
    except json.JSONDecodeError as error:
        raise CatalogError(f"catalog.json has a mistake near line {error.lineno}. "
                           "Look for a missing comma or quote there or just above.") from error
    except (KeyError, TypeError) as error:
        raise CatalogError(f"catalog.json has a missing or misspelled name: {error}") from error


def write_metadata(app, versions, out):
    """Write the description file that F-Droid's tools read."""
    newest = max(versions, key=lambda facts: facts.version_code)
    data = {
        "Name": app.name,
        "Summary": app.summary,
        "Description": app.description,
        "Categories": app.categories,
        "License": app.license,
        "SourceCode": app.source,
        "AllowedAPKSigningKeys": app.signer,
        "CurrentVersion": newest.version_name,
        "CurrentVersionCode": newest.version_code,
    }
    (out / f"{app.id}.yml").write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), "utf-8")


def yiu_json(catalog, timestamp_ms):
    """What Yiu Store needs beyond F-Droid's format."""
    return json.dumps({
        "version": 1,
        "timestamp": timestamp_ms,
        "recommended": catalog.recommended,
        "permissions": {app.id: app.permissions for app in catalog.apps.values()},
    }, ensure_ascii=False, indent=1).encode("utf-8")
