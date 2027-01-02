"""저장소 비밀 설정(MEMBER_LIST)에 넣은 비밀 Gist 주소에서 목록을 읽어 각 유튜브 채널의 이름·프로필 사진·라이브 여부를 확인하고
site/index.html 하나에 담아 만듭니다. GitHub Actions가 10분마다 실행합니다.
저장소가 공개라서 실행 기록(로그)도 공개되므로, 목록 내용은 절대 로그에 출력하지 않습니다."""
import json, os, re, html, time, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Cookie": "SOCS=CAI; CONSENT=YES+",
}


def get(url, timeout=20):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return None  # 로그가 공개라서 주소를 출력하지 않음


def channel_path(link):
    s = urllib.parse.unquote(link.strip())
    m = re.search(r"youtube\.com/(@[^/?#\s]+|channel/UC[\w-]{22}|c/[^/?#\s]+|user/[^/?#\s]+)", s, re.I)
    if m:
        return m.group(1)
    if re.fullmatch(r"@\S+", s):
        return s
    m = re.search(r"youtube\.com/([^/?#\s]+)/?$", s, re.I)
    if m and m.group(1).lower() not in ("watch", "live", "shorts", "playlist", "results", "feed"):
        return "c/" + m.group(1)
    return None


def yt_url(path):
    return "https://www.youtube.com/" + urllib.parse.quote(path, safe="/@")


def meta(page, prop):
    m = re.search(r'<meta property="%s" content="([^"]*)"' % re.escape(prop), page)
    return html.unescape(m.group(1)) if m else ""


def looks_member(lines):
    """일정·메모 뒤에 오는 칸이 멤버인지: 첫 줄은 이름(주소·날짜 아님), 둘째 줄부터 채널 주소(유튜브 채널, 숲 방송국, 펀네이션)가 있음.
    게시글 주소(/post/)나 날짜로 시작하는 칸은 메모로 봐요."""
    if not lines:
        return False
    first = lines[0]
    if re.search(r"https?://|youtube\.com|sooplive|afreecatv|funnation|funn\.at", first) and " " not in first.strip():
        return True  # 주소만 한 줄로 시작하는 멤버
    if re.match(r"^\d{1,2}\s*[/.월]", first):
        return False
    for l in lines[1:]:
        v = l.split()[-1] if l.split() else ""
        if "/post/" in v:
            continue
        if channel_path(v) and re.search(r"youtube\.com|^@", v):
            return True
        if re.search(r"(sooplive\.(co\.kr|com)/station/|afreecatv\.com/station/|bj\.afreecatv\.com/)[A-Za-z0-9_]+/?$", v, re.I):
            return True
        if re.search(r"(funnation\.co\.kr|funn\.at)/(store/)?[A-Za-z0-9_-]+/?$|[A-Za-z0-9_-]+\.funn\.at/?$", v, re.I):
            return True
    return False


def parse_list(text):
    """멤버마다 빈 줄로 구분. 첫 줄 = 이름, 첫 유튜브 링크 = 대표 채널,
    나머지 유튜브 링크와 "이름 링크" 줄 = 더보기."""
    title, groups = "", [{"title": "", "members": []}]
    # 1단계: 빈 줄로 칸 나누기 (줄은 원래 모양 그대로 둠)
    raw_blocks, cur = [], []
    for raw in text.splitlines():
        if not raw.strip():
            if cur:
                raw_blocks.append(cur)
            cur = []
            continue
        cur.append(raw.rstrip())
    if cur:
        raw_blocks.append(cur)

    # 2단계: 칸마다 멤버 / 일정 / 메모 구분
    # 일정·메모 칸 뒤에 링크 없는 칸이 이어지면 같은 일정·메모로 봄 (메모 안에 빈 줄을 넣어도 되게)
    LINK = re.compile(r"https?://|youtube\.com|sooplive|afreecatv|funnation|funn\.at|^@")
    HEADS = ("제목", "묶음", "일정", "메모")
    extras = {"schedule": [], "memo": []}
    blocks, extra = [], None
    for blk in raw_blocks:
        real = [l.strip() for l in blk if not l.strip().startswith("#")]
        if extra and (not real or (real[0].partition(" ")[0] not in HEADS and not looks_member(real))):
            if extra == "memo":
                extras["memo"] += [""] + blk  # 빈 줄 = 주제 사이 간격, '#' 줄도 메모로 남김
            else:
                extras["schedule"] += real
            continue
        extra = None
        lines = real
        while lines and lines[0].partition(" ")[0] in ("제목", "묶음"):
            head, _, rest = lines.pop(0).partition(" ")
            if head == "제목":
                title = rest.strip()
            else:
                groups.append({"title": rest.strip(), "members": []})
        if not lines:
            continue
        if lines[0] in ("일정", "메모"):  # 멤버가 아니라 일정·메모 칸
            extra = "schedule" if lines[0] == "일정" else "memo"
            if extra == "memo":  # 메모는 '#' 줄과 들여쓰기까지 원래대로
                start = next(i for i, l in enumerate(blk) if l.strip() == "메모")
                extras["memo"] += blk[start + 1:]
            else:
                extras["schedule"] += lines[1:]
            continue
        blocks.append(lines)

    for lines in blocks:
        name = ""
        if not re.search(r"https?://|youtube\.com|^@", lines[0]):
            name = lines.pop(0)
        elif " " in lines[0]:  # "이름 유튜브링크" 한 줄로 쓴 경우
            first = lines[0].split()
            name, lines[0] = " ".join(first[:-1]), first[-1]
        member = {"name": name, "path": None, "subs": [], "links": [], "alias": []}
        for line in lines:
            if re.match(r"^\s*별명\s", line):  # "별명 찡시" = 일정에 짧게 쓰는 이름 (화면에는 안 나와요)
                member["alias"] += [a for a in re.split(r"[\s,]+", line.strip())[1:] if a]
                continue
            parts = line.split()
            value = parts[-1]
            label = " ".join(parts[:-1])
            path = channel_path(value) if re.search(r"youtube\.com|^@", value) else None
            if path:
                if member["path"] is None:
                    member["path"] = path
                    continue
                member["subs"].append(path)
                label = label or ("유튜브 %d" % (len(member["subs"]) + 1))
                value = "youtube.com/" + path
            member["links"].append({"label": label, "value": re.sub(r"^https?://", "", value)})
        groups[-1]["members"].append(member)
    return title, [g for g in groups if g["members"]], extras


def split_pages(text):
    """'페이지 이름' 줄로 목록을 나눔. 첫 부분 = 기본 페이지(엠비크루), 그 뒤 = 계열사 페이지(MBU 등)"""
    secs = [["", []]]
    cur = secs[0]
    for raw in text.splitlines():
        m = re.match(r"^\s*페이지\s+(\S.*?)\s*$", raw)
        if m:
            if m.group(1).strip().lower() in ("엠비크루", "엠", "mb", "mbcrew", "기본", "메인"):
                cur = secs[0]  # '페이지 엠비크루' = 기본 페이지로 다시 (마범대를 위에 적고 엠비크루를 아래에 적을 때)
            else:
                secs.append([m.group(1), []])
                cur = secs[-1]
            continue
        cur[1].append(raw)
    pages, used = [], set()
    for i, (label, lines) in enumerate(secs):
        if i and not any(l.strip() and not l.strip().startswith("#") for l in lines):
            continue
        title, groups, extras = parse_list("\n".join(lines))
        secret = bool(i) and "졸업" in label  # 명예졸업 페이지: 잠긴 칸에만 넣어요
        key = "" if i == 0 else ("grad" if secret else (re.sub(r"[^a-z0-9]", "", label.lower()) or "p%d" % i))
        while key in used:
            key += "2"
        used.add(key)
        pages.append({"key": key, "label": label, "title": title, "groups": groups, "extras": extras, "secret": secret})
    # 명예졸업 페이지는 일정·메모를 나눠 받지 않음 ([공] 일정이 그 페이지·전체 일정에 또 나오지 않게)
    share_extras([p for p in pages if not p["secret"]])
    for p in pages:
        if p["secret"]:
            p["extras"] = {"schedule": [], "memo": []}
    return pages


KIND_TAGS = "외대타메"  # 일정 색 구분 글자 ([마외] [마대] [마타] [마메])


def share_extras(pages):
    """일정·메모를 한 곳에 적고 줄 앞 표시로 보일 페이지를 정함.
    표시 없음 = 기본 페이지(엠비크루), [공]/[공통] = 모든 페이지, [마]/[MBU]/[마범대] = 그 페이지, [엠]/[엠비크루] = 기본 페이지.
    메모는 주제(빈 줄로 나뉜 덩어리)의 첫 줄 표시로 정해요. 일정은 페이지마다 날짜순 정렬."""
    names = {}
    for p in pages:
        for n in (p["label"], p["title"]):
            if n:
                names[n.strip().lower()] = p["key"]
    names.update({"엠비": "", "엠비크루": names.get("엠비크루", "")})
    if pages:
        names.setdefault((pages[0]["title"] or "").lower(), "")
    # 한 글자 줄임 표시: 페이지 제목 첫 글자 (엠비크루 → [엠], 마범대 → [마]). 겹치면 쓰지 않음
    firsts = {}
    for p in pages:
        t = (p["title"] or p["label"] or "").strip()
        if t:
            firsts.setdefault(t[0].lower(), []).append(p["key"])
    for ch, ks in firsts.items():
        if len(ks) == 1:
            names.setdefault(ch, ks[0])
    allkeys = [p["key"] for p in pages]
    tag_re = re.compile(r"^\s*\[([^\]]{1,15})\]\s*")

    def targets(line, own):
        own = allkeys[0] if allkeys else own  # 표시 없음 = 기본 페이지(엠비크루). 일정·메모를 목록 맨 아래에 모아 적을 수 있게
        m = tag_re.match(line)
        if not m:
            return [own], line
        t = m.group(1).strip().lower()
        # 색 구분 표시: [마외] 외부 · [마대] 대회 · [마타] 대회 중 다른 대학 경기 · [마메] 메모
        # → 그 페이지([마])로 보내고, 줄 끝에 ⟪외⟫ 같은 표시를 붙여 화면이 색을 정해요 (화면에는 안 보임)
        if t not in names and len(t) >= 2 and t[-1] in KIND_TAGS and t[:-1] in names:
            return [names[t[:-1]]], line[m.end():].rstrip() + " ⟪" + t[-1] + "⟫"
        if t in ("공", "공통", "전체", "모두", "all"):
            return allkeys, line[m.end():]
        if t in names:
            return [names[t]], line[m.end():]
        return [own], line  # 모르는 표시는 글자 그대로 둠

    sched = {k: [] for k in allkeys}  # 페이지마다 [날짜 줄 + 그 아래 날짜 없는 줄들] 묶음 목록
    memo = {k: [] for k in allkeys}
    date_re = re.compile(r"^\s*(?:\d{4}\s*[/.년-]\s*)?\d{1,2}\s*[/.월]\s*\d{1,2}")
    year_re = re.compile(r"^\s*(\d{4})\s*년?\s*$")  # '2027년' 줄: 그 아래 날짜는 그 해
    for p in pages:
        cur = None  # 지금 만들고 있는 묶음과 그 묶음이 가는 페이지들
        year = None
        for line in p["extras"]["schedule"]:
            yl = year_re.match(line)
            if yl:
                year, cur = yl.group(1), None
                continue
            m = tag_re.match(line)
            ks, text = targets(line, p["key"])
            if year and date_re.match(text) and not re.match(r"^\s*\d{4}", text):
                text = year + "." + text.lstrip()  # 화면에서 년도를 알 수 있게 (예: 2027.1/1(금) …)
            if date_re.match(text) or cur is None:
                cur = (ks, [text])
                for k in ks:
                    sched[k].append(cur[1])
            elif m:  # 날짜 없이 표시만 붙은 줄: 그 페이지들로 따로 (위 일정 바로 뒤에 붙여요)
                for k in ks:
                    if cur[1] in sched[k]:
                        sched[k][sched[k].index(cur[1])] = cur[1] + [text]
                    else:
                        sched[k].append([text])
            else:  # 날짜 없는 줄은 바로 위 날짜 일정에 붙어 다님 (정렬해도 같이, 표시도 위 줄을 따라감)
                cur[1].append(text)
        topic = []
        for line in p["extras"]["memo"] + [""]:
            if line.strip():
                topic.append(line)
                continue
            if topic:
                ks, first = targets(topic[0], p["key"])
                body = [first] + topic[1:]
                for k in ks:
                    if body not in memo[k]:
                        memo[k].append(body)
                topic = []
    now = datetime.now(KST)

    def date_key(line):
        m = re.match(r"^\s*(?:(\d{4})\s*[/.년-]\s*)?(\d{1,2})\s*[/.월]\s*(\d{1,2})", line)
        if not m:
            return (1, 0, 0)
        mon, day = int(m.group(2)), int(m.group(3))
        y = now.year - 1 if mon - now.month > 6 else (now.year + 1 if now.month - mon > 6 else now.year)
        if m.group(1):
            y = int(m.group(1))
        return (0, y * 10000 + mon * 100 + day, 0)
    for p in pages:
        groups, seen = [], set()
        for g in sched[p["key"]]:
            if tuple(g) not in seen:  # 같은 일정을 두 번 적어도 한 번만
                seen.add(tuple(g))
                groups.append(g)
        groups.sort(key=lambda g: date_key(g[0]))
        p["extras"]["schedule"] = [l for g in groups for l in g]
        out = []
        for i, body in enumerate(memo[p["key"]]):
            out += ([""] if i else []) + body
        p["extras"]["memo"] = out
    return pages


def channel_info(path):
    STATS["info_all"] += 1
    page = get(yt_url(path))
    if not page:
        return {}
    STATS["info_ok"] += 1
    return {"autoName": meta(page, "og:title"),
            "avatar": re.sub(r"=s\d+[^/]*$", "=s240-c-k-c0x00ffffff-no-rj", meta(page, "og:image"))}


DIAG = []
STATS = {"info_ok": 0, "info_all": 0, "live_ok": 0, "live_all": 0, "on": 0, "bot": 0, "other": 0, "notab": 0}
LIVE_MARKS = ('"style":"LIVE"', "BADGE_STYLE_TYPE_LIVE_NOW", "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE", '"iconType":"LIVE"')


def streams_title(page, vid):
    """라이브 탭 화면에 같이 적혀 있는 방송 제목 (영상 페이지·oEmbed를 못 읽을 때 쓰는 보조, 실패하면 "")"""
    try:
        pats = (r'"title":\{"content":"((?:[^"\\]|\\.)*)"',
                r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"',
                r'"title":\{"simpleText":"((?:[^"\\]|\\.)*)"')
        for mk in re.finditer(re.escape('"%s"' % vid), page):
            win = page[mk.end():mk.end() + 8000]
            best = None
            for p in pats:
                m = re.search(p, win)
                if m and (best is None or m.start() < best.start()):
                    best = m
            if best:
                t = json.loads('"%s"' % best.group(1)).strip()
                if t:
                    return t
    except Exception:
        pass
    return ""


def live_candidates(page):
    """채널의 '라이브' 탭에서 LIVE 배지가 붙은 영상 ID들 (예정·다시보기에는 이 배지가 없음)"""
    found = []
    # 새 화면 형식: 영상 칸(lockupViewModel) 하나 안에 LIVE 배지와 영상 ID("contentId")가 같이 있음.
    # 칸 밖에 있는 LIVE 표시(예: 채널 프사의 라이브 링, 다른 채널 방송에 같이 나올 때)는
    # 아래 칸의 끝난 방송을 잘못 잡을 수 있어서, 같은 칸 안에 있을 때만 인정해요.
    for ch in page.split('"lockupViewModel":{')[1:]:
        if "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE" not in ch:
            continue
        m = re.search(r'"contentId":"([\w-]{11})"', ch)
        if m and m.group(1) not in found:
            found.append(m.group(1))
    # 예전 화면 형식: "videoId"가 먼저 나오고, 그 뒤에 LIVE 표시가 나옴
    for mk in re.finditer(r'"style":"LIVE"|BADGE_STYLE_TYPE_LIVE_NOW', page):
        ids = re.findall(r'"videoId":"([\w-]{11})"', page[max(0, mk.start() - 20000):mk.start()])
        if ids and ids[-1] not in found:
            found.append(ids[-1])
    return found[:3]


def loose_candidates(page):
    """예전 방식: LIVE 배지 다음에 나오는 첫 영상 ID (칸 구분 없이). 영상 페이지가 '지금 방송 중'이라고 할 때만 인정해요."""
    found = []
    for mk in re.finditer("THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE", page):
        m = re.compile(r'"contentId":"([\w-]{11})"').search(page, mk.end())
        if m and m.group(1) not in found:
            found.append(m.group(1))
    return found[:3]


def selected_tab_url(page):
    """지금 화면에 선택된 탭의 주소 (예: /@이름/streams). 라이브 탭이 없으면 홈 탭이 선택돼 있어요."""
    for mk in re.finditer(r'"tabRenderer":\{', page):
        seg = page[mk.end():mk.end() + 2500]
        nxt = seg.find('"tabRenderer"')
        if nxt != -1:
            seg = seg[:nxt]
        if '"selected":true' in seg:
            m = re.search(r'"url":"([^"]+)"', seg)
            return m.group(1) if m else ""
    return ""


def in_post(page, vid):
    """영상이 게시글(커뮤니티 글) 안에 붙어 있는 것인지"""
    for m in re.finditer(re.escape('"' + vid + '"'), page):
        before = page[max(0, m.start() - 6000):m.start()]
        if re.search(r'backstagePost|"postRenderer"|sharedPostRenderer|"backstageAttachment"', before):
            return True
    return False


def own_channel_id(page):
    m = (re.search(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})', page)
         or re.search(r'"externalId":"(UC[\w-]{22})"', page)
         or re.search(r'<meta itemprop="identifier" content="(UC[\w-]{22})"', page))
    return m.group(1) if m else ""


def video_author(vid):
    """oEmbed로 영상 올린 채널 이름 (실패하면 "")"""
    page = get("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote("https://www.youtube.com/watch?v=" + vid, safe=""))
    try:
        return json.loads(page).get("author_name", "") if page else ""
    except Exception:
        return ""


WATCH_TITLES = {}  # 라이브 확인 때 읽은 영상 페이지의 제목 (방제)
WATCH_ENDED = {}
WATCH_OWNER = {}  # 영상을 올린 채널 ID (방송 기록용)
WATCH_TIMES = {}  # 영상 페이지의 실제 방송 시작·종료 시각 (방송 기록용)
WATCH_LIVE = {}  # 영상 페이지가 '지금 방송 중'이라고 분명히 말한 영상  # 영상 페이지가 끝난/예정 방송이라고 한 영상 (라이브 탭 LIVE 표시가 늦게 지워질 때 거르기)


def watch_times(seg):
    """liveBroadcastDetails 안의 startTimestamp·endTimestamp → (시작, 종료) datetime (없으면 None)"""
    def ts(k):
        m = re.search(r'"%s":"([^"]+)"' % k, seg)
        try:
            return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).astimezone(KST) if m else None
        except Exception:
            return None
    return ts("startTimestamp"), ts("endTimestamp")


