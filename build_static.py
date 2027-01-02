#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TEMFIND 정적 콘텐츠 빌드 스크립트 (뉴스·매거진 에디토리얼 템플릿)

이 스크립트가 만드는 것
----------------------
1. index.html — 뉴스·매거진 메인 (마스트헤드·카테고리 내비·오늘의 주요 기사·많이 본 랭킹·
   지원금 체크기 프로모션·생활·돈 뉴스·최신 품절·대체품 기사 그리드·대체품 전체 목록·푸터)
2. /item/<id>/index.html — 품절템 기사 60편 + 생활·돈 뉴스 기사 15편
   (2단 에디토리얼 레이아웃: 기사 본문 + 함께 보면 좋은 기사·사이드바 광고)
3. /about/index.html — 서비스 소개·데이터 수집 기준·제휴 안내·개인정보처리방침·사진 출처
4. sitemap.xml — 메인·소개·지원금 체크기·전체 기사 URL
5. rss.xml — 네이버 서치어드바이저 제출용 RSS 2.0 피드 (품절템 60종 + 생활·돈 뉴스 15편 + 건강·영양제 저널 7편)

실행: python3 build_static.py   (작업 폴더 = 이 파일이 있는 곳)
여러 번 실행해도 같은 결과가 나온다(idempotent).
"""

import datetime
import email.utils
import html
import json
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = "https://temfind.kr"
INDEX = os.path.join(ROOT, "index.html")
DATAJS = os.path.join(ROOT, "data.js")
LIFENEWS = os.path.join(ROOT, "life_news.json")
HEALTHJSON = os.path.join(ROOT, "health_articles.json")
CREDITS = os.path.join(ROOT, "images", "credits.json")

GA4_ID = "G-T4VPKXQ9Z3"
ADSENSE_CLIENT = "ca-pub-8983140737781064"

# ---------------------------------------------------------------- data.js 파싱


def load_data():
    s = open(DATAJS, encoding="utf-8").read()
    start = s.index("window.TEMFIND_DATA")
    eq = s.index("=", start)
    body = s[eq + 1:].strip().rstrip(";")
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    body = re.sub(r"([{,\s])([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', body)
    body = re.sub(r",(\s*[}\]])", r"\1", body)
    return json.loads(body)


D = load_data()
CAT = {c["id"]: c["label"] for c in D["categories"]}
PRODUCTS = D["products"]
BY_ID = {p["id"]: p for p in PRODUCTS}
UPDATED = D["updatedAt"]
TOTAL_ALTS = sum(len(p.get("alternatives", [])) for p in PRODUCTS)

try:
    LIFE = json.load(open(LIFENEWS, encoding="utf-8"))["articles"]
except Exception:
    LIFE = []

try:
    HEALTH = json.load(open(HEALTHJSON, encoding="utf-8"))["articles"]
except Exception:
    HEALTH = []

try:
    IMAGES = json.load(open(CREDITS, encoding="utf-8"))
except Exception:
    IMAGES = {}

# 카테고리 내비게이션: 기존 데이터 카테고리를 모두 덮도록 매핑
NAV_CATS = [
    ("all", "전체"),
    ("urgent", "속보·품절"),
    ("it", "IT·게임"),
    ("fashion", "패션·잡화"),
    ("beauty", "뷰티·올영"),
    ("living", "가전·리빙"),
    ("food", "식품·건강"),
    ("character", "캐릭터·굿즈"),
]
NAV_LABEL = dict(NAV_CATS)
CAT_TO_NAV = {
    "beauty": "beauty",
    "fashion": "fashion",
    "living": "living",
    "appliance": "living",
    "it": "it",
    "food": "food",
    "health": "food",
    "character": "character",
}
TONES = {
    "beauty": "tone-rose",
    "fashion": "tone-ink",
    "living": "tone-sand",
    "appliance": "tone-slate",
    "it": "tone-navy",
    "food": "tone-amber",
    "health": "tone-forest",
    "character": "tone-plum",
}

WEEKDAYS = "월화수목금토일"


def e(t):
    return html.escape(str(t), quote=True)


def won(n):
    return "{:,}".format(int(n))


def short_name(p):
    n = p["name"]
    # 중첩 괄호(예: (Nothing Ear (note)))는 통째로 정리
    while True:
        m = re.search(r"\([^()]*\([^()]*\)[^()]*\)", n)
        if not m:
            break
        n = (n[:m.start()] + n[m.end():]).strip()
    # 제품명의 핵심인 '(노트)'는 남기고, 영어·수식어 괄호는 정리
    def repl(m):
        inner = m.group(1).strip()
        if inner in ("노트",):
            return " (" + inner + ")"
        return ""
    out = re.sub(r"\s*\(([^)]*)\)", repl, n).strip()
    return out or n


def date_kr(iso):
    try:
        d = datetime.date.fromisoformat(iso)
        return f"{d.year}년 {d.month}월 {d.day}일 ({WEEKDAYS[d.weekday()]})"
    except Exception:
        return iso


def date_dot(iso):
    return str(iso).replace("-", ".")


def date_short(iso):
    parts = str(iso).split("-")
    return f"{parts[1]}.{parts[2]}" if len(parts) == 3 else iso


def parse_price_krw(s):
    s = str(s or "")
    m = re.search(r"([0-9][0-9,]*)\s*~\s*([0-9][0-9,]*)\s*원", s)
    if m:
        return min(int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    if "달러" in s or "USD" in s or "약" in s:
        m = re.search(r"약\s*([0-9]+)\s*만\s*(?:([0-9]+)\s*천)?\s*원", s)
        if m:
            return int(m.group(1)) * 10000 + int(m.group(2) or 0) * 1000
    m = re.search(r"([0-9][0-9,]{2,})\s*원", s)
    if m:
        return int(m.group(1).replace(",", ""))
    m = re.search(r"([0-9][0-9,]*)\s*원", s)
    if m and m.group(1).replace(",", "").isdigit():
        return int(m.group(1).replace(",", ""))
    return None


def alt_price(a):
    v = parse_price_krw(a.get("price", ""))
    return v if v else 999999999


def min_price(p):
    nums = [alt_price(a) for a in p.get("alternatives", [])]
    return min(nums) if nums else 0


def short_status(p):
    s = str(p.get("statusLabel", ""))
    first = s.split(" · ")[0].strip()
    return first or s


def premium_pct(p):
    vals = []
    txt = str(p.get("statusLabel", ""))
    for m in re.finditer(r"([0-9]+(?:\.[0-9]+)?)\s*~\s*([0-9]+(?:\.[0-9]+)?)\s*%", txt):
        vals.append(float(m.group(2)))
    m = re.search(r"웃돈[^0-9]*([0-9]+(?:\.[0-9]+)?)", txt)
    if m:
        vals.append(float(m.group(1)))
    for m in re.finditer(r"\+?\s*([0-9]+(?:\.[0-9]+)?)\s*%", txt):
        vals.append(float(m.group(1)))
    if not vals:
        s = str(p.get("soldOutReason", ""))
        m = re.search(r"정가 대비\s*\+?\s*([0-9]+(?:\.[0-9]+)?)\s*%", s)
        if not m:
            m = re.search(r"(?:웃돈|프리미엄)[^.]{0,24}?\+?\s*([0-9]+(?:\.[0-9]+)?)\s*%", s[:260])
        if m:
            vals.append(float(m.group(1)))
    if not vals:
        c = str(p.get("priceCompare", ""))
        m = re.search(r"\+([0-9]+(?:\.[0-9]+)?)\s*%", c)
        if m:
            vals.append(float(m.group(1)))
    return round(max(vals)) if vals else 0


def savings_pct(p):
    orig = parse_price_krw(p.get("price", ""))
    low = min_price(p)
    if orig and low and low < orig:
        return round((1 - low / orig) * 100)
    return 0


def alt_savings_pct(p, a):
    orig = parse_price_krw(p.get("price", ""))
    ap = parse_price_krw(a.get("price", ""))
    if orig and ap and ap < orig:
        return round((1 - ap / orig) * 100)
    return 0


def badge_info(p):
    """카드·썸네일 배지: 웃돈 % > 절약 % > 상태 문구"""
    prem = premium_pct(p)
    if prem > 0:
        return ("premium", f"웃돈 +{prem}%")
    sav = savings_pct(p)
    if sav >= 10:
        return ("save", f"최저가 -{sav}%")
    return ("status", short_status(p))


def headline(p):
    return f"{short_name(p)}, {p['statusLabel']}"


def card_headline(p):
    return f"{short_name(p)}, {short_status(p)}"


def first_sentence(text, limit=120):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return ""
    m = re.split(r"(?<=다\.)\s+|(?<=[.!?])\s+(?=[가-힣A-Z0-9「(])", t, maxsplit=1)
    s = m[0] if m else t
    if len(s) > limit:
        cut = s[: limit - 1]
        if " " in cut:
            cut = cut[: cut.rfind(" ")].rstrip()
        if cut.count("(") > cut.count(")"):
            p = cut.rfind("(")
            if p > 20:
                cut = cut[:p].rstrip()
        s = cut + "…"
    return s


def paragraphize(text, per=2):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return ""
    sents = [s.strip() for s in re.split(r"(?<=[다요음]\.)\s+|(?<=[.!?])\s+(?=[가-힣A-Z0-9「(])", t) if s.strip()]
    if not sents:
        sents = [t]
    chunks = [" ".join(sents[i:i + per]) for i in range(0, len(sents), per)]
    return "".join(f"<p>{e(c)}</p>" for c in chunks)


def coupang_url(a):
    u = a.get("affiliateUrl") or ""
    if re.match(r"^https?://", u):
        return u
    q = a.get("coupangQuery") or a["name"]
    return "https://www.coupang.com/np/search?q=" + urllib.parse.quote(q, safe="")


# ---------------------------------------------------------------- 공통 HTML


def ad_slot(kind, cls=""):
    """애드센스 반응형 슬롯. 광고가 채워지기 전에는 CSS/JS로 완전히 접혀 보이지 않는다.
    승인 후 AdSense 콘솔에서 광고 단위를 만들어 data-ad-slot 값만 채우면 바로 동작한다."""
    return (
        f'<div class="ad-slot {cls}" data-ad="{kind}">'
        f'<ins class="adsbygoogle" style="display:block" '
        f'data-ad-client="{ADSENSE_CLIENT}" data-ad-format="auto" '
        f'data-full-width-responsive="true" data-ad-slot=""></ins>'
        f'<script>(function(){{var s=document.currentScript.previousElementSibling;'
        f'if(s&&s.getAttribute("data-ad-slot")){{(adsbygoogle=window.adsbygoogle||[]).push({{}});}}}})();</script>'
        f"</div>"
    )


GA4_HEAD = f"""<script async src="https://www.googletagmanager.com/gtag/js?id={GA4_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{GA4_ID}');
</script>"""

ADSENSE_HEAD = (
    f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
    f'?client={ADSENSE_CLIENT}" crossorigin="anonymous"></script>'
)

VERIFY_META = """<meta name="naver-site-verification" content="85304179c30bab2b1cce715a6bb45de50f83bebd" />
<meta name="google-site-verification" content="Fbg7QWDLf5PwKbxHwbRx2DEYhrqqvRRJyVBRoK5oJV0" />
<meta name="google-site-verification" content="7zmpQXLiakbqM7hlTKmXWsVP4hfDoRlXZVJF2B-47mQ" />"""

FAVICON = (
    "<link rel=\"icon\" href=\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' "
    "viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='12' fill='%23111827'/%3E"
    "%3Ctext x='32' y='43' font-family='Arial,Helvetica,sans-serif' font-size='34' "
    "font-weight='900' fill='white' text-anchor='middle'%3ET%3C/text%3E%3C/svg%3E\" />"
)

FONT_LINK = (
    '<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin />\n'
    '<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />'
)

GA_ID_ATTR = ""


def page(title, desc, canonical, body, extra_head="", body_class="", keywords="", og_type="website", og_image=""):
    kw = f'<meta name="keywords" content="{e(keywords)}" />\n' if keywords else ""
    og_img = f'<meta property="og:image" content="{e(og_image)}" />\n' if og_image else ""
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}" />
{kw}<meta name="robots" content="index, follow" />
<link rel="canonical" href="{canonical}" />
<link rel="alternate" type="application/rss+xml" title="TEMFIND RSS" href="{SITE}/rss.xml" />
{VERIFY_META}
<meta name="google-adsense-account" content="{ADSENSE_CLIENT}" />
<meta name="theme-color" content="#ffffff" />
{GA4_HEAD}
{ADSENSE_HEAD}
{FONT_LINK}
<link rel="stylesheet" href="/style.css?v=20261231-partner1" />
{FAVICON}
<script>if(window.matchMedia&&!window.matchMedia("(prefers-reduced-motion: reduce)").matches&&"IntersectionObserver" in window){{document.documentElement.classList.add("reveal-ready");}}</script>
<meta property="og:type" content="{og_type}" />
<meta property="og:site_name" content="TEMFIND" />
<meta property="og:title" content="{e(title)}" />
<meta property="og:description" content="{e(desc)}" />
<meta property="og:url" content="{canonical}" />
<meta property="og:locale" content="ko_KR" />
{og_img}<meta name="twitter:card" content="summary" />
<meta name="twitter:title" content="{e(title)}" />
<meta name="twitter:description" content="{e(desc)}" />
{extra_head}
</head>
<body{(' class="' + body_class + '"') if body_class else ''}>
<a class="skip" href="#main">본문으로 바로가기</a>
{body}
<script>{MOTION_JS}</script>
</body>
</html>
"""


