"""Typed links: URL -> (type, affiliate flag, phrase) using link_domains_v1.yaml (pure)."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import regex

TRAILING = ".,;:!?)]}'\"»›…"


@dataclass(frozen=True)
class Link:
    domain: str
    type: str
    affiliate: bool
    source: str  # "list" | "host_pattern" | "path_pattern" | "fallback"
    shape: str = ""  # TLD class / path depth / query; never the domain name


COMMON_TLDS = {"com", "in", "org", "net", "co", "io", "me", "app", "info"}


def url_shape(host: str, path: str, query: str) -> str:
    if not host:
        return "unparseable"
    if regex.fullmatch(r"[\d.]+|\[[0-9a-f:]+\]", host):
        tld = "IP address"
    else:
        last = host.rsplit(".", 1)[-1]
        tld = f".{last}" if last in COMMON_TLDS else "other TLD"
    depth = len([seg for seg in path.split("/") if seg])
    where = "domain only" if depth == 0 else "1 path segment" if depth == 1 else "2+ path segments"
    return f"{tld} | {where} | {'query' if query else 'no query'}"


class LinkTyper:
    def __init__(self, domains_cfg: dict[str, Any], cfg: dict[str, Any]) -> None:
        types = set(domains_cfg["types"])
        self.domains = {d.lower(): t for d, t in domains_cfg["domains"].items()}
        if not set(self.domains.values()) <= types:
            raise ValueError("unknown link type in link_domains")
        self.host_patterns = [
            (regex.compile(p["pattern"]), p["type"]) for p in domains_cfg["host_patterns"]
        ]
        self.path_patterns = [
            (regex.compile(p["pattern"]), p["type"]) for p in domains_cfg["path_patterns"]
        ]
        self.affiliate_params = {p.lower() for p in cfg["affiliate_params"]}
        self.affiliate_values = [v.lower() for v in cfg["affiliate_param_values"]]
        self.phrases = cfg["link_phrases"]

    @staticmethod
    def strip_trailing(url: str) -> str:
        return url.rstrip(TRAILING)

    @staticmethod
    def host_and_path(url: str) -> tuple[str, str, str]:
        if not regex.match(r"(?i)[a-z][a-z0-9+.-]*://", url):
            url = "http://" + url
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
        except ValueError:
            return "", "", ""
        if host.startswith("www."):
            host = host[4:]
        return host, parts.path or "", parts.query or ""

    def _listed(self, host: str) -> str | None:
        labels = host.split(".")
        for i in range(len(labels) - 1):
            t = self.domains.get(".".join(labels[i:]))
            if t:
                return t
        return None

    def classify(self, url: str) -> Link:
        host, path, query = self.host_and_path(self.strip_trailing(url))
        kind, source = self._listed(host), "list"
        if kind is None:
            kind = next((t for p, t in self.host_patterns if p.search(host)), None)
            source = "host_pattern"
        if kind is None:
            kind = next((t for p, t in self.path_patterns if p.search(path)), None)
            source = "path_pattern"
        if kind is None:
            kind, source = "other", "fallback"
        params = parse_qsl(query, keep_blank_values=True)
        affiliate = kind == "affiliate" or any(
            k.lower() in self.affiliate_params
            or any(v in (val or "").lower() for v in self.affiliate_values)
            for k, val in params
        )
        return Link(
            domain=host,
            type=kind,
            affiliate=affiliate,
            source=source,
            shape=url_shape(host, path, query),
        )

    def phrase(self, link: Link) -> str:
        return self.phrases[link.type]
