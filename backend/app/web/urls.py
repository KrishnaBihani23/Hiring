"""URL and domain helpers: registrable domains, same-site checks, and the
domains that are never a company's own website (job portals, directories,
social media, news, marketplaces)."""

from urllib.parse import urljoin, urlsplit, urlunsplit

# Second-level suffixes under which the registrable domain has three labels
# (example.co.in, example.com.au). Small, explicit list - no network lookups.
_MULTI_PART_SUFFIXES = {
    "co.in", "net.in", "org.in", "firm.in", "gen.in", "ind.in", "ac.in", "edu.in", "res.in", "gov.in", "nic.in",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "ltd.uk", "plc.uk",
    "com.au", "net.au", "org.au", "com.sg", "com.my", "co.nz", "co.za", "com.br", "co.jp", "com.cn", "com.hk",
    "co.id", "com.ph", "com.vn", "co.th", "ae.org", "com.mx", "com.tr", "com.ar", "co.kr",
}

# Never treated as a company's official site.
BLOCKED_DOMAINS = {
    # job portals / ATS-hosted boards (boards are handled separately in jobs)
    "naukri.com", "indeed.com", "indeed.co.in", "linkedin.com", "lnkd.in", "glassdoor.com", "glassdoor.co.in",
    "monster.com", "monsterindia.com", "foundit.in", "shine.com", "timesjobs.com", "instahyre.com", "wellfound.com",
    "angel.co", "internshala.com", "cutshort.io", "iimjobs.com", "hirist.com", "hirist.tech", "apna.co",
    "workindia.in", "freshersworld.com", "unstop.com", "hirect.in", "jobhai.com", "quikr.com", "olx.in",
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "zohorecruit.com", "zohorecruit.in",
    "smartrecruiters.com", "keka.com", "darwinbox.in", "freshteam.com", "breezy.hr", "recruitee.com",
    "jobvite.com", "myworkdayjobs.com", "icims.com", "taleo.net", "successfactors.com", "simplyhired.com",
    "careerbuilder.com", "ziprecruiter.com", "jooble.org", "talent.com", "adzuna.in", "jobrapido.com",
    # directories, data and review sites
    "justdial.com", "sulekha.com", "indiamart.com", "tradeindia.com", "zaubacorp.com", "tofler.in",
    "crunchbase.com", "tracxn.com", "clutch.co", "goodfirms.co", "ambitionbox.com", "yellowpages.com",
    "owler.com", "zoominfo.com", "dnb.com", "f6s.com", "startupindia.gov.in", "inc42.com", "yourstory.com",
    "mapquest.com", "yelp.com", "g2.com", "capterra.com", "designrush.com", "sortlist.com", "themanifest.com",
    "producthunt.com", "pitchbook.com", "cbinsights.com", "craft.co", "comparably.com", "kununu.com",
    "rocketreach.co", "apollo.io", "signalhire.com", "lusha.com", "contactout.com", "leadiq.com",
    "companiesmarketcap.com", "instafinancials.com", "thecompanycheck.com", "falconebiz.com", "corpository.com",
    "magicpin.in", "nearbuy.com", "dial4trade.com", "exportersindia.com", "grotal.com", "asklaila.com",
    "trustpilot.com", "mouthshut.com", "builtin.com", "topdevelopers.co", "itfirms.co", "techbehemoths.com",
    "extract.co", "seedtable.com", "startupranking.com", "bizdb.co", "allevents.in", "meetup.com",
    # social, community, encyclopaedias, hosting
    "facebook.com", "fb.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "youtu.be", "medium.com",
    "quora.com", "reddit.com", "wikipedia.org", "wikimedia.org", "pinterest.com", "threads.net", "tiktok.com",
    "github.com", "gitlab.com", "bitbucket.org", "stackoverflow.com", "slideshare.net", "scribd.com",
    "behance.net", "dribbble.com", "wordpress.com", "blogspot.com", "substack.com", "wix.com", "google.com",
    "google.co.in", "goo.gl", "bing.com", "yahoo.com", "apple.com", "play.google.com", "whatsapp.com", "t.me",
    "telegram.org", "discord.com", "notion.site", "sites.google.com",
    # news
    "economictimes.indiatimes.com", "indiatimes.com", "livemint.com", "moneycontrol.com", "business-standard.com",
    "thehindu.com", "thehindubusinessline.com", "hindustantimes.com", "timesofindia.com", "ndtv.com",
    "financialexpress.com", "punemirror.com", "punemirror.in", "deccanherald.com", "news18.com", "zeenews.india.com",
    "indianexpress.com", "forbes.com", "forbesindia.com", "businesstoday.in", "entrackr.com", "vccircle.com",
    "techcrunch.com", "bloomberg.com", "reuters.com", "prnewswire.com", "businesswire.com",
    # marketplaces and real estate listings (offices "in Baner" etc.)
    "amazon.in", "amazon.com", "flipkart.com", "magicbricks.com", "99acres.com", "housing.com", "nobroker.in",
    "commonfloor.com", "makaan.com", "squareyards.com", "wework.com", "awfis.com", "91springboard.com",
    "cowrks.com", "smartworks.co", "innov8.work", "regus.com",
}


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def registrable_domain(host_or_url: str) -> str:
    """example.com for www.careers.example.com; example.co.in for a.example.co.in."""
    host = host_of(host_or_url) if "/" in host_or_url or ":" in host_or_url else host_or_url.lower().rstrip(".")
    labels = [label for label in host.split(".") if label]
    if len(labels) <= 2:
        return ".".join(labels)
    if ".".join(labels[-2:]) in _MULTI_PART_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_blocked_domain(host_or_url: str) -> bool:
    host = host_of(host_or_url) if "/" in host_or_url else host_or_url.lower()
    reg = registrable_domain(host)
    if reg in BLOCKED_DOMAINS:
        return True
    # Exact multi-label entries (economictimes.indiatimes.com, play.google.com)
    parts = host.split(".")
    return any(".".join(parts[i:]) in BLOCKED_DOMAINS for i in range(len(parts) - 1))


def same_site(url: str, domain: str) -> bool:
    """True if url is on the registrable domain `domain` (any subdomain)."""
    return registrable_domain(host_of(url)) == domain


def normalize_url(url: str, base: str | None = None) -> str | None:
    """Absolute http(s) URL without fragment, or None."""
    if not url:
        return None
    url = url.strip()
    if base:
        url = urljoin(base, url)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    netloc = parts.hostname.lower()
    if parts.port and not ((parts.scheme == "http" and parts.port == 80) or (parts.scheme == "https" and parts.port == 443)):
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))


def home_url(domain: str) -> str:
    return f"https://{domain}/"
