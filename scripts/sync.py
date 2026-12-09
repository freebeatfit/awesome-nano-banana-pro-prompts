#!/usr/bin/env python3
import json
import os
import re
import struct
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import normalize
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RAW = "https://raw.githubusercontent.com/"
FX = "https://api.fxtwitter.com/status/"
X_SEARCH_API = "https://api.x.com/2/tweets/search/recent"
REDDIT_SEARCH_API = "https://www.reddit.com/search.json"
WEB_SEARCH_URL = "https://html.duckduckgo.com/html/"
USER_AGENT = "awesome-nano-banana-pro-prompts/1.0"
MODEL_QUERY = '("nano banana pro" OR "nano banana 2")'
MAX_PREVIEW_WIDTH = 800
MAX_PREVIEW_BYTES = 250_000
MIN_PROMPT_CHARS = 60

POST_PATH = re.compile(r"/([A-Za-z0-9_]{1,15})/status/([0-9]+)(?:/.*)?")
X_URL_RE = re.compile(r"https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/([0-9]+)")
EAST_ASIAN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
PROMPT_HEADER = re.compile(
    r"(?im)^[ \t]*(?:\*\*)?(?:(?:image|nano\s*banana(?:\s*(?:pro|2(?:\.1)?|3))?)\s+)?(?:prompt(?:[ \t]+(?:below|here|used))?|提示[词詞]|プロンプト)"
    r"[ \t]*(?:\*\*)?(?:[👇⬇↓⏬⤵️：:\-]+[ \t]*(?:\*\*)?[ \t]*|$)"
)
PROMPT_START = re.compile(
    r"(?im)^(?:create|generate|edit|transform|turn|restore|use (?:the|this|my)|make a|a (?:photorealistic|cinematic|hyper-realistic|studio|editorial|minimalist))\s+"
)
WEB_LINK = re.compile(
    r"(?i)(?:https?://\S+|(?<![A-Za-z0-9_])www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+|"
    r"(?<![A-Za-z0-9_@/.])t\.co/[A-Za-z0-9]+|"
    r"(?<![A-Za-z0-9_@/.])[A-Za-z0-9-]+\.(?:ai|com|io|app|fun|xyz|co|net|org|dev|gg)(?:/\S*)?(?![A-Za-z0-9_]))"
)
TOOL_AD = re.compile(
    r"(?i)(?:(?<![A-Za-z0-9_])@(?!\s*(?:image|img|photo|video|audio|图|画像)\b)[A-Za-z0-9_]{2,20}|"
    r"\b(?:try (?:it|this) (?:on|at|with|here)|use (?:my )?(?:promo|referral|invite|coupon) code|"
    r"sign up (?:at|for|now)|free trial|link in (?:bio|reply|comments)|"
    r"dm me|follow me|bookmark this|retweet|powered by|"
    r"(?:step[\s-]+by[\s-]+step|stey[\s-]+bye[\s-]+step)?\s*tutorial\s+(?:here|below)|"
    r"tutorial\s+mode|development\s+guide)\b|"
    r"\b(?:comment|reply)\s+[\"'\u201c][A-Za-z0-9_-]{2,20}[\"'\u201d])"
)
EDIT_SIGNAL = re.compile(
    r"(?i)(?:@\s*(?:image|图|画像)|[<\[]+(?:image|photo|img)[ _]*\d|"
    r"\b(?:uploaded|attached|provided|input|reference|original|source)\s+(?:image|photo|picture|portrait|selfie|person|subject|product)s?\b|"
    r"\b(?:keep|preserve|maintain|retain|lock)\s+(?:the\s+)?(?:exact\s+)?(?:same\s+)?(?:face|facial|identity|likeness|person|subject|pose|features)\b|"
    r"\b(?:edit|restore|colorize|restyle|transform|convert|turn|place|put)\s+(?:this|the)\s+(?:photo|image|picture|portrait|person|subject|woman|man)\b|"
    r"\bfrom\s+the\s+(?:reference|uploaded|attached|original|first|second)\s+(?:photo|image|picture)\b|"
    r"(?:参考图|上传的?照片|原图|保持(?:人物|面部|五官|长相)不变|把这张(?:图|照片)))"
)
TRAILING_TCO = re.compile(r"(?:\s+https?://t\.co/\S+)+\s*$")

