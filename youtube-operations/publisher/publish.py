#!/usr/bin/env python3
"""SSAG YouTube channel publisher: explicit owner-approved uploads only.

This script runs on an owner-controlled computer. The first authorization opens
Google OAuth. Credentials remain on that machine, never in public GitHub.
It reads a package JSON exported by the SSAG YouTube Workstation.
"""
from __future__ import annotations
import argparse
import hashlib
import re
import shutil
import subprocess
import tempfile
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
CLIENT_SECRETS_ENV = "SSAG_YOUTUBE_OAUTH_CLIENT_SECRETS"
DEFAULT_TOKEN = Path.home() / ".config" / "ssag-youtube" / "youtube-token.json"
DEFAULT_LEDGER = DEFAULT_TOKEN.parent / "upload-receipts"
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}\Z")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")

def validate_manifest(m: dict, video_path: str | Path):
    if not isinstance(m, dict):
        raise ValueError("Manifest must be a JSON object.")
    if m.get("approved") is not True:
        raise ValueError("Owner approval is required before publishing.")
    if m.get("rights_confirmed") is not True:
        raise ValueError("Rights confirmation is required for video, voice, music and images.")
    if m.get("channel_verified") is not True:
        raise ValueError("Verify the destination YouTube channel before publishing.")
    if not isinstance(m.get("channel_id"), str) or not CHANNEL_ID.fullmatch(m["channel_id"]):
        raise ValueError("Use a real destination channel ID (UC followed by 22 characters).")
    title = str(m.get("title", "")).strip()
    description = str(m.get("description", "")).strip()
    if not title or len(title) > 100:
        raise ValueError("Title must have 1 to 100 characters.")
    if not description or len(description) > 5000:
        raise ValueError("Description must have 1 to 5000 characters.")
    video = Path(video_path).expanduser()
    if not video.is_file() or video.suffix.lower() not in {".mp4", ".mov", ".webm", ".mkv"}:
        raise ValueError("A real local video file must exist.")
    if video.stat().st_size < 1024:
        raise ValueError("Video file is empty or too small.")
    tags = m.get("tags", [])
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    if not isinstance(tags, list) or not all(isinstance(x, str) for x in tags):
        raise ValueError("Tags must be a string list.")
    category = str(m.get("category_id", "22"))
    if not category.isdigit():
        raise ValueError("Category ID must be numeric.")
    publish_at = m.get("publish_at")
    if publish_at:
        if not isinstance(publish_at, str):
            raise ValueError("Schedule must be an ISO-8601 string.")
        parsed = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("Schedule requires an explicit timezone.")
        if parsed <= datetime.now(timezone.utc):
            raise ValueError("Publish time must be in the future.")
    kids = m.get("made_for_kids")
    if not isinstance(kids, bool):
        raise ValueError("Set made_for_kids to true or false after reviewing the content.")
    synthetic = m.get("contains_synthetic_media")
    if not isinstance(synthetic, bool):
        raise ValueError("Review and explicitly set contains_synthetic_media.")
    return {
        "snippet": {"title": title, "description": description, "categoryId": category, "tags": tags},
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": kids,
            "containsSyntheticMedia": synthetic,
            **({"publishAt": parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")} if publish_at else {}),
        },
    }

def oauth_credentials(client_secrets: str, token_path: Path, scopes=SCOPES):
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise RuntimeError("Install youtube-operations/publisher/requirements.txt first.") from exc
    if not Path(client_secrets).is_file():
        raise RuntimeError("OAuth client-secrets JSON file not found; create credentials in your own Google Cloud project.")
    ensure_private_dir(token_path.parent)
    if token_path.is_symlink() or (token_path.exists() and token_path.stat().st_mode & 0o077):
        raise RuntimeError("OAuth token must be a regular owner-only file (mode 0600); never use a shared location.")
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets, scopes)
            creds = flow.run_local_server(port=0)
        atomic_private_json(token_path, json.loads(creds.to_json()))
    if not creds.has_scopes(scopes):
        raise RuntimeError("Required OAuth permissions were not granted. Reauthorize the intended channel.")
    return creds