def watch_title(page):
    t = _watch_title(page).strip()
    # 동의·로봇 확인 화면 같은 엉뚱한 제목은 버림
    if not t or t.lower() in ("youtube", "-") or re.match(r"(?i)before you continue|계속하기 전에", t):
        return ""
    return t


def _watch_title(page):
    m = (re.search(r'<meta name="title" content="([^"]*)"', page)
         or re.search(r'<meta property="og:title" content="([^"]*)"', page))
    if m:
        return html.unescape(m.group(1))
    m = re.search(r"<title>(.*?)</title>", page, re.S)
    return html.unescape(re.sub(r"\s*-\s*YouTube\s*$", "", m.group(1))).strip() if m else ""


def video_title(vid):
    """방송 제목. 라이브 확인 때 읽은 영상 페이지 → oEmbed → 영상 페이지 다시 읽기 순 (실패하면 "")
    (방송에서 '외부 사이트 퍼가기'를 막아 두면 oEmbed가 401로 거절해서, 영상 페이지 제목을 먼저 써요)"""
    if WATCH_TITLES.get(vid):
        return WATCH_TITLES[vid]
    page = get("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote("https://www.youtube.com/watch?v=" + vid, safe=""), timeout=10)
    try:
        t = (json.loads(page).get("title", "") if page else "") or ""
    except Exception:
        t = ""
    if not t:
        page = get("https://www.youtube.com/watch?v=" + vid, timeout=10)
        t = watch_title(page) if page else ""
    return t


def video_owner(vid):
    """영상을 올린(방송하는) 채널 ID. 실패하면 None"""
    page = get("https://www.youtube.com/watch?v=" + vid)
    if not page:
        return None
    try:
        WATCH_TITLES[vid] = watch_title(page)  # 방제도 같이 기억 (따로 요청하지 않게)
    except Exception:
        pass
    try:  # 영상 페이지가 '지금 방송 중 아님'이라고 분명히 말하는지 (끝난 방송·예정 방송)
        m = re.search(r'"liveBroadcastDetails":\{([^{}]*)\}', page)
        if m:
            seg = m.group(1)
            WATCH_TIMES[vid] = watch_times(seg)  # 방송 기록용 실제 시작·종료 시각
            WATCH_ENDED[vid] = ('"isLiveNow":false' in seg) or ('"endTimestamp"' in seg)
            WATCH_LIVE[vid] = ('"isLiveNow":true' in seg) and ('"endTimestamp"' not in seg)
        elif '"isUpcoming":true' in page:
            WATCH_ENDED[vid] = True
    except Exception:
        pass
    m = (re.search(r'<meta itemprop="channelId" content="(UC[\w-]{22})"', page)
         or re.search(r'"videoDetails":\{"videoId":"%s".{0,3000}?"channelId":"(UC[\w-]{22})"' % re.escape(vid), page, re.S)
         or re.search(r'"externalChannelId":"(UC[\w-]{22})"', page))
    if m:
        WATCH_OWNER[vid] = m.group(1)
    return m.group(1) if m else None


def live_video(path):
    """방송 중이면 영상 ID, 아니면 "", 확인 실패면 None.
    다른 채널의 방송(합방·협업으로 라이브 탭에 같이 뜨는 것)은 제외해요."""
    STATS["live_all"] += 1
    base = yt_url(path)
    page = get(base + "/streams")
    if page is None:
        return None
    STATS["live_ok"] += 1
    if "confirm you" in page and "not a bot" in page:
        STATS["bot"] += 1
        return None
    own = own_channel_id(page)
    # 라이브 탭이 없는 채널은 이 주소에서 홈 화면을 보여 줘요. 홈의 게시글에 붙은 남의 방송을 잡지 않도록 확인.
    tab = selected_tab_url(page)
    if tab:
        has_tab = tab.endswith("/streams")
    else:  # 선택된 탭을 못 읽으면 예전 방식으로 (게시글 속 영상은 아래에서 따로 걸러요)
        has_tab = bool(re.search(r'"url":"/[^"]*/streams"', page))
    cands = [c for c in live_candidates(page) if not in_post(page, c)] if has_tab else []
    if not has_tab:
        STATS["notab"] += 1
    how = "라이브 탭"
    proof = False  # True면 영상 페이지가 '지금 방송 중'이라고 해야만 인정
    if not cands and has_tab:  # 칸 구분이 안 되는 화면이면 예전 방식으로 찾되, 영상 페이지로 꼭 확인
        cands = [c for c in loose_candidates(page) if not in_post(page, c)]
        proof = bool(cands)
    if not cands:  # 보조: /live 주소가 '지금 방송 중'인 화면으로 바로 연결되는지
        lp = get(base + "/live") or ""
        m = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', lp)
        # 이 영상 자체의 방송 정보(liveBroadcastDetails)로 판단해요.
        # 페이지 어딘가(추천 영상 등)에 있는 다른 방송의 "isLiveNow":true 때문에 끝난 방송을 잡지 않도록.
        lb = re.search(r'"liveBroadcastDetails":\{([^{}]*)\}', lp)
        if lb:
            live_now = '"isLiveNow":true' in lb.group(1) and '"endTimestamp"' not in lb.group(1)
        else:
            live_now = '"isLiveNow":true' in lp and '"isUpcoming":true' not in lp
        if m and live_now:
            cands, how = [m.group(1)], "/live"
        elif m and lb:
            WATCH_ENDED[m.group(1)] = True
    vid, other, notes = "", 0, []
    own_name = meta(page, "og:title")
    for c in cands:
        same = None
        owner = video_owner(c)
        if owner and own:  # 1순위: 채널 ID로 비교
            same, by = owner == own, "ID"
        else:              # 2순위: 채널 이름으로 비교 (유튜브 공식 oEmbed)
            author = video_author(c)
            if author and own_name:
                same, by = author == own_name, "이름"
            else:
                by = "-"
        notes.append("소유확인(%s):%s" % (by, {True: "같음", False: "다름", None: "모름"}[same]))
        notes.append("영상페이지:" + ("끝남" if WATCH_ENDED.get(c) else "방송중" if WATCH_LIVE.get(c) else "정보없음"))
        if same is False:
            other += 1
            STATS["other"] += 1
            continue
        if same is None and not (has_tab and how == "라이브 탭"):
            continue  # 끝내 모르면 본인 라이브 탭에서 찾은 경우만 인정
        if proof and not WATCH_LIVE.get(c):
            notes.append("영상페이지:방송중확인안됨")
            continue
        if WATCH_ENDED.get(c):  # 라이브 탭에 LIVE가 남아 있어도 영상 페이지가 '끝남/예정'이라고 하면 방송 중 아님
            notes.append("영상페이지:끝남")
            continue
        vid = c
        break
    notes.insert(0, "선택된탭:" + (tab.rsplit("/", 1)[-1] or "모름") + " 라이브탭:" + ("있음" if has_tab else "없음") + " 찾은경로:" + (how if cands else "-") + " 채널ID:" + ("있음" if own else "없음"))
    DIAG.append((path, how if vid else "", notes if cands else [], other))
    if vid:
        STATS["on"] += 1
        if not WATCH_TITLES.get(vid):  # 영상 페이지에서 방제를 못 읽었으면 라이브 탭 화면에서
            try:
                WATCH_TITLES[vid] = streams_title(page, vid) or (watch_title(lp) if how == "/live" else "")
            except Exception:
                pass
        return vid
    return ""


SOOP_RE = re.compile(r"(?:sooplive\.(?:co\.kr|com)/station/|ch\.sooplive\.(?:co\.kr|com)/|play\.sooplive\.(?:co\.kr|com)/"
                     r"|bj\.afreecatv\.com/|play\.afreecatv\.com/|afreecatv\.com/station/)([A-Za-z0-9_]+)", re.I)
SOOP_STATS = {"all": 0, "ok": 0, "on": 0}
SOOP_TITLES = {}  # 숲 방제 (방송 중일 때)


def post_json(url, form):
    try:
        data = urllib.parse.urlencode(form).encode()
        req = urllib.request.Request(url, data=data, headers={"User-Agent": HEADERS["User-Agent"],
                                                              "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def soop_live(bid):
    """숲(SOOP) 방송 중이면 방송 주소, 아니면 "", 확인 실패면 None"""
    SOOP_STATS["all"] += 1
    for host in ("live.sooplive.com", "live.sooplive.co.kr"):
        j = post_json("https://%s/afreeca/player_live_api.php?bjid=%s" % (host, bid),
                      {"bid": bid, "type": "live", "player_type": "html5"})
        ch = (j or {}).get("CHANNEL") if isinstance(j, dict) else None
        if isinstance(ch, dict) and "RESULT" in ch:
            res = str(ch.get("RESULT"))
            if res == "1":
                SOOP_STATS["ok"] += 1
                SOOP_STATS["on"] += 1
                SOOP_TITLES[bid] = str(ch.get("TITLE") or "")
                return "https://play.sooplive.co.kr/%s/%s" % (bid, ch.get("BNO", "")) if ch.get("BNO") else "https://play.sooplive.co.kr/" + bid
            if res == "0":
                SOOP_STATS["ok"] += 1
                return ""
            adult = (res == "-6")  # 19금 방송: 로그인해야 볼 수 있다는 뜻 = 방송 중
            break  # 그 밖의 값(19금·비번방 등)은 아래 방송국 정보로 다시 확인
    else:
        adult = False
    page = get("https://chapi.sooplive.co.kr/api/%s/station" % bid)  # 보조 확인
    if page:
        try:
            j = json.loads(page)
            SOOP_STATS["ok"] += 1
            if j.get("broad"):
                SOOP_STATS["on"] += 1
                SOOP_TITLES[bid] = str((j["broad"] or {}).get("broad_title") or "")
                no = j["broad"].get("broad_no", "")
                return "https://play.sooplive.co.kr/%s/%s" % (bid, no) if no else "https://play.sooplive.co.kr/" + bid
            if not adult:
                return ""
        except Exception:
            pass
    if adult:  # 방송국 정보에 방송이 안 보여도 19금 결과면 방송 중으로
        if not page:
            SOOP_STATS["ok"] += 1
        SOOP_STATS["on"] += 1
        SOOP_TITLES.setdefault(bid, "")
        return "https://play.sooplive.co.kr/" + bid
    return None


# ───────────── 소식(유튜브 커뮤니티 글 · 숲 방송국 글) ─────────────
POST_DAYS = 3                 # 최근 며칠 글까지 보여줄지
POST_EVERY = 9 * 60           # 소식은 약 10분마다 (실행 간격이 4~5분이라 9분이 지났으면 새로 가져옴)
POST_STATS = {"yt_all": 0, "yt_ok": 0, "yt_posts": 0, "soop_all": 0, "soop_ok": 0, "soop_posts": 0}
POST_DIAG = []                # 숲 응답 모양 진단용 (항목 이름만, 내용은 출력하지 않음)
KST = timezone(timedelta(hours=9))


def runs_text(d):
    if not isinstance(d, dict):
        return ""
    if "simpleText" in d:
        return d["simpleText"]
    return "".join(r.get("text", "") for r in d.get("runs", []) if isinstance(r, dict))


def find_all(o, key, skip=()):
    """o 안에서 key 항목을 문서 순서대로 모두 찾기 (skip 안쪽은 들어가지 않음)"""
    if isinstance(o, dict):
        for k, v in o.items():
            if k in skip:
                continue
            if k == key:
                yield v
            else:
                yield from find_all(v, key, skip)
    elif isinstance(o, list):
        for v in o:
            yield from find_all(v, key, skip)


def first(o, key):
    return next(find_all(o, key), None)


def initial_data(page):
    m = re.search(r'(?:var ytInitialData|window\["ytInitialData"\])\s*=\s*', page)
    if not m:
        return None
    try:
        return json.JSONDecoder().raw_decode(page, m.end())[0]
    except Exception:
        return None


AGE_UNITS = {"초": 1, "분": 60, "시간": 3600, "일": 86400, "주": 604800, "개월": 2592000, "년": 31536000,
             "second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2592000, "year": 31536000}


def age_seconds(text):
    """'3일 전', '1시간 전(수정됨)', '2 days ago' → 초. 못 읽으면 None"""
    m = re.search(r"(\d+)\s*(초|분|시간|일|주|개월|년|second|minute|hour|day|week|month|year)", text or "")
    return int(m.group(1)) * AGE_UNITS[m.group(2)] if m else None


def img_url(thumbs):
    if not thumbs:
        return ""
    u = thumbs[-1].get("url", "")
    return "https:" + u if u.startswith("//") else u


def yt_posts(path):
    """채널 '게시물' 탭의 최근 글. 확인 실패면 None"""
    POST_STATS["yt_all"] += 1
    page = get(yt_url(path) + "/posts", timeout=10)
    if not page or ("confirm you" in page and "not a bot" in page):
        return None
    data = initial_data(page)
    if data is None:
        return None
    POST_STATS["yt_ok"] += 1
    now = datetime.now(timezone.utc)
    out = []
    # 다른 채널 글을 공유한 것(sharedPostRenderer)은 원래 글이 남의 것이라 건너뜀
    for p in find_all(data, "backstagePostRenderer", skip=("sharedPostRenderer",)):
        pid = p.get("postId")
        age = age_seconds(runs_text(p.get("publishedTimeText")))
        if not pid or age is None or age > POST_DAYS * 86400:
            continue
        post = {"id": "yt:" + pid, "src": "yt", "url": "https://www.youtube.com/post/" + pid,
                "ts": (now - timedelta(seconds=age)).isoformat(timespec="seconds"), "est": age >= 3600,
                "title": "", "text": runs_text(p.get("contentText")), "imgs": [], "poll": [], "video": None,
                "like": runs_text(p.get("voteCount")), "cmt": ""}
        reply = first(p.get("actionButtons", {}), "replyButton")
        if reply:
            post["cmt"] = runs_text(first(reply, "text") or {})
        att = p.get("backstageAttachment") or {}
        for im in find_all(att, "backstageImageRenderer"):
            u = img_url((im.get("image") or {}).get("thumbnails"))
            if u:
                post["imgs"].append(u)
        poll = att.get("pollRenderer")
        if poll:
            for c in poll.get("choices", []):
                post["poll"].append([runs_text(c.get("text")), runs_text(c.get("votePercentage"))])
        vr = att.get("videoRenderer")
        if vr and vr.get("videoId"):
            post["video"] = {"id": vr["videoId"], "title": runs_text(vr.get("title")),
                             "thumb": img_url((vr.get("thumbnail") or {}).get("thumbnails"))}
        out.append(post)
    POST_STATS["yt_posts"] += len(out)
    return out


def strip_html(s):
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", s or "")
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def pick(d, *keys):
    """d에서 여러 후보 이름 중 처음 있는 값 (숲 응답 모양이 바뀌어도 버티도록)"""
    for k in keys:
        v = d.get(k) if isinstance(d, dict) else None
        if v not in (None, "", []):
            return v
    return None


SOOP_API = "https://chapi.sooplive.co.kr/api/"
SOOP_HEADERS = {"User-Agent": HEADERS["User-Agent"], "Accept": "application/json, text/plain, */*",
                "Accept-Language": "ko-KR,ko;q=0.9", "Referer": "https://www.sooplive.com/", "Origin": "https://www.sooplive.com"}


def soop_json(url):
    try:
        req = urllib.request.Request(url, headers=SOOP_HEADERS)
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def abs_url(u):
    if not isinstance(u, str) or not u:
        return ""
    return "https:" + u if u.startswith("//") else (u if u.startswith("http") else "")


def _img_key(u):
    """같은 사진 비교용: 주소 앞(stimg.sooplive.co.kr / .com 등)을 빼고 NORMAL_BBS/... 부분만"""
    m = re.search(r"NORMAL_BBS/[^?#\"']+", u or "")
    return m.group(0) if m else (u or "").split("?")[0].split("//", 1)[-1]


def soop_imgs(item):
    out = []
    for ph in item.get("photos") or []:
        u = abs_url(pick(ph, "url", "image", "thumbnail", "file_url")) if isinstance(ph, dict) else abs_url(ph)
        if u:
            out.append(u)
    # 본문 속 그림 (이모티콘은 제외). 글에 보이는 순서는 이쪽이 정답이에요
    body = (item.get("content") or {}).get("content", "") if isinstance(item.get("content"), dict) else ""
    body_imgs = []
    for tag in re.findall(r"<img\b[^>]*>", body or "", re.I):
        if re.search(r"emtn|ogq_item|data-emoji", tag):
            continue
        m = re.search(r"""\bsrc\s*=\s*["']([^"']+)["']""", tag)
        if m and abs_url(m.group(1)):
            body_imgs.append(abs_url(m.group(1)))
    if not out:  # 사진 칸이 비어 있으면 본문 속 그림 그대로
        return body_imgs
    # photos 칸은 '올린 순서'라서, 작성자가 본문에서 사진 위치를 옮기면 숲 화면과 순서가 달라져요.
    # → 본문에 나오는 순서대로 다시 줄 세움 (본문에 없는 사진은 원래 순서대로 맨 뒤에)
    pos = {}
    for i, u in enumerate(body_imgs):
        pos.setdefault(_img_key(u), i)
    return sorted(out, key=lambda u: pos.get(_img_key(u), len(pos)))  # sorted는 같은 값끼리 원래 순서 유지


def soop_posts(bid):
    """숲 방송국 글. 방송국 정보에서 게시판 목록을 받고, 공개 게시판마다 최근 글을 가져옴. 확인 실패면 None"""
    POST_STATS["soop_all"] += 1
    st = soop_json(SOOP_API + bid + "/station")
    if not isinstance(st, dict) or not isinstance(st.get("station"), dict):
        return None
    # display_type 104 = 일반 게시판, auth_no 101 = 누구나 읽기 가능 (애청자 전용 게시판은 로그인 없이 못 읽음)
    boards = [m.get("bbs_no") for m in st["station"].get("menus") or []
              if isinstance(m, dict) and m.get("display_type") == 104 and m.get("auth_no") == 101 and m.get("bbs_no")][:10]
    if not boards and len(POST_DIAG) < 1:
        POST_DIAG.append(["게시판 목록 없음"] + sorted(st["station"].keys()))
    cut = datetime.now(timezone.utc) - timedelta(days=POST_DAYS)
    out, seen, read_any = [], set(), False
    for bbs in boards:
        if time.time() >= POST_DEADLINE[0]:  # 시간 다 쓰면 남은 게시판은 건너뜀
            break
        j = soop_json(SOOP_API + "%s/board/%s?page=1&per_page=10&field=title&orderby=reg_date" % (bid, bbs))
        if not isinstance(j, dict) or not isinstance(j.get("data"), list):
            continue
        read_any = True
        for it in j["data"]:
            if not isinstance(it, dict):
                continue
            no, reg = it.get("title_no"), it.get("reg_date")
            if not no or no in seen or not isinstance(reg, str):
                continue
            if str(it.get("user_id", bid)).lower() != bid.lower():  # 시청자가 쓴 글은 제외
                continue
            try:
                ts = datetime.strptime(reg[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
            except ValueError:
                continue
            if ts < cut:
                continue
            seen.add(no)
            cnt = it.get("count") if isinstance(it.get("count"), dict) else {}
            c = it.get("content") if isinstance(it.get("content"), dict) else {}
            text = strip_html(c.get("content") or "") or strip_html(c.get("summary") or c.get("text_content") or "")
            out.append({"id": "soop:%s" % no, "src": "soop", "url": "https://www.sooplive.com/station/%s/post/%s" % (bid, no),
                        "ts": ts.astimezone(timezone.utc).isoformat(timespec="seconds"), "est": False,
                        "title": strip_html(str(it.get("title_name") or "")), "text": text,
                        "imgs": soop_imgs(it), "poll": [], "video": None,
                        "like": str(cnt.get("like_cnt") or ""), "cmt": str(cnt.get("comment_cnt") or "")})
    if boards and not read_any:
        return None
    POST_STATS["soop_ok"] += 1
    POST_STATS["soop_posts"] += len(out)
    return out


# ── 멤버 사진 ──────────────────────────────
# 목록의 "멤버 사진" 줄 아래: 멤버 이름(직함 빼고) + 숲 공개 게시글 주소. 그 게시글의 사진 최대 30장을
# 엠비크루 멤버 카드의 사진 아이콘으로 보여 줘요. 게시글은 소식과 같이 약 10분마다 다시 확인해요 (주소를 바꾸면 바로).
# 사진을 못 읽었으면 30분 뒤에 다시 시도해요 (숲에 요청이 몰리지 않게).
PIC_EVERY = 9 * 60
PIC_RETRY = 30 * 60
PIC_POST_RE = re.compile(r"(?:sooplive\.(?:co\.kr|com)/station/|afreecatv\.com/station/|bj\.afreecatv\.com/)([A-Za-z0-9_]+)/post/(\d+)", re.I)
PIC_STATS = {"all": 0, "read": 0, "ok": 0, "imgs": 0, "late": 0}
PIC_BUDGET = 60   # 멤버 사진 읽기에 쓰는 시간은 실행마다 최대 약 1분 (라이브 확인 이어달리기가 밀리지 않게)
_PIC_CACHE = {}   # 같은 방송국의 게시판 목록은 한 번 실행에 한 번만 읽기 (여러 멤버 게시글이 한 방송국에 있을 때)


def _soop_cached(url):
    if url not in _PIC_CACHE:
        _PIC_CACHE[url] = soop_json(url)
    return _PIC_CACHE[url]


def name_key(s):
    """카드 이름 앞의 [대표]·(신입) 같은 직함과 띄어쓰기를 빼고 비교용 이름으로 (화면 쪽 nameKey와 같은 규칙)"""
    s = (s or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"^(\[[^\]]*\]|\([^)]*\)|【[^】]*】)\s*", "", s)
    return re.sub(r"\s+", "", s)


SEC_HEADS = {  # 목록 맨 아래의 따로 쓰는 칸: 시작 줄 → 칸 이름 ('# ════ 멤버 사진 (…) ════' 같은 제목 줄도 돼요)
    "pics": re.compile(r"^멤버\s*사진(\s*[:：(].*)?$"),
    "vod": re.compile(r"^다시\s*보기(\s*[:：(].*)?$"),
    "links": re.compile(r"^링크(\s*[:：(].*)?$"),  # 마범대 화면 '링크' 버튼에 나오는 즐겨찾기 (다시보기 모음 Gist에 적어요)
}


def take_sections(text):
    """목록에서 '멤버 사진'·'다시보기' 칸을 떼어 냄 (멤버 카드로 잘못 읽히지 않게).
    칸은 시작 줄부터 다음 칸 시작 줄, '페이지 ○○' 줄, 또는 끝까지. 반환: (나머지 목록, {칸 이름: [줄들]})"""
    keep, secs, cur = [], {"pics": [], "vod": [], "links": []}, None
    for raw in text.splitlines():
        st = raw.strip()
        head = re.sub(r"^[#\s═=─\-]+|[\s═=─\-]+$", "", st)  # 띄어쓰기·'#'·'═'·':'는 달라도 돼요
        hit = next((k for k, rx in SEC_HEADS.items() if rx.match(head)), None)
        if hit:
            cur = hit
            continue
        if cur and re.match(r"^\s*페이지\s+\S", raw):
            cur = None
        (secs[cur] if cur else keep).append(raw)
    return "\n".join(keep), secs


def parse_pics(sec):
    """멤버 사진 칸: 이름 + 숲 게시글 주소 → [(이름, 게시글 주소, 적은 그대로의 주소), ...]"""
    out, name = [], ""
    for raw in sec:
        st = raw.strip()
        if not st:
            name = ""
            continue
        if st.startswith("#"):
            continue
        m = PIC_POST_RE.search(st)
        if m:
            label = st[:st.find(m.group(0))].replace("https://", "").replace("http://", "").replace("www.", "").strip()
            nm = name or label  # "이름 주소" 한 줄로 써도 돼요
            raw_url = st[st.find(m.group(0)):].split()[0]  # 적은 그대로 (끝에 #1, #2를 바꿔 붙이면 바로 다시 읽어요)
            if nm:
                out.append((nm, "https://www.sooplive.com/station/%s/post/%s" % (m.group(1), m.group(2)), raw_url))
        elif not name:
            name = st
    return out


def take_pics(text):  # (이전 이름 그대로 남겨 둠)
    rest, secs = take_sections(text)
    return rest, parse_pics(secs["pics"])


# ── 링크 (마범대 화면의 즐겨찾기) ──────────────────────────────
# 다시보기 모음 Gist(링크모음.txt)에 '링크' 줄을 쓰고 그 아래에 적어요. 적은 순서 그대로 나와요.
#   Elo 티어표 https://eloboard.com/tiers      ← 한 줄로 써도 되고
#   대학 현황판                                 ← 제목 줄 다음 줄에 주소를 써도 돼요
#   https://www.fmkorea.com/9060359921
LINK_RE = re.compile(r"https?://\S+", re.I)


def parse_links(sec):
    """링크 칸 → [{title, url}, ...] (적은 순서 그대로, 같은 주소는 한 번만)"""
    out, title, seen = [], "", set()
    for raw in sec:
        st = raw.strip()
        if not st or st.startswith("#"):
            if not st:
                title = ""
            continue
        m = LINK_RE.search(st)
        if not m:
            title = st  # 제목 줄 (다음 줄이 주소)
            continue
        url = m.group(0).rstrip(".,)」』")
        name = (st[:m.start()].strip(" -:：|") or title).strip()
        title = ""
        if url in seen:
            continue
        seen.add(url)
        if not name:  # 제목 없이 주소만 적으면 사이트 이름으로
            name = re.sub(r"^https?://(www\.)?", "", url, flags=re.I).split("/")[0]
        out.append({"title": name, "url": url})
    return out


# ── 크루 다시보기 (펀네이션 영상) ──────────────────────────────
# 목록 맨 아래 '다시보기' 칸에 펀네이션 영상 제목 줄과 주소 줄을 붙여 넣으면 돼요.
# 펀네이션에는 접속하지 않아요 (자동 접속을 막는 사이트라서). 제목 속 '시즌6 2화'와 '(11.23 17:00)'로 정리해요.
VOD_RE = re.compile(r"https?://(?:www\.)?funnation\.co\.kr/video/[\w-]+", re.I)


def parse_vod(sec):
    """다시보기 칸 → [{season, ep, title, full, date(YYYY-MM-DD), time, url}, ...] (적은 순서 그대로)"""
    out, title = [], ""
    now = datetime.now(KST)
    for raw in sec:
        st = raw.strip()
        if not st or st.startswith("#"):
            if not st:
                title = ""
            continue
        m = VOD_RE.search(st)
        if not m:
            title = st  # 제목 줄 (바로 아래 줄이 주소)
            continue
        full = (st[:m.start()].strip() or title).strip()
        title = ""
        if not full:
            continue
        sm = re.search(r"시즌\s*(\d+)", full)
        em = re.search(r"(\d+)\s*화", full)
        dm = re.search(r"[(（]\s*(\d{1,2})\s*[./]\s*(\d{1,2})\s*(\d{1,2}:\d{2})?\s*[)）]\s*$", full)
        short = full
        if dm:
            short = short[:dm.start()].strip()
        if em:  # "MBCREW 엠비크루 시즌6 2화 퐁당퐁당데이!" → "퐁당퐁당데이!"
            short = short[em.end():].strip() or short
        elif sm:
            short = short[sm.end():].strip() or short
        date = ""
        if dm:
            mon, day = int(dm.group(1)), int(dm.group(2))
            y = now.year - 1 if mon - now.month > 6 else (now.year + 1 if now.month - mon > 6 else now.year)
            date = "%04d-%02d-%02d" % (y, mon, day)
        out.append({"season": int(sm.group(1)) if sm else 0, "ep": int(em.group(1)) if em else 0,
                    "title": short, "full": full, "date": date, "time": (dm.group(3) or "") if dm else "",
                    "url": m.group(0)})
    return out


def _find_post(o, no, depth=0):
    """API 응답 속에서 그 게시글(사진·본문이 든 칸) 찾기"""
    if depth > 4:
        return None
    if isinstance(o, dict):
        if str(o.get("title_no", "")) == str(no) or ("photos" in o and depth <= 2):
            return o
        for v in o.values():
            r = _find_post(v, no, depth + 1)
            if r:
                return r
    elif isinstance(o, list):
        for v in o:
            r = _find_post(v, no, depth + 1)
            if r:
                return r
    return None


def soop_post_imgs(bid, no):
    """숲 공개 게시글 하나의 사진 주소 목록. 못 읽으면 None"""
    j = soop_json(SOOP_API + "%s/title/%s" % (bid, no))
    it = _find_post(j, no)
    if it:
        imgs = soop_imgs(it)
        if imgs:
            return imgs
    # 게시글 하나 읽기가 안 되면, 공개 게시판 목록에서 그 글을 찾아봐요 (게시판마다 최근 180개까지)
    st = _soop_cached(SOOP_API + bid + "/station")
    if not isinstance(st, dict) or not isinstance(st.get("station"), dict):
        return [] if it else None
    boards = [m.get("bbs_no") for m in st["station"].get("menus") or []
              if isinstance(m, dict) and m.get("auth_no") == 101 and m.get("bbs_no")][:15]
    for bbs in boards:
        for page in range(1, 4):
            if time.time() >= PIC_DEADLINE[0]:
                return None  # 시간 다 씀 → 이번엔 못 읽은 걸로 (이전 사진 유지, 다음 실행에 다시)
            lst = _soop_cached(SOOP_API + "%s/board/%s?page=%d&per_page=60&field=title&orderby=reg_date" % (bid, bbs, page))
            data = lst.get("data") if isinstance(lst, dict) else None
            if not isinstance(data, list) or not data:
                break
            for x in data:
                if isinstance(x, dict) and str(x.get("title_no", "")) == str(no):
                    return soop_imgs(x)
    return [] if it else None


PIC_DEADLINE = [0]


def member_pics(pic_list, prev):
    """멤버 사진 결과 {비교용 이름: {name, url, imgs, at}}. 확인 실패하면 이전 결과를 그대로 씀"""
    prev = prev if isinstance(prev, dict) else {}
    now = datetime.now(timezone.utc)
    PIC_DEADLINE[0] = time.time() + PIC_BUDGET
    out = {}
    for nm, url, raw_url in pic_list:
        key = name_key(nm)
        if not key or key in out:
            continue
        PIC_STATS["all"] += 1
        old = prev.get(key) if isinstance(prev.get(key), dict) else {}
        try:
            age = (now - datetime.fromisoformat(old.get("at", ""))).total_seconds()
        except Exception:
            age = 1e9
        # 주소를 바꾸거나, 주소 끝에 붙인 #숫자를 바꾸면 기다리지 않고 바로 다시 읽어요
        fresh_needed = old.get("url") != url or old.get("src", raw_url) != raw_url or age >= (PIC_EVERY if old.get("imgs") else PIC_RETRY) or os.environ.get("POSTS_FORCE")
        if not fresh_needed:
            out[key] = old
            PIC_STATS["ok"] += bool(old.get("imgs"))
            PIC_STATS["imgs"] += len(old.get("imgs") or [])
            continue
        if time.time() >= PIC_DEADLINE[0]:  # 시간 다 씀 → 이전 결과 그대로, 다음 실행에 이어서 읽어요
            PIC_STATS["late"] += 1
            out[key] = old if old else {"name": nm, "url": url, "src": raw_url, "imgs": [], "at": ""}
            PIC_STATS["ok"] += bool(out[key].get("imgs"))
            PIC_STATS["imgs"] += len(out[key].get("imgs") or [])
            continue
        m = PIC_POST_RE.search(url)
        imgs = soop_post_imgs(m.group(1), m.group(2)) if m else None
        if imgs is None:  # 못 읽음 → 같은 주소였으면 이전 사진 유지 (사진이 없으면 30분 뒤 다시 시도)
            keep = old.get("imgs") if old.get("url") == url else []
            out[key] = {"name": nm, "url": url, "src": raw_url, "imgs": keep or [], "at": now.isoformat(timespec="seconds")}
        else:
            PIC_STATS["read"] += 1
            seen, uniq = set(), []
            for u in imgs:
                if u not in seen:
                    seen.add(u)
                    uniq.append(u)
            out[key] = {"name": nm, "url": url, "src": raw_url, "imgs": uniq[:30], "at": now.isoformat(timespec="seconds")}
        PIC_STATS["ok"] += bool(out[key].get("imgs"))
        PIC_STATS["imgs"] += len(out[key].get("imgs") or [])
    return out


def member_posts(member, name, prev_posts, pg=""):
    """한 멤버의 모든 채널(유튜브 대표·서브, 숲) 글. 확인 실패한 채널은 이전 글을 그대로 씀"""
    sources = [("yt:" + p, lambda p=p: yt_posts(p)) for p in ([member["path"]] if member["path"] else []) + member["subs"]]
    for l in member["links"]:
        m = SOOP_RE.search(l["value"])
        if m and SOOP_ON["posts"]:  # '숲 소식: 끄기'면 숲 글은 가져오지 않음
            sources.append(("soop:" + m.group(1).lower(), lambda b=m.group(1): soop_posts(b)))
            break
    out = []
    for key, fetch in sources:
        got = None
        if time.time() < POST_DEADLINE[0]:  # 시간을 너무 오래 쓰면 남은 채널은 이전 글로
            try:
                got = fetch()
            except Exception:
                got = None
        if got is None:
            got = [p for p in prev_posts if p.get("k") == key]
        for p in got:
            p["k"], p["member"], p["pg"] = key, name, pg
            old = PREV_POST_TS.get(p["id"])
            if old and old[0] and p.get("est"):
                p["ts"], p["est"] = old  # 처음 봤을 때 계산한 시각을 그대로 유지 (매번 바뀌지 않게)
            out.append(p)
    return out


PREV_POST_TS = {}
POST_DEADLINE = [0]


def fresh_posts(posts):
    cut = datetime.now(timezone.utc) - timedelta(days=POST_DAYS, hours=12)
    keep = []
    for p in posts:
        try:
            if datetime.fromisoformat(p["ts"]) >= cut:
                keep.append(p)
        except Exception:
            pass
    return keep


# 펀네이션 주소: funnation.co.kr/store/아이디, funn.at/아이디, 아이디.funn.at 모두 인식
FUN_RE = re.compile(r"(?:funnation\.co\.kr|funn\.at)/store/([A-Za-z0-9_-]+)"
                    r"|(?<![\w.])funn\.at/(?!store/|api/|donate/|login|signup|_next)([A-Za-z0-9_-]+)"
                    r"|(?<![\w.-])(?!www\.)([A-Za-z0-9_-]+)\.funn\.at", re.I)
FUN_STATS = {"all": 0, "ok": 0, "on": 0}
FUN_TITLES = {}


def fun_live(slug):
    """펀네이션 방송 중이면 (방송 주소, 대표 사진), 아니면 ("", 사진), 확인 실패면 None"""
    FUN_STATS["all"] += 1
    page = get("https://www.funnation.co.kr/api/stores/%s/live/status" % slug, timeout=10)
    try:
        j = json.loads(page) if page else None
    except Exception:
        j = None
    if not isinstance(j, dict) or "isLive" not in j:
        return None
    FUN_STATS["ok"] += 1
    pic = j.get("storeLogoUrl") or ((j.get("channel") or {}).get("thumbnailUrl") if isinstance(j.get("channel"), dict) else "") or ""
    if j.get("isLive") is True:
        FUN_STATS["on"] += 1
        FUN_TITLES[slug] = str(j.get("broadcastTitle") or j.get("title") or j.get("liveTitle") or "")
        # 유튜브 방송을 펀네이션에서 같이 보여 주는 경우 주소가 /live/영상ID (방송마다 바뀜), 펀네이션 자체 방송은 /live/broadcast
        vid = j.get("videoId") or j.get("liveVideoId")
        if isinstance(vid, str) and re.fullmatch(r"[\w-]{6,20}", vid):
            return "https://www.funnation.co.kr/store/%s/live/%s" % (slug, vid), pic
        return "https://www.funnation.co.kr/store/%s/live/broadcast" % slug, pic
    return "", pic


def check(member, prev):
    old = prev.get(member["name"] or member["path"] or "", {})
    out = {"name": member["name"], "channel": "", "avatar": "", "on": False, "video": "",
           "soop": "", "fun": "", "links": member["links"], "autoName": ""}
    if member.get("alias"):
        out["alias"] = member["alias"]
    # 숲 링크가 있으면 숲 방송도 확인
    soop_id = fun_id = ""
    for l in member["links"]:
        m = SOOP_RE.search(l["value"])
        if m:
            soop_id = soop_id or m.group(1)
            if not SOOP_ON["live"]:
                break  # '숲 라이브 확인: 끄기' → 숲에 묻지 않음 (링크·사진 주소는 그대로)
            v = soop_live(m.group(1))
            if v is None and old.get("soop"):
                v = old["soop"]  # 확인 실패 시 이전 상태 유지
            if v:
                out["soop"] = v
                break
    # 펀네이션 링크가 있으면 펀네이션 방송도 확인
    fun_pic = ""
    for l in member["links"]:
        m = FUN_RE.search(l["value"])
        if m:
            fun_id = next(g for g in m.groups() if g)
            r = fun_live(fun_id)
            if r is None:
                if old.get("fun"):
                    out["fun"] = old["fun"]  # 확인 실패 시 이전 상태 유지
            else:
                out["fun"], fun_pic = r
            break
    def titles():
        # 방제: 유튜브 → 숲 → 펀네이션 순으로 방송 중인 첫 번째 것
        if out["on"] and out["video"]:
            return video_title(out["video"]) or old.get("live_title", "")
        if out["soop"]:
            if not SOOP_ON["title"]:
                return ""  # '숲 라이브 제목: 끄기'
            return SOOP_TITLES.get(soop_id, "") or old.get("live_title", "")
        if out["fun"]:
            return FUN_TITLES.get(fun_id, "") or old.get("live_title", "")
        return ""
    if not member["path"]:
        out["name"] = out["name"] or "(이름 없음)"
        if soop_id:  # 유튜브 없이 숲만 있는 멤버: 프사 누르면 숲 방송국, 사진은 숲 프로필
            out["channel"] = "https://www.sooplive.com/station/" + soop_id
            out["avatar"] = "https://stimg.sooplive.co.kr/LOGO/%s/%s/%s.jpg" % (soop_id.lower()[:2], soop_id.lower(), soop_id.lower())
        else:
            out["avatar"] = fun_pic or old.get("avatar", "")  # 유튜브가 없으면 펀네이션 대표 사진
        out["live_title"] = titles()
        return out
    info = channel_info(member["path"])
    out["channel"] = yt_url(member["path"])
    out["autoName"] = info.get("autoName") or old.get("autoName", "")
    out["avatar"] = info.get("avatar") or old.get("avatar", "")
    out["name"] = member["name"] or out["autoName"] or member["path"].lstrip("@")
    failed = []
    for path in [member["path"]] + member["subs"]:  # 대표 채널과 서브 채널 모두 확인
        v = live_video(path)
        if v:
            out["on"], out["video"], out["vpath"] = True, v, path
            break
        if v is None:
            failed.append(path)
    # 확인 실패 시 이전 상태 유지 — 단, 이전에 방송을 찾았던 그 채널을 못 읽었을 때만, 그리고 최대 3번(약 15분)까지만.
    # (서브 채널 하나가 계속 안 읽혀서 끝난 방송이 계속 ON으로 남던 문제 방지)
    if not out["on"] and failed and old.get("on") and old.get("video"):
        was = old.get("vpath")
        if (was in failed if was else len(failed) == 1 + len(member["subs"])) and old.get("held", 0) < 3:
            out["on"], out["video"] = True, old.get("video", "")
            out["vpath"], out["held"] = was, old.get("held", 0) + 1
    try:
        out["live_title"] = titles()
    except Exception:
        out["live_title"] = ""
    return out


def read_gist(url):
    m = re.search(r"gist\.github(?:usercontent)?\.com/([^/\s]+)/([0-9a-f]+)", url)
    if not m:
        print("MEMBER_LIST가 Gist 주소 모양이 아니에요.")
        return ""
    files = read_gist_files(url, "목록")  # 파일을 나눠 써도 돼요: 이름순으로 이어 붙여 읽음 (0_엠비크루 → 1_마범대 …)
    if files:
        # 파일 이름에 '퇴사'·'메모'·'보관'이 들어간 파일은 읽지 않음 (화면에 안 나오는 메모용, 예: 99_크루 퇴사 멤버)
        keep = [(n, b) for n, b in files if not re.search(r"퇴사|메모|보관", n)]
        if len(keep) < len(files):
            print("목록: 메모용 파일 %d개는 건너뜀" % (len(files) - len(keep)))
        # 파일 이름에 '졸업'이 들어간 파일 = '명예졸업' 페이지 (비밀번호를 넣어야 보임. 예: 98_크루 졸업)
        keep = [(n, ("페이지 명예졸업\n" + b) if "졸업" in n else b) for n, b in keep]
        if keep:
            return "\n\n".join(body for _, body in keep)
    raw = "https://gist.githubusercontent.com/%s/%s/raw?t=%d" % (m.group(1), m.group(2), datetime.now().timestamp())
    try:
        with urllib.request.urlopen(raw, timeout=20) as r:
            return r.read().decode("utf-8-sig")
    except Exception:
        print("Gist 목록을 읽지 못했어요. 주소가 맞는지 확인해 주세요.")
        return ""


# ── 일정 모음 Gist ──
# 목록에 "일정 모음: https://gist.github.com/…" 줄을 적으면 그 Gist의 파일을 전부 읽어 일정·메모로 씀.
# 파일마다 맨 위 '#' 설명 줄은 무시. '메모' 줄 아래는 메모, 나머지(또는 '일정' 줄 아래)는 일정.
# 파일 이름에 '2026-11'처럼 연·월이 있으면 그 파일 일정은 그 해로 봄 (오래된 보관 파일도 날짜가 안 틀어지게).
# 못 읽으면 지난번에 읽어 둔 내용(data.json의 schedSrc)을 그대로 씀 → 일정이 갑자기 비지 않음.
LINK_GIST_RE = re.compile(r"^\s*#?\s*(지난\s*일정|일정|다시\s*보기|대회)\s*모음\s*[:：]\s*(https?://\S+)\s*$")


LOCK_LINE_RE = re.compile(r"^\s*일정\s*잠금\s*[:：]\s*(\S+)")
LOCK_OFF_WORDS = ("끄기", "끔", "꺼짐", "끄", "해제", "풀기", "풀림", "열기", "열림", "공개", "off", "없음", "아니오", "x", "0")


CUP_SECS = ("일정", "투표", "맵", "룰", "진행", "주최", "출전 대학", "선수")
CUP_SEC_RE = re.compile(r"^(일정|투표|맵|룰|규칙|진행|주최|출전\s*대학|선수|규정|규정집|룰북)\s*$")
CUP_LINE_RE = re.compile(r"^(\d{1,2})\s*/\s*(\d{1,2})(?:\s*~\s*(\d{1,2})\s*/\s*(\d{1,2}))?\s+(?:(\d{1,2}):(\d{2})\s+)?(.+)$")
CUP_PLAYER_RE = re.compile(r"^(God|King|Jack|Joker|Spade|Baby|\d\s*티어|티어\s*Check|갓|킹|잭|조커|스페이드|베이비)\s+(\S+)\s+(테란|저그|프로토스|토스|랜덤|terran|zerg|protoss|random|[TZPR])$", re.I)
CUP_RACE = {"테란": "T", "terran": "T", "t": "T", "저그": "Z", "zerg": "Z", "z": "Z", "프로토스": "P", "토스": "P", "protoss": "P", "p": "P", "랜덤": "R", "random": "R", "r": "R"}
MAP_DIR = os.path.join(ROOT, "maps")
MAP_IMG_EXT = (".webp", ".png", ".jpg", ".jpeg", ".gif", ".jfif")


def parse_cup(text, start=None):
    """대회 모음 Gist 글 → {"title", "secs": [{"name", "lines"}], "events": [...], "notes": [...]}
    일정 줄: '12/21~12/24 19:00 와일드카드전 8강 @장소' (해는 '2027년' 줄로)"""
    title, cur, secs, marks = "", start, ({start: []} if start else {}), []
    today = kst_today()
    year = today.year
    events, notes = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r"^\|?\s*:?-{3,}", line):  # 마크다운 표 구분선 '| --- |'
            continue
        line = re.sub(r"^#+\s*", "", line)  # '## 맵' 같은 제목 표시
        line = line.strip("|").strip().strip("*").strip()  # '| 투표 |', '**맵**'
        if not line:
            if cur and cur != "일정" and secs[cur] and secs[cur][-1] != "":
                secs[cur].append("")  # 맵 칸에서 맵끼리 나누는 빈 줄은 살려 둠
            continue
        m = re.match(r"^(?:같이\s*표시|색\s*표시)\s*[:：]\s*(.+)$", line)
        if m:  # '같이 표시: 중만컵, 또아컵' → 전체 일정에서 이 이름이 들어간 줄도 대회 색으로
            marks += [x.strip() for x in re.split(r"[,/、·]", m.group(1)) if x.strip()]
            continue
        m = re.match(r"^대회\s*[:：]\s*(.+)$", line)
        if m and not title:
            title = m.group(1).strip()
            continue
        m = CUP_SEC_RE.match(line)
        if m:
            cur = re.sub(r"\s+", " ", m.group(1)).replace("규칙", "룰")
            cur = "규정" if cur in ("규정집", "룰북") else cur
            secs.setdefault(cur, [])
            continue
        if not cur:
            continue
        if cur == "규정":  # 규정집은 줄 그대로 모아 두고 아래에서 장·조항으로 나눔
            secs[cur].append(raw.rstrip())
            continue
        if cur == "일정":
            y = re.match(r"^(20\d{2})\s*년$", line)
            if y:
                year = int(y.group(1))
                continue
            e = CUP_LINE_RE.match(line)
            if not e:
                notes.append(line.lstrip("※*· ").strip())
                continue
            try:
                s = datetime(year, int(e.group(1)), int(e.group(2)))
                end = datetime(year, int(e.group(3)), int(e.group(4))) if e.group(3) else s
                if end < s:
                    end = datetime(year + 1, int(e.group(3)), int(e.group(4)))
            except ValueError:
                notes.append(line)
                continue
            txt, place = e.group(7).strip(), ""
            if "@" in txt:
                txt, place = [x.strip() for x in txt.split("@", 1)]
            events.append({"s": s.strftime("%Y-%m-%d"), "e": end.strftime("%Y-%m-%d"),
                           "t": ("%02d:%s" % (int(e.group(5)), e.group(6))) if e.group(5) else "",
                           "text": txt, "place": place})
            continue
        secs[cur].append(line)
    teams = []
    if "출전 대학" in secs:  # '1. 뉴캣슬 (시드권)' / 'JSA ★★' / 선수 줄 'God 김성대 저그' → 대학 칸
        rest = []
        for l in secs["출전 대학"]:
            if not l:
                continue
            h = re.match(r"^\d{1,2}\s*[.)]\s*(.+)$", l)
            if h:
                name = h.group(1)
                seed = re.search(r"\(\s*(시드[^)]*)\)", name)
                name = re.sub(r"\(\s*시드[^)]*\)", "", name)
                stars = name.count("★") + name.count("⭐")
                name = re.sub(r"[★⭐☆]", "", name).strip()
                teams.append({"name": name, "seed": seed.group(1).strip() if seed else "", "stars": stars, "members": []})
                continue
            if not teams:
                rest.append(l)
                continue
            mm = re.match(r"^(?:멤버|선수)\s*(?:[:：]\s*(.*))?$", l)
            if mm:
                l = (mm.group(1) or "").strip()
                if not l:
                    continue
            p = CUP_PLAYER_RE.match(l)
            if p:
                teams[-1]["members"].append({"tier": re.sub(r"\s+", " ", p.group(1)), "name": p.group(2),
                                             "race": CUP_RACE.get(p.group(3).lower(), "")})
            else:  # 이름만 적은 줄 (쉼표로 여러 명)
                teams[-1]["members"] += [{"tier": "", "name": x.strip(), "race": ""} for x in re.split(r"[,/、·]", l) if x.strip()]
        secs["출전 대학"] = rest
    book = parse_rulebook(secs.pop("규정", []))
    order = [n for n in CUP_SECS if n in secs] + [n for n in secs if n not in CUP_SECS]
    out = [{"name": n, "lines": [l for l in secs[n]][:200]} for n in order if n != "일정"]
    for o in out:
        while o["lines"] and o["lines"][-1] == "":
            o["lines"].pop()
    return {"title": title, "events": events, "notes": notes, "secs": out, "teams": teams, "book": book, "marks": marks}


def parse_rulebook(lines):
    """규정집 글 → {"title", "sub", "chapters": [{"no", "title", "intro", "items": [{"no", "text", "more"}]}], "notes"}
    장: '1. 대회 방식 및 일정' / 조항: '1-1. ...', '7-5-1. ...', '2-4.1명...', '11-6 ...' / 그 밖의 줄은 앞 조항에 붙음
    PDF에서 옮기며 문장 중간에 끊긴 줄은 앞 줄에 이어 붙임. '◆'·'※' 줄은 맨 아래 안내"""
    lines = [l.strip() for l in lines]
    if not any(lines):
        return None
    head, chapters, notes = [], [], []
    item = None
    ended = re.compile(r"[.!?)\]다요음함됨임」』\"']$")
    for l in lines:
        if not l:
            continue
        if l[0] in "◆※■●":
            notes.append(l.lstrip("◆※■● ").strip())
            continue
        m = re.match(r"^(\d{1,2}(?:-\d{1,2})+)\s*\.?\s*(.*)$", l)
        if m and chapters:
            item = {"no": m.group(1), "text": m.group(2).strip(), "more": []}
            chapters[-1]["items"].append(item)
            continue
        m = re.match(r"^(\d{1,2})\s*[.)]\s+(\S.*)$", l)
        if m:
            chapters.append({"no": m.group(1), "title": m.group(2).strip(), "intro": [], "items": []})
            item = None
            continue
        if item is not None:
            last = item["more"][-1] if item["more"] else item["text"]
            if last and not ended.search(last) and not l.startswith("단"):
                if item["more"]:
                    item["more"][-1] += " " + l
                else:
                    item["text"] += " " + l
            else:
                item["more"].append(l)
        elif chapters:
            chapters[-1]["intro"].append(l)
        else:
            head.append(l)
    return {"title": head[0] if head else "", "sub": " ".join(head[1:3]), "chapters": chapters[:60], "notes": notes}


def read_map_info(name):
    """저장소 maps 폴더에서 '맵이름(영문) 버전.txt'를 찾아 표로 쓸 칸과 긴 설명 칸으로 나눔. 없으면 None"""
    if not os.path.isdir(MAP_DIR):
        return None
    img, txt = "", None
    for fn in sorted(os.listdir(MAP_DIR)):
        stem = os.path.splitext(fn)[0] if fn.lower().endswith(MAP_IMG_EXT + (".txt",)) else fn
        head = re.split(r"[(\s]", stem, 1)[0]
        if head != name.split("(")[0].strip():
            continue
        if fn.lower().endswith(MAP_IMG_EXT):
            img = img or fn
        elif txt is None:
            txt = fn
    info, detail, full = [], [], ""
    if txt:
        with open(os.path.join(MAP_DIR, txt), encoding="utf-8-sig", errors="replace") as f:
            lines = f.read().splitlines()
        cur = None
        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            if not full and not line.startswith("▶"):
                full = line
                continue
            m = re.match(r"^▶\s*([^:：]+?)\s*(?:[:：]\s*(.*))?$", line)
            if m:
                k, v = m.group(1).strip(), (m.group(2) or "").strip()
                if re.search(r"(수정|변경)", k):  # 버전별 수정사항은 너무 길어서 뺌
                    cur = None
                    continue
                k = {"맵스타일": "타입", "러시거리(본진 입구↔ 입구 일꾼 이동시간)": "러시거리"}.get(k, k)
                if k.startswith("러시거리"):
                    k = "러시거리"
                if v:
                    info.append([k, v])
                cur = [k, []]
                detail.append(cur)
                continue
            if line.startswith("<") and line.endswith(">"):
                cur = None
                continue
            if cur is not None:
                cur[1].append(line.lstrip("-").strip() if line.startswith("-") else line)
        detail = [d for d in detail if d[1]]
        order = ["타입", "사이즈", "인원수", "타일셋", "러시거리", "제작자", "상대전적"]
        info.sort(key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order))
    if not img and not txt:
        return None
    if img.lower().endswith(".jfif"):  # .jfif는 사이트에 .jpg로 복사됨 (아래 copy_map_images)
        img = img[:-5] + ".jpg"
    return {"name": name, "full": full or name, "img": ("maps/" + img) if img else "", "info": info, "detail": detail}


def map_list_file():
    """저장소 maps/map.txt의 '맵 이름 : 녹아웃(KnockOut)' 줄 → ['녹아웃', ...] (없으면 빈 목록)"""
    p = os.path.join(MAP_DIR, "map.txt")
    if not os.path.isfile(p):
        return []
    names = []
    with open(p, encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            m = re.match(r"^\s*[▶*\-·]?\s*맵\s*이름\s*[:：]\s*(.+?)\s*$", raw)
            if m:
                n = re.split(r"[(\s]", m.group(1).strip(), 1)[0].strip()
                if n and n not in names:
                    names.append(n)
    return names


def copy_map_images(site):
    """maps 폴더 그림을 사이트(site/maps)로 복사"""
    if not os.path.isdir(MAP_DIR):
        return 0
    import shutil
    n = 0
    os.makedirs(os.path.join(site, "maps"), exist_ok=True)
    for fn in os.listdir(MAP_DIR):
        if fn.lower().endswith(MAP_IMG_EXT):
            out = fn[:-5] + ".jpg" if fn.lower().endswith(".jfif") else fn  # .jfif는 브라우저가 못 여는 경우가 있어 .jpg로
            shutil.copyfile(os.path.join(MAP_DIR, fn), os.path.join(site, "maps", out))
            n += 1
    return n


# ── 구글 드라이브 멤버 사진 (Apps Script 웹 앱) ─────────────────────
# 저장소 비밀 설정 MB_MEMBER_URL = Apps Script 웹 앱 주소 (…/exec). 드라이브 '엠비크루' 폴더 안 멤버 폴더별 사진 목록을 줘요.
# 폴더 이름 = 멤버 이름 (직함·띄어쓰기는 무시하고 비교). 드라이브에 폴더가 있는 멤버는 드라이브 사진을 써요.
# 순서: 이름에 '대표'가 들어간 파일(최신 먼저) → 번호 순(같은 번호는 최신 먼저) → 번호 없는 파일(최신 먼저)
# 움짤: 3MB 미만은 바로 움직이고, 3MB 이상은 멈춘 그림으로 보이다가 누르면 원본을 불러와 움직여요.
DRIVE_BIG = 3 * 1024 * 1024
DRIVE_MAX = 30  # 멤버당 최대 장수 (숲 사진과 같게)
DRIVE_THUMB = "https://drive.google.com/thumbnail?id=%s&sz=w%d"
DRIVE_ORIG = "https://lh3.googleusercontent.com/d/%s"


def drive_order(f):
    stem = re.sub(r"\s*\(\d+\)$", "", re.sub(r"\.[A-Za-z0-9]+$", "", f.get("name") or ""))  # '가을_001 (1)' → 가을_001
    try:
        ts = datetime.fromisoformat(str(f.get("time", "")).replace("Z", "+00:00")).timestamp()
    except Exception:
        ts = 0
    nums = re.findall(r"\d+", stem)
    if "대표" in stem:
        return (0, 0, -ts)
    if nums:
        return (1, int(nums[-1]), -ts)
    return (2, 0, -ts)


def drive_img(f):
    """파일 하나 → 화면용 {s: 목록에 보일 주소, o: 크게 볼 주소, p: 1이면 눌러야 움직이는 큰 움짤}"""
    fid = re.sub(r"[^\w-]", "", str(f.get("id") or ""))
    if not fid:
        return None
    gif = str(f.get("type", "")).lower() == "image/gif" or str(f.get("name", "")).lower().endswith(".gif")
    try:
        size = int(f.get("size") or 0)
    except Exception:
        size = 0
    if gif and size >= DRIVE_BIG:
        return {"s": DRIVE_THUMB % (fid, 800), "o": DRIVE_ORIG % fid, "p": 1}
    if gif:
        return {"s": DRIVE_ORIG % fid, "o": DRIVE_ORIG % fid}
    return {"s": DRIVE_THUMB % (fid, 800), "o": DRIVE_THUMB % (fid, 1600)}


def drive_pics(prev):
    """드라이브 사진 {비교용 이름: {name, src:'drive', imgs, at}}. 못 읽으면 이전 드라이브 결과 그대로, 주소가 없으면 {}"""
    url = os.environ.get("MB_MEMBER_URL", "").strip()
    prev = prev if isinstance(prev, dict) else {}
    old = {k: v for k, v in prev.items() if isinstance(v, dict) and v.get("src") == "drive"}
    if not url.startswith("https://"):
        return {}
    body = get(url, timeout=30)
    try:
        j = json.loads(body) if body else None
    except Exception:
        j = None
    if not isinstance(j, dict) or not isinstance(j.get("members"), dict):
        print("드라이브 사진: 못 읽음 → 이전 결과 %d명 그대로" % len(old))
        return old
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = {}
    for folder, files in j["members"].items():
        key = name_key(folder)
        if not key or not isinstance(files, list):
            continue
        files = [f for f in files if isinstance(f, dict) and str(f.get("type", "")).startswith("image/")]
        imgs = [x for x in (drive_img(f) for f in sorted(files, key=drive_order)) if x][:DRIVE_MAX]
        if imgs:
            out[key] = {"name": folder, "src": "drive", "imgs": imgs, "at": now}
    print("드라이브 사진: %d명, 사진 %d장" % (len(out), sum(len(v["imgs"]) for v in out.values())))
    return out


# ── 마범대 프로필 사진 (저장소 MBU/MBU_profile 폴더) ──────────────────
# 파일 이름 = 멤버 이름 (예: 구보라.gif). 마범대 페이지 멤버만, 이 사진을 프로필로 써요 (못 불러오면 원래 프사).
PROFILE_DIR = os.path.join(ROOT, "MBU", "MBU_profile")
PROFILE_EXT = (".gif", ".png", ".jpg", ".jpeg", ".webp")


def profile_files():
    """{비교용 이름: 파일 이름}"""
    if not os.path.isdir(PROFILE_DIR):
        return {}
    out = {}
    for fn in sorted(os.listdir(PROFILE_DIR)):
        if fn.lower().endswith(PROFILE_EXT) and not fn.startswith("."):
            out.setdefault(name_key(os.path.splitext(fn)[0]), fn)
    return out


def copy_profiles(site, files):
    """프로필 사진을 사이트(site/profile)로 복사. 반환: 화면 파일 버전에 섞을 표시 (파일이 바뀌면 사이트에 새로 올리게)"""
    import shutil, hashlib
    if not files:
        return ""
    os.makedirs(os.path.join(site, "profile"), exist_ok=True)
    h = hashlib.md5()
    for fn in sorted(files.values()):
        src = os.path.join(PROFILE_DIR, fn)
        shutil.copyfile(src, os.path.join(site, "profile", fn))
        h.update(("%s:%d;" % (fn, os.path.getsize(src))).encode("utf-8"))
    return h.hexdigest()[:6]


def build_cup(files):
    """대회 모음 Gist 파일들 → 화면용 대회 정보 (맵 칸의 이름마다 maps 폴더 정보 붙임)"""
    cup = {"title": "", "events": [], "notes": [], "secs": [], "teams": [], "book": None, "marks": []}
    for fname, body in files:  # 파일 이름으로 첫 칸을 정함: '0_일정' → 일정, '2_대학 및 선수' → 출전 대학
        nm = re.sub(r"\.(txt|md)$", "", re.sub(r"^\d+\s*[_.\-\s]\s*", "", fname))
        start = ("일정" if "일정" in nm else "출전 대학" if ("대학" in nm or "선수" in nm)
                 else "규정" if re.search(r"규정|룰북", nm) else None)
        one = parse_cup(body, start)
        cup["title"] = cup["title"] or one["title"]
        cup["events"] += one["events"]; cup["notes"] += one["notes"]; cup["teams"] += one["teams"]
        cup["book"] = cup["book"] or one["book"]
        cup["marks"] += [x for x in one["marks"] if x not in cup["marks"]]
        for sec in one["secs"]:
            have = [x for x in cup["secs"] if x["name"] == sec["name"]]
            if have:
                have[0]["lines"] += ([""] if have[0]["lines"] else []) + sec["lines"]
            else:
                cup["secs"].append(sec)
    cup["events"].sort(key=lambda e: (e["s"], e["t"]))
    rank = {n: i for i, n in enumerate(CUP_SECS)}
    cup["secs"].sort(key=lambda x: rank.get(x["name"], len(CUP_SECS)))
    listed = map_list_file()  # maps/map.txt에 적힌 맵이 있으면 그게 우선 (gist 맵 칸보다 먼저)
    if listed:
        cup["secs"] = [x for x in cup["secs"] if x["name"] != "맵"] + [{"name": "맵", "lines": listed}]
        rank = {n: i for i, n in enumerate(CUP_SECS)}
        cup["secs"].sort(key=lambda x: rank.get(x["name"], len(CUP_SECS)))
    if not any(x["name"] == "맵" and any(x["lines"]) for x in cup["secs"]):
        # 맵 칸이 없으면: 규정의 '맵' 장에 적힌 맵 → 그것도 없으면 저장소 maps 폴더의 그림 전부
        names = []
        for ch in ((cup.get("book") or {}).get("chapters") or []):
            if "맵" in ch["title"]:
                for it in ch["items"]:
                    for l in [it["text"]] + it["more"]:
                        names += [x.strip() for x in re.split(r"[,/、·]", l) if x.strip() and len(x.strip()) <= 12]
        names = [n for n in names if read_map_info(n)]
        if not names and os.path.isdir(MAP_DIR):
            names = sorted({os.path.splitext(f)[0] for f in os.listdir(MAP_DIR) if f.lower().endswith(MAP_IMG_EXT)})
        if names:
            cup["secs"] = [x for x in cup["secs"] if x["name"] != "맵"] + [{"name": "맵", "lines": list(dict.fromkeys(names))}]
            rank = {n: i for i, n in enumerate(CUP_SECS)}
            cup["secs"].sort(key=lambda x: rank.get(x["name"], len(CUP_SECS)))
    for sec in cup["secs"]:
        if sec["name"] == "맵":
            maps = []
            for l in sec["lines"]:
                if l and ":" not in l and "：" not in l:
                    maps.append(read_map_info(l) or {"name": l, "full": l, "img": "", "info": [], "detail": []})
            cup["maps"] = maps
    return cup if (cup["events"] or cup["teams"] or cup["book"] or any(any(x["lines"]) for x in cup["secs"])) else None


CUP_BTN_RE = re.compile(r"^\s*대회\s*버튼\s*[:：]\s*(\S+)")  # '대회 버튼: 끄기' → 마범대 화면 대회 버튼 숨김
# 숲 자동 확인 켜고 끄기 (목록에 '숲 라이브 확인: 끄기' 등. 줄이 없으면 켜짐)
SOOP_SW_RE = re.compile(r"^\s*숲\s*(라이브\s*확인|라이브\s*제목|방송\s*제목|소식|사진)\s*[:：]\s*(\S+)")
SOOP_ON = {"live": True, "title": True, "posts": True, "pics": True}


def take_link_gists(text):
    """목록에서 '일정 모음: 주소'·'다시보기 모음: 주소' 줄을 떼어 냄 (목록 어느 파일·어느 줄에 있어도 돼요).
    반환: (나머지 목록, {"sched": 주소, "past": 주소, "vod": 주소})"""
    keep, urls = [], {}
    for raw in text.splitlines():
        sw = SOOP_SW_RE.match(raw)
        if sw:  # '숲 라이브 확인: 끄기' / '숲 라이브 제목: 끄기' / '숲 소식: 끄기' / '숲 사진: 끄기'
            what = re.sub(r"\s+", "", sw.group(1))
            key = {"라이브확인": "live", "라이브제목": "title", "방송제목": "title", "소식": "posts", "사진": "pics"}[what]
            urls["soop_" + key] = "off" if sw.group(2).strip().lower() in ("끄기", "끔", "꺼짐", "끄", "off", "중지", "없음", "x", "0") else "on"
            continue
        cb = CUP_BTN_RE.match(raw)
        if cb:  # '대회 버튼: 끄기' / '켜기'
            urls["cupbtn"] = "off" if cb.group(1).strip().lower() in ("끄기", "끔", "꺼짐", "끄", "off", "숨김", "숨기기", "끝", "종료", "없음", "x", "0") else "on"
            continue
        lk = LOCK_LINE_RE.match(raw)
        if lk:  # '일정 잠금: 끄기' → 일정도 누구나 보게
            urls["lock"] = "off" if lk.group(1).strip().lower() in LOCK_OFF_WORDS else "on"
            continue
        m = LINK_GIST_RE.match(raw)
        if m:
            kind = "past" if m.group(1).startswith("지난") else {"일정": "sched", "대회": "cup"}.get(m.group(1), "vod")
            urls.setdefault(kind, m.group(2))
            continue
        keep.append(raw)
    return "\n".join(keep), urls


def read_gist_files(url, what="일정 모음"):
    """Gist의 파일 전부 → [[파일 이름, 내용], ...] (이름순). 못 읽으면 None
    1) Gist 저장소를 git으로 받기 (요청 한도 없음) → 2) GitHub API (토큰 → 토큰 없이)"""
    m = re.search(r"gist\.github(?:usercontent)?\.com/(?:[^/\s]+/)?([0-9a-f]{20,})", url)
    if not m:
        print("%s 주소가 Gist 주소 모양이 아니에요." % what)
        return None
    gid = m.group(1)
    import subprocess, tempfile
    try:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "clone", "-q", "--depth", "1", "https://gist.github.com/%s.git" % gid, tmp + "/g"],
                           check=True, timeout=40, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
            out = []
            for name in sorted(os.listdir(tmp + "/g")):
                fp = os.path.join(tmp, "g", name)
                if name.startswith(".") or not os.path.isfile(fp):
                    continue
                with open(fp, encoding="utf-8-sig", errors="replace") as f:
                    out.append([name, f.read()])
            return out
    except Exception:
        pass
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    for use_tok in ([True, False] if tok else [False]):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "MB_live"}
        if use_tok:
            headers["Authorization"] = "Bearer " + tok
        try:
            req = urllib.request.Request("https://api.github.com/gists/" + gid, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as r:
                files = json.loads(r.read().decode("utf-8")).get("files") or {}
            out = []
            for name in sorted(files):
                f = files[name] or {}
                body = f.get("content") or ""
                if f.get("truncated") and f.get("raw_url"):  # 아주 긴 파일은 원본 주소에서 따로
                    with urllib.request.urlopen(f["raw_url"], timeout=20) as r:
                        body = r.read().decode("utf-8-sig")
                out.append([name, body.lstrip("\ufeff")])
            return out
        except Exception:
            continue
    print("%s Gist를 읽지 못했어요" % what)
    return None


BDAY_UNTIL = 2030  # 생일 자동 입력: 이 해까지


def kst_today():
    return (datetime.now(timezone.utc) + timedelta(hours=9)).date()


def sched_gist_text(files):
    """일정 모음 파일들 → 목록 맨 앞에 붙일 '일정'·'메모' 칸 글
    '생일' 줄 아래에 '[마] 1/20 헤요이'처럼 적으면 해마다 그날 '🎀헤요이 생일' 일정을 자동으로 넣어요 (BDAY_UNTIL년까지)"""
    sched, memo, bdays, years = [], [], [], []
    date_re = re.compile(r"^(\s*(?:\[[^\]]{1,15}\]\s*)?)(\d{1,2}\s*[/.월]\s*\d{1,2})")
    for name, body in files:
        ym = re.search(r"(20\d{2})\s*[-._년]\s*(\d{1,2})", name)
        year = ym.group(1) if ym else ""  # 파일 이름의 해. 파일 안 '2027년' 줄이 있으면 그 아래부터 그 해 (그 파일 안에서만)
        if year and ym:
            years.append((int(year), int(ym.group(2))))
        mode = "sched"
        dated = False  # 이 파일에서 날짜 있는 줄이 나왔는지 (그 전의 날짜 없는 줄은 붙을 곳이 없어서 무시)
        for raw in (body or "").splitlines():
            st = raw.strip()
            if st == "일정":
                mode = "sched"
                continue
            if st == "메모":
                mode = "memo"
                memo.append("")
                continue
            if re.match(r"^생일(\s*목록)?$", st):
                mode = "bday"
                continue
            if mode == "memo":
                memo.append(raw.rstrip())
                continue
            if not st or st.startswith("#"):
                continue
            if mode == "bday":
                bm = re.match(r"^(\[[^\]]{1,15}\])?\s*(\d{1,2})\s*[/.월]\s*(\d{1,2})\s*일?\s+(.+)$", st)
                if bm and "창단" in bm.group(4):  # '1/13 마범대 창단일' → 이름 대신 그대로 한 줄
                    bdays.append(((bm.group(1) or "").strip(), int(bm.group(2)), int(bm.group(3)), "=" + bm.group(4).strip("★🎀 ")))
                elif bm:
                    for nm in re.split(r"[\s,，、/]+", bm.group(4)):
                        nm = nm.strip("★🎀 ")
                        if nm:
                            bdays.append(((bm.group(1) or "").strip(), int(bm.group(2)), int(bm.group(3)), nm))
                continue
            yl = re.match(r"^(20\d{2})\s*년?$", st)
            if yl:
                year = yl.group(1)
                continue
            if date_re.match(st):
                dated = True
            elif not dated:
                continue
            if year:  # 날짜 앞에 그 해를 붙임 ("[엠] 11/05(목) …" → "[엠] 2026.11/05(목) …")
                st = date_re.sub(lambda mm: mm.group(1) + year + "." + mm.group(2), st, count=1)
            sched.append(st)
    sched += birthday_lines(sched, bdays, years)
    parts = []
    if sched:
        parts.append("일정\n" + "\n".join(sched))
    if any(l.strip() for l in memo):
        parts.append("메모\n" + "\n".join(memo).strip("\n"))
    return "\n\n".join(parts)


def birthday_lines(sched, bdays, years):
    """생일 목록 → '[마] 2027.01/20(수) 🎀헤요이 생일' 줄들. 일정에 이미 그날 그 사람 생일 줄이 있으면 넣지 않음"""
    if not bdays:
        return []
    today = kst_today()
    have = set()
    lre = re.compile(r"^\s*(?:\[[^\]]{1,15}\]\s*)?(?:(20\d{2})\s*\.\s*)?(\d{1,2})\s*[/.월]\s*(\d{1,2})")
    for line in sched:
        if "생일" not in line:
            continue
        m = lre.match(line)
        if not m:
            continue
        mo, d = int(m.group(2)), int(m.group(3))
        if m.group(1):
            y = int(m.group(1))
        else:  # 해가 안 적힌 줄은 화면과 같은 규칙으로 (오늘에서 6달 안쪽)
            y = today.year
            if mo - today.month > 6:
                y -= 1
            elif today.month - mo > 6:
                y += 1
        for tag, bmo, bd, nm in bdays:
            if (bmo, bd) == (mo, d) and nm.lstrip("=") in line:
                have.add((y, mo, d, nm))
    # 자동 생일은 오늘부터만 넣음. 오늘 이전 생일은 메모에 직접 적은 것만 보임
    tdy = (today.year, today.month, today.day)
    out = []
    for y in range(today.year, BDAY_UNTIL + 1):
        for tag, mo, d, nm in bdays:
            if (y, mo, d) < tdy:
                continue
            try:
                dt = datetime(y, mo, d)
            except ValueError:  # 2/29 같은 날은 그 해에 없으면 건너뜀
                continue
            if (y, mo, d, nm) in have:
                continue
            have.add((y, mo, d, nm))
            what = nm[1:] if nm.startswith("=") else nm + " 생일"
            out.append("%s%d.%02d/%02d(%s) 🎀%s" % ((tag + " ") if tag else "", y, mo, d, "월화수목금토일"[dt.weekday()], what))
    return out


PAGES_INFO = {}       # 지금 사이트에 올라가 있는 화면 정보 (못 읽으면 비어 있음)
PAGES_EVERY = 55 * 60  # 화면이 그대로여도 이만큼 지나면 사이트에 다시 올림 (약 1시간에 한 번)


def need_deploy(code):
    """사이트(GitHub Pages)에 새로 올려야 하는지. 라이브 결과는 live-data로 따로 전달돼서 매번 올릴 필요가 없어요."""
    if os.environ.get("FORCE_DEPLOY"):
        return True, "직접 요청"
    if not PAGES_INFO:
        return True, "사이트 화면을 못 읽음"
    if PAGES_INFO.get("code") != code:
        return True, "화면 파일이 바뀜"
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(PAGES_INFO.get("updated", ""))).total_seconds()
    except Exception:
        return True, "사이트 화면 시각을 모름"
    if age >= PAGES_EVERY:
        return True, "마지막으로 올린 지 %d분" % (age // 60)
    return False, "화면 그대로, %d분 전에 올림" % (age // 60)


# ── 일정·소식 잠금 ──
# 일정·메모·소식만 비밀번호(SITE_PASSWORD)로 암호화해서 데이터의 sec 칸에 넣어요.
# 멤버 목록·라이브·멤버 사진·크루 다시보기는 그대로 공개예요.
# - 공개 스위치(SITE_OPEN=1, Actions의 Variables)를 켜면 잠그지 않고 전부 올려요.
# - 비밀번호가 없으면 일정·소식은 아예 빼고 올려요 (라이브는 계속 업데이트, 일정은 새지 않음).
# 화면(index.html)의 LOCK_SALT·LOCK_ITER와 값이 같아야 해요.
LOCK_SALT = b"mb_live/lock/v1"
LOCK_ITER = 200000
SECRET_KEYS = ("schedule", "memo", "schedSrc", "pastSrc")  # 소식(posts)은 잠그지 않아요 (누구나 봄)
_LOCK_KEY = []
SCHED_LOCK = ["on"]  # 목록의 '일정 잠금: 켜기/끄기' (줄이 없으면 켜기)


def site_open():
    return os.environ.get("SITE_OPEN", "").strip() == "1"


def lock_key():
    pw = os.environ.get("SITE_PASSWORD", "")
    if not pw:
        return None
    if not _LOCK_KEY:
        import hashlib
        _LOCK_KEY.append(hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), LOCK_SALT, LOCK_ITER, 32))
    return _LOCK_KEY[0]


def seal(data):
    """일정·메모를 잠근 결과. 비밀번호가 없거나 암호화에 실패하면 일정·메모를 뺀 공개 칸만 (locked 표시)"""
    sec = {k: data.get(k) for k in SECRET_KEYS}
    open_sub = [s for s in data.get("sub", []) if not s.get("secret")]
    sec["sub"] = [{"key": s.get("key"), "schedule": s.get("schedule", []), "memo": s.get("memo", [])} for s in open_sub]
    sec["subx"] = [s for s in data.get("sub", []) if s.get("secret")]  # 명예졸업 페이지 통째로 (비밀번호를 넣어야 보임)
    pub = {k: v for k, v in data.items() if k not in SECRET_KEYS}
    pub.update({"schedule": [], "memo": [], "locked": True})
    pub["sub"] = [dict(s, schedule=[], memo=[]) for s in open_sub]
    key = lock_key()
    if key:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            import base64
            iv = os.urandom(12)
            ct = AESGCM(key).encrypt(iv, json.dumps(sec, ensure_ascii=False).encode("utf-8"), None)
            pub["sec"] = {"iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()}
        except Exception as e:  # 암호화 도구가 없거나 실패해도 라이브는 계속 올라가게 (일정·소식만 빠짐)
            print("⚠️ 일정·소식 암호화 실패 → 이번에는 빼고 올림:", type(e).__name__)
    return pub


def seal_part(out, subx):
    """일정 잠금을 껐을 때: 명예졸업 페이지만 암호화해서 붙임 (partLock 표시). 비밀번호가 없으면 명예졸업 페이지는 빼고 올림"""
    key = lock_key() if subx else None
    if not key:
        return out
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        import base64
        iv = os.urandom(12)
        ct = AESGCM(key).encrypt(iv, json.dumps({"subx": subx}, ensure_ascii=False).encode("utf-8"), None)
        return dict(out, partLock=True, sec={"iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()})
    except Exception as e:
        print("⚠️ 명예졸업 페이지 암호화 실패 → 이번에는 빼고 올림:", type(e).__name__)
        return out


def unseal(d):
    """잠긴 칸을 풀어서 합친 결과. 못 풀면 공개 칸만 (라이브 등은 그대로 이어서 씀)"""
    if isinstance(d, dict) and d.get("partLock"):  # 일정은 공개, 명예졸업만 잠김
        out = {k: v for k, v in d.items() if k not in ("sec", "partLock")}
        key, sec = lock_key(), d.get("sec")
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            import base64
            x = json.loads(AESGCM(key).decrypt(base64.b64decode(sec["iv"]), base64.b64decode(sec["ct"]), None).decode("utf-8"))
            out["sub"] = list(out.get("sub", [])) + [s for s in x.get("subx", []) if isinstance(s, dict)]
        except Exception:
            pass
        return out
    if not (isinstance(d, dict) and d.get("locked")):
        return d
    out = {k: v for k, v in d.items() if k not in ("sec", "locked")}
    for k in SECRET_KEYS:  # 못 풀었을 때 빈 일정을 '이전 결과'로 착각하지 않게
        out.pop(k, None)
    for sp in out.get("sub", []):
        sp.pop("schedule", None), sp.pop("memo", None)
    key, sec = lock_key(), d.get("sec")
    if not (key and isinstance(sec, dict)):
        return out
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        import base64
        x = json.loads(AESGCM(key).decrypt(base64.b64decode(sec["iv"]), base64.b64decode(sec["ct"]), None).decode("utf-8"))
    except Exception:
        return out
    for k in SECRET_KEYS:
        if k in x:
            out[k] = x[k]
    subs = {s.get("key"): s for s in x.get("sub", [])}
    for sp in out.get("sub", []):
        e = subs.get(sp.get("key"))
        if e:
            sp["schedule"], sp["memo"] = e.get("schedule", []), e.get("memo", [])
    out["sub"] = list(out.get("sub", [])) + [s for s in x.get("subx", []) if isinstance(s, dict)]  # 명예졸업 페이지
    return out


def load_prev():
    """이전 실행 결과 전체. 올라가 있는 페이지와 저장소 live-data 칸 중 더 최근 것 (실패하면 {})"""
    found = []
    url = os.environ.get("PREV_DATA_URL")
    if url:
        try:
            with urllib.request.urlopen(url + "?t=%d" % datetime.now().timestamp(), timeout=15) as r:
                page = r.read().decode("utf-8")
            m = re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S)
            pd = json.loads(m.group(1))
            found.append(pd)
            if isinstance(pd, dict):  # 지금 사이트(GitHub Pages)에 올라가 있는 화면의 버전과 시각
                PAGES_INFO.update({"code": pd.get("code", ""), "updated": pd.get("updated", "")})
        except Exception:
            pass
    prev_file = os.environ.get("PREV_FILE")  # 워크플로가 저장소 live-data에서 바로 받아 둔 이전 결과 (파일 서버 지연 없음)
    if prev_file and os.path.exists(prev_file):
        try:
            with open(prev_file, encoding="utf-8") as f:
                found.append(json.load(f))
        except Exception:
            pass
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo and not (prev_file and os.path.exists(prev_file)):
        try:
            raw = "https://raw.githubusercontent.com/%s/live-data/data.json?t=%d" % (repo, datetime.now().timestamp())
            with urllib.request.urlopen(raw, timeout=15) as r:
                found.append(json.loads(r.read().decode("utf-8")))
        except Exception:
            pass
    found = [unseal(d) for d in found]  # 잠긴 일정·소식은 풀어서 (못 풀면 공개 칸만)
    found = [d for d in found if isinstance(d, dict)]
    return max(found, key=lambda d: str(d.get("updated", ""))) if found else {}


# ════════ 방송 기록 (크루 멤버 유튜브 라이브 · 유튜브가 꺼져 있고 펀네이션만 켠 방송) ════════
# 기록은 '방송 기록' 비밀 Gist에 (이번 달 파일 + 분기 파일). 영상 주소는 Gist에만 적고 사이트 데이터에는 넣지 않음.
# Gist는 BC_GIST_TOKEN(gist 쓰기 권한만 있는 토큰)으로 내 gist 중 이름에 '이번달 방송기록'이 들어간 파일이 있는 것을 찾아 씀.
BC_COUNT_FROM = "2026-12-24T02:00:00+09:00"   # 이 시각부터 켠 방송만 자동 기록으로 횟수를 셈 (그 전 횟수는 일정에 적은 월 방송 체크)
BC_GAP_MIN = 15                                 # 확인 간격이 이보다 길면 '확인 공백'으로 적고 놓친 방송을 다시 찾음
BC_CUT = timedelta(hours=2)                     # 새벽 2시 전에 켠 방송은 전날 방송
BC_STATS = {"start": 0, "end": 0, "catch": 0, "fix": 0, "how": {}, "write": "", "err": "", "backup": ""}
BC_LINE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})\([^)]*\)\s+(\d{1,2}):(\d{2})~\s*(약\s*)?(?:(\d{1,2}):(\d{2})\s+(약\s*)?((?:\d+시간)?\s*(?:\d+분)?)|방송\s*중)\s*\[(유|펀|숲)\]\s?(.*)$")  # [숲]: 직접 적은 숲 방송 (자동 확인은 안 함)
BC_HEAD_RE = re.compile(r"^■\s*(.+?)\s*(?:\(([^)]*)\))?\s*$")
BC_MONTH_RE = re.compile(r"^(\d{4})년\s*(\d{1,2})월\s*$")
BC_ALIAS_RE = re.compile(r"^같은\s*사람\s*[:：]\s*(.+?)\s*=\s*(.+?)\s*$")
YTU_RE = re.compile(r"https?://(?:youtu\.be/|(?:www\.)?youtube\.com/watch\?v=)([\w-]{11})")


def bc_base(name):
    return re.sub(r"[\[\(【][^\]\)】]*[\]\)】]", "", name or "").strip()


def bc_day(dt):
    d = (dt - BC_CUT).astimezone(KST)
    return d


def bc_hm(minutes):
    h, m = divmod(max(0, int(round(minutes))), 60)
    return ("%d시간" % h + (" %d분" % m if m else "")) if h else "%d분" % m


def bc_line(s, e, title, src, vid="", approx=False):
    d = bc_day(s)
    head = "%d/%d(%s) %02d:%02d~" % (d.month, d.day, "월화수목금토일"[d.weekday()], s.astimezone(KST).hour, s.astimezone(KST).minute)
    t = re.sub(r"\s+", " ", title or "").strip() or "(제목 없음)"
    tail = (" https://youtu.be/" + vid) if vid else ""
    if e is None:
        return head + " 방송 중 [%s] %s%s" % ("유" if src == "yt" else "펀", t, tail)
    a = "약 " if approx else ""
    ek = e.astimezone(KST)
    return head + "%s%02d:%02d %s%s [%s] %s%s" % (a, ek.hour, ek.minute, a, bc_hm((e - s).total_seconds() / 60),
                                                 "유" if src == "yt" else "펀", t, tail)


def gh_api(method, path, token, body=None):
    req = urllib.request.Request("https://api.github.com" + path, method=method,
                                 data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "MB_live",
                                          "Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8") or "null")


def bc_find_gist(token):
    """내 gist 중 '이번달 방송기록' 파일이 있는 것 → (gist id, {파일 이름: 내용})"""
    for page in range(1, 6):
        lst = gh_api("GET", "/gists?per_page=100&page=%d" % page, token) or []
        for g in lst:
            if any("이번달" in n and "방송" in n for n in (g.get("files") or {})):
                full = gh_api("GET", "/gists/" + g["id"], token)
                files = {}
                for n, f in (full.get("files") or {}).items():
                    body = f.get("content") or ""
                    if f.get("truncated") and f.get("raw_url"):
                        with urllib.request.urlopen(f["raw_url"], timeout=20) as r:
                            body = r.read().decode("utf-8-sig")
                    files[n] = body.lstrip("\ufeff")
                return g["id"], files
        if len(lst) < 100:
            break
    return None, None


BC_SPLIT_RE = re.compile(r"^(\d{1,2})/(\d{1,2})\([^)]*\)\s+(\d{1,2}):(\d{2})\s*나눔\s*$")  # 1/3(일) 06:00 나눔 → 이어진 방송도 이 시각에서 둘로 (실제 날짜·시각)
BC_SPLITS = []


def bc_parse(files):
    """Gist 파일 전부 → 사이트용 기록 [{n, s, e, t, src, ap}] (영상 주소는 뺌) + 진행 중 줄 + 채널→이름"""
    alias, segs, chmap = {}, [], {}
    del BC_SPLITS[:]
    for body in files.values():
        for ln in body.splitlines():
            m = BC_ALIAS_RE.match(ln.strip())
            if m:
                alias[m.group(1).strip()] = m.group(2).strip()
    for name in sorted(files):
        y = mo = None
        who = None
        for ln in files[name].splitlines():
            t = ln.strip()
            m = BC_MONTH_RE.match(t)
            if m:
                y, mo = int(m.group(1)), int(m.group(2))
                continue
            m = BC_HEAD_RE.match(t)
            if m and t.startswith("■"):
                who = alias.get(m.group(1).strip(), m.group(1).strip())
                for ch in re.findall(r"UC[\w-]{22}", m.group(2) or ""):
                    chmap[ch] = who
                continue
            m = BC_SPLIT_RE.match(t)
            if m and who and y:
                M = int(m.group(1))
                try:
                    c = datetime(y - 1 if (M == 12 and mo == 1) else y, M, int(m.group(2)), int(m.group(3)), int(m.group(4)), tzinfo=KST)
                    BC_SPLITS.append({"n": who, "t": c.isoformat(timespec="minutes")})
                except ValueError:
                    pass
                continue
            m = BC_LINE_RE.match(t)
            if not (m and who and y):
                continue
            M, D, sh, sm = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
            yy = y - 1 if (M == 12 and mo == 1) else y
            try:
                s = datetime(yy, M, D, sh, sm, tzinfo=KST)
            except ValueError:
                continue
            if sh < 2:
                s += timedelta(days=1)  # 새벽 2시 전에 켠 방송: 날짜는 전날로 적혀 있음
            if m.group(6) is None:
                continue  # 아직 방송 중인 줄
            dur = m.group(9) or ""
            hh = re.search(r"(\d+)시간", dur)
            mm = re.search(r"(\d+)분", dur)
            mins = (int(hh.group(1)) * 60 if hh else 0) + (int(mm.group(1)) if mm else 0)
            if not (hh or mm):
                eh, em = int(m.group(6)), int(m.group(7))
                mins = (eh * 60 + em - sh * 60 - sm) % 1440
            e = s + timedelta(minutes=mins)
            title = re.sub(r"\s*https?://\S+", "", m.group(11) or "").strip()  # 주소는 사이트로 안 보냄 (제목 속 주소도)
            segs.append({"n": who, "s": s.isoformat(timespec="minutes"), "e": e.isoformat(timespec="minutes"),
                         "t": title, "src": {"펀": "fun", "숲": "soop"}.get(m.group(10), "yt"),
                         "ap": 1 if (m.group(5) or m.group(8)) else 0})
    segs.sort(key=lambda x: x["s"])
    return segs, chmap, alias


def bc_now_file(files):
    for n in files:
        if "이번달" in n and "방송" in n:
            return n
    return None


def bc_rollover(files, now):
    """이번달 파일에 지난달 기록이 있으면 분기 파일로 옮김. 바뀌었으면 True"""
    nf = bc_now_file(files)
    lines = files[nf].splitlines()
    d = bc_day(now)
    cur = "%d년 %d월" % (d.year, d.month)
    head, blocks, curb = [], [], None
    for ln in lines:
        m = BC_MONTH_RE.match(ln.strip())
        if m:
            curb = [ln.strip(), []]
            blocks.append(curb)
        elif curb is None:
            head.append(ln)
        else:
            curb[1].append(ln)
    changed = False
    keep = []
    for title, body in blocks:
        if title == cur:
            keep.append((title, body))
            continue
        y, mo = map(int, BC_MONTH_RE.match(title).groups())
        q = (mo - 1) // 3 + 1
        qn = next((n for n in files if ("%d년" % y) in n and ("%d분기" % q) in n), None) or "90_%d년 %d분기" % (y, q)
        old = files.get(qn, "# %s — 방송 기록\n" % qn.split("_", 1)[-1])
        files[qn] = old.rstrip("\n") + "\n\n" + title + "\n" + "\n".join(body).rstrip("\n") + "\n"
        changed = True
    if not any(t == cur for t, _ in keep):
        keep.append((cur, [""]))
        changed = True
    if changed:
        out = list(head)
        while out and not out[-1].strip():
            out.pop()
        for t, body in keep:
            out += ["", t] + body
        files[nf] = "\n".join(out).rstrip("\n") + "\n"
    return changed


def bc_put(files, who, ch, line, find=None):
    """이번달 파일의 이번 달 칸에서 그 멤버 칸에 줄 넣기 (find가 있으면 그 줄을 바꿈)"""
    nf = bc_now_file(files)
    lines = files[nf].splitlines()
    if find:
        for i, ln in enumerate(lines):
            if find(ln):
                lines[i] = line
                files[nf] = "\n".join(lines).rstrip("\n") + "\n"
                return True
        for n in sorted(files):  # 달이 바뀌어 분기 파일로 옮겨진 줄
            if n == nf:
                continue
            ls = files[n].splitlines()
            for i, ln in enumerate(ls):
                if find(ln):
                    ls[i] = line
                    files[n] = "\n".join(ls).rstrip("\n") + "\n"
                    return True
    start = max((i for i, ln in enumerate(lines) if BC_MONTH_RE.match(ln.strip())), default=len(lines) - 1)
    end = len(lines)
    sec = None
    for i in range(start + 1, end):
        m = BC_HEAD_RE.match(lines[i].strip())
        if m and lines[i].strip().startswith("■"):
            nm, chs = m.group(1).strip(), re.findall(r"UC[\w-]{22}", m.group(2) or "")
            if (ch and ch in chs) or nm == who:
                sec = i
                if ch and ch not in chs:  # 새 채널이면 칸 제목에 채널 덧붙임
                    lines[i] = "■ %s (%s)" % (nm, ", ".join(chs + [ch]))
                break
    if sec is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", "■ %s (%s)" % (who, ch or "채널 모름"), line, ""]
    else:
        j = sec + 1
        while j < len(lines) and lines[j].strip() and not lines[j].strip().startswith("■") and not BC_MONTH_RE.match(lines[j].strip()):
            j += 1
        lines.insert(j, line)
    files[nf] = "\n".join(lines).rstrip("\n") + "\n"
    return True


def bc_watch(vid):
    """영상 페이지 → (채널 ID, 시작, 종료, 제목, 읽음 여부)"""
    page = get("https://www.youtube.com/watch?v=" + vid, timeout=15)
    if not page:
        return None, None, None, "", False
    ch = re.search(r'<meta itemprop="channelId" content="(UC[\w-]{22})"', page) or re.search(r'"externalChannelId":"(UC[\w-]{22})"', page)
    lb = re.search(r'"liveBroadcastDetails":\{([^{}]*)\}', page)
    s, e = watch_times(lb.group(1)) if lb else (None, None)
    return (ch.group(1) if ch else None), s, e, watch_title(page), True


def bc_live_start(vid, ch):
    """방송 중인 영상의 실제 시작 시각 → (시각, 출처). 영상 정보 → 채널 RSS의 올린 시각 → '몇 분 전 시작' 글자 순"""
    t = (WATCH_TIMES.get(vid) or (None, None))[0]
    if t:
        return t, "info"
    page = get("https://www.youtube.com/watch?v=%s&hl=en" % vid, timeout=15) or ""
    lb = re.search(r'"liveBroadcastDetails":\{([^{}]*)\}', page)
    if lb:
        t = watch_times(lb.group(1))[0]
        if t:
            return t, "info"
    for k in ("startTimestamp", "publishDate", "uploadDate"):  # 페이지 다른 곳에 적힌 시작 시각
        m = re.search(r'"%s":"(\d{4}-\d\d-\d\dT[^"]+)"' % k, page)
        if m and k == "startTimestamp":
            try:
                return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).astimezone(KST), "info"
            except Exception:
                pass
    if ch:
        for v, pub in bc_rss(ch):
            if v == vid and timedelta(0) <= datetime.now(timezone.utc) - pub <= timedelta(hours=36):
                return pub.astimezone(KST), "rss"
    m = re.search(r"Started streaming (\d+) (second|minute)s? ago", page)
    if m:
        n = int(m.group(1)) * (1 if m.group(2) == "second" else 60)
        return datetime.now(KST) - timedelta(seconds=n), "ago"
    return None, ""


