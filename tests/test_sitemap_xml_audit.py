import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from sitemap_xml_audit import audit_bytes, audit_file, MAX_BYTES

ROOT = Path(__file__).resolve().parents[1]
NS = 'http://www.sitemaps.org/schemas/sitemap/0.9'

def sitemap(entries):
    return f'<urlset xmlns="{NS}">{entries}</urlset>'.encode('utf-8')

class SitemapTests(unittest.TestCase):
    def test_valid_urlset_date_and_timestamp_lastmod(self):
        data = sitemap('<url><loc>https://example.test/a?x=1&amp;y=2</loc><lastmod>2025-02-28</lastmod><changefreq>weekly</changefreq><priority>0.8</priority></url><url><loc>https://example.test/b</loc><lastmod>2025-02-28T12:00:00Z</lastmod></url>')
        r = audit_bytes(data)
        self.assertEqual((r.root_type, r.entries, r.issues), ('urlset', 2, []))

    def test_lastmod_datetime_requires_timezone_but_accepts_offset(self):
        data = sitemap('<url><loc>https://example.test/a</loc><lastmod>2025-02-28T12:00:00</lastmod></url>'
                       '<url><loc>https://example.test/b</loc><lastmod>2025-02-28T12:00:00+05:30</lastmod></url>')
        r = audit_bytes(data)
        self.assertEqual([i.code for i in r.issues], ['invalid_lastmod'])

    def test_duplicate_loc_and_mixed_host(self):
        r = audit_bytes(sitemap('<url><loc>https://a.test/x</loc></url><url><loc>https://a.test/x</loc></url><url><loc>https://b.test/y</loc></url>'))
        self.assertEqual([i.code for i in r.issues], ['duplicate_loc', 'mixed_hosts'])

    def test_missing_or_multiple_loc(self):
        r = audit_bytes(sitemap('<url></url><url><loc>https://a.test</loc><loc>https://b.test</loc></url>'))
        self.assertEqual([i.code for i in r.issues], ['missing_or_duplicate_loc', 'missing_or_duplicate_loc'])

    def test_scalar_sitemap_fields_reject_nested_elements(self):
        xml = sitemap('<url><loc>https://a.test/<part>x</part></loc>'
                      '<lastmod>2025-01-01<part>x</part></lastmod>'
                      '<changefreq>daily<part>x</part></changefreq>'
                      '<priority>0.8<part>x</part></priority></url>')
        r = audit_bytes(xml)
        self.assertEqual({i.code for i in r.issues},
                         {'invalid_loc', 'invalid_lastmod', 'invalid_changefreq', 'invalid_priority'})

    def test_invalid_loc_url(self):
        for value in ['/relative', 'https://user:pass@example.test/', 'https://example.test/%ZZ', 'https://bad^host.test/']:
            self.assertEqual(audit_bytes(sitemap(f'<url><loc>{value}</loc></url>')).issues[0].code, 'invalid_loc')

    def test_ipv6_locations_remain_valid_and_canonical(self):
        r = audit_bytes(sitemap('<url><loc>https://[2001:0db8::1]/a</loc></url><url><loc>https://[2001:db8:0:0:0:0:0:1]/a</loc></url>'))
        self.assertEqual([i.code for i in r.issues], ['duplicate_loc'])

    def test_optional_tag_values(self):
        r = audit_bytes(sitemap('<url><loc>https://a.test/</loc><lastmod>2025-02-30</lastmod><changefreq>sometimes</changefreq><priority>1.2</priority></url>'))
        self.assertEqual({i.code for i in r.issues}, {'invalid_lastmod','invalid_changefreq','invalid_priority'})

    def test_sitemap_index_supported(self):
        data = f'<sitemapindex xmlns="{NS}"><sitemap><loc>https://example.test/sitemap1.xml</loc></sitemap></sitemapindex>'.encode()
        r = audit_bytes(data)
        self.assertEqual((r.root_type, r.entries, r.issues), ('sitemapindex', 1, []))

    def test_invalid_xml_namespace_root_and_dtd(self):
        self.assertEqual(audit_bytes(b'<urlset>').issues[0].code, 'invalid_xml')
        self.assertEqual(audit_bytes(b'<urlset/>').issues[0].code, 'invalid_namespace')
        self.assertEqual(audit_bytes(b'<!DOCTYPE x><x/>').issues[0].code, 'dtd_not_supported')

    def test_invalid_utf8_and_size_limit(self):
        self.assertEqual(audit_bytes(b'\xff').issues[0].code, 'invalid_utf8')
        self.assertEqual(audit_bytes(b'x' * (MAX_BYTES + 1)).issues[0].code, 'file_too_large')

    def test_urls_not_disclosed_and_source_read_only(self):
        data = sitemap('<url><loc>https://private.example/user/secret</loc><lastmod>bad</lastmod></url>')
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'sitemap.xml'; p.write_bytes(data)
            before = p.read_bytes(); r = audit_file(p); self.assertEqual(p.read_bytes(), before)
            self.assertNotIn('private.example', json.dumps(r.__dict__, default=lambda x: x.__dict__))

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / 'good.xml'; bad = Path(td) / 'bad.xml'
            good.write_bytes(sitemap('<url><loc>https://a.test/</loc></url>'))
            bad.write_bytes(sitemap('<url><loc>relative</loc></url>'))
            g = subprocess.run([sys.executable, str(ROOT / 'sitemap_xml_audit.py'), str(good)], capture_output=True, text=True, errors='replace')
            b = subprocess.run([sys.executable, str(ROOT / 'sitemap_xml_audit.py'), str(bad)], capture_output=True, text=True, errors='replace')
            self.assertEqual((g.returncode, b.returncode), (0, 1))
            self.assertNotIn('relative', b.stdout)

if __name__ == '__main__':
    unittest.main()
