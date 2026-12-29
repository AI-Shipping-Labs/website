"""Approved copy and course groupings for the public Q&A hub."""

from dataclasses import dataclass
from itertools import chain
from pathlib import Path

from django.urls import reverse

BUILDCAMP_NAME = 'AI Engineering Buildcamp: From RAG to Agents'
BUILDCAMP_MAVEN = 'https://maven.com/alexey-grigorev/from-rag-to-agents'


@dataclass(frozen=True)
class CourseGroup:
    name: str
    maven_url: str
    codes: tuple[str, ...]


COURSE_GROUPS = (
    CourseGroup(
        BUILDCAMP_NAME,
        BUILDCAMP_MAVEN,
        (
            'b01', 'b02', 'b03', 'b05', 'b06', 'b07', 'b08', 'b10',
            'b11', 'b12', 'b13', 'b14', 'b15', 'b19', 'b22',
        ),
    ),
    CourseGroup(
        'Product Shipping with AI: From Idea to Real Users',
        'https://maven.com/alexey-grigorev/product-shipping',
        ('ps02', 'ps03', 'ps05', 'ps07', 'ps09'),
    ),
)
QUESTION_CODES = frozenset(chain.from_iterable(group.codes for group in COURSE_GROUPS))


def read_question(code):
    source = Path(__file__).with_name(f'{code}.md').read_text(encoding='utf-8')
    heading, answer = source.split('\n\n', 1)
    return heading.removeprefix('# '), answer


def question_groups():
    for group in COURSE_GROUPS:
        questions = []
        for code in group.codes:
            title, _ = read_question(code)
            questions.append((title, reverse('qa_question', args=[code])))
        yield group, questions


def buildcamp_help_links(code):
    if code not in COURSE_GROUPS[0].codes or code == 'b03':
        return []
    links = [
        ('Buildcamp dates', reverse('buildcamp_dates')),
        ('Buildcamp format', reverse('buildcamp_format')),
        ('Buildcamp price', reverse('buildcamp_price')),
        ('Buildcamp enrolment', reverse('buildcamp_enrolment')),
    ]
    if code == 'b07':
        links.append(('Buildcamp prerequisites', reverse('buildcamp_prerequisites')))
    return links
