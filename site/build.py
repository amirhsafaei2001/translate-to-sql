"""Write docs/index.html (English) and docs/fa/index.html (Persian), served by GitHub Pages.

python -m site.build    is taken by Python itself, so run: python site/build.py
"""

import json
import re
import sys
from collections import Counter
from datetime import date
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from content import EN, FA, REPO  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HOME = "https://amirhsafaei2001.github.io/translate-to-sql/"


def scores() -> list[tuple[str, str, str]]:
    """Questions, right answers and silent wrong ones of the Persian shop, the clinic and English."""
    found = []
    for log, letter in (("step-13-round-2", "U"), ("step-13-round-2", "V"), ("step-10-llama", "E")):
        lines = (ROOT / "reports" / f"{log}.jsonl").read_text(encoding="utf-8").splitlines()
        count = Counter(e["outcome"] for e in map(json.loads, lines) if e["id"][0] == letter)
        found.append((str(sum(count.values())), str(count["correct"]), str(count["wrong"])))
    return found


def digits(text: str, c: dict) -> str:
    return text.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if c["lang"] == "fa" else text


def panel(number: int, p: dict) -> str:
    words = "".join(
        f'<span class="w" data-thread="{t}">{escape(w)}</span>' if t else escape(w)
        for w, t in p["words"]
    )
    if "clauses" in p:
        parts = []
        for text, thread, value in p["clauses"]:
            sql = re.sub(r"\b(SELECT|FROM|ORDER BY|DESC|LIMIT|GROUP BY|WHERE|AND)\b", r"<b>\1</b>", escape(text))
            chip = f' <i dir="auto">{escape(value)}</i>' if value else ""
            parts.append(f'<span class="c" data-thread="{thread}">{sql}{chip}</span>')
        end = f'<p class="sql" dir="ltr">{" ".join(parts)}</p>'
    else:
        kind = "loose" if "loose" in p else "cut"
        end = f'<p class="reply {kind}">{escape(p[kind])}</p>'
    hidden = "" if number == 0 else " data-later"
    return (
        f'<figure class="panel" id="q{number + 1}"{hidden}><p class="sentence">{words}</p>{end}'
        f"<figcaption>{escape(p['note'])}</figcaption></figure>"
    )


