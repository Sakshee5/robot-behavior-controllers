"""Shared selection and collection schemas for the configured music provider."""

from . import spotify as provider

options = provider.options
ITEM_ID = {"type": "string", "minLength": 1, "maxLength": 128}
TIME_RANGE = {
    "type": "string",
    "oneOf": [{"const": value, "title": title} for value, title in options.TIME_RANGES.items()],
}


def collection_rules(field, *excluded):
    # Top-level defaults are applied before validation. Keep conditional defaults
    # on the matching branch so selections never acquire collection arguments.
    for source in provider.COLLECTIONS:
        properties = {field: {"const": source}, **dict.fromkeys(excluded, False)}
        properties["time_range"] = {"default": options.DEFAULT_PERIOD} if source in options.PERIOD_SOURCES else False
        if field == "source":
            properties["limit"] = {"default": options.PLAY_LIMIT}
        yield {"required": [field], "properties": properties}
