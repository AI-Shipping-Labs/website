"""Member-facing onboarding flow (issue #802).

A dedicated, idempotent, resumable ``/onboarding/`` flow surfaced by a
dashboard prompt banner. Two member-facing steps:

1. Self-identification — "How do you identify yourself?" with archetype
   descriptions (never internal persona names).
2. Fill-in / submit — reuses #803's shared ``questionnaires`` fill-in
   renderer keyed by the member's onboarding ``Response``.

No signup-flow changes and no new model field: onboarding completion is
derived from a submitted ``purpose='onboarding'`` ``Response``.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.services.onboarding_booking import get_founder_booking_urls
from accounts.services.onboarding_mail import send_onboarding_submitted_mail
from content.access import get_active_override
from crm.services.onboarding_notify import notify_staff_onboarding_submitted
from payments.models import Membership
from questionnaires.models import OnboardingConversation, Response
from questionnaires.onboarding import (
    ai_onboarding_available,
    can_access_onboarding,
    flatten_response_answers,
    get_generic_onboarding_questionnaire,
    get_onboarding_response,
    reroute_onboarding_response,
    resolve_target_questionnaire,
    self_identification_options,
)
from questionnaires.services import (
    AnswerSaveError,
    build_response_form_rows,
    build_response_questions,
    find_unanswered_required,
    has_any_answer,
    posted_stale_question_fields,
    resolve_persona_for_questionnaire,
    save_response_answers,
)

EMPTY_SUBMIT_ERROR = 'Answer at least one question before submitting.'
STALE_FORM_ERROR = (
    'Your questions changed after this page loaded, so these answers '
    'were not saved. Please answer again and submit.'
)


def _onboarding_gate_redirect(request):
    """Return a redirect to ``/`` when the member cannot access onboarding.

    Issue #982: onboarding is a paid-member benefit. An authenticated user
    whose effective tier is below ``LEVEL_BASIC`` (Free base, no active
    override) is sent back to the dashboard with an info message rather than
    being rendered the flow or hitting a 403/500. Returns ``None`` when the
    member is eligible, so the caller proceeds normally. Anonymous users are
    handled earlier by ``@login_required``.
    """
    if can_access_onboarding(request.user):
        return None
    messages.info(request, 'Onboarding is part of a paid membership.')
    return redirect('/')


@login_required
def onboarding_start(request):
    """Self-identification step (GET).

    Resumes the fill-in step when the member already has a draft
    onboarding response, and shows a completion confirmation when they
    have already submitted one. Otherwise renders the self-ID question.

    A member with a DRAFT response may return here with ``?change=1`` to
    re-open the self-ID picker and pick a different persona (#822); the
    current selection is pre-indicated. A SUBMITTED response always shows
    the completion confirmation — switching persona after submit stays a
    staff action.
    """
    gate = _onboarding_gate_redirect(request)
    if gate is not None:
        return gate

    existing = get_onboarding_response(request.user)

    if existing is not None and existing.status == 'submitted':
        return _render_onboarding_complete(request, existing)

    ai_available = ai_onboarding_available()
    wants_change = request.GET.get('change') == '1'

    if existing is not None and not wants_change:
        # Draft in flight, no explicit "change description" request: if the
        # member started the AI chat, resume it; otherwise resume the form
        # fill-in.
        if ai_available and OnboardingConversation.objects.filter(
            response=existing,
        ).exists():
            return redirect('onboarding_chat')
        return redirect('onboarding_questions')

    if existing is None:
        # No response yet: offer the conversational AI flow when available;
        # otherwise the form-first self-ID step (#802) unchanged.
        if ai_available:
            return redirect('onboarding_chat')

    options = self_identification_options()
    generic = get_generic_onboarding_questionnaire()
    # "Ready" means at least the generic questionnaire (the universal
    # fallback) is seeded; without it no selection can be satisfied.
    onboarding_ready = generic is not None or bool(options[:-2])
    return render(request, 'accounts/onboarding_start.html', {
        'options': options,
        'onboarding_ready': onboarding_ready,
        'current_selection': _current_self_id(existing),
        'is_changing': existing is not None,
    })


def _current_self_id(response):
    """The self-ID value matching ``response``'s questionnaire, or ``''``.

    Maps the draft's current onboarding questionnaire back to the self-ID
    option value so the picker can pre-select it. A persona questionnaire
    maps to that persona's pk; the generic fallback has no single value
    (it serves both "none" and "more than one"), so it returns ``''`` and
    no persona option is highlighted.
    """
    if response is None:
        return ''
    persona = resolve_persona_for_questionnaire(response.questionnaire)
    return str(persona.pk) if persona is not None else ''


@login_required
@require_POST
def onboarding_identify(request):
    """Record the self-ID selection and route to the fill-in step.

    Resolves the selection to a target onboarding questionnaire,
    ``get_or_create``s the member's response, materializes its question
    set, and redirects to the shared fill-in page.

    A member with a DRAFT response may re-pick a different persona (#822):
    the draft is re-routed to the new questionnaire, preserving answers to
    shared common-spine questions (matched by prompt). A SUBMITTED response
    is locked — switching persona after submit stays a staff action.
    """
    gate = _onboarding_gate_redirect(request)
    if gate is not None:
        return gate

    existing = get_onboarding_response(request.user)
    if existing is not None and existing.status == 'submitted':
        return redirect('onboarding_start')

    selection = (request.POST.get('self_id') or '').strip()
    target = resolve_target_questionnaire(selection)
    if target is None:
        return render(request, 'accounts/onboarding_start.html', {
            'options': self_identification_options(),
            'onboarding_ready': False,
            'current_selection': _current_self_id(existing),
            'is_changing': existing is not None,
        }, status=200)

    if existing is not None:
        # Re-pick from a draft: repoint the existing response to the newly
        # chosen questionnaire, preserving shared-spine answers by prompt.
        reroute_onboarding_response(existing, target)
        return redirect('onboarding_questions')

    response, _created = Response.objects.get_or_create(
        questionnaire=target,
        respondent=request.user,
        defaults={'status': 'draft'},
    )
    build_response_questions(response)
    return redirect('onboarding_questions')


def _get_member_onboarding_response_or_404(request, response_id):
    """Fetch the member's own onboarding response or 404.

    A member can only reach their own onboarding response; another
    member's response (or any non-onboarding response) is a 404, so no
    answers leak across members.
    """
    return get_object_or_404(
        Response.objects.select_related('questionnaire'),
        pk=response_id,
        respondent=request.user,
        questionnaire__purpose='onboarding',
    )


def _founder_booking_urls():
    """Founder booking URLs for the completion screen CTAs (#951, #2006).

    Links to the native booking page (/book/<slug>) when an active
    booking.BookingHost exists for that founder. Falls back to CallHost
    booking_url only when no active native host exists.
    """
    return get_founder_booking_urls()


def _render_onboarding_complete(request, response):
    """Render the end-of-onboarding completion screen for a submitted response.

    Shared by the self-ID resume path and both finish flows (form submit +
    AI chat). Surfaces the answers as a compact list -- answered questions
    first-class, unanswered ones collapsed -- plus the founder booking-call
    CTAs (#951) and the member's "Edit answers" entry point.
    """
    rows = flatten_response_answers(response)
    unanswered_rows = [row for row in rows if not row['answered']]
    unanswered_count = len(unanswered_rows)
    membership = Membership.for_user(request.user)
    active_override = get_active_override(request.user)
    base_level = membership.tier.level if membership.tier else 0
    if active_override is not None and active_override.override_tier.level > base_level:
        effective_tier = active_override.override_tier
    else:
        effective_tier = membership.tier
    is_mentorship_member = (
        effective_tier is not None and effective_tier.slug == 'mentorship'
    )
    context = {
        'response': response,
        'is_mentorship_member': is_mentorship_member,
        'answered_rows': [row for row in rows if row['answered']],
        'unanswered_rows': unanswered_rows,
        'unanswered_summary': (
            f'{unanswered_count} '
            f'{"question" if unanswered_count == 1 else "questions"} '
            'not answered'
        ),
    }
    context.update(_founder_booking_urls())
    return render(request, 'accounts/onboarding_complete.html', context)


def _fill_context(response, form_rows, *, error=''):
    """Template context for the fill page, in draft or edit mode.

    A SUBMITTED response renders the same form in edit mode: prefilled,
    with a single "Save answers" action and without the draft-only
    persona switch and chat links.
    """
    editing = response.status == 'submitted'
    return {
        'response': response,
        'form_rows': form_rows,
        'error': error,
        'editing': editing,
        'chat_available': not editing and ai_onboarding_available(),
    }


def _render_fill_error(request, response, *, error, status, post_data=None,
                       field_errors=None):
    form_rows = build_response_form_rows(
        response, post_data=post_data, field_errors=field_errors,
    )
    return render(
        request, 'accounts/onboarding_fill.html',
        _fill_context(response, form_rows, error=error),
        status=status,
    )


def _save_posted_answers(request, response, *, require_choice_free_text):
    """Validate and save posted answers; return an error response or ``None``.

    Rejects a stale form -- one whose fields name questions this response no
    longer has (its question set was rebuilt after the page loaded) -- instead
    of silently saving blanks over every current question.
    """
    if posted_stale_question_fields(response, request.POST):
        return _render_fill_error(
            request, response, error=STALE_FORM_ERROR, status=409,
        )
    try:
        save_response_answers(
            response, request.POST,
            require_choice_free_text=require_choice_free_text,
        )
    except AnswerSaveError as exc:
        return _render_fill_error(
            request, response,
            error='Please fix the highlighted answers.',
            status=400,
            post_data=request.POST,
            field_errors=exc.field_errors,
        )
    return None


def _render_onboarding_fill(request, response):
    """Render / handle the fill-in page for an already-resolved response.

    Shared by the id-free member-facing route (:func:`onboarding_fill_current`)
    and the numeric back-compat route (:func:`onboarding_fill`). GET
    pre-fills existing answers; POST upserts answers (save draft). A
    submitted response renders in edit mode and its POST goes through the
    same save-and-resubmit path as :func:`onboarding_submit`, so answers
    posted after submission are never discarded. The save-draft success
    redirect lands on the id-free member-facing URL so the member never
    sees the DB id.
    """
    if request.method == 'POST':
        if response.status == 'submitted':
            return _submit_onboarding_answers(request, response)
        error_response = _save_posted_answers(
            request, response, require_choice_free_text=False,
        )
        if error_response is not None:
            return error_response
        messages.success(request, 'Saved. You can come back to finish.')
        return redirect('onboarding_questions')

    form_rows = build_response_form_rows(response)
    return render(
        request, 'accounts/onboarding_fill.html',
        _fill_context(response, form_rows),
    )


@login_required
def onboarding_fill_current(request, response_id=None):
    """Id-free member-facing fill-in page (``/onboarding/questions``).

    Resolves the *requester's own* onboarding ``Response`` server-side via
    :func:`get_onboarding_response`, so there is no DB id in the URL the
    member sees and no way to address another member's response. When the
    member has no onboarding draft yet, send them to self-identification
    rather than a 404 dead end. A ``response_id`` is accepted but ignored —
    the response is always the requester's own.
    """
    gate = _onboarding_gate_redirect(request)
    if gate is not None:
        return gate

    response = get_onboarding_response(request.user)
    if response is None:
        return redirect('onboarding_start')
    return _render_onboarding_fill(request, response)


@login_required
def onboarding_fill(request, response_id):
    """Numeric back-compat fill-in route (``/onboarding/<id>``).

    Member-facing links now use the id-free ``/onboarding/questions``
    route; this remains as a ``respondent``-scoped back-compat endpoint so
    bookmarked numeric URLs keep working. It is NOT a security boundary
    relaxation: :func:`_get_member_onboarding_response_or_404` 404s any
    response that is not the requester's own onboarding response.
    """
    gate = _onboarding_gate_redirect(request)
    if gate is not None:
        return gate

    response = _get_member_onboarding_response_or_404(request, response_id)
    return _render_onboarding_fill(request, response)


@login_required
@require_POST
def onboarding_submit(request, response_id):
    """Validate answers, mark submitted, and land on the completion screen.

    Also the save action of the post-submit edit form: a SUBMITTED response
    has its answers updated and is re-submitted (back into the staff review
    queue) rather than rejected.
    """
    gate = _onboarding_gate_redirect(request)
    if gate is not None:
        return gate

    response = _get_member_onboarding_response_or_404(request, response_id)
    return _submit_onboarding_answers(request, response)


def _answer_values(response):
    """Comparable snapshot of every answer on ``response`` (edit detection)."""
    return [
        (row['prompt'], row['display'])
        for row in flatten_response_answers(response)
    ]


def _submit_onboarding_answers(request, response):
    """Save posted answers and (re-)submit ``response``.

    First submission and later edits share one path: validate and save the
    answers, require every required question plus at least one answer (an
    empty onboarding tells the team nothing), then ``mark_submitted()``
    (which returns an edited response to the review queue) and notify
    staff. Edits say "updated" in the notification and the flash message;
    an edit that changes nothing (a double-click) re-queues and notifies
    nothing.
    """
    is_update = response.status == 'submitted'
    answers_before = _answer_values(response) if is_update else None

    error_response = _save_posted_answers(
        request, response, require_choice_free_text=True,
    )
    if error_response is not None:
        return error_response

    missing = find_unanswered_required(response)
    if missing:
        prompts = ', '.join(rq.prompt for rq in missing)
        return _render_fill_error(
            request, response,
            error=f'Please answer the required question(s): {prompts}',
            status=400,
            field_errors={rq.pk: 'This question is required.' for rq in missing},
        )

    if not has_any_answer(response):
        return _render_fill_error(
            request, response, error=EMPTY_SUBMIT_ERROR, status=400,
        )

    if is_update and _answer_values(response) == answers_before:
        # A double-click or an unchanged edit: nothing new for staff.
        messages.info(request, 'No changes to save.')
        return redirect('onboarding_start')

    response.mark_submitted()
    notify_staff_onboarding_submitted(request.user, updated=is_update)
    if not is_update:
        send_onboarding_submitted_mail(response)
    if is_update:
        messages.success(request, 'Your answers were updated.')
    else:
        messages.success(
            request,
            "Thanks — we'll use this to prepare your plan.",
        )
    # Land on the end-of-onboarding completion screen (#951) so the new
    # member sees the founder booking CTAs. ``onboarding_start`` renders the
    # completion screen for a submitted response.
    return redirect('onboarding_start')
