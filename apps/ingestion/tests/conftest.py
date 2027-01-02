"""Test-only environment required while importing the ingestion app."""

import os


os.environ["LIGHT_JWT_SECRET"] = "ingestion-unit-test-secret"
os.environ["LIGHT_JWT_SECRET_YUNOHOST"] = "ingestion-yunohost-unit-test-secret"
