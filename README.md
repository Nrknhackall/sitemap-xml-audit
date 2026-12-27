# Sitemap XML Audit

Offline structural checker for XML Sitemap `urlset` and `sitemapindex` documents. It checks required records/locations, duplicate locations, host consistency, optional `lastmod`/`changefreq`/`priority` values, simple-text content for protocol fields, UTF-8, and protocol size/count limits. Listed URLs are never fetched. Python 3.11+; standard library only.

## Usage

```powershell
python sitemap_xml_audit.py .\sitemap.xml
python -m unittest discover -s tests -v
```

The tool supports the Sitemap 0.9 namespace. `lastmod` accepts an ISO date or ISO date-time with a timezone offset. Reports identify entries and issue codes but do not include URLs. DTD/entity declarations are rejected. This does not verify that listed pages exist or that the sitemap is hosted in the required site location.

Exit codes: `0` no findings, `1` protocol/structure findings, `2` input read error.

## License

MIT. See [LICENSE](LICENSE).
