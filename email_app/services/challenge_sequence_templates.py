"""Reusable Markdown email templates and Marketer/Mira copy slots for challenges.

Templates use Studio/Relay campaign Markdown syntax (``Hi {{ first_name }},``)
and explicit bracketed slots (``[LIVE_JOIN_URL_SLOT]``,
``[RECORDING_URL_SLOT]``, ``[HOMEWORK_THREAD_URL_SLOT]``) for session links
populated before an operator manually approves and schedules any send.
"""


def _confirmation_step(challenge, landing_url):
    dates = challenge["dates"]
    course = challenge["course_name"]
    return {
        "step_key": "confirmation",
        "category": "confirmation",
        "label": "Registration confirmation",
        "planned_timing_note": "On signup once operator enables confirmation sends",
        "subject": f"You are registered: {course} 3-day challenge ({dates['short_dates_label']})",
        "body": (
            "Hi {{ first_name }},\n\n"
            f"You are registered for the free {course} 3-day live challenge "
            f"({dates['date_range_label']}, {dates['live_time_label']}).\n\n"
            "What we cover across the three days:\n"
            "- Day 1: Pick a problem and ten named people you can reach this week.\n"
            "- Day 2: Build and deploy a working MVP to a public URL with an AI coding assistant.\n"
            "- Day 3: Put your link in front of real users, collect reactions, and demo.\n\n"
            "Each live session runs for 60 to 90 minutes, and the recording arrives the same evening.\n\n"
            f"Challenge details: {landing_url}\n\n"
            "Alexey Grigorev\n"
            "AI Shipping Labs"
        ),
    }


def _day_before_step(challenge, landing_url):
    dates = challenge["dates"]
    course = challenge["course_name"]
    day_one = challenge["days_section"]["days"][0]
    return {
        "step_key": "day_before",
        "category": "day_before",
        "label": "Day-before reminder",
        "planned_timing_note": f"{dates['day_before_date_label']}, 17:00 {dates['timezone']}",
        "subject": f"Starts tomorrow at {dates['live_time_label']}: {course} 3-day challenge",
        "body": (
            "Hi {{ first_name }},\n\n"
            f"Tomorrow ({day_one['date_label']}) at {dates['live_time_label']} we start the "
            f"{course} 3-day challenge.\n\n"
            f"Day 1 focus: {day_one['title']}.\n"
            f"{day_one['output_label']} {day_one['output']}\n\n"
            "Before tomorrow's session, install or check your preferred AI coding assistant "
            "and bring one or two candidate problems where you know real people you can message this week.\n\n"
            "Live session link: [LIVE_JOIN_URL_SLOT]\n"
            f"Challenge overview: {landing_url}\n\n"
            "Alexey Grigorev\n"
            "AI Shipping Labs"
        ),
    }


def _morning_step(challenge, day, index):
    dates = challenge["dates"]
    course = challenge["course_name"]
    extra_line = ""
    if index == 1:
        extra_line = (
            f"\nApplications for remaining {dates['cohort_name']} places also open today: "
            f"{challenge['links']['apply_url']}\n"
        )
    return {
        "step_key": f"day_{index}_morning",
        "category": "mornings",
        "label": f"{day['day_label']} morning reminder",
        "planned_timing_note": f"{day['date_label']}, 09:00 {dates['timezone']}",
        "subject": f"Today at {day['time_label']}: {day['day_label']} of the {course} challenge",
        "body": (
            "Hi {{ first_name }},\n\n"
            f"{day['day_label']} of the {course} 3-day challenge is live today, "
            f"{day['date_label']}, at {day['time_label']}.\n\n"
            f"Today's session: {day['title']}.\n"
            f"{day['body']}\n"
            f"{day['output_label']} {day['output']}\n"
            f"{extra_line}\n"
            f"Join live at {day['time_label']}: [DAY_{index}_LIVE_JOIN_URL_SLOT]\n\n"
            "If you cannot make the live slot, we will email the recording and homework thread this evening.\n\n"
            "Alexey Grigorev\n"
            "AI Shipping Labs"
        ),
    }


