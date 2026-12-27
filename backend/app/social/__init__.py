"""Social hub: publish to the company's own accounts through a signed-in browser.

No platform APIs. ``app.api.social`` is the admin API, and the separate
``social`` container (``app.social.server``) owns the browser: it streams it to
the dashboard for logging in, and drives it to publish what is due.
"""