MOTION_JS = r"""
(function(){
  "use strict";
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- 스크롤 진입 페이드업 (스태거) ---------- */
  var nodes = Array.prototype.slice.call(document.querySelectorAll("[data-reveal]"));
  function finish(el){
    el.removeAttribute("data-reveal");
    el.classList.remove("is-in");
    el.style.removeProperty("--rd");
  }
  if(nodes.length){
    if(reduce || !("IntersectionObserver" in window) || !document.documentElement.classList.contains("reveal-ready")){
      nodes.forEach(finish);
    }else{
      var vh = window.innerHeight || document.documentElement.clientHeight;
      var pending = [];
      nodes.forEach(function(el){
        var r = el.getBoundingClientRect();
        if(r.top < vh * 0.92 && r.bottom > 0){ finish(el); return; }
        pending.push(el);
      });
      if(pending.length && "IntersectionObserver" in window){
        var io = new IntersectionObserver(function(entries){
          entries.forEach(function(en){
            if(!en.isIntersecting) return;
            var el = en.target;
            io.unobserve(el);
            var i = 0, s = el.previousElementSibling;
            while(s){ if(s.hasAttribute && s.hasAttribute("data-reveal")) i++; s = s.previousElementSibling; }
            var delay = Math.min(i % 3, 2) * 70;
            el.style.setProperty("--rd", delay + "ms");
            el.classList.add("is-in");
            setTimeout(function(){ if(el.classList.contains("is-in")) finish(el); }, delay + 720);
          });
        }, {rootMargin:"0px 0px -6% 0px", threshold:0.05});
        pending.forEach(function(el){ io.observe(el); });
      }else{
        pending.forEach(finish);
      }
    }
  }

  /* ---------- 기사 읽기 진행률 바 ---------- */
  var bar = document.querySelector(".read-progress i");
  if(bar){
    var raf = 0;
    function upd(){
      raf = 0;
      var d = document.documentElement;
      var max = d.scrollHeight - d.clientHeight;
      var y = window.pageYOffset || d.scrollTop || 0;
      var p = max > 0 ? y / max : 0;
      p = Math.max(0, Math.min(1, p));
      bar.style.transform = "scaleX(" + p.toFixed(4) + ")";
    }
    function queue(){ if(!raf) raf = window.requestAnimationFrame(upd); }
    window.addEventListener("scroll", queue, {passive:true});
    window.addEventListener("resize", queue, {passive:true});
    window.addEventListener("load", queue);
    upd();
  }
})();
"""


def header_html(active="", home=False):
    """상단 광고 고지 + 마스트헤드 + 카테고리 내비게이션."""
    nav = []
    for cid, label in NAV_CATS:
        cls = "is-active" if cid == active else ""
        if home:
            nav.append(f'<button type="button" class="cat-link {cls}" data-filter="{cid}">{e(label)}</button>')
        else:
            cparam = "all" if cid == "all" else cid
            href = "/#latest" if cid in ("all", "urgent") else f"/?cat={cparam}#latest"
            nav.append(f'<a class="cat-link {cls}" href="{href}" data-filter="{cid}">{e(label)}</a>')
    life_cls = "is-active" if active == "life" else ""
    if home:
        nav.append(f'<a class="cat-link {life_cls}" href="#life-news" data-nav="life">생활·돈 뉴스</a>')
    else:
        nav.append(f'<a class="cat-link {life_cls}" href="/#life-news" data-nav="life">생활·돈 뉴스</a>')
    health_cls = "is-active" if active == "health" else ""
    nav.append(f'<a class="cat-link {health_cls}" href="/health/" data-nav="health">건강·영양제</a>')
    sub_cls = "is-active" if active == "subsidy" else ""
    nav.append(f'<a class="cat-link cat-subsidy {sub_cls}" href="/subsidy/">지원금 체크기</a>')

    topline = (
        '<div class="topline"><div class="wrap topline-in">'
        "<span>Ad disclosure · 이 페이지에는 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 받는 링크가 포함됩니다.</span>"
        f"<span class=\"topline-date\">{e(date_kr(UPDATED))} · 매일 오전 9시 업데이트</span>"
        "</div></div>"
    )
    mast = f"""<header class="masthead">
  <div class="wrap">
    <div class="masthead-date">{e(date_kr(UPDATED))} · 매일 오전 9시 업데이트</div>
    <div class="masthead-row">
      <a class="brand" href="/" aria-label="TEMFIND 홈">TEMFIND</a>
      <span class="brand-tag">품절·리셀·소비 트렌드 리포트</span>
      <a class="brand-domain" href="/">temfind.kr</a>
    </div>
  </div>
</header>
<nav class="catnav" aria-label="카테고리">
  <div class="wrap catnav-in">
    {''.join(nav)}
  </div>
</nav>"""
    return topline + "\n" + mast + "\n" + ticker_html()


def ticker_items():
    """속보 티커에 흐를 주요 품절템·생활 뉴스 헤드라인."""
    items = []
    for p in list(reversed(PRODUCTS))[:7]:
        lab = NAV_LABEL.get(CAT_TO_NAV.get(p.get("category", ""), "all"), "")
        attrs = (
            f' data-item-id="{e(p["id"])}" data-item-name="{e(p["name"])}"'
            f' data-item-cat="{e(lab)}"'
        )
        items.append((f"/item/{e(p['id'])}/", card_headline(p), attrs))
    for a in LIFE[:3]:
        attrs = f' data-life-slug="{e(a["slug"])}"'
        items.append((f"/item/{e(a['slug'])}/", a["cardTitle"], attrs))
    return items


def ticker_html():
    items = ticker_items()
    links = "".join(
        f'<a class="tf-ticker-item" href="{href}"{attrs}>{e(text)}</a>'
        for href, text, attrs in items
    )
    links_dup = "".join(
        f'<a class="tf-ticker-item" href="{href}" tabindex="-1"{attrs}>{e(text)}</a>'
        for href, text, attrs in items
    )
    return (
        '<div class="tf-ticker" aria-label="실시간 속보">'
        '<div class="wrap tf-ticker-in">'
        '<span class="tf-ticker-label"><i class="tf-ticker-dot" aria-hidden="true"></i>속보</span>'
        '<div class="tf-ticker-viewport">'
        f'<div class="tf-ticker-track"><div class="tf-ticker-group">{links}</div>'
        f'<div class="tf-ticker-group" aria-hidden="true">{links_dup}</div></div>'
        "</div></div></div>"
    )


FOOTER = f"""<footer class="site-foot">
  <div class="wrap">
    <div class="foot-top">
      <div class="foot-brand">
        <a class="foot-logo" href="/">TEMFIND</a>
        <p>품절된 인기템과 그 자리를 대신할 수 있는 제품을 실제 후기와 가격으로 비교해 정리하는 뉴스·매거진형 리포트입니다.</p>
      </div>
      <nav class="foot-links" aria-label="사이트 안내">
        <a href="/about/">서비스 소개</a>
        <a href="/about/#method">데이터 수집 기준</a>
        <a href="/about/#affiliate">제휴 마케팅(쿠팡 파트너스) 안내</a>
        <a href="/about/#privacy">개인정보처리방침</a>
        <a href="/health/">건강·영양제 저널</a>
        <a href="/subsidy/">지원금 체크기</a>
      </nav>
    </div>
    <p class="foot-note"><b>쿠팡 파트너스 고지</b> 이 페이지에는 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받는 링크가 포함될 수 있습니다. 수수료는 구매자에게 부과되지 않습니다.</p>
    <p class="foot-note"><b>가격·재고 안내</b> 표기된 가격은 {e(UPDATED)} 조사 시점의 판매처 표기 기준이며, 실제 결제 가격과 재고는 달라질 수 있습니다. 제품 정보와 후기 요약은 공개된 판매 페이지·보도·리뷰를 정리한 것으로, 개인의 사용감과 다를 수 있습니다.</p>
    <div class="foot-bottom">
      <span>© 2026 temfind.kr</span>
      <span>TEMFIND · 품절·리셀·소비 트렌드 리포트</span>
    </div>
  </div>
</footer>"""

AD_OBSERVER_JS = """
  function initAdSlots(){
    var slots = document.querySelectorAll('.ad-slot');
    Array.prototype.forEach.call(slots, function(box){
      var ins = box.querySelector('ins.adsbygoogle');
      if(!ins) return;
      function sync(){
        var st = ins.getAttribute('data-ad-status');
        if(st === 'filled') box.classList.add('is-filled');
        else if(st === 'unfilled') box.classList.remove('is-filled');
      }
      if(window.MutationObserver){
        new MutationObserver(sync).observe(ins, {attributes:true, attributeFilter:['data-ad-status']});
      }
      sync();
    });
  }
"""


# ---------------------------------------------------------------- 썸네일


def thumb_html(p, idx, mode="card"):
    kind, text = badge_info(p)
    cr = IMAGES.get(p["id"])
    if mode == "hero":
        if premium_pct(p) > 0:
            kind, text = "premium", f"리셀 프리미엄 +{premium_pct(p)}%"
        elif savings_pct(p) >= 10:
            kind, text = "save", f"대체품 최저가 -{savings_pct(p)}%"
        else:
            kind, text = "status", p.get("statusLabel", "")
    badge = f'<span class="badge badge-{kind}">{e(text)}</span>'
    if cr:
        cls = "thumb photo" + (" hero-thumb" if mode == "hero" else "")
        return (
            f'<div class="{cls}">'
            f'<img src="/images/{e(cr["file"])}" alt="{e(cr.get("alt", p["name"]))}" loading="lazy" decoding="async" />'
            f"{badge}</div>"
        )
    tone = TONES.get(p.get("category", ""), "tone-navy")
    cls = f"thumb ed {tone}" + (" hero-thumb" if mode == "hero" else "")
    return (
        f'<div class="{cls}">'
        f"{badge}"
        f'<span class="ed-no">No.{idx + 1:02d}</span>'
        f'<div class="ed-body"><span class="ed-brand">{e(p.get("brand", ""))}</span>'
        f'<span class="ed-name">{e(short_name(p))}</span></div>'
        f'<div class="ed-foot"><span>TEMFIND REPORT</span><span>{e(NAV_LABEL.get(CAT_TO_NAV.get(p.get("category", ""), "all"), ""))}</span></div>'
        f"</div>"
    )