# Source-category slugs mapped to gallery categories (closed set).
CATEGORIES = {
    "portraits-fashion": (
        "portrait", "portrait-photography", "photorealism-portraits",
        "photorealism-aesthetics", "fashion-lifestyle", "social-networking-avatars",
        "profile-avatar", "portraits-fashion",
    ),
    "product-ads": (
        "product-ecommerce", "commercial-product", "food-drink",
        "product-photography", "ecommerce-marketing", "ecommerce-virtual-studio",
        "social-media-marketing", "product-marketing", "ecommerce-main-image",
        "product-ads",
    ),
    "posters-infographics": (
        "poster", "posters-typography", "poster-graphic", "text-typography",
        "education-knowledge", "workplace-productivity", "poster-flyer",
        "infographic-edu-visual", "youtube-thumbnail", "app-web-design",
        "posters-infographics",
    ),
    "photo-editing": (
        "image-editing", "remix", "photo-editing-restoration",
        "daily-life-translation", "photo-editing",
    ),
    "anime-illustration": (
        "illustration", "illustration-art", "character-art", "creative-artistic",
        "creative-experiments", "comic-storyboard", "game-asset",
        "3d-diorama", "figurines-3d", "anime-illustration",
    ),
    "scenes-architecture": (
        "scenes", "scenes-places", "scene-space", "interior-design",
        "street-documentary", "panoramic-landscape", "scenes-architecture",
    ),
    "more": (
        "comparison", "official", "social-media-post", "others", "more",
    ),
}
CATEGORY_BY_SOURCE = {source: category for category, keys in CATEGORIES.items() for source in keys}

EDIT_SOURCE_CATEGORIES = {"image-editing", "remix", "photo-editing-restoration", "photo-editing"}

MODEL_LABELS = {"pro": "Nano Banana Pro", "2": "Nano Banana 2", "2.0": "Nano Banana 2"}
MODEL_MENTION = re.compile(
    r"(?i)(?<![A-Za-z0-9_])(?:nano\s*banana|nb)\s*"
    r"(?P<version>pro|\d+(?:\.\d+)*(?:\s*(?:lite|pro))?)"
    r"(?![A-Za-z0-9_]|\.\d)"
)

LANGUAGES = {"zh": "zh-CN", "zh-cn": "zh-CN"}
RATIOS = {
    (21, 9): "21:9", (16, 9): "16:9", (3, 2): "3:2", (4, 3): "4:3",
    (1, 1): "1:1", (4, 5): "4:5", (3, 4): "3:4", (2, 3): "2:3", (9, 16): "9:16",
}


@dataclass(frozen=True)
class Candidate:
    post_url: str
    creator: str
    title: str
    category: str
    prompt: str = ""
    mode: str = ""
    language: str = ""
    from_post_text: bool = False
    media_hint: str = ""
    prompt_source_url: str = ""
    source: str = ""


def request_bytes(url, limit=10_000_000, headers=None, retries=3):
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    for attempt in range(retries):
        try:
            request = Request(url, headers=req_headers)
            with urlopen(request, timeout=25) as response:
                return response.read(limit)
        except HTTPError:
            raise
        except (URLError, TimeoutError, OSError):
            if attempt == retries - 1:
                raise
            time.sleep(0.8 * (attempt + 1))
    raise OSError(f"failed to fetch {url}")


def read_json(url, headers=None):
    return json.loads(request_bytes(url, headers=headers))


def read_text(url, headers=None):
    return request_bytes(url, headers=headers).decode("utf-8", errors="replace")


def post_address(url):
    parts = urlsplit((url or "").strip())
    match = POST_PATH.fullmatch(parts.path)
    if parts.scheme == "https" and parts.hostname in {"x.com", "twitter.com", "www.x.com", "www.twitter.com"} and match:
        return match.groups()
    return None


