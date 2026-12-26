"""Parse the normalized, operator-verified Maven paid-roster format."""

import csv
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.services.email_resolution import normalize_email

COURSE_KEY = "from-rag-to-agents"
COHORT_KEY = "5"
HEADERS = frozenset({
    "course_key", "cohort_key", "enrollment_id", "email", "enrolled_at",
    "enrollment_status", "payment_status", "payment_reference", "net_paid_amount",
})
IDENTIFIER = re.compile(r"[A-Za-z0-9._:-]{1,128}")
AMOUNT = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,2})?")
PAID_STATUS = {"paid", "free", "comp", "fully_refunded", "unconfirmed"}
ENROLLMENT_STATUS = {"enrolled", "cancelled", "unconfirmed"}
MAX_ROSTER_BYTES = 2 * 1024 * 1024
MAX_ROSTER_ROWS = 1000


@dataclass(frozen=True)
class PaidEnrollment:
    event_id: uuid.UUID
    email: str
    enrolled_at: datetime
    payment_reference: str


@dataclass
class RosterInput:
    paid: dict = field(default_factory=dict)
    invalid_count: int = 0
    excluded_count: int = 0

    @property
    def source_valid(self):
        return self.invalid_count == 0

    def summary(self):
        status = "ready"
        eligible = len(self.paid)
        if not self.source_valid:
            status = "invalid_source"
            eligible = 0
        return {
            "status": status, "eligible": eligible,
            "invalid": self.invalid_count, "excluded": self.excluded_count,
        }


def aware_datetime(value):
    """Parse an explicit timestamp without treating a local time as UTC."""
    try:
        parsed = parse_datetime(value)
    except ValueError:
        return None
    if parsed is None or timezone.is_naive(parsed):
        return None
    return parsed


def parse_roster_csv(raw_csv, captured_at):
    """Validate a whole snapshot, including conflicting IDs and payment proof."""
    try:
        reader = csv.DictReader(StringIO(raw_csv), strict=True)
        headers = reader.fieldnames or []
        if len(headers) != len(HEADERS) or set(headers) != HEADERS:
            return RosterInput(invalid_count=1)
        return _parse_roster_rows(reader, captured_at)
    except csv.Error:
        return RosterInput(invalid_count=1)


def _parse_roster_rows(rows, captured_at):
    result = RosterInput()
    seen = {}
    references = set()
    for row_number, raw_row in enumerate(rows, start=1):
        if row_number > MAX_ROSTER_ROWS:
            return RosterInput(invalid_count=1)
        try:
            row = _normalized_row(raw_row)
            if (row["course_key"], row["cohort_key"]) != (COURSE_KEY, COHORT_KEY):
                result.excluded_count += 1
                continue
            if _duplicate_row(row, seen):
                continue
            paid = _paid_enrollment(row, captured_at)
            if paid is None:
                result.excluded_count += 1
                continue
            if paid.payment_reference in references:
                raise ValueError
        except (ValidationError, ValueError):
            result.invalid_count += 1
            continue
        references.add(paid.payment_reference)
        result.paid[paid.event_id] = paid
    if not seen and result.excluded_count:
        result.invalid_count += 1
    return result


def _normalized_row(row):
    if None in row or None in row.values():
        raise ValueError
    return {key: value.strip() for key, value in row.items()}


def _duplicate_row(row, seen):
    enrollment_id = row["enrollment_id"]
    if not IDENTIFIER.fullmatch(enrollment_id):
        raise ValueError
    first = seen.get(enrollment_id)
    if first is None:
        seen[enrollment_id] = row
        return False
    if first != row:
        raise ValueError
    return True


def _paid_enrollment(row, captured_at):
    status = row["enrollment_status"]
    payment = row["payment_status"]
    if status not in ENROLLMENT_STATUS or payment not in PAID_STATUS:
        raise ValueError
    if status != "enrolled" or payment != "paid":
        return None

    reference = row["payment_reference"]
    amount = row["net_paid_amount"]
    if not IDENTIFIER.fullmatch(reference) or not AMOUNT.fullmatch(amount) or Decimal(amount) <= 0:
        raise ValueError

    enrolled_at = aware_datetime(row["enrolled_at"])
    email = normalize_email(row["email"])
    if enrolled_at is None or enrolled_at > captured_at or len(email) > 254:
        raise ValueError
    validate_email(email)

    event_id = uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"https://aishippinglabs.com/meta/purchase/maven/{COURSE_KEY}/{COHORT_KEY}/{row['enrollment_id']}",
    )
    return PaidEnrollment(event_id, email, enrolled_at, reference)