def _recording_closing_block(challenge, *, is_final_day):
    if not is_final_day:
        return "Post your output in the homework thread before tomorrow's live session."
    dates = challenge["dates"]
    course = challenge["course_name"]
    links = challenge["links"]
    return (
        f"If you want to continue over ten weeks in {course} {dates['cohort_name']} "
        f"({dates['cohort_dates_label']}, {dates['places_cap']} places total), submit your "
        f"application with your public URL and user reactions by {dates['application_deadline_label']}: "
        f"{links['apply_url']}\n\n"
        "Shipped challenge projects get fast-track application review, though no place is guaranteed. "
        f"Direct enrollment on Maven without an application stays open at $3,000: {links['maven_url']}"
    )


def _recording_step(challenge, day, index, total_days):
    dates = challenge["dates"]
    course = challenge["course_name"]
    closing_block = _recording_closing_block(challenge, is_final_day=(index == total_days))
    return {
        "step_key": f"day_{index}_recording",
        "category": "recordings",
        "label": f"{day['day_label']} recording and homework",
        "planned_timing_note": f"{day['date_label']}, 20:30 {dates['timezone']}",
        "subject": f"{day['day_label']} recording and homework: {day['title']}",
        "body": (
            "Hi {{ first_name }},\n\n"
            f"Here is the recording from {day['day_label']} of the {course} challenge:\n"
            f"[DAY_{index}_RECORDING_URL_SLOT]\n\n"
            f"{day['output_label']} {day['output']}\n"
            f"Homework thread in AI Shipping Labs: [DAY_{index}_HOMEWORK_THREAD_URL_SLOT]\n\n"
            f"{closing_block}\n\n"
            "Alexey Grigorev\n"
            "AI Shipping Labs"
        ),
    }


def _deadline_step(challenge):
    dates = challenge["dates"]
    course = challenge["course_name"]
    links = challenge["links"]
    return {
        "step_key": "application_deadline",
        "category": "deadline",
        "label": "Cohort application deadline reminder",
        "planned_timing_note": f"{dates['application_deadline_label']}, 10:00 {dates['timezone']}",
        "subject": f"Application deadline today ({dates['application_deadline_label']}): {course} {dates['cohort_name']}",
        "body": (
            "Hi {{ first_name }},\n\n"
            f"Today ({dates['application_deadline_label']}) is the application deadline for "
            f"remaining places in {course} {dates['cohort_name']}, which starts on "
            f"{dates['cohort_start_label']}.\n\n"
            "Include your challenge project public URL and what real users said when they tried it "
            f"for fast-track review: {links['apply_url']}\n\n"
            f"Places and enrollment routes ({dates['places_cap']} places total, no guaranteed place):\n"
            "- Selected place, option 1: $1,599 upfront, no equity.\n"
            "- Selected place, option 2: $799 upfront plus 5% equity in a qualifying company (with an advisory commitment).\n"
            "- Selected place, option 3: $100 upfront plus 10% equity in a qualifying company (with an advisory commitment).\n"
            f"- Direct enrollment on Maven without applying: $3,000, no equity ({links['maven_url']}).\n\n"
            "Invited applicants receive a private enrollment link and full written terms before paying. "
            "Promo codes and invitation links are never shared publicly.\n\n"
            f"Full course details: {links['course_hub_url']}\n\n"
            "Alexey Grigorev\n"
            "AI Shipping Labs"
        ),
    }


def build_raw_sequence_dicts(challenge, *, landing_url):
    """Build the ordered list of raw step dicts for ``challenge``."""
    steps = [
        _confirmation_step(challenge, landing_url),
        _day_before_step(challenge, landing_url),
    ]
    days = challenge["days_section"]["days"]
    total_days = len(days)
    for index, day in enumerate(days, start=1):
        steps.append(_morning_step(challenge, day, index))
        steps.append(_recording_step(challenge, day, index, total_days))
    steps.append(_deadline_step(challenge))
    return steps
