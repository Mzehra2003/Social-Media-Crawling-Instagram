# =========================================================
# MEDIA DOWNLOADS — shared by both modules
# =========================================================
# Instagram media links are signed and expire within hours to
# days, so files are downloaded at collection time.
# =========================================================
import logging
import os
import time

import requests

import config


log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

EXPIRED_STATUS = (403, 404, 410)


def media_folder(bank_id, shortcode):
    return os.path.join(config.MEDIA_DIR, bank_id, shortcode)


def download_record_media(record, retries=3):
    """Download every media item in a record; sets item['local_path'] (relative to 8- data/)."""

    folder = media_folder(record["bank_id"], record["shortcode"])

    for idx, item in enumerate(record.get("media") or [], start=1):

        url = item.get("url")

        if not url or item.get("local_path"):
            continue

        ext = "mp4" if item.get("type") == "video" else "jpg"

        path = os.path.join(folder, f"{item.get('type', 'file')}_{idx}.{ext}")

        if os.path.exists(path) and os.path.getsize(path) > 0:

            item["local_path"] = os.path.relpath(path, config.DATA_DIR)

            continue

        os.makedirs(folder, exist_ok=True)

        for attempt in range(1, retries + 1):

            try:

                response = requests.get(
                    url, timeout=60, headers={"User-Agent": USER_AGENT}
                )

                if response.status_code == 200 and response.content:

                    # replaced in one step: a run that dies can't leave half a file that looks stored
                    with open(path + ".part", "wb") as f:
                        f.write(response.content)

                    os.replace(path + ".part", path)

                    item["local_path"] = os.path.relpath(path, config.DATA_DIR)

                    break

                if response.status_code in EXPIRED_STATUS:

                    log.warning("Link expired (%s) for %s", response.status_code, record["shortcode"])

                    break

            except requests.RequestException as e:

                log.warning("Download attempt %d failed for %s: %s", attempt, record["shortcode"], e)

            time.sleep(2 * attempt)
