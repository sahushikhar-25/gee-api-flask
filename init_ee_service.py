# init_ee_service.py
import ee
import os, json, sys

# Path to your service account key file
key_path = r"E:\gee_api\gee_service.json"

# Google Cloud project ID (replace if yours is different)
project_id = "gee-api-project-476613"

# Read the service account email from JSON
try:
    creds_json = json.load(open(key_path, "r"))
    service_account_email = creds_json.get("client_email")
    if not service_account_email:
        raise RuntimeError("Service account email not found in JSON key.")
    print("Using service account:", service_account_email)

    # Authenticate with the key
    credentials = ee.ServiceAccountCredentials(service_account_email, key_path)
    ee.Initialize(credentials, project=project_id)
    print("✅ Earth Engine initialized successfully!")
    print("🌍 Project:", project_id)
except Exception as e:
    print("❌ ERROR initializing Earth Engine:", e)
    sys.exit(1)
