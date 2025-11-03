"""
gee_api_flask.py — Simplified Earth Engine API for NDVI & LST download.

POST /process
Body (JSON):
{
  "lat_min": 26.3,
  "lat_max": 26.6,
  "lon_min": 80.2,
  "lon_max": 80.5,
  "save_local": true     # optional; if true, saves TIFs under ./outputs/
}

Response (success):
{
  "status": "success",
  "timestamp": "...",
  "region": [lon_min, lat_min, lon_max, lat_max],
  "ndvi_url": "...",
  "lst_url": "...",
  "local_paths": { "ndvi_local": "...", "lst_local": "..." }
}
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import ee
import datetime
import os
import json
import requests
from pathlib import Path

# ---------------------------
# Flask App Setup
# ---------------------------
app = Flask(__name__)
CORS(app)

# ---------------------------
# Earth Engine initialization (Service Account)
# ---------------------------

EE_INIT_ERROR = None
SERVICE_ACCOUNT = None
PROJECT_ID = None

try:
    if os.environ.get("GEE_KEY_JSON"):  # Running on Render
        key_info = json.loads(os.environ["GEE_KEY_JSON"])
        SERVICE_ACCOUNT = key_info.get("client_email")
        PROJECT_ID = key_info.get("project_id")

        credentials = ee.ServiceAccountCredentials(
            SERVICE_ACCOUNT, key_data=os.environ["GEE_KEY_JSON"]
        )
        ee.Initialize(credentials, project=PROJECT_ID)
        print(f"✅ EE initialized using Render environment for {SERVICE_ACCOUNT}")

    else:  # Running locally
        KEY_PATH = r"E:\gee_api\keys\gee_service.json"
        with open(KEY_PATH, "r", encoding="utf8") as f:
            key_info = json.load(f)

        SERVICE_ACCOUNT = key_info.get("client_email")
        PROJECT_ID = key_info.get("project_id")
        credentials = ee.ServiceAccountCredentials(SERVICE_ACCOUNT, KEY_PATH)
        ee.Initialize(credentials, project=PROJECT_ID)
        print(f"✅ EE initialized locally with {SERVICE_ACCOUNT} under project {PROJECT_ID}")

except Exception as e:
    EE_INIT_ERROR = str(e)
    print("❌ Earth Engine initialization failed:", EE_INIT_ERROR)


# ---------------------------
# Utility: download file from URL
# ---------------------------
def download_url_to_file(url, out_path, timeout=300):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        with open(out_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=4_194_304):
                if chunk:
                    f.write(chunk)
    return True


# ---------------------------
# /process endpoint
# ---------------------------
@app.route("/process", methods=["POST"])
def process():
    if EE_INIT_ERROR:
        return jsonify({"error": f"Earth Engine not initialized: {EE_INIT_ERROR}"}), 500

    try:
        data = request.get_json(force=True)
        lat_min = float(data["lat_min"])
        lat_max = float(data["lat_max"])
        lon_min = float(data["lon_min"])
        lon_max = float(data["lon_max"])
        save_local = bool(data.get("save_local", False))
    except Exception as e:
        return jsonify({"error": f"Invalid request data: {e}"}), 400

    aoi = ee.Geometry.Rectangle([lon_min, lat_min, lon_max, lat_max])

    # Use last 1 year period
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=365)
    start_str = start_date.isoformat()
    end_str = end_date.isoformat()

    # ------------------ MODIS NDVI ------------------
    try:
        ndvi_col = ee.ImageCollection("MODIS/061/MOD13Q1") \
            .filterDate(start_str, end_str) \
            .filterBounds(aoi) \
            .select("NDVI")
        ndvi_img = ndvi_col.mean().multiply(0.0001).clip(aoi)
    except Exception as e:
        return jsonify({"error": f"Failed to prepare NDVI: {e}"}), 500

    # ------------------ MODIS LST ------------------
    try:
        lst_col = ee.ImageCollection("MODIS/061/MOD11A2") \
            .filterDate(start_str, end_str) \
            .filterBounds(aoi) \
            .select("LST_Day_1km")
        lst_img = lst_col.mean().multiply(0.02).subtract(273.15).rename("LST_C").clip(aoi)
    except Exception as e:
        return jsonify({"error": f"Failed to prepare LST: {e}"}), 500

    # ------------------ Generate download URLs ------------------
    try:
        region_geojson = aoi.getInfo()["coordinates"]
    except Exception as e:
        return jsonify({"error": f"Failed to get region coordinates: {e}"}), 500

    try:
        ndvi_url = ndvi_img.getDownloadURL({
            "region": region_geojson,
            "scale": 30,
            "crs": "EPSG:4326",
            "format": "GEO_TIFF"
        })
    except Exception as e:
        return jsonify({"error": f"NDVI export failed: {e}"}), 500

    try:
        lst_url = lst_img.getDownloadURL({
            "region": region_geojson,
            "scale": 1000,
            "crs": "EPSG:4326",
            "format": "GEO_TIFF"
        })
    except Exception as e:
        return jsonify({"error": f"LST export failed: {e}"}), 500

    response = {
        "status": "success",
        "timestamp": datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ"),
        "region": [lon_min, lat_min, lon_max, lat_max],
        "ndvi_url": ndvi_url,
        "lst_url": lst_url,
        "note": "Temporary download URLs (valid a few hours)."
    }

    # ------------------ Optional local save ------------------
    if save_local:
        out_dir = Path("outputs")
        out_dir.mkdir(parents=True, exist_ok=True)
        ndvi_path = out_dir / f"NDVI_{response['timestamp']}.tif"
        lst_path = out_dir / f"LST_{response['timestamp']}.tif"
        dl_info = {}

        try:
            download_url_to_file(ndvi_url, ndvi_path)
            dl_info["ndvi_local"] = str(ndvi_path.resolve())
        except Exception as e:
            dl_info["ndvi_error"] = f"NDVI local download failed: {e}"

        try:
            download_url_to_file(lst_url, lst_path)
            dl_info["lst_local"] = str(lst_path.resolve())
        except Exception as e:
            dl_info["lst_error"] = f"LST local download failed: {e}"

        response["local_paths"] = dl_info

    return jsonify(response)


# ---------------------------
# /health endpoint
# ---------------------------
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "ee_initialized": EE_INIT_ERROR is None})


# ---------------------------
# Run server
# ---------------------------
if __name__ == "__main__":
    print("EE init error (None means OK):", EE_INIT_ERROR)
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
