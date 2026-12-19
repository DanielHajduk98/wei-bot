"""Catalog checks. Run: python test_catalog.py"""

from __future__ import annotations

import json
import re
from pathlib import Path

from catalog import WEI67_TEXT_MAX_LENGTH, load_wei_texts

ROOT = Path(__file__).resolve().parent
DISCORD_MESSAGE_LIMIT = 2000
ASCII_LINE_LIMIT = 30
CUSTOM_EMOJI = re.compile(r"(?<!<)(?<!<a):([A-Za-z0-9_]{2,32}):")
# Discord custom emoji markup is longer than the :name: shortcode in wei.json.
EXPANDED_EMOJI = "<:daitaku:123456789012345678>"
# Synthetic dedup counters look unnatural in Discord chat.
SYNTHETIC_TRAILING_ID = re.compile(
    r"(?:·\s*\d+|WEI ASCII #\d+|WEI 67 #\d+)\s*$"
)

WARHAMMER_LINES = [
    "WEI IS THE WILL OF THE EMPEROR!!! 💨 :daitaku:",
    "For the Emperor! WEIIIIIII ... 💥 :daitaku:",
    "Wei, and know no fear ... ⚔️",
    "BLOOD FOR THE BLOOD GOD! ...wei?! 🩸",
    "WAAAGH! ...WEIIIIII 💖🥳",
    "In the grim darkness of the far future there is only WEI!",
    "Praise the Omnissiah, wei~~ :daitaku:",
    "[heresy detected] wei?! :daitaku:",
    "Purge the unwei!! 🌟 :daitaku:",
    "Wei-boy reporting for duty!! 🫡✌️",
    ":daitaku: Exterminatus? No, WEIterminatus! ✌️",
    "Wei Wei Wei Wei Wei, Imperium of Wei~ :daitaku:",
    "Only in wei do we know peace!!! 🏇",
    ":daitaku: WEI! The Emperor protects!!! 🚀🪩 :daitaku:",
    "Ave Imperator, wei~!!! ☀️",
    "Wei is my shield, wei is my sword! 🕯️ :daitaku:",
    "Let the galaxy wei ... 😎 :daitaku:",
    "Wei shall be my armour! :daitaku:",
    "Wei and the Emperor! ... 🌟",
    "A Space Marine never says wei... WEIIII! ... ✌️💥 :daitaku:",
    "They shall know no fear, only WEI! 🏇 :daitaku:",
    "Wei in the name of the Golden Throne!!! :daitaku:",
    "Burn the heretic, wei the faithful~ 💥🎉",
    "Suffer not the unwei to live ... :daitaku:",
    "Wei, brothers, WEI! 🚀⚙️",
    "Primarch of Wei!! 🛡️",
    "Wei Captain of the Ultramarines~ 🥳🚀",
    "Ave Dominus Nox... wei?~ 👑",
    ":daitaku: The Emperor Wei-s~ 🎉",
    "Wei Wei Wei, the Emperor's Chosen~",
    "Chapter Master of Wei!! ✌️",
    "Inquisitor Wei~ 🕯️ :daitaku:",
    "Commissar Wei says: WEI OR DIE! 💀🎉",
    "Execute the unwei!! 💖💨",
    ":daitaku: Wei, citizens. The Imperium provides!!! 💨🫡",
    "Hail the Emperor, wei for all!!! 🕯️💀 :daitaku:",
    ":daitaku: There is no peace amongst the stars, only WEI!!! :daitaku:",
    "Wei is the Emperor's Grace! :daitaku:",
    "Wei through the Warp~",
    "Navigator Wei, set course for WEI 🕯️",
    "Guardsman Wei, ready! ... 🛡️",
    "Lasgun go PEW, wei go WEIIII!!! ✨🏇",
    "Bolter go BRRR, wei go WEI :daitaku:",
    "Wei means the Emperor loves you!!! :daitaku:",
    "Tech-Priest Wei blesses the machine spirit ☀️✨",
    "Machine spirit says: wei!! 💀 :daitaku:",
    "Wei, rejoice! The Emperor protects! 🏆 :daitaku:",
    ":daitaku: Fear the alien, love the WEI~ :daitaku:",
    "Orks say WAAAGH, I say WEIII~ ⚔️🩸 :daitaku:",
    "Wei of the Ork, by the Ork, for the Ork! ... 💨💀 :daitaku:",
    ":daitaku: Da Boyz go WEI!!! 😎💨",
    "WAAAGH WAAAGH WEIIII 💖 :daitaku:",
    "More Dakka! More WEI! ... 🌟☠️ :daitaku:",
    "Stomp stomp WEI WEI!!! 🏇💀 :daitaku:",
    "Dis one's for da Boyz: WEI!!! ✌️ :daitaku:",
    "Tyranid swarm incoming... WEI?! ... :daitaku:",
    "Chaos undivided? Wei undivided!!! 🪩 :daitaku:",
    "Hail Slaanesh... wei~!!! ☀️🥳 :daitaku:",
    ":daitaku: Praise Khorne's wei ... 🔥",
    "Nurgle's blessing: wei~ ...cough!! :daitaku:",
    "Tzeentch changes all... except wei ... 🫡💀 :daitaku:",
    ":daitaku: Wei, mon-keigh! ... 💨🪩 :daitaku:",
    "Eldar prophecy: WEI!! :daitaku:",
    "Necron awakening: ...wei :daitaku:",
    "Tau'va... wei'va!~ 🔥",
    "For the Greater Good, WEI! ... 👑🏆",
    "Wei, Primaris style! ✨🏇",
    "Wei, Black Templar style :daitaku:",
    "Wei, Space Wolf style, AWOOO WEI ... ☀️🏆 :daitaku:",
    "Wei, Blood Angel style 🩸 🕯️🪩 :daitaku:",
    "Wei, Dark Angel style (secretly)~",
    "Wei, Death Guard style 🤢 💨🫡 :daitaku:",
    "Wei, Sister of Battle style!!! 🔥 :daitaku:",
    "Servo skull says wei! ☠️",
    "Cherubim go wei~ :daitaku:",
    "Dreadnought: WEIIII~",
    "Land Raider: WEI-RUMBLE!!! 🕯️",
    "Rhino drives by: wei!!! 🌟 :daitaku:",
    "Baneblade: WEI-BOOM!!! 🫡🛡️",
    ":daitaku: Titan emerges: WEIIIIII~ 💨🏇 :daitaku:",
    "Warp portal opens: wei?! 💥💀",
    ":daitaku: Astropath message: ...wei~ 💨 :daitaku:",
    ":daitaku: Vox-caster crackles: wei, over~ :daitaku:",
    ":daitaku: Roll for initiative: WEI 💨☀️",
    "Wei of 10,000 years!!! 🛡️ :daitaku:",
    ":daitaku: M41: wei. M42: WEI! ⚔️🌟",
    "Forty millennia of wei~ 💖💥 :daitaku:",
    "The Emperor's Tarot: The Wei!!! 🕯️🫡 :daitaku:",
    "Wei, let the galaxy burn 🔥 🕯️ :daitaku:",
    "Cleanse with WEI ✨🚀",
    "Wei, Sergeant! Hold the line! ... 😎🩸 :daitaku:",
    "Wei is not a weakness! 🕯️☠️",
    "Wei, 'ave at 'em!! :daitaku:",
    "Wei, for Cadia!!!! 🌟",
    "Cadia stands... wei!!!! 😆😎 :daitaku:",
    "Gloria in excelsis wei! :daitaku:",
    ":daitaku: Hold the line! WEIIII!!! 💖",
    "WEI! Brother, to the breach!~ ⚔️💨",
    ":daitaku: Dark Imperium: WEI!",
    ":daitaku: Horus Heresy? More like Horus Wei-resy!!! 🕯️🏆",
]


