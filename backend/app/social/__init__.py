"""Social hub: plan posts for the company's own accounts, without platform APIs.

It is a scheduler. It never publishes by itself: when a post is due it tells the
team, and a person posts it, either on the site directly or in the hub's browser
with the form already filled in.

``app.api.social`` is the admin API. The separate ``social`` container
(``app.social.server``) runs that browser and streams it to the dashboard.
"""