def media_path(url):
    return urlsplit(url).path.rsplit(".", 1)[0]


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def full_prompt(text):
    if not isinstance(text, str):
        return ""
    cleaned = text.strip()
    if len(cleaned) < MIN_PROMPT_CHARS:
        return ""
    if not EAST_ASIAN.search(cleaned) and not cleaned.startswith("{") and len(re.findall(r"[A-Za-z0-9]+", cleaned)) < 14:
        return ""
    return cleaned


def strip_prompt_header(text):
    if not isinstance(text, str):
        return ""
    cleaned = text.strip()
    marker = PROMPT_HEADER.search(cleaned[:220])
    if marker:
        body = cleaned[marker.end():].strip()
        if full_prompt(body):
            return body
    return cleaned


def prompt_has_web_link(text):
    return bool(isinstance(text, str) and WEB_LINK.search(text))


def prompt_has_tool_ad(text):
    return bool(isinstance(text, str) and TOOL_AD.search(text))


def prompt_from_caption(text):
    if not isinstance(text, str):
        return ""
    text = unescape(text)
    marker = PROMPT_HEADER.search(text)
    start = PROMPT_START.search(text)
    if not marker and not start:
        return ""
    offset = marker.end() if marker else start.start()
    body = TRAILING_TCO.sub("", text[offset:]).strip()
    return full_prompt(body)


def normalize_for_match(text):
    text = unescape(text or "").lower()
    text = re.sub(r"[^a-z0-9\u3040-\u30ff\u3400-\u9fff]+", " ", text)
    return text.strip()


def prompt_matches_post(prompt, post_texts):
    norm_prompt = normalize_for_match(prompt)
    if not norm_prompt:
        return False
    prompt_tokens = norm_prompt.split()
    for raw in post_texts:
        norm_post = normalize_for_match(raw)
        if not norm_post:
            continue
        if norm_prompt in norm_post:
            return True
        if len(prompt_tokens) >= 12:
            shingles = [" ".join(prompt_tokens[i:i + 4]) for i in range(0, len(prompt_tokens) - 3, 2)]
            hits = sum(1 for shingle in shingles if shingle in norm_post)
            if shingles and hits / len(shingles) >= 0.75:
                return True
    return False


def jpeg_dimensions(data):
    if not (isinstance(data, (bytes, bytearray)) and len(data) > 4 and data.startswith(b"\xff\xd8")):
        return None
    idx = 2
    size = len(data)
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while idx < size - 1:
        if data[idx] != 0xFF:
            idx += 1
            continue
        while idx < size and data[idx] == 0xFF:
            idx += 1
        if idx >= size:
            break
        marker = data[idx]
        idx += 1
        if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        if idx + 2 > size:
            break
        seg_len = struct.unpack(">H", data[idx:idx + 2])[0]
        if seg_len < 2 or idx + seg_len > size:
            break
        if marker in sof_markers and seg_len >= 7:
            height, width = struct.unpack(">HH", data[idx + 3:idx + 7])
            return width, height
        idx += seg_len
    return None


def read_ych(payload):
    rows = payload if isinstance(payload, list) else []
    for row in rows:
        source_url = row.get("source_url") or ""
        address = post_address(source_url)
        if not address:
            continue
        author = row.get("author") or {}
        creator = (author.get("handle") or address[0]).removeprefix("@")
        images = row.get("images") or []
        media_hint = next((img for img in images if isinstance(img, str) and "pbs.twimg.com" in img), "")
        yield Candidate(
            post_url=source_url,
            creator=creator,
            title=(row.get("title") or "").strip(),
            category=slugify(row.get("category") or ""),
            prompt=full_prompt(row.get("prompt") or ""),
            media_hint=media_hint,
            source="ych-chen",
        )


