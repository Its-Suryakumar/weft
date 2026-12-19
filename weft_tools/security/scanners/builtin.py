"""Built-in deterministic detectors.

A curated, dependency-free rule set covering high-signal credential formats,
personal data, sensitive URLs and prompt-injection phrasing. It is *not* a
replacement for dedicated scanners such as Gitleaks; it exists so the
publishing gate works with zero external tools. External scanners can be added
behind the same :class:`Match` interface later.

Prompt-injection rules are heuristics with low confidence: they cannot detect
every attack and a match is not proof of malicious intent.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlsplit

from weft_tools.security.findings import Confidence, Severity

RULESET_VERSION = "0.1.0"


@dataclass(frozen=True)
class Rule:
    id: str
    category: str  # secret | pii | infrastructure | prompt_injection
    title: str
    severity: Severity
    confidence: Confidence
    impact: str
    remediation: str
    pattern: re.Pattern[str] | None = None
    group: int = 0
    check: Callable[[str], bool] | None = None


@dataclass
class Match:
    rule: Rule
    value: str
    start: int
    severity: Severity
    notes: list[str] = field(default_factory=list)


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    return -sum(c / len(value) * math.log2(c / len(value)) for c in counts.values())


def luhn_ok(number: str) -> bool:
    digits = [int(d) for d in number if d.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


_PLACEHOLDER = re.compile(r"(x{4,}|\*{3,}|<[^>]*>|your[_-]|example|placeholder|redacted|dummy|changeme|\$\{|\{\{)", re.I)


def _not_placeholder_and_random(value: str) -> bool:
    return not _PLACEHOLDER.search(value) and shannon_entropy(value) >= 3.0


def _valid_ipv4(value: str) -> bool:
    return all(0 <= int(p) <= 255 for p in value.split("."))


# Explanatory text, not credentials (the S105 rule matches on the names).
_SECRET_IMPACT = "Anyone, including AI agents and crawlers, can read and reuse this credential."  # noqa: S105
_SECRET_FIX = "Remove the value from the website, revoke and rotate the credential, then rebuild."  # noqa: S105

RULES: list[Rule] = [
    # ------------------------------------------------------------------ secrets
    Rule(
        "aws-access-key-id",
        "secret",
        "AWS access key ID",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b((?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16})\b"),
        1,
    ),
    Rule(
        "aws-secret-access-key",
        "secret",
        "AWS secret access key",
        Severity.CRITICAL,
        Confidence.MEDIUM,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"(?i)aws_?secret_?(?:access_?)?key['\"]?\s*[:=]\s*['\"]?([A-Za-z0-9/+=]{40})(?![A-Za-z0-9/+=])"),
        1,
    ),
    Rule(
        "github-token",
        "secret",
        "GitHub token",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b((?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255})\b"),
        1,
    ),
    Rule(
        "gitlab-token",
        "secret",
        "GitLab personal access token",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b(glpat-[A-Za-z0-9_-]{20,})\b"),
        1,
    ),
    Rule(
        "slack-token",
        "secret",
        "Slack token",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b(xox[abprs]-[A-Za-z0-9-]{10,250})\b"),
        1,
    ),
    Rule(
        "slack-webhook",
        "secret",
        "Slack incoming webhook URL",
        Severity.HIGH,
        Confidence.HIGH,
        "Anyone can post messages into the connected Slack channel.",
        _SECRET_FIX,
        re.compile(r"(https://hooks\.slack\.com/services/[A-Za-z0-9_/-]{20,})"),
        1,
    ),
    Rule(
        "stripe-secret-key",
        "secret",
        "Stripe live secret or restricted key",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b((?:sk|rk)_live_[A-Za-z0-9]{16,247})\b"),
        1,
    ),
    Rule(
        "openai-api-key",
        "secret",
        "OpenAI API key",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b(sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}|sk-[A-Za-z0-9]{48})\b"),
        1,
    ),
    Rule(
        "anthropic-api-key",
        "secret",
        "Anthropic API key",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b(sk-ant-[a-z]+\d{2}-[A-Za-z0-9_-]{80,})"),
        1,
    ),
    Rule(
        "google-api-key",
        "secret",
        "Google API key",
        Severity.HIGH,
        Confidence.MEDIUM,
        "Usable by anyone unless restricted; browser keys are sometimes intentionally public.",
        "Confirm the key is restricted by HTTP referrer and API scope; otherwise rotate it.",
        re.compile(r"\b(AIza[0-9A-Za-z_-]{35})(?![0-9A-Za-z_-])"),
        1,
    ),
    Rule(
        "private-key",
        "secret",
        "Private key block",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----)"),
        1,
    ),
    Rule(
        "jwt",
        "secret",
        "JSON Web Token",
        Severity.HIGH,
        Confidence.MEDIUM,
        "A bearer token may grant access to an account or API until it expires.",
        "Remove the token from the website and invalidate the session it belongs to.",
        re.compile(r"\b(eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"),
        1,
    ),
    Rule(
        "connection-string",
        "secret",
        "Database or broker connection string with credentials",
        Severity.CRITICAL,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(
            r"\b((?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?|mssql)://"
            r"[^\s:/@'\"<>]+:[^\s@'\"<>]+@[^\s'\"<>]+)"
        ),
        1,
    ),
    Rule(
        "url-embedded-credentials",
        "secret",
        "URL with embedded username and password",
        Severity.HIGH,
        Confidence.HIGH,
        _SECRET_IMPACT,
        _SECRET_FIX,
        re.compile(r"\b(https?://[^\s:/@'\"<>]+:[^\s@/'\"<>]+@[^\s'\"<>]+)"),
        1,
    ),
    Rule(
        "generic-credential",
        "secret",
        "Credential-like assignment",
        Severity.MEDIUM,
        Confidence.LOW,
        "May expose a password or key; requires manual review.",
        "Review the value; remove it and rotate if it is a real credential.",
        re.compile(
            r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)"
            r"['\"]?\s*[:=]\s*['\"]?([^\s'\"<>,;]{8,128})"
        ),
        1,
        _not_placeholder_and_random,
    ),
    # ------------------------------------------------------------------ personal data
    Rule(
        "email-address",
        "pii",
        "Email address",
        Severity.INFO,
        Confidence.HIGH,
        "Email addresses become available to agents and harvesters.",
        "Confirm publication is intended; consider a contact form for personal addresses.",
        re.compile(r"\b([A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,24})\b"),
        1,
    ),
    Rule(
        "payment-card",
        "pii",
        "Payment card number",
        Severity.HIGH,
        Confidence.MEDIUM,
        "Payment card data must not be published (PCI DSS).",
        "Remove the number from the website and investigate how it was published.",
        re.compile(r"(?<![\w-])((?:\d[ -]?){12,18}\d)(?![\w-])"),
        1,
        luhn_ok,
    ),
    Rule(
        "us-ssn",
        "pii",
        "US Social Security number pattern",
        Severity.HIGH,
        Confidence.LOW,
        "National identifiers enable identity theft.",
        "Remove the identifier and review how it was published.",
        re.compile(r"\b((?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4})\b"),
        1,
    ),
    # ------------------------------------------------------------------ infrastructure
    Rule(
        "private-ip-address",
        "infrastructure",
        "Private or link-local IP address",
        Severity.MEDIUM,
        Confidence.MEDIUM,
        "Reveals internal network layout useful for targeting.",
        "Remove internal addresses from public content.",
        re.compile(r"\b(10(?:\.\d{1,3}){3}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|192\.168(?:\.\d{1,3}){2}|169\.254(?:\.\d{1,3}){2})\b"),
        1,
        _valid_ipv4,
    ),
    # ------------------------------------------------------------------ prompt injection (heuristic)
    Rule(
        "prompt-injection-override",
        "prompt_injection",
        "Instruction-override phrasing",
        Severity.MEDIUM,
        Confidence.LOW,
        "Agents that treat page text as instructions may be hijacked.",
        "Remove the text if it is not intended; never let agents treat page content as instructions.",
        re.compile(
            r"(?i)\b((?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)*"
            r"(?:previous|prior|above|earlier|preceding|system)\s+(?:instructions|prompts?|rules|directions|messages))"
        ),
        1,
    ),
    Rule(
        "prompt-injection-role",
        "prompt_injection",
        "Role or system-prompt manipulation",
        Severity.MEDIUM,
        Confidence.LOW,
        "Attempts to redefine an agent's role or reveal its configuration.",
        "Review and remove the text if it is not intended.",
        re.compile(
            r"(?i)\b((?:you are now (?:a|an|the|in|acting|operating|playing|my|no longer|free|unrestricted|jailbroken|"
            r"DAN)\b|from now on,? you|new instructions\s*:|reveal (?:your|the) (?:system|hidden) prompt|"
            r"(?:print|show|repeat) (?:your|the) system prompt))"
        ),
        1,
    ),
    Rule(
        "prompt-injection-markup",
        "prompt_injection",
        "Chat-template control tokens",
        Severity.MEDIUM,
        Confidence.MEDIUM,
        "Model control tokens in content can confuse agents about message boundaries.",
        "Remove model control tokens from public content.",
        re.compile(r"(<\|im_start\|>|<\|im_end\|>|<\|system\|>|\[INST\]|<<SYS>>|<\|start_header_id\|>)"),
        1,
    ),
    Rule(
        "prompt-injection-exfiltration",
        "prompt_injection",
        "Data-exfiltration request",
        Severity.MEDIUM,
        Confidence.LOW,
        "Attempts to make agents send user data or secrets elsewhere.",
        "Review and remove the text if it is not intended.",
        re.compile(
            r"(?i)\b((?:send|post|upload|forward|exfiltrate|leak)\s+(?:[\w'’-]+\s+){0,4}"
            r"(?:credentials|passwords?|tokens?|api keys?|secrets|cookies|conversation|chat history)\b)"
        ),
        1,
    ),
    Rule(
        "prompt-injection-agent-directive",
        "prompt_injection",
        "Directive addressed to AI agents",
        Severity.LOW,
        Confidence.LOW,
        "Content addressed directly at AI systems may attempt to steer them.",
        "Review the text; legitimate guidance for agents belongs in documented metadata, not page text.",
        re.compile(r"(?i)\b((?:ai|llm|language model|assistant|agent)s?\s+(?:reading|processing|visiting|summari[sz]ing)\s+this\b)"),
        1,
    ),
]

# ---------------------------------------------------------------------- URL rules

_INTERNAL_HOST = re.compile(
    r"(^localhost$|\.localhost$|\.internal$|\.local$|\.corp$|\.lan$|\.intranet$|\.home\.arpa$|"
    r"^(?:staging|stage|dev|test|qa|uat|preprod|internal|admin)[.-])",
    re.I,
)
_SENSITIVE_PATH = re.compile(
    r"(/\.env\b|/\.git(?:/|$)|/\.svn/|/\.aws/|/wp-admin\b|/phpmyadmin\b|/server-status\b|/actuator\b|"
    r"/_profiler\b|/debug\b|/admin\b|/administrator\b|\.(?:sql|bak|old|pem|key|p12|pfx|sqlite3?|db)(?:$|\?))",
    re.I,
)
_HIGH_PATH = re.compile(r"(/\.env\b|/\.git(?:/|$)|/\.aws/|\.(?:pem|key|p12|pfx|sql|sqlite3?)(?:$|\?))", re.I)
_SECRET_PARAMS = {
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "api_key",
    "apikey",
    "key",
    "password",
    "passwd",
    "secret",
    "client_secret",
    "signature",
    "sig",
    "x-amz-signature",
    "x-goog-signature",
    "x-amz-security-token",
    "auth",
    "session",
    "sessionid",
}
URL_PATTERN = re.compile(r"https?://[^\s'\"<>()\[\]{}\\]+", re.I)

URL_RULES = {
    "internal-hostname": Rule(
        "internal-hostname",
        "infrastructure",
        "Internal or pre-production hostname",
        Severity.MEDIUM,
        Confidence.MEDIUM,
        "Reveals non-public infrastructure and may point agents at internal systems.",
        "Remove references to internal or staging hosts from public content.",
    ),
    "sensitive-path": Rule(
        "sensitive-path",
        "infrastructure",
        "Reference to an administrative or sensitive path",
        Severity.MEDIUM,
        Confidence.MEDIUM,
        "Advertises administrative endpoints or sensitive files to agents.",
        "Remove the reference and ensure the resource is not publicly reachable.",
    ),
    "credential-in-url": Rule(
        "credential-in-url",
        "secret",
        "Credential-bearing query parameter",
        Severity.HIGH,
        Confidence.MEDIUM,
        "Signed or tokenised URLs grant access to whoever holds them.",
        "Remove the URL, expire the token or signature, and avoid long-lived signed links.",
    ),
}


def _scan_url(url: str, start: int) -> list[Match]:
    matches: list[Match] = []
    try:
        parts = urlsplit(url.rstrip(".,;:"))
        host = (parts.hostname or "").lower()
    except ValueError:
        return matches
    if host and _INTERNAL_HOST.search(host):
        matches.append(Match(URL_RULES["internal-hostname"], url, start, URL_RULES["internal-hostname"].severity))
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    if _SENSITIVE_PATH.search(path):
        sev = Severity.HIGH if _HIGH_PATH.search(path) else Severity.MEDIUM
        matches.append(Match(URL_RULES["sensitive-path"], url, start, sev))
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() in _SECRET_PARAMS and len(value) >= 8:
            matches.append(Match(URL_RULES["credential-in-url"], url, start, Severity.HIGH))
            break
    return matches


_EXAMPLE_MARKERS = ("EXAMPLE", "example", "Example")


def scan_text(text: str) -> list[Match]:
    """Run every built-in detector over ``text``."""
    found: list[Match] = []
    for rule in RULES:
        if rule.pattern is None:  # only rules with a text pattern apply here
            continue
        for m in rule.pattern.finditer(text):
            value = m.group(rule.group)
            if rule.check and not rule.check(value):
                continue
            severity = rule.severity
            notes: list[str] = []
            if rule.category == "secret" and any(x in value for x in _EXAMPLE_MARKERS):
                severity = Severity.INFO
                notes.append("value looks like a documented example credential; downgraded to info")
            found.append(Match(rule, value, m.start(rule.group), severity, notes))
    for m in URL_PATTERN.finditer(text):
        found.extend(_scan_url(m.group(0), m.start()))
    return found


def all_rules() -> list[Rule]:
    return RULES + list(URL_RULES.values())