def credit_caption(p):
    cr = IMAGES.get(p["id"])
    if not cr:
        return ""
    extra = f' · {e(cr["edited"])}' if cr.get("edited") else ""
    return (
        f'<figcaption class="photo-credit">사진: <a href="{e(cr["source"])}" target="_blank" rel="noopener nofollow">{e(cr["creator"])}</a>'
        f' · <a href="{e(cr["licenseUrl"])}" target="_blank" rel="noopener nofollow">{e(cr["license"])}</a>{extra}</figcaption>'
    )


# ---------------------------------------------------------------- 메인 페이지


def pick_lead_ranking():
    def norm(s):
        return re.sub(r"[\s()\[\]·\-–]+", "", str(s))
    def matches(name_norm, key):
        return bool(key) and (key in name_norm or (len(key) >= 5 and key[:5] in name_norm))
    matched = []
    for t in D.get("trending", []):
        key = norm(t)
        for p in PRODUCTS:
            if matches(norm(p["name"]), key) and p not in matched:
                matched.append(p)
                break
    lead = matched[1] if len(matched) > 1 else PRODUCTS[-1]
    ranking = [p for p in matched if p["id"] != lead["id"]][:4]
    if len(ranking) < 4:
        for p in reversed(PRODUCTS):
            if p["id"] != lead["id"] and p not in ranking:
                ranking.append(p)
            if len(ranking) == 4:
                break
    return lead, ranking


def news_card(p, newest_order):
    """newest_order: 0 = 가장 최근 기사"""
    cat = CAT_TO_NAV.get(p["category"], "all")
    urgent = "1" if p["status"] in ("soldout", "impossible") else "0"
    low = min_price(p)
    prem = premium_pct(p)
    sav = savings_pct(p)
    search = " ".join([p.get("name", ""), p.get("brand", ""), p.get("oneLine", ""), " ".join(p.get("keywords", []))]).lower()
    nav_label = NAV_LABEL.get(cat, "")
    return (
        f'<article class="news-card" data-id="{e(p["id"])}" data-cat="{cat}" data-urgent="{urgent}" '
        f'data-price="{low}" data-premium="{prem}" data-savings="{sav}" data-order="{newest_order}" '
        f'data-search="{e(search)}" data-reveal>'
        f'<a class="news-card-link" href="/item/{e(p["id"])}/" data-item-id="{e(p["id"])}" '
        f'data-item-name="{e(p["name"])}" data-item-cat="{e(nav_label)}">'
        f'{thumb_html(p, len(PRODUCTS) - newest_order - 1)}'
        '<div class="news-card-body">'
        f'<div class="news-card-kicker"><span class="k-cat">{e(nav_label)}</span><span class="k-dot">·</span><span>{e(date_dot(UPDATED))}</span></div>'
        f'<h3 class="news-card-title">{e(card_headline(p))}</h3>'
        f'<p class="news-card-line">{e(p["oneLine"])}</p>'
        '<div class="news-card-meta">'
        f'<span class="price-accent">대체품 최저 {won(low)}원</span>'
        f'<span class="meta-sep">|</span><span>{e(p.get("brand", ""))}</span>'
        "</div></div></a></article>"
    )


def lead_markup(lead, ranking):
    prem = premium_pct(lead)
    sav = savings_pct(lead)
    low = min_price(lead)
    lead_cat = NAV_LABEL.get(CAT_TO_NAV.get(lead["category"], "all"), "")
    if prem > 0:
        kick = f"속보 · 웃돈 +{prem}%"
    elif sav >= 10:
        kick = f"속보 · 대체품 최저가 -{sav}%"
    else:
        kick = f"속보 · {short_status(lead)}"
    deck = f"{lead['oneLine']} {first_sentence(lead.get('soldOutReason', ''), 95)}"
    rank_rows = []
    for i, p in enumerate(ranking):
        rc = NAV_LABEL.get(CAT_TO_NAV.get(p["category"], "all"), "")
        rank_rows.append(
            f'<li><a href="/item/{e(p["id"])}/" data-item-id="{e(p["id"])}" data-item-name="{e(p["name"])}" data-item-cat="{e(rc)}">'
            f'<span class="rank-num">{i + 1:02d}</span>'
            f'<span class="rank-body"><span class="rank-cat">{e(rc)}</span>'
            f'<strong class="rank-title">{e(card_headline(p))}</strong>'
            f'<span class="rank-sub">{e(p["oneLine"])}</span></span></a></li>'
        )
    return f"""<section class="wrap lead-sec" id="top-story">
  <div class="sec-head">
    <h2>오늘의 주요 기사</h2>
    <span class="sec-line"></span>
    <span class="sec-date">{e(date_dot(UPDATED))} {e(date_kr(UPDATED).split(" ")[-1])}</span>
  </div>
  <div class="lead-grid">
    <article class="lead-story" data-reveal>
      <a href="/item/{e(lead["id"])}/" class="lead-link" data-item-id="{e(lead["id"])}" data-item-name="{e(lead["name"])}" data-item-cat="{e(lead_cat)}">
        <div class="lead-thumb-wrap">
          {thumb_html(lead, len(PRODUCTS) - 1, "hero")}
        </div>
        <h3 class="lead-title">{e(headline(lead))}</h3>
        <p class="lead-deck">{e(deck)}</p>
        <div class="lead-meta"><span>{e(lead_cat)}</span><span class="meta-sep">|</span><span>{e(date_dot(UPDATED))} 09:00</span><span class="meta-sep">|</span><span>대체품 최저 {won(low)}원</span></div>
      </a>
    </article>
    <aside class="rank-box" aria-label="많이 본 품절 뉴스" data-reveal>
      <h3 class="rank-head">많이 본 품절 뉴스</h3>
      <ol class="rank-list">{''.join(rank_rows)}</ol>
    </aside>
  </div>
</section>"""


def subsidy_promo():
    return """<section class="wrap promo-sec" aria-label="지원금 체크기" data-reveal>
  <a class="subsidy-promo" href="/subsidy/" data-subsidy-cta="banner">
    <div class="promo-copy">
      <span class="promo-kicker">지원금·환급금 10초 체크</span>
      <h3>재미로 눌러보는 내 지원금·환급금 10초 체크 <span class="promo-count">18개 제도</span></h3>
      <p>나이·지역·상태·관심사 4가지만 고르면 2026년 실제 시행 중인 지원금과 공식 신청 링크를 바로 모아드립니다.</p>
    </div>
    <span class="promo-cta">내 지원금 확인하기 <span class="arrow" aria-hidden="true">→</span></span>
  </a>
</section>"""


def life_cards():
    cards = []
    for a in LIFE:
        cards.append(
            f'<article class="life-card" data-reveal>'
            f'<a href="/item/{e(a["slug"])}/" data-life-slug="{e(a["slug"])}">'
            f'<div class="life-top"><span class="life-kicker">생활·돈 뉴스</span><span class="life-cat">{e(a.get("category", ""))}</span></div>'
            f'<h3>{e(a["cardTitle"])}</h3>'
            f'<p>{e(a["summary"])}</p>'
            f'<div class="life-foot"><span>{e(date_dot(UPDATED))} · 읽기 {a.get("readMinutes", 3)}분</span><span class="life-go">기사 읽기 <span class="arrow" aria-hidden="true">→</span></span></div>'
            f"</a></article>"
        )
    return f"""<section class="wrap life-sec" id="life-news">
  <div class="sec-head">
    <h2>생활·돈 뉴스</h2>
    <span class="sec-line"></span>
    <a class="sec-more" href="/subsidy/">내 지원금 10초 체크하기 <span class="arrow" aria-hidden="true">→</span></a>
  </div>
  <div class="life-grid">{''.join(cards)}</div>
</section>"""


def feed_section():
    cards = "".join(news_card(p, len(PRODUCTS) - 1 - i) for i, p in enumerate(reversed(PRODUCTS)))
    chips = ['<button type="button" class="feed-chip is-active" data-filter="all">전체</button>']
    chips += [f'<button type="button" class="feed-chip" data-filter="{cid}">{e(label)}</button>' for cid, label in NAV_CATS if cid != "all"]
    return f"""<section class="wrap feed-sec" id="latest">
  <div class="sec-head">
    <h2>최신 품절·대체품 기사</h2>
    <span class="sec-line"></span>
    <span class="sec-count" id="feedCount">전체 {len(PRODUCTS)}건</span>
  </div>
  <div class="feed-tools">
    <form class="feed-search" role="search" onsubmit="return false;">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5 21 21"/></svg>
      <input id="q" type="search" placeholder="상품명·브랜드·키워드로 검색 (예: 포켓몬 카드, 젤다, 에어랩)" aria-label="기사 검색" autocomplete="off" />
    </form>
    <div class="feed-sorts" role="group" aria-label="정렬">
      <button type="button" class="sort-btn is-active" data-sort="new">최신순</button>
      <button type="button" class="sort-btn" data-sort="price">최저가순</button>
      <button type="button" class="sort-btn" data-sort="premium">웃돈순</button>
    </div>
  </div>
  <div class="feed-chips" id="feedChips" role="group" aria-label="카테고리 필터">{''.join(chips)}</div>
  <div class="news-grid" id="newsGrid">{cards}</div>
  <p class="feed-empty" id="feedEmpty" hidden>검색 조건에 맞는 기사가 없습니다. 다른 키워드나 카테고리를 선택해 보세요.</p>
</section>"""


def alt_index_section():
    groups = []
    for p in PRODUCTS:
        rows = []
        for a in p["alternatives"]:
            href = coupang_url(a)
            rows.append(
                "<li>"
                f'<span class="nm"><b>{e(a["brand"])}</b> {e(a["name"])}'
                f'<em>{e(a.get("point", ""))}</em></span>'
                f'<span class="pr"><b>{e(a["price"])}</b>'
                f'<a href="{e(href)}" target="_blank" rel="sponsored nofollow noopener">쿠팡에서 보기</a></span>'
                "</li>"
            )
        groups.append(
            '<article class="alt-group" data-reveal>'
            f'<h3><a href="/item/{e(p["id"])}/">{e(p["name"])}</a>'
            f'<span>대체품 {len(p["alternatives"])}</span></h3>'
            f'<p class="alt-group-note">{e(p["oneLine"])}</p>'
            f'<ul class="altl">{"".join(rows)}</ul>'
            "</article>"
        )
    return f"""<section class="wrap altindex-sec" id="alternatives">
  <div class="sec-head">
    <h2>대체품 {TOTAL_ALTS}가지 전체 목록</h2>
    <span class="sec-line"></span>
    <span class="sec-count">품절템 {len(PRODUCTS)}종 × 대체품 3종</span>
  </div>
  <p class="altindex-lead">품절·구하기 힘든 템 {len(PRODUCTS)}종마다 실제 후기로 고른 대체품 3가지를 가격과 한 줄 평으로 정리했습니다. 제품명을 누르면 품절 이유와 장단점 비교 기사로 이동합니다.</p>
  <div class="alt-groups">{''.join(groups)}</div>
</section>"""


