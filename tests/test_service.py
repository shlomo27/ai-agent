"""The service from the outside: signed requests in, answers and changes out.

The networks and the model are stand-ins; nothing here leaves the machine.
"""
import asyncio
import base64
import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

SITE = Ed25519PrivateKey.generate()
os.environ["SITE_PUBLIC_KEY"] = base64.b64encode(
    SITE.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
).decode()
os.environ.setdefault("ANTHROPIC_API_KEY", "test")
os.environ.setdefault("PUBLIC_API_URL", "https://agent.example")

import httpx  # noqa: E402

import agent  # noqa: E402
import limits  # noqa: E402
from api.main import app  # noqa: E402
from platforms import base  # noqa: E402

PICTURE = "https://files.example/picture.png"
VIDEO = "https://files.example/clip.mp4"


def headers(method, path, key=SITE, age=0):
    sent = str(int(time.time()) - age)
    signature = key.sign(f"{sent}.{method}.{path}".encode())
    return {"X-Ilmari-Time": sent, "X-Ilmari-Signature": base64.b64encode(signature).decode()}


async def _call(method, path, body=None, head=None):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://agent.example") as client:
        return await client.request(
            method, path, json=body, headers=headers(method, path) if head is None else head
        )


def call(*args, **kwargs):
    return asyncio.run(_call(*args, **kwargs))


def say(text, reason="end_turn"):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=reason)


def use(*calls, text=""):
    blocks = [SimpleNamespace(type="text", text=text)] if text else []
    blocks += [
        SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=args)
        for i, (name, args) in enumerate(calls)
    ]
    return SimpleNamespace(content=blocks, stop_reason="tool_use")