def read_markdown_list(text, source_name):
    sections = re.split(r"(?m)^(?=## )", text)
    for section in sections:
        h2 = re.match(r"^##\s+(?:[0-9]+\.\s*)?(.+)", section)
        section_slug = slugify(h2.group(1)) if h2 else ""
        for item in re.split(r"(?m)^(?=### )", section)[1:]:
            h3 = re.match(r"^###\s+(?:(?:Case\s+)?[0-9]+(?:\.[0-9]+)?[.:：]?\s*)?(.+)", item)
            raw_title = h3.group(1).strip() if h3 else ""
            link_title = re.match(r"^\[([^\]]+)\]\([^)]+\)", raw_title)
            title = (link_title.group(1) if link_title else raw_title).strip()
            title = re.sub(r"[（(]by\s+.*?[）)]$", "", title, flags=re.I).strip()
            match_url = X_URL_RE.search(item)
            match_code = re.search(r"```[^\n]*\n(.+?)\n```", item, re.S)
            if not match_url or not match_code:
                continue
            creator, post_id = match_url.groups()
            media_match = re.search(r"https://pbs\.twimg\.com/media/[A-Za-z0-9_-]+", item)
            has_input_table = bool(re.search(r"\|\s*Input\s*\|\s*Output\s*\|", item, re.I))
            yield Candidate(
                post_url=f"https://x.com/{creator}/status/{post_id}",
                creator=creator,
                title=title,
                category=section_slug,
                prompt=full_prompt(match_code.group(1)),
                mode="image-edit" if has_input_table else "",
                media_hint=media_match.group(0) if media_match else "",
                source=source_name,
            )


def read_evolink(text):
    return read_markdown_list(text, "EvoLinkAI")


def read_zerolu(text):
    return read_markdown_list(text, "ZeroLu")


def read_zizheruan(text):
    return read_markdown_list(text, "ZizheRuan")


def discover_reddit():
    query = f"{MODEL_QUERY} prompt"
    url = f"{REDDIT_SEARCH_API}?{urlencode({'q': query, 'sort': 'new', 'limit': 25})}"
    payload = read_json(url)
    children = (payload.get("data") or {}).get("children") or []
    found = []
    for child in children:
        post = child.get("data") or {}
        combined = "\n".join(filter(None, (post.get("title"), post.get("selftext"), post.get("url"))))
        for creator, post_id in X_URL_RE.findall(combined):
            found.append(Candidate(
                post_url=f"https://x.com/{creator}/status/{post_id}",
                creator=creator,
                title=(post.get("title") or "").strip()[:100],
                category="more",
                from_post_text=True,
                source="reddit",
            ))
    return found


def discover_web():
    query = f"{MODEL_QUERY} prompt site:x.com"
    url = f"{WEB_SEARCH_URL}?{urlencode({'q': query})}"
    html = read_text(url)
    found = []
    for creator, post_id in dict.fromkeys(X_URL_RE.findall(html)):
        found.append(Candidate(
            post_url=f"https://x.com/{creator}/status/{post_id}",
            creator=creator,
            title="",
            category="more",
            from_post_text=True,
            source="web",
        ))
    return found


def discover_x_api():
    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not token:
        return None
    params = {
        "query": f"{MODEL_QUERY} has:images -is:retweet",
        "max_results": 50,
        "tweet.fields": "author_id,lang,public_metrics",
        "expansions": "author_id",
        "user.fields": "username",
    }
    url = f"{X_SEARCH_API}?{urlencode(params)}"
    payload = read_json(url, headers={"Authorization": f"Bearer {token}"})
    users = {u["id"]: u["username"] for u in (payload.get("includes") or {}).get("users", [])}
    found = []
    for tweet in payload.get("data") or []:
        creator = users.get(tweet.get("author_id"), "")
        post_id = str(tweet.get("id") or "")
        if not creator or not post_id.isdigit():
            continue
        found.append(Candidate(
            post_url=f"https://x.com/{creator}/status/{post_id}",
            creator=creator,
            title="",
            category="more",
            from_post_text=True,
            source="x-api",
        ))
    return found


SOURCES = (
    (RAW + "ych-chen/awesome-nano-banana-prompts/HEAD/data/prompts.json", "json", read_ych),
    (RAW + "EvoLinkAI/Awesome-Nano-Banana-2-prompt/HEAD/README.md", "text", read_evolink),
    (RAW + "ZeroLu/awesome-nanobanana-pro/HEAD/README.md", "text", read_zerolu),
    (RAW + "ZizheRuan/awesome-nanobanana2/HEAD/README.md", "text", read_zizheruan),
)

LIVE_SOURCES = (
    ("reddit-search", discover_reddit),
    ("web-search", discover_web),
    ("x-api-search", discover_x_api),
)


