"""Model-directed poster creation. No generated code or external assets."""

import json
from html import escape

PALETTES = {
    "aurora": ("#102050", "#2bccb0", "#f7ffcb"),
    "sunset": ("#612069", "#ff927a", "#fff4ae"),
    "glacier": ("#132d5e", "#87c8ff", "#fbfdff"),
    "forest": ("#133736", "#27ad89", "#ffd772"),
}
OPTIONS = {
    "palette": list(PALETTES),
    "scene": ["forest", "mountains", "village", "ocean"],
    "sky": ["sun", "moon", "stars"],
    "weather": ["snow", "clear"],
}
SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string", "enum": v} for k, v in OPTIONS.items()},
    "required": list(OPTIONS),
    "additionalProperties": False,
}


def poster(ask, prompt):
    desc = "Choose the best scene for this poster. Return JSON only. " + json.dumps(OPTIONS)
    answer = ask(desc, prompt, schema=SCHEMA)
    settings = json.loads(answer["answer"])
    if not isinstance(settings, dict) or any(
        settings.get(k) not in choices for k, choices in OPTIONS.items()
    ):
        raise ValueError()
    return {
        **answer,
        "answer": " · ".join(settings[k] for k in OPTIONS),
        "art": render(settings, prompt),
    }


def render(settings, prompt):
    night, haze, light = PALETTES[settings["palette"]]
    scene = settings["scene"]
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 640" width="960" height="640"><title>{escape(prompt)}</title><defs><linearGradient id="a" x2="0" y2="1"><stop stop-color="{night}"/><stop offset="1" stop-color="{haze}"/></linearGradient></defs><rect width="960" height="640" fill="url(#a)"/>'
    ]

    def circle(x, y, r, color):
        svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>')

    if settings["sky"] != "stars":
        circle(660, 214, 108, light)
        if settings["sky"] == "moon":
            circle(700, 180, 97, night)
    for i in range(44):
        circle((i * 253) % 950, (i * i * 71) % 275, 1 + i % 2, "white")
    if scene == "ocean":
        svg.append(f'<rect y="340" width="960" height="300" fill="{night}"/>')
        for i in range(72):
            x = i * 197 % 925
            y = 350 + i * 113 % 290
            svg.append(
                f'<path d="M{x} {y}q15 -8 40 0" fill="none" stroke="{light if abs(x - 650) < 80 else haze}" stroke-width="3"/>'
            )
    else:
        for x, y, w in [(120, 190, 340), (360, 130, 320), (790, 260, 450)]:
            svg.append(
                f'<path fill="{night}" d="M{x - w} 540 L{x} {y} {x + w} 540Z"/><path fill="white" d="M{x} {y}l{-w // 4} {(540 - y) // 4} 56 -18 28 25 27 -30 50 26Z"/>'
            )
        svg.append(f'<path fill="{haze}" d="M0 420Q180 380 500 460T960 412V640H0Z"/>')
        if scene in ("forest", "village"):
            for i in range(17):
                x = i * 119 % 990
                y = 435 + i * 43 % 105
                if scene == "village" and i % 3 == 0:
                    svg.append(
                        f'<path fill="{night}" d="M{x} {y}v-64l45 -43 45 43v64Z"/><rect x="{x + 23}" y="{y - 52}" width="18" height="26" fill="{light}"/>'
                    )
                else:
                    for j in range(3):
                        svg.append(f'<path fill="{night}" d="M{x} {y - j * 35 - 82}l-40 85h80Z"/>')
        svg.append('<path fill="white" d="M0 524Q400 638 960 495V640H0Z"/>')
    if settings["weather"] == "snow":
        for i in range(92):
            circle((i * 173) % 960, (i * 257) % 610, i % 4 + 1, "white")
    return "".join(svg) + "</svg>"
