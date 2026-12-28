"""AI Hero enrollment form and the staff community fit call workflow."""

import csv
import os
import re

import pytest
from playwright.sync_api import expect

from playwright_tests.conftest import auth_context, create_user
from scripts.browser_journey_policy import browser_journey

os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')

pytestmark = [pytest.mark.local_only, pytest.mark.django_db(transaction=True)]
PENDING_TAG = 'aihero-community-call-pending'
PROJECT = "I'm building an internal Slack bot for support tickets."


@pytest.fixture
def aihero_course(transactional_db):
    from django.db import connection

    from content.models import Course, Module, Unit

    course, _ = Course.objects.update_or_create(
        slug='aihero', defaults={'title': 'AI Hero', 'status': 'published', 'required_level': 0},
    )
    module, _ = Module.objects.get_or_create(course=course, slug='day-1', defaults={'title': 'Day 1'})
    unit, _ = Unit.objects.get_or_create(module=module, slug='introduction', defaults={'title': 'Introduction'})
    connection.close()
    return course, unit.get_absolute_url()


@pytest.fixture
def learner(browser, django_server, aihero_course):
    email = 'aihero-fit-learner@example.com'
    create_user(email)
    with auth_context(browser, email) as context:
        page = context.new_page()
        page.goto(f'{django_server}/courses/aihero', wait_until='domcontentloaded')
        yield page, email


@pytest.fixture
def staff(browser):
    email = 'aihero-fit-staff@example.com'
    create_user(email, is_staff=True)
    with auth_context(browser, email) as context:
        yield context.new_page()


def _questions(page):
    return page.get_by_test_id('aihero-enrollment-questions')


def _expect_first_lesson(page, lesson_url):
    expect(page).to_have_url(re.compile(re.escape(lesson_url) + '$'))


def _check_enrollment_and_download(page, email):
    row = page.get_by_test_id('enrollment-row').filter(has_text=email)
    qualification = row.get_by_test_id('aihero-qualification')
    expect(qualification).to_contain_text(PROJECT)
    expect(qualification).to_contain_text('My employer would pay')
    expect(qualification).to_contain_text('Pending')
    page.get_by_label('More actions').click()
    with page.expect_download() as downloaded:
        page.get_by_test_id('aihero-enrollments-export').click()
    with downloaded.value.path().open(newline='', encoding='utf-8') as file:
        csv_rows = {row['user_email']: row for row in csv.DictReader(file)}
    assert csv_rows[email]['aihero_project'] == PROJECT
    assert csv_rows[email]['aihero_payer'] == 'employer'
    assert csv_rows[email]['aihero_call_consent'] == 'yes'


def _record_call_and_clear_queue(page, email):
    page.get_by_test_id('aihero-call-queue').click()
    queue_url = page.url
    contact = page.get_by_test_id('crm-row-link').filter(has_text=email)
    contact.click()
    expect(page.get_by_test_id('crm-next-steps-input')).to_have_value(re.compile('Employer-pay.*paid-community fit'))
    page.get_by_test_id('crm-detail-log-call').click()
    outcome = 'Community fit discussed. Member will check employer invoicing.'
    page.get_by_test_id('crm-call-summary-input').fill(outcome)
    page.get_by_test_id('crm-call-form-submit').click()
    expect(page.get_by_test_id('crm-call-snippet')).to_have_text(outcome)
    page.get_by_test_id('crm-detail-open-profile').click()
    pending_tag = page.locator(f'[data-testid="user-tag-chip"][data-tag="{PENDING_TAG}"]')
    pending_tag.get_by_test_id('user-tag-remove').click()
    expect(pending_tag).to_have_count(0)
    page.goto(queue_url, wait_until='domcontentloaded')
    expect(contact).to_have_count(0)


@pytest.mark.core
@browser_journey
def test_aihero_project_request_reaches_staff_queue(learner, staff, django_server, aihero_course):
    page, email = learner
    course, lesson_url = aihero_course
    questions = _questions(page)
    expect(questions).to_have_count(1)
    questions.get_by_role('textbox', name=re.compile('What are you building')).fill(PROJECT)
    questions.get_by_role('radio', name='Yes', exact=True).check()
    questions.get_by_role('radio', name='My employer would pay').check()
    page.get_by_test_id('enroll-button').click()
    _expect_first_lesson(page, lesson_url)
    staff.goto(f'{django_server}/studio/courses/{course.pk}/enrollments/', wait_until='domcontentloaded')
    _check_enrollment_and_download(staff, email)
    _record_call_and_clear_queue(staff, email)


@browser_journey
def test_aihero_learner_can_skip_the_call(learner, staff, django_server, aihero_course):
    page, email = learner
    course, lesson_url = aihero_course
    questions = _questions(page)
    questions.get_by_role('radio', name='Not now').check()
    questions.get_by_role('radio', name="I can't pay that").check()
    page.get_by_test_id('enroll-button').click()
    _expect_first_lesson(page, lesson_url)
    staff.goto(f'{django_server}/studio/courses/{course.pk}/enrollments/', wait_until='domcontentloaded')
    row = staff.get_by_test_id('enrollment-row').filter(has_text=email)
    qualification = row.get_by_test_id('aihero-qualification')
    expect(qualification).to_contain_text('Learner')
    expect(qualification).to_contain_text('Not queued')
    staff.get_by_test_id('aihero-call-queue').click()
    expect(staff.get_by_test_id('crm-row-link').filter(has_text=email)).to_have_count(0)


@browser_journey
def test_aihero_preserves_answers_when_required_payer_is_missing(learner, django_server, aihero_course):
    page, _ = learner
    _, lesson_url = aihero_course
    questions = _questions(page)
    project = questions.get_by_role('textbox', name=re.compile('What are you building'))
    project.fill(PROJECT)
    choice = questions.get_by_role('radio', name='Yes', exact=True)
    choice.check()
    page.get_by_test_id('enroll-button').click()
    expect(questions.get_by_role('alert')).to_have_text('Choose who would pay.')
    expect(project).to_have_value(PROJECT)
    expect(choice).to_be_checked()
    questions.get_by_role('radio', name="I'd pay myself").check()
    page.get_by_test_id('enroll-button').click()
    _expect_first_lesson(page, lesson_url)
    page.goto(f'{django_server}/courses/aihero?view=overview', wait_until='domcontentloaded')
    expect(page.get_by_test_id('continue-button')).to_be_visible()
    expect(questions).to_have_count(0)
