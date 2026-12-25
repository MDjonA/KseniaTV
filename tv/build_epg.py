#!/usr/bin/env python3
import argparse
import gzip
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone


def read_text(source):
    if source.startswith("http://") or source.startswith("https://"):
        request = urllib.request.Request(source, headers={"User-Agent": "KseniaTV EPG builder"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read().decode("utf-8-sig")
    with open(source, encoding="utf-8-sig") as file:
        return file.read()


def open_binary(source):
    if source.startswith("http://") or source.startswith("https://"):
        request = urllib.request.Request(source, headers={"User-Agent": "KseniaTV EPG builder"})
        return urllib.request.urlopen(request, timeout=120)
    return open(source, "rb")


def playlist_ids(source):
    ids = []
    for line in read_text(source).splitlines():
        if not line.startswith("#EXTINF"):
            continue
        match = re.search(r'tvg-id="([^"]*)"', line)
        if match and match.group(1).strip():
            ids.append(match.group(1).strip())
    return ids


def parse_xmltv_time(value):
    return datetime.strptime(value.strip(), "%Y%m%d%H%M%S %z")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--playlist", default="tv/tv_playlist.m3u8")
    parser.add_argument("--epg", default="https://epgx.net/epg.xml.gz")
    parser.add_argument("--out", default="tv/tv_epg.json.gz")
    parser.add_argument("--past-hours", type=int, default=2)
    parser.add_argument("--hours", type=int, default=48)
    parser.add_argument("--desc-limit", type=int, default=800)
    parser.add_argument("--now", default="")  # only for local prototype test
    args = parser.parse_args()

    if args.now:
        now = datetime.fromisoformat(args.now)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
    else:
        now = datetime.now(timezone.utc)

    window_from = int((now - timedelta(hours=args.past_hours)).timestamp())
    window_to = int((now + timedelta(hours=args.hours)).timestamp())

    filled_ids = playlist_ids(args.playlist)
    unique_ids = sorted(set(filled_ids))
    wanted = set(unique_ids)
    channels = {channel_id: [] for channel_id in unique_ids}

    raw = open_binary(args.epg)
    try:
        with gzip.GzipFile(fileobj=raw) as xml_file:
            for _, elem in ET.iterparse(xml_file, events=("end",)):
                if elem.tag != "programme":
                    continue
                channel_id = elem.get("channel")
                if channel_id in wanted:
                    start = int(parse_xmltv_time(elem.get("start")).timestamp())
                    stop = int(parse_xmltv_time(elem.get("stop")).timestamp())
                    if stop > window_from and start < window_to:
                        title = (elem.findtext("title") or "").strip()
                        desc = (elem.findtext("desc") or "").strip()
                        if args.desc_limit > 0:
                            desc = desc[:args.desc_limit]
                        channels[channel_id].append([start, stop, title, desc])
                elem.clear()
    finally:
        raw.close()

    for programmes in channels.values():
        programmes.sort(key=lambda item: item[0])

    ids_with_programmes = sum(1 for programmes in channels.values() if programmes)
    programme_count = sum(len(programmes) for programmes in channels.values())
    latest_stop = max((item[1] for programmes in channels.values() for item in programmes), default=0)

    print(f"Playlist tvg-id filled: {len(filled_ids)}")
    print(f"Unique tvg-id: {len(unique_ids)}")
    print(f"Ids with programmes: {ids_with_programmes}")
    print(f"Programmes in window: {programme_count}")
    print(f"Window UTC: {datetime.fromtimestamp(window_from, timezone.utc).isoformat()} .. {datetime.fromtimestamp(window_to, timezone.utc).isoformat()}")
    print(f"Latest programme end UTC: {datetime.fromtimestamp(latest_stop, timezone.utc).isoformat() if latest_stop else 'none'}")
    empty_ids = [channel_id for channel_id, programmes in channels.items() if not programmes]
    print(f"Empty ids: {', '.join(empty_ids) if empty_ids else 'none'}")

    if ids_with_programmes < 60 or programme_count < 1000 or latest_stop < int((now + timedelta(hours=12)).timestamp()):
        print("EPG check failed, output file was not replaced", file=sys.stderr)
        return 1

    data = {
        "v": 1,
        "generated": int(now.timestamp()),
        "from": window_from,
        "to": window_to,
        "channels": channels,
    }
    json_bytes = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gzip_bytes = gzip.compress(json_bytes, compresslevel=9, mtime=0)

    folder = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(folder, exist_ok=True)
    temp_out = args.out + ".tmp"
    with open(temp_out, "wb") as file:
        file.write(gzip_bytes)
    os.replace(temp_out, args.out)

    print(f"JSON bytes: {len(json_bytes)}")
    print(f"GZIP bytes: {len(gzip_bytes)}")
    print(f"Written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