def discover(sources=None, live_sources=None):
    candidates = []
    loaded = 0
    for item in (SOURCES if sources is None else sources):
        if len(item) == 2:
            url, read = item
            kind = "json"
        else:
            url, kind, read = item
        try:
            payload = read_json(url) if kind == "json" else read_text(url)
            found = list(read(payload))
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Source skipped {url}: {error}", flush=True)
            continue
        loaded += 1
        candidates.extend(found)
        print(f"Source loaded {url}: {len(found)} candidates", flush=True)

    for name, fetch in (LIVE_SOURCES if live_sources is None else live_sources):
        try:
            found = fetch()
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Live source skipped {name}: {error}", flush=True)
            continue
        if found is None:
            print(f"Live source disabled {name}: X_BEARER_TOKEN not set", flush=True)
            continue
        loaded += 1
        candidates.extend(found)
        print(f"Live source loaded {name}: {len(found)} candidates", flush=True)

    return loaded, candidates


def group_posts(candidates):
    posts = defaultdict(list)
    invalid = 0
    for candidate in candidates:
        address = post_address(candidate.post_url)
        if not address or address[0].lower() != candidate.creator.lower():
            invalid += 1
            continue
        posts[address[1]].append(candidate)
    return posts, invalid


def fetch_fxtwitter(post_id):
    try:
        result = read_json(FX + post_id)
    except HTTPError as error:
        if error.code in {404, 410}:
            return None
        raise
    if result.get("code") in {404, 410} or not isinstance(result.get("tweet"), dict):
        return None
    tweet = result["tweet"]
    if str(tweet.get("id")) != post_id:
        raise ValueError(f"FxTwitter returned a different post for {post_id}")
    return tweet


def verify_post(post_id, reply_ids=()):
    tweet = fetch_fxtwitter(post_id)
    if tweet is None:
        return {"status": "missing post"}
    creator = tweet["author"]["screen_name"]
    photos = []
    for photo in (tweet.get("media") or {}).get("photos", []):
        url = photo.get("url") or ""
        parts = urlsplit(url)
        if (parts.scheme, parts.hostname) != ("https", "pbs.twimg.com"):
            continue
        photos.append({
            "url": url,
            "width": photo.get("width") or 0,
            "height": photo.get("height") or 0,
        })
    reply_texts = []
    for reply_id in reply_ids:
        if not reply_id or reply_id == post_id:
            continue
        reply_tweet = fetch_fxtwitter(reply_id)
        if reply_tweet and reply_tweet["author"]["screen_name"].lower() == creator.lower():
            reply_texts.append(reply_tweet.get("text") or "")
    text = tweet.get("text") or ""
    return {
        "status": "found",
        "creator": creator,
        "photos": photos,
        "language": tweet.get("lang") or "und",
        "text": text,
        "reply_texts": reply_texts,
        "prompt": prompt_from_caption(text),
        "likes": tweet.get("likes") or 0,
    }


def download_preview(photo_url):
    parts = urlsplit(photo_url)
    path = media_path(photo_url)
    if (parts.scheme, parts.hostname) == ("https", "pbs.twimg.com"):
        for size in ("small", "360x360", "240x240"):
            url = urlunsplit((parts.scheme, parts.netloc, path, urlencode({"format": "jpg", "name": size}), ""))
            try:
                image = request_bytes(url, MAX_PREVIEW_BYTES + 1)
            except HTTPError as error:
                if error.code != 404:
                    raise
                continue
            dims = jpeg_dimensions(image)
            if (
                len(image) <= MAX_PREVIEW_BYTES
                and image.endswith(b"\xff\xd9")
                and dims is not None
                and dims[0] <= MAX_PREVIEW_WIDTH
            ):
                return image
        return None
    image = request_bytes(photo_url, MAX_PREVIEW_BYTES + 1)
    dims = jpeg_dimensions(image)
    if (
        len(image) <= MAX_PREVIEW_BYTES
        and image.endswith(b"\xff\xd9")
        and dims is not None
        and dims[0] <= MAX_PREVIEW_WIDTH
    ):
        return image
    return None


