import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from postgrest import APIError
from supabase import Client, create_client

load_dotenv(Path(__file__).with_name(".env"))

supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_PUBLISHABLE_KEY")
if not supabase_url or not supabase_key:
    raise RuntimeError("SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY must be set")

app = Flask(__name__)
supabase: Client = create_client(supabase_url, supabase_key)


@app.after_request
def add_cors_headers(response):
    # This API is intentionally public and accepts browser requests from any origin.
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Max-Age"] = "86400"
    return response


def database_error(error):
    app.logger.exception("Supabase request failed: %s", error)
    return jsonify({"error": "Database request failed"}), 500


@app.get("/")
def index():
    return jsonify({"message": "Events API", "endpoints": [
        "GET /api/events",
        "GET /api/events/<id>",
        "POST /api/registrations",
        "GET /api/me/registrations?user_id=<id>",
        "GET /api/events/<id>/registrations",
    ]})


@app.get("/api/events")
def list_events():
    try:
        response = supabase.table("events").select("*").execute()
        return jsonify(response.data)
    except APIError as error:
        return database_error(error)


@app.get("/api/events/<event_id>")
def get_event(event_id):
    try:
        response = supabase.table("events").select("*").eq("id", event_id).limit(1).execute()
        if not response.data:
            return jsonify({"error": "Event not found"}), 404
        return jsonify(response.data[0])
    except APIError as error:
        return database_error(error)


@app.post("/api/registrations")
def create_registration():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    user_id = payload.get("user_id")
    event_id = payload.get("event_id")
    if not user_id or not event_id:
        return jsonify({"error": "user_id and event_id are required"}), 400

    try:
        event_response = (
            supabase.table("events").select("id, capacity, status")
            .eq("id", event_id).limit(1).execute()
        )
        if not event_response.data:
            return jsonify({"error": "Event not found"}), 404
        event = event_response.data[0]

        existing = (
            supabase.table("registrations").select("id")
            .eq("user_id", user_id).eq("event_id", event_id).limit(1).execute()
        )
        if existing.data:
            return jsonify({"error": "User is already registered for this event"}), 409

        registrations = (
            supabase.table("registrations").select("id", count="exact")
            .eq("event_id", event_id).execute()
        )
        capacity = event.get("capacity")
        if capacity is not None and (registrations.count or 0) >= capacity:
            return jsonify({"error": "Event is full"}), 409

        created = supabase.table("registrations").insert({
            "user_id": user_id,
            "event_id": event_id,
        }).execute()
        if not created.data:
            return jsonify({"error": "Registration could not be created"}), 500
        return jsonify(created.data[0]), 201
    except APIError as error:
        # A unique constraint on (user_id, event_id) can also catch a concurrent duplicate.
        message = str(getattr(error, "message", ""))
        if "duplicate key" in message.lower() or "unique constraint" in message.lower():
            return jsonify({"error": "User is already registered for this event"}), 409
        return database_error(error)


@app.get("/api/me/registrations")
def my_registrations():
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id query parameter is required"}), 400
    try:
        response = (
            supabase.table("registrations").select("*, events(*)")
            .eq("user_id", user_id).execute()
        )
        return jsonify(response.data)
    except APIError as error:
        return database_error(error)


@app.get("/api/events/<event_id>/registrations")
def event_registrations(event_id):
    # Deliberately public: this application does not authenticate or authorize callers.
    try:
        event_response = (
            supabase.table("events").select("id").eq("id", event_id).limit(1).execute()
        )
        if not event_response.data:
            return jsonify({"error": "Event not found"}), 404
        response = (
            supabase.table("registrations").select("*, users(id, email, role)")
            .eq("event_id", event_id).execute()
        )
        return jsonify(response.data)
    except APIError as error:
        return database_error(error)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