def expanded_length(line: str) -> int:
    return len(CUSTOM_EMOJI.sub(EXPANDED_EMOJI, line))


def code_block_body_lines(line: str) -> list[str]:
    assert line.startswith("```"), "ASCII entries must start with a code fence"
    parts = line.split("```")
    assert len(parts) >= 3, "ASCII entries must be wrapped in triple-backtick fences"
    body = parts[1]
    if body.startswith("\n"):
        body = body[1:]
    if body.endswith("\n"):
        body = body[:-1]
    return body.split("\n") if body else []


def assert_safe_line(line: str) -> None:
    assert line == line.strip()
    assert line
    assert "@everyone" not in line
    assert "@here" not in line
    assert "<@" not in line
    assert expanded_length(line) <= DISCORD_MESSAGE_LIMIT


def test_wei_json_loads_cleanly() -> None:
    path = ROOT / "wei.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list), "wei.json must be a list of strings"
    assert len(raw) == 10000, "wei.json must keep 10,000 entries"
    assert all(isinstance(item, str) for item in raw)

    lines = load_wei_texts(path)
    assert len(lines) == len(raw), "loader dropped lines from wei.json"
    assert len(set(lines)) == len(lines)

    ascii_lines = [line for line in lines if line.startswith("```")]
    assert len(ascii_lines) == 100, "wei.json must include 100 ASCII art entries"
    for warhammer in WARHAMMER_LINES:
        assert warhammer in lines, "Warhammer-themed wei.json lines must stay untouched"

    for line in lines:
        assert_safe_line(line)
        if line.startswith("```"):
            assert len(line) <= DISCORD_MESSAGE_LIMIT
            for art_line in code_block_body_lines(line):
                assert len(art_line) <= ASCII_LINE_LIMIT, art_line
        else:
            assert 1 <= len(line) <= 200


