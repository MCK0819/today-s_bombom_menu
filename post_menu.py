"""봄봄 구로(@bombom_guro) 오늘의 메뉴를 슬랙 웹훅으로 올리는 스크립트.

동작:
    1. 인스타그램 공개 프로필에서 최신 게시물을 조회한다(로그인/쿠키 없음).
    2. 오늘(KST) 올라온 게시물이고 아직 보내지 않았다면 이미지 URL을 슬랙 image 블록으로 보낸다.
    3. 인스타 조회가 막히면 프로필 링크를 대신 보낸다(하루 한 번만).

환경변수:
    SLACK_WEBHOOK_URL: 슬랙 Incoming Webhook URL (#봄봄 채널).

옵션:
    --force: 오늘 게시물 여부/중복 여부를 무시하고 최신 게시물을 보낸다(테스트용).
"""
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

USERNAME = "bombom_guro"
PROFILE_URL = f"https://www.instagram.com/{USERNAME}/"
KST = ZoneInfo("Asia/Seoul")
STATE_FILE = Path(__file__).with_name(".last_posted")
RETRY_WAIT_SECONDS = (0, 20, 60)
HEADERS = {
    "x-ig-app-id": "936619743392459",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
}


class InstagramFetchError(Exception):
    """인스타그램 조회가 차단되었거나 응답 구조가 바뀐 경우."""


def fetch_latest_post(username: str) -> dict:
    """최신 게시물 node를 반환한다. 429면 잠시 기다렸다가 재시도한다.

    Args:
        username: 인스타그램 계정명.

    Returns:
        shortcode, display_url, taken_at_timestamp 등을 담은 node dict.

    Raises:
        InstagramFetchError: 재시도 후에도 실패하거나 응답 구조가 다를 때.
    """
    last_status = None
    for wait in RETRY_WAIT_SECONDS:
        time.sleep(wait)
        response = requests.get(
            "https://www.instagram.com/api/v1/users/web_profile_info/",
            params={"username": username}, headers=HEADERS, timeout=10,
        )
        last_status = response.status_code
        if last_status == 429:
            continue
        if last_status != 200:
            break
        try:
            return response.json()["data"]["user"]["edge_owner_to_timeline_media"]["edges"][0]["node"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise InstagramFetchError("응답 구조가 바뀌었습니다.") from exc
    raise InstagramFetchError(f"HTTP {last_status}")


def today_kst() -> str:
    """오늘 날짜(KST)를 YYYY-MM-DD 문자열로 반환한다."""
    return datetime.now(KST).strftime("%Y-%m-%d")


def is_posted_today(node: dict) -> bool:
    """게시물이 오늘(KST) 올라온 것인지 확인한다."""
    posted_on = datetime.fromtimestamp(node["taken_at_timestamp"], tz=KST).strftime("%Y-%m-%d")
    return posted_on == today_kst()


def read_state() -> str:
    """마지막으로 보낸 기록(shortcode 또는 fallback:날짜)을 읽는다."""
    return STATE_FILE.read_text().strip() if STATE_FILE.exists() else ""


def send_webhook(payload: dict) -> bool:
    """슬랙 웹훅으로 payload를 보내고 성공 여부를 반환한다."""
    response = requests.post(os.environ["SLACK_WEBHOOK_URL"], json=payload, timeout=10)
    return response.status_code == 200


def post_menu_image(node: dict) -> None:
    """메뉴 이미지를 image 블록으로 보낸다. 슬랙이 이미지를 못 받으면 링크로 대체한다.

    Args:
        node: 인스타그램 게시물 node.
    """
    post_url = f"https://www.instagram.com/p/{node['shortcode']}/"
    sent = send_webhook({
        "text": "🍱 오늘의 봄봄 메뉴",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"🍱 *오늘의 봄봄 메뉴*  <{post_url}|인스타에서 보기>"}},
            {"type": "image", "image_url": node["display_url"], "alt_text": "봄봄 오늘의 메뉴"},
        ],
    })
    if not sent:
        send_webhook({"text": f"🍱 오늘의 봄봄 메뉴 👉 {post_url}"})
    STATE_FILE.write_text(node["shortcode"])


def post_fallback_link() -> None:
    """인스타 조회 실패 시 프로필 링크를 보낸다. 같은 날 두 번 보내지 않는다."""
    marker = f"fallback:{today_kst()}"
    if read_state() == marker:
        return
    send_webhook({"text": f"🍱 오늘 메뉴 이미지를 못 가져왔어요. 여기서 확인해 주세요 👉 {PROFILE_URL}"})
    STATE_FILE.write_text(marker)


def main() -> int:
    """오늘 메뉴가 올라왔고 아직 안 보냈으면 슬랙에 올린다.

    Returns:
        프로세스 종료 코드. 인스타 조회 실패 시 1(Actions에서 실패로 표시).
    """
    force = "--force" in sys.argv
    try:
        node = fetch_latest_post(USERNAME)
    except (InstagramFetchError, requests.RequestException) as exc:
        print(f"인스타 조회 실패: {exc}")
        post_fallback_link()
        return 1

    if not force and (not is_posted_today(node) or read_state() == node["shortcode"]):
        print(f"보낼 새 메뉴 없음 (최신 게시물: {node['shortcode']})")
        return 0

    post_menu_image(node)
    print(f"업로드 완료: {node['shortcode']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
