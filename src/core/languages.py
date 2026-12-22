"""
The site's languages on the server (owner decision 23.11.2026): English, the default, and Ukrainian.

The mirror of LANGUAGES and DEFAULT_LANGUAGE in frontend/src/i18n/core.ts, the client's list; tests/test_sitemap.py fails
when the two differ. New code that names the site's language versions (the sitemap, task 48.25) reads them here; a
language added later (Chinese, Hindi) is one more entry in both lists.
"""

SITE_LANGUAGES: tuple[str, ...] = ("en", "uk")
# The language of an address without ?lang= (frontend/src/i18n/index.tsx reads ?lang=<code> for the other ones).
DEFAULT_LANGUAGE = "en"
