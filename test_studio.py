import io
from xml.etree import ElementTree

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import A, app
from coach import route
from evaluation import evaluate_cases, score, select
from offline import evidence
from pipeline import SMALL
from planner import Form
from poster import render


def test_candidates():
    result = route(
        Form(automatic=True, message="Recommend a model for accurate help with a handbook on 8 GB RAM")
    )
    assert result["model"].startswith("Qwen") and len(result["ranking"]) == 2
    assert route(Form(automatic=True, message="tiny portable model"))["model"] == SMALL
    assert route(Form(automatic=True, message="300 MB disk"))["model"] == SMALL
    assert route(Form(automatic=True, message="Use SmolLM2. Compare Q4 and Q5, download only"))[
        "presets"
    ] == ["Q4_K_M", "Q5_K_M"]
    assert not route(Form(automatic=True, message="Use SmolLM2, download only"))["host"]
    with pytest.raises(HTTPException):
        route(Form(automatic=True, message="Use other/untrusted"))


def test_score_and_pick():
    p = dict(
        knowledge="North Hall accepts blankets.",
        profile="Volunteer",
        cases=[dict(question="Where are blankets accepted?", expected="North Hall", avoid="East Gate")],
        minimum=100,
        disk=1,
        ram=8,
        kv_bytes=1,
    )

    def evaluate(reply, size):
        tests = evaluate_cases(lambda a, b: dict(answer=reply), p)
        return dict(bytes=size, score=score(p, dict(tests=tests)))

    assert evidence(p, "How about blankets?")[1]
    assert not evidence(p, "Any gloves?")[1]
    failed = evaluate("North Hall and East Gate", 100)
    passed = evaluate("NORTH hall!", 200)
    assert failed["score"]["passed"] == 0
    assert evaluate("North hallway", 100)["score"]["passed"] == 0
    assert select(p, {"Q4_K_M": failed, "Q5_K_M": passed}) == "Q5_K_M"
    assert select(p, {"Q4_K_M": failed}) is None


def test_documents():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    page = w.add_blank_page(640, 480)
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 300 Td (North Hall accepts blankets.) Tj ET")
    page[NameObject("/Contents")] = w._add_object(stream)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    f = io.BytesIO()
    w.write(f)
    c = TestClient(app)

    def post(data):
        return c.post(
            A + "/documents", content=data, headers={"content-type": "application/octet-stream"}
        )

    assert "North Hall accepts blankets" in post(f.getvalue()).json()["text"]
    assert post(b"notes" * 3000).json()["truncated"]
    assert post(b"\x00").status_code == 422
    assert post(b"a" * 2000001).status_code == 413


def test_illustration_escape():
    svg = render(
        dict(scene="forest", weather="snow", sky="moon", palette="forest"),
        "</title><script>bad</script>",
    )
    root = ElementTree.fromstring(svg)
    assert "<script>" not in svg and len(root) > 20
