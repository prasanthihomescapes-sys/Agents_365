"""Versioned draft skill: can select evidence but cannot invent or publish it."""
SKILL = "campaign.draft@1"


def compose(longlist, selected):
    return [dict(longlist[key]) for key in selected if key in longlist]
