"""Bundled default challenge configurations and Marketer/Mira copy slots.

Every string, date, and schedule slot for a challenge landing page and its
draft email sequence lives in a structured config dictionary. Operators or
copywriters can override any slot at runtime through the Studio
``CHALLENGES_CONFIG_JSON`` setting without a code deploy, or add new challenge
slugs (such as the Buildcamp 3-day challenge) reusing the same template and
email sequence scaffolding.
"""

PRODUCT_SHIPPING_CHALLENGE_SLUG = "product-shipping"
PRODUCT_SHIPPING_PREVIEW_TOKEN = "5e12c8b4-8a4f-4d19-9b37-2e6f14a90c11"

PRODUCT_SHIPPING_CHALLENGE = {
    "slug": PRODUCT_SHIPPING_CHALLENGE_SLUG,
    "preview_token": PRODUCT_SHIPPING_PREVIEW_TOKEN,
    "status": "draft",
    "course_name": "Product Shipping with AI",
    "challenge_name": "Ship Something Real in 3 Days",
    "signup_tags": [
        "challenge-product-shipping-2027-01",
        "product-shipping-challenge",
    ],
    "page_title": (
        "Product Shipping with AI: 3-day live challenge (4 to 6 January 2027) | AI Shipping Labs"
    ),
    "meta_description": (
        "Free 3-day live challenge with Alexey Grigorev, 4 to 6 January 2027 at "
        "17:00 Europe/Berlin. Pick a problem, deploy an MVP with AI, and show it to real users."
    ),
    "dates": {
        "date_range_label": "Monday 4 to Wednesday 6 January 2027",
        "short_dates_label": "4 to 6 January 2027",
        "live_time_label": "17:00 Europe/Berlin",
        "session_duration_label": "60 to 90 minutes",
        "timezone": "Europe/Berlin",
        "day_before_date_label": "Sunday 3 January 2027",
        "application_open_date_label": "Monday 4 January 2027",
        "application_deadline_label": "Friday 8 January 2027",
        "cohort_name": "Cohort 1",
        "cohort_dates_label": "Monday 11 January to Sunday 21 March 2027",
        "cohort_start_label": "Monday 11 January 2027",
        "places_cap": 20,
    },
    "links": {
        "course_hub_url": "/courses/product-shipping-with-ai",
        "apply_url": "https://forms.gle/F3ZiLzq8i2nip2VP6",
        "maven_url": "https://maven.com/alexey-grigorev/product-shipping",
        "homework_url": "https://aishippinglabs.com",
    },
    "draft_banner": {
        "badge_label": "Draft preview",
        "body": (
            "Dates and copy await final confirmation before publication. "
            "Search indexing and outbound challenge emails are disabled."
        ),
    },
    "hero": {
        "eyebrow": "Free 3-day live challenge",
        "title": "Product Shipping with AI: Ship Something Real in 3 Days",
        "lead": (
            "A free three-day live challenge with Alexey Grigorev, Monday 4 to "
            "Wednesday 6 January 2027 at 17:00 Europe/Berlin. Pick a problem for an "
            "audience you can reach this week, deploy a working MVP with an AI coding "
            "assistant, and put it in front of real people."
        ),
        "facts": [
            {"label": "Dates:", "value": "Monday 4 to Wednesday 6 January 2027"},
            {"label": "Live sessions:", "value": "17:00 Europe/Berlin, 60 to 90 minutes"},
            {"label": "Recordings:", "value": "Sent the same evening"},
            {"label": "Cost:", "value": "Free email registration"},
        ],
    },
    "registration": {
        "heading": "Register for the 3-day challenge",
        "body": (
            "Enter your email to register for free. You receive the live session links, "
            "same-evening recordings, and daily homework threads."
        ),
        "email_label": "Email address",
        "email_placeholder": "you@example.com",
        "submit_label": "Register for free",
        "success_heading": "Registration saved",
        "success_body": (
            "Your email is on the challenge list. Live session details and recordings "
            "will arrive by email once the final schedule is confirmed."
        ),
        "test_success_note": "Marked as a test registration and excluded from challenge broadcasts.",
        "test_checkbox_label": "Mark as test registration (excluded from challenge email sends)",
        "privacy_note": (
            "Free registration, unsubscribe at any time. Registrants also receive "
            "Product Shipping with AI Cohort 1 and Cohort 2 updates."
        ),
    },
    "what_you_ship": {
        "heading": "What you ship in three days",
        "intro": "Each day produces one concrete piece of work that you can keep or use as Cohort 1 application evidence.",
        "items": [
            "A one-sentence problem statement and ten named people you can contact this week.",
            "A working MVP deployed to a public URL with an AI coding assistant.",
            "Direct reactions from real people who tried your URL, plus a live demo slot on Day 3.",
        ],
    },
    "days_section": {
        "heading": "Three-day schedule",
        "intro": (
            "Live sessions start at 17:00 Europe/Berlin and run for 60 to 90 minutes. "
            "Every session is recorded and shared the same evening alongside a homework thread in AI Shipping Labs."
        ),
        "days": [
            {
                "key": "day_1",
                "day_label": "Day 1",
                "date_label": "Monday 4 January 2027",
                "time_label": "17:00 Europe/Berlin",
                "title": "Pick a problem and an audience you can reach this week",
                "body": (
                    "Start from reachability: how to find your first ten users when you have "
                    "zero audience. No reachable audience means no project."
                ),
                "output_label": "Day 1 output:",
                "output": "One-sentence problem and ten named people to show it to.",
            },
            {
                "key": "day_2",
                "day_label": "Day 2",
                "date_label": "Tuesday 5 January 2027",
                "time_label": "17:00 Europe/Berlin",
                "title": "Build and deploy an MVP live with an AI coding assistant",
                "body": (
                    "Build the smallest thing that solves the problem end to end and put it "
                    "online, with an honest check on why a quick MVP is only the starting line."
                ),
                "output_label": "Day 2 output:",
                "output": "A live public URL anyone can open.",
            },
            {
                "key": "day_3",
                "day_label": "Day 3",
                "date_label": "Wednesday 6 January 2027",
                "time_label": "17:00 Europe/Berlin",
                "title": "Put it in front of users, collect reactions, and demo",
                "body": (
                    "Send your public URL to real people, record what they actually do and say, "
                    "and join the participant demo round. Close with how a three-day prototype "
                    "bridges into real demand, pricing AI usage, and ten weeks of iteration."
                ),
                "output_label": "Day 3 output:",
                "output": "Documented user reactions and a live demo.",
            },
        ],
    },
    "cohort_bridge": {
        "heading": "Optional next step: Product Shipping with AI Cohort 1",
        "paragraphs": [
            (
                "The three-day challenge is useful on its own and free for everyone. "
                "If you want to turn your prototype into a product over ten weeks of "
                "structured milestones, peer testing, and group reviews, Cohort 1 runs "
                "from Monday 11 January to Sunday 21 March 2027."
            ),
            (
                "Cohort 1 is capped at 20 places total. Applications for remaining places "
                "open on Day 1 (Monday 4 January) and close on Friday 8 January 2027. "
                "Participants who ship a public URL and collect user reactions get fast-track "
                "application review, though no place is guaranteed."
            ),
        ],
        "routes_caption": "Cohort 1 enrollment routes, upfront tuition, and equity terms",
        "columns": {
            "route": "Route",
            "tuition": "Upfront tuition",
            "equity": "Equity in a qualifying company",
        },
        "routes": [
            {
                "route": "Selected place by application, option 1",
                "price": "$1,599",
                "equity": "None",
            },
            {
                "route": "Selected place by application, option 2",
                "price": "$799",
                "equity": "5% with an advisory commitment",
            },
            {
                "route": "Selected place by application, option 3",
                "price": "$100",
                "equity": "10% with an advisory commitment",
            },
            {
                "route": "Direct enrollment on Maven, no application",
                "price": "$3,000",
                "equity": "None",
            },
        ],
        "notes": [
            "All prices are in USD. Total Cohort 1 capacity is 20 places, and completing the challenge does not guarantee selection.",
            "Invited applicants receive a private Maven enrollment link for their selected option after application review, together with full equity and advisory terms before paying. Promo codes and invitation links are never public.",
            "Direct enrollment on Maven at $3,000 stays open the entire time for participants who prefer to enroll without applying.",
        ],
        "course_link_label": "Read the full Product Shipping with AI course page",
        "course_url": "/courses/product-shipping-with-ai",
    },
    "faq": {
        "heading": "Frequently asked questions",
        "items": [
            {
                "question": "Is the 3-day challenge free, and does it guarantee a place in Cohort 1?",
                "answer": (
                    "The challenge is free and open to anyone who registers by email. "
                    "Cohort 1 is capped at 20 places total, and joining or finishing the "
                    "challenge does not guarantee a place in the cohort."
                ),
            },
            {
                "question": "What are the Cohort 1 equity options and the $3,000 direct route?",
                "answer": (
                    "There are two routes into Cohort 1. Through the application route, "
                    "selected applicants choose one of three tuition options: $1,599 upfront "
                    "with no equity, $799 upfront plus 5% equity in a qualifying company "
                    "(with an advisory commitment), or $100 upfront plus 10% equity in a "
                    "qualifying company (with an advisory commitment). If no qualifying "
                    "company is formed during the course or within 12 months after finishing, "
                    "the upfront payment is the total tuition and no equity is owed. "
                    "Alternatively, anyone can skip the application and enroll directly on "
                    "Maven for $3,000 with no equity commitment."
                ),
            },
            {
                "question": "Are promo codes or reduced-tuition links shared publicly?",
                "answer": (
                    "No. Promo codes and invitation links for the $1,599, $799, and $100 "
                    "selected-place options are never published or shared publicly. They are "
                    "issued privately only to applicants who are offered one of the 20 places "
                    "after review, along with full written terms before payment."
                ),
            },
            {
                "question": "How does fast-track application review work?",
                "answer": (
                    "The application form opens on Monday 4 January 2027 and includes a field "
                    "for your challenge project URL and what users said when they tried it. "
                    "Shipped challenge projects submitted by Friday 8 January 2027 receive "
                    "fast-track review ahead of the Monday 11 January 2027 cohort start."
                ),
            },
            {
                "question": "Are live sessions recorded if I cannot attend at 17:00 Europe/Berlin?",
                "answer": (
                    "Yes. Every 60 to 90 minute live session is recorded and emailed the same "
                    "evening to everyone registered for the challenge, so you can complete "
                    "each daily deliverable asynchronously before the application deadline."
                ),
            },
            {
                "question": "Do I need prior coding experience, or does my project need AI features?",
                "answer": (
                    "You do not need prior coding experience, and your product does not need "
                    "AI features. You use an AI coding assistant of your choice to build and "
                    "deploy a working web application."
                ),
            },
            {
                "question": "Is this challenge part of DataTalks.Club?",
                "answer": (
                    "No. Product Shipping with AI is Alexey Grigorev's personal course, "
                    "independent of DataTalks.Club. Registration, homework threads, and "
                    "course materials run on AI Shipping Labs, and Cohort 1 checkout is on Maven."
                ),
            },
        ],
    },
    "instructor": {
        "heading": "Your host",
        "bio": (
            "Alexey Grigorev runs this challenge and teaches Product Shipping with AI. "
            "He has run his own business for six years, founded DataTalks.Club, "
            "co-founded AI Shipping Labs, and created the Zoomcamp series and AI Engineering Buildcamp."
        ),
        "profile_lead": "See more on ",
        "profile_link_text": "Alexey's Maven profile",
        "profile_url": "https://maven.com/alexey-grigorev",
        "profile_tail": ".",
    },
    "closing": {
        "heading": "Ship a working prototype from 4 to 6 January 2027",
        "body": "Register by email to get the live links, same-evening recordings, and daily homework prompts.",
        "cta_label": "Register by email",
        "cta_href": "#register",
    },
    "email_overrides": {},
}

DEFAULT_CHALLENGES = {
    PRODUCT_SHIPPING_CHALLENGE_SLUG: PRODUCT_SHIPPING_CHALLENGE,
}