class Model:
    """Answers from a list, and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []
        self.messages = self

    async def create(self, **request):
        self.asked.append({**request, "messages": list(request["messages"])})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer(request) if callable(answer) else answer

    def results(self, turn=-1):
        """What the tools answered, as the model saw it."""
        return [
            (json.loads(b["content"]), b["is_error"])
            for b in self.asked[turn]["messages"][-1]["content"]
        ]


class Networks:
    """Stands in for every network. Remembers each request."""

    def __init__(self):
        self.requests = []
        self.answers = {}

    def __call__(self, request):
        self.requests.append(request)
        where = f"{request.method} {request.url.host}{request.url.path}"
        for part, answer in self.answers.items():
            if part in where:
                return answer(request) if callable(answer) else answer
        if request.url.host == "files.example":
            kind = "video/mp4" if request.url.path.endswith(".mp4") else "image/png"
            return httpx.Response(200, content=b"bytes", headers={"content-type": kind})
        if request.url.host == "graph.facebook.com":
            return httpx.Response(200, json={"id": "11", "post_id": "page_22"})
        if request.url.path == "/2/tweets":
            return httpx.Response(201, json={"data": {"id": "33"}})
        if request.url.path == "/v2/userinfo":
            return httpx.Response(200, json={"sub": "me", "name": "Dana"})
        if request.url.path == "/v2/assets":
            return httpx.Response(200, json={"value": {
                "asset": "urn:li:digitalmediaAsset:1",
                "uploadMechanism": {"com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest": {
                    "uploadUrl": "https://api.linkedin.com/put-here"}},
            }})
        if request.url.path == "/put-here":
            return httpx.Response(201)
        if request.url.path == "/v2/ugcPosts":
            return httpx.Response(201, json={"id": "urn:li:share:44"})
        if request.url.path == "/upload/youtube/v3/videos":
            return httpx.Response(200, headers={"location": "https://www.googleapis.com/put-video"})
        if request.url.path == "/put-video":
            return httpx.Response(200, json={"id": "vid55"})
        return httpx.Response(404, json={"message": f"no stand-in for {where}"})

    def body(self, part):
        found = [r for r in self.requests if part in f"{r.url.host}{r.url.path}"]
        return json.loads(found[-1].content)


class ServiceTest(unittest.TestCase):
    def setUp(self):
        limits._sent.clear()
        self.net = Networks()
        real = httpx.AsyncClient

        def client(*args, **kwargs):
            # The tests' own client talks to the app; everything else is a network.
            kwargs.setdefault("transport", httpx.MockTransport(self.net))
            return real(*args, **kwargs)

        async def public(url):
            if not url.startswith("https://"):
                raise base.NetworkError("The file needs a full https:// address")

        for patch in (
            mock.patch.object(base.httpx, "AsyncClient", client),
            mock.patch.object(base, "_public", public),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def model(self, *answers):
        model = Model(*answers)
        patch = mock.patch.object(agent, "client", lambda: model)
        patch.start()
        self.addCleanup(patch.stop)
        return model

    def chat(self, message="hello", **more):
        state = more.pop("state", {})
        body = {
            "message": message, "session_id": "user1_general", "language": "en",
            "marketing_plan": "free", "state": state, **more,
        }
        return call("POST", "/api/chat", body)


class WhoMayCall(ServiceTest):
    def test_only_signed_requests(self):
        body = {"message": "hi", "session_id": "a"}
        self.model(say("hi"), say("hi"))
        self.assertEqual(call("POST", "/api/chat", body, head={}).status_code, 401)
        other = Ed25519PrivateKey.generate()
        self.assertEqual(call("POST", "/api/chat", body, head=headers("POST", "/api/chat", other)).status_code, 401)
        self.assertEqual(call("POST", "/api/chat", body, head=headers("POST", "/api/chat", age=600)).status_code, 401)
        self.assertEqual(call("POST", "/api/chat", body, head=headers("POST", "/api/publish")).status_code, 401)
        self.assertEqual(call("POST", "/api/chat", body, head=headers("GET", "/api/chat")).status_code, 401)
        junk = {"X-Ilmari-Time": "٣٤", "X-Ilmari-Signature": "x"}
        self.assertEqual(
            call("POST", "/api/chat", body, head=[(k.encode(), v.encode()) for k, v in junk.items()]).status_code, 401
        )
        self.assertEqual(call("POST", "/api/chat", body).status_code, 200)

    def test_what_is_open(self):
        self.assertEqual(call("GET", "/", head={}).status_code, 200)
        self.assertEqual(call("GET", "/uploads/nothing.png", head={}).status_code, 404)
        self.assertEqual(call("GET", "/uploads/..%2f..%2fetc/passwd", head={}).status_code, 404)
        for path in ("/docs", "/openapi.json", "/api/profile/x", "/api/history/x", "/api/debug", "/api/crm/x"):
            self.assertEqual(call("GET", path).status_code, 404, path)
        self.assertEqual(call("GET", "/api/usage/user1", head={}).status_code, 401)
        self.assertEqual(call("GET", "/api/usage/user1?plan=pro").json()["daily"]["limit"], 100)

    def test_a_bad_request_does_not_repeat_the_tokens(self):
        answer = call("POST", "/api/chat", {"message": "x", "session_id": "a b", "social_tokens": {"facebook": "SECRET"}})
        self.assertEqual(answer.status_code, 422)
        self.assertNotIn("SECRET", answer.text)
        self.assertIn("session_id", answer.text)


class Publishing(ServiceTest):
    everything = {"facebook": "FB", "twitter": "TW", "linkedin": "LI", "youtube": "YT", "reddit": "RD"}
    pages = {"facebook": "777"}

    def test_publishes_with_the_customers_own_token(self):
        model = self.model(
            use(("post_content", {"platform": "facebook", "content": "Hello", "hashtags": ["one", "#two"]}),
                ("post_content", {"platform": "twitter", "content": "Hello X"}),
                ("post_content", {"platform": "linkedin", "content": "Hello L", "media_urls": [PICTURE]}),
                ("post_content", {"platform": "youtube", "content": "Title\nMore", "media_urls": [PICTURE, VIDEO]})),
            say("Done"),
        )
        answer = self.chat("yes, publish", social_tokens=self.everything, social_page_ids=self.pages).json()
        self.assertEqual([failed for _, failed in model.results()], [False] * 4)
        self.assertEqual(self.net.body("777/feed"), {"message": "Hello\n\n#one #two"})
        self.assertEqual(self.net.body("/2/tweets"), {"text": "Hello X"})
        post = self.net.body("/v2/ugcPosts")
        self.assertEqual(post["author"], "urn:li:person:me")
        self.assertEqual(post["specificContent"]["com.linkedin.ugc.ShareContent"]["shareMediaCategory"], "IMAGE")
        self.assertEqual(self.net.body("/upload/youtube/v3/videos")["snippet"]["title"], "Title")
        tokens = {r.url.host: r.headers.get("authorization") for r in self.net.requests}
        self.assertEqual(tokens["graph.facebook.com"], "Bearer FB")
        self.assertEqual(tokens["api.twitter.com"], "Bearer TW")
        self.assertEqual(tokens["api.linkedin.com"], "Bearer LI")
        self.assertEqual(tokens["www.googleapis.com"], "Bearer YT")
        # Our own storage must never be handed a customer's token.
        self.assertIsNone(tokens["files.example"])
        actions = answer["state"]["new_actions"]
        self.assertEqual({a["details"]["platform"] for a in actions}, {"facebook", "twitter", "linkedin", "youtube"})
        self.assertTrue(all(a["details"]["url"].startswith("https://") for a in actions))
        self.assertNotIn("FB", json.dumps(answer["state"]))

    def test_nothing_is_published_on_an_account_that_is_not_connected(self):
        with mock.patch.dict(os.environ, {"TWITTER_ACCESS_TOKEN": "OURS", "FACEBOOK_ACCESS_TOKEN": "OURS", "FACEBOOK_PAGE_ID": "1"}):
            model = self.model(
                use(*[("post_content", {"platform": p, "content": "Hi"}) for p in
                      ("twitter", "facebook", "instagram", "tiktok", "reddit", "myspace")]),
                say("I could not"),
            )
            answer = self.chat("publish", social_tokens={"reddit": "RD"}).json()
        self.assertEqual([failed for _, failed in model.results()], [True] * 6)
        self.assertEqual(self.net.requests, [])
        self.assertEqual(answer["state"]["new_actions"], [])

    def test_a_refusal_is_reported_as_it_is(self):
        self.net.answers["777/feed"] = httpx.Response(403, json={"error": {"message": "(#200) needs pages_manage_posts", "code": 200}})
        model = self.model(use(("post_content", {"platform": "facebook", "content": "Hi"})), say("It did not go out"))
        answer = self.chat("publish", social_tokens=self.everything, social_page_ids=self.pages).json()
        result, failed = model.results()[0]
        self.assertTrue(failed)
        self.assertIn("pages_manage_posts", result["error"])
        self.assertEqual(answer["state"]["new_actions"][0]["type"], "post_failed")

    def test_an_expired_connection_says_so_in_hebrew(self):
        self.net.answers["/2/tweets"] = httpx.Response(401, json={"title": "Unauthorized"})
        answer = call("POST", "/api/publish", {"platform": "twitter", "content": "שלום", "token": "T", "language": "he"}).json()
        self.assertFalse(answer["success"])
        self.assertIn("צריך לחבר מחדש", answer["error"])

    def test_x_counts_like_x(self):
        long = "a" * 281
        model = self.model(use(("post_content", {"platform": "twitter", "content": long})), say("too long"))
        self.chat("publish", social_tokens=self.everything)
        self.assertIn("281", model.results()[0][0]["error"])
        self.assertEqual(self.net.requests, [])
        from platforms.twitter import length
        self.assertEqual(length("ש" * 280), 280)
        self.assertEqual(length("🙂"), 2)
        self.assertEqual(length("see https://example.com/" + "x" * 90), 4 + 23)

    def test_the_same_post_twice_goes_out_once(self):
        same = ("post_content", {"platform": "twitter", "content": "Hi"})
        self.model(use(same, same), say("ok"))
        self.chat("publish", social_tokens=self.everything)
        self.assertEqual(len(self.net.requests), 1)

    def test_a_picture_is_a_picture_and_a_video_is_a_video(self):
        for media, path, field in ((PICTURE, "777/photos", "url"), (VIDEO, "777/videos", "file_url")):
            answer = call("POST", "/api/publish", {
                "platform": "facebook", "content": "Hi", "media_urls": [media], "token": "T", "page_id": "777",
            }).json()
            self.assertTrue(answer["success"])
            self.assertEqual(self.net.body(path)[field], media)
        answer = call("POST", "/api/publish", {"platform": "linkedin", "content": "Hi", "media_urls": [VIDEO], "token": "T"}).json()
        self.assertFalse(answer["success"])
        answer = call("POST", "/api/publish", {"platform": "facebook", "content": "Hi", "token": "T"}).json()
        self.assertIn("דף", answer["error"])

    def test_linkedin_moves_to_the_newer_address_only_when_the_old_one_is_gone(self):
        self.net.answers["/v2/ugcPosts"] = httpx.Response(410, json={"message": "gone"})
        versions = []

        def newer(request):
            versions.append(request.headers["linkedin-version"])
            if len(versions) == 1:
                return httpx.Response(426, json={"message": "not active"})
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:9"})

        self.net.answers["/rest/posts"] = newer
        answer = call("POST", "/api/publish", {"platform": "linkedin", "content": "Big (new) thing #one", "token": "T"}).json()
        self.assertTrue(answer["success"], answer)
        self.assertTrue(answer["post_url"].endswith("urn:li:share:9"))
        self.assertEqual(self.net.body("/rest/posts")["commentary"], "Big \\(new\\) thing #one")
        self.assertTrue(all(len(v) == 6 and v.isdigit() for v in versions))
        self.net.answers["/v2/ugcPosts"] = httpx.Response(500, json={"message": "oops"})
        versions.clear()
        answer = call("POST", "/api/publish", {"platform": "linkedin", "content": "Hi", "token": "T"}).json()
        self.assertFalse(answer["success"])
        self.assertEqual(versions, [])

    def test_two_customers_at_the_same_moment(self):
        def model_for(request):
            who = request["messages"][-1]["content"]
            if isinstance(who, list):
                return say("done")
            return use(("post_content", {"platform": "twitter", "content": f"from {who}"}))

        class Everyone:
            messages = property(lambda self: self)

            async def create(self, **request):
                await asyncio.sleep(0.01)
                return model_for(request)

        async def both():
            return await asyncio.gather(*(
                _call("POST", "/api/chat", {
                    "message": name, "session_id": f"{name}_general", "language": "en",
                    "social_tokens": {"twitter": f"token-{name}"},
                    "state": {"profile": {"business_name": name}},
                }) for name in ("anna", "boris", "carla", "dov")
            ))

        with mock.patch.object(agent, "client", lambda: Everyone()):
            answers = asyncio.run(both())
        sent = {(json.loads(r.content)["text"], r.headers["authorization"]) for r in self.net.requests}
        self.assertEqual(sent, {(f"from {n}", f"Bearer token-{n}") for n in ("anna", "boris", "carla", "dov")})
        for answer, name in zip(answers, ("anna", "boris", "carla", "dov")):
            data = answer.json()
            self.assertEqual(data["business_name"], name)
            self.assertEqual(len(data["state"]["new_actions"]), 1)
            self.assertEqual(data["state"]["new_actions"][0]["details"]["content"], f"from {name}")


class Scheduling(ServiceTest):
    tokens = {"twitter": "TW", "facebook": "FB"}

    def soon(self, **more):
        from tools.publishing import ISRAEL
        return (datetime.now(ISRAEL) + timedelta(**(more or {"days": 2}))).strftime("%Y-%m-%dT%H:%M")

    def test_schedules_in_israel_time_and_gives_the_job_back(self):
        when = self.soon()
        self.model(use(("schedule_post", {"platform": "twitter", "content": "Later", "scheduled_for": when})), say("ok"))
        answer = self.chat("schedule", social_tokens=self.tokens).json()
        job, = answer["state"]["new_jobs"]
        self.assertEqual(self.net.requests, [])
        from tools.publishing import ISRAEL
        expected = datetime.fromisoformat(when).replace(tzinfo=ISRAEL).astimezone(timezone.utc)
        self.assertEqual(datetime.fromisoformat(job["scheduled_for"]), expected)
        self.assertEqual((job["platform"], job["content"]), ("twitter", "Later"))

    def test_refuses_what_could_not_go_out_later(self):
        model = self.model(
            use(
                ("schedule_post", {"platform": "twitter", "content": "Hi", "scheduled_for": self.soon(hours=-3)}),
                ("schedule_post", {"platform": "linkedin", "content": "Hi", "scheduled_for": self.soon()}),
                ("schedule_post", {"platform": "twitter", "content": "x" * 300, "scheduled_for": self.soon()}),
                ("schedule_post", {"platform": "twitter", "content": "Hi", "scheduled_for": "tomorrow"}),
                ("schedule_post", {"platform": "instagram", "content": "Hi", "scheduled_for": self.soon()}),
            ),
            say("no"),
        )
        answer = self.chat("schedule", social_tokens=self.tokens).json()
        self.assertEqual([failed for _, failed in model.results()], [True] * 5)
        self.assertEqual(answer["state"]["new_jobs"], [])

    def test_the_monthly_number_of_posts(self):
        def two():
            return use(*[("schedule_post", {"platform": "twitter", "content": f"n{i}", "scheduled_for": self.soon()}) for i in range(2)])
        model = self.model(two(), say("ok"), two(), say("ok"))
        answer = self.chat("schedule", social_tokens=self.tokens, state={"scheduled_this_month": 4}).json()
        self.assertEqual(len(answer["state"]["new_jobs"]), 1)
        self.assertIn("5", model.results(1)[1][0]["error"])
        answer = self.chat("schedule", social_tokens=self.tokens, state={"scheduled_this_month": 4}, marketing_plan="bundle_pro").json()
        self.assertEqual(len(answer["state"]["new_jobs"]), 2)

    def test_cancels_only_what_is_really_waiting(self):
        later = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        jobs = [
            {"job_id": "mine", "platform": "twitter", "content": "A", "scheduled_for": later},
            {"job_id": "gone", "platform": "twitter", "content": "B", "scheduled_for": later, "status": "published"},
        ]
        model = self.model(
            use(("cancel_scheduled_post", {"job_id": "mine"}), ("cancel_scheduled_post", {"job_id": "gone"}),
                ("cancel_scheduled_post", {"job_id": "someone-elses"})),
            use(("list_scheduled_posts", {})), say("ok"),
        )
        answer = self.chat("cancel", state={"jobs": jobs}).json()
        self.assertEqual(answer["state"]["cancelled_jobs"], ["mine"])
        self.assertEqual([f for _, f in model.results(1)], [False, True, True])
        self.assertEqual(model.results()[0][0], {"waiting": []})


class Conversation(ServiceTest):
    def test_the_model_gets_the_facts_and_the_history(self):
        model = self.model(say("ok"))
        self.chat("what now?", social_tokens={"twitter": "TW"}, app_context={"app_name": "Pizza", "app_url": "https://p.example"}, state={
            "business": {"name": "Dana Cakes", "description": "Cakes to order"},
            "history": [
                {"role": "assistant", "content": "orphan"}, {"role": "user", "content": "first"},
                {"role": "assistant", "content": "second"},
            ],
            "actions": [{"type": "post", "description": "Published on X", "at": "2026-01-01T10:00", "details": {"url": "https://x.com/1"}}],
        })
        asked = model.asked[0]
        self.assertEqual([m["content"] for m in asked["messages"]], ["first", "second", "what now?"])
        facts = asked["system"][1]["text"]
        for part in ("Dana Cakes", "Cakes to order", "Pizza", "https://p.example", "Connected: X", "5 scheduled posts a month, 5 left", "https://x.com/1", "/pricing"):
            self.assertIn(part, facts)
        self.assertNotIn("TW", facts.replace("Twitter", ""))
        self.assertEqual(asked["system"][0]["cache_control"], {"type": "ephemeral"})
        for forbidden in ("temperature", "top_p", "top_k"):
            self.assertNotIn(forbidden, asked)

    def test_inside_the_phone_app_nothing_points_to_prices(self):
        model = self.model(say("ok"))
        self.chat("hi", in_app=True)
        self.assertNotIn("/pricing", model.asked[0]["system"][1]["text"])
        self.assertIn("never mention prices", model.asked[0]["system"][1]["text"])

    def test_the_profile_comes_back_to_be_stored(self):
        self.model(use(("save_business_profile", {
            "business_name": "Dana Cakes", "description": "Cakes", "audience_locations": "Haifa",
            "competitors": ["A", " "], "unknown": "x",
        })), say("saved"))
        answer = self.chat("about me").json()
        self.assertTrue(answer["onboarding_complete"])
        profile = answer["state"]["profile"]
        self.assertEqual(profile["target_audience"]["locations"], ["Haifa"])
        self.assertEqual(profile["competitors"], ["A"])
        self.model(say("hi again"))
        again = self.chat("hello", state={"profile": profile}).json()
        self.assertEqual(again["business_name"], "Dana Cakes")
        self.assertIsNone(again["state"]["profile"])

    def test_an_old_profile_with_strange_values_does_not_break_the_chat(self):
        self.model(say("hi"))
        self.assertEqual(self.chat("hi", state={"profile": {"competitors": [{"name": "x"}], "goals": None}}).status_code, 200)

    def test_the_number_of_messages(self):
        self.model(*[say("ok")] * 10)
        for _ in range(10):
            self.assertEqual(self.chat("hi").status_code, 200)
        # Another app of the same customer shares the count; another customer does not.
        blocked = self.chat("hi", session_id="user1_app_abc")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("10", blocked.json()["detail"])
        self.model(say("ok"))
        self.assertEqual(self.chat("hi", session_id="user2_general").status_code, 200)

    def error(self):
        import anthropic
        import httpx2
        return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://model.example"))

    def test_when_the_model_is_down(self):
        self.model(self.error())
        answer = self.chat("hi")
        self.assertEqual(answer.status_code, 503)
        self.assertEqual(call("GET", "/api/usage/user1").json()["daily"]["used"], 0)

    def test_when_the_model_goes_down_after_a_post_went_out(self):
        self.model(use(("post_content", {"platform": "twitter", "content": "Hi"})), self.error())
        answer = self.chat("publish", social_tokens={"twitter": "TW"})
        self.assertEqual(answer.status_code, 200)
        self.assertIn("https://x.com/i/status/33", answer.json()["response"])
        self.assertEqual(len(answer.json()["state"]["new_actions"]), 1)

    def test_it_stops_asking_for_tools_at_some_point(self):
        again = [use(("get_action_log", {})) for _ in range(agent.MAX_ROUNDS)]
        model = self.model(*again, say("enough"))
        self.assertEqual(self.chat("loop").json()["response"], "enough")
        self.assertEqual(model.asked[-1]["tool_choice"], {"type": "none"})
        self.assertEqual({a["tool_choice"]["type"] for a in model.asked[:-1]}, {"auto"})

    def test_other_ways_an_answer_can_end(self):
        self.model(say("half", "max_tokens"), say("", "refusal"), say("  "))
        self.assertIn("continue", self.chat("a").json()["response"])
        self.assertIn("can't help", self.chat("b").json()["response"])
        self.assertTrue(self.chat("c").json()["response"].strip())

    def test_wrong_use_of_a_tool_is_explained_to_the_model(self):
        model = self.model(use(("post_content", {"text": "x"}), ("fly", {}), ("get_performance", {})), say("ok"))
        self.assertEqual(self.chat("x").status_code, 200)
        self.assertEqual([failed for _, failed in model.results()], [True] * 3)


class Numbers(ServiceTest):
    def test_only_what_the_networks_return(self):
        self.net.answers["graph.facebook.com/v19.0/777/posts"] = httpx.Response(200, json={"data": [
            {"message": "Post", "created_time": "2026-01-02T10:00:00", "likes": {"summary": {"total_count": 3}}},
        ]})
        self.net.answers["graph.facebook.com/v19.0/777"] = httpx.Response(200, json={"name": "Cakes", "followers_count": 12})
        self.net.answers["/2/users/me"] = httpx.Response(429, json={"title": "Too Many Requests"})
        model = self.model(use(("get_performance", {})), say("ok"))
        self.chat("how am I doing", social_tokens={"facebook": "FB", "twitter": "TW", "reddit": "RD"}, social_page_ids={"facebook": "777"})
        found = model.results()[0][0]["networks"]
        self.assertEqual(found["Facebook"]["followers"], 12)
        self.assertEqual(found["Facebook"]["recent_posts"][0]["likes"], 3)
        self.assertEqual(list(found["X"]), ["error"])
        self.assertNotIn("Reddit", found)


class Pictures(ServiceTest):
    def test_draws_and_serves_a_picture(self):
        with mock.patch.dict(os.environ, {"CLOUDINARY_CLOUD_NAME": ""}):
            model = self.model(use(("create_picture", {"headline": "עוגות יום הולדת 2026 (חדש) ✨"})), say("look"))
            self.chat("picture", state={"business": {"name": "Dana Cakes"}})
        url = model.results()[0][0]["url"]
        self.assertTrue(url.startswith("https://agent.example/uploads/post_"))
        served = call("GET", url.replace("https://agent.example", ""), head={})
        self.assertEqual(served.headers["content-type"], "image/png")

    def test_hebrew_is_drawn_in_reading_order(self):
        from tools.pictures import for_display
        for text, drawn in (
            ("שלום world 2026", "world 2026 םולש"),
            ("אתר עם AI Builder (חינם)!", "!(םניח) AI Builder םע רתא"),
            ("ב-19:00, 50% הנחה", "החנה 50% ,19:00-ב"),
            ("רק ₪49.90", "₪49.90 קר"),
            ("2026 כבר כאן", "ןאכ רבכ 2026"),
        ):
            self.assertEqual(for_display(text), drawn)
        self.assertEqual(for_display("Hello (you)"), "Hello (you)")


class Files(unittest.TestCase):
    def test_only_public_addresses_are_opened(self):
        for url in (
            "http://example.com/a.png", "https://127.0.0.1/a.png", "https://localhost/a.png",
            "https://169.254.169.254/latest/meta-data", "https://10.0.0.5/a.png", "https://[::1]/a.png",
            "https://[::ffff:10.0.0.1]/a.png", "file:///etc/passwd", "https:///a.png",
        ):
            with self.assertRaises(base.NetworkError, msg=url):
                asyncio.run(base._public(url))


if __name__ == "__main__":
    unittest.main()
