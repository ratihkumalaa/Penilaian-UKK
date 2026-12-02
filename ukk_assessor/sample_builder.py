"""Helper to generate a realistic Construct 3 .c3p sample project for demos and tests."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path


def create_sample_c3p(target_path: str | Path) -> Path:
    """Create a sample Construct 3 Platformer .c3p archive at target_path."""
    out = Path(target_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    c3proj = {
        "projectFormatVersion": 1,
        "name": "Petualangan Nusantara UKK",
        "version": "1.0.0.0",
        "author": "Peserta UKK",
        "uniqueId": "sample-ukk-c3-2026",
        "viewportWidth": 1280,
        "viewportHeight": 720,
        "usedPlugins": [
            {"id": "Sprite", "name": "Sprite"},
            {"id": "Text", "name": "Text"},
            {"id": "Keyboard", "name": "Keyboard"},
            {"id": "Mouse", "name": "Mouse"},
            {"id": "Audio", "name": "Audio"},
            {"id": "Arr", "name": "Array"},
            {"id": "TiledBg", "name": "Tiled Background"},
        ],
        "usedBehaviors": [
            {"id": "Platform", "name": "Platform"},
            {"id": "solid", "name": "Solid"},
            {"id": "scrollto", "name": "Scroll To"},
            {"id": "Bullet", "name": "Bullet"},
        ],
        "layouts": {"items": ["MainMenu", "Level1", "GameOver"], "subfolders": []},
        "eventSheets": {"items": ["MenuEvents", "GameplayEvents"], "subfolders": []},
        "objectTypes": {
            "items": [
                "PlayerHero",
                "GroundTile",
                "CoinItem",
                "EnemySlime",
                "ScoreText",
                "StartButton",
                "Keyboard",
                "Mouse",
                "Audio",
                "ItemArray",
            ],
            "subfolders": [],
        },
    }

    layouts = {
        "layouts/MainMenu.json": {
            "name": "MainMenu",
            "eventSheet": "MenuEvents",
            "width": 1280,
            "height": 720,
            "layers": [
                {"name": "Background", "instances": [{"type": "GroundTile"}]},
                {"name": "UI", "instances": [{"type": "StartButton"}, {"type": "ScoreText"}]},
            ],
        },
        "layouts/Level1.json": {
            "name": "Level1",
            "eventSheet": "GameplayEvents",
            "width": 2560,
            "height": 720,
            "layers": [
                {"name": "Background", "instances": []},
                {
                    "name": "Game",
                    "instances": [
                        {"type": "PlayerHero"},
                        {"type": "GroundTile"},
                        {"type": "CoinItem"},
                        {"type": "EnemySlime"},
                    ],
                },
                {"name": "HUD", "instances": [{"type": "ScoreText"}]},
            ],
        },
        "layouts/GameOver.json": {
            "name": "GameOver",
            "eventSheet": "MenuEvents",
            "width": 1280,
            "height": 720,
            "layers": [
                {"name": "UI", "instances": [{"type": "ScoreText"}, {"type": "StartButton"}]},
            ],
        },
    }

    event_sheets = {
        "eventSheets/MenuEvents.json": {
            "name": "MenuEvents",
            "events": [
                {"eventType": "comment", "text": "Navigasi menu utama ke Level 1 dengan Mouse"},
                {
                    "eventType": "block",
                    "conditions": [
                        {"id": "on-object-clicked", "objectClass": "Mouse", "parameters": {"object": "StartButton"}}
                    ],
                    "actions": [
                        {"id": "play", "objectClass": "Audio", "parameters": {"audio-file": "coin"}},
                        {"id": "go-to-layout", "objectClass": "System", "parameters": {"layout": "Level1"}},
                    ],
                    "children": [],
                },
            ],
        },
        "eventSheets/GameplayEvents.json": {
            "name": "GameplayEvents",
            "events": [
                {"eventType": "variable", "name": "Score", "type": "number", "initialValue": "0"},
                {"eventType": "variable", "name": "Health", "type": "number", "initialValue": "3"},
                {"eventType": "variable", "name": "PlayerName", "type": "string", "initialValue": "\"Nusantara\""},
                {"eventType": "comment", "text": "Kontrol pemain, Data Array, random spawn, dan koleksi koin"},
                {
                    "eventType": "group",
                    "title": "Array & Random Spawn",
                    "children": [
                        {
                            "eventType": "block",
                            "conditions": [{"id": "on-start-of-layout", "objectClass": "System"}],
                            "actions": [
                                {"id": "set-at-x", "objectClass": "ItemArray", "parameters": {"x": "0", "value": "10"}},
                                {"id": "set-at-x", "objectClass": "ItemArray", "parameters": {"x": "1", "value": "25"}},
                                {
                                    "id": "create-object",
                                    "objectClass": "System",
                                    "parameters": {"x": "random(100, 900)", "y": "choose(200, 350, 450)"},
                                },
                            ],
                            "children": [],
                        }
                    ],
                },
                {
                    "eventType": "group",
                    "title": "Player Movement",
                    "children": [
                        {
                            "eventType": "block",
                            "conditions": [{"id": "is-key-down", "objectClass": "Keyboard"}],
                            "actions": [{"id": "simulate-control", "objectClass": "PlayerHero"}],
                            "children": [],
                        },
                        {
                            "eventType": "block",
                            "conditions": [{"id": "on-key-pressed", "objectClass": "Keyboard"}],
                            "actions": [{"id": "play", "objectClass": "Audio"}],
                            "children": [],
                        },
                    ],
                },
                {
                    "eventType": "group",
                    "title": "Scoring & Enemy Collision",
                    "children": [
                        {
                            "eventType": "block",
                            "conditions": [{"id": "on-collision", "objectClass": "PlayerHero"}],
                            "actions": [
                                {
                                    "id": "add-to-eventvar",
                                    "objectClass": "System",
                                    "parameters": {"value": "ItemArray.At(floor(random(0, 2)))"},
                                },
                                {"id": "destroy", "objectClass": "CoinItem"},
                                {"id": "call-function", "objectClass": "Functions"},
                            ],
                            "children": [],
                        },
                        {
                            "eventType": "block",
                            "conditions": [{"id": "on-collision", "objectClass": "PlayerHero"}],
                            "actions": [{"id": "subtract-from-eventvar", "objectClass": "System"}],
                            "children": [
                                {
                                    "eventType": "block",
                                    "conditions": [{"id": "compare-eventvar", "objectClass": "System"}],
                                    "actions": [{"id": "go-to-layout", "objectClass": "System"}],
                                    "children": [],
                                }
                            ],
                        },
                    ],
                },
                {
                    "eventType": "function-block",
                    "name": "UpdateHUD",
                    "actions": [{"id": "set-text", "objectClass": "ScoreText"}],
                    "children": [],
                },
            ],
        },
    }

    object_types = {
        "objectTypes/PlayerHero.json": {
            "name": "PlayerHero",
            "plugin-id": "Sprite",
            "isGlobal": False,
            "behaviorTypes": [
                {"behaviorId": "Platform", "name": "Platform"},
                {"behaviorId": "scrollto", "name": "ScrollTo"},
            ],
            "instanceVariables": [{"name": "IsInvulnerable", "type": "boolean"}],
        },
        "objectTypes/GroundTile.json": {
            "name": "GroundTile",
            "plugin-id": "TiledBg",
            "isGlobal": False,
            "behaviorTypes": [{"behaviorId": "solid", "name": "Solid"}],
            "instanceVariables": [],
        },
        "objectTypes/CoinItem.json": {
            "name": "CoinItem",
            "plugin-id": "Sprite",
            "isGlobal": False,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
        "objectTypes/EnemySlime.json": {
            "name": "EnemySlime",
            "plugin-id": "Sprite",
            "isGlobal": False,
            "behaviorTypes": [{"behaviorId": "Bullet", "name": "Bullet"}],
            "instanceVariables": [],
        },
        "objectTypes/ScoreText.json": {
            "name": "ScoreText",
            "plugin-id": "Text",
            "isGlobal": False,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
        "objectTypes/StartButton.json": {
            "name": "StartButton",
            "plugin-id": "Sprite",
            "isGlobal": False,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
        "objectTypes/Keyboard.json": {
            "name": "Keyboard",
            "plugin-id": "Keyboard",
            "isGlobal": True,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
        "objectTypes/Mouse.json": {
            "name": "Mouse",
            "plugin-id": "Mouse",
            "isGlobal": True,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
        "objectTypes/Audio.json": {
            "name": "Audio",
            "plugin-id": "Audio",
            "isGlobal": True,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
        "objectTypes/ItemArray.json": {
            "name": "ItemArray",
            "plugin-id": "Arr",
            "isGlobal": True,
            "behaviorTypes": [],
            "instanceVariables": [],
        },
    }

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project.c3proj", json.dumps(c3proj, indent=2))
        for rel, data in layouts.items():
            zf.writestr(rel, json.dumps(data, indent=2))
        for rel, data in event_sheets.items():
            zf.writestr(rel, json.dumps(data, indent=2))
        for rel, data in object_types.items():
            zf.writestr(rel, json.dumps(data, indent=2))
        zf.writestr("scripts/helpers.js", "export function clampScore(v) { return Math.max(0, v); }\n")
        zf.writestr("sounds/coin.webm", b"WEBM_PLACEHOLDER")

    return out


if __name__ == "__main__":
    dest = Path(__file__).resolve().parent.parent / "data" / "samples" / "sample_platformer.c3p"
    create_sample_c3p(dest)
    print(f"Sample created: {dest}")