HOME_JS = r"""
(function(){
  "use strict";
  var DATA = window.TEMFIND_DATA;
  function track(name, params){
    try { if (typeof window.gtag === "function") window.gtag("event", name, params || {}); } catch(e){}
  }
  /* ---------- 광고 슬롯: 채워졌을 때만 표시 ---------- */
  function initAdSlots(){
    var slots = document.querySelectorAll(".ad-slot");
    Array.prototype.forEach.call(slots, function(box){
      var ins = box.querySelector("ins.adsbygoogle");
      if(!ins) return;
      function sync(){
        var st = ins.getAttribute("data-ad-status");
        if(st === "filled") box.classList.add("is-filled");
        else if(st === "unfilled") box.classList.remove("is-filled");
      }
      if(window.MutationObserver){
        new MutationObserver(sync).observe(ins, {attributes:true, attributeFilter:["data-ad-status"]});
      }
      sync();
    });
  }
  initAdSlots();

  /* ---------- 기사 피드: 검색·카테고리·정렬 ---------- */
  var grid = document.getElementById("newsGrid");
  if(grid){
    var cards = Array.prototype.slice.call(grid.querySelectorAll(".news-card"));
    var empty = document.getElementById("feedEmpty");
    var countEl = document.getElementById("feedCount");
    var state = { q:"", cat:"all", sort:"new" };
    try {
      var p = new URLSearchParams(location.search);
      if(p.get("cat")) state.cat = p.get("cat");
    } catch(e){}

    function apply(){
      var q = state.q.trim().toLowerCase();
      var visible = [];
      cards.forEach(function(c){
        var catOk = state.cat === "all" ||
          (state.cat === "urgent" ? c.getAttribute("data-urgent") === "1" : c.getAttribute("data-cat") === state.cat);
        var qOk = !q || (c.getAttribute("data-search") || "").indexOf(q) !== -1;
        var show = catOk && qOk;
        c.hidden = !show;
        if(show) visible.push(c);
      });
      visible.sort(function(a,b){
        if(state.sort === "price") return (+a.getAttribute("data-price")) - (+b.getAttribute("data-price"));
        if(state.sort === "premium"){
          var d = (+b.getAttribute("data-premium")) - (+a.getAttribute("data-premium"));
          if(d !== 0) return d;
          return (+b.getAttribute("data-savings")) - (+a.getAttribute("data-savings"));
        }
        return (+a.getAttribute("data-order")) - (+b.getAttribute("data-order"));
      });
      visible.forEach(function(c){ grid.appendChild(c); });
      if(empty) empty.hidden = visible.length > 0;
      if(countEl){
        var label = state.cat === "all" ? "전체" : (document.querySelector('.feed-chip[data-filter="' + state.cat + '"]') || {}).textContent || "";
        countEl.textContent = (q ? "검색 결과 " : label + " ") + visible.length + "건";
      }
    }
    function setCat(cat, fromNav){
      state.cat = cat;
      Array.prototype.forEach.call(document.querySelectorAll("[data-filter]"), function(el){
        var on = el.getAttribute("data-filter") === cat;
        if(el.classList.contains("cat-link") || el.classList.contains("feed-chip")) el.classList.toggle("is-active", on);
      });
      apply();
      if(fromNav){
        var latest = document.getElementById("latest");
        if(latest) latest.scrollIntoView({behavior:"smooth", block:"start"});
      }
    }
    Array.prototype.forEach.call(document.querySelectorAll(".catnav [data-filter]"), function(btn){
      btn.addEventListener("click", function(){
        track("filter_category", {category: btn.getAttribute("data-filter"), source:"nav"});
        setCat(btn.getAttribute("data-filter"), true);
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll(".feed-chip"), function(btn){
      btn.addEventListener("click", function(){
        track("filter_category", {category: btn.getAttribute("data-filter"), source:"feed"});
        setCat(btn.getAttribute("data-filter"), false);
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll(".sort-btn"), function(btn){
      btn.addEventListener("click", function(){
        state.sort = btn.getAttribute("data-sort");
        Array.prototype.forEach.call(document.querySelectorAll(".sort-btn"), function(b){
          b.classList.toggle("is-active", b === btn);
        });
        apply();
      });
    });
    var qInput = document.getElementById("q");
    if(qInput){
      qInput.addEventListener("input", function(){ state.q = qInput.value; apply(); });
    }
    // URL ?cat= 파라미터로 들어온 경우 내비/칩 활성 상태 동기화
    if(state.cat !== "all") setCat(state.cat, false);
    else apply();

    // 기사 클릭 추적
    Array.prototype.forEach.call(document.querySelectorAll("a[data-item-id]"), function(a){
      a.addEventListener("click", function(){
        track("article_click", {
          item_id: a.getAttribute("data-item-id"),
          item_name: a.getAttribute("data-item-name") || "",
          category: a.getAttribute("data-item-cat") || "",
          page_type: "home"
        });
      });
    });
  }

  /* ---------- 지원금 프로모션·생활/돈 뉴스 클릭 추적 ---------- */
  Array.prototype.forEach.call(document.querySelectorAll("[data-subsidy-cta]"), function(a){
    a.addEventListener("click", function(){
      track("subsidy_banner_click", { placement: a.getAttribute("data-subsidy-cta") || "banner", page_type:"home" });
    });
  });
  Array.prototype.forEach.call(document.querySelectorAll("a[data-life-slug]"), function(a){
    a.addEventListener("click", function(){
      track("article_click", { item_id: a.getAttribute("data-life-slug"), page_type:"home", category:"생활·돈 뉴스" });
    });
  });
})();
"""


def build_index():
    lead, ranking = pick_lead_ranking()
    desc = (
        f"{short_name(lead)} 품절·시세부터 총 {len(PRODUCTS)}종의 품절·인기템과 실제 후기로 고른 대체품 "
        f"{TOTAL_ALTS}가지를 가격·유사도·장단점으로 비교하는 TEMFIND 품절·리셀·소비 트렌드 리포트. "
        "생활·돈 뉴스와 지원금·환급금 10초 체크기도 함께 제공합니다."
    )
    keywords = "품절템, 대체품, 품절 대란, 리셀가, 소비 트렌드, " + ", ".join(D.get("trending", []))
    ld = json.dumps({
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "TEMFIND",
        "alternateName": "템찾기",
        "url": SITE + "/",
        "description": "품절·리셀·소비 트렌드 리포트. 품절 인기템과 대체품 비교.",
        "inLanguage": "ko-KR",
    }, ensure_ascii=False)
    extra = '<script type="application/ld+json">' + ld + "</script>"

    body = f"""{header_html(active="all", home=True)}
<main id="main">
<div class="wrap ad-wrap">{ad_slot("top", "ad-banner")}</div>
{lead_markup(lead, ranking)}
{subsidy_promo()}
{life_cards()}
{feed_section()}
<div class="wrap ad-wrap">{ad_slot("mid", "ad-banner")}</div>
{alt_index_section()}
</main>
{FOOTER}
<script src="/data.js?v=20270102"></script>
<script>{HOME_JS}</script>"""
    out = page(
        "TEMFIND — 품절·리셀·소비 트렌드 리포트",
        desc,
        SITE + "/",
        body,
        extra,
        keywords=keywords,
    )
    open(INDEX, "w", encoding="utf-8").write(out)
    print("index.html 생성:", len(PRODUCTS), "개 기사 카드")


# ---------------------------------------------------------------- 기사 페이지 (품절템)


def related_items(p, n=4):
    cat = p["category"]
    same = [q for q in reversed(PRODUCTS) if q["id"] != p["id"] and q["category"] == cat]
    others = [q for q in reversed(PRODUCTS) if q["id"] != p["id"] and q["category"] != cat]
    trend = []
    def norm(s):
        return re.sub(r"[\s()\[\]·\-–]+", "", str(s))
    for t in D.get("trending", []):
        key = norm(t)
        for q in PRODUCTS:
            if q["id"] != p["id"] and (key in norm(q["name"]) or (len(key) >= 5 and key[:5] in norm(q["name"]))) and q not in trend:
                trend.append(q)
    out = []
    for q in same + trend + others:
        if q["id"] != p["id"] and q not in out:
            out.append(q)
        if len(out) == n:
            break
    return out[:n]


def sidebar_html(related):
    rows = []
    for q in related:
        rc = NAV_LABEL.get(CAT_TO_NAV.get(q.get("category", "all"), "all"), "")
        rows.append(
            f'<li><a href="/item/{e(q["id"])}/">'
            f'<span class="side-cat">{e(rc)}</span>'
            f'<strong>{e(card_headline(q))}</strong>'
            f'<span class="side-sub">{e(first_sentence(q.get("oneLine", ""), 54))}</span>'
            "</a></li>"
        )
    return f"""<aside class="article-side">
  {ad_slot("side-top", "ad-side")}
  <div class="side-box" data-reveal>
    <h3>함께 보면 좋은 기사</h3>
    <ul class="side-list">{''.join(rows)}</ul>
  </div>
  {ad_slot("side-bottom", "ad-side")}
</aside>"""


def related_coupang_html(p):
    rp = p.get("relatedCoupang") or {}
    url = (rp.get("affiliateUrl") or "").strip()
    if not re.match(r"^https?://", url):
        return ""
    name = rp.get("name", "")
    kicker = rp.get("kicker") or "관련 상품 · 쿠팡"
    note = rp.get("note", "")
    cta = rp.get("cta") or "쿠팡에서 보기"
    note_html = f'<span class="related-buy-note">{e(note)}</span>' if note else ""
    return f'''<section class="article-sec related-buy-sec" id="related-coupang" data-reveal>
      <h2>대체품 외 관련 상품</h2>
      <div class="related-buy">
        <div class="related-buy-main">
          <span class="related-buy-kicker">{e(kicker)}</span>
          <strong class="related-buy-name">{e(name)}</strong>
          {note_html}
        </div>
        <a class="alt-cta" href="{e(url)}" target="_blank" rel="sponsored nofollow noopener" data-alt="{e(name)}">{e(cta)} <span class="arrow" aria-hidden="true">→</span></a>
      </div>
    </section>'''


def alt_row(p, a, idx, orig):
    href = coupang_url(a)
    sav = alt_savings_pct(p, a)
    sav_html = f'<span class="alt-save">-{sav}% 절약</span>' if sav >= 5 else ""
    pros = "".join(f"<li>{e(x)}</li>" for x in a.get("pros", []))
    cons = "".join(f"<li>{e(x)}</li>" for x in a.get("cons", []))
    return f"""<article class="alt-row" data-reveal>
  <div class="alt-thumb" aria-hidden="true"><span>추천</span><b>{a.get("rank", idx + 1)}</b></div>
  <div class="alt-main">
    <div class="alt-brand">{e(a["brand"])}</div>
    <h3 class="alt-name">{e(a["name"])}</h3>
    <div class="alt-price-line">
      <b class="alt-price">{e(a["price"])}</b>
      {sav_html}
      <span class="alt-sim">유사도 <b>{a["similarity"]}%</b><span class="sim-bar"><i style="width:{a["similarity"]}%"></i></span></span>
    </div>
    <p class="alt-point">{e(a.get("point", ""))}</p>
    <p class="alt-review">{e(a.get("reviewSummary", ""))}</p>
    <div class="alt-pc">
      <div><span class="pc-h">장점</span><ul class="pros">{pros}</ul></div>
      <div><span class="pc-h">단점</span><ul class="cons">{cons}</ul></div>
    </div>
    <p class="alt-basis">{e(a.get("priceBasis", ""))}</p>
  </div>
  <div class="alt-cta-wrap">
    <a class="alt-cta" href="{e(href)}" data-alt="{e(a['brand'] + ' ' + a['name'])}" target="_blank" rel="sponsored nofollow noopener">최저가 보기 <span class="arrow" aria-hidden="true">→</span></a>
  </div>
</article>"""


