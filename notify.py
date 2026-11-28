"""Phone/Discord notifications. The dashboard does its own browser alerts."""
import logging

import requests

log = logging.getLogger("notify")


def send(notif_cfg: dict, title: str, message: str, url: str | None = None) -> None:
    webhook = (notif_cfg.get("discord_webhook") or "").strip()
    if webhook:
        try:
            content = f"**{title}**\n{message}" + (f"\n{url}" if url else "")
            requests.post(webhook, json={"content": content}, timeout=10).raise_for_status()
        except requests.RequestException as e:
            log.warning("Discord notification failed: %s", e)

    topic = (notif_cfg.get("ntfy_topic") or "").strip()
    if topic:
        server = (notif_cfg.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
        headers = {
            # HTTP headers must be plain ASCII
            "Title": title.encode("ascii", "replace").decode(),
            "Priority": "high",
            "Tags": "shopping_cart",
        }
        if url:
            headers["Click"] = url
        try:
            requests.post(f"{server}/{topic}", data=message.encode(), headers=headers,
                          timeout=10).raise_for_status()
        except requests.RequestException as e:
            log.warning("ntfy notification failed: %s", e)