def prompt_language(prompt, declared, post_language):
    if declared:
        return LANGUAGES.get(declared.lower(), declared)
    east_asian = EAST_ASIAN.findall(prompt)
    if len(east_asian) >= sum(c.isascii() and c.isalpha() for c in prompt) / 3 and east_asian:
        return "ja" if re.search(r"[\u3040-\u30ff]", prompt) else "zh-CN"
    normalized = LANGUAGES.get(post_language.lower(), post_language)
    return normalized if normalized not in {"zh-CN", "ja", "und", "qme", "zxx"} else "en"


def image_ratio(photo):
    width, height = photo.get("width") or 0, photo.get("height") or 0
    if width and height:
        nearest = min(RATIOS, key=lambda ratio: abs(width / height - ratio[0] / ratio[1]))
        if abs(width / height - nearest[0] / nearest[1]) < 0.08:
            return RATIOS[nearest]
    return None


def prompt_mode(candidates, prompt):
    if any(entry.mode == "image-edit" for entry in candidates):
        return "image-edit"
    if any(entry.category in EDIT_SOURCE_CATEGORIES for entry in candidates):
        return "image-edit"
    if EDIT_SIGNAL.search(prompt):
        return "image-edit"
    return "text-to-image"


def detect_model(post_texts):
    models = {
        MODEL_LABELS.get(match["version"].casefold())
        for text in post_texts
        for match in MODEL_MENTION.finditer(normalize("NFKC", text))
    }
    if len(models) == 1:
        model, = models
        return model
    return None


def prompt_category(candidates):
    mapped = [CATEGORY_BY_SOURCE[entry.category] for entry in candidates if entry.category in CATEGORY_BY_SOURCE]
    non_more = [cat for cat in mapped if cat != "more"]
    if non_more:
        return non_more[0]
    return mapped[0] if mapped else "more"


def fallback_title(prompt):
    first = next((line.strip() for line in prompt.splitlines() if line.strip()), "")
    first = re.sub(r"^[{\[\"'#*:\-\s]+", "", first)
    if not first or EAST_ASIAN.search(first):
        return ""
    words = first.split()
    summary = " ".join(words[:10]).rstrip(".,;:-")
    return summary[:72].strip() if len(summary) >= 8 else ""


def choose_photo(photos, matched, mode):
    for entry in matched:
        if entry.media_hint:
            hint_path = media_path(entry.media_hint)
            hit = next((p for p in photos if media_path(p["url"]) == hint_path), None)
            if hit:
                return hit
    if len(photos) == 1:
        return photos[0]
    return photos[-1] if mode == "image-edit" else photos[0]


def choose_entry(post_id, candidates, verified, titles, added):
    if verified.get("status") != "found":
        return verified.get("status", "missing post"), None
    creator = verified["creator"]
    matched = [entry for entry in candidates if entry.creator.lower() == creator.lower()]
    if not matched:
        return "author mismatch", None
    photos = verified.get("photos") or []
    if not photos:
        return "no creator image", None

    post_texts = [verified.get("text", ""), *(verified.get("reply_texts") or ())]
    selected = next((entry for entry in matched if entry.prompt), None)
    raw_prompt = selected.prompt if selected else verified.get("prompt", "")
    if not raw_prompt:
        return "no full prompt", None
    if prompt_has_web_link(raw_prompt) or prompt_has_web_link(verified.get("prompt", "")):
        return "prompt contains web link", None
    if prompt_has_tool_ad(raw_prompt):
        return "prompt contains tool ad", None

    prompt = strip_prompt_header(raw_prompt)
    if selected and not prompt_matches_post(prompt, post_texts):
        if verified.get("prompt") and not prompt_has_tool_ad(verified["prompt"]):
            prompt = verified["prompt"]
        else:
            return "prompt does not match post", None

    if prompt_has_web_link(prompt):
        return "prompt contains web link", None
    if prompt_has_tool_ad(prompt):
        return "prompt contains tool ad", None

    model = detect_model(post_texts)
    if model is None:
        return "model outside scope or unclear", None

    title = (
        titles.get(post_id)
        or next((entry.title for entry in matched if entry.title and not EAST_ASIAN.search(entry.title)), "")
        or fallback_title(prompt)
    )
    if not title:
        return "no English title", None

    mode = prompt_mode(matched, prompt)
    photo = choose_photo(photos, matched, mode)

    return "ready", {
        "id": f"x-{post_id}",
        "title": title,
        "category": prompt_category(matched),
        "mode": mode,
        "model": model,
        "aspect_ratio": image_ratio(photo),
        "width": photo.get("width") or None,
        "height": photo.get("height") or None,
        "language": prompt_language(prompt, selected.language if selected else "", verified.get("language", "en")),
        "prompt": prompt,
        "creator": creator,
        "post_url": f"https://x.com/{creator}/status/{post_id}",
        "thumbnail": photo["url"],
        "image_url": photo["url"],
        "date_added": added,
        "likes": verified.get("likes") or 0,
    }


