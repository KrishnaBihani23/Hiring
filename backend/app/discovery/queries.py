"""Search phrases by area, industry and size, aimed at small and medium
companies with an office in Pune."""

import itertools

CITY = "Pune"

# Areas searched. The first six are where Pune's software work is densest;
# the rest widen the net towards the whole city, which is what reaching a
# hundred companies needs. Every other Pune area is still recognised in an
# address (AREA_SPELLINGS), it is just not searched for by name.
AREAS = [
    "Baner", "Hinjewadi", "Kharadi", "Viman Nagar", "Magarpatta", "Wakad",
    "Aundh", "Balewadi", "Hadapsar", "Kalyani Nagar", "Koregaon Park", "Yerwada",
    "Shivajinagar", "Senapati Bapat Road", "Kothrud", "Bavdhan", "Pashan",
    "Pimple Saudagar", "Pimpri-Chinchwad", "Nagar Road", "Mundhwa", "Wagholi",
    "Karve Nagar", "Sinhagad Road", "Tathawade", "Ravet", "Bhosari", "Erandwane",
]

# Spellings found in addresses -> area name shown in the app.
AREA_SPELLINGS = {
    "baner": "Baner", "balewadi": "Balewadi", "hinjewadi": "Hinjewadi", "hinjawadi": "Hinjewadi",
    "kharadi": "Kharadi", "viman nagar": "Viman Nagar", "vimannagar": "Viman Nagar",
    "magarpatta": "Magarpatta", "hadapsar": "Hadapsar", "wakad": "Wakad", "aundh": "Aundh",
    "kalyani nagar": "Kalyani Nagar", "yerwada": "Yerwada", "yerawada": "Yerwada",
    "koregaon park": "Koregaon Park", "shivajinagar": "Shivajinagar", "shivaji nagar": "Shivajinagar",
    "kothrud": "Kothrud", "bavdhan": "Bavdhan", "pimple saudagar": "Pimple Saudagar",
    "pimpri": "Pimpri-Chinchwad", "chinchwad": "Pimpri-Chinchwad", "nagar road": "Nagar Road",
    "senapati bapat road": "Senapati Bapat Road", "sb road": "Senapati Bapat Road", "kalyaninagar": "Kalyani Nagar",
    "sus road": "Sus Road", "pashan": "Pashan", "erandwane": "Erandwane",
    "wagholi": "Wagholi", "talawade": "Talawade", "bhosari": "Bhosari", "nigdi": "Nigdi",
    "swargate": "Swargate", "karve nagar": "Karve Nagar", "warje": "Warje", "sinhagad road": "Sinhagad Road",
    "mundhwa": "Mundhwa", "keshav nagar": "Keshav Nagar", "dhanori": "Dhanori", "vishrantwadi": "Vishrantwadi",
    "ravet": "Ravet", "tathawade": "Tathawade", "punawale": "Punawale",
}

# key -> (label shown in the app, phrase used in searches)
INDUSTRIES: dict[str, tuple[str, str]] = {
    "software": ("Software development", "software development company"),
    "it_services": ("IT services and consulting", "IT services company"),
    "saas": ("SaaS / product", "SaaS product company"),
    "fintech": ("Fintech", "fintech company"),
    "edtech": ("Edtech", "edtech company"),
    "healthtech": ("Healthtech", "healthcare technology company"),
    "ecommerce": ("E-commerce", "e-commerce technology company"),
    "data_ai": ("Data, analytics and AI", "data analytics AI company"),
    "embedded": ("Embedded and electronics", "embedded systems company"),
    "engineering": ("Engineering services", "engineering services company"),
    "automotive": ("Automotive technology", "automotive engineering company"),
    "marketing": ("Digital marketing and design", "digital marketing agency"),
    "manufacturing": ("Manufacturing", "manufacturing company"),
    # Wordings that find software, AI, data and IT companies the broader
    # phrases miss. Each is a different search, so each finds different sites.
    "web_mobile": ("Web and mobile development", "web and mobile app development company"),
    "cloud_devops": ("Cloud and DevOps", "cloud and DevOps services company"),
    "cyber": ("Cyber security", "cyber security services company"),
    "enterprise": ("Enterprise software", "enterprise software company"),
    "product_engineering": ("Product engineering", "product engineering services company"),
    "testing": ("Software testing", "software testing services company"),
    "erp_crm": ("ERP and CRM", "ERP and CRM software company"),
    "outsourcing": ("Software outsourcing", "offshore software development company"),
    "other": ("Other", ""),
}
SEARCH_INDUSTRIES = [k for k in INDUSTRIES if k != "other"]
DEFAULT_INDUSTRIES = ["software", "it_services", "saas", "fintech", "data_ai", "edtech",
                      "web_mobile", "cloud_devops", "enterprise", "product_engineering"]

# key -> phrase used in searches (small and medium companies only)
SIZES: dict[str, str] = {"startup": "startup", "small": "small", "medium": "mid-size"}
DEFAULT_SIZES = ["startup", "small", "medium"]

# Size ranges stored on companies, and the filter groups shown in the app.
SIZE_RANGES = ["1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5000+"]
SIZE_GROUPS = {
    "small": ["1-10", "11-50"],
    "medium": ["51-200", "201-500"],
    "large": ["501-1000", "1001-5000", "5000+"],
}


def size_range_for(count: int) -> str | None:
    if count <= 0:
        return None
    for limit, label in ((10, "1-10"), (50, "11-50"), (200, "51-200"), (500, "201-500"),
                         (1000, "501-1000"), (5000, "1001-5000")):
        if count <= limit:
            return label
    return "5000+"


def build_queries(areas: list[str], industries: list[str], sizes: list[str]) -> list[str]:
    """All search phrases for the chosen filters, interleaved so the first
    few cover different areas and industries."""
    areas = [a for a in areas if a in AREAS] or AREAS
    industries = [i for i in industries if i in SEARCH_INDUSTRIES] or DEFAULT_INDUSTRIES
    sizes = [s for s in sizes if s in SIZES] or DEFAULT_SIZES
    combos = []
    for round_index, (size, industry) in enumerate(itertools.product(sizes, industries)):
        for offset in range(len(areas)):
            area = areas[(offset + round_index) % len(areas)]
            phrase = INDUSTRIES[industry][1]
            combos.append((offset, round_index, f"{SIZES[size]} {phrase} in {area} {CITY} office"))
    combos.sort(key=lambda c: (c[0], c[1]))
    return list(dict.fromkeys(q for _, _, q in combos))
