import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, Mock
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import publish
from test_publish import manifest

CHANNEL = "UC1234567890123456789012"
VID = "AbCDeFg1234"

class VerifiedDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name)
        self.video=self.base/"video.mp4"
        self.video.write_bytes(b"fake test file"*200)
        self.manifest=self.base/"manifest.json"
        self.manifest.write_text(json.dumps(manifest()))
    def tearDown(self):
        self.tmp.cleanup()
    def test_truthy_strings_are_not_approval(self):
        for field in ("approved","rights_confirmed","channel_verified"):
            for value in ("false", "true", 1, []):
                m=manifest();m[field]=value
                with self.assertRaises(ValueError):publish.validate_manifest(m,self.video)
    def test_bad_channel_id(self):
        m=manifest();m["channel_id"]="not-a-channel"
        with self.assertRaisesRegex(ValueError,"channel ID"):publish.validate_manifest(m,self.video)
    def test_check_only_never_calls_oauth(self):
        with patch.object(publish,"oauth_service") as oauth:
            self.assertEqual(publish.main([str(self.manifest),"--video",str(self.video),"--check-only"]),0)
            oauth.assert_not_called()
    def test_verify_requires_no_approved_manifest_or_video(self):
        with patch.dict(os.environ,{publish.CLIENT_SECRETS_ENV:"fixture.json"}), patch.object(publish,"oauth_service"), patch.object(publish,"authorize_channel",return_value={"id":CHANNEL,"title":"fixture"}):
            self.assertEqual(publish.main(["--expected-channel",CHANNEL,"--verify-channel"]),0)
    def test_verify_rejects_wrong_channel(self):
        with patch.dict(os.environ,{publish.CLIENT_SECRETS_ENV:"fixture.json"}), patch.object(publish,"oauth_service"), patch.object(publish,"authorize_channel",return_value={"id":"UC9999999999999999999999","title":"wrong"}):
            with self.assertRaisesRegex(RuntimeError,"mismatch"):publish.main(["--expected-channel",CHANNEL,"--verify-channel"])
    def test_ambiguous_attempt_blocks_duplicate(self):
        payload=publish.validate_manifest(manifest(),self.video)
        ledger=self.base/"ledger"
        digest=publish.video_hash(self.video)
        p,record=publish.reserve_upload(ledger,CHANNEL,digest,payload)
        self.assertEqual(json.loads(p.read_text())["status"],"PENDING_RECONCILIATION")
        self.assertEqual(p.stat().st_mode & 0o777,0o600)
        with self.assertRaisesRegex(RuntimeError,"already attempted"):publish.reserve_upload(ledger,CHANNEL,digest,payload)
        publish.atomic_private_json(p,{**record,"youtube_id":VID})
        self.assertEqual(json.loads(p.read_text())["youtube_id"],VID)
        self.assertEqual(p.stat().st_mode & 0o777,0o600)
    def test_wrong_video_channel_rejected(self):
        youtube=Mock()
        youtube.videos().list().execute.return_value={"items":[{"id":VID,"snippet":{"channelId":"wrong"}}]}
        with self.assertRaisesRegex(RuntimeError,"unexpected channel"):publish.read_video_proof(youtube,VID,CHANNEL)
    def test_readback_uses_platform_values(self):
        youtube=Mock()
        youtube.videos().list().execute.return_value={"items":[{"id":VID,"snippet":{"channelId":CHANNEL},"status":{"privacyStatus":"private","uploadStatus":"processed"},"processingDetails":{"processingStatus":"succeeded"}}]}
        proof=publish.read_video_proof(youtube,VID,CHANNEL)
        self.assertEqual(proof["privacy"],"private")
        self.assertEqual(proof["processing_status"],"succeeded")
        self.assertIsNone(proof["scheduled_at"])
    def test_schedule_requires_separate_approval(self):
        m=manifest();m["publish_at"]=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
        self.manifest.write_text(json.dumps(m))
        with patch.object(publish,"oauth_service") as oauth:
            with self.assertRaisesRegex(ValueError,"allow-schedule"):publish.main([str(self.manifest),"--video",str(self.video),"--upload-approved"])
            oauth.assert_not_called()
    def test_non_media_rejected_before_oauth(self):
        with patch.object(publish,"oauth_service") as oauth, patch.object(publish.shutil,"which",return_value="/usr/bin/ffprobe"), patch.object(publish.subprocess,"run",return_value=Mock(returncode=1)):
            with self.assertRaisesRegex(ValueError,"FFprobe"):publish.main([str(self.manifest),"--video",str(self.video),"--upload-approved"])
            oauth.assert_not_called()
    def test_missing_ffprobe_fails_closed(self):
        with patch.object(publish.shutil,"which",return_value=None):
            with self.assertRaisesRegex(RuntimeError,"FFprobe is required"):publish.require_playable_video(self.video)
    def test_refuses_shared_ledger_directory(self):
        shared=self.base/"shared"
        shared.mkdir(mode=0o755)
        with self.assertRaisesRegex(RuntimeError,"owner-only"):publish.ensure_private_dir(shared)
if __name__=="__main__":unittest.main()