def oauth_service(client_secrets: str, token_path: Path):
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=oauth_credentials(client_secrets, token_path))

def authorize_channel(youtube):
    identity = youtube.channels().list(part="id,snippet", mine=True).execute().get("items", [])
    if len(identity) != 1:
        raise RuntimeError("Expected exactly one authorized channel; disconnect/reauthorize the intended account.")
    return {"id":identity[0]["id"], "title":identity[0]["snippet"]["title"]}

def ensure_private_dir(path: Path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise RuntimeError(f"Use an owner-only directory (mode 0700): {path}")


def atomic_private_json(path: Path, value: dict):
    """Write token or receipt without exposing it to other local users."""
    ensure_private_dir(path.parent)
    fd, tmp = tempfile.mkstemp(prefix=".ssag-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def require_playable_video(video_path):
    """Check actual media, not just a filename and length, before an upload."""
    if not shutil.which("ffprobe"):
        raise RuntimeError("FFprobe is required for media validation; install FFmpeg before uploading.")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_type:format=duration", "-of", "json",
         str(Path(video_path).expanduser())],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise ValueError("Video failed FFprobe; render or repair it before uploading.")
    data = json.loads(result.stdout)
    if not data.get("streams") or float(data.get("format", {}).get("duration") or 0) <= 0:
        raise ValueError("Video has no playable video stream or positive duration.")


def video_hash(path):
    h = hashlib.sha256()
    with Path(path).expanduser().open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def reserve_upload(ledger: Path, channel_id: str, digest: str, payload: dict):
    """Reserve before network I/O; ambiguous interruptions must be reconciled."""
    ensure_private_dir(ledger)
    path = ledger / f"{channel_id}-{digest}.json"
    record = {"status": "PENDING_RECONCILIATION", "channel_id": channel_id,
              "media_sha256": digest, "requested_privacy": payload["status"]["privacyStatus"],
              "requested_publish_at": payload["status"].get("publishAt"),
              "created_at": datetime.now(timezone.utc).isoformat()}
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise RuntimeError(f"Upload already attempted for this exact file/channel. Check private receipt {path} and Studio; do not blindly retry.")
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(record, out, indent=2)
        out.flush()
        os.fsync(out.fileno())
    return path, record


def read_video_proof(youtube, video_id, expected_channel):
    if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
        raise ValueError("Invalid YouTube video ID.")
    items = youtube.videos().list(part="id,snippet,status,processingDetails", id=video_id).execute().get("items", [])
    if len(items) != 1 or items[0].get("id") != video_id:
        raise RuntimeError("YouTube has not returned the requested video. Reconcile before any retry.")
    item = items[0]
    if item.get("snippet", {}).get("channelId") != expected_channel:
        raise RuntimeError("YouTube video belongs to an unexpected channel.")
    status = item.get("status", {})
    return {"youtube_id": video_id, "channel_id": expected_channel,
            "youtube_url": "https://www.youtube.com/watch?v=" + video_id,
            "privacy": status.get("privacyStatus"), "scheduled_at": status.get("publishAt"),
            "upload_status": status.get("uploadStatus"),
            "processing_status": item.get("processingDetails", {}).get("processingStatus"),
            "verified_at": datetime.now(timezone.utc).isoformat()}


def main(argv=None):
    p = argparse.ArgumentParser(description="SSAG YouTube approved and private-first uploader")
    p.add_argument("manifest", nargs="?", help="Exported SSAG YouTube Workstation JSON manifest")
    p.add_argument("--video", help="Local rendered video file")
    p.add_argument("--token-file", default=str(DEFAULT_TOKEN), help="Local private OAuth credential cache")
    p.add_argument("--ledger", default=str(DEFAULT_LEDGER), help="Private durable upload receipt directory")
    p.add_argument("--expected-channel", help="Channel ID to match for identity/readback")
    modes = p.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check-only", action="store_true", help="Validate package; no OAuth or API calls")
    modes.add_argument("--verify-channel", action="store_true", help="Check YouTube identity without uploading")
    modes.add_argument("--inspect-video", metavar="VIDEO_ID", help="Read back an existing video, without uploading")
    modes.add_argument("--upload-approved", action="store_true", help="Explicit permission to upload this package")
    p.add_argument("--allow-schedule", action="store_true", help="Explicit permission for its future public schedule")
    args = p.parse_args(argv)
    m = None
    if args.manifest:
        m = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        if not isinstance(m, dict):
            raise ValueError("Manifest must be an object.")
    if args.check_only or args.upload_approved:
        if m is None or not args.video:
            p.error("Manifest and --video required for package validation/upload.")
        payload = validate_manifest(m, args.video)
        if args.check_only:
            print(json.dumps({"status": "PACKAGE_VALID_ONLY", "upload_performed": False, "metadata": payload}, indent=2))
            return 0
        if payload["status"].get("publishAt") and not args.allow_schedule:
            raise ValueError("Scheduled publication requires separate --allow-schedule approval; remove publish_at for private testing.")
        require_playable_video(args.video)
    expected = args.expected_channel or (m or {}).get("channel_id")
    if not isinstance(expected, str) or not CHANNEL_ID.fullmatch(expected):
        raise ValueError("Supply --expected-channel with the actual target channel ID or a manifest with that ID.")
    if args.upload_approved and expected != m["channel_id"]:
        raise ValueError("Expected channel conflicts with the manifest.")
    client = os.environ.get(CLIENT_SECRETS_ENV)
    if not client:
        raise RuntimeError("Set SSAG_YOUTUBE_OAUTH_CLIENT_SECRETS to a local OAuth JSON file; never commit it.")
    youtube = oauth_service(client, Path(args.token_file).expanduser())
    channel = authorize_channel(youtube)
    if expected != channel["id"]:
        raise RuntimeError("Destination channel mismatch. Authorized channel: " + channel["title"] + " (" + channel["id"] + ").")
    if args.verify_channel:
        print(json.dumps({"status": "CHANNEL_VERIFIED", "channel": channel, "upload_performed": False}))
        return 0
    if args.inspect_video:
        print(json.dumps(read_video_proof(youtube, args.inspect_video, expected), indent=2))
        return 0
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(str(Path(args.video).expanduser()), resumable=True, chunksize=1024*1024*8)
    receipt, record = reserve_upload(Path(args.ledger).expanduser(), expected, video_hash(args.video), payload)
    request = youtube.videos().insert(part="snippet,status", body=payload, media_body=media)
    response = None
    while response is None:
        progress, response = request.next_chunk()
        if progress:
            print(f"Uploaded {progress.progress():.0%}", file=sys.stderr)
    video_id = response.get("id")
    if not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
        raise RuntimeError("YouTube returned no valid video ID. Inspect Studio before any retry.")
    record.update({"status": "UPLOAD_ACCEPTED_READBACK_PENDING", "youtube_id": video_id})
    atomic_private_json(receipt, record)
    proof = read_video_proof(youtube, video_id, expected)
    if proof["privacy"] != "private":
        raise RuntimeError("YouTube reported unexpected privacy. Check Studio immediately.")
    if payload["status"].get("publishAt") and proof["scheduled_at"] != payload["status"]["publishAt"]:
        # Google may vary fractional-second/timezone formatting of the same time.
        normalize = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")) if t else None
        if normalize(proof["scheduled_at"]) != normalize(payload["status"]["publishAt"]):
            raise RuntimeError("YouTube did not confirm the requested schedule. Check Studio.")
    record.update(proof, status="API_READBACK_CONFIRMED_PROCESSING_NOT_CERTIFIED")
    atomic_private_json(receipt, record)
    print(json.dumps(record, indent=2))
    return 0

if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

