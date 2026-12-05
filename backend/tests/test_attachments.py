"""File and image attachments: validation by content, extraction, isolation, delivery to models."""
import io
import zipfile
from pathlib import Path

import httpx
import pytest

from app.core.config import get_settings
from app.db import session as dbs
from app.providers.manager import ProviderManager
from tests.fakes import CSRF, FakeProvider, register, use_fake_providers

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def make_pdf(text: str | None) -> bytes:
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode() if text else b""
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % xref


def make_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return buf.getvalue()


@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()
    dbs.reset_engine()
    from app.main import create_app
    app = create_app()
    providers = {"gemini": FakeProvider("gemini", {"gemini-flash": "I see it"}),
                 "deepseek": FakeProvider("deepseek", {"deepseek-chat": "text only"})}
    use_fake_providers(app, monkeypatch, ProviderManager(providers), providers=("gemini", "deepseek"))
    async with app.router.lifespan_context(app):
        def client():
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers=CSRF)
        async with client() as a, client() as b:
            await register(a, "a@example.com")
            await register(b, "b@example.com")
            a.providers, a.other, a.tmp = providers, b, tmp_path
            yield a
    get_settings.cache_clear()


async def up(c, name, data, mime="application/octet-stream"):
    return await c.post("/api/attachments", files={"file": (name, data, mime)})


async def chat(c, **body):
    return await c.post("/api/chat/stream", json=body)


GEM = {"provider": "gemini", "model_id": "gemini-flash"}


async def test_text_file_is_accepted_and_reported(env):
    r = await up(env, "notes.txt", b"hello world")
    assert r.status_code == 201 and r.json()["kind"] == "document" and r.json()["chars"] == 11


async def test_type_comes_from_content_not_name_or_browser(env):
    r = await up(env, "innocent.txt", PNG, "text/plain")
    assert r.json()["kind"] == "image" and r.json()["mime"] == "image/png"
    r = await up(env, "x.png", b"<svg onload=alert(1)></svg>", "image/png")
    assert r.status_code == 422                        # not an image; ".png" is not a text type either
    r = await up(env, "x.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml")
    assert r.status_code == 422


async def test_rejects_empty_binary_and_oversized(env):
    assert (await up(env, "e.txt", b"")).status_code == 422
    assert (await up(env, "b.txt", b"abc\x00def")).status_code == 422
    assert (await up(env, "big.png", PNG + b"0" * (5 * 1024 * 1024))).status_code == 422
    assert (await up(env, "run.exe", b"MZ" + b"a" * 20)).status_code == 422


async def test_pdf_and_docx_text_extraction(env):
    r = await up(env, "a.pdf", make_pdf("Hello PDF world"))
    assert r.status_code == 201, r.text
    assert r.json()["mime"] == "application/pdf" and r.json()["chars"] > 5
    r = await up(env, "a.docx", make_docx("Quarterly &amp; annual report"))
    assert r.status_code == 201 and r.json()["chars"] == len("Quarterly & annual report")
    r = await up(env, "scan.pdf", make_pdf(None))
    assert r.status_code == 422 and "scanned" in r.text.lower()
    assert (await up(env, "bad.pdf", b"%PDF-1.4 garbage")).status_code == 422


async def test_long_document_is_cut_and_flagged(env):
    r = await up(env, "long.txt", b"a" * 70_000)
    assert r.json()["truncated"] is True and r.json()["chars"] == 60_000


async def test_document_text_reaches_the_model_prompt(env):
    att = (await up(env, "notes.txt", b"The launch is on Friday.")).json()
    r = await chat(env, message="When is the launch?", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])
    assert r.status_code == 200
    prompt = env.providers["gemini"].requests[-1].prompt
    assert "[Attached file: notes.txt]" in prompt and "The launch is on Friday." in prompt
    assert prompt.rstrip().endswith("When is the launch?")
    conv = (await env.get("/api/conversations")).json()[0]
    msgs = (await env.get(f"/api/conversations/{conv['id']}")).json()["messages"]
    assert msgs[0]["content"] == "When is the launch?" and msgs[0]["attachments"][0]["filename"] == "notes.txt"