def bc_rss(ch):
    page = get("https://www.youtube.com/feeds/videos.xml?channel_id=" + ch, timeout=15) or ""
    out = []
    for m in re.finditer(r"<yt:videoId>([\w-]{11})</yt:videoId>.*?<published>([^<]+)</published>", page, re.S):
        try:
            out.append((m.group(1), datetime.fromisoformat(m.group(2).replace("Z", "+00:00"))))
        except Exception:
            pass
    return out


_BC_BACKUP = []


def bc_backup():
    """예비 확인(구글 Apps Script, 30분마다)의 최근 기록 {영상 ID: {...}} — BC_BACKUP_URL이 없거나 못 읽으면 {}"""
    if _BC_BACKUP:
        return _BC_BACKUP[0]
    out = {}
    url = os.environ.get("BC_BACKUP_URL", "").strip()
    if url:
        try:
            page = get(url, timeout=30)
            for x in (json.loads(page).get("lives") or []) if page else []:
                def ts(v):
                    try:
                        return datetime.fromisoformat(v.replace("Z", "+00:00")).astimezone(KST) if v else None
                    except Exception:
                        return None
                out[x.get("vid")] = {"n": x.get("n") or "", "ch": x.get("ch") or "", "t": x.get("t") or "",
                                     "s": ts(x.get("s")), "e": ts(x.get("e")), "last": ts(x.get("last")), "ap": bool(x.get("ap"))}
            BC_STATS["backup"] = "예비 %d개" % len(out)
        except Exception as e:
            BC_STATS["backup"] = "예비 읽기 실패 (%s)" % type(e).__name__
    _BC_BACKUP.append(out)
    return out