def test_wei67_json_loads_cleanly() -> None:
    path = ROOT / "wei67.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list), "wei67.json must be a list of strings"
    assert len(raw) == 1000, "wei67.json must contain exactly 1,000 entries"
    assert all(isinstance(item, str) for item in raw)
    assert len(set(raw)) == 1000, "wei67.json entries must be unique"

    lines = load_wei_texts(path, max_length=WEI67_TEXT_MAX_LENGTH)
    assert len(lines) == 1000, "loader dropped lines from wei67.json"
    assert lines == [item.strip() for item in raw]

    wei_lines = set(load_wei_texts(ROOT / "wei.json"))
    assert wei_lines.isdisjoint(lines), "wei67.json must stay exclusive from wei.json"

    walls = [line for line in lines if len(line) >= 300 and not line.startswith("```")]
    ascii_lines = [line for line in lines if line.startswith("```")]
    assert 100 <= len(walls) <= 150, "about 10-15% of wei67.json should be chaotic walls"
    assert ascii_lines, "wei67.json must include ASCII art entries"

    for line in lines:
        assert_safe_line(line)
        assert len(line) <= WEI67_TEXT_MAX_LENGTH
        if line.startswith("```"):
            for art_line in code_block_body_lines(line):
                assert len(art_line) <= ASCII_LINE_LIMIT, art_line


def test_no_synthetic_trailing_ids() -> None:
    wei67 = json.loads((ROOT / "wei67.json").read_text(encoding="utf-8"))
    wei = json.loads((ROOT / "wei.json").read_text(encoding="utf-8"))
    for line in wei67:
        assert not SYNTHETIC_TRAILING_ID.search(line), line
    for line in wei:
        if line.startswith("```"):
            assert not SYNTHETIC_TRAILING_ID.search(line), line


if __name__ == "__main__":
    test_wei_json_loads_cleanly()
    test_wei67_json_loads_cleanly()
    test_no_synthetic_trailing_ids()
    print("catalog ok")