def item_page(p, idx):
    url = f"{SITE}/item/{p['id']}/"
    sn = short_name(p)
    title = f"{sn} {p['statusLabel']} — 대체품 3종 비교 | TEMFIND"
    desc = f"{p['oneLine']} {first_sentence(p.get('soldOutReason', ''), 90)} 대체품 3종의 가격·유사도·장단점을 비교했습니다."
    nav_cat = CAT_TO_NAV.get(p["category"], "all")
    nav_label = NAV_LABEL.get(nav_cat, "")
    status_word = "속보" if p["status"] in ("soldout", "impossible") else "품절"
    prem = premium_pct(p)
    sav = savings_pct(p)
    low = min_price(p)
    alts = p.get("alternatives", [])
    alt0 = alts[0] if alts else {"brand": "", "name": "", "point": ""}

    # 핵심 3줄 요약
    b1 = first_sentence(p.get("soldOutReason", ""), 105)
    if prem > 0:
        b2 = f"정가 {p['price']} 대비 리셀·시세 웃돈이 최대 +{prem}%까지 붙었습니다. 대체품 3종 최저가는 {won(low)}원입니다."
    elif sav >= 10:
        b2 = f"정가 {p['price']} · 대체품 3종 최저가는 {won(low)}원으로 정가 대비 {sav}% 절약됩니다."
    else:
        b2 = f"정가 {p['price']} · 대체품 3종 최저가는 {won(low)}원입니다."
    b3 = f"추천 1순위는 {alt0.get('brand', '')} {alt0.get('name', '')}. {alt0.get('point', '')}"
    if len(b3) > 120:
        b3 = b3[:119].rstrip() + "…"

    srcs = "".join(
        f'<li><a href="{e(s["url"])}" target="_blank" rel="noopener nofollow">{e(s["label"])}</a></li>'
        for s in p.get("sources", [])
    )
    alt_rows = "".join(alt_row(p, a, i, p) for i, a in enumerate(alts))
    _rel_html = related_coupang_html(p)
    related_block = ("\n    " + _rel_html) if _rel_html else ""
    related = related_items(p, 4)
    side = sidebar_html(related)

    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "TEMFIND", "item": f"{SITE}/"},
                    {"@type": "ListItem", "position": 2, "name": p["name"], "item": url},
                ],
            },
            {
                "@type": "NewsArticle",
                "headline": headline(p),
                "description": p["oneLine"],
                "datePublished": UPDATED,
                "dateModified": UPDATED,
                "inLanguage": "ko-KR",
                "author": {"@type": "Organization", "name": "TEMFIND 리서치팀"},
                "publisher": {"@type": "Organization", "name": "TEMFIND", "url": SITE + "/"},
                "mainEntityOfPage": url,
            },
        ],
    }
    extra = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False) + "</script>"
    cr = IMAGES.get(p["id"])
    og_img = f"{SITE}/images/{cr['file']}" if cr else ""
    credit = credit_caption(p)

    body = f"""{header_html(active=nav_cat, home=False)}
<div class="read-progress" aria-hidden="true"><i></i></div>
<main id="main" class="article-main">
<div class="wrap article-grid">
  <article class="article">
    <nav class="crumb" aria-label="위치">
      <a href="/">TEMFIND</a><span>›</span><a href="/?cat={nav_cat}#latest">{e(nav_label)}</a><span>›</span>
      <span aria-current="page">{e(sn)}</span>
    </nav>
    <header class="article-head">
      <span class="kicker-pill">{e(nav_label)} {e(status_word)}</span>
      <h1>{e(headline(p))}</h1>
      <div class="article-meta">
        <span>{e(date_dot(UPDATED))} 09:00 갱신</span><span class="meta-sep">|</span>
        <span>TEMFIND 리서치팀</span><span class="meta-sep">|</span>
        <span>가격 기준: 판매처 표기 가격</span>
      </div>
      <p class="article-fullname">{e(p['brand'])} · {e(p['name'])}</p>
    </header>
    {ad_slot("article-top", "ad-banner")}
    <figure class="article-figure" data-reveal>
      {thumb_html(p, idx, "hero")}
      {credit}
    </figure>
    <p class="article-deck">{e(p["oneLine"])}</p>
    <aside class="key-box" aria-label="핵심 3줄 요약" data-reveal>
      <h2>핵심 3줄 요약</h2>
      <ul>
        <li>{e(b1)}</li>
        <li>{e(b2)}</li>
        <li>{e(b3)}</li>
      </ul>
    </aside>
    <section class="article-sec" id="why" data-reveal>
      <h2>왜 품절됐고, 가격은 얼마나 뛰었나</h2>
      {paragraphize(p.get("soldOutReason", ""), 2)}
      <div class="fact-grid">
        <div><span>브랜드</span><b>{e(p["brand"])}</b></div>
        <div><span>판매가</span><b>{e(p["price"])}</b></div>
        <div class="wide"><span>구성·기준</span><b>{e(p.get("priceUnit", "-"))}</b></div>
        <div class="wide"><span>가격 메모</span><b>{e(p.get("priceCompare", "-"))}</b></div>
        <div><span>대체품 최저</span><b class="accent">{won(low)}원</b></div>
        <div><span>조사 기준일</span><b>{e(UPDATED)}</b></div>
      </div>
    </section>
    <section class="article-sec" id="why-hot" data-reveal>
      <h2>이 제품이 인기인 이유</h2>
      {paragraphize(p.get("whyHot", ""), 2)}
    </section>
    <section class="article-sec" id="caution" data-reveal>
      <h2>사기 전에 알아둘 점</h2>
      {paragraphize(p.get("caution", ""), 2)}
    </section>
    {ad_slot("article-mid", "ad-banner")}
    <section class="article-sec alt-sec" id="alternatives" data-reveal>
      <h2>지금 바로 살 수 있는 대체품 {len(alts)}종 비교</h2>
      <p class="sec-note">아래 가격은 {e(UPDATED)} 조사 시점의 판매처 표기 가격이며, 각 대체품에 가격 출처를 함께 적었습니다. 쿠폰·카드 할인에 따라 결제 금액은 달라질 수 있습니다. ‘유사도’는 성분·사양·용도가 원본과 얼마나 겹치는지를 정리한 편집 점수이며, 제품 성능 등급이 아닙니다.</p>
      <div class="alt-list">{alt_rows}</div>
    </section>{related_block}
    <section class="article-sec src-sec" id="sources" data-reveal>
      <h2>이 기사의 출처</h2>
      <ul class="src">{srcs}</ul>
      <p class="item-note">제품 정보와 후기 요약은 위 공개 자료와 판매 페이지의 리뷰를 정리한 것이며, 개인의 사용감과 다를 수 있습니다.</p>
    </section>
    <p class="partner-note">※ 이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다. 구매자에게 별도 수수료가 부과되지는 않습니다.</p>
  </article>
  {side}
</div>
<script>
(function () {{
  var ID = {json.dumps(p['id'])}, NAME = {json.dumps(p['name'], ensure_ascii=False)};
  try {{
    if (typeof gtag === "function") gtag("event", "view_item_modal", {{
      item_id: ID, item_name: NAME, category: {json.dumps(p['category'])}, page_type: "item"
    }});
  }} catch (err) {{}}
  Array.prototype.forEach.call(document.querySelectorAll("a.alt-cta"), function (a, i) {{
    a.addEventListener("click", function () {{
      try {{
        gtag("event", "coupang_click", {{
          item_id: ID, item_name: NAME, alt_name: a.getAttribute("data-alt") || "",
          alt_rank: i + 1, page_type: "item"
        }});
      }} catch (err) {{ /* 측정 실패가 이동을 막지 않게 */ }}
    }});
  }});
  function initAdSlots(){{
    Array.prototype.forEach.call(document.querySelectorAll(".ad-slot"), function(box){{
      var ins = box.querySelector("ins.adsbygoogle");
      if(!ins) return;
      function sync(){{
        var st = ins.getAttribute("data-ad-status");
        if(st === "filled") box.classList.add("is-filled");
        else if(st === "unfilled") box.classList.remove("is-filled");
      }}
      if(window.MutationObserver) new MutationObserver(sync).observe(ins, {{attributes:true, attributeFilter:["data-ad-status"]}});
      sync();
    }});
  }}
  initAdSlots();
}})();
</script>
</main>
{FOOTER}"""
    return page(title, desc, url, body, extra, body_class="article-page", keywords=", ".join(p.get("keywords", [])[:12]), og_type="article", og_image=og_img)


# ---------------------------------------------------------------- 생활·돈 뉴스 기사