BC_CH_FILE = "0_크루 채널"


def BC_BACKUP_URL_SET():
    return bool(os.environ.get("BC_BACKUP_URL"))


def bc_uc(path):
    """'channel/UC…' 모양 주소 → 채널 ID (아니면 "")"""
    m = re.search(r"UC[\w-]{22}", path or "")
    return m.group(0) if m else ""


def bc_fix_head(files, who, ch):
    """'■ 이름 (채널 모름)' 칸 제목에 채널 ID 채우기"""
    if not (who and ch):
        return
    for n in list(files):
        ls = files[n].splitlines()
        hit = False
        for i, ln in enumerate(ls):
            m = BC_HEAD_RE.match(ln.strip())
            if m and ln.strip().startswith("■") and m.group(1).strip() == who:
                chs = re.findall(r"UC[\w-]{22}", m.group(2) or "")
                if ch not in chs:
                    ls[i] = "■ %s (%s)" % (who, ", ".join(chs + [ch]))
                    hit = True
        if hit:
            files[n] = "\n".join(ls).rstrip("\n") + "\n"


def bc_ch_text(crew_ch, alias):
    """예비 스크립트(Apps Script)가 읽어 가는 크루 채널 목록. 목록 gist가 바뀌면 다음 실행 때 같이 바뀜"""
    out = ["# 자동으로 적는 파일입니다. 고치지 마세요 (예비 확인 스크립트가 30분마다 읽어 갑니다)"]
    for name, paths in crew_ch:
        paths = [p for p in paths if p]
        if name and paths:
            out.append("%s | %s" % (alias.get(name, name), " ".join(paths)))
    return "\n".join(out) + "\n"


