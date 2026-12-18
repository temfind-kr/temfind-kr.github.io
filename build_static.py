#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TEMFIND 정적 콘텐츠 빌드 스크립트

왜 필요한가
-----------
애드센스 검토 로봇(Mediapartners-Google)은 자바스크립트 실행을 보장하지 않는다.
기존 사이트는 상품 24종의 내용이 모두 data.js + JS 렌더링으로만 화면에 나타나서,
크롤러가 본 index.html 은 '광고 자리 + 빈 목록' 뿐이었다.
-> 애드센스 반려 사유: "게시자 콘텐츠가 없는 화면에 Google 게재 광고" (2026-12-16 05:02 KST)

이 스크립트가 하는 일
----------------------
1. index.html 의 <style> 블록을 style.css 로 분리하고 <link> 로 바꾼다.
2. index.html 의 #cards 안에 상품 카드 24개를 정적 HTML 로 미리 그려 넣는다
   (JS가 로드되면 기존과 똑같이 다시 그리므로 사용자 화면은 변하지 않는다).
3. 상품별 상세 페이지 /item/<id>/index.html 을 만든다 (본문 텍스트가 HTML에 그대로 존재).
4. /about/ 페이지(사이트 소개·조사 방법·광고 제휴 안내·개인정보처리방침)를 만든다.
5. sitemap.xml 을 전체 URL 로 다시 만든다.

