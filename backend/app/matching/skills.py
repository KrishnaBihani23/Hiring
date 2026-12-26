"""Skill names, their aliases, and which skills are merely related.

A skill is only ever recognised by its own name or a spelling of it. A related
skill (React against Vue, say) is never counted as the skill itself: the
scoring shows it apart, under "related", so nobody is told they match a
requirement they do not have.
"""

from __future__ import annotations

import re

# canonical name -> the spellings that mean the same skill
ALIASES: dict[str, tuple[str, ...]] = {
    # languages
    "Python": ("python", "python3"),
    "Java": ("java",),
    "JavaScript": ("javascript", "java script", "js", "es6"),
    "TypeScript": ("typescript", "ts"),
    "C++": ("c++", "cpp"),
    "C#": ("c#", "c sharp", "csharp"),
    "C": ("c language", "ansi c"),
    "Go": ("golang", "go lang"),
    "Rust": ("rust",),
    "PHP": ("php",),
    "Ruby": ("ruby",),
    "Kotlin": ("kotlin",),
    "Swift": ("swift",),
    "Scala": ("scala",),
    "R": ("r programming", "r language"),
    "SQL": ("sql",),
    "PL/SQL": ("pl/sql", "plsql"),
    "Shell scripting": ("bash", "shell scripting", "shell script"),
    # web and mobile
    "React": ("react", "react.js", "reactjs"),
    "Next.js": ("next.js", "nextjs"),
    "Angular": ("angular", "angularjs"),
    "Vue": ("vue", "vue.js", "vuejs"),
    "Svelte": ("svelte", "sveltekit"),
    "HTML": ("html", "html5"),
    "CSS": ("css", "css3"),
    "Tailwind CSS": ("tailwind", "tailwind css"),
    "Bootstrap": ("bootstrap",),
    "jQuery": ("jquery",),
    "Redux": ("redux",),
    "React Native": ("react native",),
    "Flutter": ("flutter",),
    "Android": ("android development", "android app", "android"),
    "iOS": ("ios development", "ios app", "ios"),
    # backend frameworks
    "Django": ("django",),
    "Flask": ("flask",),
    "FastAPI": ("fastapi", "fast api"),
    "Node.js": ("node.js", "nodejs", "node js", "node"),
    "Express": ("express.js", "expressjs", "express"),
    "Spring Boot": ("spring boot", "springboot", "spring"),
    ".NET": (".net", "dotnet", "asp.net"),
    "Laravel": ("laravel",),
    "Rails": ("ruby on rails", "rails"),
    "GraphQL": ("graphql",),
    "REST APIs": ("rest api", "rest apis", "restful api", "restful apis", "rest"),
    "Microservices": ("microservices", "micro services"),
    # data and AI
    "Machine Learning": ("machine learning", "ml"),
    "Deep Learning": ("deep learning",),
    "NLP": ("nlp", "natural language processing"),
    "Computer Vision": ("computer vision", "opencv"),
    "Generative AI": ("generative ai", "genai", "gen ai", "llm", "llms", "large language model",
                      "large language models"),
    "LangChain": ("langchain",),
    "RAG": ("rag", "retrieval augmented generation", "retrieval-augmented generation"),
    "Prompt engineering": ("prompt engineering",),
    "TensorFlow": ("tensorflow",),
    "PyTorch": ("pytorch",),
    "scikit-learn": ("scikit-learn", "sklearn", "scikit learn"),
    "Pandas": ("pandas",),
    "NumPy": ("numpy",),
    "Matplotlib": ("matplotlib",),
    "Power BI": ("power bi", "powerbi"),
    "Tableau": ("tableau",),
    "Excel": ("excel", "ms excel", "microsoft excel", "advanced excel"),
    "Statistics": ("statistics", "statistical analysis"),
    "Data analysis": ("data analysis", "data analytics"),
    "Data visualisation": ("data visualisation", "data visualization"),
    "ETL": ("etl", "data pipeline", "data pipelines"),
    "Apache Spark": ("spark", "pyspark", "apache spark"),
    "Hadoop": ("hadoop",),
    "Airflow": ("airflow", "apache airflow"),
    "Databricks": ("databricks",),
    "Snowflake": ("snowflake",),
    "dbt": ("dbt",),
    # databases
    "PostgreSQL": ("postgresql", "postgres", "psql"),
    "MySQL": ("mysql",),
    "SQL Server": ("sql server", "mssql", "ms sql"),
    "Oracle": ("oracle database", "oracle db"),
    "MongoDB": ("mongodb", "mongo"),
    "Redis": ("redis",),
    "Elasticsearch": ("elasticsearch", "elastic search"),
    "SQLite": ("sqlite",),
    "pgvector": ("pgvector",),
    # platform
    "AWS": ("aws", "amazon web services"),
    "Azure": ("azure", "microsoft azure"),
    "Google Cloud": ("gcp", "google cloud"),
    "Docker": ("docker",),
    "Kubernetes": ("kubernetes", "k8s"),
    "Terraform": ("terraform",),
    "Jenkins": ("jenkins",),
    "CI/CD": ("ci/cd", "ci cd", "continuous integration"),
    "Git": ("git", "github", "gitlab", "version control"),
    "Linux": ("linux", "unix"),
    "Nginx": ("nginx",),
    "Kafka": ("kafka", "apache kafka"),
    "RabbitMQ": ("rabbitmq",),
    # quality
    "Unit testing": ("unit testing", "unit tests"),
    "Selenium": ("selenium",),
    "Cypress": ("cypress",),
    "Playwright": ("playwright",),
    "Pytest": ("pytest",),
    "Jest": ("jest",),
    "Manual testing": ("manual testing",),
    "Automation testing": ("automation testing", "test automation"),
    "API testing": ("api testing", "postman"),
    # design and product
    "Figma": ("figma",),
    "UI/UX": ("ui/ux", "ui ux", "user experience design"),
    "Responsive design": ("responsive design", "responsive web design"),
    "Accessibility": ("accessibility", "wcag", "a11y"),
    "Agile": ("agile", "scrum", "kanban"),
    "JIRA": ("jira",),
    # commerce and finance
    "Accounting": ("accounting", "book keeping", "bookkeeping"),
    "Tally": ("tally", "tally erp", "tally prime"),
    "GST": ("gst", "goods and services tax"),
    "TDS": ("tds", "tax deducted at source"),
    "Income tax": ("income tax", "itr", "income tax return"),
    "Auditing": ("auditing", "audit"),
    "Financial analysis": ("financial analysis", "financial modelling", "financial modeling"),
    "Accounts payable": ("accounts payable", "ap process"),
    "Accounts receivable": ("accounts receivable", "ar process"),
    "Bank reconciliation": ("bank reconciliation", "reconciliation"),
    "Payroll": ("payroll",),
    "SAP": ("sap", "sap fico"),
    "QuickBooks": ("quickbooks",),
    "Zoho Books": ("zoho books",),
    "MIS reporting": ("mis reporting", "mis report", "mis"),
    # general
    "Communication": ("communication skills", "verbal communication", "written communication"),
    "Problem solving": ("problem solving", "problem-solving"),
    "Teamwork": ("teamwork", "team player", "collaboration"),
}

