import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url


@unittest.skipUnless(
    os.getenv("AUREN_TEST_DATABASE") == "auren_delete_qa",
    "requires isolated PostgreSQL QA database",
)
class AdminAccountDeleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.config import settings

        if make_url(settings.database_url).database != "auren_delete_qa":
            raise RuntimeError("Account deletion tests require the auren_delete_qa database")

        from app.api.v1.endpoints.account_link import router
        from app.database import SessionLocal

        cls.session = staticmethod(SessionLocal)
        cls.service_key = "auren-delete-qa"
        secret = patch.object(settings, "internal_link_secret", cls.service_key)
        secret.start()
        cls.addClassCleanup(secret.stop)

        app = FastAPI()
        app.include_router(router)
        cls.client = TestClient(app)
        cls.addClassCleanup(cls.client.close)

    def create_account(self, bracelet_user_id=None):
        from app.models.personality import CorePersonality
        from app.models.recommendation import RecommendationItem, RecommendationProfile
        from app.models.reflection import InnerReading, InnerStateSnapshot
        from app.models.user import User

        with self.session() as db:
            now = datetime.now(timezone.utc)
            user = User(
                phone_number="999" + str(uuid4().int)[:10],
                password_hash="qa", display_name="QA", gid=uuid4().hex,
                linked_bracelet_user_id=bracelet_user_id,
            )
            db.add(user)
            db.flush()
            core = CorePersonality(user_id=user.id)
            reading = InnerReading(
                user_id=user.id, ordinal=1, blueprint_version="qa", started_at=now,
            )
            db.add_all([core, reading])
            db.flush()
            snapshot = InnerStateSnapshot(
                user_id=user.id, source_type="INNER_READING", inner_reading_id=reading.id,
                emotional_energy=70, mental_clarity=70, inner_pressure=85, grounding=70,
            )
            db.add(snapshot)
            db.flush()
            profile = RecommendationProfile(
                user_id=user.id, state_snapshot_id=snapshot.id, core_personality_id=core.id,
                trigger_type="INNER_READING", trigger_inner_reading_id=reading.id,
                current_focus="QA", summary="QA", colour_key="forest", recommendation_date=now.date(),
            )
            item = RecommendationItem(type="COLOUR", title="Forest", reason="QA", rank=1)
            profile.items.append(item)
            db.add(profile)
            db.flush()
            rows = [(type(row), row.id) for row in (user, core, reading, snapshot, profile, item)]
            db.commit()
            return rows

    def test_delete_cascades_account_with_saved_recommendation(self):
        for bracelet_user_id in (None, uuid4()):
            with self.subTest(linked=bracelet_user_id is not None):
                rows = self.create_account(bracelet_user_id)
                other_rows = self.create_account()
                url = f"/account-link/admin/users/{rows[0][1]}"
                headers = {"X-Service-Key": self.service_key}

                self.assertEqual(self.client.delete(url).status_code, 403)
                with self.session() as db:
                    self.assertIsNotNone(db.get(*rows[0]))

                response = self.client.delete(url, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json(), {
                    "deleted": True,
                    "had_linked_bracelet_account": bracelet_user_id is not None,
                    "bracelet_user_id": str(bracelet_user_id) if bracelet_user_id else None,
                })
                with self.session() as db:
                    for model, row_id in rows:
                        self.assertIsNone(db.get(model, row_id), model.__tablename__)
                    for model, row_id in other_rows:
                        self.assertIsNotNone(db.get(model, row_id), model.__tablename__)
                self.assertEqual(self.client.delete(url, headers=headers).status_code, 404)
