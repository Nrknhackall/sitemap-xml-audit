"""Offline Sitemap protocol structure audit; URLs are never fetched."""
from __future__ import annotations
import argparse
import datetime as dt
import ipaddress
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

NAMESPACE = 'http://www.sitemaps.org/schemas/sitemap/0.9'
MAX_URLS = 50_000
MAX_BYTES = 52_428_800
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
BAD_PERCENT = re.compile(r'%(?![0-9A-Fa-f]{2})')
REG_NAME = re.compile(r"^[A-Za-z0-9._~!$&'()*+,;=%-]+$")
IPV_FUTURE = re.compile(r"^v[0-9A-Fa-f]+\.[A-Za-z0-9._~!$&'()*+,;=:-]+$", re.IGNORECASE)

@dataclass
class Issue:
    entry: int
    code: str

@dataclass
class Report:
    path: str
    root_type: str
    entries: int
    issues: list[Issue]

def _local_name(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]

def _namespace(tag: str) -> str:
    return tag[1:].split('}', 1)[0] if tag.startswith('{') else ''

def _valid_lastmod(value: str) -> bool:
    if DATE_RE.fullmatch(value):
        try:
            dt.date.fromisoformat(value)
            return True
        except ValueError:
            return False
    try:
        parsed = dt.datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
        return 'T' in value and parsed.tzinfo is not None and parsed.utcoffset() is not None
    except ValueError:
        return False

def _location(value: str):
    if not value or value != value.strip() or len(value) >= 2048 or BAD_PERCENT.search(value) or any(ord(c) < 0x20 or c.isspace() for c in value):
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in {'http', 'https'} or not parts.hostname or parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname
    if parts.netloc.startswith('['):
        try:
            host = ipaddress.IPv6Address(host).compressed
        except ValueError:
            if not IPV_FUTURE.fullmatch(host):
                return None
        normalized_host = f'[{host.casefold()}]'
    else:
        if not REG_NAME.fullmatch(host):
            return None
        normalized_host = host.casefold()
    normalized_netloc = normalized_host + (f':{port}' if port is not None else '')
    canonical = urlunsplit((parts.scheme.lower(), normalized_netloc, parts.path, parts.query, parts.fragment))
    return (host, port), canonical

def audit_bytes(data: bytes, path: str = '<input>') -> Report:
    if len(data) > MAX_BYTES:
        return Report(path, '', 0, [Issue(0, 'file_too_large')])
    try:
        text = data.decode('utf-8-sig', errors='strict')
    except UnicodeDecodeError:
        return Report(path, '', 0, [Issue(0, 'invalid_utf8')])
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.IGNORECASE):
        return Report(path, '', 0, [Issue(0, 'dtd_not_supported')])
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return Report(path, '', 0, [Issue(0, 'invalid_xml')])
    root_type = _local_name(root.tag)
    if root_type == 'urlset':
        record_name = 'url'
    elif root_type == 'sitemapindex':
        record_name = 'sitemap'
    else:
        return Report(path, root_type, 0, [Issue(0, 'invalid_root')])
    if _namespace(root.tag) != NAMESPACE:
        return Report(path, root_type, 0, [Issue(0, 'invalid_namespace')])
    records = [child for child in root if _local_name(child.tag) == record_name and _namespace(child.tag) == NAMESPACE]
    issues: list[Issue] = []
    if len(records) > MAX_URLS:
        issues.append(Issue(0, 'too_many_entries'))
    seen: set[str] = set()
    first_host = None
    for index, record in enumerate(records, 1):
        locs = [child for child in record if _local_name(child.tag) == 'loc' and _namespace(child.tag) == NAMESPACE]
        if len(locs) != 1 or not (locs[0].text or '').strip():
            issues.append(Issue(index, 'missing_or_duplicate_loc'))
        elif len(locs[0]):
            issues.append(Issue(index, 'invalid_loc'))
        else:
            location = _location((locs[0].text or '').strip())
            if location is None:
                issues.append(Issue(index, 'invalid_loc'))
            else:
                host_key, canonical = location
                if canonical in seen:
                    issues.append(Issue(index, 'duplicate_loc'))
                else:
                    seen.add(canonical)
                if first_host is None:
                    first_host = host_key
                elif host_key != first_host:
                    issues.append(Issue(index, 'mixed_hosts'))
        for child in record:
            name = _local_name(child.tag)
            value = (child.text or '').strip()
            if name in {'lastmod', 'changefreq', 'priority'} and len(child):
                issues.append(Issue(index, f'invalid_{name}'))
                continue
            if name == 'lastmod' and value and not _valid_lastmod(value):
                issues.append(Issue(index, 'invalid_lastmod'))
            elif name == 'changefreq' and value and value not in {'always','hourly','daily','weekly','monthly','yearly','never'}:
                issues.append(Issue(index, 'invalid_changefreq'))
            elif name == 'priority' and value:
                try:
                    priority = float(value)
                except ValueError:
                    priority = float('nan')
                if not 0.0 <= priority <= 1.0:
                    issues.append(Issue(index, 'invalid_priority'))
    return Report(path, root_type, len(records), issues)

def audit_file(path: Path) -> Report:
    try:
        if path.stat().st_size > MAX_BYTES:
            return Report(path.name, '', 0, [Issue(0, 'file_too_large')])
        return audit_bytes(path.read_bytes(), path.name)
    except OSError:
        raise

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Validate local Sitemap XML structure without fetching listed URLs.')
    parser.add_argument('file', type=Path)
    args = parser.parse_args(argv)
    try:
        report = audit_file(args.file)
    except OSError as exc:
        print(f'error: cannot read input ({exc.__class__.__name__})', file=sys.stderr)
        return 2
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 1 if report.issues else 0

if __name__ == '__main__':
    raise SystemExit(main())