def bc_member_alias(crew, segs, alias):
    """멤버 목록의 '별명' 줄 → 예명을 바꾼 멤버의 예전 이름 기록을 지금 이름으로 이어 줌 (예: 별명 지민 → 아가지민)"""
    seen = {x["n"] for x in segs}
    for r in crew:
        b = bc_base(r.get("name"))
        for a in r.get("alias") or []:
            a = bc_base(a)
            if a and a != b and a in seen and a not in alias:
                alias[a] = b
    return alias


def bc_rename(segs, chmap, alias):
    def f(n):
        for _ in range(5):
            if n not in alias or alias[n] == n:
                break
            n = alias[n]
        return n
    for x in segs:
        x["n"] = f(x["n"])
    for k in list(chmap):
        chmap[k] = f(chmap[k])
    return f


def bc_update(crew, prev_data, now, crew_ch=None):
    """방송 기록 갱신 → (사이트용 data['bc'], data['bcLive'], data['bcCheck'])"""
    token = os.environ.get("BC_GIST_TOKEN", "").strip()
    keep = (prev_data.get("bc"), prev_data.get("bcLive") or {}, prev_data.get("bcCheck"))
    if not token:
        BC_STATS["err"] = "BC_GIST_TOKEN 없음"
        return keep
    try:
        gid, files = bc_find_gist(token)
    except Exception as e:
        BC_STATS["err"] = "Gist 읽기 실패 (%s)" % type(e).__name__
        return keep
    if not gid:
        BC_STATS["err"] = "'이번달 방송기록' 파일이 있는 Gist를 못 찾음"
        return keep
    orig = dict(files)
    bc_rollover(files, now)
    segs, chmap, alias = bc_parse(files)
    bc_member_alias(crew, segs, alias)
    rn = bc_rename(segs, chmap, alias)
    state = {rn(k): v for k, v in (prev_data.get("bcLive") or {}).items()}
    yt_end = {}  # 멤버별 마지막 유튜브 방송이 끝난 시각 (끝난 직후 펀네이션에 잠깐 남는 것을 거르려고)
    for x in segs:
        if x.get("src") == "yt" and x.get("e"):
            try:
                t = datetime.fromisoformat(x["e"])
                if x["n"] not in yt_end or t > yt_end[x["n"]]:
                    yt_end[x["n"]] = t
            except ValueError:
                pass
    last = None
    try:
        last = datetime.fromisoformat(prev_data.get("bcCheck")) if prev_data.get("bcCheck") else None
    except Exception:
        pass
    gap = last is None or (now - last) > timedelta(minutes=BC_GAP_MIN)
    names = {}
    for r in crew:
        b = bc_base(r.get("name"))
        names[rn(b)] = r
    known = set(YTU_RE.findall("\n".join(files.values())))
    # 1) 방송 끝남 / 계속 중
    for who, st in list(state.items()):
        r = names.get(who)
        live_vid = r and r.get("on") and r.get("video")
        if st.get("src") == "yt":
            if live_vid == st.get("vid"):
                st["last"] = now.isoformat()
                if st.get("sx", "seen") == "seen" or "." in st.get("s", ""):  # 처음 본 시각으로 적어 둔 방송: 실제 시작 시각을 다시 찾아봄
                    s1, how = bc_live_start(st["vid"], st.get("ch"))
                    if s1 and s1 < datetime.fromisoformat(st["s"]):
                        old = st["s"]
                        st["s"], st["sx"] = s1.isoformat(), how
                        bc_put(files, who, st.get("ch"), bc_line(s1, None, st.get("t"), "yt", st["vid"]),
                               find=lambda ln, v=st["vid"]: ("youtu.be/" + v) in ln and "방송 중" in ln)
                        BC_STATS["fix"] += 1
                continue
            ch, s, e, _, ok = bc_watch(st["vid"])
            s0 = datetime.fromisoformat(st["s"])
            if e is None:
                if not ok and st.get("tries", 0) < 2:  # 영상 페이지를 못 읽음 → 다음 실행에 다시
                    st["tries"] = st.get("tries", 0) + 1
                    continue
                e, ap = datetime.fromisoformat(st["last"]), True  # 비공개·삭제·12시간 넘어 다시보기 없음 → 마지막으로 본 시각
                b = bc_backup().get(st["vid"])  # 영상 페이지를 못 읽으면 예비 확인(유튜브 API) 기록으로 보충
                if b and b["e"] and not b["ap"]:
                    e, ap = b["e"], False
                elif b and (b["last"] or b["e"]) and (b["last"] or b["e"]) > e:
                    e = b["last"] or b["e"]
            else:
                ap = False
            s = s or s0
            bt = (bc_backup().get(st["vid"]) or {}).get("t") if BC_BACKUP_URL_SET() else ""
            if bt:
                st["t"] = bt  # 방송 중에 바꾼 제목 → 예비 확인(유튜브 API)이 마지막으로 본 제목으로
            if not st.get("ch"):
                b = bc_backup().get(st["vid"])
                st["ch"] = ch or (b and b["ch"]) or ""
                bc_fix_head(files, who, st["ch"])
            line = bc_line(s, e, st.get("t"), "yt", st["vid"], ap)
            yt_end[who] = max(e, datetime.fromisoformat(st["last"]))
            bc_put(files, who, st.get("ch"), line, find=lambda ln, v=st["vid"]: ("youtu.be/" + v) in ln)
            BC_STATS["end"] += 1
            del state[who]
        else:  # 펀네이션만
            if r and r.get("fun") and not r.get("on"):
                st["last"] = now.isoformat()
                continue
            s0, e = datetime.fromisoformat(st["s"]), datetime.fromisoformat(st["last"])
            ap = gap
            line = bc_line(s0, e, st.get("t"), "fun", "", ap)
            pre = bc_line(s0, None, st.get("t"), "fun")
            bc_put(files, who, "", line, find=lambda ln, p=pre: ln.strip() == p.strip())
            BC_STATS["end"] += 1
            del state[who]
    # 1-1) 기록 중 표시가 남아 있는데 기억(bcLive)이 없는 유튜브 방송 → 영상 페이지에 종료 시각이 있으면 마무리
    live_vids = {r.get("video") for r in names.values() if r.get("on")} | {st.get("vid") for st in state.values()}
    for n in list(files):
        for ln in files[n].splitlines():
            if "방송 중 [유]" not in ln:
                continue
            v = YTU_RE.search(ln)
            if not v or v.group(1) in live_vids:
                continue
            ch, s, e, _, ok = bc_watch(v.group(1))
            if s and e:
                t = re.sub(r"\s*https?://\S+$", "", ln.split("[유]", 1)[1]).strip()
                bc_put(files, "", ch, bc_line(s, e, t, "yt", v.group(1)), find=lambda l, x=ln: l == x)
                BC_STATS["end"] += 1
    # 1-2) 끝난 시각을 '약'으로 적은 최근 방송 → 예비 확인(유튜브 API)에 정확한 시작·종료 시각이 있으면 고침
    nf = bc_now_file(files)
    cand = []
    for ln in files[nf].splitlines():
        m = BC_LINE_RE.match(ln.strip())
        v = YTU_RE.search(ln)
        if m and v and m.group(10) == "유" and m.group(6) and (m.group(5) or m.group(8)) and v.group(1) not in live_vids:
            try:
                d = datetime(bc_day(now).year, int(m.group(1)), int(m.group(2)), tzinfo=KST)
            except ValueError:
                continue
            if timedelta(0) <= bc_day(now).replace(hour=0, minute=0, second=0, microsecond=0) - d <= timedelta(days=2):
                cand.append((ln, v.group(1), re.sub(r"\s*https?://\S+", "", m.group(11) or "").strip()))
    if cand:
        bk = bc_backup()
        for ln, vid, t in cand:
            b = bk.get(vid)
            if not b:
                continue
            who = rn(b["n"]) if b["n"] else chmap.get(b["ch"], "")
            bc_fix_head(files, who, b["ch"])  # 시각은 못 고쳐도 칸 제목의 '채널 모름'은 채움
            if not (b["s"] and b["e"] and not b["ap"]):
                continue
            bc_put(files, who, b["ch"], bc_line(b["s"], b["e"], b["t"] or t, "yt", vid), find=lambda l, x=ln: l == x)
            bc_fix_head(files, who, b["ch"])
            BC_STATS["fix"] += 1
    # 2) 새로 켠 방송
    for who, r in names.items():
        if who in state:
            continue
        if r.get("on") and r.get("video"):
            vid = r["video"]
            ch, title = WATCH_OWNER.get(vid) or bc_uc(r.get("vpath")), ""
            if not ch:  # 라이브 확인 때 영상 페이지를 못 읽었으면 여기서 읽음
                ch, _, _, title, _ = bc_watch(vid)
            ch = ch or ""
            s, how = bc_live_start(vid, ch)
            BC_STATS["how"][how or "seen"] = BC_STATS["how"].get(how or "seen", 0) + 1
            s = s or now
            title = r.get("live_title") or title
            state[who] = {"src": "yt", "vid": vid, "ch": ch, "s": s.isoformat(), "t": title, "last": now.isoformat(), "sx": how or "seen"}
            if vid not in known:
                bc_put(files, who, ch, bc_line(s, None, title, "yt", vid))
                known.add(vid)
            BC_STATS["start"] += 1
        elif r.get("fun"):
            fv = re.search(r"/live/([\w-]{6,20})/?$", r["fun"])
            if fv and fv.group(1) != "broadcast" and fv.group(1) in known:
                continue  # 펀네이션이 이미 끝난 유튜브 방송을 아직 틀어 주는 것 → 펀네이션 방송 아님
            if who in yt_end and now - yt_end[who] < timedelta(minutes=20):
                continue  # 유튜브를 끈 지 20분 안 → 펀네이션에 잠깐 남아 있는 것으로 보고 안 적음 (계속 켜져 있으면 그 뒤에 적음)
            title = r.get("live_title") or ""
            state[who] = {"src": "fun", "s": now.isoformat(), "t": title, "last": now.isoformat()}
            bc_put(files, who, "", bc_line(now, None, title, "fun"))
            BC_STATS["start"] += 1
    # 3) 확인이 비었던 동안 켜고 끈 방송 찾기 (채널 RSS의 최근 영상 → 영상 페이지의 실제 시각)
    if gap:
        since = last - timedelta(minutes=10) if last else max(
            (datetime.fromisoformat(x["e"]) for x in segs), default=now - timedelta(days=2))
        live_now = {st.get("vid") for st in state.values()}
        for ch, who in chmap.items():
            if who not in names:
                continue  # 목록에서 빠진 멤버는 더 기록하지 않음 (지난 기록은 그대로 둠)
            for vid, pub in bc_rss(ch):
                if pub < since - timedelta(hours=1) or vid in known or vid in live_now:
                    continue
                c2, s, e, title, ok = bc_watch(vid)
                if not (s and e) or s < since:
                    continue
                bc_put(files, who, c2 or ch, bc_line(s, e, title, "yt", vid))
                known.add(vid)
                BC_STATS["catch"] += 1
        # 예비 확인이 본 방송 중 아직 기록에 없는 것 (멈춘 동안 켜고 끄고 바로 비공개로 돌린 방송 등)
        for vid, b in bc_backup().items():
            if not vid or vid in known or vid in live_now or not b["s"] or b["s"] < since:
                continue
            e = b["e"] or b["last"]
            if not e:
                continue
            who = rn(b["n"]) if b["n"] else chmap.get(b["ch"], "")
            if not who or who not in names:
                continue  # 목록에서 빠진 멤버는 더 기록하지 않음
            bc_put(files, who, b["ch"], bc_line(b["s"], e, b["t"], "yt", vid, b["ap"] or not b["e"]))
            known.add(vid)
            BC_STATS["catch"] += 1
        if last:  # 확인이 비었던 시간을 이번달 파일 맨 아래에 남김
            lk, nk = last.astimezone(KST), now.astimezone(KST)
            gl = "확인 공백: %d/%d %02d:%02d~%d/%d %02d:%02d" % (lk.month, lk.day, lk.hour, lk.minute, nk.month, nk.day, nk.hour, nk.minute)
            nf = bc_now_file(files)
            files[nf] = files[nf].rstrip("\n") + "\n\n" + gl + "\n"
    if crew_ch:  # 예비 스크립트용 크루 채널 목록 (멤버가 바뀌면 같이 바뀜)
        files[BC_CH_FILE] = bc_ch_text(crew_ch, alias)
    # 4) 바뀐 파일만 Gist에 저장
    changed = {n: {"content": c} for n, c in files.items() if orig.get(n) != c}
    if changed:
        try:
            gh_api("PATCH", "/gists/" + gid, token, {"files": changed})
            BC_STATS["write"] = "파일 %d개 저장" % len(changed)
        except Exception as e:
            BC_STATS["err"] = "Gist 저장 실패 (%s)" % type(e).__name__
            return keep[0], state, now.isoformat()
    segs, _, _ = bc_parse(files)
    bc_rename(segs, {}, alias)
    cuts = [dict(x) for x in BC_SPLITS]
    bc_rename(cuts, {}, alias)
    return {"segs": segs, "cuts": cuts, "countFrom": BC_COUNT_FROM}, state, now.isoformat()