def page(c: dict) -> str:
    up = "../" if c["path"] else ""
    url = HOME + c["path"]
    plain = lambda html: re.sub(r"<[^>]+>", "", html)  # noqa: E731
    data = [
        {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Translate To SQL",
         "alternateName": ["translate-to-sql", "تبدیل پرسش فارسی به SQL"], "description": c["description"],
         "url": url, "inLanguage": ["en", "fa"], "applicationCategory": "DeveloperApplication",
         "operatingSystem": "Windows, Linux", "softwareRequirements": "Python 3.12, Ollama",
         "license": "https://opensource.org/license/mit", "isAccessibleForFree": True,
         "codeRepository": REPO, "sameAs": [REPO], "image": f"{HOME}assets/card.jpg",
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}},
        {"@context": "https://schema.org", "@type": "FAQPage", "inLanguage": c["lang"],
         "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in c["faq"]]},
    ]  # fmt: skip
    rows = "".join(
        f'<tr><th scope="row"><bdi>{name}</bdi></th>' + "".join(f"<td>{digits(v, c)}</td>" for v in values) + "</tr>"
        for name, values in zip(c["test_names"], scores(), strict=True)
    )
    li = lambda items: "".join(f"<li>{x}</li>" for x in items)  # noqa: E731
    steps = "".join(f'<li><p>{text}</p><pre dir="ltr"><code>{escape(code)}</code></pre></li>' for text, code in c["start"])
    asks = "".join(f'<li><a href="#q{i + 1}">{escape("".join(w for w, _ in p["words"]))}</a></li>' for i, p in enumerate(c["panels"]))
    return f"""<!doctype html>
<html lang="{c['lang']}" dir="{c['dir']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{c['title']}</title>
<meta name="description" content="{escape(c['description'])}">
<link rel="canonical" href="{url}">
<link rel="alternate" hreflang="en" href="{HOME}">
<link rel="alternate" hreflang="fa" href="{HOME}fa/">
<link rel="alternate" hreflang="x-default" href="{HOME}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Translate To SQL">
<meta property="og:title" content="{c['title']}">
<meta property="og:description" content="{escape(c['description'])}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="{'fa_IR' if c['lang'] == 'fa' else 'en_US'}">
<meta property="og:image" content="{HOME}assets/card.jpg">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#f2f6ec">
<link rel="icon" href="{up}assets/icon.svg">
<script src="{up}assets/language.js"></script>
<link rel="preload" href="{up}assets/Vazirmatn.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{up}assets/site.css">
<script type="module" src="{up}assets/threads.js"></script>
{''.join(f'<script type="application/ld+json">{json.dumps(d, ensure_ascii=False)}</script>' for d in data)}
</head>
<body>
<header>
<h1>{c['h1']}</h1>
<nav><a href="{REPO}">{c['code']}</a> <a href="{c['other_path']}" hreflang="{c['other_lang']}" lang="{c['other_lang']}" data-language="{c['other_lang']}">{c['other']}</a></nav>
<p class="lead">{c['lead']}</p>
</header>
<main>
<section class="loom" aria-label="{c['pick']}">
{''.join(panel(i, p) for i, p in enumerate(c['panels']))}
<div class="asks"><p>{c['pick']}</p><ul>{asks}</ul></div>
</section>
<section class="start"><h2>{c['start_title']}</h2><div><ol>{steps}</ol><p class="aside">{c['start_note']}</p></div></section>
<section class="app"><h2>{c['app_title']}</h2><div><p>{c['app']}</p></div><img src="{up}assets/app-{c['lang']}.jpg" alt="{escape(c['app_alt'])}" width="1280" height="809" loading="lazy"></section>
<section><h2>{c['can_title']}</h2><ul class="lines">{li(c['can'])}</ul></section>
<section><h2>{c['cannot_title']}</h2><ul class="lines">{li(c['cannot'])}</ul></section>
<section class="dark"><h2>{c['test_title']}</h2><div><p>{c['test']}</p><div class="scroll"><table><thead><tr>{''.join(f'<th scope="col">{x}</th>' for x in c['test_head'])}</tr></thead><tbody>{rows}</tbody></table></div><p>{c['test_note']}</p><p><a href="{REPO}/blob/main/reports/step-13-results.md">{c['test_link']}</a></p></div></section>
<section><h2>{c['safe_title']}</h2><div><ul class="lines">{li(c['safe'])}</ul><p class="aside">{c['safe_note']}</p></div></section>
<section><h2>{c['use_title']}</h2><div><p>{c['use'].replace('{repo}', REPO)}</p><pre dir="ltr"><code>{escape(c['use_code'])}</code></pre></div></section>
<section><h2>{c['faq_title']}</h2><dl>{''.join(f'<dt>{q}</dt><dd>{a}</dd>' for q, a in c['faq'])}</dl></section>
</main>
<footer><p>{c['footer']}</p><p><a href="{REPO}">{c['code']}</a></p></footer>
</body>
</html>
"""


def main() -> None:
    docs = ROOT / "docs"
    today = date.today().isoformat()
    for c in (EN, FA):
        target = docs / c["path"] / "index.html"
        target.write_text(page(c), encoding="utf-8", newline="\n")
    links = "".join(f'<xhtml:link rel="alternate" hreflang="{h}" href="{HOME}{p}"/>' for h, p in (("en", ""), ("fa", "fa/"), ("x-default", "")))
    urls = "".join(f"<url><loc>{HOME}{p}</loc><lastmod>{today}</lastmod>{links}</url>" for p in ("", "fa/"))
    (docs / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        f'xmlns:xhtml="http://www.w3.org/1999/xhtml">{urls}</urlset>\n', encoding="utf-8", newline="\n")  # fmt: skip
    faq = "\n".join(f"- {q} {a}" for q, a in EN["faq"])
    tests = "; ".join(
        f"{name}: {right} of {asked} right, {wrong} wrong without a warning"
        for name, (asked, right, wrong) in zip(EN["test_names"], scores(), strict=True)
    )
    (docs / "llms.txt").write_text(
        f"# Translate To SQL\n\n> {EN['description']}\n\n"
        f"Tests of llama3.1:8b on unseen questions, one run each. {tests}.\n\n"
        f"## Links\n\n- [Source code and README]({REPO})\n- [Persian page]({HOME}fa/)\n- [HTTP API]({REPO}/blob/main/guides/api.md)\n"
        f"- [MCP server]({REPO}/blob/main/guides/mcp.md)\n- [Test results]({REPO}/blob/main/reports/step-13-results.md)\n\n## Questions\n\n{faq}\n",
        encoding="utf-8", newline="\n")  # fmt: skip
    (docs / ".nojekyll").touch()
    print("written")


if __name__ == "__main__":
    main()
