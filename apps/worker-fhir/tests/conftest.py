"""Test-only environment required while importing the worker pipelines."""

import os


os.environ["CATEGORIES_MAP"] = "{}"
os.environ["MEDPLUM_CLIENT_ID"] = "worker-fhir-unit-test-client"
os.environ["MEDPLUM_CLIENT_SECRET"] = "worker-fhir-unit-test-secret"
os.environ["MEDPLUM_PATIENT_ID"] = "unit-test-patient"
os.environ["MEDPLUM_DEVICE_ID_IPHONE_GARTH"] = "unit-test-iphone-device"
os.environ["MEDPLUM_DEVICE_ID_SPRIROMETER"] = "unit-test-spirometer-device"
os.environ["MEDPLUM_DEVICE_ID_STREAMLIT"] = "unit-test-streamlit-device"