# Skills that sit near each other but are NOT each other. Each set is a family:
# knowing one is evidence of nothing more than being related.
RELATED_FAMILIES: tuple[frozenset[str], ...] = (
    frozenset({"React", "Vue", "Angular", "Svelte", "Next.js"}),
    frozenset({"React Native", "Flutter", "Android", "iOS"}),
    frozenset({"Django", "Flask", "FastAPI"}),
    frozenset({"Node.js", "Express"}),
    frozenset({"Java", "Kotlin", "Scala"}),
    frozenset({"C++", "C#", "C", "Rust", "Go"}),
    frozenset({"Python", "Ruby", "PHP"}),
    frozenset({"JavaScript", "TypeScript"}),
    frozenset({"PostgreSQL", "MySQL", "SQL Server", "Oracle", "SQLite"}),
    frozenset({"MongoDB", "Redis", "Elasticsearch"}),
    frozenset({"AWS", "Azure", "Google Cloud"}),
    frozenset({"Docker", "Kubernetes", "Terraform"}),
    frozenset({"Jenkins", "CI/CD"}),
    frozenset({"TensorFlow", "PyTorch", "scikit-learn"}),
    frozenset({"Machine Learning", "Deep Learning", "NLP", "Computer Vision", "Generative AI"}),
    frozenset({"Power BI", "Tableau", "Data visualisation"}),
    frozenset({"Pandas", "NumPy", "Excel"}),
    frozenset({"Apache Spark", "Hadoop", "Databricks"}),
    frozenset({"Selenium", "Cypress", "Playwright"}),
    frozenset({"Pytest", "Jest", "Unit testing"}),
    frozenset({"Manual testing", "Automation testing", "API testing"}),
    frozenset({"Tally", "QuickBooks", "Zoho Books", "SAP"}),
    frozenset({"GST", "TDS", "Income tax"}),
    frozenset({"Accounts payable", "Accounts receivable", "Bank reconciliation"}),
    frozenset({"Accounting", "Auditing", "Financial analysis"}),
)

CANONICAL = {alias: name for name, aliases in ALIASES.items() for alias in aliases}
CANONICAL.update({name.casefold(): name for name in ALIASES})

_RELATED: dict[str, frozenset[str]] = {}
for _family in RELATED_FAMILIES:
    for _skill in _family:
        _RELATED[_skill] = _RELATED.get(_skill, frozenset()) | (_family - {_skill})


def canonical(name: str) -> str | None:
    """The skill a written name refers to, or None if it is not one we know."""
    key = " ".join((name or "").strip().casefold().split())
    return CANONICAL.get(key)


def related_to(skill: str) -> frozenset[str]:
    return _RELATED.get(skill, frozenset())


def is_related(a: str, b: str) -> bool:
    return b in related_to(a)


def _pattern(alias: str) -> str:
    body = re.escape(alias).replace(r"\ ", r"[\s\-]+")
    left = r"(?<![0-9a-z+#.])" if alias[0].isalnum() else r"(?<![0-9a-z])"
    right = r"(?![0-9a-z+#])" if alias[-1].isalnum() else ""
    return left + body + right


# One pattern per skill, longest alias first so "react native" wins over "react".
PATTERNS: list[tuple[str, re.Pattern[str]]] = sorted(
    ((name, re.compile("|".join(_pattern(a) for a in sorted(aliases, key=len, reverse=True)), re.I))
     for name, aliases in ALIASES.items()),
    key=lambda pair: -max(len(a) for a in ALIASES[pair[0]]),
)


def find_in_text(text: str) -> dict[str, tuple[int, int]]:
    """Every known skill the text names, with where it was found.

    Longer names are matched first and their span is blocked out, so "React
    Native" is never also counted as "React".
    """
    found: dict[str, tuple[int, int]] = {}
    taken: list[tuple[int, int]] = []
    for name, pattern in PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < t_end and t_start < end for t_start, t_end in taken):
                continue
            taken.append((start, end))
            found.setdefault(name, (start, end))
            break
    return found