def main():
    text = os.environ.get("MEMBER_LIST", "").strip()
    if text.startswith("http"):  # 비밀 Gist 주소면 그 안의 목록을 가져옴
        text = read_gist(text)
    if not text.strip() and os.path.exists(os.path.join(ROOT, "목록.txt")):  # 내 컴퓨터에서 시험할 때만
        with open(os.path.join(ROOT, "목록.txt"), encoding="utf-8-sig") as f:
            text = f.read()
    if not text.strip():
        print("MEMBER_LIST 설정이 비어 있어요. Settings → Secrets and variables → Actions → Secrets에 넣어 주세요.")
    text, link_urls = take_link_gists(text)  # 다른 Gist 주소 줄 (일정 모음·다시보기 모음), '일정 잠금' 줄
    # 숲 이용약관 변경(2027-02-01 시행): 2027-01-31 23:50(한국 시간)부터 숲 자동 수집을 저절로 멈춤.
    #   그 전: 목록 설정과 상관없이 지금처럼 켜짐
    #   그 뒤: 기본은 꺼짐. 목록에 '숲 ○○: 켜기'라고 적은 것만 켜짐 ('끄기'라고 적거나 줄이 없으면 꺼짐)
    after = datetime.now(timezone(timedelta(hours=9))) >= datetime(2027, 1, 31, 23, 50, tzinfo=timezone(timedelta(hours=9)))
    for k in SOOP_ON:
        SOOP_ON[k] = (link_urls.get("soop_" + k) == "on") if after else True
    offs = [n for k, n in (("live", "라이브 확인"), ("title", "라이브 제목"), ("posts", "소식"), ("pics", "사진")) if not SOOP_ON[k]]
    if offs:
        print("숲 끔: " + ", ".join(offs) + " (2027-01-31 23:50부터 기본 꺼짐, 목록에 '켜기'로 적은 것만 켜짐)")
    SCHED_LOCK[0] = link_urls.get("lock", "on")
    text, secs = take_sections(text)  # '멤버 사진'·'다시보기' 칸은 멤버 목록과 따로 처리
    pic_list = parse_pics(secs["pics"])
    prev_data = load_prev()
    # 다시보기 모음 Gist: 파일 전부를 목록의 '다시보기' 칸처럼 읽음 (목록에 남은 다시보기 칸도 같이)
    vod_fail = False
    if link_urls.get("vod"):
        vfiles = read_gist_files(link_urls["vod"], "다시보기 모음")
        if vfiles is None:
            vod_fail = True
        else:
            for _, body in vfiles:
                rest, fsec = take_sections(body)  # 파일 안의 '링크' 칸은 따로, 나머지는 원래대로 다시보기
                secs["vod"] += [""] + rest.splitlines() + [""] + fsec["vod"]
                secs["links"] += [""] + fsec["links"]
            print("다시보기 모음: 파일 %d개" % len(vfiles))
    try:
        vod = parse_vod(secs["vod"])
    except Exception as e:
        print("다시보기 칸 처리 중 오류(라이브 확인에는 영향 없음):", type(e).__name__)
        vod = []
    if vod_fail and not vod and isinstance(prev_data.get("vod"), list):
        vod = prev_data["vod"]  # 못 읽었으면 지난번 다시보기 그대로
    try:
        links = parse_links(secs["links"])
    except Exception as e:
        print("링크 칸 처리 중 오류(라이브 확인에는 영향 없음):", type(e).__name__)
        links = []
    if vod_fail and not links and isinstance(prev_data.get("links"), list):
        links = prev_data["links"]  # 못 읽었으면 지난번 링크 그대로
    # 대회 모음 Gist: 마범대 화면 '대회' 버튼 (못 읽으면 지난번 내용 그대로)
    cup = None
    if link_urls.get("cupbtn") == "off":
        print("대회 버튼: 끔 (목록의 '대회 버튼: 끄기')")
    elif link_urls.get("cup"):
        cfiles = read_gist_files(link_urls["cup"], "대회 모음")
        try:
            cup = build_cup(cfiles) if cfiles is not None else prev_data.get("cup")
            if cfiles is not None:
                print("대회 모음: 파일 %d개, 일정 %d개" % (len(cfiles), len((cup or {}).get("events") or [])))
        except Exception as e:
            print("대회 칸 처리 중 오류(라이브 확인에는 영향 없음):", type(e).__name__)
            cup = prev_data.get("cup")
    # 일정 모음 Gist: 목록 맨 앞에 일정·메모 칸으로 붙여서 원래 방식 그대로 처리 (페이지 표시 [엠]/[마]/[공]도 그대로)
    # 지난 일정 모음 Gist: 일정 모음과 똑같이 읽어서 합침 (못 읽으면 지난번 내용 그대로)
    sched_url, past_url = link_urls.get("sched", ""), link_urls.get("past", "")
    sched_src, past_src = [], []
    for url, what, key in ((sched_url, "일정 모음", "schedSrc"), (past_url, "지난 일정 모음", "pastSrc")):
        if not url:
            continue
        got = read_gist_files(url, what)
        if got is None:
            old = prev_data.get(key)
            got = old if isinstance(old, list) else []
        print("%s: 파일 %d개" % (what, len(got)))  # 내용은 출력하지 않음 (로그가 공개라서)
        if key == "schedSrc":
            sched_src = got
        else:
            past_src = got
    if sched_src or past_src:
        extra_text = sched_gist_text(list(sched_src) + list(past_src))
        if extra_text:
            text = extra_text + "\n\n" + text
    pages = split_pages(text)
    title, groups, extras = pages[0]["title"], pages[0]["groups"], pages[0]["extras"]
    prev_by_pg = {"": {m["name"]: m for g in prev_data.get("groups", []) for m in g.get("members", [])}}
    for sp in prev_data.get("sub", []) if isinstance(prev_data.get("sub"), list) else []:
        prev_by_pg[sp.get("key", "")] = {m["name"]: m for g in sp.get("groups", []) for m in g.get("members", [])}
    allm = [(pg["key"], m) for pg in pages for g in pg["groups"] for m in g["members"]]
    members = [m for _, m in allm]
    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(lambda pm: check(pm[1], prev_by_pg.get(pm[0], {})), allm))

    # 소식에서 무슨 오류가 나도 라이브 결과는 그대로 페이지에 올라가도록 통째로 감쌈
    hide_pg = {pg["key"] for pg in pages if pg.get("secret")}  # 명예졸업 페이지 (소식도 잠긴 칸으로)
    try:
        # 소식: 마지막으로 가져온 지 9분이 지났을 때만 새로 가져오고, 아니면 이전 결과를 그대로 씀
        # 명예졸업 멤버 글도 가져오되, 공개 소식 칸에는 넣지 않고 명예졸업 페이지(잠긴 칸)에만 넣음
        prev_posts = [p for p in prev_data.get("posts", []) if isinstance(p, dict) and p.get("id") and p.get("pg", "") not in hide_pg] + \
            [p for sp in (prev_data.get("sub") or []) if isinstance(sp, dict) and sp.get("secret")
             for p in (sp.get("posts") or []) if isinstance(p, dict) and p.get("id")]
        PREV_POST_TS.update({p["id"]: (p.get("ts"), p.get("est", False)) for p in prev_posts})
        posts_updated = prev_data.get("postsUpdated", "")
        try:
            due = (datetime.now(timezone.utc) - datetime.fromisoformat(posts_updated)).total_seconds() >= POST_EVERY
        except Exception:
            due = True
        if due or os.environ.get("POSTS_FORCE"):
            POST_DEADLINE[0] = time.time() + 90  # 소식은 최대 약 1분 반까지만 (소식을 가져오는 실행에서만, 그만큼 페이지 반영이 늦어질 수 있어요)
            with ThreadPoolExecutor(6) as ex:  # 라이브 확인(8개)보다 적게 (유튜브 로봇 확인 위험 줄이기)
                lists = list(ex.map(lambda mr: member_posts(mr[0][1], mr[1]["name"], [p for p in prev_posts if p.get("pg", "") == mr[0][0]], mr[0][0]),
                                    zip(allm, results)))
            posts = [p for l in lists for p in l]
            posts_updated = datetime.now(timezone.utc).isoformat(timespec="seconds")
        else:
            posts = prev_posts
        seen, uniq = set(), []
        for p in sorted(fresh_posts(posts), key=lambda p: p["ts"], reverse=True):
            if (p.get("pg", ""), p["id"]) not in seen:
                seen.add((p.get("pg", ""), p["id"]))
                uniq.append(p)
        posts = uniq
        if not SOOP_ON["posts"]:  # 이전에 받아 둔 숲 글도 바로 빼기
            posts = [p for p in posts if p.get("src") != "soop"]
        posts_secret = [p for p in posts if p.get("pg", "") in hide_pg]
        posts = [p for p in posts if p.get("pg", "") not in hide_pg]
    except Exception as e:
        print("소식 처리 중 오류(라이브 확인에는 영향 없음):", type(e).__name__)
        posts = [p for p in prev_data.get("posts", []) if isinstance(p, dict) and p.get("pg", "") not in hide_pg] \
            if isinstance(prev_data.get("posts"), list) else []
        posts_secret = [p for sp in (prev_data.get("sub") or []) if isinstance(sp, dict) and sp.get("secret")
                        for p in (sp.get("posts") or []) if isinstance(p, dict)]
        posts_updated = prev_data.get("postsUpdated", "")
    # 멤버 사진 (엠비크루 멤버만). 무슨 오류가 나도 라이브 결과에는 영향 없게 감쌈
    try:
        if not SOOP_ON["pics"]:  # '숲 사진: 끄기' → 숲 게시글 사진은 가져오지도, 이전 것을 보여 주지도 않음
            pic_list = []  # 지금 멤버 사진은 전부 숲 게시글에서 가져와요
        prev_soop = {k: v for k, v in (prev_data.get("pics") or {}).items() if isinstance(v, dict) and v.get("src") != "drive"} \
            if isinstance(prev_data.get("pics"), dict) else {}
        pics = member_pics(pic_list, prev_soop)
    except Exception as e:
        print("멤버 사진 처리 중 오류(라이브 확인에는 영향 없음):", type(e).__name__)
        pics = {k: v for k, v in prev_data.get("pics").items() if isinstance(v, dict) and v.get("src") != "drive"} \
            if isinstance(prev_data.get("pics"), dict) and SOOP_ON["pics"] else {}
    try:  # 드라이브에 폴더가 있는 멤버는 드라이브 사진으로 (숲 사진보다 먼저)
        pics.update(drive_pics(prev_data.get("pics")))
    except Exception as e:
        print("드라이브 사진 처리 중 오류(라이브 확인에는 영향 없음):", type(e).__name__)
    i = 0
    out_pages = []
    for pg in pages:
        gs = []
        for g in pg["groups"]:
            n = len(g["members"])
            gs.append({"title": g["title"], "members": results[i:i + n]})
            i += n
        out_pages.append(gs)
    out_groups = out_pages[0]
    try:  # 방송 기록 (엠비크루 페이지 멤버만) — 무슨 오류가 나도 라이브 결과는 그대로 올라가게
        crew_r = [r for g in out_groups for r in g["members"]]
        crew_m = [m for g in pages[0]["groups"] for m in g["members"]]
        crew_ch = [(bc_base(r.get("name")), [m["path"]] + m["subs"]) for m, r in zip(crew_m, crew_r)]
        bc, bc_live, bc_check = bc_update(crew_r, prev_data, datetime.now(KST), crew_ch)
    except Exception as e:
        BC_STATS["err"] = "처리 오류 (%s)" % type(e).__name__
        bc, bc_live, bc_check = prev_data.get("bc"), prev_data.get("bcLive") or {}, prev_data.get("bcCheck")
    prof = profile_files()
    nprof = 0
    for k in range(1, len(out_pages)):  # 마범대(계열사) 페이지 멤버만
        for g in out_pages[k]:
            for r in g["members"]:
                nm = r.get("name") or ""  # '이사장 마예준'·'G-Z 이영한'처럼 앞에 붙은 말은 빼고 비교
                fn = prof.get(name_key(nm)) or (prof.get(name_key(nm.split()[-1])) if nm.split() else None)
                if fn:
                    r["avatar0"] = r.get("avatar", "")  # 못 불러오면 원래 프사로
                    r["avatar"] = "profile/" + urllib.parse.quote(fn)
                    nprof += 1
    if prof:
        print("마범대 프로필 사진: 파일 %d개, 적용 %d명" % (len(prof), nprof))
    data = {
        "title": title or "라이브 보드",
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "groups": out_groups,
        "schedule": extras["schedule"],
        "memo": extras["memo"],
        "posts": posts,
        "postsUpdated": posts_updated,
        "pics": pics,  # 멤버 사진: {직함 뺀 이름: {name, url, imgs(최대 30장), at}}
        "vod": vod,
        "cup": cup,  # 마범대 화면 '대회' 버튼 (대회 모음 Gist + 저장소 maps 폴더)
        "links": links,  # 마범대 화면 '링크' 버튼: 적은 순서 그대로  # 크루 다시보기: 목록에 적은 순서 그대로 (화면에서 최신 시즌·회차가 앞으로)
        "bc": bc,  # 방송 기록 (날짜·제목·시간만, 영상 주소 없음)
        "bcLive": bc_live,  # 방송 기록: 지금 기록 중인 방송 (다음 실행에서 끝난 걸 알아차리는 데 씀)
        "bcCheck": bc_check,  # 방송 기록: 마지막으로 확인한 시각 (확인 공백 판단)
        "soopOff": [k for k in ("live", "title", "posts", "pics") if not SOOP_ON[k]],  # 꺼진 숲 기능 (화면 안내 문구용)
        "repo": os.environ.get("GITHUB_REPOSITORY", ""),
        "schedSrc": sched_src,
        "pastSrc": past_src,  # 지난 일정 모음 Gist에서 읽은 내용 (다음 실행에서 못 읽을 때 대신 씀)  # 일정 모음 Gist에서 읽은 내용 (다음 실행에서 못 읽을 때 대신 씀)  # 페이지가 저장소의 최신 결과(live-data)를 찾을 때 씀
        # 계열사 페이지 (Gist 목록의 '페이지 MBU' 아래). 멤버·일정·메모는 페이지마다 따로, 소식은 posts의 pg로 구분
        "sub": [{"key": pg["key"], "label": pg["label"], "title": pg["title"] or pg["label"], "groups": out_pages[k],
                 "schedule": pg["extras"]["schedule"], "memo": pg["extras"]["memo"],
                 **({"secret": True, "posts": [p for p in posts_secret if p.get("pg", "") == pg["key"]]} if pg.get("secret") else {})}
                for k, pg in enumerate(pages) if k],
    }
    site = os.path.join(ROOT, "site")
    os.makedirs(site, exist_ok=True)
    try:
        nimg = copy_map_images(site)
        if nimg:
            print("맵 그림 %d개 사이트에 복사" % nimg)
    except Exception as e:
        print("맵 그림 복사 오류:", type(e).__name__)
    try:
        psig = copy_profiles(site, prof)
    except Exception as e:
        print("프로필 사진 복사 오류:", type(e).__name__)
        psig = ""
    with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
        page = f.read()
    import hashlib
    data["code"] = hashlib.md5((page + psig).encode("utf-8")).hexdigest()[:10]  # 프로필 사진이 바뀌어도 새로 올림  # 화면 파일 버전 (사이트 화면이 옛 버전인지 알아보는 데 씀)
    if site_open() or SCHED_LOCK[0] == "off":
        out = dict(data, sub=[s for s in data["sub"] if not s.get("secret")])
        out = seal_part(out, [s for s in data["sub"] if s.get("secret")])  # 일정은 공개해도 명예졸업 페이지는 비밀번호로
        print("공개: 일정도 잠그지 않고 올림 (%s)" % ("SITE_OPEN=1" if site_open() else "목록의 '일정 잠금: 끄기'"))
    else:
        out = seal(data)
        if out.get("sec"):
            print("잠금: 일정을 비밀번호로 암호화해서 올림 (소식은 공개)")
        elif not lock_key():
            print("⚠️ SITE_PASSWORD가 없어서 일정은 빼고 올림 (라이브·소식은 정상 업데이트). "
                  "Settings → Secrets and variables → Actions → Secrets에 SITE_PASSWORD를 넣으면 일정도 올라가요.")
    blob = json.dumps(out, ensure_ascii=False).replace("<", "\\u003c")  # 글 내용 속 '<' 때문에 페이지가 깨지지 않도록
    with open(os.path.join(site, "index.html"), "w", encoding="utf-8") as f:
        f.write(page.replace("__DATA__", blob))
    with open(os.path.join(site, "data.json"), "w", encoding="utf-8") as f:  # 저장소 live-data 칸에 따로 저장할 결과
        json.dump(out, f, ensure_ascii=False)
    deploy, why = need_deploy(data["code"])
    print("사이트에 올리기: %s (%s)" % ("함" if deploy else "안 함 — 라이브 결과는 live-data로 전달", why))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("deploy=%s\n" % ("true" if deploy else "false"))
    print("완료: %d명 중 %d명 라이브 (유튜브 %d, 숲 %d)" % (len(results), sum(bool(r["on"] or r["soop"] or r.get("fun")) for r in results),
                                                     sum(bool(r["on"]) for r in results), sum(bool(r["soop"]) for r in results)))
    print("채널 페이지 읽기 %(info_ok)d/%(info_all)d, 라이브 페이지 읽기 %(live_ok)d/%(live_all)d, "
          "방송 중 %(on)d, 다른 채널 방송 제외 %(other)d, 라이브 탭 없는 채널 %(notab)d, 로봇 확인 화면 %(bot)d" % STATS)
    print("숲 확인 %(ok)d/%(all)d, 숲 방송 중 %(on)d" % SOOP_STATS)
    print("방송 기록: 시작 %(start)d, 끝 %(end)d, 놓친 방송 채움 %(catch)d, 시작 시각 고침 %(fix)d %(write)s %(err)s %(backup)s" % BC_STATS,
          "· 시작 시각 출처:", ", ".join("%s %d" % ({"info": "영상정보", "rss": "RSS", "ago": "몇분전", "seen": "처음본시각"}.get(k, k), v)
                                     for k, v in BC_STATS["how"].items()) or "-")
    if FUN_STATS["all"]:
        print("펀네이션 확인 %(ok)d/%(all)d, 펀네이션 방송 중 %(on)d" % FUN_STATS)
    if links:
        print("링크: %d개" % len(links))
    if vod:
        print("다시보기: 영상 %d개 (시즌 %s)" % (len(vod), ", ".join(str(x) for x in sorted({v["season"] for v in vod}, reverse=True))))
    if PIC_STATS["all"]:
        print("멤버 사진: %(all)d명 중 %(ok)d명 사진 있음 (이번에 새로 읽음 %(read)d명, 사진 %(imgs)d장, 시간 부족으로 다음에 %(late)d명)" % PIC_STATS)
    if POST_STATS["yt_all"] or POST_STATS["soop_all"]:
        print("소식 새로 가져옴: 유튜브 읽기 %(yt_ok)d/%(yt_all)d 글 %(yt_posts)d개, "
              "숲 읽기 %(soop_ok)d/%(soop_all)d 글 %(soop_posts)d개" % POST_STATS)
        if POST_DIAG:
            print("  숲 진단:", ", ".join(map(str, POST_DIAG[0])))
    else:
        print("소식은 이전 결과 사용 (10분마다 새로 가져와요)")
    print("소식 %d개 (최근 %d일)" % (len(posts), POST_DAYS))
    # 진단용: 이름 대신 목록 순서 번호만 출력 (로그가 공개라서)
    order, n = {}, 0
    for g in [g for pg in pages for g in pg["groups"]]:
        for m in g["members"]:
            n += 1
            order.setdefault(m["path"], n)
            for sp in m["subs"]:
                order.setdefault(sp, "%d-서브" % n)
    for path, how, notes, other in DIAG:
        if how or notes or other:
            print("  %s번 멤버 → %s / %s" % (order.get(path, "?"), ("방송 중(" + how + ")") if how else "꺼짐", " ".join(notes)))


if __name__ == "__main__":
    main()