실행: python3 build_static.py   (작업 폴더 = 이 파일이 있는 곳)
"""

import html
import json
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = "https://temfind-kr.github.io"
INDEX = os.path.join(ROOT, "index.html")
DATAJS = os.path.join(ROOT, "data.js")
STYLE = os.path.join(ROOT, "style.css")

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


def e(t):
    return html.escape(str(t), quote=True)


def won(n):
    return "{:,}".format(n)


def min_price(p):
    nums = []
    for a in p.get("alternatives", []):
        digits = re.sub(r"[^0-9]", "", str(a.get("price", "")))
        nums.append(int(digits) if digits else 999999)
    return min(nums) if nums else 0


def status_class(s):
    return "" if s == "soldout" else s


# ---------------------------------------------------------------- 1. CSS 분리


CSS_MARK = "/* ==== 템찾기 정적 페이지 CSS (build_static.py 가 자동 생성) ==== */"


def split_css():
    """index.html 의 <style> 을 style.css 로 한 번 분리한 뒤,
    생성 블록(ITEM_CSS)은 몇 번을 다시 실행해도 한 벌만 유지되게 한다."""
    src = open(INDEX, encoding="utf-8").read()
    m = re.search(r"<style>(.*?)</style>", src, re.S)
    if m:
        base = m.group(1).strip()
        src = src[: m.start()] + '<link rel="stylesheet" href="style.css" />' + src[m.end():]
        open(INDEX, "w", encoding="utf-8").write(src)
        print("style.css 분리 완료")
    else:
        if not os.path.exists(STYLE):
            raise SystemExit("index.html 에 <style> 도, style.css 도 없습니다.")
        cur = open(STYLE, encoding="utf-8").read()
        i = cur.find(CSS_MARK)
        base = (cur[:i] if i >= 0 else cur).rstrip()
    with open(STYLE, "w", encoding="utf-8") as f:
        f.write(base + "\n\n" + CSS_MARK + ITEM_CSS + "\n")
    print("style.css 갱신")


def strip_ad_placeholders():
    """가짜 광고 자리표시 상자(Advertisement / 광고 영역 박스)를 걷어낸다.
    애드센스 반려 사유가 '게시자 콘텐츠가 없는 화면에 광고'였으므로,
    실제 광고 코드가 없는 빈 광고 모양 상자는 남기지 않는다.
    (애드센스 <script> 와 ads.txt 는 그대로 둔다.)"""
    src = open(INDEX, encoding="utf-8").read()
    new = re.sub(
        r"[ \t]*<div class=\"ad ad-[a-z]+\">.*?</div>[ \t]*\n", "", src, flags=re.S
    )
    if new != src:
        open(INDEX, "w", encoding="utf-8").write(new)
        print("가짜 광고 자리표시 상자 제거")
    else:
        print("가짜 광고 자리표시 상자 없음")


ITEM_CSS = """
  /* ---------- 정적 카드(링크) ---------- */
  a.card{display:flex;text-decoration:none;color:inherit}

  /* ---------- 메인: 대체품 전체 목록 ---------- */
  .alts-all{padding:10px 0 56px}
  .alts-all .sec-head{margin-bottom:22px}
  .alts-all .sec-sub{
    flex:1 1 340px;max-width:52ch;margin:0;font-size:13.5px;line-height:1.72;color:var(--ink-3);letter-spacing:-.008em;
  }
  .alt-groups{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:16px}
  .alt-group{border:var(--line);border-radius:var(--r-lg);padding:18px 20px 8px;background:#fff;margin:0}
  .alt-group h3{
    display:flex;align-items:baseline;gap:10px;margin:0 0 4px;font-size:15px;font-weight:700;letter-spacing:-.028em;line-height:1.35;
  }
  .alt-group h3 a{color:var(--ink);text-decoration:none}
  .alt-group h3 a:hover{text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--line-strong)}
  .alt-group h3 span{margin-left:auto;flex:none;font-size:10.5px;font-weight:600;letter-spacing:.1em;color:var(--muted);text-transform:uppercase}
  .alt-group-note{margin:0 0 10px;font-size:12.5px;color:var(--ink-3);line-height:1.6}
  .altl{list-style:none;margin:0;padding:0;font-size:13px}
  .altl li{display:grid;grid-template-columns:1fr auto;gap:2px 12px;align-items:baseline;padding:9px 0;border-top:1px dashed var(--line-color)}
  .altl .nm{color:var(--ink);letter-spacing:-.02em;line-height:1.5}
  .altl .nm b{font-weight:600}
  .altl .nm em{display:block;font-style:normal;font-size:11.5px;color:var(--muted);letter-spacing:-.01em;margin-top:2px}
  .altl .pr{text-align:right;white-space:nowrap}
  .altl .pr b{display:block;font-size:13px;font-weight:600;color:var(--ink);font-variant-numeric:tabular-nums;letter-spacing:-.02em}
  .altl .pr a{font-size:11px;font-weight:600;color:var(--accent-ink);text-decoration:none;border-bottom:1px solid currentColor}
  .altl .pr a:hover{color:var(--ink)}
  @media (max-width:520px){ .alt-groups{grid-template-columns:1fr} }
  .thumb .art-em{
    position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
    font-size:64px;line-height:1;
  }

  /* ---------- 상품 상세 페이지 ---------- */
  .crumb{font-size:12px;color:var(--muted);padding:22px 0 0}
  .crumb a:hover{color:var(--ink)}
  .crumb span[aria-current]{color:var(--ink-3)}
  .item-head{padding:18px 0 26px;border-bottom:var(--line)}
  .item-head h1{
    font-size:clamp(22px,3.4vw,34px);line-height:1.28;letter-spacing:-.032em;
    margin:8px 0 10px;font-weight:700;
  }
  .item-badges{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
  .item-badges span{
    font-size:11px;font-weight:600;letter-spacing:-.01em;padding:4px 8px;border-radius:var(--r-sm);
    background:var(--paper-2);color:var(--ink-3);
  }
  .item-badges .st-soldout{background:var(--accent-soft);color:var(--accent-ink)}
  .item-badges .st-partial{background:#FBF3DF;color:var(--amber)}
  .item-badges .st-impossible{background:#EEE;color:var(--ink)}
  .item-lead{font-size:16.5px;color:var(--ink-2);margin:0 0 14px;letter-spacing:-.02em}
  .item-facts{display:flex;flex-wrap:wrap;gap:10px 26px;margin:0;padding:0;list-style:none;font-size:12.5px;color:var(--muted)}
  .item-facts b{display:block;font-size:13.5px;font-weight:600;color:var(--ink);letter-spacing:-.02em}
  .item-body{padding:8px 0 0}
  .item-sec{padding:30px 0;border-bottom:var(--line)}
  .item-sec:last-of-type{border-bottom:0}
  .item-sec h2{
    font-size:clamp(17px,2.2vw,21px);letter-spacing:-.028em;margin:0 0 12px;font-weight:700;
    display:flex;gap:10px;align-items:baseline;
  }
  .item-sec h2 .n{font-size:11px;font-weight:600;color:var(--muted);letter-spacing:.16em}
  .item-sec p{margin:0 0 12px;color:var(--ink-2);font-size:15px;line-height:1.78}
  .alt{border:var(--line);border-radius:var(--r-lg);padding:20px;margin:0 0 14px;background:#fff}
  .alt-top{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:6px}
  .alt-rank{font-size:11px;font-weight:700;letter-spacing:.14em;color:var(--accent)}
  .alt-name{font-size:16.5px;font-weight:700;letter-spacing:-.028em;margin:0}
  .alt-brand{font-size:12px;color:var(--muted)}
  .alt-price{display:flex;gap:14px;align-items:baseline;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:6px 0 12px}
  .alt-price b{font-size:16px;color:var(--ink);font-variant-numeric:tabular-nums;letter-spacing:-.03em}
  .sim{display:inline-flex;align-items:center;gap:6px}
  .sim-bar{width:64px;height:4px;border-radius:2px;background:var(--paper-2);overflow:hidden}
  .sim-bar i{display:block;height:100%;background:var(--accent)}
  .alt-point{font-size:14px;color:var(--ink);margin:0 0 10px;font-weight:500;letter-spacing:-.02em}
  .alt-review{font-size:13.5px;color:var(--ink-2);background:var(--paper);border-radius:var(--r);padding:12px 14px;margin:0 0 12px;line-height:1.72}
  .pc{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0 0 14px}
  .pc ul{margin:0;padding-left:16px;font-size:13px;line-height:1.7}
  .pc .pros li::marker{color:var(--mint-ink)}
  .pc .cons li::marker{color:var(--accent)}
  .pc h3{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);margin:0 0 6px;font-weight:600}
  .alt-cta{
    display:inline-flex;align-items:center;gap:8px;background:var(--ink);color:#fff;
    font-size:13.5px;font-weight:600;padding:10px 16px;border-radius:var(--r);
  }
  .alt-cta:hover{background:#000}
  .src{list-style:none;margin:0;padding:0;font-size:13px}
  .src li{padding:7px 0;border-bottom:1px dashed var(--line-color)}
  .src li:last-child{border-bottom:0}
  .src a{color:var(--ink-2);text-decoration:underline;text-underline-offset:2px;text-decoration-color:var(--line-strong)}
  .src a:hover{color:var(--accent-ink)}
  .related{display:flex;flex-wrap:wrap;gap:8px;margin:0;padding:0;list-style:none}
  .related a{
    display:block;font-size:13px;padding:7px 11px;border:var(--line);border-radius:100px;color:var(--ink-2);
  }
  .related a:hover{border-color:var(--line-strong);color:var(--ink)}
  .item-note{font-size:12px;color:var(--muted);margin:22px 0 0;line-height:1.7}
  @media (max-width:560px){ .pc{grid-template-columns:1fr} }
"""


# ---------------------------------------------------------------- 공통 HTML 조각

ADSENSE_HEAD = (
    '<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
    '?client=ca-pub-8983140737781064" crossorigin="anonymous"></script>'
)

GA4_HEAD = """<script async src="https://www.googletagmanager.com/gtag/js?id=G-T4VPKXQ9Z3"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('js', new Date());
  gtag('config', 'G-T4VPKXQ9Z3');
</script>"""

CONTACT = (
    '사이트 내용 정정·삭제 요청과 개인정보 관련 문의는 '
    '<a href="https://github.com/temfind-kr/temfind-kr.github.io/issues" target="_blank" rel="noopener">'
    '템찾기 운영팀 저장소 이슈</a>로 남겨 주시면 확인 후 처리하겠습니다.'
)

DISCLOSURE = (
    '<div class="disclosure">'
    '<div class="wrap"><b>Ad disclosure</b>'
    f'<span>{e(D["disclosure"])}</span></div>'
    "</div>"
)

HEADER = """<header class="site-head">
  <div class="wrap head-in">
    <a class="logo" href="/" aria-label="템찾기 홈">
      <span class="mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21"/></svg>
      </span>
      <span class="ko">템찾기</span>
      <span class="en">Temfind</span>
    </a>
    <nav class="head-nav" aria-label="주요 메뉴">
      <a href="/#list">품절템</a>
      <a href="/#alternatives">대체품 전체</a>
      <a href="/#guide">고르는 법</a>
      <a href="/about/">이용안내</a>
    </nav>
    <a class="head-cta" href="/#list">
      대체품 찾기
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h13M13 6l6 6-6 6"/></svg>
    </a>
  </div>
</header>"""

FOOTER = f"""<footer class="site-foot">
  <div class="wrap">
    <div class="foot-top">
      <div class="foot-brand">
        <a class="logo" href="/" aria-label="템찾기 홈">
          <span class="mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21"/></svg>
          </span>
          <span class="ko">템찾기</span>
          <span class="en">Temfind</span>
        </a>
        <p>품절된 인기템과, 그 자리를 대신할 수 있는 제품을 실제 후기와 가격으로 비교해 정리합니다.</p>
      </div>
      <div class="foot-links">
        <a href="/#list">품절템 전체 목록</a>
        <a href="/#guide">대체품 고르는 법</a>
        <a href="/about/">이용안내</a>
        <a href="/about/#privacy">개인정보처리방침</a>
      </div>
    </div>
    <p class="foot-note">
      <b>쿠팡 파트너스 고지</b>
      이 페이지에는 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받는 링크가 포함될 수 있습니다.
      수수료는 구매자에게 부과되지 않습니다.
    </p>
    <p class="foot-note">
      <b>가격·재고 안내</b>
      표기된 가격은 {UPDATED} 조사 시점의 판매처 표기 기준이며, 실제 결제 가격과 재고는 달라질 수 있습니다.
      제품 정보와 후기 요약은 공개된 판매 페이지·보도·리뷰를 정리한 것으로, 개인의 사용감과 다를 수 있습니다.
    </p>
    <div class="foot-bottom">
      <span class="copy">© 2026 TEMFIND</span>
      <span class="eyebrow" style="letter-spacing:.18em">Vol.05 — 2026.12</span>
    </div>
  </div>
</footer>"""


def page(title, desc, canonical, body, extra_head="", cls=""):
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}" />
<meta name="robots" content="index, follow" />
<link rel="canonical" href="{canonical}" />
<meta name="theme-color" content="#ffffff" />
{GA4_HEAD}
{ADSENSE_HEAD}
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />
<link rel="stylesheet" href="/style.css" />
{extra_head}
</head>
<body{(' class="%s"' % cls) if cls else ''}>
{DISCLOSURE}
{HEADER}
{body}
{FOOTER}
</body>
</html>
"""


# ---------------------------------------------------------------- 2. index 카드


def static_card(p, i):
    low = min_price(p)
    return (
        f'<a class="card" href="/item/{p["id"]}/" style="--hue:{p["hue"]};--f:{i}" '
        f'aria-label="{e(p["name"])} 상세 보기">'
        '<div class="thumb">'
        f'<span class="cat">{e(CAT[p["category"]])}</span>'
        f'<span class="status {status_class(p["status"])}">{e(p["statusLabel"])}</span>'
        f'<span class="art-em" aria-hidden="true">{e(p.get("emoji", ""))}</span>'
        "</div>"
        '<div class="card-body">'
        f'<div class="brand">{e(p["brand"])}</div>'
        f'<h3 class="card-title">{e(p["name"])}</h3>'
        f'<p class="one-line">{e(p["oneLine"])}</p>'
        '<div class="card-meta card-foot">'
        f'<span class="price">대체품 {len(p["alternatives"])} · 최저 <b class="num">{won(low)}</b>원</span>'
        '<span class="go">비교하기<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h13M13 6l6 6-6 6"/></svg></span>'
        "</div></div></a>"
    )


ALT_MARK_BEGIN = "  <!-- ==== 대체품 전체 목록 (build_static.py 자동 생성) ==== -->"
ALT_MARK_END = "  <!-- ==== /대체품 전체 목록 ==== -->"


def alternative_rows(p):
    rows = []
    for a in p["alternatives"]:
        href = a.get("affiliateUrl") or (
            "https://www.coupang.com/np/search?q=" + e(a.get("coupangQuery") or a["name"])
        )
        rows.append(
            "<li>"
            f'<span class="nm"><b>{e(a["brand"])}</b> {e(a["name"])}'
            f'<em>{e(a.get("point", ""))}</em></span>'
            f'<span class="pr"><b>{e(a["price"])}</b>'
            f'<a href="{href}" target="_blank" rel="sponsored nofollow noopener">쿠팡에서 보기</a></span>'
            "</li>"
        )
    return "".join(rows)


def write_index_alternatives():
    """index.html 본문에 품절템 24종 × 대체품 72종을 정적 HTML 로 그려 넣는다.
    JS 없이도(크롤러 기준) 가격·장단점·제휴 링크가 HTML 안에 그대로 존재하게 하는 것이 목적."""
    src = open(INDEX, encoding="utf-8").read()
    groups = "".join(
        "<article class=\"alt-group\">"
        f'<h3><a href="/item/{p["id"]}/">{e(p["name"])}</a>'
        f'<span>대체품 {len(p["alternatives"])}</span></h3>'
        f'<p class="alt-group-note">{e(p["oneLine"])}</p>'
        f'<ul class="altl">{alternative_rows(p)}</ul>'
        "</article>"
        for p in PRODUCTS
    )
    block = (
        ALT_MARK_BEGIN
        + "\n  <section class=\"listing alts-all\" id=\"alternatives\">\n    <div class=\"wrap\">\n"
        + "      <div class=\"sec-head\">\n        <div class=\"sec-lead\">\n"
        + "          <span class=\"sec-index\">02</span>\n          <div>\n"
        + "            <span class=\"eyebrow\">All alternatives</span>\n"
        + f"            <h2>대체품 {sum(len(p['alternatives']) for p in PRODUCTS)}가지 전체 목록</h2>\n"
        + "          </div>\n        </div>\n"
        + "        <p class=\"sec-sub\">품절·구하기 힘든 템 "
        + f"{len(PRODUCTS)}종마다 실제 후기로 고른 대체품 3가지를 가격과 한 줄 평으로 정리했습니다. "
        + "제품명을 누르면 품절 이유와 장단점 비교 상세 페이지로 이동합니다.</p>\n"
        + "      </div>\n      <div class=\"alt-groups\">"
        + groups
        + "</div>\n    </div>\n  </section>\n"
        + ALT_MARK_END
    )
    if ALT_MARK_BEGIN in src:
        src = re.sub(
            re.escape(ALT_MARK_BEGIN) + r".*?" + re.escape(ALT_MARK_END), lambda m: block, src, count=1, flags=re.S
        )
    else:
        anchor = '  <!-- ===== 고르는 법 ===== -->'
        if anchor not in src:
            raise SystemExit("고르는 법 섹션을 찾지 못해 대체품 목록을 넣을 자리가 없습니다.")
        src = src.replace(anchor, block + "\n\n" + anchor, 1)
    open(INDEX, "w", encoding="utf-8").write(src)
    print("index.html 대체품 전체 목록 삽입")


def fill_index():
    src = open(INDEX, encoding="utf-8").read()
    cards = "\n        ".join(static_card(p, i) for i, p in enumerate(PRODUCTS))
    pat = re.compile(r'(<div class="grid" id="cards">)(.*?)(</div>\s*\n\s*<div class="empty")', re.S)
    if not pat.search(src):
        raise SystemExit("#cards 블록을 찾지 못했습니다.")
    src = pat.sub(lambda m: m.group(1) + "\n        " + cards + "\n      " + m.group(3), src, count=1)
    open(INDEX, "w", encoding="utf-8").write(src)
    print("index.html 정적 카드", len(PRODUCTS), "개 삽입")


# ---------------------------------------------------------------- 3. 상품 페이지


def item_page(p, idx):
    url = f"{SITE}/item/{p['id']}/"
    title = f"{p['name']} 품절 대체품 3가지 비교 | 템찾기 TEMFIND"
    desc = f"{p['oneLine']} 품절 이유와 대체품 3가지의 가격·유사도·장단점을 실제 후기로 비교했습니다."

    alts = []
    for a in p["alternatives"]:
        pros = "".join(f"<li>{e(x)}</li>" for x in a.get("pros", []))
        cons = "".join(f"<li>{e(x)}</li>" for x in a.get("cons", []))
        href = a.get("affiliateUrl") or (
            "https://www.coupang.com/np/search?q=" + e(a.get("coupangQuery") or a["name"])
        )
        alts.append(
            f'<article class="alt">'
            f'<div class="alt-top"><span class="alt-rank">대체품 {a["rank"]}</span>'
            f'<span class="alt-brand">{e(a["brand"])}</span></div>'
            f'<h3 class="alt-name">{e(a["name"])}</h3>'
            f'<div class="alt-price"><span><b>{e(a["price"])}</b></span>'
            f'<span>{e(a.get("priceBasis", ""))}</span>'
            f'<span class="sim">유사도 {a["similarity"]}%'
            f'<span class="sim-bar"><i style="width:{a["similarity"]}%"></i></span></span></div>'
            f'<p class="alt-point">{e(a.get("point", ""))}</p>'
            f'<p class="alt-review">{e(a.get("reviewSummary", ""))}</p>'
            f'<div class="pc"><div><h3>장점</h3><ul class="pros">{pros}</ul></div>'
            f'<div><h3>단점</h3><ul class="cons">{cons}</ul></div></div>'
            f'<a class="alt-cta" href="{href}" data-alt="{e(a["brand"] + " " + a["name"])}" target="_blank" rel="sponsored nofollow noopener">'
            f'쿠팡에서 {e(a["price"])} 확인'
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h13M13 6l6 6-6 6"/></svg>'
            "</a></article>"
        )

    srcs = "".join(
        f'<li><a href="{e(s["url"])}" target="_blank" rel="noopener nofollow">{e(s["label"])}</a></li>'
        for s in p.get("sources", [])
    )

    others = [q for q in PRODUCTS if q["id"] != p["id"]][:10]
    rel = "".join(f'<li><a href="/item/{q["id"]}/">{e(q["name"])}</a></li>' for q in others)

    ld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "템찾기", "item": f"{SITE}/"},
            {"@type": "ListItem", "position": 2, "name": p["name"], "item": url},
        ],
    }
    extra = '<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False) + "</script>"

    body = f"""<main>
<div class="wrap">
  <nav class="crumb" aria-label="위치">
    <a href="/">템찾기</a> › <a href="/#list">{e(CAT[p["category"]])}</a> ›
    <span aria-current="page">{e(p["name"])}</span>
  </nav>
  <article class="item">
    <header class="item-head">
      <div class="item-badges">
        <span>{e(CAT[p["category"]])}</span>
        <span class="st-{p["status"]}">{e(p["statusLabel"])}</span>
        <span>조사일 {UPDATED}</span>
      </div>
      <h1>{e(p["name"])} — 품절 대체품 3가지 비교</h1>
      <p class="item-lead">{e(p["oneLine"])}</p>
      <ul class="item-facts">
        <li>브랜드<b>{e(p["brand"])}</b></li>
        <li>판매가<b>{e(p["price"])}</b></li>
        <li>구성<b>{e(p.get("priceUnit", "-"))}</b></li>
        <li>용량당 가격<b>{e(p.get("priceCompare", "-"))}</b></li>
        <li>대체품 최저<b>{won(min_price(p))}원</b></li>
      </ul>
    </header>

    <section class="item-sec">
      <h2><span class="n">01</span>왜 지금 구할 수 없나</h2>
      <p>{e(p.get("soldOutReason", ""))}</p>
    </section>

    <section class="item-sec">
      <h2><span class="n">02</span>이 제품이 인기인 이유</h2>
      <p>{e(p.get("whyHot", ""))}</p>
    </section>

    <section class="item-sec">
      <h2><span class="n">03</span>사기 전에 알아둘 점</h2>
      <p>{e(p.get("caution", ""))}</p>
    </section>

    <section class="item-sec" id="alternatives">
      <h2><span class="n">04</span>대신 살 수 있는 제품 3가지</h2>
      <p>아래 가격은 {UPDATED} 조사 시점의 판매처 표기 가격이며, 각 대체품에 가격 출처를 함께 적었습니다. 쿠폰·카드 할인에 따라 결제 금액은 달라질 수 있습니다.</p>
      {''.join(alts)}
    </section>

    <section class="item-sec">
      <h2><span class="n">05</span>이 글의 출처</h2>
      <ul class="src">{srcs}</ul>
      <p class="item-note">제품 정보와 후기 요약은 위 공개 자료와 판매 페이지의 리뷰를 정리한 것이며, 개인의 사용감과 다를 수 있습니다.</p>
    </section>

    <section class="item-sec">
      <h2><span class="n">06</span>함께 많이 찾는 품절템</h2>
      <ul class="related">{rel}</ul>
    </section>
  </article>
</div>
<script>
(function () {{
  var ID = {json.dumps(p['id'])}, NAME = {json.dumps(p['name'], ensure_ascii=False)};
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
}})();
</script>
</main>"""
    return page(title, desc, url, body, extra)


def write_items():
    n = 0
    for idx, p in enumerate(PRODUCTS):
        d = os.path.join(ROOT, "item", p["id"])
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(item_page(p, idx))
        n += 1
    print("상품 페이지", n, "개 생성")


# ---------------------------------------------------------------- 4. about


def write_about():
    url = f"{SITE}/about/"
    rows = "".join(
        f'<li><a href="/item/{p["id"]}/">{e(p["name"])}</a> <span>{e(p["statusLabel"])}</span></li>'
        for p in PRODUCTS
    )
    body = f"""<main>
<div class="wrap">
  <nav class="crumb" aria-label="위치"><a href="/">템찾기</a> › <span aria-current="page">이용안내</span></nav>
  <article class="item">
    <header class="item-head">
      <div class="item-badges"><span>이용안내</span><span>조사일 {UPDATED}</span></div>
      <h1>템찾기(TEMFIND) 이용안내</h1>
      <p class="item-lead">품절된 인기템과 그 대신 살 수 있는 제품을 실제 후기와 가격으로 비교해 정리하는 사이트입니다.</p>
    </header>

    <section class="item-sec">
      <h2><span class="n">01</span>무엇을 하는 사이트인가요</h2>
      <p>템찾기는 매대에서 사라진 인기 제품(품절템)을 모아, 지금 실제로 구할 수 있는 대체품을 가격·유사도·장단점으로 비교해 정리합니다.
      현재 Vol.05(2026년 12월) 기준 품절·구하기 힘든 템 {len(PRODUCTS)}종과 대체품 {sum(len(p['alternatives']) for p in PRODUCTS)}종을 다루고 있습니다.</p>
    </section>

    <section class="item-sec">
      <h2><span class="n">02</span>어떻게 조사하나요</h2>
      <p>① 품절 여부는 판매처 재고 표시와 매장·온라인 판매 동향으로 확인합니다.
      ② 대체품은 성분·사양이 같은지, 용량당 가격으로 환산하면 어떤지를 먼저 비교합니다.
      ③ 후기는 판매 페이지의 실제 구매 후기에서 '아쉬운 점'을 중심으로 요약합니다.
      ④ 가격은 조사 시점의 판매처 표기 가격이며, 쿠폰·카드 할인·색상에 따라 달라질 수 있습니다.</p>
    </section>

    <section class="item-sec">
      <h2><span class="n">03</span>광고·제휴 안내</h2>
      <p>이 사이트의 링크에는 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 제공받는 제휴 링크가 포함되어 있습니다.
      수수료는 구매자에게 부과되지 않으며, 어떤 제품을 대체품으로 고르는지는 수수료와 무관하게 가격·후기·성분 기준으로 정합니다.</p>
      <p>사이트에는 Google AdSense 광고가 게재될 수 있습니다. 광고 영역은 본문과 구분해 표시합니다.</p>
    </section>

    <section class="item-sec" id="privacy">
      <h2><span class="n">04</span>개인정보처리방침</h2>
      <p>템찾기는 회원가입 없이 이용할 수 있으며, 이름·전화번호 같은 개인정보를 직접 수집하지 않습니다.</p>
      <p><b>1. 접속 기록과 쿠키</b><br />
      사이트 이용 현황을 파악하기 위해 Google Analytics 4를 사용하며, 이 과정에서 쿠키와 접속 기록(방문 페이지, 브라우저 종류, 대략적인 지역)이 Google에 전송될 수 있습니다.</p>
      <p><b>2. 광고 쿠키</b><br />
      Google을 비롯한 제3자 광고 사업자는 쿠키를 사용해 이전 방문 기록을 바탕으로 광고를 게재할 수 있습니다.
      Google의 광고 쿠키 사용으로 Google과 파트너가 이 사이트 및 다른 사이트 방문 기록을 바탕으로 광고를 표시할 수 있으며,
      사용자는 <a href="https://adssettings.google.com" target="_blank" rel="noopener">Google 광고 설정</a>에서 맞춤 광고를 해제할 수 있습니다.
      쿠키 저장을 원하지 않으면 브라우저 설정에서 차단할 수 있으나, 일부 기능이 제한될 수 있습니다.</p>
      <p><b>3. 제휴 링크</b><br />
      대체품 구매 버튼은 쿠팡 파트너스 제휴 링크로 연결되며, 이동한 판매처에서의 개인정보 처리는 해당 사업자의 방침을 따릅니다.</p>
      <p><b>4. 문의</b><br />
      {CONTACT}</p>
    </section>

    <section class="item-sec">
      <h2><span class="n">05</span>전체 품절템 목록</h2>
      <ul class="src">{rows}</ul>
    </section>
  </article>
</div>
</main>"""
    d = os.path.join(ROOT, "about")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
        f.write(page("이용안내 · 광고 제휴 안내 · 개인정보처리방침 | 템찾기 TEMFIND",
                     "템찾기의 조사 방법, 쿠팡 파트너스 제휴 고지, Google 애드센스 광고와 쿠키, 개인정보처리방침을 안내합니다.",
                     url, body))
    print("about 페이지 생성")


# ---------------------------------------------------------------- 5. sitemap


def write_sitemap():
    urls = [(f"{SITE}/", "1.0"), (f"{SITE}/about/", "0.5")] + [
        (f"{SITE}/item/{p['id']}/", "0.8") for p in PRODUCTS
    ]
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


if __name__ == "__main__":
    strip_ad_placeholders()
    split_css()
    fill_index()
    write_index_alternatives()
    write_items()
    write_about()
    write_sitemap()
    print("완료")
