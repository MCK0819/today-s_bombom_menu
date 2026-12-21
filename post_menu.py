"""봄봄 구로디지털단지점 당근 소식에서 메뉴판을 찾아 Slack으로 보낸다."""
import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

PROFILE_URL = "https://www.daangn.com/kr/local-profile/봄봄한식뷔페-구로디지털단지점-td49iu7ujx41/"
KST = timezone(timedelta(hours=9))
STATE_FILE = Path(__file__).with_name(".last_posted")
MENU = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일.*메뉴")


def html(url):
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    return BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")


def fetch_menu(today, force=False):
    profile = html(PROFILE_URL)
    links = profile.select('a[href^="/kr/business-post/"]')
    if not links:
        raise ValueError("당근 소식 링크를 찾지 못했습니다.")
    for link in links:
        match = MENU.search(link.get_text(" ", strip=True))
        if not match:
            continue
        month, day = map(int, match.groups())
        if not force and (month, day) != (today.month, today.day):
            continue
        url = urljoin(PROFILE_URL, link["href"])
        post = html(url)
        title = post.h1.get_text(" ", strip=True) if post.h1 else ""
        stamp = post.select_one("time[datetime]")
        heading = MENU.search(title)
        if not stamp or not heading or tuple(map(int, heading.groups())) != (month, day):
            raise ValueError("메뉴 제목 또는 게시일을 확인할 수 없습니다.")
        posted = datetime.fromisoformat(stamp["datetime"]).astimezone(KST).date()
        if not force and posted != today:
            continue
        for img in post.select('img[src*="service=business-post"]'):
            src = img["src"]
            if urlsplit(src).netloc == "img.kr.gcp-karroter.net" and src.startswith("https://"):
                # 표시용 변환 옵션을 빼면 WebP 대신 Slack에서 지원하는 PNG로 응답한다.
                return title, url, src.split("?", 1)[0]
        raise ValueError("메뉴 본문 사진이 없습니다.")
    return None


def send(payload):
    try:
        response = requests.post(os.environ["SLACK_WEBHOOK_URL"], json=payload, timeout=15)
    except requests.RequestException:
        # 요청 예외에는 비밀 웹훅 주소가 포함될 수 있다.
        print("Slack 연결 실패")
        return False
    if response.status_code == 200 and response.text.strip() == "ok":
        return True
    print(f"Slack 전송 실패 (HTTP {response.status_code})")
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="날짜와 중복 검사를 생략")
    parser.add_argument("--image-url", action="store_true", help="사진 다운로드나 전송 없이 표시용 URL만 JSON으로 출력")
    parser.add_argument("--dry-run", action="store_true", help="Slack 전송 및 기록 없이 이미지 검증")
    args = parser.parse_args()
    today = datetime.now(KST).date()
    state = STATE_FILE.read_text().strip() if STATE_FILE.exists() else ""
    success = f"menu:{today}"
    fallback = f"fallback:{today}"
    if not (args.force or args.dry_run or args.image_url) and state == success:
        print("오늘 메뉴는 이미 전송했습니다.")
        return 0

    post_url = PROFILE_URL
    try:
        menu = fetch_menu(today, args.force)
        if not menu:
            print('{"image_url": null}' if args.image_url else "해당 날짜의 메뉴가 없습니다.")
            return 0
        title, post_url, src = menu
        if args.image_url:
            print(json.dumps({"image_url": src}))
            return 0
        photo = requests.head(src, timeout=15)
        photo.raise_for_status()
        mime = photo.headers.get("Content-Type", "").split(";")[0]
        if mime not in ("image/png", "image/jpeg", "image/gif"):
            raise ValueError(f"Slack 지원 이미지 형식이 아닙니다: {mime}")
        print(f"{title} ({mime})\n{post_url}\n{src}")
        if args.dry_run:
            return 0
        text = ("[테스트] " if args.force else "") + f"🍱 봄봄 {title}"
        if send({
            "text": text,
            "blocks": [
                {"type": "section", "text": {"type": "mrkdwn",
                 "text": f"*{text}*  <{post_url}|당근에서 보기>"}},
                {"type": "image", "image_url": src, "alt_text": text},
            ],
        }):
            if not args.force:
                STATE_FILE.write_text(success)
            return 0
    except (ValueError, requests.RequestException) as exc:
        print(f"당근 조회 실패: {exc}")

    if not args.force and not args.image_url and not args.dry_run and state not in (fallback, success):
        if send({"text": f"🍱 봄봄 메뉴판을 가져오지 못했어요. 당근에서 확인해 주세요 👉 {post_url}"}):
            STATE_FILE.write_text(fallback)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
