"""Public course Q&A pages."""

from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.safestring import mark_safe

from content.qa_hub import (
    BUILDCAMP_MAVEN,
    BUILDCAMP_NAME,
    QUESTION_CODES,
    buildcamp_help_links,
    question_groups,
    read_question,
)
from content.utils.markdown import markdown_to_plain_text, render_markdown, sanitize_html


def qa_index(request):
    return render(request, 'content/qa_hub/index.html', {
        'title': 'Course Q&A',
        'meta_description': 'Questions about AI Engineering Buildcamp and Product Shipping with AI.',
        'canonical_path': reverse('qa_index'),
        'groups': question_groups(),
    })


def qa_question(request, code):
    if code not in QUESTION_CODES:
        raise Http404
    title, answer = read_question(code)
    if code == 'b03':
        # Keep the pointer copy while using the published URL for its destination.
        answer = answer.replace('/courses/ai-buildcamp/help/format', reverse('buildcamp_format'))
        answer = answer.replace(BUILDCAMP_NAME, f'[{BUILDCAMP_NAME}]({BUILDCAMP_MAVEN})', 1)

    first, second, details = answer.split('\n', 2)
    # Preserve the approved opening lines as two lines in the rendered answer.
    body = f'{first}  \n{second}\n\n{details.lstrip()}'
    return render(request, 'content/qa_hub/question.html', {
        'title': title,
        'canonical_path': reverse('qa_question', args=[code]),
        'meta_description': markdown_to_plain_text(first),
        'body_html': mark_safe(sanitize_html(render_markdown(body))),
        'help_links': buildcamp_help_links(code),
    })
