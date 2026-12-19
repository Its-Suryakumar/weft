AUTHOR = "Asha Rao"
SITENAME = "Two Notebooks"
SITEURL = "http://127.0.0.1:8903"
PATH = "content"
PAGE_PATHS = []
ARTICLE_PATHS = [""]
ARTICLE_EXCLUDES = ["about.md"]
PAGE_PATHS = ["."]
PAGE_EXCLUDES = [f for f in __import__("os").listdir("content") if f != "about.md"]
TIMEZONE = "UTC"
DEFAULT_LANG = "en"
DEFAULT_PAGINATION = 5
RELATIVE_URLS = False
FEED_ALL_ATOM = "feeds/all.atom.xml"
CATEGORY_FEED_ATOM = None
TRANSLATION_FEED_ATOM = None
LINKS = ()
SOCIAL = ()
