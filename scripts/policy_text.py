"""Plain-language definition / policy boxes shown at the top of every public page.

DRAFT TEXT FOR REVIEW (2026-09-30): written from the team's own vocabulary (the
aa-methods trigger-design discipline) and the counting rules the site uses; no statistics.
Edit the wording here — every page reads this one place. Keys are page file names.
"""

import html

# the Grand Bargain caucus's outcome document (2024): the definition the Map's box quotes
GB_AA_URL = ("https://interagencystandingcommittee.org/sites/default/files/2024-12/"
             "GB%20AA%20-%20Final%20Caucus%20Outcome%20Document%20-%20New.pdf")

# OCHA's guidance notes on acting ahead of each hazard (ReliefWeb, as of September 2025): linked
# from the Activities page's box
GUIDANCE = {
    "drought": "https://reliefweb.int/report/world/guideline-acting-ahead-drought-september-2025",
    "floods": "https://reliefweb.int/report/world/guidance-acting-ahead-floods-september-2025",
    "tropical cyclones": "https://reliefweb.int/report/world/guidance-acting-ahead-tropical-cyclones-september-2025",
}

POLICY = {
    # the owner's wording (2026-10-28): the Grand Bargain definition, quoted and linked to its
    # source, then what a framework agrees in advance, each element linked to its page
    "index.html": (
        "What is anticipatory action?",
        "<blockquote class='policy-q'>“Anticipatory action is defined as acting ahead of a predicted "
        "hazardous event to prevent or reduce impacts on lives and livelihoods and humanitarian needs "
        "before they fully unfold. This works best when activities as well as triggers or "
        "decision-making rules are pre-agreed, and decisions are made to guarantee the fast release of "
        "pre-arranged funding.” <cite>— <a href='" + GB_AA_URL + "' target='_blank' rel='noopener'>"
        "Grand Bargain caucus on anticipatory action, 2024</a></cite></blockquote>"
        "<p class='policy-p'>A framework agrees three things in advance: the <b><a href='pillar-model.html'>"
        "trigger model</a></b> that says when to act, the <b><a href='pillar-plan.html'>plan of "
        "activities</a></b> to be carried out, and the <b><a href='dash-funding.html'>pre-arranged "
        "financing</a></b> that is released the moment the trigger is met to enable the activities. "
        "Because these elements are agreed beforehand it is cost-effective, enabling reaching people with "
        "speed to save lives and livelihoods. A <b><a href='pillar-learning.html'>learning</a></b> "
        "component measures against these outcomes to iteratively improve anticipatory action over "
        "time.</p>"
        "<p class='policy-p'>The terms used across the site — statuses, trigger windows, pre-arranged "
        "and released money, people covered and reached — are defined on the "
        "<a href='definitions.html'>Definitions</a> page.</p>"),
    "pillar-model.html": (
        "What is a trigger, and what makes a good one?",
        "A trigger is the pre-agreed condition, from a forecast or an observation, that "
        "activates the framework. A <b>trigger mechanism</b> can hold several specific triggers "
        "with their own <b>windows</b>: for sudden-onset hazards, typically a <b>readiness</b> "
        "trigger with a long lead time followed by an <b>action</b> trigger closer to the shock. "
        "A good trigger is agreed with partners before the season, is set at a level the fund "
        "can afford to meet (its return period), gives enough lead time for the planned "
        "activities, and has been <b>tested against history</b>: would it have activated for "
        "the past shocks it should catch, and stayed quiet in the years it should not?"),
    "pillar-history.html": (
        "Would the triggers have activated in the past?",
        "Each framework's current triggers are tested against decades of historical data: for "
        "every past year (or storm), would they have activated? These <b>simulated activations</b> "
        "show how often a trigger is expected to release money and whether it would have caught "
        "the shocks that mattered. <b>Real activations</b> (when money actually went out) are "
        "marked alongside, so the design can be compared with what happened."),
    "pillar-partners.html": (
        "Who takes part in anticipatory action?",
        "Anticipatory action is carried out by many organisations: UN agencies, the Red Cross and "
        "Red Crescent, national and international NGOs and government bodies. Choose one to see "
        "the frameworks that name it, the money pre-arranged for it and released to it, what it "
        "co-finances and the sectors it works in."),
    # the AA team's wording (review of the Activities page, 2026-11-10), with the hazard guidance
    # notes (OCHA, on ReliefWeb: GUIDANCE below)
    "pillar-plan.html": (
        "What makes an effective anticipatory activity?",
        "<p class='policy-p'>Anticipatory activities help protect the lives, livelihoods and assets of "
        "people most at risk from a predicted hazard. Assistance must reach people within the window of "
        "opportunity: after the relevant trigger is met and in time to prevent or reduce humanitarian "
        "impacts before they fully unfold.</p>"
        "<p class='policy-p' style='margin-top:8px'>Activities should address communities’ risks and "
        "priorities and match partners’ capacity to deliver assistance at scale within this timeframe. "
        "They should remain beneficial and avoid harm even if the hazard does not unfold as expected. "
        "Activities, responsibilities and delivery arrangements should be agreed in advance, with "
        "readiness steps linked to the relevant triggers.</p>"
        "<p class='policy-p' style='margin-top:8px'>Guidance on acting ahead of "
        f"<a href='{GUIDANCE['drought']}' target='_blank' rel='noopener'>drought</a>, "
        f"<a href='{GUIDANCE['floods']}' target='_blank' rel='noopener'>floods</a> and "
        f"<a href='{GUIDANCE['tropical cyclones']}' target='_blank' rel='noopener'>tropical cyclones</a>.</p>"),
    "dash-funding.html": (
        "What is pre-arranged financing?",
        "Pre-arranged financing is money committed to a framework before any shock, so it can "
        "be released as soon as the trigger is met. It is a <b>commitment in place</b>, not a flow: "
        "the figures here count each framework's envelope once per year (a past year counts every "
        "framework that was valid at any time in it; this year, those in place today) and never add "
        "it up across years. <b>Released</b> money is what actually went out when a framework "
        "activated; it is drawn from the pre-arranged envelopes, so the two are never added "
        "together. CERF and the Country and Regional Funds both pre-arrange money for "
        "anticipatory action."),
    "pillar-learning.html": (
        "What do we know about anticipatory action?",
        "Every activation is a chance to learn whether acting early worked. Evaluations, "
        "after-action reviews and studies test the core claims of anticipatory action: that it "
        "is faster, more cost-effective and more dignified than responding after the shock, "
        "and that it protects lives, livelihoods and development gains. The map shows headline "
        "findings in the countries they come from; the list below it holds every learning "
        "document, by country and hazard."),
    "media.html": (
        "Anticipatory action in pictures",
        "Stories, videos and photos from activations: what acting ahead looks like for the "
        "people it reaches."),
}