def life_page(a, idx):
    url = f"{SITE}/item/{a['slug']}/"
    title = f"{a['title']} | TEMFIND 생활·돈 뉴스"
    desc = a["summary"]
    secs = []
    for s in a.get("sections", []):
        paras = "".join(f"<p>{e(x)}</p>" for x in s.get("paragraphs", []))
        secs.append(f'<section class="article-sec" data-reveal><h2>{e(s["heading"])}</h2>{paras}</section>')
    chk = a.get("checklist")
    chk_html = ""
    if chk:
        items = "".join(f"<li>{e(x)}</li>" for x in chk.get("items", []))
        chk_html = f'<aside class="check-box" data-reveal><h2>{e(chk["heading"])}</h2><ul>{items}</ul></aside>'
    keys = "".join(f"<li>{e(x)}</li>" for x in a.get("keyPoints", []))
    srcs = "".join(
        f'<li><a href="{e(s["url"])}" target="_blank" rel="noopener nofollow">{e(s["label"])}</a></li>'
        for s in a.get("sources", [])
    )
    rel_life = [x for x in LIFE if x["slug"] != a["slug"]]
    rel_prod = [BY_ID[pid] for pid in ("cos-trullo-oversized-flap", "nothing-ear-note", "ps5-pro", "lloyd-awesome-oval-stone") if pid in BY_ID]
    rel_rows = []
    for x in rel_life[:2]:
        rel_rows.append(
            f'<li><a href="/item/{e(x["slug"])}/"><span class="side-cat">생활·돈 뉴스</span>'
            f'<strong>{e(x["cardTitle"])}</strong><span class="side-sub">{e(first_sentence(x["summary"], 54))}</span></a></li>'
        )
    for q in rel_prod[:2]:
        rc = NAV_LABEL.get(CAT_TO_NAV.get(q["category"], "all"), "")
        rel_rows.append(
            f'<li><a href="/item/{e(q["id"])}/"><span class="side-cat">{e(rc)}</span>'
            f'<strong>{e(card_headline(q))}</strong><span class="side-sub">{e(first_sentence(q["oneLine"], 54))}</span></a></li>'
        )
    side = f"""<aside class="article-side">
  {ad_slot("side-top", "ad-side")}
  <div class="side-box" data-reveal>
    <h3>함께 보면 좋은 기사</h3>
    <ul class="side-list">{''.join(rel_rows)}</ul>
  </div>
  {ad_slot("side-bottom", "ad-side")}
</aside>"""

    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "TEMFIND", "item": f"{SITE}/"},
                    {"@type": "ListItem", "position": 2, "name": a["title"], "item": url},
                ],
            },
            {
                "@type": "NewsArticle",
                "headline": a["title"],
                "description": a["summary"],
                "datePublished": UPDATED,
                "dateModified": UPDATED,
                "inLanguage": "ko-KR",
                "author": {"@type": "Organization", "name": "TEMFIND 리서치팀"},
                "publisher": {"@type": "Organization", "name": "TEMFIND", "url": SITE + "/"},
                "mainEntityOfPage": url,
            },
        ],
    }
    extra = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False) + "</script>"

    body = f"""{header_html(active="life", home=False)}
<div class="read-progress" aria-hidden="true"><i></i></div>
<main id="main" class="article-main">
<div class="wrap article-grid">
  <article class="article">
    <nav class="crumb" aria-label="위치">
      <a href="/">TEMFIND</a><span>›</span><a href="/#life-news">생활·돈 뉴스</a><span>›</span>
      <span aria-current="page">{e(a.get("category", ""))}</span>
    </nav>
    <header class="article-head">
      <span class="kicker-pill">생활·돈 뉴스 · {e(a.get("category", ""))}</span>
      <h1>{e(a["title"])}</h1>
      <div class="article-meta">
        <span>{e(date_dot(UPDATED))} 09:00 갱신</span><span class="meta-sep">|</span>
        <span>TEMFIND 리서치팀</span><span class="meta-sep">|</span>
        <span>읽기 {a.get("readMinutes", 3)}분</span>
      </div>
    </header>
    {ad_slot("article-top", "ad-banner")}
    <div class="life-hero" aria-hidden="true" data-reveal>
      <span class="life-hero-kicker">TEMFIND · 생활·돈 뉴스</span>
      <span class="life-hero-title">{e(a["title"])}</span>
      <span class="life-hero-date">{e(date_dot(UPDATED))}</span>
    </div>
    <p class="article-deck">{e(a["deck"])}</p>
    <aside class="key-box" aria-label="핵심 요약" data-reveal>
      <h2>핵심 요약</h2>
      <ul>{keys}</ul>
    </aside>
    {''.join(secs)}
    {chk_html}
    {ad_slot("article-mid", "ad-banner")}
    <a class="subsidy-cta-box" href="/subsidy/" data-subsidy-cta="article" data-reveal>
      <span class="subsidy-cta-kicker">내 조건으로 확인해 보세요</span>
      <strong>내 조건으로 지원금 10초 체크하기 <span class="arrow" aria-hidden="true">→</span></strong>
      <span class="subsidy-cta-sub">나이·지역·상태·관심사 4가지만 고르면 18개 제도 중 받을 수 있는 지원금과 공식 신청 링크를 바로 보여드립니다.</span>
    </a>
    <section class="article-sec src-sec" data-reveal>
      <h2>이 기사의 출처</h2>
      <ul class="src">{srcs}</ul>
      <p class="item-note">본 기사는 공공기관 공식 안내와 보도 자료를 바탕으로 정리한 정보이며, 신청 전 공식 사이트에서 최신 내용을 확인해 주세요.</p>
    </section>
    <p class="partner-note">※ 이 페이지에는 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 제공받는 링크가 포함될 수 있습니다.</p>
  </article>
  {side}
</div>
<script>
(function () {{
  function initAdSlots(){{
    Array.prototype.forEach.call(document.querySelectorAll(".ad-slot"), function(box){{
      var ins = box.querySelector("ins.adsbygoogle");
      if(!ins) return;
      function sync(){{
        var st = ins.getAttribute("data-ad-status");
        if(st === "filled") box.classList.add("is-filled");
        else if(st === "unfilled") box.classList.remove("is-filled");
      }}
      if(window.MutationObserver) new MutationObserver(sync).observe(ins, {{attributes:true, attributeFilter:["data-ad-status"]}});
      sync();
    }});
  }}
  initAdSlots();
  Array.prototype.forEach.call(document.querySelectorAll("[data-subsidy-cta]"), function(a){{
    a.addEventListener("click", function(){{
      try {{ gtag("event", "subsidy_banner_click", {{ placement:"article", page_type:"life_article" }}); }} catch(e){{}}
    }});
  }});
}})();
</script>
</main>
{FOOTER}"""
    return page(title, desc, url, body, extra, body_class="article-page", keywords=", ".join(a.get("keywords", [])[:12]), og_type="article")


# ---------------------------------------------------------------- 건강·영양제 저널

HEALTH_DISCLAIMER = (
    "본 콘텐츠는 의학적 진단·치료를 대신하지 않는 일반 건강정보입니다.",
    "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다.",
)


def health_product_url(pr):
    u = (pr.get("affiliateUrl") or "").strip()
    if re.match(r"^https?://", u):
        return u
    return "https://www.coupang.com/np/search?q=" + urllib.parse.quote(pr.get("query") or pr.get("label", ""), safe="")


def health_section_html(s):
    t = s.get("type", "paragraphs")
    sid = e(s.get("id") or t)
    heading = f'<h2>{e(s.get("heading", ""))}</h2>' if s.get("heading") else ""
    intro = f'<p class="health-sec-intro">{e(s.get("intro", ""))}</p>' if s.get("intro") else ""
    inner = ""
    if t == "paragraphs":
        inner = "".join(f"<p>{e(x)}</p>" for x in s.get("paragraphs", []))
    elif t == "table":
        head = "".join(f'<th scope="col">{e(c)}</th>' for c in s.get("columns", []))
        rows = "".join(
            "<tr>" + "".join(f"<td>{e(c)}</td>" for c in row) + "</tr>"
            for row in s.get("rows", [])
        )
        note = f'<p class="health-table-note">{e(s.get("note", ""))}</p>' if s.get("note") else ""
        inner = (
            f'<div class="health-table-wrap" role="region" aria-label="{e(s.get("heading", "비교표"))}" tabindex="0">'
            f'<table class="health-table"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
            f'<p class="health-table-hint">표가 넓으면 좌우로 밀어서 볼 수 있습니다.</p>{note}'
        )
    elif t == "proscons":
        items = []
        for it in s.get("items", []):
            items.append(
                '<div class="health-pc-item">'
                f'<h3>{e(it.get("name", ""))}</h3>'
                f'<div class="health-pc-row"><span class="pc-tag pc-good">장점</span><p>{e(it.get("good", ""))}</p></div>'
                f'<div class="health-pc-row"><span class="pc-tag pc-caution">주의</span><p>{e(it.get("caution", ""))}</p></div>'
                "</div>"
            )
        inner = f'<div class="health-pc-grid">{"".join(items)}</div>'
    elif t == "checklist":
        li = "".join(f"<li>{e(x)}</li>" for x in s.get("items", []))
        inner = f'<div class="check-box health-check"><ul>{li}</ul></div>'
    elif t == "warn":
        tone = s.get("tone", "blue")
        items = "".join(
            f'<li><b>{e(it.get("title", ""))}</b> {e(it.get("text", ""))}</li>'
            for it in s.get("items", [])
        )
        inner = f'<div class="health-warn tone-{e(tone)}"><ul class="health-warn-list">{items}</ul></div>'
    elif t == "callout":
        inner = f'<div class="health-callout">{"".join(f"<p>{e(x)}</p>" for x in s.get("paragraphs", []))}</div>'
    else:
        inner = "".join(f"<p>{e(x)}</p>" for x in s.get("paragraphs", []))
    return f'<section class="article-sec health-sec" id="{sid}" data-reveal>{heading}{intro}{inner}</section>'


def health_product_html(pr):
    href = health_product_url(pr)
    direct = bool(re.match(r"^https?://", (pr.get("affiliateUrl") or "").strip()))
    kicker = "쿠팡 상품" if direct else "쿠팡 검색"
    cta = "쿠팡에서 보기" if direct else "쿠팡에서 찾아보기"
    note = f'<span class="hp-note">{e(pr.get("note", ""))}</span>' if pr.get("note") else ""
    return (
        f'<a class="health-product" href="{e(href)}" target="_blank" rel="sponsored nofollow noopener" '
        f'data-health-product="{e(pr.get("label", ""))}">'
        f'<span class="hp-kicker">{kicker}</span>'
        f'<strong class="hp-label">{e(pr.get("label", ""))}</strong>'
        f'{note}'
        f'<span class="hp-cta">{cta}</span>'
        '</a>'
    )


def health_disclosure_html():
    ps = "".join(f"<p>{e(x)}</p>" for x in HEALTH_DISCLAIMER)
    return f'<div class="health-disclosure">{ps}</div>'


def health_page(a, idx):
    url = f"{SITE}/health/{a['slug']}/"
    title = f"{a['title']} | TEMFIND 건강·영양제 저널"
    desc = a["summary"]
    date = a.get("datePublished") or UPDATED
    secs = "".join(health_section_html(s) for s in a.get("sections", []))
    keys = "".join(f"<li>{e(x)}</li>" for x in a.get("keyPoints", []))
    prods = "".join(health_product_html(pr) for pr in a.get("products", []))
    prods_sec = ""
    if prods:
        pnote = f'<p class="health-products-note">{e(a["productsNote"])}</p>' if a.get("productsNote") else ""
        prods_sec = (
            '<section class="article-sec health-products-sec" id="products" data-reveal>'
            f'<h2>{e(a.get("productsHeading", "관련 제품 찾아보기"))}</h2>'
            f'<div class="health-products cols-{min(len(a.get("products", [])), 3)}">{prods}</div>{pnote}</section>'
        )
    srcs = "".join(
        f'<li><a href="{e(s["url"])}" target="_blank" rel="noopener nofollow">{e(s["label"])}</a></li>'
        for s in a.get("sources", [])
    )
    rel = [x for x in HEALTH if x["slug"] != a["slug"]][:3]
    rel_rows = "".join(
        f'<li><a href="/health/{e(x["slug"])}/"><span class="side-cat">건강·영양제 · {e(x.get("category", ""))}</span>'
        f'<strong>{e(x["cardTitle"])}</strong>'
        f'<span class="side-sub">{e(first_sentence(x["summary"], 54))}</span></a></li>'
        for x in rel
    )
    side = f"""<aside class="article-side">
  {ad_slot("side-top", "ad-side")}
  <div class="side-box" data-reveal>
    <h3>건강·영양제 저널</h3>
    <ul class="side-list">{rel_rows}</ul>
    <p class="side-more"><a href="/health/">저널 전체 보기</a></p>
  </div>
  {ad_slot("side-bottom", "ad-side")}
</aside>"""

    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "TEMFIND", "item": f"{SITE}/"},
                    {"@type": "ListItem", "position": 2, "name": "건강·영양제", "item": f"{SITE}/health/"},
                    {"@type": "ListItem", "position": 3, "name": a["title"], "item": url},
                ],
            },
            {
                "@type": "Article",
                "headline": a["title"],
                "description": a["summary"],
                "datePublished": date,
                "dateModified": date,
                "inLanguage": "ko-KR",
                "articleSection": "건강·영양제",
                "author": {"@type": "Organization", "name": "TEMFIND 리서치팀"},
                "publisher": {"@type": "Organization", "name": "TEMFIND", "url": SITE + "/"},
                "mainEntityOfPage": url,
            },
        ],
    }
    extra = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False) + "</script>"
    body = f"""{header_html(active="health", home=False)}
<div class="read-progress" aria-hidden="true"><i></i></div>
<main id="main" class="article-main health-main">
<div class="wrap article-grid">
  <article class="article health-article">
    <nav class="crumb" aria-label="위치">
      <a href="/">TEMFIND</a><span>›</span><a href="/health/">건강·영양제</a><span>›</span>
      <span aria-current="page">{e(a.get("category", ""))}</span>
    </nav>
    <header class="article-head">
      <span class="kicker-pill kicker-health">건강·영양제 · {e(a.get("category", ""))}</span>
      <h1>{e(a["title"])}</h1>
      <div class="article-meta">
        <span>{e(date_dot(date))} 발행</span><span class="meta-sep">|</span>
        <span>TEMFIND 리서치팀</span><span class="meta-sep">|</span>
        <span>읽기 {a.get("readMinutes", 5)}분</span>
      </div>
    </header>
    {ad_slot("article-top", "ad-banner")}
    <div class="health-hero" aria-hidden="true" data-reveal>
      <span class="health-hero-kicker">TEMFIND · 건강·영양제 저널</span>
      <span class="health-hero-title">{e(a["cardTitle"])}</span>
      <span class="health-hero-date">{e(date_dot(date))} · {e(a.get("category", ""))}</span>
    </div>
    <p class="article-deck">{e(a["deck"])}</p>
    <aside class="key-box" aria-label="핵심 3줄 요약" data-reveal>
      <h2>핵심 3줄 요약</h2>
      <ul>{keys}</ul>
    </aside>
    {secs}
    {prods_sec}
    <section class="article-sec src-sec" id="sources" data-reveal>
      <h2>이 기사의 출처</h2>
      <ul class="src">{srcs}</ul>
      <p class="item-note">식약처 고시·공공기관 안내·공개 자료를 바탕으로 정리한 일반 건강정보입니다. 제품의 효능·복용법은 제품 표시와 의사·약사 안내를 우선하세요.</p>
    </section>
    {health_disclosure_html()}
  </article>
  {side}
</div>
<script>
(function () {{
  Array.prototype.forEach.call(document.querySelectorAll("a.health-product"), function (a, i) {{
    a.addEventListener("click", function () {{
      try {{
        gtag("event", "coupang_click", {{
          item_id: {json.dumps(a['slug'])}, item_name: a.getAttribute("data-health-product") || "",
          alt_rank: i + 1, page_type: "health"
        }});
      }} catch (err) {{}}
    }});
  }});
  function initAdSlots(){{
    Array.prototype.forEach.call(document.querySelectorAll(".ad-slot"), function(box){{
      var ins = box.querySelector("ins.adsbygoogle");
      if(!ins) return;
      function sync(){{
        var st = ins.getAttribute("data-ad-status");
        if(st === "filled") box.classList.add("is-filled");
        else if(st === "unfilled") box.classList.remove("is-filled");
      }}
      if(window.MutationObserver) new MutationObserver(sync).observe(ins, {{attributes:true, attributeFilter:["data-ad-status"]}});
      sync();
    }});
  }}
  initAdSlots();
}})();
</script>
</main>
{FOOTER}"""
    return page(title, desc, url, body, extra, body_class="article-page", keywords=", ".join(a.get("keywords", [])[:12]), og_type="article")


