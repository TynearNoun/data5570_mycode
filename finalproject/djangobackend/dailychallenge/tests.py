import io
import time
from datetime import timedelta

import jwt
from django.contrib.auth.models import User
from django.test import override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from .models import Challenge, PointEvent
from .services import current_streak


def tiny_png(name="proof.png"):
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (198, 93, 59)).save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class DailyChallengeApiTests(APITestCase):
    def register(self, username, display_name):
        response = self.client.post(
            "/api/auth/register/",
            {
                "username": username,
                "email": f"{username}@rally.dev",
                "password": "Rally-pass-19",
                "display_name": display_name,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def auth(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

    def test_dare_bank_lists_every_prompt(self):
        from dailychallenge.prompts import PROMPTS

        locked = self.client.get("/api/dares/")
        self.assertEqual(locked.status_code, 401)

        created = self.register("nova", "Nova Ellis")
        self.auth(created["token"])
        response = self.client.get("/api/dares/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), len(PROMPTS))
        self.assertEqual(response.data[0]["title"], PROMPTS[0][0])

        owner = User.objects.create_superuser("owner", "owner@localhost", "Owner-pass-19")
        self.client.force_login(owner)
        page = self.client.get("/admin/dares/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Cold water")
        self.assertContains(page, "Tomorrow")

    def test_health(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["service"], "dailychallenge")

    def test_register_login_me_and_logout(self):
        created = self.register("nova", "Nova Ellis")
        self.assertIn("token", created)
        self.assertEqual(created["user"]["display_name"], "Nova Ellis")

        duplicate = self.client.post(
            "/api/auth/register/",
            {
                "username": "nova",
                "email": "other@rally.dev",
                "password": "Rally-pass-19",
                "display_name": "Someone",
            },
            format="json",
        )
        self.assertEqual(duplicate.status_code, 400)

        logged_out = self.client.get("/api/users/me/")
        self.assertEqual(logged_out.status_code, 401)

        bad = self.client.post(
            "/api/auth/login/",
            {"username": "nova", "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(bad.status_code, 401)

        logged_in = self.client.post(
            "/api/auth/login/",
            {"username": "nova@rally.dev", "password": "Rally-pass-19"},
            format="json",
        )
        self.assertEqual(logged_in.status_code, 200)
        self.auth(logged_in.data["token"])

        updated = self.client.put(
            "/api/users/me/",
            {"display_name": "Nova E.", "bio": "Here for the walk."},
            format="json",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data["display_name"], "Nova E.")
        self.assertEqual(updated.data["bio"], "Here for the walk.")

        logout = self.client.post("/api/auth/logout/")
        self.assertEqual(logout.status_code, 204)
        self.assertEqual(self.client.get("/api/users/me/").status_code, 401)

    def test_member_can_leave_and_owner_can_remove_group(self):
        from dailychallenge.models import FriendGroup

        owner = self.register("mara", "Mara Chen")
        member = self.register("ellis", "Ellis Okonkwo")
        self.auth(owner["token"])
        created = self.client.post("/api/groups/", {"name": "Weeknight Crew"}, format="json")
        self.assertEqual(created.status_code, 201)
        group_id = created.data["id"]
        code = created.data["invite_code"]

        owner_leave = self.client.post(f"/api/groups/{group_id}/leave/")
        self.assertEqual(owner_leave.status_code, 400)

        self.auth(member["token"])
        joined = self.client.post("/api/groups/join/", {"invite_code": code}, format="json")
        self.assertEqual(joined.status_code, 200)
        denied = self.client.delete(f"/api/groups/{group_id}/")
        self.assertEqual(denied.status_code, 403)
        left = self.client.post(f"/api/groups/{group_id}/leave/")
        self.assertEqual(left.status_code, 204)
        self.assertEqual(self.client.get("/api/groups/").data, [])

        self.auth(owner["token"])
        removed = self.client.delete(f"/api/groups/{group_id}/")
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(self.client.get("/api/groups/").data, [])
        self.assertFalse(FriendGroup.objects.filter(pk=group_id).exists())

    def test_daily_challenge_comes_from_the_challenges_list(self):
        from dailychallenge.services import prompt_for

        owner = self.register("mara", "Mara Chen")
        self.auth(owner["token"])
        created = self.client.post("/api/groups/", {"name": "Weeknight Crew"}, format="json")
        group_id = created.data["id"]
        today = timezone.localdate()
        Challenge.objects.create(
            group_id=group_id,
            title="Not from the list",
            prompt="This should be replaced.",
            kind=Challenge.Kind.DAILY,
            proof=Challenge.Proof.TEXT,
            challenge_date=today - timedelta(days=1),
        )
        Challenge.objects.create(
            group_id=group_id,
            title="Also not from the list",
            prompt="Today should be replaced too.",
            kind=Challenge.Kind.DAILY,
            proof=Challenge.Proof.TEXT,
            challenge_date=today,
        )
        custom = Challenge.objects.create(
            group_id=group_id,
            title="Bring a snack",
            prompt="Show up with something you would share.",
            kind=Challenge.Kind.CUSTOM,
            proof=Challenge.Proof.ANY,
            challenge_date=today,
        )

        daily = self.client.post("/api/challenges/daily/", {"group": group_id}, format="json")
        self.assertEqual(daily.status_code, 200)
        title, prompt, proof = prompt_for(group_id, today)
        self.assertEqual(daily.data["title"], title)
        self.assertEqual(daily.data["prompt"], prompt)
        self.assertEqual(daily.data["proof"], proof)

        earlier_title, earlier_prompt, earlier_proof = prompt_for(group_id, today - timedelta(days=1))
        earlier = Challenge.objects.get(group_id=group_id, kind=Challenge.Kind.DAILY, challenge_date=today - timedelta(days=1))
        self.assertEqual((earlier.title, earlier.prompt, earlier.proof), (earlier_title, earlier_prompt, earlier_proof))
        custom.refresh_from_db()
        self.assertEqual(custom.title, "Bring a snack")

    def test_groups_challenges_proof_points_and_chat(self):
        mara = self.register("mara", "Mara Chen")
        ellis = self.register("ellis", "Ellis Okonkwo")
        self.auth(mara["token"])

        created = self.client.post(
            "/api/groups/",
            {"name": "Weeknight Crew", "description": "One dare a day."},
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        group_id = created.data["id"]
        self.assertEqual(created.data["role"], "owner")
        code = created.data["invite_code"]

        self.auth(ellis["token"])
        missing = self.client.post("/api/groups/join/", {"invite_code": "NOPE"}, format="json")
        self.assertEqual(missing.status_code, 404)
        blocked = self.client.get(f"/api/challenges/?group={group_id}")
        self.assertEqual(blocked.status_code, 403)

        joined = self.client.post("/api/groups/join/", {"invite_code": code.lower()}, format="json")
        self.assertEqual(joined.status_code, 200)
        self.assertEqual(joined.data["role"], "member")

        daily = self.client.post("/api/challenges/daily/", {"group": group_id}, format="json")
        self.assertEqual(daily.status_code, 201)
        again = self.client.post("/api/challenges/daily/", {"group": group_id}, format="json")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.data["id"], daily.data["id"])
        self.assertEqual(again.data["kind"], "daily")

        custom = self.client.post(
            "/api/challenges/",
            {
                "group": group_id,
                "title": "Bring a snack",
                "prompt": "Show up with something you would share.",
                "proof": "any",
            },
            format="json",
        )
        self.assertEqual(custom.status_code, 201)
        self.assertEqual(
            PointEvent.objects.filter(user__username="ellis", reason="challenge").count(),
            1,
        )

        proof = self.client.post(
            "/api/submissions/",
            {"challenge": daily.data["id"], "body": "Walked to the creek bridge."},
            format="multipart",
        )
        # Daily prompt may require a photo or video. Send whatever it asks for.
        if proof.status_code == 400 and "photo" in proof.data["detail"].lower():
            proof = self.client.post(
                "/api/submissions/",
                {
                    "challenge": daily.data["id"],
                    "body": "Walked to the creek bridge.",
                    "photo": tiny_png("bridge.png"),
                },
                format="multipart",
            )
        if proof.status_code == 400 and "video" in proof.data["detail"].lower():
            proof = self.client.post(
                "/api/submissions/",
                {
                    "challenge": daily.data["id"],
                    "body": "Walked to the creek bridge.",
                    "video_url": "https://example.com/creek.mp4",
                },
                format="json",
            )
        self.assertEqual(proof.status_code, 201, proof.data)
        self.assertEqual(proof.data["user"]["display_name"], "Ellis Okonkwo")

        duplicate = self.client.post(
            "/api/submissions/",
            {"challenge": daily.data["id"], "body": "Again."},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 409)

        self.auth(mara["token"])
        reaction = self.client.post(
            "/api/reactions/",
            {"submission": proof.data["id"], "kind": "fire"},
            format="json",
        )
        self.assertEqual(reaction.status_code, 201)
        self.assertEqual(reaction.data["reactions"]["fire"], 1)
        self.assertEqual(
            PointEvent.objects.filter(user__username="ellis", reason="reaction").count(),
            1,
        )

        selfish = self.client.post(
            "/api/reactions/",
            {"submission": proof.data["id"], "kind": "cheer"},
            format="json",
        )
        # Mara did not submit, so this is not a self reaction. Submit first, then try.
        self.assertIn(selfish.status_code, (201, 400))

        own = self.client.post(
            "/api/submissions/",
            {"challenge": custom.data["id"], "body": "I packed oranges."},
            format="json",
        )
        self.assertEqual(own.status_code, 201)
        self_react = self.client.post(
            "/api/reactions/",
            {"submission": own.data["id"], "kind": "cheer"},
            format="json",
        )
        self.assertEqual(self_react.status_code, 400)

        edited = self.client.put(
            f"/api/submissions/{own.data['id']}/",
            {"body": "I packed oranges and crackers."},
            format="json",
        )
        self.assertEqual(edited.status_code, 200)
        self.assertIn("crackers", edited.data["body"])

        self.auth(ellis["token"])
        forbidden = self.client.put(
            f"/api/submissions/{own.data['id']}/",
            {"body": "Changed by someone else."},
            format="json",
        )
        self.assertEqual(forbidden.status_code, 403)

        message = self.client.post(
            "/api/messages/",
            {"group": group_id, "body": "On the creek path."},
            format="json",
        )
        self.assertEqual(message.status_code, 201)
        listing = self.client.get(f"/api/messages/?group={group_id}")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data[-1]["body"], "On the creek path.")

        board = self.client.get(f"/api/leaderboard/?group={group_id}")
        self.assertEqual(board.status_code, 200)
        names = [row["user"]["username"] for row in board.data["standings"]]
        self.assertEqual(names[0], "ellis")
        ellis_row = board.data["standings"][0]
        self.assertGreaterEqual(ellis_row["points"], 12)
        self.assertGreaterEqual(ellis_row["current_streak"], 1)

        outsider = self.register("jun", "Jun Park")
        self.auth(outsider["token"])
        quiet = self.client.post(
            "/api/messages/",
            {"group": group_id, "body": "Can I listen?"},
            format="json",
        )
        self.assertEqual(quiet.status_code, 403)

    def test_photo_is_stored_locally_without_aws(self):
        owner = self.register("ada", "Ada Moss")
        self.auth(owner["token"])
        group = self.client.post("/api/groups/", {"name": "Photo Club"}, format="json")
        challenge = Challenge.objects.create(
            group_id=group.data["id"],
            title="Show a color",
            prompt="Orange, please.",
            kind=Challenge.Kind.CUSTOM,
            proof=Challenge.Proof.PHOTO,
            created_by=User.objects.get(username="ada"),
        )
        missing = self.client.post(
            "/api/submissions/",
            {"challenge": challenge.id, "body": "I forgot the camera."},
            format="json",
        )
        self.assertEqual(missing.status_code, 400)
        sent = self.client.post(
            "/api/submissions/",
            {
                "challenge": challenge.id,
                "body": "The mug is orange.",
                "photo": tiny_png("mug.png"),
            },
            format="multipart",
        )
        self.assertEqual(sent.status_code, 201, sent.data)
        self.assertIn("/media/proofs/", sent.data["photo_url"])

    def test_streak_counts_through_yesterday(self):
        today = timezone.localdate()
        dates = [today - timedelta(days=offset) for offset in (3, 2, 1)]
        self.assertEqual(current_streak(dates, today), 3)
        gap = [today - timedelta(days=5), today - timedelta(days=4)]
        self.assertEqual(current_streak(gap, today), 0)


class TokenCleanupTests(APITestCase):
    def test_login_reuses_the_same_token(self):
        self.client.post(
            "/api/auth/register/",
            {
                "username": "rio",
                "email": "rio@rally.dev",
                "password": "Rally-pass-19",
                "display_name": "Rio",
            },
            format="json",
        )
        first = self.client.post(
            "/api/auth/login/",
            {"username": "rio", "password": "Rally-pass-19"},
            format="json",
        )
        second = self.client.post(
            "/api/auth/login/",
            {"username": "rio", "password": "Rally-pass-19"},
            format="json",
        )
        self.assertEqual(first.data["token"], second.data["token"])
        self.assertEqual(Token.objects.filter(user__username="rio").count(), 1)


SUPABASE_TEST_SECRET = "test-supabase-secret-for-daily-challenge"


@override_settings(SUPABASE_JWT_SECRET=SUPABASE_TEST_SECRET, SUPABASE_URL="")
class SupabaseAuthTests(APITestCase):
    def access_token(self, **claims):
        payload = {
            "sub": "11111111-1111-1111-1111-111111111111",
            "email": "ada@rally.dev",
            "role": "authenticated",
            "aud": "authenticated",
            "exp": int(time.time()) + 3600,
            "user_metadata": {"username": "ada", "display_name": "Ada Lovelace"},
        }
        payload.update(claims)
        return jwt.encode(payload, SUPABASE_TEST_SECRET, algorithm="HS256")

    def test_bearer_token_creates_and_reuses_the_django_user(self):
        token = self.access_token()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        first = self.client.get("/api/users/me/")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["email"], "ada@rally.dev")
        self.assertEqual(first.data["display_name"], "Ada Lovelace")
        self.assertEqual(first.data["username"], "ada")

        second = self.client.get("/api/users/me/")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertEqual(User.objects.filter(email="ada@rally.dev").count(), 1)

    def test_bad_bearer_token_is_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
        response = self.client.get("/api/users/me/")
        self.assertEqual(response.status_code, 401)

    def test_existing_email_is_linked(self):
        user = User.objects.create_user("mara", "mara@rally.dev", "Rally-demo-19")
        from dailychallenge.models import Profile

        Profile.objects.create(user=user, display_name="Mara Chen")
        token = self.access_token(
            sub="22222222-2222-2222-2222-222222222222",
            email="mara@rally.dev",
            user_metadata={"display_name": "Mara Chen", "username": "mara"},
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        response = self.client.get("/api/users/me/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["username"], "mara")
        user.profile.refresh_from_db()
        self.assertEqual(user.profile.supabase_id, "22222222-2222-2222-2222-222222222222")