async def test_image_reaches_the_model_as_base64(env):
    att = (await up(env, "pic.png", PNG)).json()
    r = await chat(env, message="what is this", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])
    assert r.status_code == 200
    imgs = env.providers["gemini"].requests[-1].images
    assert len(imgs) == 1 and imgs[0].mime == "image/png"


async def test_image_to_a_text_only_model_is_refused_not_dropped(env):
    att = (await up(env, "pic.png", PNG)).json()
    r = await chat(env, message="what is this", strategy="direct",
                   direct_model={"provider": "deepseek", "model_id": "deepseek-chat"}, attachment_ids=[att["id"]])
    assert r.status_code == 422 and "do not accept images" in r.text and env.providers["deepseek"].requests == []


async def test_other_users_cannot_use_see_or_delete_my_files(env):
    att = (await up(env, "pic.png", PNG)).json()
    b = env.other
    assert (await b.get(f"/api/attachments/{att['id']}/content")).status_code == 404
    assert (await b.delete(f"/api/attachments/{att['id']}")).status_code == 404
    r = await chat(b, message="steal", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])
    assert r.status_code == 422
    assert (await env.get(f"/api/attachments/{att['id']}/content")).status_code == 200


async def test_preview_is_images_only_and_locked_down(env):
    img = (await up(env, "pic.png", PNG)).json()
    doc = (await up(env, "n.txt", b"<script>alert(1)</script>")).json()
    r = await env.get(f"/api/attachments/{img['id']}/content")
    assert r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in r.headers["content-security-policy"]
    assert (await env.get(f"/api/attachments/{doc['id']}/content")).status_code == 404


async def test_a_file_can_only_be_sent_once_and_at_most_five(env):
    att = (await up(env, "n.txt", b"x")).json()
    assert (await chat(env, message="one", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])).status_code == 200
    assert (await chat(env, message="two", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])).status_code == 422
    ids = [(await up(env, f"{i}.txt", b"x")).json()["id"] for i in range(6)]
    assert (await chat(env, message="many", strategy="direct", direct_model=GEM, attachment_ids=ids)).status_code == 422


async def test_regenerate_keeps_files_and_delete_conversation_removes_them(env):
    att = (await up(env, "pic.png", PNG)).json()
    await chat(env, message="look", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])
    conv = (await env.get("/api/conversations")).json()[0]
    first = (await env.get(f"/api/conversations/{conv['id']}")).json()["messages"][0]
    assert (await env.delete(f"/api/conversations/{conv['id']}/messages/from/{first['id']}")).status_code == 204
    again = await chat(env, message="look", strategy="direct", direct_model=GEM, attachment_ids=[att["id"]])
    assert again.status_code == 200                     # the same file could be re-sent after the edit
    conv = (await env.get("/api/conversations")).json()[0]
    files = list(Path(env.tmp, "data").rglob("attachments/*"))
    assert len(files) == 1
    assert (await env.delete(f"/api/conversations/{conv['id']}")).status_code == 204
    assert list(Path(env.tmp, "data").rglob("attachments/*")) == []


async def test_unsent_file_can_be_removed(env):
    att = (await up(env, "n.txt", b"x")).json()
    assert (await env.delete(f"/api/attachments/{att['id']}")).status_code == 204
    assert list(Path(env.tmp, "data").rglob("attachments/*")) == []


async def test_cache_key_differs_with_images():
    from app.experiments.cache import cache_key
    from app.providers.base import GenerateRequest, ImageInput
    a = GenerateRequest(model="m", prompt="p")
    b = GenerateRequest(model="m", prompt="p", images=[ImageInput("image/png", "QUJD")])
    c = GenerateRequest(model="m", prompt="p", images=[ImageInput("image/png", "REVG")])
    assert len({cache_key("x", a), cache_key("x", b), cache_key("x", c)}) == 3