def health_index_page():
    url = f"{SITE}/health/"
    title = "건강·영양제 저널 | TEMFIND"
    desc = "논문·식약처 기준 기반 성분 가이드. 영양제 상극 조합과 복용 시간, 식후 혈당 스파이크, 숙취·간 관리, 복통 증상까지 TEMFIND 건강·영양제 저널에서 확인하세요."
    cats = []
    for a in HEALTH:
        c = a.get("category", "")
        if c and c not in cats:
            cats.append(c)
    chips = ['<button type="button" class="feed-chip is-active" data-health-filter="all">전체</button>']
    chips += [f'<button type="button" class="feed-chip" data-health-filter="{e(c)}">{e(c)}</button>' for c in cats]
    cards = []
    for a in HEALTH:
        cards.append(
            f'<article class="health-card" data-health-cat="{e(a.get("category", ""))}" data-reveal>'
            f'<a href="/health/{e(a["slug"])}/">'
            f'<div class="health-card-top"><span class="health-card-cat">{e(a.get("category", ""))}</span>'
            f'<span class="health-card-date">{e(date_dot(a.get("datePublished", UPDATED)))}</span></div>'
            f'<h2 class="health-card-title">{e(a["cardTitle"])}</h2>'
            f'<p class="health-card-summary">{e(a["summary"])}</p>'
            f'<div class="health-card-foot"><span>읽기 {a.get("readMinutes", 5)}분</span>'
            '<span class="health-card-go">기사 읽기 <span aria-hidden="true">›</span></span></div>'
            '</a></article>'
        )
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "TEMFIND", "item": f"{SITE}/"},
                    {"@type": "ListItem", "position": 2, "name": "건강·영양제", "item": url},
                ],
            },
            {
                "@type": "CollectionPage",
                "name": "TEMFIND 건강·영양제 저널",
                "description": "논문·식약처 기준 기반 성분 가이드",
                "url": url,
                "inLanguage": "ko-KR",
            },
        ],
    }
    extra = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False) + "</script>"
    body = f"""{header_html(active="health", home=False)}
<main id="main" class="health-index-main">
<div class="wrap">
  <nav class="crumb" aria-label="위치"><a href="/">TEMFIND</a><span>›</span><span aria-current="page">건강·영양제</span></nav>
  <header class="health-index-head">
    <span class="kicker-pill kicker-health">HEALTH JOURNAL</span>
    <h1>건강·영양제 저널</h1>
    <p class="health-index-deck"><strong>논문·식약처 기준 기반 성분 가이드</strong> — 영양제 복용 시간부터 식후 혈당, 숙취·간 관리, 복통 증상까지. 매일 궁금해지는 건강 질문을 식약처 고시와 공개 기준으로 확인해 정리합니다.</p>
    <p class="doc-meta">전체 {len(HEALTH)}편 · {e(date_kr(UPDATED))} 기준</p>
  </header>
  <div class="health-filter">
    <div class="feed-chips" role="group" aria-label="주제 필터">{''.join(chips)}</div>
    <span class="sec-count" id="healthCount">전체 {len(HEALTH)}건</span>
  </div>
  <div class="health-grid" id="healthGrid">{''.join(cards)}</div>
  <p class="feed-empty" id="healthEmpty" hidden>해당 주제의 글이 아직 없습니다.</p>
  <div class="health-index-note">
    <p>이 저널의 모든 글은 식약처 고시·공공기관 안내·공개 연구 자료를 바탕으로 정리한 일반 건강정보이며, 특정 상품의 효능·효과를 보증하지 않습니다.</p>
  </div>
  {health_disclosure_html()}
</div>
</main>
{FOOTER}
<script>
(function(){{
  var cards = Array.prototype.slice.call(document.querySelectorAll(".health-card"));
  var btns = Array.prototype.slice.call(document.querySelectorAll("[data-health-filter]"));
  var empty = document.getElementById("healthEmpty");
  var countEl = document.getElementById("healthCount");
  btns.forEach(function(btn){{
    btn.addEventListener("click", function(){{
      var cat = btn.getAttribute("data-health-filter");
      btns.forEach(function(b){{ b.classList.toggle("is-active", b === btn); }});
      var shown = 0;
      cards.forEach(function(c){{
        var on = cat === "all" || c.getAttribute("data-health-cat") === cat;
        c.hidden = !on;
        if(on) shown++;
      }});
      if(empty) empty.hidden = shown > 0;
      if(countEl) countEl.textContent = (cat === "all" ? "전체 " : cat + " ") + shown + "건";
    }});
  }});
}})();
</script>"""
    return page(title, desc, url, body, extra, body_class="health-index-page", keywords="건강 정보, 영양제 복용 시간, 식약처 기능성, 식후 혈당, 숙취, 복통, 건강 저널")


def write_health():
    d = os.path.join(ROOT, "health")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(health_index_page())
    for idx, a in enumerate(HEALTH):
        ad = os.path.join(d, a["slug"])
        os.makedirs(ad, exist_ok=True)
        open(os.path.join(ad, "index.html"), "w", encoding="utf-8").write(health_page(a, idx))
    print("건강·영양제 저널", len(HEALTH), "편 + 인덱스 생성")


# ---------------------------------------------------------------- about


def write_about():
    url = f"{SITE}/about/"
    rows = "".join(
        f'<li><a href="/item/{e(p["id"])}/">{e(p["name"])}</a> <span>{e(p["statusLabel"])}</span></li>'
        for p in PRODUCTS
    )
    life_rows = "".join(
        f'<li><a href="/item/{e(a["slug"])}/">{e(a["title"])}</a> <span>생활·돈 뉴스</span></li>'
        for a in LIFE
    )
    health_rows = "".join(
        f'<li><a href="/health/{e(a["slug"])}/">{e(a["title"])}</a> <span>건강·영양제</span></li>'
        for a in HEALTH
    )
    photo_rows = "".join(
        f'<li><a href="{e(c["source"])}" target="_blank" rel="noopener nofollow">{e(c["creator"])}</a>'
        f' — {e(c["alt"])} ({e(c["license"])}{(" · " + e(c["edited"])) if c.get("edited") else ""})</li>'
        for c in IMAGES.values()
    )
    body = f"""{header_html(active="", home=False)}
<main id="main" class="doc-main">
<div class="wrap">
  <nav class="crumb" aria-label="위치"><a href="/">TEMFIND</a><span>›</span><span aria-current="page">서비스 소개</span></nav>
  <header class="doc-head">
    <span class="kicker-pill">서비스 소개</span>
    <h1>품절된 인기템, 그 다음 선택을 정리합니다</h1>
    <p class="doc-deck">TEMFIND는 매대에서 사라진 인기 제품과 지금 실제로 구할 수 있는 대체품을 가격·유사도·후기로 비교하는 뉴스·매거진형 리포트입니다. 생활 속 돈이 되는 제도를 확인하는 <a href="/subsidy/">지원금·환급금 10초 체크기</a>도 함께 운영합니다.</p>
    <p class="doc-meta">현재 {e(UPDATED)} 기준 품절·구하기 힘든 템 {len(PRODUCTS)}종 · 대체품 {TOTAL_ALTS}종 · 생활·돈 뉴스 {len(LIFE)}편 · 건강·영양제 저널 {len(HEALTH)}편</p>
  </header>

  <section class="doc-sec" id="about">
    <h2><span class="n">01</span>무엇을 하는 사이트인가요</h2>
    <p>TEMFIND는 매대에서 사라진 인기 제품(품절템)을 모아, 지금 실제로 구할 수 있는 대체품을 가격·유사도·장단점으로 비교해 기사 형태로 정리합니다. 각 기사는 품절·가격 급등 배경, 인기 이유, 구매 전 주의점, 대체품 3종 비교와 출처를 담고 있습니다.</p>
    <p>또한 월세 세액공제·모두의카드(K-패스)·경정청구처럼 생활 속에서 놓치기 쉬운 돈 제도를 다루는 <a href="/#life-news">생활·돈 뉴스</a> 코너와, 나이·지역·상태·관심사 4가지만으로 받을 수 있는 지원금을 찾아주는 <a href="/subsidy/">지원금·환급금 10초 체크기</a>를 제공합니다.</p>
  </section>

  <section class="doc-sec" id="method">
    <h2><span class="n">02</span>데이터 수집 기준</h2>
    <p>① 품절 여부는 판매처 재고 표시와 매장·온라인 판매 동향으로 확인합니다.<br />
    ② 대체품은 성분·사양·용량이 같은지, 용량당 가격으로 환산하면 어떤지를 먼저 비교합니다.<br />
    ③ 후기는 공개 판매 페이지의 실제 구매 후기에서 ‘아쉬운 점’을 중심으로 요약합니다.<br />
    ④ 가격은 조사 기준일({e(UPDATED)})의 판매처 표기 가격이며, 쿠폰·카드 할인·색상에 따라 달라질 수 있습니다.<br />
    ⑤ 사진은 Wikimedia Commons의 상업적 이용이 가능한 라이선스(CC BY·CC BY-SA·CC0 등) 이미지를 출처 표기와 함께 사용하며, 별도 사진이 없는 항목은 이모지 없는 타이포그래피 에디토리얼 카드로 표시합니다.</p>
    <p>지원금 체크기의 제도 정보는 복지로·국토교통부·국세청·고용노동부·국민건강보험공단 등 공식 기관 공고와 안내를 바탕으로 정리하며, 신청 전 공식 사이트에서 최신 내용을 다시 확인하셔야 합니다.</p>
  </section>

  <section class="doc-sec" id="affiliate">
    <h2><span class="n">03</span>광고·제휴 마케팅 안내</h2>
    <p>이 사이트의 링크에는 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 제공받는 제휴 링크가 포함되어 있습니다. 수수료는 구매자에게 부과되지 않으며, 어떤 제품을 대체품으로 고르는지는 수수료와 무관하게 가격·후기·성분 기준으로 정합니다.</p>
    <p>사이트에는 Google AdSense 광고가 게재될 수 있습니다. 광고 영역은 본문과 구분해 표시하며, 광고가 채워지지 않은 영역은 화면에 표시하지 않습니다.</p>
  </section>

  <section class="doc-sec" id="privacy">
    <h2><span class="n">04</span>개인정보처리방침</h2>
    <p>TEMFIND는 회원가입 없이 이용할 수 있으며, 이름·전화번호 같은 개인정보를 직접 수집하지 않습니다.</p>
    <p><b>1. 접속 기록과 쿠키</b><br />
    사이트 이용 현황을 파악하기 위해 Google Analytics 4를 사용하며, 이 과정에서 쿠키와 접속 기록(방문 페이지, 브라우저 종류, 대략적인 지역)이 Google에 전송될 수 있습니다.</p>
    <p><b>2. 광고 쿠키</b><br />
    Google을 비롯한 제3자 광고 사업자는 쿠키를 사용해 이전 방문 기록을 바탕으로 광고를 게재할 수 있습니다. Google의 광고 쿠키 사용으로 Google과 파트너가 이 사이트 및 다른 사이트 방문 기록을 바탕으로 광고를 표시할 수 있으며, 사용자는 <a href="https://adssettings.google.com" target="_blank" rel="noopener">Google 광고 설정</a>에서 맞춤 광고를 해제할 수 있습니다. 쿠키 저장을 원하지 않으면 브라우저 설정에서 차단할 수 있으나, 일부 기능이 제한될 수 있습니다.</p>
    <p><b>3. 제휴 링크</b><br />
    대체품 구매 버튼은 쿠팡 파트너스 제휴 링크로 연결되며, 이동한 판매처에서의 개인정보 처리는 해당 사업자의 방침을 따릅니다.</p>
    <p><b>4. 문의</b><br />
    사이트 내용 정정·삭제 요청과 개인정보 관련 문의는 <a href="https://github.com/temfind-kr/temfind-kr.github.io/issues" target="_blank" rel="noopener">TEMFIND 운영팀 저장소 이슈</a>로 남겨 주시면 확인 후 처리하겠습니다.</p>
  </section>

  <section class="doc-sec" id="photos">
    <h2><span class="n">05</span>사진 출처</h2>
    <ul class="src">{photo_rows}</ul>
    <p class="item-note">사진은 크롭·리사이즈 또는 배경 합성 후 사용했습니다. 라이선스 조건에 따라 위 출처를 표기합니다.</p>
  </section>

  <section class="doc-sec" id="products">
    <h2><span class="n">06</span>전체 품절템 목록 ({len(PRODUCTS)}종)</h2>
    <ul class="src">{rows}</ul>
    <h3 class="doc-sub">생활·돈 뉴스 ({len(LIFE)}편)</h3>
    <ul class="src">{life_rows}</ul>
    <h3 class="doc-sub">건강·영양제 저널 ({len(HEALTH)}편)</h3>
    <ul class="src">{health_rows}</ul>
  </section>
</div>
</main>
{FOOTER}"""
    d = os.path.join(ROOT, "about")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(
        page(
            "서비스 소개 · 데이터 수집 기준 · 제휴 안내 · 개인정보처리방침 | TEMFIND",
            "TEMFIND의 서비스 소개, 데이터 수집 기준, 쿠팡 파트너스 제휴 고지, Google 애드센스 광고와 쿠키, 개인정보처리방침, 사진 출처를 안내합니다.",
            url,
            body,
        )
    )
    print("about 페이지 생성")