def read_local(path, empty):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def write_if_changed(path, content):
    if path.exists() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temp = Path(staged.name)
        try:
            staged.write(content)
            staged.close()
            temp.chmod(0o644)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sync(root=ROOT, sources=None, live_sources=None):
    loaded, candidates = discover(sources, live_sources)
    if not loaded:
        print("No source loaded. No files changed.")
        return 1

    data = root / "data"
    existing = read_local(data / "prompts.json", [])
    verification = read_local(data / "verification.json", {})
    titles = read_local(data / "english-titles.json", {})
    published = {post_address(entry["post_url"])[1] for entry in existing if post_address(entry["post_url"])}
    posts, invalid = group_posts(candidates)
    duplicates = len(candidates) - invalid - len(posts)
    results = Counter()
    if invalid:
        results["invalid X URL or creator"] = invalid
    pending = {}
    for post_id, group in sorted(posts.items()):
        if post_id in published:
            results["already published"] += 1
        elif not any(entry.prompt or entry.from_post_text for entry in group):
            results["no full prompt"] += 1
        else:
            pending[post_id] = group

    unchecked = []
    for post_id, group in pending.items():
        if post_id not in verification:
            reply_ids = tuple(dict.fromkeys(
                addr[1] for entry in group
                if (addr := post_address(entry.prompt_source_url)) and addr[1] != post_id
            ))
            unchecked.append((post_id, reply_ids))

    added = datetime.now(timezone.utc).date().isoformat()
    new_entries = []
    new_previews = {}
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            if unchecked:
                verified_results = pool.map(lambda item: verify_post(item[0], item[1]), unchecked)
                for (post_id, _), result in zip(unchecked, verified_results):
                    verification[post_id] = result
            ready = {}
            for post_id, group in pending.items():
                status, entry = choose_entry(post_id, group, verification[post_id], titles, added)
                if entry:
                    ready[post_id] = entry
                else:
                    results[status] += 1
            thumbs = (entry["thumbnail"] for entry in ready.values())
            for entry, preview in zip(ready.values(), pool.map(download_preview, thumbs)):
                if preview:
                    new_entries.append(entry)
                    new_previews[entry["id"]] = preview
                else:
                    results["no preview image <= 800px"] += 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Verification stopped: {error}. No files changed.", flush=True)
        return 1

    entries = existing + new_entries
    for entry in entries:
        write_if_changed(data / "prompts" / f"{entry['id']}.txt", entry["prompt"].encode("utf-8"))
    for entry_id, preview in new_previews.items():
        write_if_changed(root / "previews" / f"{entry_id}.jpg", preview)
    write_if_changed(data / "verification.json", json_bytes(verification))
    write_if_changed(data / "prompts.json", json_bytes(entries))

    print(f"{len(candidates)} candidates; {len(posts)} unique X posts; {duplicates} duplicates")
    print(f"FxTwitter checks: {len(unchecked)} new, {len(pending) - len(unchecked)} cached")
    print(
        f"X posts verified: {sum(r.get('status') == 'found' for r in verification.values())} found, "
        f"{sum(r.get('status') == 'missing post' for r in verification.values())} missing in cache"
    )
    print(
        f"Published: {len(new_entries)} new, {len(entries)} total, "
        f"{len({entry['creator'].lower() for entry in entries})} creators"
    )
    for reason, count in sorted(results.items()):
        print(f"{reason}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(sync())