def policy_box(page_name):
    """The box for a page (empty string if none). Marked as draft until the text is agreed."""
    if page_name not in POLICY:
        return ""
    from site_i18n import ATTR, T, TB
    title, body = POLICY[page_name]
    # always open, on every screen (D243; owner, 2026-11-18: "let's have all these definitions be
    # non-collapsible"). It was a <details> box folded to its heading on phones (owner, 2026-10-28:
    # "too big" on mobile)
    return (f"<section class='policy'><h2 class='policy-h'>{T(title)}"
            f"<span class='policy-draft' {ATTR('title', 'wording under review')}>{T('draft')}</span></h2>"
            f"<div class='policy-b'>{TB(body)}</div></section>")


# set apart by a light background alone: no border and no bar down the left (D262; OCHA's design
# system dropped the left accent bar from its boxes)
POLICY_CSS = """
.policy { background:#F2F2F2; border:0; border-radius:10px; padding:14px 18px; margin:4px 0 14px; max-width:980px; }
.policy-h { font-weight:700; font-size:15px; line-height:1.3; color:#004987; margin:0 0 4px; }
.policy-b { font-size:13.5px; line-height:1.55; color:#262626; }
.policy-b a { color:#005392; }
.policy-q { margin:2px 0 8px; padding:0 0 0 14px; font-style:italic; color:#262626; }
.policy-q cite { display:block; font-style:normal; font-size:12.5px; color:#4D4D4D; margin-top:3px; }
.policy-p { margin:0; }
.policy-draft { font-weight:500; font-size:10.5px; text-transform:uppercase; letter-spacing:.04em; color:#815017;
                background:#FAF0BB; border-radius:4px; padding:1px 6px; margin-left:8px; vertical-align:2px; }
"""