# ---------------------------------------------------------------- sitemap


def write_sitemap():
    urls = [
        (f"{SITE}/", "1.0"),
        (f"{SITE}/about/", "0.5"),
        (f"{SITE}/subsidy/", "0.8"),
        (f"{SITE}/health/", "0.9"),
    ]
    urls += [(f"{SITE}/health/{a['slug']}/", "0.8") for a in HEALTH]
    urls += [(f"{SITE}/item/{p['id']}/", "0.8") for p in PRODUCTS]
    urls += [(f"{SITE}/item/{a['slug']}/", "0.7") for a in LIFE]
    items = "".join(
        "  <url>\n"
        f"    <loc>{u}</loc>\n"
        f"    <lastmod>{UPDATED}</lastmod>\n"
        "    <changefreq>weekly</changefreq>\n"
        f"    <priority>{pr}</priority>\n"
        "  </url>\n"
        for u, pr in urls
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + items
        + "</urlset>\n"
    )
    open(os.path.join(ROOT, "sitemap.xml"), "w", encoding="utf-8").write(xml)
    print("sitemap.xml", len(urls), "개 URL")


# ---------------------------------------------------------------- rss

RSS_TITLE = "TEMFIND - 품절·리셀·소비 트렌드 리포트"
RSS_LINK = f"{SITE}/"
RSS_DESC = (
    "품절·구하기 힘든 템의 품절 이유와 대체품 3종을 가격·유사도·장단점으로 비교하고, "
    "지원금·세금·환급금 같은 생활·돈 뉴스를 정리하는 TEMFIND의 최신 기사 피드입니다."
)
KST = datetime.timezone(datetime.timedelta(hours=9))

# 이모지(확장 픽토그램·기호·변형 선택자) 제거용
# 주의: 화살표 블록(\u2190-\u21FF)은 제외한다. '7%→5%', '1.8→2.0%', '37%↓' 같은
# 한국어 제목·요약의 화살표 기호(→·↓)는 의미를 가진 문장부호라서 지우면 안 된다.
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF"
    "\uFE0E\uFE0F\u200D\u20E3]"
)


def strip_emoji(text):
    s = EMOJI_RE.sub("", str(text or ""))
    return re.sub(r"\s+", " ", s).strip()


def xml_escape(text):
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def rfc822(iso_date, hour=9, minute=0):
    """'YYYY-MM-DD' → RFC 822 형식 (KST +0900). 값이 없거나 잘못되면 UPDATED로 대체."""
    try:
        d = datetime.date.fromisoformat(str(iso_date or "")[:10])
    except Exception:
        d = datetime.date.fromisoformat(str(UPDATED)[:10])
    dt = datetime.datetime(d.year, d.month, d.day, hour, minute, tzinfo=KST)
    return email.utils.format_datetime(dt)


def item_date(obj):
    """항목에 자체 날짜 필드가 있으면 그 날짜, 없으면 안전한 기본 날짜(UPDATED)."""
    for k in ("datePublished", "publishedAt", "date", "pubDate"):
        v = obj.get(k) if isinstance(obj, dict) else None
        if v:
            try:
                datetime.date.fromisoformat(str(v)[:10])
                return str(v)[:10]
            except Exception:
                pass
    return str(UPDATED)[:10]


def rss_entries():
    """생활·돈 뉴스(파일 순서) + 품절템(데이터 배열 역순 = 사이트 '최신순'), 최신순 정렬."""
    entries = []
    seq = 0
    for a in LIFE:
        entries.append({
            "title": strip_emoji(a["title"]),
            "link": f"{SITE}/item/{a['slug']}/",
            "description": strip_emoji(a.get("summary", "")),
            "category": strip_emoji(a.get("category") or "생활·돈 뉴스"),
            "date": item_date(a),
            "seq": seq,
        })
        seq += 1
    for a in HEALTH:
        entries.append({
            "title": strip_emoji(a["title"]),
            "link": f"{SITE}/health/{a['slug']}/",
            "description": strip_emoji(a.get("summary", "")),
            "category": "건강·영양제",
            "date": item_date(a),
            "seq": seq,
        })
        seq += 1
    for p in reversed(PRODUCTS):
        parts = [
            strip_emoji(p.get("oneLine", "")),
            strip_emoji(first_sentence(p.get("whyHot", ""), 120)),
            f"대체품 {len(p.get('alternatives', []))}종의 가격·유사도·장단점을 비교했습니다.",
        ]
        entries.append({
            "title": strip_emoji(headline(p)),
            "link": f"{SITE}/item/{p['id']}/",
            "description": " ".join(x for x in parts if x).strip(),
            "category": strip_emoji(CAT.get(p.get("category"), p.get("category", ""))),
            "date": item_date(p),
            "seq": seq,
        })
        seq += 1
    # 최신순: 날짜 내림차순, 같은 날짜면 먼저 넣은 순서 유지
    entries.sort(key=lambda x: (x["date"], -x["seq"]), reverse=True)
    return entries


def write_rss():
    entries = rss_entries()
    items = []
    for it in entries:
        items.append(
            "    <item>\n"
            f"      <title>{xml_escape(it['title'])}</title>\n"
            f"      <link>{xml_escape(it['link'])}</link>\n"
            f'      <guid isPermaLink="true">{xml_escape(it["link"])}</guid>\n'
            f"      <description>{xml_escape(it['description'])}</description>\n"
            f"      <category>{xml_escape(it['category'])}</category>\n"
            f"      <pubDate>{rfc822(it['date'])}</pubDate>\n"
            "    </item>\n"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        f"    <title>{xml_escape(RSS_TITLE)}</title>\n"
        f"    <link>{xml_escape(RSS_LINK)}</link>\n"
        f"    <description>{xml_escape(RSS_DESC)}</description>\n"
        "    <language>ko</language>\n"
        f"    <lastBuildDate>{rfc822(UPDATED)}</lastBuildDate>\n"
        + "".join(items)
        + "  </channel>\n"
        "</rss>\n"
    )
    # UTF-8 XML 파싱 검증
    root = ET.fromstring(xml)
    channel = root.find("channel")
    n = len(channel.findall("item")) if channel is not None else 0
    if root.tag != "rss" or root.get("version") != "2.0" or n != len(PRODUCTS) + len(LIFE) + len(HEALTH):
        raise ValueError(f"rss.xml 구조 검증 실패: root={root.tag} items={n}")
    for it in channel.findall("item"):
        if EMOJI_RE.search(it.findtext("title") or "") or EMOJI_RE.search(it.findtext("description") or ""):
            raise ValueError("rss.xml에 이모지가 남아 있음: " + (it.findtext("link") or ""))
    open(os.path.join(ROOT, "rss.xml"), "w", encoding="utf-8").write(xml)
    print("rss.xml", n, "개 item")


def write_items():
    n = 0
    for idx, p in enumerate(PRODUCTS):
        d = os.path.join(ROOT, "item", p["id"])
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(item_page(p, idx))
        n += 1
    for idx, a in enumerate(LIFE):
        d = os.path.join(ROOT, "item", a["slug"])
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(life_page(a, idx))
        n += 1
    print("기사 페이지", n, "개 생성 (품절템", len(PRODUCTS), "+ 생활·돈 뉴스", len(LIFE), ")")


def write_subsidy_ticker():
    """지원금 체크기 페이지의 속보 티커 마커 영역을 최신 헤드라인으로 갱신."""
    path = os.path.join(ROOT, "subsidy", "index.html")
    if not os.path.exists(path):
        return
    s = open(path, encoding="utf-8").read()
    block = "<!-- TF_TICKER:START -->\n" + ticker_html() + "\n<!-- TF_TICKER:END -->"
    new = re.sub(r"<!-- TF_TICKER:START -->.*?<!-- TF_TICKER:END -->", lambda m: block, s, flags=re.S)
    if new == s:
        print("subsidy 티커 변경 없음")
        return
    open(path, "w", encoding="utf-8").write(new)
    print("subsidy 티커 갱신")


if __name__ == "__main__":
    build_index()
    write_items()
    write_health()
    write_about()
    write_sitemap()
    write_rss()
    write_subsidy_ticker()
    print("완료")
