#!/usr/bin/env python3
"""Owner-only, read-only YouTube Analytics: never substitutes dummy metrics."""
from __future__ import annotations
import argparse
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sys
from publish import (CLIENT_SECRETS_ENV, CHANNEL_ID, DEFAULT_TOKEN,
                     atomic_private_json, authorize_channel, oauth_credentials)
ANALYTICS_SCOPES = ["https://www.googleapis.com/auth/youtube.readonly",
                    "https://www.googleapis.com/auth/yt-analytics.readonly"]
ANALYTICS_TOKEN = DEFAULT_TOKEN.parent / "youtube-analytics-token.json"
DEFAULT_REPORT_DIR = DEFAULT_TOKEN.parent / "analytics-reports"
METRICS = "views,estimatedMinutesWatched,subscribersGained,subscribersLost"
def validate_dates(start, end):
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    if a>b or b>datetime.now(timezone.utc).date():
        raise ValueError("Report dates must be ordered and cannot end in the future.")
    return a.isoformat(),b.isoformat()
def fetch_report(data_api, analytics_api, expected_channel, start, end):
    if not CHANNEL_ID.fullmatch(expected_channel):
        raise ValueError("Use a real destination channel ID.")
    start,end=validate_dates(start,end)
    identity=authorize_channel(data_api)
    if identity["id"] != expected_channel:
        raise RuntimeError("Analytics channel mismatch; no report retrieved.")
    response=analytics_api.reports().query(ids="channel==MINE",
        startDate=start,endDate=end,metrics=METRICS,dimensions="day",sort="day").execute()
    columns=response.get("columnHeaders")
    if not isinstance(columns,list) or not columns:
        raise RuntimeError("YouTube Analytics did not return report headers.")
    rows=response.get("rows",[])
    if not isinstance(rows,list) or any(not isinstance(row,list) or len(row)!=len(columns) for row in rows):
        raise RuntimeError("Unexpected Analytics response shape.")
    return {"status":"ANALYTICS_API_RESPONSE" if rows else "ANALYTICS_API_NO_ROWS",
            "channel_id":identity["id"],"channel_title":identity["title"],
            "start_date":start,"end_date":end,"retrieved_at":datetime.now(timezone.utc).isoformat(),
            "columns":columns,"rows":rows,"note":"Empty rows are not zero metrics; report availability can lag. No revenue data requested."}
def main(argv=None):
    p=argparse.ArgumentParser(description="Retrieve and privately save real non-monetary channel analytics")
    p.add_argument("--expected-channel",required=True)
    p.add_argument("--start-date",required=True)
    p.add_argument("--end-date",required=True)
    p.add_argument("--token-file",default=str(ANALYTICS_TOKEN))
    p.add_argument("--report-dir",default=str(DEFAULT_REPORT_DIR))
    args=p.parse_args(argv)
    start,end=validate_dates(args.start_date,args.end_date)
    if not CHANNEL_ID.fullmatch(args.expected_channel):
        raise ValueError("Use a real destination channel ID.")
    client=os.environ.get(CLIENT_SECRETS_ENV)
    if not client:
        raise RuntimeError("Configure the owner-controlled OAuth client JSON securely.")
    from googleapiclient.discovery import build
    creds=oauth_credentials(client,Path(args.token_file).expanduser(),ANALYTICS_SCOPES)
    report=fetch_report(build("youtube","v3",credentials=creds),
                        build("youtubeAnalytics","v2",credentials=creds),
                        args.expected_channel,start,end)
    path=Path(args.report_dir).expanduser()/f"{args.expected_channel}-{start}-{end}.json"
    atomic_private_json(path,report)
    print(json.dumps({"status":report["status"],"channel_id":report["channel_id"],
        "row_count":len(report["rows"]),"private_report":str(path)},indent=2))
    return 0
if __name__=="__main__":
    try: sys.exit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}",file=sys.stderr)
        sys.exit(1)
